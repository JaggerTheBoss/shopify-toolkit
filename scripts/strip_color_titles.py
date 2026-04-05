#!/usr/bin/env python3
"""
Strip leading color from product titles when the product has 2+ color variants.

"Black Suede Lace-Up Peep Toe Heels" (colors: BLACK, NUDE, RED)
  → "Suede Lace-Up Peep Toe Heels"

"Money Moves Rhinestone Slouch Wedge Boots" (colors: BLACK, WHITE)
  → unchanged (title doesn't start with a color)

Single-color products are untouched.
"""

import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# ─── CONFIG ──────────────────────────────────────────────────────────────────
from shopify_auth import get_oauth_token, graphql_request as shopify_graphql

BATCH_SIZE = 250
PARALLEL_WORKERS = 10


def strip_color_from_title(title, colors):
    """Remove leading color word(s) from title if it starts with one of the variant colors."""
    title_lower = title.lower().strip()

    # Sort colors longest first so "Rose Gold" matches before "Rose"
    sorted_colors = sorted(colors, key=len, reverse=True)

    for color in sorted_colors:
        color_lower = color.lower().strip()
        if not color_lower:
            continue

        # Direct match: "Black Suede..." → "Suede..."
        if title_lower.startswith(color_lower + " "):
            new_title = title[len(color_lower):].strip()
            # Capitalize first letter
            if new_title:
                new_title = new_title[0].upper() + new_title[1:]
            return new_title

        # Handle slash colors like "BLK PAT" matching "Black Patent"
        # Skip these — too ambiguous

    return None  # No color found at start


def update_title(gid, new_title, token):
    """Push updated title to Shopify."""
    mutation = """mutation productUpdate($input: ProductInput!) {
      productUpdate(input: $input) {
        product { id title }
        userErrors { field message }
      }
    }"""
    for attempt in range(3):
        try:
            result = shopify_graphql(mutation, {"input": {"id": gid, "title": new_title}}, token)
            errors = result.get("data", {}).get("productUpdate", {}).get("userErrors", [])
            if errors:
                return False, str(errors)
            return True, None
        except Exception as e:
            if attempt < 2:
                time.sleep(1)
            else:
                return False, str(e)[:200]


def main():
    dry_run = "--dry-run" in sys.argv
    limit = None
    for arg in sys.argv:
        if arg.startswith("--limit="):
            limit = int(arg.split("=")[1])

    print("Getting Shopify API token...")
    token = get_oauth_token()

    # Fetch all active products with their color options
    print("Fetching products...")
    cursor = None
    to_update = []  # (gid, old_title, new_title)

    batch_num = 0
    total_scanned = 0

    while True:
        after = f', after: "{cursor}"' if cursor else ''
        query = """{
          products(first: %d, query: "status:active"%s) {
            edges {
              node {
                id
                title
                options { name values }
              }
              cursor
            }
            pageInfo { hasNextPage }
          }
        }""" % (BATCH_SIZE, after)

        result = shopify_graphql(query, token=token)
        edges = result["data"]["products"]["edges"]

        for edge in edges:
            p = edge["node"]
            total_scanned += 1
            options = {o["name"]: o["values"] for o in p.get("options", [])}
            colors = options.get("Color", options.get("Colour", []))

            if len(colors) < 2:
                continue

            new_title = strip_color_from_title(p["title"], colors)
            if new_title and new_title != p["title"] and len(new_title) > 3:
                to_update.append((p["id"], p["title"], new_title))

        batch_num += 1
        if batch_num % 10 == 0:
            print(f"  Scanned {total_scanned} products, found {len(to_update)} to update...")

        if not result["data"]["products"]["pageInfo"]["hasNextPage"]:
            break
        cursor = edges[-1]["cursor"]

        if limit and len(to_update) >= limit:
            to_update = to_update[:limit]
            break

        time.sleep(0.1)

    print(f"\nScanned {total_scanned} products")
    print(f"Found {len(to_update)} titles to strip color from\n")

    if not to_update:
        print("Nothing to do!")
        return

    # Show preview
    print("Preview (first 20):")
    for gid, old, new in to_update[:20]:
        print(f"  \"{old}\" → \"{new}\"")
    print()

    if dry_run:
        print("DRY RUN — no changes made.")
        print(f"\nWould update {len(to_update)} products.")
        return

    # Push updates
    print(f"Updating {len(to_update)} titles...")
    success = 0
    errors = 0

    def do_update(item):
        gid, old_title, new_title = item
        ok, err = update_title(gid, new_title, token)
        return gid, old_title, new_title, ok, err

    with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as executor:
        futures = {executor.submit(do_update, item): item for item in to_update}
        for future in as_completed(futures):
            gid, old_title, new_title, ok, err = future.result()
            if ok:
                success += 1
            else:
                errors += 1
                print(f"  ERR: \"{old_title}\" → {err}")

            done = success + errors
            if done % 100 == 0:
                print(f"  [{done}/{len(to_update)}] ok:{success} err:{errors}")

    print(f"\nDone! Updated: {success}, Errors: {errors}")


if __name__ == "__main__":
    main()
