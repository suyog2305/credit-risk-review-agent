// Core demo resources: logs, storage with the medallion containers, Key Vault,
// one identity for the agents, and (optionally) an Azure OpenAI model.
param prefix string
param location string = resourceGroup().location
param deployerObjectId string
param deployModel bool = false
param openAiModelName string = ''
param openAiModelVersion string = ''

@description('Phase 5: close public access to storage and Key Vault (private endpoints are added by network.bicep)')
param lockDown bool = false

@description('Phase 5: one public IP still allowed in, so your laptop can load dummy data; empty closes public access fully')
param allowedClientIp string = ''

var suffix = uniqueString(resourceGroup().id)
var publicAccess = lockDown && empty(allowedClientIp) ? 'Disabled' : 'Enabled'
var storageAcls = lockDown ? {
  defaultAction: 'Deny'
  bypass: 'AzureServices'
  ipRules: empty(allowedClientIp) ? [] : [
    {
      value: allowedClientIp
      action: 'Allow'
    }
  ]
} : {
  defaultAction: 'Allow'
  bypass: 'AzureServices'
}
var vaultAcls = lockDown ? {
  defaultAction: 'Deny'
  bypass: 'AzureServices'
  ipRules: empty(allowedClientIp) ? [] : [
    {
      value: allowedClientIp
    }
  ]
} : {
  defaultAction: 'Allow'
  bypass: 'AzureServices'
}
var storageName = toLower(take(replace('${prefix}st${suffix}', '-', ''), 24))
var containerNames = [
  'landing'   // where bank systems drop files
  'bronze'    // raw copies, never edited
  'silver'    // cleaned to the data dictionary
  'gold'      // what the agents read
  'lineage'   // record of every hop
]
// Built-in Azure role IDs (the same in every tenant)
var roles = {
  blobDataReader: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'
  blobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  kvSecretsOfficer: 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
  openAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs-${suffix}'
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    workspaceCapping: {
      dailyQuotaGb: 1 // hard cap on log volume per day, a cost guard
    }
  }
}

resource appi 'Microsoft.Insights/components@2020-02-02' = {
  name: '${prefix}-appi-${suffix}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

resource st 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageName
  location: location
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    isHnsEnabled: true            // Data Lake Gen2: real folders
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false   // Entra sign-in only, no account keys
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: publicAccess
    networkAcls: storageAcls
  }
}

resource blobSvc 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: st
  name: 'default'
}

resource containers 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = [for c in containerNames: {
  parent: blobSvc
  name: c
}]

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: '${prefix}-kv-${suffix}'
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: publicAccess
    networkAcls: vaultAcls
  }
}

resource agentId 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${prefix}-agent-id'
  location: location
}

// The agents' identity may only read gold, and read secrets.
resource agentGoldReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(containers[3].id, agentId.id, roles.blobDataReader)
  scope: containers[3]
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobDataReader)
    principalId: agentId.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource agentSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, agentId.id, roles.kvSecretsUser)
  scope: kv
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser)
    principalId: agentId.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// The person running the demo can load dummy data and set secrets.
resource deployerData 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(st.id, deployerObjectId, roles.blobDataContributor)
  scope: st
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobDataContributor)
    principalId: deployerObjectId
    principalType: 'User'
  }
}

resource deployerSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, deployerObjectId, roles.kvSecretsOfficer)
  scope: kv
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsOfficer)
    principalId: deployerObjectId
    principalType: 'User'
  }
}

resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' = if (deployModel) {
  name: '${prefix}-aoai-${suffix}'
  location: location
  kind: 'OpenAI'
  sku: {
    name: 'S0'
  }
  properties: {
    customSubDomainName: '${prefix}-aoai-${suffix}'
    disableLocalAuth: true        // Entra sign-in only, no API keys
  }
}

resource aoaiModel 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = if (deployModel) {
  parent: aoai
  name: 'qc-model'
  sku: {
    name: 'GlobalStandard'
    capacity: 1
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: openAiModelName
      version: openAiModelVersion
    }
  }
}

resource agentOpenAi 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployModel) {
  name: guid(resourceGroup().id, agentId.id, roles.openAiUser)
  scope: aoai
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.openAiUser)
    principalId: agentId.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource deployerOpenAi 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployModel) {
  name: guid(resourceGroup().id, deployerObjectId, roles.openAiUser)
  scope: aoai
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.openAiUser)
    principalId: deployerObjectId
    principalType: 'User'
  }
}

output storageAccountName string = st.name
output storageAccountId string = st.id
output keyVaultId string = kv.id
output logAnalyticsName string = logs.name
output agentIdentityId string = agentId.id
output blobEndpoint string = st.properties.primaryEndpoints.blob
output keyVaultName string = kv.name
output keyVaultUri string = kv.properties.vaultUri
output appInsightsName string = appi.name
output agentIdentityClientId string = agentId.properties.clientId
output openAiName string = deployModel ? aoai.name : ''
