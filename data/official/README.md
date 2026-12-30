# Official EU CBAM Reference Files Directory

Drop live, official European Commission CBAM reference artifacts here to supersede the built-in `/data/seed/` fallbacks without modifying application code.

## Supported Official Files

1. **`ec_cbam_template_v1.xlsx`**
   - Official EC *CBAM Operator's Emissions Report Template V1.0* (with tabs `A_InstData`, `B_EmInst`, `C_Emissions&Energy`, `D_Processes`, `I_Processes&Products`, `Summary_Communication`).
   - When present, `backend/app/adapters/ec_excel_exporter.py` populates this workbook directly while preserving all official EC Excel formulas.
   - When absent, the exporter programmatically builds a schema-identical workbook with live Excel formulas.

2. **`cbam_regulatory_2026_official.json`** (optional override)
   - Official parsed benchmarks, default values, mark-up schedules, and CBAM factor tables (IR (EU) 2025/2620, 2025/2621, 2026/1740).

3. **`guidance_pdfs/*.pdf`**
   - Drop official EC CBAM Guidance PDFs (e.g., *Guidance document on CBAM implementation for installation operators outside the EU*) inside `/data/official/guidance_pdfs/`.
   - Run `python scripts/bootstrap_regulatory_data.py --ingest-official-pdfs` to chunk and embed them into `regulatory_chunks` (`pgvector`) for citation-backed RAG responses.
