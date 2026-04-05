#!/usr/bin/env python3
"""
Sync TikTok Shop channel availability in Shopify.
Only online-tagged products get published to TikTok. Everything else gets unpublished.
"""

import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import os
from shopify_auth import get_oauth_token, graphql_request as shopify_graphql

TIKTOK_PUB_ID = os.environ.get(
    "TIKTOK_PUBLICATION_ID", "gid://shopify/Publication/87317119136"
)


def fetch_all_products(token):
    """Fetch all active products with their tags and TikTok publication status."""
    products = []
    cursor = None

    while True:
        after = f', after: "{cursor}"' if cursor else ''
        query = """{
          products(first: 250, query: "status:active"%s) {
            edges {
              node {
                id
                title
                tags
                publishedOnPublication(publicationId: "%s")
              }
              cursor
            }
            pageInfo { hasNextPage }
          }
        }""" % (after, TIKTOK_PUB_ID)

        result = shopify_graphql(query, token=token)
        edges = result["data"]["products"]["edges"]

        for edge in edges:
            node = edge["node"]
            products.append({
                "id": node["id"],
                "title": node["title"],
                "tags": [t.lower() for t in node.get("tags", [])],
                "published_tiktok": node["publishedOnPublication"],
            })

        if len(products) % 2500 == 0:
            print(f"  Fetched {len(products)} products...")

        if not result["data"]["products"]["pageInfo"]["hasNextPage"]:
            break
        cursor = edges[-1]["cursor"]
        time.sleep(0.1)

    return products


def publish_product(gid, token):
    """Publish a product to TikTok channel."""
    mutation = """mutation publishProduct($id: ID!, $input: [PublicationInput!]!) {
      publishablePublish(id: $id, input: $input) {
        userErrors { field message }
      }
    }"""
    result = shopify_graphql(mutation, {
        "id": gid,
        "input": [{"publicationId": TIKTOK_PUB_ID}]
    }, token)
    errors = result.get("data", {}).get("publishablePublish", {}).get("userErrors", [])
    return len(errors) == 0, str(errors) if errors else None


def unpublish_product(gid, token):
    """Unpublish a product from TikTok channel."""
    mutation = """mutation unpublishProduct($id: ID!, $input: [PublicationInput!]!) {
      publishableUnpublish(id: $id, input: $input) {
        userErrors { field message }
      }
    }"""
    result = shopify_graphql(mutation, {
        "id": gid,
        "input": [{"publicationId": TIKTOK_PUB_ID}]
    }, token)
    errors = result.get("data", {}).get("publishableUnpublish", {}).get("userErrors", [])
    return len(errors) == 0, str(errors) if errors else None


def main():
    dry_run = "--dry-run" in sys.argv

    print("Getting Shopify API token...")
    token = get_oauth_token()

    print("Fetching all active products...")
    products = fetch_all_products(token)
    print(f"Total active products: {len(products)}")

    # Classify
    to_publish = []    # online-tagged but NOT on TikTok
    to_unpublish = []  # NOT online-tagged but IS on TikTok
    already_correct = 0

    for p in products:
        is_online = "online" in p["tags"]
        on_tiktok = p["published_tiktok"]

        if is_online and not on_tiktok:
            to_publish.append(p)
        elif not is_online and on_tiktok:
            to_unpublish.append(p)
        else:
            already_correct += 1

    print(f"\nAlready correct: {already_correct}")
    print(f"Need to PUBLISH to TikTok: {len(to_publish)}")
    print(f"Need to UNPUBLISH from TikTok: {len(to_unpublish)}")

    if not to_publish and not to_unpublish:
        print("\nNothing to do!")
        return

    if dry_run:
        print("\nDRY RUN — no changes made.")
        if to_publish:
            print(f"\nWould publish (first 10):")
            for p in to_publish[:10]:
                print(f"  + {p['title']}")
        if to_unpublish:
            print(f"\nWould unpublish (first 10):")
            for p in to_unpublish[:10]:
                print(f"  - {p['title']}")
        return

    # Execute changes
    pub_ok = pub_err = 0
    unpub_ok = unpub_err = 0

    print(f"\nPublishing {len(to_publish)} products to TikTok...")
    for i, p in enumerate(to_publish):
        ok, err = publish_product(p["id"], token)
        if ok:
            pub_ok += 1
        else:
            pub_err += 1
            print(f"  ERR publish: {p['title'][:40]} — {err}")
        if (i + 1) % 100 == 0:
            print(f"  Published: {pub_ok}/{i+1}")
        time.sleep(0.05)

    print(f"\nUnpublishing {len(to_unpublish)} products from TikTok...")
    for i, p in enumerate(to_unpublish):
        ok, err = unpublish_product(p["id"], token)
        if ok:
            unpub_ok += 1
        else:
            unpub_err += 1
            print(f"  ERR unpublish: {p['title'][:40]} — {err}")
        if (i + 1) % 500 == 0:
            print(f"  Unpublished: {unpub_ok}/{i+1}")
        time.sleep(0.05)

    print(f"\n══════════════════════════════════════")
    print(f"  SUMMARY")
    print(f"══════════════════════════════════════")
    print(f"  Published to TikTok:     {pub_ok} (errors: {pub_err})")
    print(f"  Unpublished from TikTok: {unpub_ok} (errors: {unpub_err})")
    print(f"══════════════════════════════════════")


if __name__ == "__main__":
    main()
