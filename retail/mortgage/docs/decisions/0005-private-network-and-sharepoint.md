# 0005: Private network, tools in Container Apps, SharePoint through Graph

Date: 2026-12-26

**Decision.** A `lockDown` switch adds a virtual network, private endpoints for storage and
Key Vault, and closes public access except one IP. The MCP tool server runs in Azure Container
Apps with internal ingress only, and the exam runs as a Container Apps job inside the network.
SharePoint is a pipeline source read through Microsoft Graph, with a local stand-in that
answers the same requests.

**Why.** Banks keep data stores off the public internet and let only approved workloads reach
them. Keeping the switch off by default lets the first demo run simply.

**Not yet.** Entra authentication on the tool server (needs an app registration), and a real
SharePoint site (needs a Microsoft 365 tenant). Templates are unvalidated until `az bicep build`.
