// Bicep template — declarative counterpart of `wd deploy azure`.
//
//   az group create -n <rg> -l <location>
//   az deployment group create -g <rg> -f deploy/azure/main.bicep \
//     -p appName=<name> wdConfig="$(cat webhook-distributor.toml)"
//   uv run wd deploy azure --name <name> --resource-group <rg> --skip-infra   # upload code only
//
// Secrets referenced as ${VAR} in the TOML must exist as app settings too:
// pass them via `extraSettings` (or use Key Vault references).

@description('Function App name (globally unique)')
param appName string

param location string = resourceGroup().location

@description('Full TOML config, stored as the WD_CONFIG app setting')
@secure()
param wdConfig string

@description('Additional app settings, e.g. {"DISCORD_ALERTS_URL": "..."}; values referenced as ${VAR} in the TOML')
@secure()
param extraSettings object = {}

@allowed(['3.10', '3.11', '3.12', '3.13'])
param pythonVersion string = '3.13'

@description('Max instances (Flex Consumption) — cost guard against floods')
@minValue(1)
param maximumInstanceCount int = 10

var storageName = take('${toLower(replace(appName, '-', ''))}wdstore', 24)
var deploymentContainer = 'app-package-${take(toLower(appName), 32)}'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageName
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource container 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: deploymentContainer
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${appName}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: appName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: '${appName}-plan'
  location: location
  kind: 'functionapp'
  sku: { tier: 'FlexConsumption', name: 'FC1' }
  properties: { reserved: true }
}

var storageConn = 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value};EndpointSuffix=${environment().suffixes.storage}'

resource app 'Microsoft.Web/sites@2024-04-01' = {
  name: appName
  location: location
  kind: 'functionapp,linux'
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}${deploymentContainer}'
          authentication: {
            type: 'StorageAccountConnectionString'
            storageAccountConnectionStringName: 'DEPLOYMENT_STORAGE_CONNECTION_STRING'
          }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: maximumInstanceCount
        instanceMemoryMB: 2048
      }
      runtime: { name: 'python', version: pythonVersion }
    }
    siteConfig: {
      minTlsVersion: '1.2'
    }
  }
}

resource appSettings 'Microsoft.Web/sites/config@2024-04-01' = {
  parent: app
  name: 'appsettings'
  properties: union({
    AzureWebJobsStorage: storageConn
    DEPLOYMENT_STORAGE_CONNECTION_STRING: storageConn
    APPLICATIONINSIGHTS_CONNECTION_STRING: insights.properties.ConnectionString
    WD_CONFIG: wdConfig
  }, extraSettings)
}

output baseUrl string = 'https://${app.properties.defaultHostName}'
