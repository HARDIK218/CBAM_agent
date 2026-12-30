# CBAM Desk (India → EU) — Plain-English Dashboard & System Guide

A simple guide to **what this app does**, **each of the 6 dashboard pages**, **how it helps Indian exporters**, and **how it is built**.

---

## 1. The Problem It Solves

Starting in **2026**, EU buyers importing **Steel** or **Aluminum** from India must report carbon emissions under **CBAM** (Carbon Border Adjustment Mechanism):

- **Send verified factory data ("Actuals")** → Lower CBAM fee.
- **No verified data ("Defaults")** → Much higher EU penalty numbers, plus extra mark-ups (`+10%` in 2026, `+20%` in 2027, `+30%` in 2028).

CBAM Desk ingests messy Indian factory files (`MT`, `Kgs`, `Ltrs`, `kWh`, lakh commas, `DD/MM/YYYY` dates, electricity bills, coal lab certs, solar contracts, and supplier sheets), runs all math deterministically in Python (`decimal.Decimal` — never AI), catches missing proof early, reminds late suppliers over WhatsApp/Email, and exports separate files for every buyer without leaking factory totals or other customers.

### Pre-Seeded Demo (Q4 2026 · €75/t CO₂)
- **Steel coils (`CN 72081000`, 1,000 t)** — sold to *RheinMetallbau GmbH* (Germany, 650 t) and *Rotterdam Industrial Alloys BV* (Netherlands, 350 t). Real intensity: `2.905 tCO₂/t` vs. `4.708 tCO₂/t` default → **€135,217 saved** (with **€14,175** still recoverable from late supplier *Raipur Sponge Iron*).
- **Aluminum profiles (`CN 76042100`, 120 t)** — recycled remelt with verified solar power, sold to *Nordic Extrusion AB* (Sweden, 120 t) plus a small test shipment to *Alpine MicroParts GmbH* (Austria, 32 t — **Exempt** under the 50-tonne EU rule). Real intensity: `0.413 tCO₂/t` → **€22,814 saved**.
- **Total saved across both runs:** **€158,031**.

---

## 2. The 6 Dashboard Pages

Open **http://localhost:5173/**. Switch between **Steel coils** and **Aluminum profiles** once in the top bar.

### 1. Summary
- Three clean numbers: **Saved vs EU default**, **Estimated CBAM fee**, and **Recoverable penalty / Items to review**.
- Simple two-bar comparison (EU default penalty vs. your verified fee) plus a 4-line calculation breakdown (emissions per tonne → minus EU free allowance → taxable per tonne → default taxable per tonne).
- Technical pipeline trace is tucked inside a collapsed *Automated calculation steps* toggle at the bottom.

### 2. Suppliers
- Lists upstream Indian suppliers (e.g., Pig Iron = **Verified**, Sponge Iron/DRI = **Waiting on supplier**, **€14,175 penalty**).
- **Remind** sends WhatsApp + Email (respecting **Mon–Sat, 9:30 am–7:30 pm IST** unless *"Send outside IST hours"* is ticked; uses WhatsApp 24h session vs. Meta template rules).
- **Enter data** records verified emissions and immediately recalculates savings and clears the penalty.

### 3. Inputs & proof
- One-line **Material balance** check (`1,120 t in → 1,000 t product + 80 t scrap + 35 t loss · Balanced`).
- **Energy & materials used** table showing normalized amounts, `tCO₂`, and proof status (`Linked`, `Solar verified`, `Needs lab cert`).
- **Edit** updates an input and recalculates emissions immediately (solar zero-carbon claims are rejected unless a solar contract is linked).
- **Source files** lists every original PDF/Excel with a live **Check file** button to re-verify its SHA-256 fingerprint.

### 4. Buyer files
- One row per EU buyer with volume, exemption status (`Exempt (under 50 t)` vs. `Taxable`), and savings.
- **Excel** & **PDF** are **buyer-safe** (only that buyer's shipment, live Excel formulas, zero plant totals or rival names).
- **Verifier ZIP** has a red lock button — it includes raw plant logs for accredited auditors under **NDA only** (never send directly to a buyer; multi-buyer shipping bills are always excluded).

### 5. Review & sign off
- Lists only **Open items** (blockers & warnings) with a **Mark done** button; informational scope notes stay tucked inside a collapsed section.
- **Approve this quarter** blocks approval if any hard error exists, otherwise seals the run with a permanent **64-character SHA-256 verification hash**.

### 6. Rules & rates
- Search bar to ask plain-English EU CBAM rule questions (answers quote official citations only — numbers never come from AI).
- Three clean reference tabs: **EU defaults & allowances**, **EU carbon prices**, and **India fuel & power factors**.

*(The What-If Simulator was intentionally removed from the dashboard to keep the interface focused and uncluttered.)*

---

## 3. How It Is Built

```mermaid
flowchart LR
    A["Factory files<br/>(Excel, CSV, PDF)"] --> B["SHA-256 vault<br/>+ SI unit converter"]
    B --> C["Upstream suppliers<br/>+ IST reminders"]
    C --> D["Pure Python Decimal<br/>physics & fee engine"]
    D --> E["Anomaly checks<br/>+ citation RAG"]
    E --> F["Buyer files &<br/>CBAM Desk UI"]
```

- **Frontend:** React 18, Vite 6, TypeScript, Tailwind CSS v4 (`@tailwindcss/vite`), Lucide icons.
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0 + Alembic, LangGraph (`Supervisor` + 3 sub-graphs), Celery + Redis (`Asia/Kolkata` schedule).
- **Data & Vault:** PostgreSQL 16 + `pgvector` and MinIO/S3 in Docker (`docker-compose.yml`); automatic SQLite + local SHA-256 vault fallback when running locally without Docker.
- **Documents:** `openpyxl` (live Excel formulas), `ReportLab` (PDFs), `pypdf` (PDF parsing).
- **Tests:** 43 automated `pytest` tests verifying unit conversions, physics bounds, Annex I/II scoping, PPA fallback, 2026–2028 rates, 50 t exemption, IST quiet hours, WhatsApp templates, Excel formulas, buyer isolation, and sign-off hashes.

---

## 4. Running Locally

```bash
# Optional: PostgreSQL (pgvector), Redis & MinIO (requires Docker)
cp -n .env.example .env && docker compose up -d postgres redis minio

# Database migrations & idempotent seed
.venv/bin/alembic upgrade head
.venv/bin/python scripts/seed_demo_data.py

# Backend API (http://127.0.0.1:8000/docs)
.venv/bin/uvicorn backend.app.main:app --reload --port 8000

# Dashboard UI (http://localhost:5173/)
cd frontend && npm run dev
```
