#!/bin/bash
# GotTheLook — Daily product sync pipeline
# 1. Tag online-ready products
# 2. Sync Shopify Google channel
# 3. Push to Google Merchant Center

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="/tmp/gotthelook_sync_$(date +%Y%m%d_%H%M%S).log"

echo "=== GotTheLook Sync Pipeline — $(date) ===" | tee "$LOG"

echo -e "\n[1/3] Tagging online products..." | tee -a "$LOG"
python3 "$SCRIPT_DIR/tag_online_products.py" --skip-collection 2>&1 | tee -a "$LOG"

echo -e "\n[2/3] Syncing Google channel..." | tee -a "$LOG"
python3 "$SCRIPT_DIR/sync_google_channel.py" 2>&1 | tee -a "$LOG"

echo -e "\n[3/3] Pushing to Google Merchant Center..." | tee -a "$LOG"
python3 "$SCRIPT_DIR/sync_google_merchant.py" 2>&1 | tee -a "$LOG"

echo -e "\n=== Done — $(date) ===" | tee -a "$LOG"
echo "Log saved to: $LOG"
