// Phase 5: Azure Container Apps inside the private network.
// - mcp:   the MCP tool server, reachable only from inside the network (internal ingress)
// - bench: a job you start on demand; it runs the exam against the tool server
// Both run as the agents' managed identity, which can only read gold and read secrets.
param prefix string
param location string = resourceGroup().location
param appsSubnetId string
param logAnalyticsName string
param appInsightsName string
param image string
param agentIdentityId string
param agentIdentityClientId string
param storageAccountUrl string
param keyVaultUrl string

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsName
}

resource appi 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-aca-env'
  location: location
  properties: {
    vnetConfiguration: {
      infrastructureSubnetId: appsSubnetId
      internal: true                       // no public address at all
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'  // pay per second used; scales to zero
      }
    ]
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

var common = [
  {
    name: 'AZURE_CLIENT_ID'                // tells the Azure SDK which identity to use
    value: agentIdentityClientId
  }
  {
    name: 'AZURE_STORAGE_ACCOUNT_URL'
    value: storageAccountUrl
  }
  {
    name: 'AZURE_KEY_VAULT_URL'
    value: keyVaultUrl
  }
  {
    name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
    secretRef: 'appinsights'
  }
  {
    name: 'MQC_SETTINGS'
    value: 'config/settings.azure-private.yaml'
  }
]

resource mcp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-mcp'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${agentIdentityId}': {}
    }
  }
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      ingress: {
        external: false
        targetPort: 8000
        transport: 'http'
        allowInsecure: false
      }
      secrets: [
        {
          name: 'appinsights'
          value: appi.properties.ConnectionString
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'mcp'
          image: image
          env: common
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
    }
  }
}

resource bench 'Microsoft.App/jobs@2024-03-01' = {
  name: '${prefix}-bench'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${agentIdentityId}': {}
    }
  }
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      secrets: [
        {
          name: 'appinsights'
          value: appi.properties.ConnectionString
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'bench'
          image: image
          command: ['python', 'scripts/bench.py', '--settings', 'config/settings.azure-private.yaml']
          env: concat(common, [
            {
              name: 'MQC_MCP_URL'
              value: 'https://${mcp.properties.configuration.ingress.fqdn}/mcp'
            }
          ])
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
        }
      ]
    }
  }
}

output mcpUrl string = 'https://${mcp.properties.configuration.ingress.fqdn}/mcp'
output benchJobName string = bench.name
