# Mortgage QC agents (personal learning prototype)

A small, bank-shaped prototype of AI-assisted mortgage quality control, built on a
fictional bank (Harrow Creek Bank) with dummy loans and dummy documents only.
No real borrower, bank or employer data is used.

## What phase 1 does

An **income-check agent** answers one question per loan: is the income on the
application supported by the paystub and W-2s?

- The agent reaches data only through three **read-only MCP tools**: `get_loan`,
  `list_documents`, `get_pages`. They refuse loans outside the review sample and
  fields the agent isn't allowed to see, and log every call.
- The **model reads and quotes**; **plain code does the maths** (`src/mqc/rules/income.py`).
- A **citation guardrail** throws out any value or finding whose quote isn't on the cited page.
- Every step goes to an **append-only audit log** (`logs/audit.jsonl`).
- A **test bench** runs the agent on 10 loans with known answers and gates changes.

## Run it

```bash
pip install -e ".[dev]"
python scripts/make_dummy_docs.py           # builds the dummy PDFs (already built)
python -m pytest                             # unit tests
python scripts/bench.py                     # the exam: exits non-zero if the gate fails
```

By default `config/settings.local.yaml` has `model_mode: mock`: a free offline stand-in
reads the pages, so everything runs with no API key. It proves the plumbing, not the AI.

To use real Claude models, set `model_mode: live`, install the extra and sign in:

```bash
pip install -e ".[live]"
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

### Running on OpenAI

1. Copy `.env.example` to `.env` in the same folder and fill in `OPENAI_API_KEY` and
   `OPENAI_MODEL` (the OpenAI model name you want). `.env` is never committed.
2. `pip install -e ".[dev,openai]"`
3. `python scripts/bench.py --settings config/settings.openai.yaml`

`config/settings.openai.yaml` is the local settings with two lines changed: live mode,
and `config/models.openai.yaml` for routing. Claude stays the default in `models.yaml`.

## Phases 2 to 4: bank systems, data lake and Azure

**Locally, free:**

```bash
python scripts/pipeline.py                            # mock bank systems -> lake/bronze, silver, gold
python scripts/bench.py --settings config/settings.gold.yaml   # the exam, reading gold
python scripts/trace_finding.py LN-000052             # follow a finding back to its source files
```

- **Mock bank systems:** a loan origination web API (`src/mqc/mock_bank/los_api.py`), the
  document store (`data/dummy_bank/documents`), and a nightly servicing CSV.
- **Medallion pipeline** (`src/mqc/pipeline/run.py`): bronze keeps raw copies, silver cleans
  to the data dictionary and turns PDFs into page text, gold is what agents read, without
  borrower contact details.
- **Lineage:** every hop is recorded with SHA-256 fingerprints in `lake/lineage/lineage.jsonl`.
- **Page search:** a fourth read-only tool, `search_pages`, a local stand-in for Azure AI Search.

**On Azure (needs your account):**

1. Open your Azure free account, install the Azure CLI, run `az login`.
2. `pip install -e ".[dev,azure]"`
3. Check the templates compile: `az bicep build --file infra/main.bicep`
4. `scripts/azure/demo-up.sh you@example.com` (Windows: `.\scripts\azure\demo-up.ps1 -Email you@example.com`)
5. When finished: `scripts/azure/demo-down.sh` (or `.ps1`). It deletes everything except the budget.

`demo-up` creates a USD 5 monthly budget with email alerts first, then storage with
landing, bronze, silver, gold and lineage containers, Key Vault, Application Insights and
an identity for the agents. It loads the dummy data through the pipeline and runs the
exam against Azure. An Azure OpenAI model and a Data Factory copy pipeline are optional
(`deployModel`, `deployDataFactory` in `infra/main.bicep`), both off by default.

## Phase 5: private network, Container Apps, SharePoint

Off by default, so the first `demo-up` runs without it. Nothing here has been deployed yet.

- **Private network** (`infra/modules/network.bicep`): a virtual network with private
  endpoints for storage and Key Vault, so they have addresses only inside the network.
  Public access is closed except your own IP, so your laptop can still load dummy data.
- **Container Apps** (`infra/modules/apps.bicep`): the MCP tool server runs as a web service
  with no public address, and a bench job you start on demand runs the exam inside the
  network. Both use the agents' identity, which can only read gold and read secrets.
- **Container image** (`Dockerfile`): code and config only. Build and push with
  `scripts/azure/build-image.sh ghcr.io/<you>/mortgage-qc-agents:0.1`, then
  `scripts/azure/demo-up.sh you@example.com eastus ghcr.io/<you>/mortgage-qc-agents:0.1`.
- **SharePoint source** (`src/mqc/sources/docstores.py`): reads a document library through
  Microsoft Graph, read-only. Try it free with the local stand-in:
  `python scripts/pipeline.py --docs sharepoint-standin`. A real library needs a Microsoft 365
  tenant, an app registration with Sites.Selected, and `SHAREPOINT_*` values in `.env`.

Private endpoints and private DNS zones have small hourly or monthly charges while they exist;
`demo-down` removes them. Entra sign-in in front of the tool server needs an app registration
in your tenant, so for now the server is protected by having no public address.

## The model layer

Agents never name a model. They name a step (`extract_income`), and `config/models.yaml`
(one file per bank) maps each step to a model profile: a cheaper model for extraction,
a stronger one for judgment calls. Swapping models or providers is a config change.
Every call logs input and output tokens and an estimated cost, tagged with the loan,
so the bench prints cost per review. The strong profile turns on the API's server-side
fallback, so a declined request is retried on a fallback model. Claude Opus 5.6 needs
30-day data retention on the account.

## Layout

```
config/        settings per environment, model routing per bank
data/          dummy loan tape, dummy documents, review sample
src/mqc/       config, audit, sources (adapters), tools, mcp_server, llm, rules, guardrails, agents
scripts/       dummy document generator
tests/unit     unit tests        tests/bench   answer key and exam
infra/         Azure as code (phase 2)      pipelines/   Data Factory (phase 3)
docs/decisions short notes on why things are built this way
```

## QC engine (LoanHD-style): all 13 build steps

Every loan on the tape (121) has a dummy loan file: `python scripts/make_loan_files.py` rebuilds them all
(`--sample` for only the sampled and planted loans). The engine bench also runs every test on the whole
tape and fails if any clean loan comes back wrong or unsure.


The engine picks the review sample, runs the test catalogue (R1-R41, G1-G28, H1-H30), drafts the memo,
and keeps every result and human decision in an append-only findings store. All QC logic is config in
`qc_config/` (see docs/decisions/0006 and 0007). Dummy data only; mock model by default, no cost.

```bash
python scripts/make_loan_files.py           # dummy loan files for the sampled and planted loans
python scripts/qc.py sample                 # the 40-loan sample with the reason for each pick
python scripts/qc.py run                    # full cycle: every test, population scan, memos
python scripts/qc.py run --audit-type trid  # also pre_funding and hmda
python scripts/qc.py outside                # compare a dummy outside reviewer's results with ours
python scripts/qc.py report --write report.csv
python scripts/qc_screen.py                 # reviewer screen at http://127.0.0.1:8050
python tests/bench/run_engine_bench.py      # gate: 15/15 planted flags, no wrong fails, guardrail, outside, reverification
```

| Part | Where |
| --- | --- |
| Sample selection (floor per reason, then risk fill; swappable) | `qc_config/sampling/`, `mqc/engine/sampling.py` |
| Rule checks on tape data, condition language | `mqc/engine/checks/`, `mqc/engine/conditions.py` |
| Document reader for document tests | `mqc/engine/judgment.py` (`extract_and_check`), prompts in `qc_config/prompts/` |
| Findings store, decisions, responses, reverification, action plans | `mqc/engine/store.py` (SQLite, append-only) |
| Memo, suggested rating, collateral questionnaire | `mqc/engine/memo.py`, `qc_config/rating_table.yaml`, `qc_config/memo_template.yaml` |
| Reports and dashboard | `mqc/engine/reports.py`, `/dashboard` on the screen |
| Audit types | `qc_config/audit_types/` (post_closing, pre_funding, hmda, trid) |
| Outside reviewer comparison | `mqc/engine/outside.py`, `data/dummy_bank/outside_review/` |
| Reviewer and responder screens | `mqc/engine/web.py` |

Placeholders still open (marked PLACEHOLDER in the pack): sample floors and size, FICO floor 660,
utilization 80%, top 10% balance, which grade is "RR 7+", target net defect rate 5%, timelines, the
R40 version from March 1, 2027, and every dummy policy number in `qc_config/policy.yaml`.
