#!/usr/bin/env python3
"""
Phase 3: PLT-style title rework using Claude vision.
- Fetches product image URLs from Shopify Admin API (direct HTTP)
- Sends image + product data to Claude in parallel
- Generates PrettyLittleThing-style descriptive titles
- Pushes updated titles via GraphQL (parallel)
"""

import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import anthropic

from shopify_auth import get_oauth_token, graphql_request as shopify_graphql

# ─── CONFIG ──────────────────────────────────────────────────────────────────
CATEGORIES_FILE = "/tmp/product_categories.json"
PROGRESS_FILE = "/tmp/restyle_progress.json"
CLAUDE_MODEL = "claude-sonnet-4-6"
PARALLEL_WORKERS = 20

# ─── PROMPTS ─────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are a product title writer for a women's fashion e-commerce store competing with PrettyLittleThing and Fashion Nova.

Your job: Write a single product title that combines personality with search-friendly details.

Pattern: [Short Catchy Name OR Color] [Descriptive Details] [Product Type]

Examples of GOOD titles:
- "Coral Sunset Orange Print Crop Top Wide Leg Pants Set"
- "Sweet Cherry Black Embroidered Baseball Cap"
- "Black Pointed Toe Stiletto Heels"
- "Champagne Satin Lace-Up Corset Bustier Top"
- "Midnight Glam Rhinestone Mini Crossbody Bag"
- "Dark Wash Low Rise Baggy Jeans"
- "Nude Mesh Ruched Bodycon Mini Dress"

Rules:
- Max 50 characters (STRICT — mobile product cards truncate after this)
- If the current title has a catchy/creative name (like "Coral Sunset", "Sweet Cherry"), KEEP IT but keep details tight
- If the current title is generic (like "Belt", "Top", "Shoe"), replace entirely with color + descriptive terms
- Front-load the most important words — they show first on mobile
- Be specific but concise: "Stiletto Heels" not "Heels", but don't repeat words (never say "Belt" twice)
- Fix inaccurate terms (e.g., "Performance Cap" → "Baseball Cap")
- No quotes, no special characters, no emojis
- Return ONLY the title, nothing else"""


def fetch_product_details(product_ids, token):
    """Fetch product details including image URLs via GraphQL bulk query."""
    products = []
    for i in range(0, len(product_ids), 50):
        batch = product_ids[i:i+50]
        gids = [f'"gid://shopify/Product/{pid}"' for pid in batch]
        query = """
        {
          nodes(ids: [%s]) {
            ... on Product {
              id
              title
              productType
              tags
              featuredImage {
                url
                altText
              }
              variants(first: 5) {
                edges {
                  node {
                    title
                    selectedOptions {
                      name
                      value
                    }
                  }
                }
              }
            }
          }
        }
        """ % ", ".join(gids)

        result = shopify_graphql(query, token=token)
        nodes = result.get("data", {}).get("nodes", [])
        for node in nodes:
            if node and node.get("id"):
                products.append(node)

        if (i + 50) < len(product_ids):
            time.sleep(0.2)

    return products


def get_variant_colors(product):
    colors = set()
    for edge in product.get("variants", {}).get("edges", []):
        for opt in edge["node"].get("selectedOptions", []):
            if opt["name"].lower() in ("color", "colour"):
                colors.add(opt["value"])
    return list(colors)


def generate_title(client, product, image_url=None):
    colors = get_variant_colors(product)
    tags = product.get("tags", [])

    user_msg = f"""Current title: {product['title']}
Product type: {product.get('productType', 'Unknown')}
Colors available: {', '.join(colors) if colors else 'Unknown'}
Tags: {', '.join(tags[:10]) if tags else 'None'}

Write a PrettyLittleThing-style product title for this item."""

    messages_content = []
    if image_url:
        messages_content.append({
            "type": "image",
            "source": {"type": "url", "url": image_url},
        })
    messages_content.append({"type": "text", "text": user_msg})

    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=100,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": messages_content}],
    )

    title = response.content[0].text.strip().strip('"\'')
    if len(title) > 50:
        title = title[:47].rsplit(" ", 1)[0] + "..."
    return title


def process_product(client, product, token, dry_run=False):
    """Generate title + push to Shopify for one product."""
    gid = product["id"]
    old_title = product["title"]
    image_url = (product.get("featuredImage") or {}).get("url")

    mutation = """mutation productUpdate($input: ProductInput!) {
      productUpdate(input: $input) { product { id title } userErrors { field message } }
    }"""

    for attempt in range(8):
        try:
            new_title = generate_title(client, product, image_url)

            if not dry_run:
                result = shopify_graphql(mutation, {"input": {"id": gid, "title": new_title}}, token)
                user_errors = result.get("data", {}).get("productUpdate", {}).get("userErrors", [])
                if user_errors:
                    return gid, old_title, new_title, f"SHOPIFY: {user_errors}"

            return gid, old_title, new_title, None

        except anthropic.RateLimitError:
            wait = min(2 ** attempt * 3, 120)  # 3, 6, 12, 24, 48, 96, 120, 120
            time.sleep(wait)
            continue

        except Exception as e:
            return gid, old_title, None, str(e)[:200]

    return gid, old_title, None, "RATE_LIMIT: max retries exceeded"


def load_progress():
    try:
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"completed": [], "titles": {}}


def save_progress(progress):
    with open(PROGRESS_FILE, "w") as f:
        json.dump(progress, f)


def main():
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        try:
            with open("/tmp/anthropic_api_key.txt") as f:
                api_key = f.read().strip()
        except FileNotFoundError:
            pass

    if not api_key:
        print("ERROR: Set ANTHROPIC_API_KEY or save to /tmp/anthropic_api_key.txt")
        sys.exit(1)

    # Get fresh Shopify token via OAuth
    print("Getting Shopify API token...")
    token = get_oauth_token()
    print(f"Token: {token[:20]}...")

    client = anthropic.Anthropic(api_key=api_key)

    with open(CATEGORIES_FILE) as f:
        categories = json.load(f)

    # Parse args
    dry_run = "--dry-run" in sys.argv
    priority_only = "--priority-only" in sys.argv
    resume = "--resume" in sys.argv
    limit = None
    workers = PARALLEL_WORKERS
    for arg in sys.argv:
        if arg.startswith("--limit="):
            limit = int(arg.split("=")[1])
        if arg.startswith("--model="):
            global CLAUDE_MODEL
            CLAUDE_MODEL = arg.split("=")[1]
        if arg.startswith("--workers="):
            workers = int(arg.split("=")[1])

    if priority_only:
        product_ids = categories["priority"]
        print(f"Priority only: {len(product_ids)} products")
    else:
        product_ids = categories["priority"] + categories["secondary"]
        print(f"All active: {len(product_ids)} products")

    product_ids = [pid.split("/")[-1] if "/" in str(pid) else str(pid) for pid in product_ids]

    progress = load_progress() if resume else {"completed": [], "titles": {}}
    completed_set = set(progress["completed"])

    if resume and completed_set:
        before = len(product_ids)
        product_ids = [pid for pid in product_ids if pid not in completed_set]
        print(f"Resuming: {before - len(product_ids)} already done, {len(product_ids)} remaining")

    if limit:
        product_ids = product_ids[:limit]
        print(f"Limited to {limit} products")

    print(f"\nFetching product details...")
    products = fetch_product_details(product_ids, token)
    print(f"Fetched {len(products)} products")

    with_images = sum(1 for p in products if (p.get("featuredImage") or {}).get("url"))
    print(f"Images: {with_images}/{len(products)} | Workers: {workers} | Model: {CLAUDE_MODEL}")

    if dry_run:
        print(f"\n=== DRY RUN ===\n")

    success = 0
    errors = 0
    total = len(products)
    start_time = time.time()

    print(f"\nProcessing {total} products...\n")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(process_product, client, p, token, dry_run): p
            for p in products
        }

        for future in as_completed(futures):
            gid, old_title, new_title, error = future.result()
            pid = gid.split("/")[-1]

            if error:
                errors += 1
                print(f"  ERR [{success+errors}/{total}] {old_title[:35]}: {error[:80]}")
            else:
                success += 1
                progress["completed"].append(pid)
                progress["titles"][pid] = {"old": old_title, "new": new_title}

            done = success + errors
            if done % 50 == 0:
                save_progress(progress)
                elapsed = time.time() - start_time
                rate = done / elapsed if elapsed > 0 else 0
                eta = (total - done) / rate if rate > 0 else 0
                print(f"  [{done}/{total}] ok:{success} err:{errors} | {rate:.1f}/s | ETA: {eta/60:.0f}m")

    save_progress(progress)
    elapsed = time.time() - start_time
    print(f"\nDone in {elapsed/60:.1f}m! Success: {success}, Errors: {errors}")
    print(f"Progress saved to {PROGRESS_FILE}")


if __name__ == "__main__":
    main()
