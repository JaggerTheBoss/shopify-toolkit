#!/usr/bin/env node
// Extracts the Shopify Admin API token using CLI's theme auth (same as shopify theme list)
import { ensureAuthenticatedThemes } from "/home/mdma/.npm-global/lib/node_modules/@shopify/theme/node_modules/@shopify/cli-kit/dist/public/node/session.js";
import fs from "fs";

const store = process.argv[2] || process.env.SHOPIFY_STORE || "bare-feet-shoes.myshopify.com";
const session = await ensureAuthenticatedThemes(store, undefined, [], false);
fs.writeFileSync("/tmp/shopify_admin_token.txt", session.token);
console.log(JSON.stringify({ token: session.token, storeFqdn: session.storeFqdn }));
