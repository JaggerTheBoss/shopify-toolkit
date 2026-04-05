# Connecting Claude Code to Shopify

This guide walks you through creating a Shopify custom app and connecting Claude Code to your store's Admin API.

## Step 1: Enable Custom App Development

1. Go to your Shopify admin: `your-store.myshopify.com/admin`
2. Navigate to **Settings** (bottom left) > **Apps and sales channels**
3. Click **Develop apps** (top right)
4. If prompted, click **Allow custom app development** and confirm

## Step 2: Create a Custom App

1. Click **Create an app**
2. Name it `ClaudeCode` (or whatever you want)
3. Click **Create app**

## Step 3: Configure API Scopes

1. Click **Configure Admin API scopes**
2. Select the scopes you need (see Recommended Scopes below)
3. Click **Save**

### Recommended Scopes

For full store management (building themes, managing products, creating pages, uploading images):

```
read_content, write_content, read_customers, write_customers, read_discounts, write_discounts, read_draft_orders, write_draft_orders, read_files, write_files, read_fulfillments, write_fulfillments, read_inventory, write_inventory, read_locations, read_orders, write_orders, read_online_store_navigation, write_online_store_navigation, read_online_store_pages, read_products, write_products, read_shipping, write_shipping, read_themes, write_themes, read_translations, write_translations
```

For minimal access (just products and themes):

```
read_products, write_products, read_themes, write_themes
```

**Note:** Some scopes require Shopify approval (e.g., `read_all_orders`, `read_customer_payment_methods`). If Shopify says "Contains invalid scopes," remove scopes one at a time until it accepts. The recommended list above has been tested and works for custom apps.

## Step 4: Install the App and Get Credentials

1. Click **Install app** (top right) and confirm
2. On the **API credentials** tab, you'll see:
   - **Client ID** — a hex string (32 characters)
   - **Client secret** — starts with `shpss` followed by an underscore and hex string
3. Copy both values

**Important:** You do NOT need the "Admin API access token" (the `shpat_` token shown after install). This toolkit uses OAuth `client_credentials` which generates a fresh token automatically from your Client ID + Client Secret.

## Step 5: Configure Your .env File

```bash
cp .env.example .env
```

Edit `.env`:

```
SHOPIFY_STORE=your-store.myshopify.com
SHOPIFY_CLIENT_ID=your_client_id_here
SHOPIFY_CLIENT_SECRET=your_client_secret_here
```

## Step 6: Test the Connection

Run this in your terminal or have Claude Code run it:

```python
python -c "
from scripts.shopify_auth import get_oauth_token, graphql_request
token = get_oauth_token()
result = graphql_request('{ shop { name url } }', token=token)
print(result)
"
```

If you see your shop name, you're connected.

## How Auth Works

```
┌─────────────┐    Client ID + Secret    ┌─────────────────┐
│ Claude Code  │ ──────────────────────> │ Shopify OAuth    │
│              │ <────────────────────── │ /admin/oauth/    │
│              │    shpat_ access token   │ access_token     │
│              │                          └─────────────────┘
│              │    X-Shopify-Access-Token
│              │ ──────────────────────> ┌─────────────────┐
│              │ <────────────────────── │ Shopify Admin    │
└─────────────┘    JSON response         │ API (GraphQL/   │
                                         │ REST)            │
                                         └─────────────────┘
```

1. `shopify_auth.py` reads Client ID and Client Secret from `.env`
2. POSTs to `https://your-store.myshopify.com/admin/oauth/access_token` with `grant_type: client_credentials`
3. Receives a fresh `shpat_` access token (valid ~24 hours)
4. Uses this token in the `X-Shopify-Access-Token` header for all API calls

The token is generated fresh on every script run — no manual login, no token rotation, no expiry issues.

## Connecting in Each New Session

When you start a new Claude Code session in this directory, Claude can connect by running:

```python
from scripts.shopify_auth import get_oauth_token, graphql_request, rest_request

token = get_oauth_token()
```

That's it. The token works for both GraphQL and REST API calls:

```python
# GraphQL — products, themes, files, mutations
graphql_request('{ products(first: 5) { edges { node { id title } } } }', token=token)

# REST — pages, menus, theme assets, collections
rest_request('GET', '/pages.json', token=token)
rest_request('GET', '/themes/THEME_ID/assets.json?asset[key]=templates/index.json', token=token)
```

## Common Operations

### Read all products
```python
graphql_request('{ products(first: 50) { edges { node { id title status tags } } } }', token=token)
```

### Update a product
```python
graphql_request('''mutation { productUpdate(input: {
  id: "gid://shopify/Product/123", title: "New Title"
}) { product { id } userErrors { message } } }''', token=token)
```

### List themes
```python
graphql_request('{ themes(first: 5) { edges { node { id name role } } } }', token=token)
```

### Read a theme file
```python
rest_request('GET', '/themes/THEME_ID/assets.json?asset[key]=sections/hero.liquid', token=token)
```

### Write a theme file
```python
rest_request('PUT', '/themes/THEME_ID/assets.json', body={
    'asset': {'key': 'sections/hero.liquid', 'value': '<section>...</section>'}
}, token=token)
```

### Create a page
```python
rest_request('POST', '/pages.json', body={
    'page': {'title': 'About Us', 'body_html': '<h1>About Us</h1><p>Our story</p>', 'published': True}
}, token=token)
```

### Upload an image
```python
# Step 1: Create staged upload
graphql_request('''mutation { stagedUploadsCreate(input: [{
  resource: IMAGE, filename: "hero.png", mimeType: "image/png", httpMethod: POST
}]) { stagedTargets { url parameters { name value } } userErrors { message } } }''', token=token)

# Step 2: POST file to the staged URL
# Step 3: Attach to product via productCreateMedia mutation
```

### Publish a theme
```python
graphql_request('''mutation { themePublish(id: "gid://shopify/OnlineStoreTheme/THEME_ID") {
  theme { id name role } userErrors { message }
} }''', token=token)
```

## Shopify CLI (Alternative for Theme Work)

For live theme preview during development:

```bash
shopify auth login
shopify theme dev --store your-store.myshopify.com --theme THEME_ID
```

For pushing a local theme directory:

```bash
shopify theme push --store your-store.myshopify.com --theme THEME_ID --allow-live
```

## Troubleshooting

| Problem | Solution |
|---|---|
| `401 Unauthorized` | Check Client ID and Client Secret in `.env`. Make sure you're using the Client Secret (starts with `shpss`), not the API access token (starts with `shpat`). |
| `403 Forbidden` | The scope you need isn't granted. Go to your custom app > Configure Admin API scopes and add it. |
| `Contains invalid scopes` | Remove restricted scopes. Use the recommended list above. |
| `Missing Shopify credentials` | Make sure `.env` exists in the project root with all 3 required values. |
| Token expired | Tokens last ~24 hours. Just run `get_oauth_token()` again — it generates a fresh one. |

## API Version

Default is `2024-01`. To change, set in `.env`:

```
SHOPIFY_API_VERSION=2025-01
```

Check available versions at [Shopify API versioning](https://shopify.dev/docs/api/usage/versioning).
