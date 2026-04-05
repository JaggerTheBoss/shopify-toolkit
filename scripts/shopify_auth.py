"""
Shared Shopify auth + GraphQL client.
Reads credentials from .env in project root (or environment variables).

Required env vars:
  SHOPIFY_STORE          - e.g. my-store.myshopify.com
  SHOPIFY_CLIENT_ID      - Custom app client ID
  SHOPIFY_CLIENT_SECRET  - Custom app client secret

Optional:
  SHOPIFY_API_VERSION    - defaults to 2024-01
"""

import json
import os
import urllib.request
from pathlib import Path


def _load_dotenv():
    """Load .env from project root (parent of scripts/)."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'\"")
            if key not in os.environ:
                os.environ[key] = value


_load_dotenv()

SHOP = os.environ.get("SHOPIFY_STORE", "")
CLIENT_ID = os.environ.get("SHOPIFY_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("SHOPIFY_CLIENT_SECRET", "")
API_VERSION = os.environ.get("SHOPIFY_API_VERSION", "2024-01")

if not SHOP or not CLIENT_ID or not CLIENT_SECRET:
    raise RuntimeError(
        "Missing Shopify credentials. Set SHOPIFY_STORE, SHOPIFY_CLIENT_ID, "
        "SHOPIFY_CLIENT_SECRET in .env or environment variables."
    )

GRAPHQL_URL = f"https://{SHOP}/admin/api/{API_VERSION}/graphql.json"
REST_BASE = f"https://{SHOP}/admin/api/{API_VERSION}"


def get_oauth_token():
    """Get a fresh admin API token via OAuth client_credentials grant."""
    data = json.dumps({
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "grant_type": "client_credentials"
    }).encode()
    req = urllib.request.Request(
        f"https://{SHOP}/admin/oauth/access_token",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())["access_token"]


def graphql_request(query, variables=None, token=None):
    """Make a GraphQL request to Shopify Admin API."""
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": token,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def graphql_request_strict(query, variables=None, token=None):
    """Like graphql_request but raises on GraphQL errors."""
    body = graphql_request(query, variables, token)
    if body.get("errors"):
        raise RuntimeError(f"GraphQL errors: {body['errors']}")
    return body["data"]


def rest_request(method, path, body=None, token=None):
    """Make a REST API request to Shopify Admin API."""
    url = f"{REST_BASE}{path}"
    encoded = json.dumps(body).encode("utf-8") if body else None
    req = urllib.request.Request(
        url,
        data=encoded,
        method=method,
        headers={
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": token,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))
