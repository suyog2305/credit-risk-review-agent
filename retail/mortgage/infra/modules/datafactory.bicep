// Optional: a Data Factory that copies whatever bank systems drop in 'landing' into 'bronze',
// byte for byte. Signs in to storage with its own managed identity.
param prefix string
param location string = resourceGroup().location
param storageAccountName string

var blobDataContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'

resource st 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource adf 'Microsoft.DataFactory/factories@2018-06-01' = {
  name: '${prefix}-adf-${uniqueString(resourceGroup().id)}'
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {}
}

resource adfData 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(st.id, adf.id, blobDataContributor)
  scope: st
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', blobDataContributor)
    principalId: adf.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource lake 'Microsoft.DataFactory/factories/linkedservices@2018-06-01' = {
  parent: adf
  name: 'lake'
  properties: {
    type: 'AzureBlobFS'
    typeProperties: {
      url: 'https://${storageAccountName}.dfs.${environment().suffixes.storage}'
    }
  }
}

resource landing 'Microsoft.DataFactory/factories/datasets@2018-06-01' = {
  parent: adf
  name: 'landing_files'
  properties: {
    type: 'Binary'
    linkedServiceName: {
      referenceName: lake.name
      type: 'LinkedServiceReference'
    }
    typeProperties: {
      location: {
        type: 'AzureBlobFSLocation'
        fileSystem: 'landing'
      }
    }
  }
}

resource bronze 'Microsoft.DataFactory/factories/datasets@2018-06-01' = {
  parent: adf
  name: 'bronze_files'
  properties: {
    type: 'Binary'
    linkedServiceName: {
      referenceName: lake.name
      type: 'LinkedServiceReference'
    }
    typeProperties: {
      location: {
        type: 'AzureBlobFSLocation'
        fileSystem: 'bronze'
        folderPath: 'landing-copies'
      }
    }
  }
}

resource copyPipeline 'Microsoft.DataFactory/factories/pipelines@2018-06-01' = {
  parent: adf
  name: 'copy_landing_to_bronze'
  properties: {
    activities: [
      {
        name: 'CopyLandingToBronze'
        type: 'Copy'
        inputs: [
          {
            referenceName: landing.name
            type: 'DatasetReference'
          }
        ]
        outputs: [
          {
            referenceName: bronze.name
            type: 'DatasetReference'
          }
        ]
        typeProperties: {
          source: {
            type: 'BinarySource'
            storeSettings: {
              type: 'AzureBlobFSReadSettings'
              recursive: true
            }
          }
          sink: {
            type: 'BinarySink'
            storeSettings: {
              type: 'AzureBlobFSWriteSettings'
              copyBehavior: 'PreserveHierarchy'
            }
          }
        }
      }
    ]
  }
}

output dataFactoryName string = adf.name
