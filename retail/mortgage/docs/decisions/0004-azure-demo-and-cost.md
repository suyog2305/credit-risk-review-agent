# 0004: Scripted Azure demo with a budget first

Date: 2026-12-25

**Decision.** All Azure resources are in Bicep (`infra/`). `demo-up` creates a subscription
budget (USD 5, alerts at 50%, 80% and forecast 100%) before anything else, then the demo
resources in one resource group. `demo-down` deletes the group and purges the Key Vault,
leaving only the budget.

**Why.** Microsoft allows one free account per new customer, so the demo must be cheap to
re-create for interviews, and resources left running are the main way cost creeps up.

**Security choices.** Storage and Azure OpenAI accept Entra sign-in only (no account keys),
Key Vault uses role-based access, the agents' identity can only read the gold container.
