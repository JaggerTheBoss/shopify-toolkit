# Shopify Store Toolkit

AI-powered product management scripts for Shopify stores. Built with Claude Code.

## What's Included

### Product Scripts (`scripts/`)
| Script | What it does |
|--------|-------------|
| `tag_online_products.py` | Auto-tag products that are online-ready (has image, 5+ inventory, <12mo old) |
| `clean_tags.py` | Remove junk tags (discount codes, numeric IDs, promos) and normalize duplicates |
| `smart_tags.py` | AI-generated search tags using Claude (e.g. "date night dress", "club heels") |
| `restyle_titles.py` | AI-powered PLT-style title rewriting using Claude vision |
| `strip_color_titles.py` | Remove leading color from titles when product has 2+ color variants |
| `optimize_products.py` | SEO-optimize titles and fix product type taxonomy |
| `draft_dead_products.py` | Draft products with 0 inventory or ghost stock |
| `sync_tiktok_products.py` | Publish/unpublish products on TikTok channel based on "online" tag |
| `sync_google_channel.py` | Publish/unpublish products on Google & YouTube channel |
| `sync_google_merchant.py` | Push products to Google Merchant Center via Content API |
| `sync_all.sh` | Run the full daily sync pipeline (tag → Google channel → Merchant Center) |

### AI Search (`search/`)
| Script | What it does |
|--------|-------------|
| `embed_products.py` | Build vector embeddings for semantic product search |
| `sync_new_products.py` | Incremental sync — embed new/updated products |
| `server.py` | Flask API server for AI-powered search (port 8877) |

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/YOUR_USER/shopify-toolkit.git
cd shopify-toolkit

# 2. Set up credentials
cp .env.example .env
# Edit .env with your Shopify store URL, client ID, and client secret
# See SHOPIFY_API_GUIDE.md for how to create a custom app

# 3. Install Python deps
pip install anthropic  # only needed for AI scripts

# 4. Run a script
python scripts/tag_online_products.py --dry-run
```

Every script supports `--dry-run` to preview changes without modifying anything.

## How Auth Works

All scripts use a shared auth module (`scripts/shopify_auth.py`) that reads credentials from `.env` and gets a fresh OAuth token on each run. No manual login needed.

## For AI Scripts

`smart_tags.py` and `restyle_titles.py` use Claude to generate tags and titles. Set `ANTHROPIC_API_KEY` in your `.env` or environment.

## For Google Merchant Sync

`sync_google_merchant.py` needs Google OAuth credentials. Download your OAuth client JSON from Google Cloud Console and save it as `scripts/google_oauth_client.json`. First run will open a browser for consent.
