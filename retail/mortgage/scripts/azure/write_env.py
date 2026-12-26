"""Turns the deployment outputs that demo-up prints into .env.azure (gitignored).
It holds resource names and addresses only, no secrets."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAMES = {"resourceGroup": "AZURE_RESOURCE_GROUP", "storageAccountName": "AZURE_STORAGE_ACCOUNT",
         "storageAccountUrl": "AZURE_STORAGE_ACCOUNT_URL", "keyVaultName": "AZURE_KEY_VAULT_NAME",
         "keyVaultUrl": "AZURE_KEY_VAULT_URL", "appInsightsName": "AZURE_APP_INSIGHTS_NAME",
         "agentIdentityClientId": "AZURE_AGENT_IDENTITY_CLIENT_ID", "openAiName": "AZURE_OPENAI_NAME",
         "location": "AZURE_LOCATION", "benchJobName": "AZURE_BENCH_JOB", "mcpUrl": "AZURE_MCP_URL"}

outputs = json.loads(Path(sys.argv[1]).read_text() if Path(sys.argv[1]).exists() else sys.argv[1])
lines = [f"{env}={outputs[k]['value']}" for k, env in NAMES.items() if k in outputs]
extra = sys.argv[2:]        # e.g. APPLICATIONINSIGHTS_CONNECTION_STRING=... fetched by the script
(ROOT / ".env.azure").write_text("# Written by demo-up. Resource names only; safe to delete.\n"
                                 + "\n".join(lines + extra) + "\n")
print(f"Wrote {len(lines) + len(extra)} values to .env.azure")
