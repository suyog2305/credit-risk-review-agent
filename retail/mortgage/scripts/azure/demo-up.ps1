# Builds the whole Azure demo, loads dummy data, runs the exam, and prints the result.
# Usage: .\scripts\azure\demo-up.ps1 -Email you@example.com [-Location eastus] [-Image <registry/name:tag>]
#   With -Image it also builds phase 5: private network, public access closed except your
#   own IP, and the MCP server and bench job in Container Apps.
# Before the first run: install the Azure CLI, run 'az login', and pip install -e ".[dev,azure]".
param([Parameter(Mandatory = $true)][string]$Email, [string]$Location = "eastus", [string]$Image = "")
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

az account show 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "Please run 'az login' first."; exit 1 }
Write-Host "Subscription: $(az account show --query name -o tsv)"
$me = az ad signed-in-user show --query id -o tsv
$extra = @()
if ($Image) {
  $myIp = (Invoke-RestMethod -Uri "https://api.ipify.org").Trim()   # your public IP, the only one let in
  Write-Host "Phase 5 on: private network, public access only from $myIp, image $Image"
  $extra = @("lockDown=true", "allowedClientIp=$myIp", "image=$Image")
}

Write-Host "1/5 Deploying budget and resources (a few minutes)..."
az deployment sub create --name mqc-demo --location $Location --template-file infra/main.bicep `
  --parameters alertEmail=$Email deployerObjectId=$me @extra `
  --query properties.outputs -o json | Out-File -Encoding utf8 .deploy-outputs.json
if ($LASTEXITCODE -ne 0) { exit 1 }

$out = Get-Content .deploy-outputs.json -Raw | ConvertFrom-Json
$rg = $out.resourceGroup.value
$conn = az resource show -g $rg -n $out.appInsightsName.value --resource-type Microsoft.Insights/components `
  --query properties.ConnectionString -o tsv

Write-Host "2/5 Saving resource names to .env.azure..."
python scripts/azure/write_env.py .deploy-outputs.json "APPLICATIONINSIGHTS_CONNECTION_STRING=$conn"
Remove-Item .deploy-outputs.json

Write-Host "3/5 Waiting 60 seconds for new access rights to take effect..."
Start-Sleep -Seconds 60

Write-Host "4/5 Running the pipeline into your storage account..."
python scripts/pipeline.py --target azure

Write-Host "5/5 Running the exam against Azure..."
if ($out.benchJobName.value) {
  az containerapp job start --name $out.benchJobName.value --resource-group $rg | Out-Null
  Write-Host "Started the bench job inside the private network. Results appear in its logs:"
  Write-Host "  az containerapp job execution list --name $($out.benchJobName.value) --resource-group $rg -o table"
} else {
  python scripts/bench.py --settings config/settings.azure.yaml
}

Write-Host ""
Write-Host "Demo is up in resource group $rg."
Write-Host "When you're done, run .\scripts\azure\demo-down.ps1 so nothing keeps costing money."
