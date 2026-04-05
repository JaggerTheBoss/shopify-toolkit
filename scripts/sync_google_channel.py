#!/usr/bin/env python3
"""
Sync Google & YouTube channel: only online-tagged products should be published.

Uses the "online" tag as source of truth (set by tag_online_products.py).
- Products WITH "online" tag → published to Google & YouTube
- Products WITHOUT "online" tag → unpublished from Google & YouTube
"""

import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# ─── CONFIG ──────────────────────────────────────────────────────────────────
from shopify_auth import (
    get_oauth_token,
    graphql_request_strict as graphql,
)

TAG = "online"

# Publication IDs (from Shopify GraphQL — find yours with: { publications(first:10) { edges { node { id name } } } })
GOOGLE_PUB_ID = os.environ.get(
    "GOOGLE_PUBLICATION_ID", "gid://shopify/Publication/5168594971"
)

PARALLEL_WORKERS = 10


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
        publishedOnPublication(publicationId: "%s")
      }
    }
  }
}
""" % GOOGLE_PUB_ID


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
        print(f"  Page {page}: fetched {len(edges)} products ({count} total)")

        if not page_info["hasNextPage"]:
            break
        cursor = page_info["endCursor"]

    return products


# ─── PUBLISH/UNPUBLISH MUTATIONS ─────────────────────────────────────────────

PUBLISH_MUTATION = """
mutation publishablePublish($id: ID!, $input: [PublicationInput!]!) {
  publishablePublish(id: $id, input: $input) {
    publishable { ... on Product { id } }
    userErrors { field message }
  }
}
"""

UNPUBLISH_MUTATION = """
mutation publishableUnpublish($id: ID!, $input: [PublicationInput!]!) {
  publishableUnpublish(id: $id, input: $input) {
    publishable { ... on Product { id } }
    userErrors { field message }
  }
}
"""


def publish_to_google(product_id, token):
    variables = {
        "id": product_id,
        "input": [{"publicationId": GOOGLE_PUB_ID}]
    }
    data = graphql(PUBLISH_MUTATION, variables, token)
    errors = data["publishablePublish"]["userErrors"]
    if errors:
        return False, errors
    return True, None


def unpublish_from_google(product_id, token):
    variables = {
        "id": product_id,
        "input": [{"publicationId": GOOGLE_PUB_ID}]
    }
    data = graphql(UNPUBLISH_MUTATION, variables, token)
    errors = data["publishableUnpublish"]["userErrors"]
    if errors:
        return False, errors
    return True, None


# ─── MAIN ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Sync Google & YouTube channel — only online-ready products"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be published/unpublished without making changes",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process only first N products",
    )
    parser.add_argument(
        "--unpublish-only",
        action="store_true",
        help="Only unpublish non-online products (don't publish missing ones)",
    )
    parser.add_argument(
        "--publish-only",
        action="store_true",
        help="Only publish online products that are missing from Google",
    )
    args = parser.parse_args()

    # ── Auth
    print("Authenticating...")
    token = get_oauth_token()
    print("  Got access token")

    # ── Fetch all active products with Google publication status
    print("\nFetching active products (with Google pub status)...")
    products = fetch_all_products(token, limit=args.limit)
    total = len(products)
    print(f"  Total active products fetched: {total}")

    # ── Classify based on "online" tag
    print("\nClassifying products...")
    to_publish = []     # has "online" tag, NOT on Google
    to_unpublish = []   # no "online" tag, IS on Google
    already_correct = 0

    for p in products:
        has_tag = TAG in [t.lower() for t in p.get("tags", [])]
        on_google = p["publishedOnPublication"]

        if has_tag and on_google:
            already_correct += 1
        elif has_tag and not on_google:
            to_publish.append(p)
        elif not has_tag and on_google:
            to_unpublish.append(p)
        else:
            already_correct += 1  # no tag, not on google = correct

    print(f"  Already correct: {already_correct}")
    print(f"  Need to PUBLISH to Google: {len(to_publish)}")
    print(f"  Need to UNPUBLISH from Google: {len(to_unpublish)}")

    if args.dry_run:
        print("\n── DRY RUN ── No changes will be made.\n")
        if to_unpublish:
            print(f"Would UNPUBLISH {len(to_unpublish)} products from Google:")
            for p in to_unpublish[:20]:
                print(f"  - {p['title']}")
            if len(to_unpublish) > 20:
                print(f"  ... and {len(to_unpublish) - 20} more")
        if to_publish:
            print(f"\nWould PUBLISH {len(to_publish)} products to Google:")
            for p in to_publish[:20]:
                print(f"  + {p['title']}")
            if len(to_publish) > 20:
                print(f"  ... and {len(to_publish) - 20} more")

        print("\n── Summary (dry run) ──")
        print(f"  Total products:      {total}")
        print(f"  Already correct:     {already_correct}")
        print(f"  Would publish:       {len(to_publish)}")
        print(f"  Would unpublish:     {len(to_unpublish)}")
        return

    # ── Apply changes
    all_ops = []
    if not args.unpublish_only:
        for p in to_publish:
            all_ops.append(("publish", p))
    if not args.publish_only:
        for p in to_unpublish:
            all_ops.append(("unpublish", p))

    pub_ok = 0
    pub_fail = 0
    unpub_ok = 0
    unpub_fail = 0

    if all_ops:
        print(f"\nApplying changes ({len(all_ops)} operations, {PARALLEL_WORKERS} workers)...")
        completed = 0

        def do_op(op_type, product):
            if op_type == "publish":
                return op_type, product, publish_to_google(product["id"], token)
            else:
                return op_type, product, unpublish_from_google(product["id"], token)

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
                        if op_type == "publish":
                            pub_ok += 1
                        else:
                            unpub_ok += 1
                    else:
                        if op_type == "publish":
                            pub_fail += 1
                        else:
                            unpub_fail += 1
                        print(f"  ERROR {op_type} {product['title'][:50]}: {errors}")
                except Exception as e:
                    op_type, product = futures[future]
                    if op_type == "publish":
                        pub_fail += 1
                    else:
                        unpub_fail += 1
                    print(f"  EXCEPTION {op_type} {product['title'][:50]}: {e}")

                if completed % 500 == 0:
                    print(f"  Progress: {completed}/{len(all_ops)} operations complete")

        print(f"  Done: {completed}/{len(all_ops)} operations")
    else:
        print("\nNo changes needed — Google channel is in sync!")

    # ── Summary
    print("\n══════════════════════════════════════")
    print("  SUMMARY")
    print("══════════════════════════════════════")
    print(f"  Total products:     {total}")
    print(f"  Already correct:    {already_correct}")
    print(f"  Published:          {pub_ok}" + (f" ({pub_fail} failed)" if pub_fail else ""))
    print(f"  Unpublished:        {unpub_ok}" + (f" ({unpub_fail} failed)" if unpub_fail else ""))
    print("══════════════════════════════════════")


if __name__ == "__main__":
    main()
