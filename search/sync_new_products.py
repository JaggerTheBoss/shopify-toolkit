#!/usr/bin/env python3
"""
Sync new/updated products into the search index.
Run via cron every hour, or trigger manually after bulk changes.
Fetches products updated since last sync, embeds them, merges into index.
"""

import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta

import numpy as np
from fastembed import TextEmbedding

from pathlib import Path

# Add scripts/ to path for shared auth module
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from shopify_auth import get_oauth_token, graphql_request as shopify_graphql

INDEX_DIR = str(Path(__file__).resolve().parent)
EMBEDDINGS_FILE = f"{INDEX_DIR}/embeddings.npy"
PRODUCTS_FILE = f"{INDEX_DIR}/products_index.json"
LAST_SYNC_FILE = f"{INDEX_DIR}/.last_sync"


def fetch_updated_products(token, since):
    """Fetch products updated since a given datetime."""
    products = []
    cursor = None
    since_str = since.strftime("%Y-%m-%dT%H:%M:%SZ")

    while True:
        after = f', after: "{cursor}"' if cursor else ""
        query = """
        {
          products(first: 100, query: "status:active updated_at:>%s"%s) {
            edges {
              cursor
              node {
                id
                title
                handle
                productType
                tags
                createdAt
                featuredImage { url }
                variants(first: 1) {
                  edges {
                    node {
                      price
                      compareAtPrice
                      inventoryQuantity
                    }
                  }
                }
              }
            }
            pageInfo { hasNextPage }
          }
        }
        """ % (since_str, after)

        result = shopify_graphql(query, token=token)
        edges = result.get("data", {}).get("products", {}).get("edges", [])

        for edge in edges:
            node = edge["node"]
            variant = {}
            v_edges = node.get("variants", {}).get("edges", [])
            if v_edges:
                variant = v_edges[0]["node"]

            products.append({
                "id": node["id"].split("/")[-1],
                "gid": node["id"],
                "title": node["title"],
                "handle": node["handle"],
                "product_type": node.get("productType", ""),
                "tags": node.get("tags", []),
                "created_at": node.get("createdAt", ""),
                "image_url": (node.get("featuredImage") or {}).get("url", ""),
                "price": variant.get("price", "0"),
                "compare_at_price": variant.get("compareAtPrice"),
                "inventory": variant.get("inventoryQuantity", 0),
            })
            cursor = edge["cursor"]

        has_next = result.get("data", {}).get("products", {}).get("pageInfo", {}).get("hasNextPage", False)
        if not has_next:
            break
        time.sleep(0.3)

    return products


def build_search_text(product):
    parts = [product["title"]]
    if product["product_type"]:
        parts.append(product["product_type"])
    if product["tags"]:
        parts.append(" ".join(product["tags"][:20]))
    return " ".join(parts)


def get_last_sync():
    try:
        with open(LAST_SYNC_FILE) as f:
            return datetime.fromisoformat(f.read().strip())
    except (FileNotFoundError, ValueError):
        return datetime.now(timezone.utc) - timedelta(hours=24)


def save_last_sync():
    with open(LAST_SYNC_FILE, "w") as f:
        f.write(datetime.now(timezone.utc).isoformat())


def main():
    full = "--full" in sys.argv

    if full:
        print("Full re-index requested. Running embed_products.py...")
        os.system(f"python3 {INDEX_DIR}/embed_products.py")
        save_last_sync()
        return

    since = get_last_sync()
    print(f"Syncing products updated since {since.isoformat()}")

    token = get_oauth_token()
    updated = fetch_updated_products(token, since)
    print(f"Found {len(updated)} updated products")

    if not updated:
        save_last_sync()
        print("Nothing to sync.")
        return

    # Load existing index
    embeddings = np.load(EMBEDDINGS_FILE)
    with open(PRODUCTS_FILE) as f:
        products = json.load(f)

    # Build ID → index map
    id_to_idx = {p["id"]: i for i, p in enumerate(products)}

    # Filter: skip products with no image, no inventory + old, or ghost
    eligible = [p for p in updated if p.get("image_url") and (p.get("inventory", 0) or 0) > 0]
    skipped_no_image = sum(1 for p in updated if not p.get("image_url"))
    skipped_dead = len(updated) - len(eligible) - skipped_no_image
    print(f"Eligible: {len(eligible)}, Skipped (no image): {skipped_no_image}, Skipped (dead): {skipped_dead}")

    if not eligible:
        save_last_sync()
        print("No eligible products to sync.")
        return

    # Embed new/updated products
    model = TextEmbedding("BAAI/bge-small-en-v1.5")
    new_texts = [build_search_text(p) for p in eligible]
    new_embeddings = np.array(list(model.embed(new_texts)))
    norms = np.linalg.norm(new_embeddings, axis=1, keepdims=True)
    new_embeddings = new_embeddings / norms

    added = 0
    replaced = 0
    for i, product in enumerate(eligible):
        pid = product["id"]
        if pid in id_to_idx:
            # Replace existing
            idx = id_to_idx[pid]
            products[idx] = product
            embeddings[idx] = new_embeddings[i]
            replaced += 1
        else:
            # Append new
            products.append(product)
            embeddings = np.vstack([embeddings, new_embeddings[i:i+1]])
            added += 1

    # Save updated index
    np.save(EMBEDDINGS_FILE, embeddings)
    with open(PRODUCTS_FILE, "w") as f:
        json.dump(products, f)
    save_last_sync()

    print(f"Synced! Added: {added}, Updated: {replaced}, Total: {len(products)}")

    # Notify search server to reload
    try:
        req = urllib.request.Request("http://localhost:8877/reindex", method="POST")
        urllib.request.urlopen(req, timeout=5)
        print("Search server reindexed.")
    except Exception:
        print("Search server not running — will load new index on next start.")


if __name__ == "__main__":
    main()
