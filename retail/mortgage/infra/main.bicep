// Mortgage QC prototype: everything the Azure demo needs, in one file you can deploy and delete.
// Deploy:  scripts/azure/demo-up.sh   Delete: scripts/azure/demo-down.sh
// Dummy data only. The budget sits on the subscription, so it stays after demo-down.
targetScope = 'subscription'

@description('Azure region for the demo')
param location string = 'eastus'

@description('Short lowercase name used in every resource name')
@minLength(3)
@maxLength(8)
param prefix string = 'mqc'

@description('Email that gets the budget alerts')
param alertEmail string

@description('Object ID of the person running demo-up; gets rights to upload dummy data and set secrets')
param deployerObjectId string

@description('Monthly budget in USD; alerts at 50% and 80% spent and when the forecast passes 100%')
param budgetAmount int = 5

@description('First day of the month the budget starts; defaults to this month')
param budgetStartDate string = '${utcNow('yyyy-MM')}-01'

@description('Also create an Azure OpenAI model deployment (costs money per call; free accounts may have no quota)')
param deployModel bool = false
param openAiModelName string = ''
param openAiModelVersion string = ''

@description('Also create a Data Factory with a landing-to-bronze copy pipeline')
param deployDataFactory bool = false

@description('Phase 5: private network, private endpoints, public access closed. Off for the first demo.')
param lockDown bool = false

@description('Phase 5: your public IP, still allowed in so your laptop can load dummy data')
param allowedClientIp string = ''

@description('Phase 5: container image for the MCP server and bench job; empty skips Container Apps')
param image string = ''

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: '${prefix}-demo-rg'
  location: location
  tags: {
    project: 'mortgage-qc-prototype'
    data: 'dummy-only'
  }
}

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: '${prefix}-monthly-budget'
  properties: {
    category: 'Cost'
    amount: budgetAmount
    timeGrain: 'Monthly'
    timePeriod: {
      startDate: budgetStartDate
    }
    notifications: {
      actual50: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 50
        thresholdType: 'Actual'
        contactEmails: [alertEmail]
      }
      actual80: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 80
        thresholdType: 'Actual'
        contactEmails: [alertEmail]
      }
      forecast100: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 100
        thresholdType: 'Forecasted'
        contactEmails: [alertEmail]
      }
    }
  }
}

module core 'modules/core.bicep' = {
  name: 'mqc-core'
  scope: rg
  params: {
    prefix: prefix
    location: location
    deployerObjectId: deployerObjectId
    deployModel: deployModel
    openAiModelName: openAiModelName
    openAiModelVersion: openAiModelVersion
    lockDown: lockDown
    allowedClientIp: allowedClientIp
  }
}

module network 'modules/network.bicep' = if (lockDown) {
  name: 'mqc-network'
  scope: rg
  params: {
    prefix: prefix
    location: location
    storageAccountId: core.outputs.storageAccountId
    keyVaultId: core.outputs.keyVaultId
  }
}

module apps 'modules/apps.bicep' = if (lockDown && !empty(image)) {
  name: 'mqc-apps'
  scope: rg
  params: {
    prefix: prefix
    location: location
    appsSubnetId: lockDown ? network.outputs.appsSubnetId : ''
    logAnalyticsName: core.outputs.logAnalyticsName
    appInsightsName: core.outputs.appInsightsName
    image: image
    agentIdentityId: core.outputs.agentIdentityId
    agentIdentityClientId: core.outputs.agentIdentityClientId
    storageAccountUrl: core.outputs.blobEndpoint
    keyVaultUrl: core.outputs.keyVaultUri
  }
}

module adf 'modules/datafactory.bicep' = if (deployDataFactory) {
  name: 'mqc-adf'
  scope: rg
  params: {
    prefix: prefix
    location: location
    storageAccountName: core.outputs.storageAccountName
  }
}

output resourceGroup string = rg.name
output storageAccountName string = core.outputs.storageAccountName
output storageAccountUrl string = core.outputs.blobEndpoint
output keyVaultName string = core.outputs.keyVaultName
output keyVaultUrl string = core.outputs.keyVaultUri
output appInsightsName string = core.outputs.appInsightsName
output agentIdentityClientId string = core.outputs.agentIdentityClientId
output openAiName string = core.outputs.openAiName
output location string = location
output lockDown bool = lockDown
output benchJobName string = lockDown && !empty(image) ? apps.outputs.benchJobName : ''
output mcpUrl string = lockDown && !empty(image) ? apps.outputs.mcpUrl : ''
