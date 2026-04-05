#!/usr/bin/env node
// Bridge script: reads GraphQL query from stdin or args, executes via Shopify CLI auth, outputs JSON
// Usage: echo '{"query":"...","variables":{}}' | node shopify_gql.mjs
//   or:  node shopify_gql.mjs --query '...' --variables '{}'
import { execSync } from "child_process";
import fs from "fs";

const args = process.argv.slice(2);
let query, variables;

// Parse args
const qIdx = args.indexOf("--query");
const vIdx = args.indexOf("--variables");
if (qIdx !== -1) query = args[qIdx + 1];
if (vIdx !== -1) variables = args[vIdx + 1];

// Or read from stdin
if (!query) {
  const input = fs.readFileSync(0, "utf-8").trim();
  const parsed = JSON.parse(input);
  query = parsed.query;
  variables = parsed.variables ? JSON.stringify(parsed.variables) : undefined;
}

const outFile = `/tmp/shopify_gql_${process.pid}.json`;
const cmd = [
  "shopify", "app", "execute",
  "--store", process.env.SHOPIFY_STORE || "bare-feet-shoes.myshopify.com",
  "--path", new URL("..", import.meta.url).pathname,
  "--query", JSON.stringify(query),
  "--output-file", outFile,
];
if (variables) cmd.push("--variables", variables);

try {
  execSync(cmd.join(" "), { stdio: ["inherit", "pipe", "pipe"], timeout: 60000 });
  const result = fs.readFileSync(outFile, "utf-8");
  fs.unlinkSync(outFile);
  process.stdout.write(result);
} catch (e) {
  process.stderr.write(e.stderr?.toString() || e.message);
  process.exit(1);
}
