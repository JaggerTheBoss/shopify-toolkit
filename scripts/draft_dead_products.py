#!/usr/bin/env python3
"""
Phase 1: Draft dead & ghost products to clean up the storefront.
- Dead: 0 inventory, 6+ months old (5,065 products)
- Ghost: 1-2 units, 1yr+ old, untouched 90+ days (4,237 products)
- Skips dead_recent (114 products) — might be restocked soon
- All reversible: set back to ACTIVE if restocked
"""

import json
import sys
import time
import urllib.request

from shopify_auth import get_oauth_token, graphql_request, GRAPHQL_URL

TOKEN_FILE = "/tmp/shopify_admin_token.txt"
CATEGORIES_FILE = "/tmp/product_categories.json"
BATCH_SIZE = 10
DELAY = 0.5


def graphql_request(query, variables=None, token=None):
    payload = {"query": query}
    if variables:
        payload["variables"] = variables

    data = json.dumps(payload).encode("utf-8")
    auth = f"Bearer {token}"
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": auth,
            "X-Shopify-Access-Token": auth,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def draft_product(product_id, token):
    """Set a product's status to DRAFT."""
    mutation = """
    mutation productUpdate($input: ProductInput!) {
      productUpdate(input: $input) {
        product { id status }
        userErrors { field message }
      }
    }
    """
    gid = f"gid://shopify/Product/{product_id}"
    variables = {"input": {"id": gid, "status": "DRAFT"}}
    return graphql_request(mutation, variables, token)


def main():
    with open(TOKEN_FILE) as f:
        token = f.read().strip()

    with open(CATEGORIES_FILE) as f:
        categories = json.load(f)

    dead_ids = categories["dead"]
    ghost_ids = categories["ghost"]
    all_ids = dead_ids + ghost_ids

    dry_run = "--dry-run" in sys.argv
    limit = None
    for arg in sys.argv:
        if arg.startswith("--limit="):
            limit = int(arg.split("=")[1])

    # Allow drafting just one category
    if "--dead-only" in sys.argv:
        all_ids = dead_ids
        print(f"Dead only: {len(all_ids)} products")
    elif "--ghost-only" in sys.argv:
        all_ids = ghost_ids
        print(f"Ghost only: {len(all_ids)} products")
    else:
        print(f"Dead: {len(dead_ids)} + Ghost: {len(ghost_ids)} = {len(all_ids)} products to draft")

    if dry_run:
        print(f"\n=== DRY RUN — no changes ===")
        print(f"Would draft {len(all_ids)} products")
        if limit:
            print(f"(limited to first {limit})")
        return

    if limit:
        all_ids = all_ids[:limit]
        print(f"Limited to first {limit}")

    print(f"\nDrafting {len(all_ids)} products...")
    success = 0
    errors = 0

    for i, pid in enumerate(all_ids):
        try:
            result = draft_product(pid, token)

            user_errors = result.get("data", {}).get("productUpdate", {}).get("userErrors", [])
            if user_errors:
                print(f"  ERROR [{i+1}] Product {pid}: {user_errors}")
                errors += 1
                continue

            success += 1
            if (i + 1) % 100 == 0:
                print(f"  Progress: {i+1}/{len(all_ids)} (success: {success}, errors: {errors})")

            if (i + 1) % BATCH_SIZE == 0:
                time.sleep(DELAY)

        except Exception as e:
            print(f"  EXCEPTION [{i+1}] Product {pid}: {e}")
            errors += 1
            time.sleep(1)

    print(f"\nDone! Drafted: {success}, Errors: {errors}")


if __name__ == "__main__":
    main()
