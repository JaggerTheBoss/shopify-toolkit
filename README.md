# Shopify Claude Toolkit

Connect Claude Code to your Shopify store and build/manage everything through the API. Products, themes, pages, images, orders — all controllable from your terminal.

## How It Works

1. Create a custom app in your Shopify admin
2. Drop your credentials into a `.env` file
3. Claude Code uses OAuth `client_credentials` to get a fresh API token every session
4. Full read/write access to your store — no browser automation needed

## What Claude Code Can Do With This

| Capability | Example |
|---|---|
| **Products** | Create/edit products, update titles, tags, descriptions, pricing, variants |
| **Theme Development** | Read/write Liquid templates, sections, JSON configs, CSS, JS — build entire themes |
| **Images & Files** | Upload product images, hero banners, and assets via staged uploads |
| **Pages** | Create and publish pages (About Us, FAQ, Landing Pages) |
| **Orders** | Read orders, create draft orders, manage fulfillments |
| **Inventory** | Update stock levels, manage locations |
| **Navigation** | Set up header/footer menus and link structure |
| **SEO** | Optimize product titles, meta descriptions, URL handles |
| **Discounts** | Create and manage discount codes and price rules |
| **Shipping** | Configure shipping rates and zones |
| **Customers** | Read/manage customer data |
| **Translations** | Manage store translations for multi-language |

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/JaggerTheBoss/shopify-claude-toolkit.git
cd shopify-claude-toolkit

# 2. Set up credentials (see SHOPIFY_API_GUIDE.md for detailed steps)
cp .env.example .env
# Edit .env with your store URL, client ID, and client secret

# 3. Test connection
python scripts/shopify_auth.py
```

Then open Claude Code in this directory and tell it what you want to build. It will use `shopify_auth.py` to connect and manage your store.

## Initial Setup

See **[SHOPIFY_API_GUIDE.md](SHOPIFY_API_GUIDE.md)** for the full step-by-step setup:
- Creating a Shopify custom app
- Choosing the right API scopes
- Getting your Client ID and Client Secret
- Connecting Claude Code to your store
- Reconnecting in new sessions

## Connecting Each Session

Every time you start a new Claude Code session:

```python
# Claude will run this automatically when it needs to connect
from scripts.shopify_auth import get_oauth_token, graphql_request

token = get_oauth_token()  # Fresh token, valid ~24 hours
result = graphql_request('{ shop { name } }', token=token)
```

The OAuth token is generated fresh each time — no manual login, no expired tokens to deal with.

## Project Structure

```
shopify-claude-toolkit/
├── .env.example          # Template for your credentials
├── SHOPIFY_API_GUIDE.md  # Detailed setup and connection guide
├── scripts/
│   └── shopify_auth.py   # Shared auth module (OAuth + GraphQL + REST clients)
├── assets/               # Theme assets (CSS, JS, images)
├── config/               # Theme config files
├── layout/               # Theme layout templates
├── locales/              # Translation files
├── sections/             # Theme sections (Liquid)
├── snippets/             # Theme snippets (Liquid)
└── templates/            # Theme page templates
```

## Included Scripts

| Script | What it does |
|---|---|
| `scripts/shopify_auth.py` | Shared auth module — OAuth token generation, GraphQL client, REST client |
| `scripts/tag_online_products.py` | Auto-tag products based on inventory/image/age rules |
| `scripts/clean_tags.py` | Remove junk tags and normalize duplicates |
| `scripts/smart_tags.py` | AI-generated search tags using Claude |
| `scripts/restyle_titles.py` | AI-powered title rewriting using Claude vision |
| `scripts/optimize_products.py` | SEO-optimize titles and fix product type taxonomy |
| `scripts/draft_dead_products.py` | Draft products with 0 inventory |
| `scripts/sync_tiktok_products.py` | Sync products to TikTok channel |
| `scripts/sync_google_channel.py` | Sync products to Google & YouTube channel |
| `scripts/sync_google_merchant.py` | Push products to Google Merchant Center |

All scripts support `--dry-run` to preview changes without modifying anything.

## API Quick Reference

### GraphQL (products, themes, files, etc.)
```python
from scripts.shopify_auth import get_oauth_token, graphql_request

token = get_oauth_token()

# Query products
result = graphql_request('{ products(first: 10) { edges { node { id title } } } }', token=token)

# Mutate — update a product
result = graphql_request('''
  mutation {
    productUpdate(input: { id: "gid://shopify/Product/123", title: "New Title" }) {
      product { id title }
      userErrors { field message }
    }
  }
''', token=token)
```

### REST (pages, menus, collections, etc.)
```python
from scripts.shopify_auth import get_oauth_token, rest_request

token = get_oauth_token()

# Read pages
pages = rest_request('GET', '/pages.json', token=token)

# Create a page
rest_request('POST', '/pages.json', body={
    'page': {'title': 'About Us', 'body_html': '<p>Our story...</p>'}
}, token=token)

# Read/write theme assets
asset = rest_request('GET', '/themes/THEME_ID/assets.json?asset[key]=templates/index.json', token=token)
rest_request('PUT', f'/themes/THEME_ID/assets.json', body={
    'asset': {'key': 'sections/hero.liquid', 'value': '<section>...</section>'}
}, token=token)
```

### File Uploads (images)
```python
# 1. Create a staged upload
result = graphql_request('''
  mutation {
    stagedUploadsCreate(input: [{
      resource: IMAGE,
      filename: "hero.png",
      mimeType: "image/png",
      httpMethod: POST
    }]) {
      stagedTargets { url parameters { name value } }
      userErrors { field message }
    }
  }
''', token=token)

# 2. Upload the file to the staged URL
# 3. Attach to product with productCreateMedia or productUpdate
```

## Requirements

- Python 3.7+ (uses only stdlib — no pip installs needed for core functionality)
- `anthropic` package (only for AI-powered scripts: `smart_tags.py`, `restyle_titles.py`)
- A Shopify store with a custom app configured

## Built With

Built for use with [Claude Code](https://claude.ai/claude-code) — Anthropic's CLI for Claude.
