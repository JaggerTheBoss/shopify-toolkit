#!/usr/bin/env python3
"""
Embed all active products for AI-powered search.
Generates vector embeddings from product title + tags + type.
Stores index as numpy + JSON for the search API.
"""

import json
import time
import urllib.request
from datetime import datetime, timezone
import numpy as np
from fastembed import TextEmbedding

import sys
from pathlib import Path

# Add scripts/ to path for shared auth module
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from shopify_auth import get_oauth_token, graphql_request as shopify_graphql

INDEX_DIR = str(Path(__file__).resolve().parent)
EMBEDDINGS_FILE = f"{INDEX_DIR}/embeddings.npy"
PRODUCTS_FILE = f"{INDEX_DIR}/products_index.json"


def fetch_all_active_products(token):
    """Fetch all active products with title, tags, type, handle, image, price, variants."""
    products = []
    cursor = None

    while True:
        after = f', after: "{cursor}"' if cursor else ""
        query = """
        {
          products(first: 100, query: "status:active"%s) {
            edges {
              cursor
              node {
                id
                title
                handle
                productType
                tags
                createdAt
                updatedAt
                totalInventory
                featuredImage { url }
                variants(first: 1) {
                  edges {
                    node {
                      price
                      compareAtPrice
                    }
                  }
                }
              }
            }
            pageInfo { hasNextPage }
          }
        }
        """ % after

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
                "updated_at": node.get("updatedAt", ""),
                "image_url": (node.get("featuredImage") or {}).get("url", ""),
                "price": variant.get("price", "0"),
                "compare_at_price": variant.get("compareAtPrice"),
                "inventory": node.get("totalInventory", 0),
            })
            cursor = edge["cursor"]

        has_next = result.get("data", {}).get("products", {}).get("pageInfo", {}).get("hasNextPage", False)
        if not has_next:
            break

        time.sleep(0.3)
        print(f"  Fetched {len(products)} products...")

    return products


def is_dead_or_ghost(product):
    """Filter out dead/ghost products from search index.
    Dead: 0 inventory, 6+ months old.
    Ghost: 1-2 units, 1yr+ old, untouched 90+ days.
    """
    now = datetime.now(timezone.utc)
    inventory = product.get("inventory", 0) or 0

    try:
        created = datetime.fromisoformat(product["created_at"].replace("Z", "+00:00"))
        age_days = (now - created).days
    except (ValueError, KeyError):
        age_days = 0

    try:
        updated = datetime.fromisoformat(product["updated_at"].replace("Z", "+00:00"))
        days_since_update = (now - updated).days
    except (ValueError, KeyError):
        days_since_update = 0

    # Dead: 0 inventory, older than 6 months
    if inventory <= 0 and age_days >= 180:
        return True

    # Ghost: 1-2 units, older than 1 year, untouched 90+ days
    if inventory <= 2 and age_days >= 365 and days_since_update >= 90:
        return True

    # No image — exclude until image is added
    if not product.get("image_url"):
        return True

    return False


def build_search_text(product):
    """Build the text to embed for a product — title + type + tags."""
    parts = [product["title"]]
    if product["product_type"]:
        parts.append(product["product_type"])
    if product["tags"]:
        parts.append(" ".join(product["tags"][:20]))
    return " ".join(parts)


def main():
    print("Getting Shopify API token...")
    token = get_oauth_token()

    print("Fetching all active products...")
    all_products = fetch_all_active_products(token)
    print(f"Total active products: {len(all_products)}")

    # Filter out dead/ghost products
    products = [p for p in all_products if not is_dead_or_ghost(p)]
    dead_count = len(all_products) - len(products)
    print(f"Filtered out {dead_count} dead/ghost products → {len(products)} in search index")

    print("Loading embedding model...")
    model = TextEmbedding("BAAI/bge-small-en-v1.5")

    print("Building search texts...")
    texts = [build_search_text(p) for p in products]

    print(f"Embedding {len(texts)} products...")
    start = time.time()
    embeddings = np.array(list(model.embed(texts)))
    elapsed = time.time() - start
    print(f"Embedded in {elapsed:.1f}s — shape: {embeddings.shape}")

    # Normalize for cosine similarity (dot product on normalized = cosine)
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    embeddings = embeddings / norms

    # Save
    np.save(EMBEDDINGS_FILE, embeddings)
    print(f"Saved embeddings to {EMBEDDINGS_FILE}")

    # Save product index (without embeddings — just metadata for search results)
    with open(PRODUCTS_FILE, "w") as f:
        json.dump(products, f)
    print(f"Saved product index to {PRODUCTS_FILE} ({len(products)} products)")

    # Quick test
    print("\n--- Quick test ---")
    query_emb = np.array(list(model.embed(["cute going out dress"])))[0]
    query_emb = query_emb / np.linalg.norm(query_emb)
    scores = embeddings @ query_emb
    top_idx = np.argsort(scores)[::-1][:5]
    for i in top_idx:
        print(f"  {scores[i]:.3f} | {products[i]['title']}")


if __name__ == "__main__":
    main()
