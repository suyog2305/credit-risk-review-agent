#!/usr/bin/env bash
# Builds the whole Azure demo, loads dummy data, runs the exam, and prints the result.
# Usage: scripts/azure/demo-up.sh you@example.com [region] [image]
#   With an image (from build-image.sh) it also builds phase 5: private network, public
#   access closed except your own IP, and the MCP server and bench job in Container Apps.
# Before the first run: install the Azure CLI, run 'az login', and pip install -e ".[dev,azure]".
set -euo pipefail
cd "$(dirname "$0")/../.."
EMAIL="${1:?Usage: demo-up.sh <email for budget alerts> [region]}"
LOC="${2:-eastus}"
IMAGE="${3:-}"
EXTRA=()
if [ -n "$IMAGE" ]; then
  MYIP=$(curl -s https://api.ipify.org)      # your public IP, the only one let in from outside
  echo "Phase 5 on: private network, public access only from $MYIP, image $IMAGE"
  EXTRA=(lockDown=true allowedClientIp="$MYIP" image="$IMAGE")
fi

az account show >/dev/null 2>&1 || { echo "Please run 'az login' first."; exit 1; }
echo "Subscription: $(az account show --query name -o tsv)"
ME=$(az ad signed-in-user show --query id -o tsv)

echo "1/5 Deploying budget and resources (a few minutes)..."
az deployment sub create --name mqc-demo --location "$LOC" --template-file infra/main.bicep \
  --parameters alertEmail="$EMAIL" deployerObjectId="$ME" "${EXTRA[@]}" \
  --query properties.outputs -o json > .deploy-outputs.json

RG=$(python -c "import json;print(json.load(open('.deploy-outputs.json'))['resourceGroup']['value'])")
APPI=$(python -c "import json;print(json.load(open('.deploy-outputs.json'))['appInsightsName']['value'])")
CONN=$(az resource show -g "$RG" -n "$APPI" --resource-type Microsoft.Insights/components \
  --query properties.ConnectionString -o tsv)

echo "2/5 Saving resource names to .env.azure..."
python scripts/azure/write_env.py .deploy-outputs.json "APPLICATIONINSIGHTS_CONNECTION_STRING=$CONN"
rm -f .deploy-outputs.json

echo "3/5 Waiting 60 seconds for new access rights to take effect..."
sleep 60

echo "4/5 Running the pipeline into your storage account..."
python scripts/pipeline.py --target azure

echo "5/5 Running the exam against Azure..."
JOB=$(grep '^AZURE_BENCH_JOB=' .env.azure | cut -d= -f2-)
if [ -n "$JOB" ]; then
  az containerapp job start --name "$JOB" --resource-group "$RG" >/dev/null
  echo "Started the bench job inside the private network. Results appear in its logs:"
  echo "  az containerapp job execution list --name $JOB --resource-group $RG -o table"
  echo "  (or Log Analytics in the portal, table ContainerAppConsoleLogs_CL)"
else
  python scripts/bench.py --settings config/settings.azure.yaml || true
fi

echo
echo "Demo is up in resource group $RG."
echo "When you're done, run scripts/azure/demo-down.sh so nothing keeps costing money."
