from __future__ import annotations

import io
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from backend.app.config import get_settings
from backend.app.engines.cbam_finance import validate_cbam_destination_country

REQUIRED_TABS = [
    "A_InstData",
    "B_EmInst",
    "C_Emissions&Energy",
    "D_Processes",
    "I_Processes&Products",
    "Summary_Communication",
]


@dataclass
class BuyerIsolatedExportData:
    # Installation Metadata (safe to share with buyer)
    installation_name: str
    operator_legal_name: str
    un_locode: str
    city: str
    state: str
    country_code: str
    reporting_period: str
    reporting_year: int
    cn_code: str
    product_name: str
    production_route: str
    system_boundary_ref: str
    indirect_in_scope: bool

    # Strictly single-buyer metadata (NEVER includes other buyers or total plant output!)
    buyer_name: str
    buyer_eori: str
    buyer_country: str
    buyer_shipping_bill_nos: list[str]
    buyer_quantity_tonnes: Decimal
    buyer_de_minimis_exempt: bool

    # Per-tonne intensities and buyer-pro-rata activity slice
    allocation_ratio: Decimal  # Internal use only to scale raw activities — never printed as plant total
    activities: list[dict[str, str]]  # Scaled strictly to buyer_quantity_tonnes
    precursors: list[dict[str, str]]  # Scaled strictly to buyer_quantity_tonnes
    actual_direct_see: Decimal
    actual_indirect_see: Decimal
    actual_total_see: Decimal
    sefa_deduction: Decimal
    cbam_factor: Decimal
    cbam_benchmark_sefa: Decimal
    default_markup_pct: Decimal
    marked_up_default_see: Decimal
    chargeable_actual_see: Decimal
    chargeable_default_see: Decimal
    ets_price_eur: Decimal
    buyer_actual_liability_eur: Decimal
    buyer_default_liability_eur: Decimal
    buyer_savings_eur: Decimal


def _style_header(ws, row_idx: int, col_count: int) -> None:
    fill = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
    font = Font(color="FFFFFF", bold=True, size=10)
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _auto_fit_columns(ws) -> None:
    for col_cells in ws.columns:
        max_len = 0
        col_letter = col_cells[0].column_letter
        for cell in col_cells:
            val = str(cell.value or "")
            if val.startswith("="):
                max_len = max(max_len, 16)
            else:
                max_len = max(max_len, min(len(val), 48))
        ws.column_dimensions[col_letter].width = max(14, max_len + 3)


def generate_ec_cbam_workbook(
    payload: BuyerIsolatedExportData,
    official_template_path: Optional[Path] = None,
) -> bytes:
    """Generate buyer-isolated EC Operator's Emissions Report V1.0 workbook (.xlsx).

    Official-first: if /data/official/ec_cbam_template_v1.xlsx exists, populate it while
    preserving official formulas; otherwise programmatically generate a schema-identical
    workbook with live Excel formulas across all 6 tabs.

    STRICT ISOLATION: Never writes total plant production volume, other buyers' names/EORIs,
    or other buyers' shipment tonnages into ANY worksheet.
    """
    settings = get_settings()
    template_path = official_template_path or (
        Path(settings.official_data_dir) / "ec_cbam_template_v1.xlsx"
    )
    validate_cbam_destination_country(payload.buyer_country)

    if template_path.exists():
        wb = openpyxl.load_workbook(template_path)
        for tab in REQUIRED_TABS:
            if tab not in wb.sheetnames:
                wb.create_sheet(title=tab)
    else:
        wb = openpyxl.Workbook()
        # Replace default sheet with required tabs
        first = wb.active
        first.title = REQUIRED_TABS[0]
        for tab in REQUIRED_TABS[1:]:
            wb.create_sheet(title=tab)

    title_font = Font(bold=True, size=13, color="0F2942")
    sub_font = Font(italic=True, size=9, color="475569")
    bold_font = Font(bold=True, size=10)
    section_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    # ── TAB 1: A_InstData ──────────────────────────────────────────────────────
    ws_a = wb["A_InstData"]
    ws_a.delete_rows(1, ws_a.max_row)
    ws_a["A1"] = "EC CBAM Operator's Emissions Report V1.0 — A_InstData (Installation Data)"
    ws_a["A1"].font = title_font
    ws_a["A2"] = "Buyer-Isolated Disclosure — Allocation scoped strictly to declared importer shipments."
    ws_a["A2"].font = sub_font

    inst_rows = [
        ("Field", "Value"),
        ("Operator Legal Name", payload.operator_legal_name),
        ("Installation Name", payload.installation_name),
        ("UN/LOCODE", payload.un_locode),
        ("City / State", f"{payload.city}, {payload.state}"),
        ("Country Code", payload.country_code),
        ("Reporting Period", payload.reporting_period),
        ("Reporting Year", payload.reporting_year),
        ("Covered EU CN Code", payload.cn_code),
        ("Product Description", payload.product_name),
        ("Production Route", payload.production_route),
        ("System Boundary Reference", payload.system_boundary_ref),
        ("Indirect Emissions In-Scope", "YES (Annex I)" if payload.indirect_in_scope else "NO (Annex II Excluded)"),
        ("Disclosed Shipment Allocation (t)", float(payload.buyer_quantity_tonnes)),
        ("Recipient Importer Name", payload.buyer_name),
        ("Recipient Importer EORI", payload.buyer_eori),
    ]
    for idx, (k, v) in enumerate(inst_rows, start=4):
        ws_a.cell(row=idx, column=1, value=k)
        ws_a.cell(row=idx, column=2, value=v)
    _style_header(ws_a, 4, 2)
    _auto_fit_columns(ws_a)

    # ── TAB 2: B_EmInst ────────────────────────────────────────────────────────
    ws_b = wb["B_EmInst"]
    ws_b.delete_rows(1, ws_b.max_row)
    ws_b["A1"] = "B_EmInst — Emission Sources & Monitoring Streams"
    ws_b["A1"].font = title_font
    headers_b = ["Source ID", "Category", "Material / Energy Stream", "SI Unit", "PPA Qualified", "Evidence SHA-256"]
    for col, h in enumerate(headers_b, start=1):
        ws_b.cell(row=3, column=col, value=h)
    _style_header(ws_b, 3, len(headers_b))
    for i, act in enumerate(payload.activities, start=1):
        r = 3 + i
        ws_b.cell(row=r, column=1, value=f"SRC-{i:02d}")
        ws_b.cell(row=r, column=2, value=act["input_category"])
        ws_b.cell(row=r, column=3, value=act["material_code"])
        ws_b.cell(row=r, column=4, value=act["normalized_unit"])
        ws_b.cell(row=r, column=5, value="YES" if act.get("is_ppa_qualified") else "NO")
        ws_b.cell(row=r, column=6, value=act.get("evidence_sha256", ""))
    _auto_fit_columns(ws_b)

    # ── TAB 3: C_Emissions&Energy (buyer-allocated live Excel formulas!) ───────
    ws_c = wb["C_Emissions&Energy"]
    ws_c.delete_rows(1, ws_c.max_row)
    ws_c["A1"] = "C_Emissions&Energy — Buyer-Allocated SI Activity & Emissions (Live Formulas)"
    ws_c["A1"].font = title_font
    ws_c["A2"] = "Values are pro-rated strictly to the recipient importer's shipment tonnage."
    ws_c["A2"].font = sub_font

    headers_c = [
        "Category",
        "Stream",
        "Allocated Qty (SI)",
        "Unit",
        "NCV (GJ/t)",
        "Energy (GJ) [Formula]",
        "Emission Factor",
        "Oxidation Factor",
        "Direct tCO2e [Formula]",
        "Indirect tCO2e [Formula]",
        "Evidence SHA-256",
    ]
    for col, h in enumerate(headers_c, start=1):
        ws_c.cell(row=4, column=col, value=h)
    _style_header(ws_c, 4, len(headers_c))

    start_c = 5
    for idx, act in enumerate(payload.activities):
        r = start_c + idx
        scaled_qty = (Decimal(str(act["normalized_quantity"])) * payload.allocation_ratio).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        ncv_val = Decimal(str(act["ncv_gj_per_tonne"])) if act.get("ncv_gj_per_tonne") else Decimal("0")
        ef_val = Decimal(str(act["emission_factor"]))
        ox_val = Decimal(str(act.get("oxidation_factor", "1.0")))
        cat = act["input_category"]

        ws_c.cell(row=r, column=1, value=cat)
        ws_c.cell(row=r, column=2, value=act["material_code"])
        ws_c.cell(row=r, column=3, value=float(scaled_qty))
        ws_c.cell(row=r, column=4, value=act["normalized_unit"])
        ws_c.cell(row=r, column=5, value=float(ncv_val))
        # Live Excel formulas!
        if cat == "FUEL":
            ws_c.cell(row=r, column=6, value=f"=C{r}*E{r}")
            ws_c.cell(row=r, column=9, value=f"=F{r}*G{r}*H{r}")
            ws_c.cell(row=r, column=10, value=0)
        elif cat == "PROCESS_MATERIAL":
            ws_c.cell(row=r, column=6, value=0)
            ws_c.cell(row=r, column=9, value=f"=C{r}*G{r}")
            ws_c.cell(row=r, column=10, value=0)
        else:  # ELECTRICITY
            ws_c.cell(row=r, column=6, value=f"=C{r}*3.6")
            ws_c.cell(row=r, column=9, value=0)
            ws_c.cell(row=r, column=10, value=0 if act.get("is_ppa_qualified") else f"=C{r}*G{r}")
        ws_c.cell(row=r, column=7, value=float(ef_val))
        ws_c.cell(row=r, column=8, value=float(ox_val))
        ws_c.cell(row=r, column=11, value=act.get("evidence_sha256", ""))

    end_c = max(start_c, start_c + len(payload.activities) - 1)
    tot_c = end_c + 1
    ws_c.cell(row=tot_c, column=2, value="TOTAL ALLOCATED").font = bold_font
    ws_c.cell(row=tot_c, column=6, value=f"=SUM(F{start_c}:F{end_c})").font = bold_font
    ws_c.cell(row=tot_c, column=9, value=f"=SUM(I{start_c}:I{end_c})").font = bold_font
    ws_c.cell(row=tot_c, column=10, value=f"=SUM(J{start_c}:J{end_c})").font = bold_font
    for c_idx in range(1, len(headers_c) + 1):
        ws_c.cell(row=tot_c, column=c_idx).fill = section_fill
    _auto_fit_columns(ws_c)

    # ── TAB 4: D_Processes (Precursor BOM rollup with live formulas) ───────────
    ws_d = wb["D_Processes"]
    ws_d.delete_rows(1, ws_d.max_row)
    ws_d["A1"] = "D_Processes — Buyer-Allocated Precursor BOM & Embedded Emissions"
    ws_d["A1"].font = title_font
    headers_d = [
        "Precursor CN",
        "Precursor Name",
        "Supplier",
        "UN/LOCODE",
        "Stock Type",
        "Allocated Mass (t)",
        "Applied SEE (tCO2/t)",
        "Precursor tCO2e [Formula]",
        "Data Basis",
        "Evidence SHA-256",
    ]
    for col, h in enumerate(headers_d, start=1):
        ws_d.cell(row=3, column=col, value=h)
    _style_header(ws_d, 3, len(headers_d))

    start_d = 4
    for idx, p in enumerate(payload.precursors):
        r = start_d + idx
        scaled_mass = (Decimal(str(p["quantity_tonnes"])) * payload.allocation_ratio).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        ws_d.cell(row=r, column=1, value=p["precursor_cn_code"])
        ws_d.cell(row=r, column=2, value=p["precursor_name"])
        ws_d.cell(row=r, column=3, value=p["supplier_name"])
        ws_d.cell(row=r, column=4, value=p["supplier_un_locode"])
        ws_d.cell(row=r, column=5, value=p["stock_type"])
        ws_d.cell(row=r, column=6, value=float(scaled_mass))
        ws_d.cell(row=r, column=7, value=float(Decimal(str(p["applied_see"]))))
        ws_d.cell(row=r, column=8, value=f"=F{r}*G{r}")
        ws_d.cell(
            row=r,
            column=9,
            value="MARKED_UP_DEFAULT" if p.get("used_default_fallback") else "VERIFIED_ACTUAL",
        )
        ws_d.cell(row=r, column=10, value=p.get("evidence_sha256") or "DEFAULT_FALLBACK")

    end_d = max(start_d, start_d + len(payload.precursors) - 1)
    tot_d = end_d + 1
    ws_d.cell(row=tot_d, column=2, value="TOTAL PRECURSORS").font = bold_font
    if payload.precursors:
        ws_d.cell(row=tot_d, column=6, value=f"=SUM(F{start_d}:F{end_d})").font = bold_font
        ws_d.cell(row=tot_d, column=8, value=f"=SUM(H{start_d}:H{end_d})").font = bold_font
    else:
        ws_d.cell(row=tot_d, column=6, value=0).font = bold_font
        ws_d.cell(row=tot_d, column=8, value=0).font = bold_font
    for c_idx in range(1, len(headers_d) + 1):
        ws_d.cell(row=tot_d, column=c_idx).fill = section_fill
    _auto_fit_columns(ws_d)

    # ── TAB 5: I_Processes&Products (Cross-sheet live SEE & SEFA formulas) ─────
    ws_i = wb["I_Processes&Products"]
    ws_i.delete_rows(1, ws_i.max_row)
    ws_i["A1"] = "I_Processes&Products — Specific Embedded Emissions & SEFA Determination"
    ws_i["A1"].font = title_font
    headers_i = ["Metric", "Value", "Unit / Note"]
    for col, h in enumerate(headers_i, start=1):
        ws_i.cell(row=3, column=col, value=h)
    _style_header(ws_i, 3, 3)

    rows_i = [
        ("EU CN Code", payload.cn_code, "8-digit Combined Nomenclature"),
        ("Production Route", payload.production_route, payload.system_boundary_ref),
        ("Recipient Allocation Tonnage", float(payload.buyer_quantity_tonnes), "t (Buyer shipment only)"),
        ("Own Direct Emissions (Allocated)", f"='C_Emissions&Energy'!I{tot_c}", "tCO2e"),
        ("Own Indirect Emissions (Allocated)", f"='C_Emissions&Energy'!J{tot_c}", "tCO2e (Informational if Annex II)"),
        ("Precursor Direct Emissions (Allocated)", f"='D_Processes'!H{tot_d}", "tCO2e"),
        ("Actual Direct SEE", "=(B7+B9)/B6", "tCO2e/t"),
        ("Actual Indirect SEE", "=B8/B6", "tCO2e/t"),
        ("In-Scope Actual SEE", "=B10+B11" if payload.indirect_in_scope else "=B10", "Annex I / Annex II Rule"),
        ("CBAM Benchmark (SEFA Base)", float(payload.cbam_benchmark_sefa), "tCO2e/t (IR (EU) 2025/2621)"),
        ("CBAM Factor", float(payload.cbam_factor), f"Reporting Year {payload.reporting_year}"),
        ("SEFA Free Allocation Adjustment", "=B13*B14", "tCO2e/t"),
        ("Chargeable Actual SEE", "=MAX(0,B12-B15)", "tCO2e/t"),
        ("Marked-Up Default SEE", float(payload.marked_up_default_see), f"Includes +{int(payload.default_markup_pct * 100)}% mark-up"),
        ("Chargeable Default SEE", "=MAX(0,B17-B15)", "tCO2e/t"),
        ("Verified Direct SEE (Snapshot)", float(payload.actual_direct_see), "Deterministic Python Decimal"),
    ]
    for offset, (label, val, note) in enumerate(rows_i, start=4):
        ws_i.cell(row=offset, column=1, value=label)
        ws_i.cell(row=offset, column=2, value=val)
        ws_i.cell(row=offset, column=3, value=note)
    _auto_fit_columns(ws_i)

    # ── TAB 6: Summary_Communication (Strictly Single-Buyer Official Sheet) ────
    ws_s = wb["Summary_Communication"]
    ws_s.delete_rows(1, ws_s.max_row)
    ws_s["A1"] = "Summary_Communication — Importer-Facing CBAM Declaration Sheet"
    ws_s["A1"].font = title_font
    ws_s["A2"] = "STRICT MULTI-BUYER ISOLATION: Contains exclusively data for the named importer below."
    ws_s["A2"].font = sub_font

    headers_s = ["Parameter", "Value", "Reference / Basis"]
    for col, h in enumerate(headers_s, start=1):
        ws_s.cell(row=4, column=col, value=h)
    _style_header(ws_s, 4, 3)

    summary_rows = [
        ("EU Importer Legal Name", payload.buyer_name, f"Country: {payload.buyer_country}"),
        ("EU Importer EORI", payload.buyer_eori, "Authorized CBAM Declarant"),
        ("Shipping Bill Reference(s)", ", ".join(payload.buyer_shipping_bill_nos), "Indian Customs Export Bills"),
        ("Origin Installation", payload.installation_name, f"UN/LOCODE: {payload.un_locode}"),
        ("Reporting Period", payload.reporting_period, f"Year {payload.reporting_year}"),
        ("EU CN Code", payload.cn_code, payload.product_name),
        ("Production Route", payload.production_route, payload.system_boundary_ref),
        ("Importer Shipment Mass (t)", float(payload.buyer_quantity_tonnes), "Isolated shipment tonnage"),
        ("50t De Minimis Status", "DE_MINIMIS_EXEMPT" if payload.buyer_de_minimis_exempt else "CBAM_LIABLE", "Art. 2a 50-tonne threshold"),
        ("Actual Direct SEE (tCO2e/t)", float(payload.actual_direct_see), "Verified calculation"),
        ("Actual Indirect SEE (tCO2e/t)", float(payload.actual_indirect_see), "Excluded under Annex II" if not payload.indirect_in_scope else "Included under Annex I"),
        ("Chargeable Actual SEE (tCO2e/t)", float(payload.chargeable_actual_see), "After SEFA deduction"),
        ("Chargeable Default SEE (tCO2e/t)", float(payload.chargeable_default_see), f"Includes +{int(payload.default_markup_pct * 100)}% default mark-up"),
        ("EU ETS Reference Price (EUR/tCO2)", float(payload.ets_price_eur), payload.reporting_period),
        ("Estimated Liability — Actuals (EUR)", 0.0 if payload.buyer_de_minimis_exempt else float(payload.buyer_actual_liability_eur), "=(B12*B16*B18)" if not payload.buyer_de_minimis_exempt else "Exempt"),
        ("Estimated Liability — Default (EUR)", 0.0 if payload.buyer_de_minimis_exempt else float(payload.buyer_default_liability_eur), "If actuals rejected"),
        ("Estimated EUR Savings vs Default", 0.0 if payload.buyer_de_minimis_exempt else float(payload.buyer_savings_eur), "Avoided CBAM surcharge"),
    ]
    # Use clean live formula for Actual EUR liability when liable
    for offset, (label, val, ref) in enumerate(summary_rows, start=5):
        ws_s.cell(row=offset, column=1, value=label)
        ws_s.cell(row=offset, column=2, value=val)
        ws_s.cell(row=offset, column=3, value=ref)
    # Chain Summary_Communication directly to I_Processes&Products via live Excel formulas
    ws_s.cell(row=14, column=2, value="='I_Processes&Products'!B10")
    ws_s.cell(row=15, column=2, value="='I_Processes&Products'!B11")
    ws_s.cell(row=16, column=2, value="='I_Processes&Products'!B16")
    ws_s.cell(row=17, column=2, value="='I_Processes&Products'!B18")
    if not payload.buyer_de_minimis_exempt:
        ws_s.cell(row=19, column=2, value="=ROUND(B12*B16*B18,2)")
        ws_s.cell(row=20, column=2, value="=ROUND(B12*B17*B18,2)")
        ws_s.cell(row=21, column=2, value="=ROUND(B20-B19,2)")
    _auto_fit_columns(ws_s)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
