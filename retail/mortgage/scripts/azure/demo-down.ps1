# Deletes everything demo-up created, except the budget (which stays as your guard).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
if (-not (Test-Path .env.azure)) { Write-Host "No .env.azure found; nothing to delete."; exit 0 }
$envs = @{}
Get-Content .env.azure | Where-Object { $_ -match "^[A-Z_]+=" } | ForEach-Object {
  $k, $v = $_ -split "=", 2; $envs[$k] = $v }

Write-Host "Deleting resource group $($envs.AZURE_RESOURCE_GROUP) (a few minutes)..."
az group delete --name $envs.AZURE_RESOURCE_GROUP --yes
Write-Host "Purging the deleted Key Vault so its name can be reused next time..."
az keyvault purge --name $envs.AZURE_KEY_VAULT_NAME
if ($envs.AZURE_OPENAI_NAME) {
  az cognitiveservices account purge --name $envs.AZURE_OPENAI_NAME `
    --resource-group $envs.AZURE_RESOURCE_GROUP --location $envs.AZURE_LOCATION
}
Remove-Item .env.azure
Write-Host "Done. Only the budget remains."
