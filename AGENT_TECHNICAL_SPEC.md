# EU CBAM Compliance & Emissions Packet Generator — Complete Technical Specification

A comprehensive engineering reference describing **what this agent does**, **how it works step-by-step**, **every input and output**, **all algorithms, formulas, and guardrails**, **where LLMs/RAG are used vs. strictly forbidden**, **database schema**, **API surface**, and the **full tech stack**.

---

## 1. What This Agent Does

This system is a **6-layer, multi-agent compliance backend and web dashboard** built for **Indian manufacturers exporting CBAM-covered goods to the European Union** under the **2026+ CBAM Definitive Regime** (Regulation (EU) 2023/956 and Implementing Regulations (EU) 2025/2620, 2025/2621, and 2026/1740).

- **v1 product focus:** **Iron & Steel** (`CN 72xx`, `73181500`) and **Aluminum** (`CN 76xx`).
- **Extensible schema:** Reference rows included for **Cement** (`25232900`) and **Fertilizers** (`31021010`), plus CN prefix support for **Hydrogen** (`28041000`).

### Core Job
1. Ingest messy Indian factory spreadsheets, PDFs (utility bills, coal lab certificates, weighbridge logs, solar PPA contracts), Tier-2 supplier emissions sheets, and Indian customs export shipping bills.
2. Hash and store every raw source document immutably (`SHA-256`) so an accredited EU verifier can prove nothing was tampered with.
3. Normalize Indian units, lakh-formatted numbers, dates, and 8-digit ITC-HS codes deterministically into SI units (`t`, `MWh`, `GJ`) and EU 8-digit CN codes.
4. Track upstream Tier-2 precursor suppliers (e.g., Pig Iron, Sponge Iron/DRI), quantify the exact EUR penalty for missing data, and schedule WhatsApp/Email chase reminders during Indian business hours.
5. Run all emissions, mass-balance, thermodynamic, benchmark (`SEFA`), and Euro liability math in **pure Python `decimal.Decimal` — zero LLM math, zero `float()`**.
6. Answer regulatory questions via `pgvector` RAG **strictly for legal citations and rule explanations** (never numeric emission factors).
7. Detect pre-verifier anomalies and lock quarter sign-off behind a Human-in-the-Loop (HITL) gate producing an immutable `SHA-256` attestation seal.
8. Generate strictly isolated per-buyer compliance packets, explicitly separating **Buyer-Safe** files (`.xlsx` + `.pdf`) from **ISO 14065 Verifier NDA Only** audit packs (`.zip`).

### 5 Non-Negotiable Architectural Rules
| Rule | Enforcement Mechanism |
|---|---|
| **Zero LLM Math & Unit Safety** | All physics, conversions, benchmarks, and EUR math live in `backend/app/engines/` using `decimal.Decimal` exclusively (verified zero `float()` calls in engines). |
| **RAG Strictly for Citations** | `rag_regulator.py` never writes numeric factors into calculations; all numeric values come from SQL tables `cbam_regulatory_tables`, `eu_ets_prices`, and `emission_factor_tables`. |
| **Verifier-First Evidence Lineage** | Every uploaded/seeded raw file is stored immutably with `SHA-256` digest (refusing key overwrites with mismatched hashes) and linked directly to `activity_inputs` / `precursor_bom_items`. |
| **Strict Multi-Buyer Isolation** | Buyer A's `.xlsx`, `.pdf`, and Verifier `.zip` never contain Buyer B/C/D names, EORIs, tonnages, or combined `export_shipping_bills_q4_2026.csv`. Buyer-safe `.xlsx`/`.pdf` scale all rows proportionally so total plant tonnage never leaks. |
| **Official-First, Synthetic-Fallback** | Checks `/data/official/` first for real EC Excel/PDF/JSON artifacts; otherwise automatically bootstraps `/data/seed/` and generates 9 realistic dummy factory files under `/data/synthetic/`. |

---

## 2. How It Works — 6-Layer Architecture & LangGraph Workflow

```mermaid
flowchart TB
    subgraph L1["Layer 1: Ingestion & Normalization (subgraph_ingestion.py)"]
        A1["check_cn_scope_node<br/>ITC-HS → EU CN8, Annex I/II scope"] --> A2["normalize_and_hash_node<br/>SI units + SHA-256 hash check"]
    end

    subgraph L2["Layer 2: Precursor BOM & Chase (subgraph_precursor.py)"]
        B1["detect_precursors_node<br/>Flag missing actuals & EUR penalty"] --> B2["evaluate_chase_node<br/>Queue IST WhatsApp/Email reminders"]
    end

    subgraph L3["Layer 3: Deterministic Core (engines/)"]
        C1["cbam_physics.py<br/>Mass balance, bounds, PPA 0.716, 2026 stock"]
        C2["cbam_finance.py<br/>SEFA, +10/+20/+30% markup, 50t de minimis"]
    end

    subgraph L4["Layer 4: Regulatory Citation RAG (rag_regulator.py)"]
        D1["pgvector cosine_distance / SQLite cosine<br/>18 EC Guidance excerpts + official PDFs"]
    end

    subgraph L5["Layer 5: Audit, HITL & Export (subgraph_audit_export.py)"]
        E1["physics_finance_gate_node<br/>Run engines + anomaly_detector.py"] --> E2["export_gate_node<br/>Block if BLOCKER / CALC_ERROR open"]
    end

    subgraph L6["Layer 6: Supervisor & Delivery"]
        F1["supervisor.py (LangGraph StateGraph)"]
        F2["FastAPI + React UI + Celery Beat + Exporters"]
    end

    F1 --> L1
    L1 -->|"is_cbam_covered = True"| L2
    L1 -->|"is_cbam_covered = False"| DONE(["END"])
    L2 --> L5
    L3 -.-> E1
    L4 -.-> F2
    L5 --> F2
```

### LangGraph State (`backend/app/graph/state.py`)
`CBAMState` (`TypedDict`, `total=False`) carries:
- **Identifiers & Scope:** `run_id`, `run_code`, `cn_code`, `itc_hs_code`, `country_code`, `reporting_year`, `reporting_period`, `production_route`, `sector`, `indirect_in_scope`, `is_cbam_covered`.
- **Sub-Graph 1 (Ingestion):** `raw_file_paths`, `header_resolution_map`, `normalized_activities`, `evidence_hashes`, `net_output_tonnes`, `saleable_scrap_tonnes`, `process_loss_tonnes`, `metallic_input_tonnes`.
- **Sub-Graph 2 (Precursor):** `precursor_items`, `pending_suppliers`, `missing_precursor_penalty_eur`, `chase_actions_taken`.
- **Sub-Graph 3 (Audit & Export):** `physics_result`, `finance_result`, `anomalies`, `citations`, `has_blockers`, `hitl_required`, `status`, `buyer_filter_id`, `exported_packets`.
- **Observability:** `agent_trace` (list of step log strings rendered in the UI under *Calculation log*), `errors`.

### Routing Logic (`backend/app/graph/supervisor.py`)
1. `START` → `ingestion_subgraph` (`check_cn_scope` → `normalize_and_hash`).
2. Conditional edge `_supervisor_route(state)`:
   - If `is_cbam_covered is False` → `END`.
   - Else → `precursor_subgraph` (`detect_precursors` → `evaluate_chase`).
3. `precursor_subgraph` → `audit_export_subgraph` (`physics_finance_gate` → `export_gate`).
4. `export_gate`: if `has_blockers` is `True`, sets `status = "HITL_HOLD"` and prevents release; otherwise marks eligible for buyer-isolated export.

---

## 3. Inputs Specification

### A. Factory & Evidence Files (Uploaded via UI, API, or `/data/synthetic/`)
Accepted extensions on `POST /api/runs/{run_id}/upload`: `.pdf`, `.xlsx`, `.xls`, `.csv`, `.txt`, `.png`, `.jpg`, `.jpeg` (max **25 MB**).

| Document Type (`doc_type`) | Format | Synthetic Fixture | Fields Parsed Deterministically | Effect on Run |
|---|---|---|---|---|
| `PRODUCTION_LOG` | `.xlsx` / `.xls` | `pune_steel_mill_q4_2026_production.xlsx`, `pune_aluminum_q4_2026_production.xlsx`, `bad_mass_balance_test.xlsx` | Metadata key-values (`UN/LOCODE`, `CN Code`, `Route`, `Period`), 3-tier mapped headers, `DD/MM/YYYY` dates, Indian lakh decimals | Records sheet info & feeds ingestion (`Qty MT`, `Net Wt (Kgs)`, `Coal Cons.`, `Furnace Oil Ltrs`, `Grid Power KWH`, `Limestone Flux`, `Graphite Electrodes`, scrap, loss, metallic input) |
| `SHIPPING_BILLS` | `.csv` | `export_shipping_bills_q4_2026.csv` | `shipping_bill_no`, `shipment_date`, `buyer_name`, `buyer_eori`, `buyer_country`, `buyer_email`, `itc_hs_code` → `eu_cn_code`, `quantity_mt`, `production_route` | Allocates quarterly rate to each EU buyer & evaluates 50 t exemption *(strictly excluded from all export packets)* |
| `UTILITY_BILL` | `.pdf` | `msedcl_electricity_bill_q4_2026.pdf` | `Meter ID`, `Consumption` (`kWh`) via whitespace/colon regex | Converts `kWh → MWh`, updates linked `GRID_ELECTRICITY` row & SHA-256 |
| `NCV_LAB_CERT` | `.pdf` | `sgs_coal_ncv_lab_cert_q4_2026.pdf` | `Certificate No`, `Tested NCV` (`GJ/t`), `Carbon Content` (`%`) | Auto-links to first uncertified solid fuel batch, recomputes GJ & `tCO₂`, clears `FLAG_MISSING_NCV_LAB_CERT` |
| `WEIGHBRIDGE_LOG` | `.pdf` | `weighbridge_scrap_log_q4_2026.pdf` | `Saleable Scrap` (`MT`), `Process Loss` (`MT`) | Updates run's mass-balance scrap/loss and recalculates |
| `PPA_CONTRACT` | `.pdf` | `captive_solar_ppa_contract.pdf` | `Contracted Capacity` (`MW`), `Quarterly Generation` (`MWh`), `physical_direct_link` (`direct-line`/`captive`), `no_double_counting_irec` (`no double-counting`) | Authorizes `0.000000 tCO₂/MWh` on linked electricity row |
| `SUPPLIER_SEE_SHEET` | `.xlsx` | `tier2_pig_iron_supplier_see.xlsx` | `Supplier Legal Name`, `UN/LOCODE`, `CBAM CN Code`, `Reporting Period`, `Actual Direct SEE`, `Actual Indirect SEE`, `Verifier / Internal Ref` | Matches `PrecursorBOMItem` by ID or CN code, sets `VERIFIED_ACTUAL`, removes default penalty |

### B. Manual Bill Entry (`POST /api/runs/{run_id}/activities`)
- Form fields: `material_code`, `quantity`, `unit`, `description`, `ncv_override` (optional), `is_ppa_qualified` (bool), `file` (optional receipt).
- Sums **additively** into the quarterly run total; omitting `file` triggers `FLAG_MISSING_EVIDENCE_HASH` (`BLOCKER`).

### C. Interactive API Inputs
- **Edit activity:** `PATCH /api/activities/{activity_id}` (`raw_value`, `normalized_quantity`, `ncv_gj_per_tonne`, `is_ppa_qualified`, `lineage_note`).
- **Submit supplier actuals:** `POST /api/precursors/submit-actuals` (`precursor_item_id`, `actual_direct_see`, `actual_indirect_see`, `supplier_un_locode`, `notes`).
- **Trigger supplier reminder:** `POST /api/precursors/{item_id}/chase` (`channel`: `WHATSAPP | EMAIL | BOTH`, `force_outside_business_hours`).
- **Resolve anomaly:** `POST /api/anomalies/{anomaly_id}/resolve` (`resolution_note`, `resolved_by`, `action`: `RESOLVED | OVERRIDDEN`).
- **Sign off quarter:** `POST /api/runs/{run_id}/signoff` (`verifier_name`, `notes`, `override_warnings`).
- **What-if simulation (backend API):** `POST /api/runs/{run_id}/simulate` (`ppa_renewable_share_pct`, `dri_actual_see_override`, `carbon_price_paid_india_eur`, `ets_price_override_eur`, `reporting_year_override`). *(Removed from the dashboard UI per product simplification.)*
- **RAG query:** `POST /api/regulatory/query` (`question`, optional `sector`, `cn_code`).
- **Inbound WhatsApp webhook:** `POST /webhooks/whatsapp` (Meta Cloud API payload; records reply & opens 24h session window).

### D. Reference & Official Override Directories
- `/data/official/` — Drop-in override location checked **before** `/data/seed/`:
  - `ec_cbam_template_v1.xlsx` (populated directly if present, preserving EC formulas)
  - `cbam_regulatory_2026_official.json`
  - `guidance_pdfs/*.pdf` (chunked and embedded via `scripts/bootstrap_regulatory_data.py --ingest-official-pdfs`)
- `/data/seed/` — Built-in versioned fallbacks:
  - `cbam_regulatory_2026_india.json` (**42 rows**, 2026–2028)
  - `eu_ets_prices.json` (**12 periods**: 2026 quarterly + 2027 weekly)
  - `india_cea_ipcc_factors.json` (**10 rows**: 2 grid factors + 8 fuels/process materials)
  - `ec_guidance_excerpts.json` (**18 citation-tagged chunks**)

---

## 4. Outputs Specification

### A. Generated Compliance Files (Always Fresh via API + Seed Snapshots in `/data/exports/`)

| Artifact | Classification Header | Filename Pattern | Contents & Isolation |
|---|---|---|---|
| **Buyer-Safe Excel** | `X-CBAM-Classification: BUYER_SAFE` | `Summary_Communication_<RUN>_<EORI>.xlsx` | 6 tabs mirroring EC Operator's Emissions Report V1.0, pro-rated strictly to `ratio = buyer_tonnes / total_net_output_tonnes`. **Live Excel formulas** across tabs. Zero plant totals, zero raw logs, zero other buyers. |
| **Buyer-Safe PDF** | `X-CBAM-Classification: BUYER_SAFE` | `CBAM_Euro_Savings_<RUN>_<EORI>.pdf` | 1-page A4 ReportLab executive statement: isolation attestation box, shipment & scope table, Actual vs. Marked-Up Default EUR comparison, emerald savings bar, SHA-256 lineage prefixes, regulatory footer. |
| **Verifier Audit Pack** | `X-CBAM-Classification: ISO_14065_VERIFIER_NDA_ONLY` | `Verifier_NDA_AuditPack_<RUN>_<EORI>.zip` | Both buyer-safe files + `evidence/*` raw source documents (production Excel, utility bill, coal NCV cert, weighbridge log, PPA, Tier-2 SEE sheets) + `EVIDENCE_SHA256_MANIFEST.json` (`schema_version: "1.1"`, `do_not_forward_to_eu_buyer: true`, `combined_shipping_bills_excluded: true`) + `README_VERIFIER.txt`. Combined `export_shipping_bills_q4_2026.csv` is **unconditionally stripped**. |

#### Exact Live Formulas Inside Generated `.xlsx`
1. `A_InstData` — Installation metadata, UN/LOCODE, CN code, route, boundary, recipient buyer & EORI.
2. `B_EmInst` — Emission source registry (`SRC-01`, ...), SI unit, PPA flag, evidence SHA-256.
3. `C_Emissions&Energy` — Scaled SI quantities + formulas:
   - `FUEL`: Energy `=C{r}*E{r}`, Direct CO₂ `=F{r}*G{r}*H{r}`, Indirect `0`.
   - `PROCESS_MATERIAL`: Energy `0`, Direct CO₂ `=C{r}*G{r}`, Indirect `0`.
   - `ELECTRICITY`: Energy `=C{r}*3.6`, Direct `0`, Indirect `0` (if PPA qualified) else `=C{r}*G{r}`.
   - Totals row: `=SUM(F5:F{end})`, `=SUM(I5:I{end})`, `=SUM(J5:J{end})`.
4. `D_Processes` — Scaled precursor BOM rows + `=F{r}*G{r}`, totals `=SUM(F4:F{end})`, `=SUM(H4:H{end})`.
5. `I_Processes&Products` — Cross-sheet formulas:
   - `B7 = 'C_Emissions&Energy'!I{tot_c}` (Own Direct)
   - `B8 = 'C_Emissions&Energy'!J{tot_c}` (Own Indirect)
   - `B9 = 'D_Processes'!H{tot_d}` (Precursor Direct)
   - `B10 = (B7+B9)/B6` (Actual Direct SEE)
   - `B11 = B8/B6` (Actual Indirect SEE)
   - `B12 = B10+B11` if Annex I else `=B10` (In-Scope SEE)
   - `B15 = B13*B14` (SEFA Deduction)
   - `B16 = MAX(0,B12-B15)` (Chargeable Actual SEE)
   - `B18 = MAX(0,B17-B15)` (Chargeable Default SEE)
6. `Summary_Communication` — Importer declaration sheet chained to `I_Processes&Products`:
   - `B14 = 'I_Processes&Products'!B10`, `B15 = 'I_Processes&Products'!B11`
   - `B16 = 'I_Processes&Products'!B16`, `B17 = 'I_Processes&Products'!B18`
   - `B19 = ROUND(B12*B16*B18,2)` (Estimated Actual Liability EUR)
   - `B20 = ROUND(B12*B17*B18,2)` (Estimated Default Liability EUR)
   - `B21 = ROUND(B20-B19,2)` (Estimated EUR Savings)

### B. Other Outputs
- **6-Page React Compliance Dashboard (`http://localhost:5173/`):** *Summary* (KPIs + SVG Emissions Bridge waterfall + Shipment allocation + collapsible calculation log), *Suppliers* (coverage meter + IST reminders + actuals entry + outreach timeline), *Inputs & proof* (Upload/Add bill drawer + mass-balance stacked bar + SVG CO₂ mix donut + activity edit + SHA-256 live re-hash), *Buyer files* (batch split bar + Buyer-Safe vs. Verifier NDA split), *Review & sign off* (3-checkpoint readiness strip + open checks + SHA-256 sign-off seal), *Rules & rates* (citation Q&A + segmented 2026/2027/2028/All tables).
- **Cryptographic Quarter Sign-Off Seal:** 64-char `SHA-256` stored on `compliance_runs.signoff_sha256`.
- **Outbound Chase Logs:** Persisted in `communication_logs` (WhatsApp Meta template/session + Email).
- **Seeded Demo Results (Initial Seed vs. Post-UI Update):**
  - Initial seed (`RUN-2026Q4-STEEL-7208`, 1,000 t, Raipur missing): Direct SEE `2.905109 tCO₂/t`, Savings `€135,216.82`, DRI mark-up penalty `€14,175.00`.
  - After entering Raipur actual `2.45 tCO₂/t`: Direct SEE `1.9286 tCO₂/t`, Liability `€55,433` (German 650 t slice: `€36,031.56` vs. `€171,526.88`, **saved `€135,495.32`**), Total steel savings `€208,454`.
  - `RUN-2026Q4-ALUM-7604` (120 t, recycled + solar PPA): Direct SEE `0.413064 tCO₂/t`, Savings `€22,814.42`, *Alpine MicroParts GmbH* (`32 t`) marked `DE_MINIMIS_EXEMPT` (`€0.00`).

---

## 5. Complete Logic & Algorithms (Zero-LLM Deterministic Core)

All arithmetic uses `decimal.Decimal` with `ROUND_HALF_UP` quantization (`QUANT_6 = 0.000001`, `QUANT_4 = 0.0001`, `QUANT_2 = 0.01`).

### 5.1 3-Tier Header Resolver (`backend/app/engines/unit_normalizer.py`)
Given any messy Indian Excel column header:
1. **Tier 1 (`TIER_1_EXACT`):** Lowercase, replace `[_\-./()\[\]]+` with spaces, exact match against `CANONICAL_HEADER_ALIASES` (20 canonical fields, e.g. `"Qty MT"`, `"Net Wt (Kgs)"`, `"Coal Cons."`, `"Furnace Oil Ltrs"`, `"Grid Power KWH"`).
2. **Tier 2 (`TIER_2_FUZZY`):** Substring containment (score `0.85` / `0.76`) and `difflib.SequenceMatcher` ratio against all aliases; accepts best match with score **≥ 0.72**.
3. **Tier 3 (`TIER_3_UNIT_TOKEN`):** Regex keyword rule fallback (`coal`+`steam`→`indian_steam_coal`, `furnace`/`fo`/`hfo`→`furnace_oil`, `msedcl`/`discom`/`grid`→`grid_electricity`, etc.) paired with `infer_unit_from_header()` regexes (`kWh`, `MWh`, `GWh`, `GJ`, `L`, `kL`, `m3`, `kg`, `qtl`, `t`).
4. **Duplicate-alias collision guard (`parser_base.py`):** Keeps the first canonical column (preferring SI `"t"` over `"kg"` if both `"Qty MT"` and `"Net Wt (Kgs)"` appear in the same sheet).

### 5.2 Indian Number, Date, & Customs Mapping Parsers
- **`parse_indian_decimal`:** Strips `[₹€$,\s]+` (converts Indian lakh/crore `"1,25,000.50"` → `Decimal("125000.50")`), strips trailing unit suffixes (`mt/kg/kwh/mwh/ltrs/gj/%`), converts parentheses `(x)` to `-x`, maps `-`/`NA`/`nil` to `0`.
- **`parse_indian_date`:** Deterministic day-first parsing order: `%d/%m/%Y`, `%d-%m-%Y`, `%Y-%m-%d`, `%d.%m.%Y`, `%Y/%m/%d`, `%d-%b-%Y`.
- **`map_itchs_to_eu_cn`:** Strips non-digits, pads 6-digit HS codes with `"00"`, enforces exact 8-digit length, maps via `ITCHS_TO_EU_CN_MAP` (e.g. `72081010`/`72081090` → `72081000`, `76042190` → `76042100`, `31021000` → `31021010`), checks coverage against `("72", "73", "76", "2523", "3102", "28041000")`.

### 5.3 SI Unit Normalization Factors
- **Mass → `t`:** `t`/`mt`/`tonne` = `×1`, `qtl`/`quintal` = `×0.1`, `kg`/`kgs` = `×0.001`, `g`/`gm` = `×0.000001`, `lakh kg` = `×100`.
- **Electricity → `MWh`:** `MWh` = `×1`, `kWh`/`unit`/`units` = `×0.001`, `GWh` = `×1000`, `GJ` = `÷3.6`.
- **Volume → `t`:**
  - `L`/`ltr`/`ltrs`/`litres` = `(value / 1000) × density_t_per_1000l` (Furnace Oil `0.9500`, Diesel `0.8400`).
  - `kL` = `value × density_t_per_1000l`.
  - `m3`/`Nm3`/`SCM`/`cbm` = `value × density_t_per_m3` (Natural Gas `0.00072`).

### 5.4 Emissions, Mass Balance & Thermodynamic Bounds (`cbam_physics.py`)
1. **Fuel combustion:**
   $$\text{Energy (GJ)} = \text{mass (t)} \times \text{NCV (GJ/t)}$$
   $$\text{CO}_2\text{ (t)} = \text{Energy (GJ)} \times \text{EF (tCO}_2\text{/GJ)} \times \text{Oxidation Factor}$$
2. **Process materials (limestone calcination, graphite electrodes):**
   $$\text{CO}_2\text{ (t)} = \text{mass (t)} \times \text{Process EF (tCO}_2\text{/t)}$$
3. **Electricity + Hard PPA Guardrail:**
   - If `is_ppa_qualified=True` **AND** linked `evidence_sha256` exists (and `doc_type == "PPA_CONTRACT"` at API layer): `0.000000 tCO₂/MWh`.
   - If `is_ppa_qualified=True` **without** `evidence_sha256`: physics engine **forces fallback** `CEA_GRID_EF_FALLBACK_TCO2_PER_MWH = Decimal("0.716000")`.
4. **Tier-2 Precursor Evaluation & 2026 Stock Transition Rules:**
   - Has verified actual (`actual_direct_see` + `evidence_sha256` or `VERIFIED_ACTUAL`) → uses supplier actual (`used_default_fallback = False`, penalty `€0`).
   - `reporting_year == 2026` AND `stock_type == "PRE_2026_SELF_PRODUCED"` with historical `actual_direct_see` → allowed as **`SELF_PROXY_2026`** (`used_default_fallback = False`).
   - `reporting_year == 2026` AND `stock_type == "PRE_2026_PURCHASED"` AND `pre_2026_transition_verified=True` → uses base default **without** +10% mark-up (`used_default_fallback = True`, penalty `€0`).
   - Otherwise → forced marked-up default `base_default_in_scope × (1 + default_markup_pct)`, with statutory mark-up surcharge penalty:
     $$\text{Penalty (€)} = Q_{\text{precursor}} \times (\text{applied\_see} - \text{base\_default\_in\_scope}) \times P_{\text{ETS}}$$
   - *(In 2027+, pre-2026 stock loses the transition exemption.)*
5. **Complex Good Specific Embedded Emissions (SEE):**
   $$\text{Actual Direct SEE} = \frac{\text{Own Direct CO}_2 + \sum (Q_i \times \text{SEE}_{\text{direct},i})}{\text{Net Output (t)}}$$
   $$\text{In-Scope Actual SEE} = \begin{cases} \text{Direct SEE} + \text{Indirect SEE} & \text{if } \text{indirect\_in\_scope} = \text{True (Annex I: Cement, Fertilizer)} \\ \text{Direct SEE} & \text{if } \text{indirect\_in\_scope} = \text{False (Annex II: Steel, Aluminum)} \end{cases}$$
6. **Mass Balance Check (±3.0% metallurgical tolerance + yield cap):**
   - If `metallic_input <= 0` → `ERR_MASS_BALANCE_VIOLATION` (`100%` error).
   - If `net_output > metallic_input × 1.005` → `ERR_MASS_BALANCE_VIOLATION` (physically impossible yield).
   - `error_pct = ((net_output + saleable_scrap + process_loss - metallic_input) / metallic_input) × 100`. Fails if `|error_pct| > 3.0000%`.
7. **Thermodynamic Bounds Check:**
   - Verifies `thermodynamic_min_see ≤ actual_direct_see ≤ thermodynamic_max_see` for `(CN, route)`. Out-of-range appends `ERR_THERMODYNAMIC_BOUND`.

### 5.5 SEFA Adjustment, Liability & De Minimis (`cbam_finance.py`)
$$\text{SEFA} = \text{CBAM Benchmark} \times \text{CBAM Factor}$$
$$\text{Marked-Up Default SEE} = \text{Base Default In-Scope} \times (1 + \text{Markup \%})$$
$$\text{Chargeable Actual SEE} = \max(0,\; \text{In-Scope Actual SEE} - \text{SEFA})$$
$$\text{Chargeable Default SEE} = \max(0,\; \text{Marked-Up Default SEE} - \text{SEFA})$$
$$\text{Actual Liability (€)} = \max(0,\; \text{Chargeable Actual SEE} \times \text{Tonnes} \times P_{\text{ETS}} - \text{India Carbon Price Paid})$$
$$\text{Default Liability (€)} = \text{Chargeable Default SEE} \times \text{Tonnes} \times P_{\text{ETS}}$$
$$\text{Savings (€)} = \text{Default Liability} - \text{Actual Liability}$$
- **50-tonne *de minimis* rule (`allocate_buyer_liability`):** If `cumulative_annual_tonnes <= 50` (e.g. Austria `32 t`), `de_minimis_exempt = True` and chargeable/actual/default/savings EUR all become **`€0.00`**. `50.01 t` and above are liable.

### 5.6 Anomaly Detection Matrix (`anomaly_detector.py`)
| Code | Severity | Trigger Condition | Citation |
|---|---|---|---|
| `CALC_ERROR` | `BLOCKER` | Any `CALC_ERROR` prefix in `physics.errors` | IR (EU) 2025/2620 Annex III |
| `ERR_MASS_BALANCE_VIOLATION` | `BLOCKER` | `mass_balance_valid == False` | EC Guidance §6.2 & IR (EU) 2025/2620 |
| `ERR_THERMODYNAMIC_BOUND` | `BLOCKER` | `thermodynamic_bound_valid == False` | IR (EU) 2025/2620 Annex III |
| `FLAG_MISSING_EVIDENCE_HASH` | `BLOCKER` | Activity missing `evidence_sha256` | IR (EU) 2025/2620 Art. 8 |
| `FLAG_MISSING_UNLOCODE_OR_GPS` | `WARNING` | Installation missing `un_locode`, `latitude`, or `longitude` | EC Template V1.0 (`A_InstData`) |
| `FLAG_MISSING_NCV_LAB_CERT` | `WARNING` | Solid fuel (`INDIAN_STEAM_COAL`, `IMPORTED_COKING_COAL`, `PET_COKE`) without `ncv_cert_sha256` *(elevated wording when `>100 t`)* | IR (EU) 2025/2620 Annex III §B.3 |
| `FLAG_INVALID_PPA` | `WARNING` | Zero-EF PPA claimed without linked evidence hash, or failed PPA criteria (CEA `0.716` forced) | IR (EU) 2025/2620 Annex IV §D.2.4 |
| `FLAG_MISSING_PRECURSOR_ACTUALS` | `WARNING` | Precursor with `used_default_fallback == True` | IR (EU) 2025/2620 Annex III |
| `FLAG_QOQ_SWING` | `WARNING` | `|actual_direct_see - prior_qtr_see| / prior_qtr_see × 100 > 15.00%` | IR (EU) 2025/2620 Art. 8 |
| `INFO_ANNEX_II_INDIRECT_EXCLUDED` / `INFO_INDIRECT_IN_SCOPE` | `INFO` | Documents Annex II exclusion vs. Annex I inclusion | Reg (EU) 2023/956 Annex II / Art. 7(2) |
| `INFO_DE_MINIMIS_EXEMPTION` | `INFO` | Flags buyers `≤50 t` cumulative annual mass | Simplification Package Art. 2a |

### 5.7 Cryptographic Integrity, Sign-Off Gate & Outreach Scheduling
- **Immutable Storage (`storage.py`):** Every `put_bytes` computes `SHA-256`; overwriting an existing key with different bytes raises `ValueError("Immutability violation...")`. Live check endpoint re-reads bytes and compares digests.
- **Sign-Off Gate (`dashboard.py`):** Rejects with **HTTP 409** if any `OPEN` `BLOCKER` (incl. `CALC_ERROR`) exists, or if `OPEN` `WARNING` flags exist and `override_warnings == False`. On approval, seals run with:
  `SHA-256(run_code|period|cn_code|route|SEE|EUR|BY|AT|sorted(activity_hashes)|sorted(precursor_hashes))`.
  Any edit or uploaded proof clears `signoff_sha256` and returns status to `AUDIT_REVIEW`.
- **IST Outreach Window (`scheduler/tasks.py` & `celery_app.py`):** `Asia/Kolkata` timezone; **Mon–Sat, `09:30–19:30` IST** (Sunday excluded; Celery Beat fires at `10:00` and `15:30` IST, `day_of_week="1-6"`). Returns `DEFERRED_OUTSIDE_IST_BUSINESS_HOURS` unless explicitly overridden.
- **WhatsApp 24-Hour Policy (`adapters/whatsapp.py`):** Queries latest `INBOUND` `WHATSAPP` row in `communication_logs`. If `< 24 h` ago → sends freeform **`SESSION`** message; else → sends pre-approved Meta **`TEMPLATE`** (`cbam_tier2_precursor_request_v1`).

---

## 6. Where LLMs & RAG Are Used (Honest Disclosure)

| Capability | Module | Algorithm / Model | Default Mode (Offline) | Live Mode (`.env`) | Used for Math? |
|---|---|---|---|---|---|
| **Document Embeddings** | `llm_provider.py` (`DeterministicLocalEmbeddingProvider`) | 128-dim signed feature-hashing vector over lowercase unigrams + bigrams (stop-word filtered; domain keywords weighted `1.5×`; L2-normalized) | Active default (100% deterministic, zero API key) | Same interface (`EmbeddingProvider` ABC) — swappable | **No** |
| **Vector Retrieval** | `rag_regulator.py` | On PostgreSQL: native **`pgvector` `cosine_distance`** (`VECTOR(128)`). On SQLite: exact Python cosine similarity `+ 0.08 × lexical keyword overlap boost` (with query synonyms: `taxed`→`excluded included scope`, `exempt`→`exemption de minimis`, `solar`→`ppa renewable`) | SQLite cosine + synonym overlap | PostgreSQL 16 `pgvector` `<=>` cosine distance | **No** |
| **Citation Synthesis LLM** | `llm_provider.py` (`LLMProvider` ABC) | `OpenAILLMProvider` calls `POST https://api.openai.com/v1/chat/completions` (`gpt-4o-mini`, `temperature=0`, strict citation-only system prompt forbidding numeric emission factor invention) | `DeterministicMockLLMProvider` (grounded concatenation of top-3 retrieved excerpts) | OpenAI `gpt-4o-mini` when `LLM_PROVIDER=openai` & `OPENAI_API_KEY` set (graceful fallback on error) | **No** |
| **OCR / Vision Parser** | `parser_base.py` (`LlamaParseVisionParser`) | Swappable `DocumentParserProvider` ABC for scanned/handwritten bills | `DeterministicLocalParser` (`openpyxl`, `csv`, `pypdf` regex) | **Disclosed stub:** live LlamaParse HTTP upload polling is not yet implemented; currently delegates to `DeterministicLocalParser` | **No** |
| **Agent Routing** | `graph/supervisor.py` | LangGraph `StateGraph` (Supervisor + 3 Sub-Graphs) | Deterministic rule routing | Same (zero LLM decisioning on gates or math) | **No** |

---

## 7. Database Schema (13 Tables — SQLAlchemy 2.0 + Alembic)

Migrations: `20261220_0001_initial.py` (all 13 tables + `CREATE EXTENSION IF NOT EXISTS vector` on Postgres) → `20261220_0002_signoff_hash.py` (adds `signoff_sha256` to `compliance_runs`). `PortableVector(128)` renders as `pgvector.sqlalchemy.Vector(128)` on PostgreSQL and JSON `Text` on SQLite.

| Table | Purpose | Key Columns |
|---|---|---|
| `cbam_regulatory_tables` | Versioned numeric single source of truth | `cn_code`, `country_code`, `reporting_year`, `sector`, `production_route`, `indirect_in_scope`, `eligible_precursor_cns`, `base_default_direct_see`, `base_default_indirect_see`, `default_markup_pct`, `cbam_benchmark_sefa`, `cbam_factor`, `thermodynamic_min_see`, `thermodynamic_max_see`, `version_tag` |
| `eu_ets_prices` | EU ETS auction closing prices | `period_key` (unique), `reporting_year`, `cadence` (`QUARTERLY`/`WEEKLY`), `price_eur_per_tco2`, `effective_from`, `effective_to` |
| `emission_factor_tables` | India CEA grid & IPCC fuel/process factors | `factor_code` (unique), `category`, `default_ncv_gj_per_tonne`, `ef_tco2_per_gj`, `ef_tco2_per_mwh`, `process_ef_tco2_per_tonne`, `oxidation_factor`, `density_t_per_1000l`, `requires_ncv_lab_cert` |
| `regulatory_chunks` | Embedded EC guidance excerpts for RAG | `chunk_id` (unique), `citation`, `topic`, `sector`, `source_file`, `content`, `embedding` (`PortableVector(128)`) |
| `installations` | Indian manufacturing plants | `installation_code`, `name`, `operator_legal_name`, `country_code`, `un_locode`, `city`, `state`, `latitude`, `longitude`, contacts |
| `compliance_runs` | Quarterly production run & computed totals | `run_code`, `installation_id`, `reporting_year`, `reporting_period`, `cn_code`, `production_route`, `status`, mass balance cols, direct/indirect/precursor `tCO2` & `SEE`, `sefa_deduction`, chargeable SEE, `ets_price_eur`, EUR liabilities/savings/penalties, `verifier_signoff_by`, `signoff_sha256`, `graph_state_json` |
| `evidence_documents` | Immutable vault metadata & hashes | `installation_id`, `run_id`, `doc_type`, `filename`, `storage_key`, `storage_bucket`, `sha256_hash`, `byte_size`, `metadata_json` |
| `activity_inputs` | Normalized SI energy/material rows | `run_id`, `evidence_doc_id`, `ncv_cert_doc_id`, `input_category`, `material_code`, `raw_header`, `raw_value`, `raw_unit`, `normalized_quantity`, `normalized_unit`, `ncv_gj_per_tonne`, `energy_gj`, `emission_factor`, `oxidation_factor`, `computed_tco2`, `is_ppa_qualified`, `evidence_sha256`, `ncv_cert_sha256` |
| `precursor_bom_items` | Tier-2 upstream supplier BOM | `run_id`, `precursor_cn_code`, `supplier_name`, `supplier_un_locode`, `stock_type`, `quantity_tonnes`, `actual_direct_see`, `applied_see`, `used_default_fallback`, `fallback_penalty_eur`, `chase_status`, `reminder_count`, `evidence_sha256` |
| `eu_buyers` | EU importer directory | `buyer_code`, `name`, `eori_number` (unique), `country_code`, `contact_email` |
| `buyer_shipments` | Per-buyer isolated export allocations | `run_id`, `buyer_id`, `shipping_bill_no`, `shipment_date`, `itc_hs_code`, `cn_code`, `quantity_tonnes`, `cumulative_annual_tonnes`, `de_minimis_exempt`, allocated `tCO2`/EUR/savings |
| `anomaly_flags` | Pre-verifier blockers, warnings & notes | `run_id`, `code`, `severity`, `title`, `description`, `regulatory_citation`, `status`, `resolution_note`, `resolved_by`, `resolved_at` |
| `communication_logs` | WhatsApp & Email audit trail | `run_id`, `precursor_item_id`, `channel`, `direction`, `recipient`, `template_name`, `message_body`, `provider_message_id`, `status` |

---

## 8. API Surface (19 Endpoints Total)

### Main App (`backend/app/main.py`)
| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check (`zero_llm_math: true`) |
| `GET` | `/webhooks/whatsapp` | Meta Cloud API webhook verification challenge |
| `POST` | `/webhooks/whatsapp` | Logs inbound supplier WhatsApp replies (opens 24h session window) |

### Dashboard Router (`backend/app/routers/dashboard.py`, prefix `/api`)
| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/overview` | Global KPIs + all run summaries |
| `GET` | `/api/runs` | List compliance runs |
| `GET` | `/api/runs/{run_id}` | Full run detail (installation, regulatory, mass balance, emissions, activities, precursors, shipments, anomalies, docs, comms, LangGraph trace) |
| `POST` | `/api/runs/{run_id}/recalculate` | Re-run physics, finance, anomalies, allocations, and supervisor trace |
| `POST` | `/api/runs/{run_id}/simulate` | What-If scenario endpoint (2026–2028 phase-in, DRI actuals, PPA %, ETS price, India carbon tax) |
| `POST` | `/api/runs/{run_id}/signoff` | HITL approval gate (`409` on blockers/unacknowledged warnings) + creates `signoff_sha256` |
| `POST` | `/api/runs/{run_id}/upload` | Multipart file upload → SHA-256 vault → parse → link → recalculate |
| `POST` | `/api/runs/{run_id}/activities` | Add manual fuel/power/material bill entry (+ optional receipt) → recalculate |
| `PATCH` | `/api/activities/{activity_id}` | Edit activity input (enforces PPA contract gate) → clears sign-off → recalculate |
| `POST` | `/api/anomalies/{anomaly_id}/resolve` | Mark anomaly `RESOLVED` / `OVERRIDDEN` with reviewer & note |
| `POST` | `/api/precursors/{item_id}/chase` | Dispatch IST-gated WhatsApp/Email reminder |
| `POST` | `/api/precursors/submit-actuals` | Record Tier-2 verified SEE + SHA-256 attestation → recalculate |
| `GET` | `/api/regulatory/tables` | Versioned CBAM defaults/SEFA, EU ETS prices, CEA/IPCC factors |
| `POST` | `/api/regulatory/query` | Citation-only RAG Q&A + numeric guardrail disclaimer |
| `GET` | `/api/evidence/{doc_id}/verify` | Re-reads raw vault bytes and verifies SHA-256 digest live |
| `GET` | `/api/shipments/{shipment_id}/download/{artifact_type}` | Fresh on-the-fly download for `excel` (`BUYER_SAFE`), `pdf` (`BUYER_SAFE`), or `zip` (`ISO_14065_VERIFIER_NDA_ONLY`) |

---

## 9. Seeded Reference Numbers (Single Numeric Source of Truth)

### Annual Phase-In Parameters (2026–2028)
| Year | CBAM Factor | Free Allocation Phase-Out | Default Mark-Up | ETS Price Cadence | Regulation Ref |
|---|---|---|---|---|---|
| `2026` | `0.975` | `2.5%` | `+10%` | Quarterly | IR (EU) 2025/2620 & 2025/2621 |
| `2027` | `0.950` | `5.0%` | `+20%` | Weekly | IR (EU) 2025/2620 & 2025/2621 |
| `2028` | `0.900` | `10.0%` | `+30%` | Weekly | IR (EU) 2025/2620 & 2026/1740 |

### EU ETS Reference Prices (`eu_ets_prices.json`)
- **2026 Quarterly:** `Q1 = €71.50`, `Q2 = €73.20`, `Q3 = €74.10`, **`Q4 = €75.00/tCO₂`**.
- **2027 Weekly samples:** `W01 = €76.25` through `W08 = €81.40/tCO₂`.

### 2026 India Product Rows (`cbam_regulatory_2026_india.json`, repeated for 2027 & 2028 — 42 rows total)
| CN Code | Route | Indirect In-Scope | Base Default Direct (`tCO₂/t`) | SEFA Benchmark (`tCO₂/t`) | Thermo Min–Max (`tCO₂/t`) |
|---|---|---|---|---|---|
| `72011000` (Pig Iron) | `BF-BOF` | `False` | `2.53` | `1.328` | `1.15 – 3.80` |
| `72031000` (DRI / Sponge Iron) | `DRI-COAL` | `False` | `4.20` | `1.180` | `0.85 – 5.20` |
| `72071100` (Billets) | `DRI-EAF` | `False` | `3.95` | `1.210` | `0.35 – 5.50` |
| `72081000` (HRC Coils) | `BF-BOF` / `DRI-EAF` / `EAF` | `False` | `4.28` | `1.370` / `1.220` / `0.420` | `1.10–5.80` / `0.85–5.80` / `0.25–4.80` |
| `72131000` (Wire Rods) | `DRI-EAF` | `False` | `4.15` | `1.290` | `0.40 – 5.50` |
| `73181500` (Fasteners) | `DOWNSTREAM_FORMING` | `False` | `4.62` | `1.450` | `0.50 – 6.20` |
| `76011000` (Unwrought Al) | `PRIMARY` | `False` | `2.15` | `1.514` | `0.15 – 4.00` |
| `76042100` (Al Profiles) | `PRIMARY` / `SECONDARY_RECYCLED` | `False` | `2.68` | `1.650` / `0.310` | `0.20–4.50` / `0.08–2.50` |
| `76061200` (Al Sheets) | `PRIMARY` | `False` | `2.74` | `1.690` | `0.15 – 4.50` |
| `25232900` (Cement ref) | `DRY_KILN` | **`True`** | `0.78` | `0.693` | `0.40 – 1.30` |
| `31021010` (Fertilizer ref) | `NATURAL_GAS_SMR` | **`True`** | `1.95` | `1.520` | `0.70 – 3.50` |

### India CEA & IPCC Factors (`india_cea_ipcc_factors.json`)
| Code | Default NCV (`GJ/t`) | EF | Oxidation | Density (`t/1000L`) | NCV Cert Required |
|---|---|---|---|---|---|
| `IN_CEA_GRID_EF` | — | `0.7160 tCO₂/MWh` | `1.00` | — | No |
| `CAPTIVE_SOLAR_PPA` | — | `0.0000 tCO₂/MWh` | `1.00` | — | No (PPA PDF req) |
| `INDIAN_STEAM_COAL` | `18.90` | `0.0961 tCO₂/GJ` | `0.980` | — | **Yes** |
| `IMPORTED_COKING_COAL` | `28.20` | `0.0946 tCO₂/GJ` | `0.980` | — | **Yes** |
| `PET_COKE` | `32.50` | `0.0975 tCO₂/GJ` | `0.990` | — | **Yes** |
| `NATURAL_GAS` | `48.00` | `0.0561 tCO₂/GJ` | `0.995` | — (`0.00072 t/m³`) | No |
| `FURNACE_OIL` | `40.40` | `0.0774 tCO₂/GJ` | `0.990` | `0.9500` | No |
| `DIESEL` | `43.00` | `0.0741 tCO₂/GJ` | `0.990` | `0.8400` | No |
| `LIMESTONE_FLUX` | `0.00` | `0.4180 tCO₂/t` | `1.000` | — | No |
| `GRAPHITE_ELECTRODES` | `0.00` | `3.6274 tCO₂/t` | `1.000` | — | No |

---

## 10. Swappable Provider Interfaces (ABCs)

| Adapter | ABC Class | Offline / Dev Default | Production Implementation |
|---|---|---|---|
| Storage | `StorageProvider` (`storage.py`) | `LocalFilesystemStorageProvider` (`data/.vault/`) | `MinIOStorageProvider` (MinIO / S3) |
| Parsing | `DocumentParserProvider` (`parser_base.py`) | `DeterministicLocalParser` (`openpyxl`/`csv`/`pypdf`) | `LlamaParseVisionParser` *(HTTP upload stub)* |
| Embeddings | `EmbeddingProvider` (`llm_provider.py`) | `DeterministicLocalEmbeddingProvider` (128-dim) | Swappable via ABC |
| LLM Synthesis | `LLMProvider` (`llm_provider.py`) | `DeterministicMockLLMProvider` | `OpenAILLMProvider` (`gpt-4o-mini`, `temp=0`) |
| WhatsApp | `WhatsAppProvider` (`whatsapp.py`) | `MockWhatsAppProvider` | `MetaCloudWhatsAppProvider` (Graph API v21.0) |
| Email | `EmailProvider` (`email.py`) | `MockEmailProvider` | `ResendEmailProvider` / `SMTPEmailProvider` |

---

## 11. Complete Tech Stack

### Backend & Orchestration (`pyproject.toml`, Python ≥ 3.11; tested on Python 3.12)
- **API:** `fastapi>=0.115.0`, `uvicorn[standard]>=0.32.0`, `python-multipart>=0.0.17`, `httpx>=0.27.2`
- **Config & Validation:** `pydantic>=2.9.0`, `pydantic-settings>=2.6.0`
- **Database & Migrations:** `sqlalchemy[asyncio]>=2.0.35`, `alembic>=1.14.0`, `pgvector>=0.3.6`, `asyncpg>=0.30.0`, `psycopg[binary]>=3.2.0`, `aiosqlite>=0.20.0`
- **Async Queue & Scheduler:** `celery[redis]>=5.4.0`, `redis>=5.2.0`
- **Object Storage:** `minio>=7.2.9`, `boto3>=1.35.0`
- **Multi-Agent Graph:** `langgraph>=0.2.50`, `langchain-core>=0.3.15`
- **Document Processing & Generation:** `openpyxl>=3.1.5`, `reportlab>=4.2.5`, `pypdf>=5.1.0`
- **Testing & Lint:** `pytest>=8.3.0`, `pytest-asyncio>=0.24.0`, `ruff>=0.7.0`

### Frontend (`frontend/package.json`)
- **UI & Build:** `react@^18.3.1`, `react-dom@^18.3.1`, `typescript@^5.7.2`, `vite@^6.0.7`, `@vitejs/plugin-react@^4.3.4`
- **Styling & Icons:** `tailwindcss@^4.0.0`, `@tailwindcss/vite@^4.0.0`, `class-variance-authority@^0.7.1`, `clsx@^2.1.1`, `tailwind-merge@^2.6.0`, `lucide-react@^0.469.0`
- **Visualizations:** Hand-crafted pure SVG charts (Emissions Bridge waterfall, CO₂ mix donut, stacked mass-balance & buyer-split bars) — zero third-party charting bloat.

### Infrastructure (`docker-compose.yml`)
- **`pgvector/pgvector:pg16`** (port `5432`)
- **`redis:7`** (port `6379`)
- **`minio/minio:latest`** (ports `9000` API / `9001` console)
- Optional `--profile app` services: `backend`, `celery-worker`, `celery-beat` (built from `backend/Dockerfile`).

---

## 12. Verification Status & Honest Production Gaps

- **Automated Test Suite:** **44 passing tests** across 7 suites (`pytest -q`):
  - `test_data_bootstrap.py` (idempotent bootstrap, 2026–2028 rows, synthetic file generation)
  - `test_unit_normalizer.py` (3-tier headers, Indian lakh/date parsing, SI conversions, ITC-HS→CN)
  - `test_cbam_physics.py` (Annex I/II scoping, unverified PPA `0.716` fallback, verified PPA, `SELF_PROXY_2026` vs. purchased stock, 2027 expiration, thermodynamic & mass-balance failures)
  - `test_cbam_finance.py` (2026/2027/2028 SEFA & mark-ups, zero floor, precursor penalty isolation, India carbon price deduction, cement indirect scope, `32 t / 50 t / 50.01 t / 650 t` de minimis boundary)
  - `test_anomaly_and_precursors.py` (QoQ swing `>15%` vs `<=15%`, `>100 t` coal missing NCV cert, missing UN/LOCODE/GPS, `CALC_ERROR`, WhatsApp 24h switching, IST Mon–Sat 09:30–19:30 gate)
  - `test_ec_excel_and_isolation.py` (live Excel formula strings, strict buyer isolation, NDA ZIP exclusion of shipping bills & SHA-256 verification, blocked sign-off on `CALC_ERROR` + `signoff_sha256`)
  - `test_workflow_e2e.py` (health, overview, live SHA-256 re-hash, RAG distinct topics, simulator API, download classification headers, activity edit PPA rejection, WhatsApp webhook, precursor chase, real PDF upload + manual diesel `1000 Ltrs → 0.84 t` entry)
- **Production Readiness Notes:**
  1. Local Mac environment runs on **SQLite + local vault fallback** (no Docker installed here); full PostgreSQL 16 + `pgvector` + Redis + MinIO activates via `docker compose` + `.env`.
  2. `LlamaParseVisionParser` cloud OCR polling is a disclosed stub (digital PDFs/Excels/CSVs parse locally via `pypdf`/`openpyxl`/`csv`).
  3. Statutory verification still legally requires an external **ISO 14065 accredited EU verifier** — this platform produces the tamper-proof, calculation-verified audit pack to make verification fast and reliable.
