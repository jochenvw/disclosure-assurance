targetScope = 'subscription'

@minLength(1)
@maxLength(32)
@description('azd environment name; used to name the resource group and derive resource names.')
param environmentName string

@description('Region for all resources. Must offer Microsoft-Decision-1.1, gpt-5.4-mini and Flex Consumption.')
param location string = 'swedencentral'

@description('Object ID of the developer running the demo (set automatically by azd).')
param principalId string

param chatModel string = 'gpt-5.4-mini'
param chatModelVersion string = '2026-03-17'
param chatSku string = 'DataZoneStandard'
param chatCapacity int = 200

@description('Public IP of the machine running the demo CLI; allowed through the storage network perimeter.')
param deployerIp string

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: { 'azd-env-name': environmentName }
}

module resources 'resources.bicep' = {
  scope: rg
  name: 'resources'
  params: {
    location: location
    principalId: principalId
    token: toLower(uniqueString(subscription().id, environmentName))
    chatModel: chatModel
    chatModelVersion: chatModelVersion
    chatSku: chatSku
    chatCapacity: chatCapacity
    deployerIp: deployerIp
  }
}

output AZURE_RESOURCE_GROUP string = rg.name
output AZURE_LOCATION string = location
output STORAGE_ACCOUNT string = resources.outputs.storageAccount
output SEARCH_ENDPOINT string = resources.outputs.searchEndpoint
output FOUNDRY_ENDPOINT string = resources.outputs.foundryEndpoint
output FOUNDRY_OPENAI_ENDPOINT string = resources.outputs.foundryOpenAIEndpoint
output FOUNDRY_PROJECT_ENDPOINT string = resources.outputs.projectEndpoint
output CHAT_DEPLOYMENT string = resources.outputs.chatDeployment
output EMBEDDING_DEPLOYMENT string = resources.outputs.embeddingDeployment
output DECISION_DEPLOYMENT string = resources.outputs.decisionDeployment
output FUNCTION_APP string = resources.outputs.functionApp
output APPLICATIONINSIGHTS_CONNECTION_STRING string = resources.outputs.appInsightsConnectionString
output LOG_ANALYTICS_WORKSPACE_ID string = resources.outputs.logAnalyticsWorkspaceId
