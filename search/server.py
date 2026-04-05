#!/usr/bin/env python3
"""
AI-powered product search API for GotTheLook.
Loads pre-computed embeddings, handles search queries with semantic matching.
Boosts new products and in-stock items in ranking.
"""

import json
import os
import time
from datetime import datetime, timezone

import numpy as np
from fastembed import TextEmbedding
from flask import Flask, jsonify, request
from flask_cors import CORS

INDEX_DIR = os.path.dirname(os.path.abspath(__file__))
EMBEDDINGS_FILE = f"{INDEX_DIR}/embeddings.npy"
PRODUCTS_FILE = f"{INDEX_DIR}/products_index.json"

app = Flask(__name__)
CORS(app)  # Allow cross-origin from Shopify storefront

# ─── GLOBALS (loaded once on startup) ────────────────────────────────────────
model = None
embeddings = None
products = None


def load_index():
    global model, embeddings, products
    print("Loading embedding model...")
    model = TextEmbedding("BAAI/bge-small-en-v1.5")
    print("Loading product embeddings...")
    embeddings = np.load(EMBEDDINGS_FILE)
    with open(PRODUCTS_FILE) as f:
        products = json.load(f)
    print(f"Loaded {len(products)} products, embeddings shape: {embeddings.shape}")


def recency_boost(created_at, max_boost=0.15):
    """Boost newer products. Max boost for products < 7 days old, decays over 90 days."""
    if not created_at:
        return 0.0
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        age_days = (datetime.now(timezone.utc) - created).days
        if age_days < 7:
            return max_boost
        elif age_days < 90:
            return max_boost * (1 - age_days / 90)
        return 0.0
    except (ValueError, TypeError):
        return 0.0


def inventory_penalty(inventory):
    """Penalize out-of-stock items."""
    if inventory is not None and inventory <= 0:
        return -0.3
    return 0.0


@app.route("/search", methods=["GET"])
def search():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify({"products": [], "query": ""})

    limit = min(int(request.args.get("limit", 20)), 50)

    # Embed the query
    query_emb = np.array(list(model.embed([q])))[0]
    query_emb = query_emb / np.linalg.norm(query_emb)

    # Cosine similarity
    scores = embeddings @ query_emb

    # Apply boosts
    boosted_scores = np.copy(scores)
    for i in range(len(products)):
        boosted_scores[i] += recency_boost(products[i].get("created_at"))
        boosted_scores[i] += inventory_penalty(products[i].get("inventory"))

    # Top results
    top_idx = np.argsort(boosted_scores)[::-1][:limit]

    results = []
    for i in top_idx:
        if scores[i] < 0.2:  # minimum relevance threshold
            continue
        p = products[i]
        results.append({
            "id": p["id"],
            "title": p["title"],
            "handle": p["handle"],
            "url": f"/products/{p['handle']}",
            "image_url": p.get("image_url", ""),
            "price": p.get("price", "0"),
            "compare_at_price": p.get("compare_at_price"),
            "product_type": p.get("product_type", ""),
            "score": float(boosted_scores[i]),
        })

    return jsonify({"products": results, "query": q})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "products_indexed": len(products) if products else 0,
        "embedding_dim": embeddings.shape[1] if embeddings is not None else 0,
    })


@app.route("/reindex", methods=["POST"])
def reindex():
    """Reload embeddings and product index from disk."""
    load_index()
    return jsonify({"status": "reindexed", "products": len(products)})


if __name__ == "__main__":
    load_index()
    app.run(host="0.0.0.0", port=8877, debug=False)
