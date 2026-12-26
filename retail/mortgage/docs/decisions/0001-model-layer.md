# 0001: One thin model layer, routed per step

Date: 2026-12-25

**Decision.** Agents call `ModelRouter.ask(step, ...)`. A per-bank file (`config/models.yaml`)
maps each step to a model profile (provider, model, effort, price). Claude is the default
provider; a mock provider runs everything offline.

**Why.** Banks approve models one by one and may need a different provider (Azure OpenAI,
Claude through Azure AI Foundry). Routing by step lets cheap models do bulk reading and
strong models do judgment, and per-loan token logging gives cost per review.

**Consequence.** Adding a provider means one adapter in `src/mqc/llm/router.py`;
agents, prompts and tests stay the same.
