#!/usr/bin/env python3
"""
AI-powered search tags: Generate smart tags so customers find products
when they search naturally (e.g. "club dress", "birthday outfit", "cute going out top").
Uses new PLT-style titles + product type — no images needed.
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
PROGRESS_FILE = "/tmp/smart_tags_progress.json"
CLAUDE_MODEL = "claude-sonnet-4-6"
PARALLEL_WORKERS = 25

SYSTEM_PROMPT = """You generate search tags for a women's fashion e-commerce store (think PrettyLittleThing, Fashion Nova, Shein).

Your job: Given a product title and type, return tags that REAL CUSTOMERS would type into a search bar to find this product.

Think about:
- What would someone search if they wanted this exact product?
- What occasion would they wear it to? (date night, club, work, brunch, vacation, wedding, festival, birthday)
- What style/aesthetic is it? (y2k, streetwear, boho, glam, coquette, old money, baddie, coastal, minimalist, preppy)
- What are alternate names for this product? (pumps = heels, bodycon = tight dress, etc.)
- What trend or vibe searches would match? (going out, cute, sexy, casual, comfy, trendy)
- What season? (summer, fall, spring, winter, resort)

Rules:
- Return 8-15 tags, comma-separated, nothing else
- All lowercase
- Each tag should be 1-3 words max
- Only include tags that a customer would ACTUALLY search
- Don't repeat words from the product title — those already match in search
- Don't include generic tags like "women" or "fashion" — too broad to be useful
- Focus on INTENT: what is the customer looking for when they'd want this product?"""


def fetch_products(product_ids, token):
    """Fetch current titles and tags from Shopify."""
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


def generate_tags(client, product):
    user_msg = f"""Product title: {product['title']}
Product type: {product.get('productType', 'Unknown')}
Current tags: {', '.join(product.get('tags', [])[:10])}

Generate search tags for this product."""

    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=150,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_msg}],
    )
    raw = response.content[0].text.strip()
    tags = [t.strip().lower() for t in raw.split(",") if t.strip()]
    # Filter out any that are too long or empty
    tags = [t for t in tags if 1 < len(t) <= 40]
    return tags


def process_product(client, product, token, dry_run=False):
    gid = product["id"]
    title = product["title"]

    for attempt in range(8):
        try:
            new_tags = generate_tags(client, product)

            if not dry_run and new_tags:
                mutation = """
                mutation tagsAdd($id: ID!, $tags: [String!]!) {
                  tagsAdd(id: $id, tags: $tags) {
                    userErrors { field message }
                  }
                }
                """
                result = shopify_graphql(mutation, {"id": gid, "tags": new_tags}, token)
                ue = result.get("data", {}).get("tagsAdd", {}).get("userErrors", [])
                if ue:
                    return gid, title, new_tags, f"SHOPIFY: {ue}"

            return gid, title, new_tags, None

        except anthropic.RateLimitError:
            wait = min(2 ** attempt * 3, 120)
            time.sleep(wait)
            continue

        except Exception as e:
            return gid, title, None, str(e)[:200]

    return gid, title, None, "RATE_LIMIT: max retries exceeded"


def load_progress():
    try:
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"completed": [], "tags": {}}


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

    print("Getting Shopify API token...")
    token = get_oauth_token()
    print(f"Token: {token[:20]}...")

    client = anthropic.Anthropic(api_key=api_key)

    with open("/tmp/product_categories.json") as f:
        categories = json.load(f)

    dry_run = "--dry-run" in sys.argv
    resume = "--resume" in sys.argv
    limit = None
    workers = PARALLEL_WORKERS
    for arg in sys.argv:
        if arg.startswith("--limit="):
            limit = int(arg.split("=")[1])
        if arg.startswith("--workers="):
            workers = int(arg.split("=")[1])
        if arg.startswith("--model="):
            global CLAUDE_MODEL
            CLAUDE_MODEL = arg.split("=")[1]

    product_ids = categories["priority"] + categories["secondary"]
    product_ids = [str(pid).split("/")[-1] for pid in product_ids]

    progress = load_progress() if resume else {"completed": [], "tags": {}}
    completed_set = set(progress["completed"])

    if resume and completed_set:
        before = len(product_ids)
        product_ids = [pid for pid in product_ids if pid not in completed_set]
        print(f"Resuming: {before - len(product_ids)} done, {len(product_ids)} remaining")

    if limit:
        product_ids = product_ids[:limit]
        print(f"Limited to {limit}")

    print(f"Fetching product details...")
    products = fetch_products(product_ids, token)
    print(f"Fetched {len(products)} products | Workers: {workers} | Model: {CLAUDE_MODEL}")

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
            gid, title, new_tags, error = future.result()
            pid = gid.split("/")[-1]

            if error:
                errors += 1
                print(f"  ERR [{success+errors}/{total}] {title[:35]}: {error[:80]}")
            else:
                success += 1
                progress["completed"].append(pid)
                progress["tags"][pid] = new_tags
                if dry_run and new_tags:
                    print(f"  {title[:45]} → {', '.join(new_tags[:8])}")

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


if __name__ == "__main__":
    main()
