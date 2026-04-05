#!/usr/bin/env python3
"""
Tag online-ready products and maintain the smart collection.

Rules for online-ready:
  1. Created in last 12 months
  2. Has featured image
  3. 5+ total inventory
  4. Status: active

Products matching ALL rules → get "online" tag
Products NOT matching → "online" tag removed (if present)
"""

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

from shopify_auth import (
    get_oauth_token,
    graphql_request_strict as graphql,
    rest_request,
)

TAG = "online"
PARALLEL_WORKERS = 20

# Online-ready thresholds
MAX_AGE_DAYS = 365       # Created in last 12 months
MIN_INVENTORY = 5        # At least 5 units


# ─── FETCH ALL ACTIVE PRODUCTS ──────────────────────────────────────────────

PRODUCTS_QUERY = """
query ($cursor: String) {
  products(first: 100, after: $cursor, query: "status:active") {
    pageInfo {
      hasNextPage
      endCursor
    }
    edges {
      node {
        id
        title
        tags
        createdAt
        totalInventory
        featuredImage { url }
      }
    }
  }
}
"""


def fetch_all_products(token, limit=None):
    products = []
    cursor = None
    page = 0

    while True:
        data = graphql(PRODUCTS_QUERY, {"cursor": cursor}, token)
        edges = data["products"]["edges"]
        page_info = data["products"]["pageInfo"]

        for edge in edges:
            products.append(edge["node"])
            if limit and len(products) >= limit:
                print(f"  Reached limit of {limit} products")
                return products

        page += 1
        count = len(products)
        if page % 10 == 0:
            print(f"  Page {page}: {count} products...")

        if not page_info["hasNextPage"]:
            break
        cursor = page_info["endCursor"]

    print(f"  Fetched {len(products)} products in {page} pages")
    return products


# ─── ONLINE-READY CHECK ──────────────────────────────────────────────────────

def is_online_ready(product, cutoff_date):
    """Check if a product qualifies for online sale."""
    # Must have image
    if not product.get("featuredImage"):
        return False, "no_image"

    # Must have 5+ inventory
    inventory = product.get("totalInventory", 0) or 0
    if inventory < MIN_INVENTORY:
        return False, "low_inventory"

    # Must be created in last 12 months
    try:
        created = datetime.fromisoformat(product["createdAt"].replace("Z", "+00:00"))
        if created < cutoff_date:
            return False, "too_old"
    except (ValueError, KeyError):
        return False, "no_date"

    return True, "ok"


# ─── TAGGING MUTATIONS ──────────────────────────────────────────────────────

TAGS_ADD_MUTATION = """
mutation tagsAdd($id: ID!, $tags: [String!]!) {
  tagsAdd(id: $id, tags: $tags) {
    node { ... on Product { id tags } }
    userErrors { field message }
  }
}
"""

TAGS_REMOVE_MUTATION = """
mutation tagsRemove($id: ID!, $tags: [String!]!) {
  tagsRemove(id: $id, tags: $tags) {
    node { ... on Product { id tags } }
    userErrors { field message }
  }
}
"""


def add_tag(product_id, token):
    data = graphql(TAGS_ADD_MUTATION, {"id": product_id, "tags": [TAG]}, token)
    errors = data["tagsAdd"]["userErrors"]
    if errors:
        return False, errors
    return True, None


def remove_tag(product_id, token):
    data = graphql(TAGS_REMOVE_MUTATION, {"id": product_id, "tags": [TAG]}, token)
    errors = data["tagsRemove"]["userErrors"]
    if errors:
        return False, errors
    return True, None


# ─── SMART COLLECTION ───────────────────────────────────────────────────────

def ensure_smart_collection(token):
    """Create 'All Online Products' smart collection if it doesn't exist."""
    page_url = f"/smart_collections.json?title=All+Online+Products&limit=1"
    try:
        result = rest_request("GET", page_url, token=token)
        collections = result.get("smart_collections", [])
        if collections:
            coll = collections[0]
            print(f"  Smart collection already exists: {coll['title']} (id={coll['id']})")
            return coll["id"]
    except Exception as e:
        print(f"  Warning checking collections: {e}")

    body = {
        "smart_collection": {
            "title": "All Online Products",
            "rules": [
                {
                    "column": "tag",
                    "relation": "equals",
                    "condition": "online",
                }
            ],
        }
    }
    result = rest_request("POST", "/smart_collections.json", body=body, token=token)
    coll = result["smart_collection"]
    print(f"  Created smart collection: {coll['title']} (id={coll['id']})")
    return coll["id"]


# ─── MAIN ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Tag online-ready products (last 12mo, 5+ inventory, has image)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be tagged/untagged without making changes",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process only first N products",
    )
    parser.add_argument(
        "--skip-collection",
        action="store_true",
        help="Skip creating the smart collection",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=MAX_AGE_DAYS,
        help=f"Max age in days (default: {MAX_AGE_DAYS})",
    )
    parser.add_argument(
        "--min-inventory",
        type=int,
        default=MIN_INVENTORY,
        help=f"Min inventory units (default: {MIN_INVENTORY})",
    )
    args = parser.parse_args()

    cutoff_date = datetime.now(timezone.utc) - timedelta(days=args.max_age_days)
    print(f"Online-ready rules:")
    print(f"  Created after:  {cutoff_date.strftime('%Y-%m-%d')}")
    print(f"  Min inventory:  {args.min_inventory}")
    print(f"  Must have image: yes")

    # ── Auth
    print("\nAuthenticating...")
    token = get_oauth_token()
    print("  Got access token")

    # ── Fetch all active products from Shopify
    print("\nFetching active products...")
    products = fetch_all_products(token, limit=args.limit)
    total = len(products)
    print(f"  Total active products: {total}")

    # ── Classify each product
    print("\nClassifying products...")
    to_add = []      # qualifies, missing "online" tag
    to_remove = []   # doesn't qualify, has "online" tag
    already_tagged = 0
    already_excluded = 0

    # Track exclusion reasons
    reasons = {"no_image": 0, "low_inventory": 0, "too_old": 0, "no_date": 0}

    for p in products:
        has_tag = TAG in [t.lower() for t in p["tags"]]
        qualifies, reason = is_online_ready(p, cutoff_date)

        if qualifies:
            if has_tag:
                already_tagged += 1
            else:
                to_add.append(p)
        else:
            reasons[reason] += 1
            if has_tag:
                to_remove.append(p)
            else:
                already_excluded += 1

    online_total = already_tagged + len(to_add)
    print(f"  Online-ready:       {online_total}")
    print(f"    Already tagged:   {already_tagged}")
    print(f"    Need tag added:   {len(to_add)}")
    print(f"  Excluded:           {total - online_total}")
    print(f"    Already excluded: {already_excluded}")
    print(f"    Need tag removed: {len(to_remove)}")
    print(f"  Exclusion reasons:")
    print(f"    Too old:          {reasons['too_old']}")
    print(f"    Low inventory:    {reasons['low_inventory']}")
    print(f"    No image:         {reasons['no_image']}")

    if args.dry_run:
        print("\n── DRY RUN ── No changes will be made.\n")
        if to_add:
            print(f"Would ADD '{TAG}' tag to {len(to_add)} products:")
            for p in to_add[:20]:
                inv = p.get("totalInventory", 0) or 0
                print(f"  + [inv:{inv:3d}] {p['title']}")
            if len(to_add) > 20:
                print(f"  ... and {len(to_add) - 20} more")
        if to_remove:
            print(f"\nWould REMOVE '{TAG}' tag from {len(to_remove)} products:")
            for p in to_remove[:20]:
                inv = p.get("totalInventory", 0) or 0
                print(f"  - [inv:{inv:3d}] {p['title']}")
            if len(to_remove) > 20:
                print(f"  ... and {len(to_remove) - 20} more")

        print(f"\n── Summary (dry run) ──")
        print(f"  Online collection will have: {online_total} products")
        return

    # ── Apply tags
    added_ok = 0
    added_fail = 0
    removed_ok = 0
    removed_fail = 0

    all_ops = []
    for p in to_add:
        all_ops.append(("add", p))
    for p in to_remove:
        all_ops.append(("remove", p))

    if all_ops:
        print(f"\nApplying tag changes ({len(all_ops)} operations, {PARALLEL_WORKERS} workers)...")
        completed = 0

        def do_op(op_type, product):
            if op_type == "add":
                return op_type, product, add_tag(product["id"], token)
            else:
                return op_type, product, remove_tag(product["id"], token)

        with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as pool:
            futures = {
                pool.submit(do_op, op_type, p): (op_type, p)
                for op_type, p in all_ops
            }

            for future in as_completed(futures):
                completed += 1
                try:
                    op_type, product, (success, errors) = future.result()
                    if success:
                        if op_type == "add":
                            added_ok += 1
                        else:
                            removed_ok += 1
                    else:
                        if op_type == "add":
                            added_fail += 1
                        else:
                            removed_fail += 1
                        print(f"  ERROR {op_type} {product['title']}: {errors}")
                except Exception as e:
                    op_type, product = futures[future]
                    if op_type == "add":
                        added_fail += 1
                    else:
                        removed_fail += 1
                    print(f"  EXCEPTION {op_type} {product['title']}: {e}")

                if completed % 200 == 0:
                    print(f"  Progress: {completed}/{len(all_ops)} operations complete")

        print(f"  Done: {completed}/{len(all_ops)} operations")
    else:
        print("\nNo tag changes needed.")

    # ── Smart collection
    if not args.skip_collection:
        print("\nEnsuring smart collection...")
        try:
            ensure_smart_collection(token)
        except Exception as e:
            print(f"  ERROR creating smart collection: {e}")
    else:
        print("\nSkipping smart collection (--skip-collection)")

    # ── Summary
    print("\n══════════════════════════════════════")
    print("  SUMMARY")
    print("══════════════════════════════════════")
    print(f"  Total products:     {total}")
    print(f"  Online collection:  {online_total}")
    print(f"  Tags added:         {added_ok}" + (f" ({added_fail} failed)" if added_fail else ""))
    print(f"  Tags removed:       {removed_ok}" + (f" ({removed_fail} failed)" if removed_fail else ""))
    print("══════════════════════════════════════")


if __name__ == "__main__":
    main()
