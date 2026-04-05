#!/usr/bin/env python3
"""
GotTheLook Product SEO Optimizer
- Fixes product type taxonomy (typos, case inconsistencies)
- Generates SEO-friendly titles: [Key Detail] [Product Type] [Style] - [Color]
- Pushes updates via Shopify Admin GraphQL API in batches
"""

import json
import re
import sys
import time
import urllib.request

# ─── CONFIG ───────────────────────────────────────────────────────────────────
from shopify_auth import get_oauth_token, graphql_request, GRAPHQL_URL

TOKEN_FILE = "/tmp/shopify_admin_token.txt"
PRODUCTS_FILE = "/tmp/all_products.json"
BATCH_SIZE = 10  # products per mutation batch
DELAY_BETWEEN_BATCHES = 0.5  # seconds

# ─── PRODUCT TYPE MAPPING ────────────────────────────────────────────────────
# Normalize all product types to clean canonical values
TYPE_MAP = {
    "Clothing": "Clothing",
    "CLOTHING": "Clothing",
    "Cothing": "Clothing",
    "Clothingtop": "Clothing",
    "clo": "Clothing",
    "bodysuit": "Clothing",
    "shirt": "Clothing",
    "Shoes": "Shoes",
    "shoes": "Shoes",
    "shoe": "Shoes",
    "Boots": "Boots",
    "Bootssnow": "Boots",
    "Accessories": "Accessories",
    "Accessory": "Accessories",
    "Bra Accessories": "Accessories",
    "Jeans": "Jeans",
    "Apparel & Accessories": "Clothing",
    "Outerwear": "Outerwear",
    "Handbags": "Handbags",
    "Dresses": "Dresses",
    "Outfit Sets": "Outfit Sets",
    "Jumpsuits & Rompers": "Jumpsuits & Rompers",
    "Shirts & Tops": "Tops",
    "Swimwear": "Swimwear",
    "Pants": "Pants",
    "Hats": "Hats",
    "Mini Skirt": "Skirts",
    "Discounts": "",  # not a real type
    "Gift Cards": "Gift Cards",
    "": "",
}

# ─── SHOE SUBTYPES (detected from title keywords) ────────────────────────────
SHOE_KEYWORDS = {
    "pump": "Pump",
    "heel": "Heels",
    "stiletto": "Stiletto",
    "sandal": "Sandals",
    "sneaker": "Sneakers",
    "bootie": "Booties",
    "wedge": "Wedges",
    "flat": "Flats",
    "mule": "Mules",
    "loafer": "Loafers",
    "slipper": "Slippers",
    "platform": "Platform",
    "boot": "Boots",
    "slide": "Slides",
    "clog": "Clogs",
    "oxford": "Oxfords",
    "espadrille": "Espadrilles",
}

# ─── CLOTHING SUBTYPES ───────────────────────────────────────────────────────
CLOTHING_KEYWORDS = {
    "dress": "Dress",
    "top": "Top",
    "blouse": "Blouse",
    "skirt": "Skirt",
    "legging": "Leggings",
    "pant": "Pants",
    "jean": "Jeans",
    "jacket": "Jacket",
    "coat": "Coat",
    "sweater": "Sweater",
    "hoodie": "Hoodie",
    "cardigan": "Cardigan",
    "bodysuit": "Bodysuit",
    "romper": "Romper",
    "jumpsuit": "Jumpsuit",
    "shorts": "Shorts",
    "bikini": "Bikini",
    "swimsuit": "Swimsuit",
    "bra": "Bra",
    "lingerie": "Lingerie",
    "crop": "Crop Top",
    "tank": "Tank Top",
    "tee": "T-Shirt",
    "t-shirt": "T-Shirt",
    "shirt": "Shirt",
    "tunic": "Tunic",
    "vest": "Vest",
    "blazer": "Blazer",
    "belt": "Belt",
    "set": "Set",
    "maxi": "Maxi Dress",
    "mini": "Mini Dress",
    "midi": "Midi Dress",
}


def title_case_smart(s):
    """Convert to title case but keep short words lowercase (except first/last)."""
    small_words = {"a", "an", "the", "and", "but", "or", "for", "nor", "on", "at", "to", "by", "in", "of", "up", "is"}
    words = s.split()
    result = []
    for i, w in enumerate(words):
        if i == 0 or i == len(words) - 1 or w.lower() not in small_words:
            result.append(w.capitalize())
        else:
            result.append(w.lower())
    return " ".join(result)


def normalize_title(title):
    """Fix casing issues in title."""
    # If title is ALL CAPS, convert to Title Case
    if title == title.upper() and len(title) > 3:
        return title_case_smart(title.lower())
    # If title is all lowercase, convert to Title Case
    if title == title.lower():
        return title_case_smart(title)
    return title


def detect_subtype(title, product_type):
    """Detect specific product subtype from title keywords."""
    title_lower = title.lower()

    if product_type in ("Shoes", "Boots"):
        for keyword, subtype in SHOE_KEYWORDS.items():
            if keyword in title_lower:
                return subtype

    if product_type in ("Clothing", "Dresses", ""):
        for keyword, subtype in CLOTHING_KEYWORDS.items():
            if keyword in title_lower:
                return subtype

    return None


def has_color_in_title(title, colors):
    """Check if any color is already mentioned in the title."""
    title_lower = title.lower()
    for color in colors:
        if color.lower() in title_lower:
            return True
    return False


def format_color(color):
    """Format color name for title use."""
    color = color.strip()
    # Handle abbreviations
    abbrevs = {
        "BLK": "Black",
        "BLK PAT": "Black Patent",
        "BLK SUEDE": "Black Suede",
        "BL & WH": "Black & White",
        "WHT": "White",
        "NVY": "Navy",
        "GRN": "Green",
        "PNK": "Pink",
        "BRN": "Brown",
        "GLD": "Gold",
        "SLV": "Silver",
        "LEOPARD": "Leopard Print",
        "MULTI": "Multicolor",
        "TRANSPARENT": "Clear",
    }
    if color.upper() in abbrevs:
        return abbrevs[color.upper()]
    return title_case_smart(color.lower())


def optimize_title(product):
    """Generate SEO-optimized title for a product."""
    original = product["title"]
    product_type = TYPE_MAP.get(product.get("type", ""), product.get("type", ""))
    colors = product.get("colors", [])
    tags = product.get("tags", [])

    # Skip gift cards
    if product_type == "Gift Cards":
        return original, product_type

    # Step 1: Normalize casing
    title = normalize_title(original)

    # Step 2: Remove brand name if it's prepended (common pattern)
    # e.g., "GotTheLook Pointed Pump" → "Pointed Pump"
    for prefix in ["GotTheLook ", "Got The Look ", "GTL "]:
        if title.startswith(prefix):
            title = title[len(prefix):]

    # Step 3: If title is very short/generic (1-2 words), try to enrich
    words = title.split()
    subtype = detect_subtype(title, product_type)

    # Step 4: Build the SEO title
    # Formula: [Key Detail] [Product Type/Subtype] - [Color]

    # Don't add product type if already clearly in title
    type_in_title = False
    title_lower = title.lower()
    if product_type:
        if product_type.lower() in title_lower:
            type_in_title = True
        if subtype and subtype.lower() in title_lower:
            type_in_title = True

    # For very short titles, add more context
    if len(words) <= 2 and not type_in_title and subtype:
        # e.g., "BELT" → "Belt" (subtype already detected)
        # Don't double up - the subtype IS the title in this case
        pass

    # Step 5: Append color if single color and not already in title
    seo_title = title
    if len(colors) == 1 and not has_color_in_title(title, colors):
        formatted_color = format_color(colors[0])
        # Don't append if color is "Multicolor" for single items
        if formatted_color not in ("Multicolor",):
            seo_title = f"{title} - {formatted_color}"

    # Step 6: Add "Women's" prefix for SEO if not present and it's clearly women's fashion
    # (GotTheLook is a women's fashion store)
    has_gendered = any(g in title_lower for g in ["women", "woman", "men's", "ladies", "girl"])
    if not has_gendered and product_type in ("Shoes", "Boots", "Clothing", "Dresses", "Jeans", "Outerwear", "Swimwear"):
        # Only add for generic titles to avoid over-stuffing
        if len(words) <= 3:
            seo_title = f"Women's {seo_title}"

    # Cap length at ~70 chars (Google title display limit)
    if len(seo_title) > 70:
        seo_title = seo_title[:67].rsplit(" ", 1)[0] + "..."

    return seo_title, product_type


def graphql_request(query, variables=None, token=None):
    """Make a GraphQL request to Shopify Admin API."""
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


def update_product(product_gid, new_title, new_type, token):
    """Update a single product's title and type via GraphQL."""
    mutation = """
    mutation productUpdate($input: ProductInput!) {
      productUpdate(input: $input) {
        product {
          id
          title
          productType
        }
        userErrors {
          field
          message
        }
      }
    }
    """
    variables = {
        "input": {
            "id": product_gid,
            "title": new_title,
            "productType": new_type,
        }
    }
    return graphql_request(mutation, variables, token)


def main():
    # Load token
    with open(TOKEN_FILE) as f:
        token = f.read().strip()

    # Load products
    with open(PRODUCTS_FILE) as f:
        products = json.load(f)

    print(f"Loaded {len(products)} products")

    # Determine mode
    dry_run = "--dry-run" in sys.argv
    types_only = "--types-only" in sys.argv
    limit = None
    for arg in sys.argv:
        if arg.startswith("--limit="):
            limit = int(arg.split("=")[1])

    if dry_run:
        print("=== DRY RUN MODE (no changes will be pushed) ===\n")

    # Process products
    changes = []
    type_changes = 0
    title_changes = 0

    for product in products:
        pid = product["id"]
        gid = f"gid://shopify/Product/{pid}"
        old_title = product["title"]
        old_type = product.get("type", "")

        new_title, new_type = optimize_title(product)

        title_changed = new_title != old_title
        type_changed = new_type != old_type

        if title_changed or type_changed:
            changes.append({
                "gid": gid,
                "old_title": old_title,
                "new_title": new_title,
                "old_type": old_type,
                "new_type": new_type,
                "title_changed": title_changed,
                "type_changed": type_changed,
            })
            if title_changed:
                title_changes += 1
            if type_changed:
                type_changes += 1

    print(f"\nChanges needed:")
    print(f"  Title changes: {title_changes}")
    print(f"  Type changes: {type_changes}")
    print(f"  Total products to update: {len(changes)}")

    if dry_run:
        # Show samples
        print(f"\n--- Sample title changes (first 50) ---")
        shown = 0
        for c in changes:
            if c["title_changed"] and shown < 50:
                print(f'  "{c["old_title"]}" → "{c["new_title"]}"')
                shown += 1

        print(f"\n--- Sample type changes (first 30) ---")
        shown = 0
        for c in changes:
            if c["type_changed"] and shown < 30:
                print(f'  "{c["old_type"]}" → "{c["new_type"]}" (product: {c["old_title"]})')
                shown += 1

        print(f"\nRun without --dry-run to push changes.")
        return

    if not changes:
        print("No changes needed!")
        return

    if limit:
        changes = changes[:limit]
        print(f"\nLimited to first {limit} changes")

    # Push updates
    print(f"\nPushing {len(changes)} updates...")
    success = 0
    errors = 0

    for i, change in enumerate(changes):
        try:
            if types_only and not change["type_changed"]:
                continue

            title_to_push = change["new_title"] if change["title_changed"] else change["old_title"]
            type_to_push = change["new_type"] if change["type_changed"] else change["old_type"]

            result = update_product(change["gid"], title_to_push, type_to_push, token)

            if result.get("data", {}).get("productUpdate", {}).get("userErrors"):
                errs = result["data"]["productUpdate"]["userErrors"]
                if errs:
                    print(f"  ERROR [{i+1}] {change['old_title']}: {errs}")
                    errors += 1
                    continue

            success += 1
            if (i + 1) % 50 == 0:
                print(f"  Progress: {i+1}/{len(changes)} (success: {success}, errors: {errors})")

            # Rate limiting
            if (i + 1) % BATCH_SIZE == 0:
                time.sleep(DELAY_BETWEEN_BATCHES)

        except Exception as e:
            print(f"  EXCEPTION [{i+1}] {change['old_title']}: {e}")
            errors += 1
            time.sleep(1)  # back off on errors

    print(f"\nDone! Success: {success}, Errors: {errors}")


if __name__ == "__main__":
    main()
