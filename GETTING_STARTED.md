# DataMind — Getting Started

End-to-end walkthrough: spin up the platform, load the sample schema, run a full scan, and explore the catalog via API, Streamlit, and MCP. Uses the PostgreSQL sample schema bundled in `samples/sample_schema.sql`.

---

## Prerequisites

1. **Services running** (Docker or local):
   ```bash
   docker compose -f docker/docker-compose.yml up --build
   # OR locally:
   cd backend && python main.py   # :8010 API + :8011 MCP
   ```

2. **Catalog migrations applied** (done automatically by Docker; manual local run):
   ```bash
   cd backend && alembic upgrade head
   ```

3. **API reachable**:
   ```bash
   curl http://localhost:8010/health
   # → {"status":"ok","version":"0.1.0"}
   ```

---

## Step 1 — Load sample data

The DataMind Docker compose already runs a PostgreSQL container (`datamind-postgres-1`). Create a separate database on the same instance for the sample data, then load the schema into it:

```bash
# Create the sample database
docker exec -i datamind-postgres-1 psql -U datamind -d datamind \
  -c "CREATE DATABASE datamind_sample;"

# Load the sample schema
docker exec -i datamind-postgres-1 psql -U datamind -d datamind_sample \
  < samples/sample_schema.sql
```

This keeps the sample data (`ecommerce`, `hr`, `healthcare`, `geo`, `obfuscated` schemas) separate from DataMind's own catalog tables in the `datamind` database — same PostgreSQL instance, same credentials, different database.

Add the connector DSN to your `.env`:

```
PG_CONNECTOR_DSN=postgresql://datamind:datamind@postgres:5432/datamind_sample
PG_CONNECTOR_ID=sample
```

Note: inside Docker the hostname is `postgres` (the compose service name), not `localhost`.

Restart the backend to pick up the new connector:

```bash
docker compose -f docker/docker-compose.yml restart backend
```

---

## Step 2 — Verify connector is registered

```bash
curl http://localhost:8010/scan/connectors
```

Expected: the `sample` connector appears in the list.

---

## Step 3 — Trigger a full pipeline scan (SSE)

The scan endpoint streams Server-Sent Events. Use `curl -N` to keep the connection open:

```bash
curl -N -X POST "http://localhost:8010/scan/sample?request_type=full"
```

Expected event sequence:

```
event: start
data: {"thread_id":"<uuid>","status":"started"}

event: progress
data: {"step":"scan","message":"scanning schema ecommerce ..."}

event: progress
data: {"step":"classify","message":"classified ecommerce.customers.email_address → EMAIL (0.98)"}

event: progress
data: {"step":"quality","message":"scored ecommerce.orders quality_score=0.87"}

event: review_flagged
data: {"pending_review_count":2,"message":"2 field(s) flagged for review — pipeline continuing."}

event: progress
data: {"step":"quality","message":"scored ecommerce.orders quality_score=0.87"}

event: done
data: {"thread_id":"<uuid>","status":"complete","pending_review_count":2}
```

> The scan always runs to completion. If sensitive fields are flagged, a `review_flagged` event
> appears mid-stream and `pending_review_count` is included in `done`. Resolve reviews at any time
> via Step 9 — no resume step needed.

---

## Step 4 — Browse the catalog

```bash
# List all scanned databases
curl http://localhost:8010/catalog

# Database + schemas
curl http://localhost:8010/catalog/sample

# Schema + tables
curl http://localhost:8010/catalog/sample/ecommerce

# Table + all fields
curl http://localhost:8010/catalog/sample/ecommerce/customers

# Single field detail
curl http://localhost:8010/catalog/sample/ecommerce/customers/email_address
```

Expected field detail for `email_address`:

```json
{
  "name": "email_address",
  "storage_type": "VARCHAR",
  "semantic_type": "EMAIL",
  "privacy_class": "SENSITIVE",
  "ip_class": "INTERNAL",
  "pii": true,
  "pci": false,
  "phi": false,
  "classification_confidence": 0.95,
  "tech_definition": "Primary contact email — used for marketing and order confirmations",
  "business_definition": null
}
```

---

## Step 5 — Privacy summary

```bash
# Full database
curl http://localhost:8010/privacy/sample

# Scoped to one schema
curl http://localhost:8010/privacy/sample/healthcare
```

Expected for the `healthcare` schema (contains PHI fields):

```json
{
  "connector_id": "sample",
  "schema": "healthcare",
  "total_fields": 11,
  "pii_fields": 3,
  "pci_fields": 0,
  "phi_fields": 4,
  "privacy_class_counts": {
    "HIGHLY_SENSITIVE": 4,
    "SENSITIVE": 3,
    "INTERNAL": 4
  },
  "highly_sensitive": [...]
}
```

---

## Step 6 — Quality scores

```bash
# All tables in the database
curl http://localhost:8010/quality/sample

# All tables in one schema
curl http://localhost:8010/quality/sample/ecommerce

# Single table
curl http://localhost:8010/quality/sample/ecommerce/customers

# Re-score on demand
curl -X POST http://localhost:8010/quality/sample/ecommerce/customers/refresh
```

---

## Step 7 — Business definitions

### 7a. Seed Qdrant from tech definitions

This pre-populates the vector store with the COMMENT ON COLUMN descriptions from the
sample schema, giving the LLM better RAG context:

```bash
curl -X POST http://localhost:8010/definitions/seed/sample
# → {"connector_id":"sample","seeded":8}
```

### 7b. Bootstrap LLM definitions

**Option A — suggestions only (review before accepting):**

```bash
curl -X POST http://localhost:8010/definitions/bootstrap/sample
```

Returns all generated definitions with confidence scores. Nothing is persisted yet.

**Option B — auto-accept everything:**

```bash
curl -X POST "http://localhost:8010/definitions/bootstrap/sample?accept=true"
```

Generates and immediately persists all definitions. Use for dev/demo environments.

**Option C — auto-accept high-confidence, review the rest (recommended for production):**

```bash
curl -X POST "http://localhost:8010/definitions/bootstrap/sample?accept=true&min_confidence=0.7"
```

Definitions with `confidence >= 0.7` are accepted and indexed in Qdrant automatically.
Definitions below the threshold are returned with `"accepted": false` for manual review.

Expected response shape:

```json
{
  "connector_id": "sample",
  "definitions_generated": 69,
  "definitions_accepted": 60,
  "definitions_skipped": 9,
  "definitions": [
    {
      "field_id": "<uuid>",
      "field_name": "card_number",
      "business_definition": "The 16-digit primary account number (PAN) of the payment card...",
      "definition_source": "llm_rag",
      "confidence": 0.91,
      "rag_context_count": 2,
      "accepted": true
    },
    {
      "field_id": "<uuid>",
      "field_name": "x_ref_code",
      "business_definition": "A reference code associated with the record.",
      "definition_source": "llm",
      "confidence": 0.45,
      "rag_context_count": 0,
      "accepted": false
    },
    ...
  ]
}
```

### 7c. Check pending (unenriched) fields

```bash
curl http://localhost:8010/definitions/pending/sample
```

### 7d. Accept remaining definitions

**Bulk-accept the unaccepted ones** — filter `accepted: false` from the bootstrap response,
optionally edit any definitions, then submit in one request:

```bash
curl -X POST http://localhost:8010/definitions/bulk-accept \
  -H "Content-Type: application/json" \
  -d '{
    "connector_id": "sample",
    "definitions": [
      {
        "field_id": "<uuid>",
        "business_definition": "Cross-reference code linking to the external CRM record.",
        "definition_source": "user"
      }
    ]
  }'
```

Response:

```json
{"connector_id": "sample", "total": 9, "accepted": 9, "failed": 0, "failed_details": []}
```

**Or accept a single definition** (useful when editing one field):

```bash
curl -X PATCH \
  "http://localhost:8010/definitions/<field_id>?connector_id=sample" \
  -H "Content-Type: application/json" \
  -d '{
    "business_definition": "16-digit credit card PAN — PCI scope, masked at rest.",
    "definition_source": "user"
  }'
```

Use `"definition_source": "user"` whenever a human has reviewed or edited the text — it signals
higher priority than an LLM-generated definition in future RAG lookups.

### 7e. Semantic search

```bash
curl "http://localhost:8010/definitions/search?q=patient+medical+record&top_k=3"
curl "http://localhost:8010/definitions/search?q=credit+card&semantic_type=CREDIT_CARD_NUMBER"
```

---

## Step 8 — Update a field via the catalog PATCH

Override privacy class and add a definition in one call:

```bash
curl -X PATCH \
  http://localhost:8010/catalog/sample/hr/employees/ssn \
  -H "Content-Type: application/json" \
  -d '{
    "business_definition": "US Social Security Number — used for payroll tax reporting. Never expose in application logs or non-HR reports.",
    "privacy_class": "HIGHLY_SENSITIVE"
  }'
```

---

## Step 9 — Human-in-the-loop review

HitL is non-blocking — the scan always runs to completion. When the classifier
flags a borderline HIGHLY_SENSITIVE or PHI field, a `ReviewItem` is written to
the database and a `review_flagged` SSE event is emitted. Resolve reviews at any
time independently of the scan.

### List pending reviews

```bash
curl http://localhost:8010/privacy/review
```

### Approve the suggestion

```bash
curl -X PATCH \
  http://localhost:8010/privacy/review/<review_item_id> \
  -H "Content-Type: application/json" \
  -d '{"status": "approved"}'
```

### Reject (revert to INTERNAL)

```bash
curl -X PATCH \
  http://localhost:8010/privacy/review/<review_item_id> \
  -H "Content-Type: application/json" \
  -d '{"status": "rejected"}'
```

### Override with custom values

```bash
curl -X PATCH \
  http://localhost:8010/privacy/review/<review_item_id> \
  -H "Content-Type: application/json" \
  -d '{
    "status": "overridden",
    "final_semantic_type": "IDENTIFIER",
    "final_privacy_class": "INTERNAL"
  }'
```

No resume step needed — the pipeline has already completed.

---

## Step 10 — Scope a scan to one table

```bash
# Classify only the healthcare.patients table
curl -N -X POST \
  "http://localhost:8010/scan/sample/healthcare/patients?request_type=classify"

# Re-run quality scoring on hr.employees
curl -N -X POST \
  "http://localhost:8010/scan/sample/hr/employees?request_type=quality"
```

---

## Step 11 — Obfuscated column mapping

The `obfuscated.cst_data` table uses abbreviated column names (`cst_em_ad`, `ord_crd_no`).
With `config/field_mappings.yaml` in place these should be resolved to their NL equivalents
before classification, producing:

| Column | Expected semantic_type | Expected privacy_class |
|---|---|---|
| `cst_em_ad` | `EMAIL` | `SENSITIVE` |
| `cst_nm` | `PERSON_NAME` | `SENSITIVE` |
| `ord_crd_no` | `CREDIT_CARD_NUMBER` | `HIGHLY_SENSITIVE` |
| `pt_dob` | `DATE_OF_BIRTH` | `HIGHLY_SENSITIVE` |

Verify after scanning:

```bash
curl http://localhost:8010/catalog/sample/obfuscated/cst_data | \
  python3 -c "import sys,json; [print(f['name'], f['semantic_type'], f['privacy_class']) for f in json.load(sys.stdin)['fields']]"
```

---

## Step 12 — Streamlit UI smoke test

Open http://localhost:8501 and walk through each tab:

| Tab | What to verify |
|---|---|
| Scan | Select `sample`, click Run — watch SSE progress |
| Catalog | Drill down: sample → ecommerce → customers → email_address; edit definition |
| Definitions | Search `"credit card"`; bootstrap; accept a pending definition |
| Privacy | Check `sample` database; verify HitL queue reflects pending reviews |
| Quality | Verify histogram populates; use re-score on `ecommerce.orders` |

---

## Step 13 — MCP server smoke test

```bash
# Check MCP server is responding
curl http://localhost:8011/sse

# Via Claude Desktop / Claude Code — add to MCP config:
# {"mcpServers":{"datamind":{"url":"http://localhost:8011/sse"}}}
# Then in Claude: "Use datamind to list databases"
# Expected: datamind tool call → list_databases → [{"connector_id":"sample",...}]
```

---

## Expected classification outcomes for sample schema

| Table | Field | semantic_type | pii | pci | phi |
|---|---|---|---|---|---|
| ecommerce.customers | email_address | EMAIL | ✓ | | |
| ecommerce.customers | phone_number | PHONE | ✓ | | |
| ecommerce.customers | date_of_birth | DATE_OF_BIRTH | ✓ | | |
| ecommerce.customers | postal_code | POSTAL_CODE | ✓ | | |
| ecommerce.customers | ip_address | IP_ADDRESS | | | |
| ecommerce.order_payments | card_number | CREDIT_CARD_NUMBER | | ✓ | |
| ecommerce.order_payments | card_cvv | CVV | | ✓ | |
| ecommerce.order_payments | bank_account_no | BANK_ACCOUNT | | ✓ | |
| hr.employees | ssn | SSN | ✓ | | |
| hr.employees | annual_salary | SALARY | ✓ | | |
| hr.employees | passport_number | PASSPORT_NUMBER | ✓ | | |
| healthcare.patients | mrn | MEDICAL_RECORD_NUMBER | | | ✓ |
| healthcare.patients | date_of_birth | DATE_OF_BIRTH | ✓ | | ✓ |
| healthcare.patients | diagnosis_code | DIAGNOSIS_CODE | | | ✓ |
| healthcare.patients | insurance_id | INSURANCE_ID | | | ✓ |
| geo.locations | latitude | LATITUDE | | | |
| geo.locations | longitude | LONGITUDE | | | |
| geo.locations | tax_id | TAX_ID | ✓ | | |

---

## Troubleshooting

**`503 Service not ready`** — backend still starting; wait for `datamind api ready` in logs.

**`qdrant ensure_collection failed`** — Qdrant not running; semantic search and RAG bootstrapping will be skipped but other features work.

**Empty scan result** — verify `PG_CONNECTOR_DSN` in `.env` points to the correct host/db and that `psycopg2` can connect: `psql "$PG_CONNECTOR_DSN"`.

**No definitions generated** — check `ANTHROPIC_API_KEY` (or `OPENAI_API_KEY`) is set; run `GET /definitions/pending/sample` to confirm unenriched fields exist.

**LangGraph not installed** — agent scan routes return `503`. Install with `pip install langgraph` or use the Docker image (it's in `requirements.txt`). Direct service endpoints (`/catalog`, `/quality`, `/privacy`, `/definitions`) work without LangGraph.
