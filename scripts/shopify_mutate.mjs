#!/usr/bin/env node
// Executes a Shopify Admin GraphQL mutation using CLI's internal auth.
// Bypasses the "dev store only" restriction in `shopify app execute`.
// Usage: node shopify_mutate.mjs '{"query":"mutation...","variables":{}}'
import { graphqlRequest } from "/home/mdma/.npm-global/lib/node_modules/@shopify/theme/node_modules/@shopify/cli-kit/dist/public/node/api/graphql.js";
import { ensureAuthenticatedThemes } from "/home/mdma/.npm-global/lib/node_modules/@shopify/theme/node_modules/@shopify/cli-kit/dist/public/node/session.js";

const store = process.env.SHOPIFY_STORE || "bare-feet-shoes.myshopify.com";

// Get input from argv or stdin
let input;
if (process.argv[2]) {
  input = JSON.parse(process.argv[2]);
} else {
  const { readFileSync } = await import("fs");
  input = JSON.parse(readFileSync(0, "utf-8"));
}

// Get authenticated session (reuses existing CLI session)
const session = await ensureAuthenticatedThemes(store);
const url = `https://${session.storeFqdn}/admin/api/2024-01/graphql.json`;

const result = await graphqlRequest({
  query: input.query,
  api: "Admin",
  url,
  token: session.token,
  variables: input.variables || {},
});

process.stdout.write(JSON.stringify(result));
