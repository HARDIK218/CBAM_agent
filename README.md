# EU CBAM Compliance & Emissions Packet Generator (India → EU Corridor)

Production-grade **6-layer multi-agent backend** and **Compliance Manager React Dashboard** for Indian manufacturers exporting CBAM-covered goods (v1: **Iron & Steel** and **Aluminum**; schema-ready for **Cement**, **Fertilizers**, and **Hydrogen**) under the **2026+ CBAM Definitive Regime** (IR (EU) 2025/2620, 2025/2621 & 2026/1740).

## Core Architectural Guarantees
1. **Zero LLM Math & Unit Safety**: All SI conversions (`MT/kg → t`, `kWh → MWh`, `fuel + NCV → GJ`), mass balances, thermodynamic bounds, SEFA adjustments, and Euro liabilities execute strictly in pure Python using `decimal.Decimal`.
2. **Regulatory RAG Strictly for Citations**: `pgvector` semantic search over EC Guidance excerpts returns legal citations and qualitative rule explanations only; numeric factors are read exclusively from versioned rows in `cbam_regulatory_tables` and `emission_factor_tables`.
3. **Verifier-First Evidence Lineage**: Raw factory logs, utility bills, NCV lab certificates, weighbridge logs, PPAs, and Tier-2 supplier SEE sheets are stored immutably in MinIO/S3 (or local verified vault fallback) with `SHA-256` digests linked directly to `activity_inputs` and `precursor_bom_items`.
4. **Strict Multi-Buyer Data Isolation**: Each EU importer's `.xlsx`, Euro-Savings `.pdf`, and Verifier Evidence `.zip` isolates strictly that buyer's tonnage and EORI—never leaking total plant output or competing buyers.
5. **Self-Contained Official-First, Synthetic-Fallback Bootstrap**: Runs out of the box with zero manual uploads or scraping; drop real EC files into `/data/official/` to upgrade seamlessly.

## Quickstart (Local Zero-Docker Dev)

```bash
# 1. Backend virtualenv & dependencies
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 2. Generate synthetic Indian factory files + bootstrap regulatory DB + seed demo runs
.venv/bin/python scripts/seed_demo_data.py

# 3. Start FastAPI backend
.venv/bin/uvicorn backend.app.main:app --reload --port 8000

# 4. Start React Compliance Dashboard (in another terminal)
cd frontend && npm install && npm run dev
```

Open `http://localhost:5173`.

## Production Docker Stack (`pgvector/pgvector:pg16`, `redis:7`, `minio/minio`)

```bash
cp .env.example .env
docker compose up -d postgres redis minio
# Apply Alembic migrations
.venv/bin/alembic upgrade head
# Or bring up the full stack including FastAPI + Celery worker + Celery beat
docker compose --profile app up --build -d
```

## Run Automated Test Suite

```bash
.venv/bin/pytest -v
```

## Scripts
- `scripts/bootstrap_regulatory_data.py` — Official-first loader (`--fetch-official`, `--ingest-official-pdfs`).
- `scripts/generate_synthetic_factory_data.py` — Builds realistic messy Indian Excel sheets, CSV export shipping bills, ReportLab evidence PDFs, Tier-2 pig iron SEE sheet, and broken mass-balance test fixture under `/data/synthetic/`.
- `scripts/seed_demo_data.py` — Idempotent master CLI orchestrating bootstrap, synthetic generation, SHA-256 vault upload, deterministic parsing, LangGraph supervisor run, and buyer packet generation.
