# CBAM Desk — End-to-End Platform Walkthrough, Agent Mechanics & Document Reference

> **Purpose:** Plain-English and technical reference for the **India-to-EU/UK CBAM Compliance & Emissions Packet Generator**, paired with the recorded raw end-to-end walkthrough video showing every page, live document upload, Tally import, and actual input/output documents.

---

## 1. Quick Start & Video Recording

- **Live Frontend:** `http://127.0.0.1:5173`
- **Live FastAPI Backend & Swagger Docs:** `http://127.0.0.1:8000` (`/docs`)
- **Raw Walkthrough Video:** [`CBAM_DESK_FULL_DEMO.mp4`](CBAM_DESK_FULL_DEMO.mp4) *(55 MB raw end-to-end Chrome session recording covering all 8 pages, live WhatsApp test reply, live Tally XML import, and rendered `msedcl_electricity_bill_q4_2026.pdf`)*
- **Sample Factory Input Files:** [`data/synthetic/`](data/synthetic/)
- **Sample Generated Output Files:** [`demo_outputs/`](demo_outputs/) (`buyer_a_summary.xlsx`, `buyer_a_euro_savings.pdf`, `monitoring_plan_steel.pdf`, `o3ci_steel.json`)

---

## 2. How the Agent Works (End-to-End Architecture)

CBAM Desk uses a **6-layer multi-agent workflow** with one strict design rule: **no LLM ever does math, unit conversions, benchmarks, or Euro calculations.**

```mermaid
flowchart LR
  A["1. Raw Factory Inputs\n(Excel, PDF bills, Tally XML, Supplier sheets)"] --> B["2. Immutable SHA-256 Vault\n(MinIO / local vault)"]
  B --> C["3. Unit Normalizer & Parser\n(MT/kg → t, kWh → MWh, Fuel+NCV → GJ)"]
  C --> D["4. LangGraph Supervisor\n(Ingestion → Precursor → Audit & Export)"]
  D --> E["5. Deterministic Decimal Core\n(Mass Balance, SEE, SEFA, UK CBAM, 5% Materiality, MILP)"]
  D --> F["6. Citation-Only RAG\n(EC & HMRC legal citations only — zero numbers)"]
  E --> G["7. Isolated Outputs\n(Buyer-Safe Excel/PDF, Verifier NDA ZIP, Monitoring Plan, O3CI JSON)"]
```

### What Happens Automatically Inside Each Layer
1. **Evidence Vault (`storage.py`)** — Every uploaded bill, lab report, Excel log, Tally XML, or supplier reply is hashed with `SHA-256` and saved immutably before processing. Any later modification fails the inline **Verify** check.
2. **Ingestion Sub-Graph (`subgraph_ingestion.py` + `parser_base.py` + `tally_importer.py`)**
   - Reads digital Excel/CSV/Tally XML/PDF text deterministically first.
   - Routes scanned PDFs/images through Vision/OCR adapters (`OpenAI` / `LlamaParse` when keys exist in `.env`, deterministic fallback offline) with per-field confidence checks. Any confidence `< 0.85` or failed reading cross-check opens a human-review flag (`FLAG_OCR_REVIEW_REQUIRED`).
   - Resolves messy Indian headers (`Qty MT`, `Net Wt (Kgs)`, `Coal Cons.`, `Furnace Oil Ltrs`, `Grid Power KWH`), strips Indian lakh commas (`1,25,000.50`), parses `DD/MM/YYYY`, and converts everything to exact SI units (`t`, `MWh`, `GJ`) using Python `decimal.Decimal`.
3. **Precursor & Supplier Sub-Graph (`subgraph_precursor.py` + `tasks.py`)**
   - Detects upstream Tier-2 precursors (`Pig Iron 72011000`, `DRI 72031000`, etc.).
   - Enforces **IST business hours** (Mon–Sat, 09:30–19:30) and **24-hour Meta WhatsApp session vs. template** rules when chasing suppliers.
   - Parses inbound English/Hinglish WhatsApp replies, validates returned `tCO₂e/t` against thermodynamic bounds, and stages submissions for verification approval before applying them as verified actuals.
   - Computes exact EUR default penalty exposure for any supplier still missing actual data.
4. **Deterministic Physics, Finance & Risk Core (`backend/app/engines/` — zero `float()` calls)**
   - **Mass Balance & Scope (`cbam_physics.py`):** Checks metallic input vs. net output + scrap + process loss (`±3%` tolerance), enforces Annex II indirect-emission exclusions for Iron & Steel and Aluminium (vs. Cement/Fertiliser where indirect is in scope), and forces CEA grid EF (`0.716 tCO₂/MWh`) whenever solar PPA lacks a linked contract.
   - **EU CBAM Finance (`cbam_finance.py`):** Applies official 2026–2028 CBAM factors (`0.975`, `0.950`, `0.900`), default mark-ups (`+10%`, `+20%`, `+30%`, with **Fertiliser `3102*` fixed at `+1%`**), actual vs. default SEFA splits, `50 t` *de minimis* (excluding Hydrogen & Electricity), EEA countries (`NO`, `IS`), and IR 2026/2498 third-country carbon price guardrails.
   - **UK CBAM Engine (`uk_cbam.py`):** Reuses the exact same activity ledger for UK CBAM (live 1 Jan 2027, direct emissions only, quarterly HMRC `GBP/tCO₂` rates, `£50,000` rolling 12-month importer value threshold).
   - **5% Materiality Engine (`materiality.py`):** Computes analytical partial-derivative error propagation (`dSEE / dX_i × δX_i`) against the 5% SEE ceiling (`IR (EU) 2025/2546 Art. 5`), combining Root-Sum-Square (RSS) and linear worst-case risk to predict verifier opinion.
   - **22-Element Monitoring Plan (`monitoring_plan.py`):** Auto-populates all 22 mandatory `IR (EU) 2025/2547 Art. 5(6) & Annex II A.5` elements directly from plant data, meter calibration dates, and SHA-256 document hashes.
   - **MILP Optimizer & Downstream BOM (`optimizer.py`, `bom_dag.py`):** Uses `scipy.optimize.milp` to minimize total landed cost (material + power + carbon fees), then re-computes and verifies every output in exact `Decimal`. Supports multi-level downstream BOM trees with cycle rejection (`ERR_BOM_CYCLE`) and pre- vs. post-consumer scrap rules.
5. **Citation-Only Regulatory RAG (`rag_regulator.py`)** — Searches seeded/official EC & HMRC guidance chunks strictly to attach **legal citations and explanations** — never to inject numeric emission factors into calculations.
6. **Multi-Buyer & Multi-Tenant Isolation (`ec_excel_exporter.py`, `packet_packager.py`, `o3ci_exporter.py`)** — Every buyer receives strictly pro-rated shipment figures with zero plant totals, zero third-party buyer names, and zero combined `export_shipping_bills.csv`.

---

## 3. Page-by-Page Platform Walkthrough (Same Order as the Video)

| # | Page | What You See & Do | Value It Provides |
|---|---|---|---|
| **1** | **Home** | Realistic 3D WebGL Earth (`Natural Earth 50m`) centered between Pune (`INPNQ`) and Europe, showing emerald India→EU arcs with ground shadows and amber-ochre global CBAM flows. Toggle `All corridors` / `Your shipments`, hover a card to spotlight a destination pill (`Hamburg · 650 t`), click to enter Summary. | Instant visual picture of export routes, liable volume (`1,120 t`, excluding `32 t` exempt), and net portfolio savings (`€231,269`). |
| **2** | **Summary** | Unified 4-KPI strip (savings, fees, carbon intensity, liable volume), `EU` / `UK` regime switcher, grounded emissions bridge bar chart, rate breakdown, and buyer allocation table. Switch products (`Steel Coils (HRC)` / `Aluminium Profiles`) from the top bar. | Compare EU CBAM (2026+) and UK CBAM (2027+) side by side from the exact same plant data without duplicate spreadsheets. |
| **3** | **Suppliers** | Tier-2 supplier coverage bar, verified actuals vs. default penalties, one-click reminders, recent **Messages** audit trail, and sandbox **Test reply** simulator (complete, incomplete Hinglish, or out-of-range replies). | Prevents heavy default mark-up penalties on missing upstream supplier data and blocks unrealistic numbers before they enter a filing. |
| **4** | **Inputs & Proof** | **Upload** PDF/Excel/CSV/image evidence, click **Import Tally** to pull XML daybook vouchers, or **Add bill** manually. Inspect **Mass balance** bar (`−5 t` gap check), **Fuel & flux mix** donut, SI-normalized **Entries** ledger (inline edit), and **Documents** list with live SHA-256 **Verify → Intact** check. | Automates messy Indian Excel/bill conversion (`MT`/`kg`/`Ltrs`/`kWh`, lakh commas) while binding every figure to its immutable proof file. |
| **5** | **Strategy & Quotes** | `EU | UK` **Sourcing optimizer** (adjust solar %, scrap %, and solar tariff caps), interactive **Cost vs. emissions** frontier chart, **Export quote calculator** (`±20%` ETS stress test + margin-preserving FOB), and **Downstream BOM** table (`Pre-consumer` vs. `Post-consumer` scrap). | Turns CBAM from a compliance cost into margin protection before signing export contracts. |
| **6** | **Monitoring Plan** | All 22 mandatory English elements (`v1.x`, 6-year retention), readiness progress bar, overdue meter alert (`MSEDCL-HT-PNQ-44029`), filter pills (`All`, `Needs input`, `Overdue`, `Covered`), inline accordion row editor, and **CSV / JSON / Export PDF** downloads. | Keeps an auditor-ready English monitoring plan synced with live plant meters, calibration dates, and document hashes. |
| **7** | **Review & Sign Off** | **Verifier outlook** predicted opinion, **5% ceiling**, **Combined risk** (`RSS` & worst-case), **Risk breakdown** horizontal bars against the dashed `100% ceiling` line, **Priority actions**, **Open flags** resolution, **Quarter sign-off** (seals with SHA-256 hash), and collapsible **Resolved items & notes**. | Spots audit risks before paying an accredited verifier and locks approved quarters with a tamper-evident digest. |
| **8** | **Buyer Files & Rules** | **Buyer files:** **EU Operator Portal submission** (`O3CI JSON`, zero buyer names) + isolated per-buyer **Buyer Excel**, **Buyer PDF**, and **Verifier ZIP (NDA)**. **Rules & rates:** **Guidance search** (citation-backed Q&A) + live **EU defaults**, **UK rates**, **EU ETS**, and **Fuel & grid factors** tables. | Eliminates accidental leakage of plant totals or competing buyers while giving auditors and teams instant versioned rate lookup. |

---

## 4. What Possible Input Documents Look Like (`data/synthetic/`)

These real sample files are generated offline in [`data/synthetic/`](data/synthetic/) so you can test and demo uploads immediately:

| File | Document Type | What It Contains & Special Cases |
|---|---|---|
| [`pune_steel_mill_q4_2026_production.xlsx`](data/synthetic/pune_steel_mill_q4_2026_production.xlsx) | Messy Plant Production Log (`.xlsx`) | Sheet `Q4_2026_ShopLog`. Deliberately uses messy Indian headers (`Qty MT`, `Net Wt (Kgs)`, `Coal Cons.`, `Furnace Oil Ltrs`, `Grid Power KWH`), lakh commas (`2,50,000.00`, `1,55,000`), and `DD/MM/YYYY` dates (`15/10/2026` – `12/12/2026`). Row 4 (`12.00 MT` coal) leaves `NCV Cert Ref` blank to trigger `FLAG_MISSING_NCV_LAB_CERT`. |
| [`pune_aluminum_q4_2026_production.xlsx`](data/synthetic/pune_aluminum_q4_2026_production.xlsx) | Aluminium Production Log (`.xlsx`) | Clean secondary/recycled aluminium extrusion run (`CN 76042100`, `120 t` net output, captive solar PPA + grid + natural gas). |
| [`export_shipping_bills_q4_2026.csv`](data/synthetic/export_shipping_bills_q4_2026.csv) | Customs Export Shipping Bills (`.csv`) | Maps Indian 8-digit ITC-HS codes (`72081010`, `72081090`, `76042190`) to EU 8-digit CN codes across **4 buyers**: *RheinMetallbau GmbH* (`DE`, `650 t`), *Rotterdam Industrial Alloys BV* (`NL`, `350 t`), *Nordic Extrusion AB* (`SE`, `120 t`), and *Alpine MicroParts GmbH* (`AT`, `32 t` — exempt under 50 t). **Strictly excluded from Verifier ZIPs and Buyer-Safe exports.** |
| [`pune_steel_q4_2026_tally_vouchers.xml`](data/synthetic/pune_steel_q4_2026_tally_vouchers.xml) | Tally Prime XML Daybook (`.xml`) | Standard `<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA><TALLYMESSAGE><VOUCHER>` export containing 5 real vouchers: Coal purchase (`8.50 MT`), HSD Diesel (`1200 Ltrs`), MSEDCL HT electricity journal (`15000 kWh`), EU HRC export sales (`650 MT`), and a non-CBAM office stationery payment (automatically ignored!). |
| [`msedcl_electricity_bill_q4_2026.pdf`](data/synthetic/msedcl_electricity_bill_q4_2026.pdf) | State Utility Electricity Bill (`.pdf`) | Meter `MSEDCL-HT-PNQ-44029`, sanctioned load `12,500 kVA`, consumption **`620,000 kWh`** (`620.00 MWh`), ref India CEA Baseline v20 (`0.716 tCO₂/MWh`), invoice date `31/12/2026`. |
| [`sgs_coal_ncv_lab_cert_q4_2026.pdf`](data/synthetic/sgs_coal_ncv_lab_cert_q4_2026.pdf) | ISO/IEC 17025 Coal NCV Lab Certificate (`.pdf`) | Cert `SGS-2026-Q4-001` (ASTM D5865 / ISO 1928) covering Batches 1–3 (`28.00 MT`): tested NCV **`19.20 GJ/t`**, Carbon `52.4%`, Ash `28.1%`, Moisture `10.6%`. |
| [`weighbridge_scrap_log_q4_2026.pdf`](data/synthetic/weighbridge_scrap_log_q4_2026.pdf) | Weighbridge Reconciliation Summary (`.pdf`) | Cert `W&M-MH-2026-7712` (valid to `30/06/2027`): `1,000.00 MT` net steel output + `80.00 MT` saleable scrap + `35.00 MT` process loss vs. `1,120.00 MT` metallic input (**`−0.45%` variance**, within `±3.0%` tolerance). |
| [`captive_solar_ppa_contract.pdf`](data/synthetic/captive_solar_ppa_contract.pdf) | Direct-Line Renewable PPA Contract (`.pdf`) | Agreement `PPA-DECCAN-SOLAR-2025-09`, `4.5 MW` capacity, `96.00 MWh` quarterly generation, direct-line captive feeder (zero grid wheeling), hourly match verified, no double-counting of I-RECs/RECs, claimed EF `0.000 tCO₂/MWh`. |
| [`tier2_pig_iron_supplier_see.xlsx`](data/synthetic/tier2_pig_iron_supplier_see.xlsx) | Tier-2 Supplier SEE Sheet (`.xlsx`) | Actual verified embedded emissions returned by *Kalinga Pig Iron Ltd.* (`INBBI`, `1.92 tCO₂e/t`). |
| [`bad_mass_balance_test.xlsx`](data/synthetic/bad_mass_balance_test.xlsx) | Broken Fixture (`.xlsx`) | Intentionally invalid mass-balance file used in automated tests to prove `ERR_MASS_BALANCE_VIOLATION` and `ERR_THERMODYNAMIC_BOUND` hard stops. |

---

## 5. What Every Generated Output Document Looks Like

### A. Buyer-Safe Excel Workbook (`Summary_Communication_<EORI>_<CN>_<PERIOD>.xlsx`)
**Distribution:** **Safe to email directly to the EU importer.** Contains **6 sheets with live Excel formulas** (no hardcoded final totals):
1. `A_InstData` — Installation metadata, UN/LOCODE `INPNQ`, CN code, route, and **only this buyer's tonnage (`650 t`)**.
2. `B_EmInst` — Emission source stream list with SI units, PPA status, and `SHA-256` proof hashes.
3. `C_Emissions&Energy` — Buyer-pro-rated fuel, process, and electricity rows with live formulas (`Energy (GJ)`, `Direct tCO₂e`, `Indirect tCO₂e`, `TOTAL ALLOCATED`).
4. `D_Processes` — Buyer-pro-rated Tier-2 precursors (`227.5 t` Pig Iron + `292.5 t` DRI = `520 t`) with supplier `UN/LOCODE`, applied SEE, and data basis (`VERIFIED_ACTUAL`).
5. `I_Processes&Products` — Actual Direct SEE (`1.928609 tCO₂e/t`), Annex II indirect exclusion (`0.44392`), SEFA deduction (`1.1895`), Chargeable Actual SEE (`0.739109`), and Chargeable Default SEE (`3.5185`).
6. `Summary_Communication` — Single-sheet importer summary linking directly to `'I_Processes&Products'!B10` etc., showing Estimated Liability Actuals (`€36,031.58`), Default (`€171,526.88`), and **Savings (`€135,495.30`)**.

### B. Buyer-Safe Euro-Savings Statement PDF (`CBAM_Euro_Savings_<EORI>_<CN>_<PERIOD>.pdf`)
**Distribution:** **Safe to email directly to the EU importer.** Single crisp page with:
- Multi-buyer isolation attestation banner (`RheinMetallbau GmbH` / `DE123456789012` only — zero total plant output, zero other buyers).
- Section 1: Importer Shipment & Scope Summary (`650.0000 t`, `CBAM_LIABLE`, Indirect Electricity `Excluded (Annex II)`).
- Section 2: Side-by-side **Actual Verified vs. Marked-Up Default (+10%)** comparison table with bold emerald banner: **`NET ESTIMATED CBAM CERTIFICATE SAVINGS (VS. DEFAULT) — €135,495.32`**.
- Section 3: Verifier Evidence Integrity table listing every contributing stream's immutable `SHA-256` hash prefix.

### C. Verifier Audit Pack ZIP (`ISO 14065 Verifier NDA Only`)
**Distribution:** **Strictly for your accredited ISO 14065 verifier under NDA — do NOT send to the EU buyer.** Contains 12 files:
- Both Buyer-Safe files (`Summary_Communication_*.xlsx`, `CBAM_Euro_Savings_*.pdf`)
- `evidence/` folder with all raw supporting factory files (`pune_steel_mill_q4_2026_production.xlsx`, `msedcl_electricity_bill_q4_2026.pdf`, `sgs_coal_ncv_lab_cert_q4_2026.pdf`, `weighbridge_scrap_log_q4_2026.pdf`, `tier2_pig_iron_supplier_see.xlsx`, supplier WhatsApp submission receipt)
- `Monitoring_Plan_<RUN>.pdf` & `Monitoring_Plan_<RUN>.json` (22-element plan)
- `EVIDENCE_SHA256_MANIFEST.json` (schema v1.2, every file's classification, `byte_size`, and `sha256`, with `"combined_shipping_bills_excluded": true`)
- `README_VERIFIER.txt` (distribution policy notice)
- **Unconditionally excluded:** combined multi-buyer `export_shipping_bills_q4_2026.csv`.

### D. 22-Element English Monitoring Plan (`PDF` / `JSON` / `CSV`)
2-page auditor-ready report covering all 22 mandatory elements under `IR (EU) 2025/2547 Art. 5(6) & Annex II A.5`: version (`v1.5`), readiness (`95%`), overdue calibration warning (`MSEDCL-HT-PNQ-44029`), 6-year minimum retention notice, status per element (`COMPLETE`, `NEEDS INPUT`, `N/A (Reasoned)`), meter IDs, and linked `SHA-256` document prefixes.

### E. EU O3CI Operator Portal Submission (`O3CI_Operator_Submission_<RUN>.json`)
**Distribution:** Operator registration / EU Portal upload. Explicitly sets `"buyer_identities_included": false`, exporting operator identity, `UN/LOCODE: INPNQ`, coordinates (`18.7606, 73.8636`), monitoring plan version, verified Direct SEE (`1.928609`), informational Indirect SEE (`0.526670`), SEFA references, all 6 evidence SHA-256 digests, and all 8 statutory regulation citations.

---

## 6. How to Run the Exact Same Demo Yourself

```bash
# Start backend (SQLite offline mode — zero Docker needed)
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# Start frontend (new terminal)
cd frontend && npm run dev -- --host 127.0.0.1 --port 5173

# Run automated verification suite (65 tests)
.venv/bin/pytest -q
```

*(For production deployment with PostgreSQL 16 + `pgvector`, Redis/Celery, MinIO/S3, real Vision OCR, WhatsApp Cloud API, and email, configure `.env` from `.env.example` and run `docker compose up -d && alembic upgrade head && python scripts/seed_demo_data.py`.)*
