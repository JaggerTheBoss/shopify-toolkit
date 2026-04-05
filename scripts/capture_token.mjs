#!/usr/bin/env node
// Monkey-patches Node's https.request to capture the Shopify admin token,
// then runs `shopify theme list` to trigger an authenticated request.
import { spawn } from "child_process";
import { writeFileSync } from "fs";
import Module from "module";

// Patch https before the CLI loads
const origLoad = Module._load;
let captured = false;

Module._load = function(request, parent, isMain) {
  const mod = origLoad.apply(this, arguments);

  if (request === "https" && !captured) {
    const origRequest = mod.request;
    mod.request = function(opts, cb) {
      if (opts?.headers) {
        const token = opts.headers["X-Shopify-Access-Token"] || opts.headers["x-shopify-access-token"];
        if (token && !captured) {
          captured = true;
          writeFileSync("/tmp/shopify_admin_token.txt", token);
          console.error(`TOKEN_CAPTURED:${token}`);
        }
      }
      return origRequest.apply(this, arguments);
    };
  }
  return mod;
};

// Now spawn shopify theme list
const store = process.env.SHOPIFY_STORE || "bare-feet-shoes.myshopify.com";
const child = spawn("shopify", ["theme", "list", "--store", store], {
  stdio: ["inherit", "pipe", "pipe"],
  env: { ...process.env, NODE_OPTIONS: "" },
});

child.stdout.on("data", () => {});
child.stderr.on("data", () => {});
child.on("close", (code) => {
  if (captured) {
    console.log("Token captured and saved to /tmp/shopify_admin_token.txt");
  } else {
    console.error("Failed to capture token");
  }
  process.exit(code);
});
