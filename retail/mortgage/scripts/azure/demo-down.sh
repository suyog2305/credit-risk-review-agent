#!/usr/bin/env bash
# Deletes everything demo-up created, except the budget (which stays as your guard).
set -euo pipefail
cd "$(dirname "$0")/../.."
[ -f .env.azure ] || { echo "No .env.azure found; nothing to delete."; exit 0; }
set -a; . ./.env.azure; set +a

echo "Deleting resource group $AZURE_RESOURCE_GROUP (a few minutes)..."
az group delete --name "$AZURE_RESOURCE_GROUP" --yes
echo "Purging the deleted Key Vault so its name can be reused next time..."
az keyvault purge --name "$AZURE_KEY_VAULT_NAME" || true
if [ -n "${AZURE_OPENAI_NAME:-}" ]; then
  az cognitiveservices account purge --name "$AZURE_OPENAI_NAME" \
    --resource-group "$AZURE_RESOURCE_GROUP" --location "$AZURE_LOCATION" || true
fi
rm -f .env.azure
echo "Done. Only the budget remains."
