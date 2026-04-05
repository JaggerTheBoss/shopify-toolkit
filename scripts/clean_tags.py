#!/usr/bin/env python3
"""
Phase 2A+2B: Clean tags on active products.
- Remove junk: numeric IDs, discount codes, internal codes, promo tags, hashtag strings
- Remove redundant color tags (already in variant options)
- Normalize duplicates: case + singular/plural
- Uses tagsRemove + tagsAdd GraphQL mutations
"""

import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from shopify_auth import get_oauth_token, graphql_request, GRAPHQL_URL

PRODUCTS_FILE = "/tmp/products_full.json"
CATEGORIES_FILE = "/tmp/product_categories.json"

# ─── JUNK TAG PATTERNS ──────────────────────────────────────────────────────

# Exact match junk tags
JUNK_EXACT = {
    # Promo/seasonal
    "Big Sale", "shoptok", "MOTHERSDAY20", "NOS", "NOS(1)",
    "Fall2024", "Spring2024", "NYE", "XMAS", "BTS", "bts", "HWN", "BARB",
    "BTS22829/BRS22829", "NEW arrivals", "New Arrivals", "PAS",
    # Internal inventory codes (2-4 uppercase letters)
    "HEE", "BOO", "SAN", "SHO", "HBG", "ICCO", "MIN", "MAX", "SKI",
    "BST", "FLAT", "KTOO", "SNE", "MID", "BIS", "JWL", "BEA", "CRT",
    "GRT", "HAT", "SPD", "POP", "SKS", "WED", "SHS", "GLA", "TRD",
    "FLA", "SPW", "P/L", "J/J",
    # Vendor junk
    "DANYELLE",
}

# Discount code pattern: digits + "OFF"
DISCOUNT_RE = re.compile(r"^\d+OFF$", re.IGNORECASE)

# Pure numeric (IDs/SKUs)
NUMERIC_RE = re.compile(r"^\d+$")

# Hashtag strings
HASHTAG_RE = re.compile(r"^#")

# Price sale tags
PRICE_SALE_RE = re.compile(r"^\d+\.\d+ [Ss]ale$")

# ─── COLOR TAGS ────────────────────────────────────────────────────────────
# KEEP color tags — they power collection sidebar color filters.
# Previously removed as "redundant with variants" but collection filters
# use tags, not variant options. Re-added 2026-03-14.
COLOR_TAGS = set()  # Empty = don't remove any colors

# ─── NORMALIZE TAGS ─────────────────────────────────────────────────────────
# Canonical lowercase form for case normalization + singular/plural
NORMALIZE_MAP = {
    # Singular → plural (keep plural form)
    "boot": "boots",
    "heel": "heels",
    "sandal": "sandals",
    "sneaker": "sneakers",
    "slide": "slides",
    "platform": "platforms",
    "jumpsuit": "jumpsuits",
    "jacket": "jackets",
    "belt": "belts",
    "bag": "bags",
    "handbag": "handbags",
    "rhinestone": "rhinestones",
    "short": "shorts",
    "matching set": "matching sets",
    # Long sleeve variants
    "long sleeves": "long sleeve",
    # Case fixes (uppercase internal → lowercase)
    "top": "top",
    "shorts": "shorts",
    "romper": "romper",
    "open toe heel": "open toe heels",
    # Common misspellings/variants
    "dress": "dresses",
}


def is_junk(tag):
    """Check if a tag should be removed entirely."""
    t = tag.strip()
    if t in JUNK_EXACT:
        return True
    if DISCOUNT_RE.match(t):
        return True
    if NUMERIC_RE.match(t):
        return True
    if HASHTAG_RE.match(t):
        return True
    if PRICE_SALE_RE.match(t):
        return True
    return False


def is_color(tag):
    """Check if tag is a standalone color (redundant with variants)."""
    return tag.strip().lower() in COLOR_TAGS


def normalize(tag):
    """Normalize a tag to canonical form. Returns None if no change needed."""
    t = tag.strip()
    key = t.lower()
    if key in NORMALIZE_MAP:
        canonical = NORMALIZE_MAP[key]
        if canonical != t:
            return canonical
    return None


def compute_tag_changes(tags):
    """Given a list of tags, return (tags_to_remove, tags_to_add)."""
    to_remove = []
    to_add = set()
    current_lower = {t.lower().strip() for t in tags}

    for tag in tags:
        t = tag.strip()
        if not t:
            continue

        # Remove junk
        if is_junk(t):
            to_remove.append(t)
            continue

        # Remove colors
        if is_color(t):
            to_remove.append(t)
            continue

        # Normalize
        canonical = normalize(t)
        if canonical is not None:
            to_remove.append(t)
            # Only add canonical if not already present
            if canonical.lower() not in current_lower:
                to_add.add(canonical)

    return to_remove, list(to_add)


def remove_tags(product_gid, tags, token):
    """Remove tags from a product."""
    mutation = """
    mutation tagsRemove($id: ID!, $tags: [String!]!) {
      tagsRemove(id: $id, tags: $tags) {
        userErrors { field message }
      }
    }
    """
    return graphql_request(mutation, {"id": product_gid, "tags": tags}, token)


def add_tags(product_gid, tags, token):
    """Add tags to a product."""
    mutation = """
    mutation tagsAdd($id: ID!, $tags: [String!]!) {
      tagsAdd(id: $id, tags: $tags) {
        userErrors { field message }
      }
    }
    """
    return graphql_request(mutation, {"id": product_gid, "tags": tags}, token)


def main():
    print("Getting Shopify API token...")
    token = get_oauth_token()
    print(f"Token: {token[:20]}...")

    with open(PRODUCTS_FILE) as f:
        products = json.load(f)
    with open(CATEGORIES_FILE) as f:
        categories = json.load(f)

    # Only process active products (priority + secondary)
    active_ids = set(categories["priority"] + categories["secondary"])
    active = [p for p in products if p["id"] in active_ids]

    dry_run = "--dry-run" in sys.argv
    priority_only = "--priority-only" in sys.argv
    limit = None
    for arg in sys.argv:
        if arg.startswith("--limit="):
            limit = int(arg.split("=")[1])

    if priority_only:
        active_ids = set(categories["priority"])
        active = [p for p in products if p["id"] in active_ids]
        print(f"Priority only: {len(active)} products")
    else:
        print(f"Active products: {len(active)}")

    # Compute all changes
    changes = []
    total_removals = 0
    total_additions = 0

    for product in active:
        tags = product.get("tags", [])
        if not tags:
            continue

        to_remove, to_add = compute_tag_changes(tags)
        if to_remove or to_add:
            changes.append({
                "id": product["id"],
                "title": product["title"],
                "to_remove": to_remove,
                "to_add": to_add,
            })
            total_removals += len(to_remove)
            total_additions += len(to_add)

    print(f"\nProducts with tag changes: {len(changes)}")
    print(f"Total tags to remove: {total_removals}")
    print(f"Total tags to add: {total_additions}")

    if dry_run:
        print(f"\n=== DRY RUN ===")
        shown = 0
        for c in changes[:50]:
            if c["to_remove"]:
                print(f'\n  [{c["title"][:50]}]')
                print(f'    REMOVE: {", ".join(c["to_remove"][:10])}')
                if c["to_add"]:
                    print(f'    ADD:    {", ".join(c["to_add"][:10])}')
                shown += 1
        if len(changes) > 50:
            print(f"\n  ... and {len(changes) - 50} more products")
        return

    if not changes:
        print("No tag changes needed!")
        return

    if limit:
        changes = changes[:limit]
        print(f"Limited to first {limit}")

    def process_one(change):
        gid = f"gid://shopify/Product/{change['id']}"
        try:
            if change["to_remove"]:
                result = remove_tags(gid, change["to_remove"], token)
                ue = result.get("data", {}).get("tagsRemove", {}).get("userErrors", [])
                if ue:
                    return change, f"REMOVE: {ue}"
            if change["to_add"]:
                result = add_tags(gid, change["to_add"], token)
                ue = result.get("data", {}).get("tagsAdd", {}).get("userErrors", [])
                if ue:
                    return change, f"ADD: {ue}"
            return change, None
        except Exception as e:
            return change, str(e)[:200]

    workers = 20
    for arg in sys.argv:
        if arg.startswith("--workers="):
            workers = int(arg.split("=")[1])

    print(f"\nProcessing {len(changes)} products with {workers} workers...")
    success = 0
    errors = 0
    total = len(changes)
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(process_one, c): c for c in changes}
        for future in as_completed(futures):
            change, error = future.result()
            if error:
                errors += 1
                print(f"  ERR [{success+errors}/{total}] {change['title'][:40]}: {error[:80]}")
            else:
                success += 1
            done = success + errors
            if done % 200 == 0:
                elapsed = time.time() - start_time
                rate = done / elapsed if elapsed > 0 else 0
                eta = (total - done) / rate if rate > 0 else 0
                print(f"  [{done}/{total}] ok:{success} err:{errors} | {rate:.1f}/s | ETA: {eta:.0f}s")

    elapsed = time.time() - start_time
    print(f"\nDone in {elapsed:.0f}s! Success: {success}, Errors: {errors}")


if __name__ == "__main__":
    main()
