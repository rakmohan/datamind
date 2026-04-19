# DataMind

**Agentic data intelligence platform** — connects to your databases, automatically classifies every field, tags PII/PCI/PHI, scores data quality, and generates plain-English business definitions using LLM + RAG.

![Python](https://img.shields.io/badge/Python-3.12-blue)
![LangGraph](https://img.shields.io/badge/LangGraph-multi--graph-green)
![FastAPI](https://img.shields.io/badge/FastAPI-SSE-teal)
![Docker](https://img.shields.io/badge/Docker-Compose-blue)
![MCP](https://img.shields.io/badge/MCP-FastMCP-purple)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

---

## The Problem

Every data-heavy organisation hits the same wall as they scale:

- **What does this column actually mean?** `cst_em_ad`, `ord_amt_net`, `flg_kyc` — what are these?
- **Is this field PII?** Can I put it in a dashboard? Can I share it with a vendor?
- **Is this data trustworthy?** When was it last updated? Are there nulls everywhere?
- **How do I find the right field?** You know "customer email" exists somewhere — but which of the 12 `email` columns across 6 schemas is the canonical one?

This is the **dark data problem** — data that exists but is undocumented, unclassified, and therefore underused or misused.

---

## What DataMind Does

It connects to your database and automatically builds a living catalog:

```
Raw database
    ↓
Scan         →  discovers every table and column
Classify     →  infers what each column IS (email, credit card, salary, diagnosis code…)
Tag          →  flags PII / PCI / PHI automatically
Score        →  measures data quality (completeness, uniqueness, freshness)
Enrich       →  generates plain-English business definitions using LLM + RAG
    ↓
Enriched catalog that anyone in the org can query
```

**Key capabilities:**

- **Semantic type inference** — 40 types (EMAIL, CREDIT_CARD_NUMBER, DIAGNOSIS_CODE…) via a 4-stage CompositeClassifier: config → pattern → sample → LLM
- **Privacy & IP classification** — automatic PUBLIC / INTERNAL / SENSITIVE / HIGHLY_SENSITIVE tagging with PII / PCI / PHI flags
- **Data quality scoring** — completeness × 0.4 + uniqueness × 0.3 + freshness × 0.3 per table
- **Business definitions** — LLM + RAG pipeline; self-improving as users accept definitions
- **Human-in-the-loop** — borderline classifications flagged for async review; pipeline always runs to completion
- **MCP server** — expose catalog intelligence as tools for Claude Desktop, Claude Code, and any AI agent

---

## Screenshots

### Scan — trigger a full pipeline scan and watch live SSE progress

![Scan](docs/screenshots/scan.png)

### Catalog — browse schemas, tables, and enriched field metadata

<table>
<tr>
<td><img src="docs/screenshots/catalog-1.png" alt="Catalog — table list"></td>
<td><img src="docs/screenshots/catalog-2.png" alt="Catalog — field detail"></td>
</tr>
</table>

### Definitions — bootstrap LLM definitions and semantic search

<table>
<tr>
<td><img src="docs/screenshots/definitions-1.png" alt="Definitions — pending fields"></td>
<td><img src="docs/screenshots/definitions-2.png" alt="Definitions — semantic search"></td>
</tr>
</table>

### Privacy — PII/PCI/PHI summary and HitL review queue

<table>
<tr>
<td><img src="docs/screenshots/privacy-1.png" alt="Privacy — summary"></td>
<td><img src="docs/screenshots/privacy-2.png" alt="Privacy — HitL review queue"></td>
</tr>
</table>

### Quality — data quality scores across tables

<table>
<tr>
<td><img src="docs/screenshots/quality-1.png" alt="Quality — scores table"></td>
<td><img src="docs/screenshots/quality-2.png" alt="Quality — score detail"></td>
</tr>
</table>

---

## Three Ways to Use DataMind

| | REST API | Streamlit Web App | MCP Server |
|---|---|---|---|
| **URL** | `localhost:8010` | `localhost:8501` | `localhost:8011/sse` |
| **Who uses it** | Developers, scripts, CI pipelines | Data stewards, analysts | AI agents, Claude Desktop, Claude Code |
| **How** | `curl`, `httpx`, any HTTP client | Browser | MCP client over SSE |
| **Scan & catalog** | ✅ Full control, SSE stream | ✅ Interactive, live progress | ✅ Trigger scan, browse results |
| **Privacy & HitL review** | ✅ Approve / reject / override | ✅ Visual review queue | ✅ View queue — resolve via API/web |
| **Business definitions** | ✅ Bootstrap, bulk-accept, threshold | ✅ Review and accept interactively | ✅ Generate and auto-accept |
| **Semantic search** | ✅ | ✅ | ✅ |
| **Quality scores** | ✅ | ✅ | ✅ Filter below threshold |
| **Best for** | Automation, batch jobs, integrations | Onboarding, governance, exploration | AI agents querying the catalog at runtime |

**REST API** — the canonical interface. Every feature is accessible via HTTP. Ideal for nightly batch scans, CI pipelines, and building integrations.

**Streamlit Web App** — point-and-click portal for data stewards and analysts. Scan databases, browse the enriched catalog, review privacy classifications, accept or edit LLM-generated business definitions, and monitor data quality — no code required.

**MCP Server** — exposes the catalog as tools that any MCP-capable AI agent can call. Claude Desktop users can ask "which tables contain PHI?" in natural language. AI pipelines can check field classifications before generating SQL or building reports.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Agent orchestration** | LangGraph (multi-graph ReAct pipeline) |
| **API** | FastAPI + Server-Sent Events |
| **UI** | Streamlit |
| **MCP server** | FastMCP |
| **Catalog store** | PostgreSQL 15 |
| **Vector store** | Qdrant |
| **LLM** | Anthropic Claude (`claude-sonnet-4-6`) — OpenAI compatible |
| **Embeddings** | fastembed (`BAAI/bge-small-en-v1.5`) — OpenAI compatible |
| **Source connectors** | PostgreSQL (tested), BigQuery (implemented) |
| **Runtime** | Python 3.12, Docker Compose |

---

## Architecture

```
Streamlit UI  (:8501)
     │ HTTP + SSE
     ▼
FastAPI API   (:8010)          MCP Server  (:8011)
     │                               │
     └───────────────┬───────────────┘
                     ▼
          AgentContext (services)
          ┌──────────────────────────────┐
          │ ScanService                  │
          │ ClassifyService              │  LangGraph
          │ QualityService               │  multi-graph
          │ EnrichService                │  orchestration
          └──────────────────────────────┘
                     │
          ┌──────────┴──────────┐
          ▼                     ▼
     PostgreSQL             Qdrant
  (catalog metadata)  (definition vectors)
```

---

## Quick Start

### Docker (recommended)

```bash
git clone https://github.com/your-username/datamind.git
cd datamind
cp .env.example .env       # add API keys and connector credentials
docker compose -f docker/docker-compose.yml up --build
```

| Service | URL |
|---|---|
| Streamlit UI | http://localhost:8501 |
| FastAPI docs | http://localhost:8010/docs |
| MCP SSE server | http://localhost:8011/sse |

### Local development

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
alembic upgrade head
python main.py              # FastAPI :8010 + MCP :8011

# Frontend (separate terminal)
cd frontend
source ../backend/.venv/bin/activate
pip install -r requirements.txt
DATAMIND_API_URL=http://localhost:8010 streamlit run app.py
```

---

## Configuration

Copy `.env.example` to `.env` and fill in the required values:

| Variable | Required | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | Yes (if using Anthropic) | Primary LLM |
| `OPENAI_API_KEY` | Yes (if using OpenAI) | Fallback LLM |
| `LLM_PROVIDER` | | `anthropic` (default) or `openai` |
| `CATALOG_POSTGRES_DSN` | | Catalog store DSN — defaults to local Docker |
| `QDRANT_HOST` | | Qdrant host — defaults to `localhost` |
| `BQ_PROJECT_ID` | For BigQuery | GCP project ID |
| `BQ_CREDENTIALS_FILE` | For BigQuery | Path to service account JSON |
| `PG_CONNECTOR_DSN` | For PostgreSQL target | DB to scan (not the catalog store) |
| `LANGSMITH_API_KEY` | Optional | LangSmith tracing |

---

## Sample Schema

A ready-to-use PostgreSQL sample schema is included in [`samples/sample_schema.sql`](samples/sample_schema.sql), covering 5 domains and exercising all 40 semantic types:

| Schema | Tables | What it covers |
|---|---|---|
| `ecommerce` | `customers`, `orders`, `order_payments` | PII (email, phone, DOB), PCI (card number, CVV, bank account) |
| `hr` | `employees` | SSN, passport, salary, drivers licence |
| `healthcare` | `patients` | PHI: MRN, diagnosis code (ICD-10), insurance ID |
| `geo` | `locations` | Latitude/longitude, URL, tax ID |
| `obfuscated` | `cst_data` | Abbreviated column names resolved via `field_mappings.yaml` |

Load and register:

```bash
docker exec -i datamind-postgres-1 psql -U datamind -d datamind \
  -c "CREATE DATABASE datamind_sample;"

docker exec -i datamind-postgres-1 psql -U datamind -d datamind_sample \
  < samples/sample_schema.sql
```

Add to `.env`:
```
PG_CONNECTOR_DSN=postgresql://datamind:datamind@postgres:5432/datamind_sample
PG_CONNECTOR_ID=sample
```

See [`GETTING_STARTED.md`](GETTING_STARTED.md) for the full step-by-step walkthrough.

---

## REST API

Full interactive docs at **http://localhost:8010/docs**

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/scan/{connector_id}` | Trigger scan — streams SSE events |
| `GET` | `/catalog` | List scanned databases |
| `GET` | `/catalog/{connector_id}/{schema}/{table}` | Table fields with full metadata |
| `PATCH` | `/catalog/{connector_id}/{schema}/{table}/{field}` | Update field definition or classification |
| `GET` | `/privacy/{connector_id}` | Privacy summary — PII/PCI/PHI counts |
| `GET` | `/privacy/review` | Pending HitL review items |
| `PATCH` | `/privacy/review/{id}` | Approve / reject / override a review |
| `GET` | `/quality/{connector_id}` | Quality scores by table |
| `POST` | `/quality/{connector_id}/{schema}/{table}/refresh` | Re-score a table on demand |
| `POST` | `/definitions/bootstrap/{connector_id}` | Generate LLM definitions for unenriched fields |
| `POST` | `/definitions/bulk-accept` | Accept multiple definitions in one request |
| `GET` | `/definitions/search` | Semantic search over accepted definitions |
| `PATCH` | `/definitions/{field_id}` | Accept or edit a single definition |

---

## MCP Tools

DataMind exposes 9 tools for AI agents via MCP:

| Tool | Description |
|---|---|
| `list_databases` | List all scanned databases |
| `list_tables` | Tables in a database, optionally filtered by schema |
| `get_field_detail` | Full metadata, classification, and definitions for a field |
| `search_definitions` | Semantic search over accepted business definitions |
| `get_privacy_summary` | PII/PCI/PHI counts and HIGHLY_SENSITIVE fields |
| `get_quality_scores` | Quality scores, optionally filtered below a threshold |
| `scan_database` | Trigger a schema scan |
| `generate_definitions` | Bootstrap LLM definitions; `accept=True` to auto-accept |
| `list_pending_reviews` | List unresolved HitL classification review items |

Add to your MCP client (Claude Desktop, Claude Code, etc.):

```json
{
  "mcpServers": {
    "datamind": {
      "url": "http://localhost:8011/sse"
    }
  }
}
```

---

## Project Structure

```
datamind/
├── backend/
│   ├── agents/          # LangGraph multi-graph orchestration
│   ├── api/             # FastAPI routes + SSE streaming
│   ├── catalog/         # PostgreSQL catalog store + Alembic migrations
│   ├── classifiers/     # CompositeClassifier (config→pattern→sample→LLM)
│   ├── connectors/      # BigQuery + PostgreSQL connectors
│   ├── datamind_mcp/    # MCP server (FastMCP)
│   ├── llm/             # LLM provider abstraction (Anthropic / OpenAI)
│   ├── services/        # Scan / Classify / Quality / Enrich business logic
│   └── vectorstore/     # Qdrant adapter
├── config/
│   └── field_mappings.yaml   # obfuscated column name overrides
├── docker/
│   ├── Dockerfile.backend
│   ├── Dockerfile.frontend
│   └── docker-compose.yml
├── docs/screenshots/    # UI screenshots
├── frontend/
│   └── app.py           # Streamlit portal
├── samples/
│   └── sample_schema.sql
├── .env.example
├── GETTING_STARTED.md
└── README.md
```

---

## Extending — Adding a New Connector

1. Subclass `DatabaseConnector` in `backend/connectors/`
2. Implement `list_schemas()`, `list_tables(schema)`, `describe_table(schema, table)`, `sample_field(table, field, n)`
3. Register in `ConnectorRegistry`
4. Add connector config vars to `config.py` and `.env.example`

No changes needed to the agent, classifier, or catalog store.

---

## License

MIT — see [LICENSE](LICENSE) for details.
