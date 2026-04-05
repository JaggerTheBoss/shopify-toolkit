#!/usr/bin/env python3
"""
Sync online-tagged Shopify products to Google Merchant Center via Content API.

Uses the "online" tag as source of truth (set by tag_online_products.py).
Pushes products with proper attributes (gender, age_group, prices, images, etc.)
to Google Merchant Center account 121347911.

Auth: OAuth 2.0 Desktop app flow (first run opens browser for consent).
"""

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# ─── CONFIG ──────────────────────────────────────────────────────────────────
MERCHANT_ID = 121347911
SCOPES = ["https://www.googleapis.com/auth/content"]
SCRIPT_DIR = Path(__file__).parent
OAUTH_CLIENT_FILE = SCRIPT_DIR / "google_oauth_client.json"
TOKEN_FILE = SCRIPT_DIR / ".google_merchant_token.json"

# Shopify — credentials loaded from .env via shopify_auth
from shopify_auth import (
    get_oauth_token as get_shopify_token,
    graphql_request_strict as graphql,
    SHOP,
)

TAG = "online"
TARGET_COUNTRY = "US"
CONTENT_LANGUAGE = "en"
BATCH_SIZE = 50  # Products per batch insert

# Product type mapping for Google categories
# https://support.google.com/merchants/answer/6324436
GOOGLE_CATEGORY_MAP = {
    "heels": "187",        # Apparel & Accessories > Shoes > Heels
    "boots": "11498",      # Apparel & Accessories > Shoes > Boots
    "sandals": "11504",    # Apparel & Accessories > Shoes > Sandals
    "sneakers": "11507",   # Apparel & Accessories > Shoes > Athletic Shoes
    "flats": "11505",      # Apparel & Accessories > Shoes > Flats
    "slides": "11504",     # Sandals
    "platforms": "187",    # Heels
    "dresses": "2271",     # Apparel & Accessories > Clothing > Dresses
    "tops": "212",         # Apparel & Accessories > Clothing > Tops
    "jeans": "204",        # Apparel & Accessories > Clothing > Pants > Jeans
    "pants": "204",        # Apparel & Accessories > Clothing > Pants
    "shorts": "207",       # Apparel & Accessories > Clothing > Shorts
    "skirts": "3694",      # Apparel & Accessories > Clothing > Skirts
    "jumpsuits": "5322",   # Apparel & Accessories > Clothing > Jumpsuits & Rompers
    "romper": "5322",
    "jackets": "3066",     # Apparel & Accessories > Clothing > Outerwear > Coats & Jackets
    "bags": "6551",        # Apparel & Accessories > Handbags, Wallets & Cases > Handbags
    "handbags": "6551",
    "belts": "2548",       # Apparel & Accessories > Clothing Accessories > Belts
    "jewelry": "188",      # Apparel & Accessories > Jewelry
    "sunglasses": "178",   # Apparel & Accessories > Clothing Accessories > Sunglasses
    "hats": "173",         # Apparel & Accessories > Clothing Accessories > Hats
}


# ─── GOOGLE AUTH ─────────────────────────────────────────────────────────────

def get_google_credentials():
    """Get or refresh OAuth credentials for Merchant Center."""
    creds = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("  Refreshing Google token...")
            creds.refresh(Request())
        else:
            if not OAUTH_CLIENT_FILE.exists():
                print(f"ERROR: OAuth client file not found: {OAUTH_CLIENT_FILE}")
                print("Download it from Google Cloud Console > Auth > Clients")
                sys.exit(1)
            print("  Opening browser for Google OAuth consent...")
            flow = InstalledAppFlow.from_client_secrets_file(
                str(OAUTH_CLIENT_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)

        # Save token for next run
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())
        print("  Token saved for future runs")

    return creds


# ─── SHOPIFY AUTH ────────────────────────────────────────────────────────────

# ─── FETCH ONLINE PRODUCTS FROM SHOPIFY ─────────────────────────────────────

PRODUCTS_QUERY = """
query ($cursor: String) {
  products(first: 100, after: $cursor, query: "status:active tag:online") {
    pageInfo {
      hasNextPage
      endCursor
    }
    edges {
      node {
        id
        title
        handle
        descriptionHtml
        productType
        vendor
        tags
        featuredImage { url }
        images(first: 10) {
          edges {
            node { url }
          }
        }
        variants(first: 100) {
          edges {
            node {
              id
              title
              sku
              price
              compareAtPrice
              availableForSale
              inventoryQuantity
              selectedOptions {
                name
                value
              }
              image { url }
              barcode
            }
          }
        }
      }
    }
  }
}
"""


def fetch_online_products(token, limit=None):
    """Fetch all active products with 'online' tag."""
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
                return products

        page += 1
        if page % 5 == 0:
            print(f"  Page {page}: {len(products)} products...")

        if not page_info["hasNextPage"]:
            break
        cursor = page_info["endCursor"]

    return products


# ─── TRANSFORM SHOPIFY PRODUCT → GOOGLE MERCHANT PRODUCT ───────────────────

def extract_numeric_id(gid):
    """Extract numeric ID from Shopify GID."""
    return gid.split("/")[-1]


def guess_google_category(product_type, tags):
    """Guess Google product category from type and tags."""
    # Check product type first
    if product_type:
        pt_lower = product_type.lower().strip()
        for key, cat_id in GOOGLE_CATEGORY_MAP.items():
            if key in pt_lower:
                return cat_id

    # Check tags
    tags_lower = [t.lower() for t in tags]
    for key, cat_id in GOOGLE_CATEGORY_MAP.items():
        if key in tags_lower:
            return cat_id

    # Default: Apparel & Accessories
    return "166"


def guess_gender(tags):
    """Guess gender from tags."""
    tags_lower = {t.lower() for t in tags}
    if "men" in tags_lower or "mens" in tags_lower or "men's" in tags_lower:
        return "male"
    # GotTheLook is primarily women's fashion
    return "female"


def guess_age_group(tags):
    """Guess age group from tags."""
    tags_lower = {t.lower() for t in tags}
    if "kids" in tags_lower or "children" in tags_lower or "girls" in tags_lower:
        return "kids"
    return "adult"


def build_merchant_product(product, variant):
    """Build a Google Merchant Center product entry from Shopify data."""
    product_id = extract_numeric_id(product["id"])
    variant_id = extract_numeric_id(variant["id"])

    # Offer ID must be unique per variant — always include variant_id
    sku = variant.get("sku") or product_id
    offer_id = f"{sku}-{variant_id}"

    # Price
    price = variant.get("price", "0")
    sale_price = None
    compare_at = variant.get("compareAtPrice")
    if compare_at and float(compare_at) > float(price):
        sale_price = f"{float(price):.2f} USD"
        price = f"{float(compare_at):.2f} USD"
    else:
        price = f"{float(price):.2f} USD"

    # Image: prefer variant image, then product featured image
    image_url = None
    if variant.get("image") and variant["image"].get("url"):
        image_url = variant["image"]["url"]
    elif product.get("featuredImage") and product["featuredImage"].get("url"):
        image_url = product["featuredImage"]["url"]

    # Additional images
    additional_images = []
    if product.get("images") and product["images"].get("edges"):
        for img_edge in product["images"]["edges"][:9]:  # Max 10 total
            img_url = img_edge["node"]["url"]
            if img_url != image_url:
                additional_images.append(img_url)

    # Title: include variant info if multi-variant
    title = product["title"]
    if variant["title"] and variant["title"] != "Default Title":
        title = f"{title} - {variant['title']}"
    # Google truncates at 150 chars
    title = title[:150]

    # Description: strip HTML, use first 5000 chars
    description = product.get("descriptionHtml", "") or ""
    # Basic HTML strip
    import re
    description = re.sub(r"<[^>]+>", " ", description)
    description = re.sub(r"\s+", " ", description).strip()
    if not description:
        description = title
    description = description[:5000]

    # Extract color/size from variant options
    color = None
    size = None
    for opt in variant.get("selectedOptions", []):
        name_lower = opt["name"].lower()
        if "color" in name_lower or "colour" in name_lower:
            color = opt["value"]
        elif "size" in name_lower:  # catches "Size", "Shoe size", etc.
            size = opt["value"]

    # Build product entry
    entry = {
        "offerId": offer_id,
        "title": title,
        "description": description,
        "link": f"https://{os.environ.get('STORE_DOMAIN', SHOP)}/products/{product['handle']}",
        "imageLink": image_url,
        "contentLanguage": CONTENT_LANGUAGE,
        "targetCountry": TARGET_COUNTRY,
        "channel": "online",
        "availability": "in_stock" if variant.get("availableForSale") else "out_of_stock",
        "condition": "new",
        "price": {"value": price.split(" ")[0], "currency": "USD"},
        "brand": product.get("vendor", "Got The Look") or "Got The Look",
        "gender": guess_gender(product.get("tags", [])),
        "ageGroup": guess_age_group(product.get("tags", [])),
        "googleProductCategory": guess_google_category(
            product.get("productType", ""), product.get("tags", [])
        ),
    }

    if sale_price:
        entry["salePrice"] = {"value": sale_price.split(" ")[0], "currency": "USD"}

    if additional_images:
        entry["additionalImageLinks"] = additional_images[:9]

    if color:
        entry["color"] = color
    if size:
        entry["sizes"] = [size]

    barcode = (variant.get("barcode") or "").strip()
    # Valid GTINs are 8, 12, 13, or 14 digits — but Shopify often stores
    # junk 8-digit variant IDs as barcodes. Only trust 12+ digit codes.
    if barcode and len(barcode) >= 12 and barcode.isdigit():
        entry["gtin"] = barcode
    else:
        entry["identifierExists"] = False

    if product.get("productType"):
        entry["productTypes"] = [product["productType"]]

    # Product highlights — show as bullet points in product details
    entry["productHighlights"] = [
        "Free shipping on orders over $60",
        "30-day easy returns",
        "Use code GOOGLE15 for 15% off",
    ]

    # Shipping info
    entry["shipping"] = [{
        "country": "US",
        "service": "Standard",
        "price": {"value": "0" if float(price.split(" ")[0]) >= 60 else "5.99", "currency": "USD"},
    }]

    # Custom labels for campaign targeting
    if product.get("tags"):
        tags_lower = [t.lower() for t in product["tags"]]
        if "new" in tags_lower or "new-arrival" in tags_lower:
            entry["customLabel1"] = "new-arrival"
        if "bestseller" in tags_lower or "best-seller" in tags_lower:
            entry["customLabel2"] = "bestseller"

    return entry


# ─── GOOGLE MERCHANT OPERATIONS ─────────────────────────────────────────────

def get_existing_merchant_products(service):
    """Fetch all existing products in Merchant Center."""
    existing = {}
    request = service.products().list(merchantId=MERCHANT_ID, maxResults=250)
    while request:
        result = request.execute()
        for p in result.get("resources", []):
            offer_id = p.get("offerId", "")
            existing[offer_id] = p
        request = service.products().list_next(request, result)
    return existing


def batch_insert_products(service, products, dry_run=False):
    """Insert products via custombatch API with post-insert verification."""
    total = len(products)
    inserted = 0
    errors = 0

    for i in range(0, total, BATCH_SIZE):
        batch = products[i:i + BATCH_SIZE]
        batch_body = {
            "entries": [
                {
                    "batchId": idx,
                    "merchantId": MERCHANT_ID,
                    "method": "insert",
                    "product": product,
                }
                for idx, product in enumerate(batch)
            ]
        }

        if dry_run:
            inserted += len(batch)
            continue

        try:
            result = service.products().custombatch(body=batch_body).execute()
            for entry in result.get("entries", []):
                if entry.get("errors"):
                    errors += 1
                    offer_id = batch[entry["batchId"]]["offerId"] if entry["batchId"] < len(batch) else "?"
                    err_msgs = [e.get("message", "") for e in entry["errors"].get("errors", [])]
                    print(f"  ERROR {offer_id}: {'; '.join(err_msgs)[:100]}")
                else:
                    inserted += 1
        except Exception as e:
            errors += len(batch)
            print(f"  BATCH ERROR: {e}")

        done = i + len(batch)
        if done % 200 == 0 or done == total:
            print(f"  Progress: {done}/{total} (ok:{inserted} err:{errors})")

        # Rate limit
        if not dry_run:
            time.sleep(0.5)

    # Post-insert verification
    if not dry_run and inserted > 0:
        print(f"\n  Verifying products persisted (waiting 30s)...")
        time.sleep(30)
        verify_count = 0
        request = service.products().list(merchantId=MERCHANT_ID, maxResults=250)
        while request:
            result = request.execute()
            verify_count += len(result.get("resources", []))
            request = service.products().list_next(request, result)
        print(f"  Verification: {verify_count} products in Merchant Center")
        if verify_count < inserted * 0.5:
            print(f"  WARNING: Only {verify_count}/{inserted} products persisted!")
            print(f"  Shopify's product sync may be deleting products.")
            print(f"  Disable Shopify's data source in Merchant Center settings.")

    return inserted, errors


def batch_delete_products(service, offer_ids, dry_run=False):
    """Delete products via batch API."""
    total = len(offer_ids)
    deleted = 0
    errors = 0

    for i in range(0, total, BATCH_SIZE):
        batch = offer_ids[i:i + BATCH_SIZE]
        batch_body = {
            "entries": [
                {
                    "batchId": idx,
                    "merchantId": MERCHANT_ID,
                    "method": "delete",
                    "productId": f"online:{CONTENT_LANGUAGE}:{TARGET_COUNTRY}:{oid}",
                }
                for idx, oid in enumerate(batch)
            ]
        }

        if dry_run:
            deleted += len(batch)
            continue

        try:
            result = service.products().custombatch(body=batch_body).execute()
            for entry in result.get("entries", []):
                if entry.get("errors"):
                    errors += 1
                else:
                    deleted += 1
        except Exception as e:
            errors += len(batch)
            print(f"  BATCH DELETE ERROR: {e}")

        if not dry_run:
            time.sleep(0.5)

    return deleted, errors


# ─── MAIN ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Sync online-tagged Shopify products to Google Merchant Center"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be synced without making changes",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Process only first N products",
    )
    parser.add_argument(
        "--no-delete", action="store_true",
        help="Don't delete stale products from Merchant Center",
    )
    parser.add_argument(
        "--delete-all", action="store_true",
        help="Delete ALL products from Merchant Center (clean slate)",
    )
    args = parser.parse_args()

    # ── Google Auth
    print("Authenticating with Google Merchant Center...")
    creds = get_google_credentials()
    service = build("content", "v2.1", credentials=creds)
    print("  Connected to Merchant Center")

    if args.delete_all:
        print("\nFetching existing Merchant Center products...")
        existing = get_existing_merchant_products(service)
        print(f"  Found {len(existing)} products in Merchant Center")
        if existing:
            print(f"\nDeleting ALL {len(existing)} products...")
            deleted, errs = batch_delete_products(
                service, list(existing.keys()), dry_run=args.dry_run
            )
            print(f"  Deleted: {deleted}, Errors: {errs}")
        return

    # ── Shopify Auth
    print("\nAuthenticating with Shopify...")
    shopify_token = get_shopify_token()
    print("  Got Shopify access token")

    # ── Fetch online products from Shopify
    print("\nFetching online-tagged products from Shopify...")
    products = fetch_online_products(shopify_token, limit=args.limit)
    print(f"  Fetched {len(products)} online products")

    # ── Build merchant entries (one per variant)
    print("\nBuilding Merchant Center product entries...")
    merchant_products = []
    skipped_no_image = 0
    skipped_no_inventory = 0

    for product in products:
        for v_edge in product["variants"]["edges"]:
            variant = v_edge["node"]

            # Skip out-of-stock variants
            inv = variant.get("inventoryQuantity", 0) or 0
            if inv <= 0:
                skipped_no_inventory += 1
                continue

            entry = build_merchant_product(product, variant)

            # Must have image
            if not entry.get("imageLink"):
                skipped_no_image += 1
                continue

            merchant_products.append(entry)

    print(f"  Product entries to sync: {len(merchant_products)}")
    print(f"  Skipped (no inventory): {skipped_no_inventory}")
    print(f"  Skipped (no image): {skipped_no_image}")

    # ── Fetch existing Merchant Center products
    print("\nFetching existing Merchant Center products...")
    existing = get_existing_merchant_products(service)
    print(f"  Found {len(existing)} products in Merchant Center")

    # ── Determine what to insert/delete
    new_offer_ids = {p["offerId"] for p in merchant_products}
    existing_offer_ids = set(existing.keys())

    to_delete = existing_offer_ids - new_offer_ids
    to_insert = merchant_products  # Always upsert all (insert = upsert in Content API)

    print(f"\n  Will upsert: {len(to_insert)} products")
    print(f"  Will delete: {len(to_delete)} stale products")

    if args.dry_run:
        print("\n── DRY RUN ── No changes will be made.\n")
        if to_delete and not args.no_delete:
            print(f"Would DELETE {len(to_delete)} stale products:")
            for oid in list(to_delete)[:20]:
                print(f"  - {oid}")
            if len(to_delete) > 20:
                print(f"  ... and {len(to_delete) - 20} more")

        print(f"\nWould UPSERT {len(to_insert)} products")
        for p in to_insert[:10]:
            print(f"  + [{p['offerId']}] {p['title'][:60]} @ ${p['price']['value']}")
        if len(to_insert) > 10:
            print(f"  ... and {len(to_insert) - 10} more")

        print(f"\n── Summary (dry run) ──")
        print(f"  Shopify online products: {len(products)}")
        print(f"  Merchant entries:        {len(merchant_products)}")
        print(f"  Would upsert:            {len(to_insert)}")
        print(f"  Would delete:            {len(to_delete)}")
        return

    # ── Delete stale products
    if to_delete and not args.no_delete:
        print(f"\nDeleting {len(to_delete)} stale products from Merchant Center...")
        del_ok, del_err = batch_delete_products(service, list(to_delete))
        print(f"  Deleted: {del_ok}, Errors: {del_err}")

    # ── Upsert products
    print(f"\nUpserting {len(to_insert)} products to Merchant Center...")
    ins_ok, ins_err = batch_insert_products(service, to_insert)

    # ── Summary
    print("\n══════════════════════════════════════")
    print("  SUMMARY")
    print("══════════════════════════════════════")
    print(f"  Shopify online products: {len(products)}")
    print(f"  Merchant entries built:  {len(merchant_products)}")
    print(f"  Upserted:               {ins_ok}" + (f" ({ins_err} failed)" if ins_err else ""))
    if to_delete and not args.no_delete:
        print(f"  Deleted stale:          {len(to_delete)}")
    print("══════════════════════════════════════")


if __name__ == "__main__":
    main()
