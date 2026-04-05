# Shopify API Connection Guide

## Setup

1. Go to your Shopify admin: **Settings > Apps and sales channels > Develop apps**
2. Create a custom app called "ClaudeCode" (or whatever you want)
3. Give it these scopes: `read_products, write_products, read_themes, write_themes`
4. Copy the **Client ID** and **Client secret**
5. Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
# Edit .env with your store URL, client ID, and client secret
```

## How Auth Works

All scripts use OAuth `client_credentials` grant to get a fresh token every time. No manual login needed. The shared module `scripts/shopify_auth.py` handles this automatically by reading from `.env`.

### Making API calls (Python):
```python
from shopify_auth import get_oauth_token, graphql_request

token = get_oauth_token()
result = graphql_request('{ shop { name } }', token=token)
```

### GraphQL endpoint:
```
https://YOUR-STORE.myshopify.com/admin/api/2024-01/graphql.json
```

## Important Notes
- Token is generated fresh each time — never expires
- Do NOT add "Bearer" prefix — use the raw token with `X-Shopify-Access-Token` header
- All credentials are in `.env` (gitignored) — never committed to repo

## Shopify CLI (for theme work)
```bash
shopify auth login
shopify theme list --store YOUR-STORE.myshopify.com
shopify theme push --store YOUR-STORE.myshopify.com --theme THEME_ID --allow-live
shopify theme dev --store YOUR-STORE.myshopify.com --theme THEME_ID
```

## Finding Publication IDs

Some scripts need publication IDs for channel sync (TikTok, Google, etc.). Find yours:

```graphql
{
  publications(first: 10) {
    edges {
      node {
        id
        name
      }
    }
  }
}
```

Add them to your `.env`:
```
TIKTOK_PUBLICATION_ID=gid://shopify/Publication/XXXXX
GOOGLE_PUBLICATION_ID=gid://shopify/Publication/XXXXX
```
