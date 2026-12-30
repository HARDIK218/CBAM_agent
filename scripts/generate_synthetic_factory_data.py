from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.config import get_settings


def _style_title_and_header(ws, header_row: int, col_count: int) -> None:
    ws.cell(row=1, column=1).font = Font(bold=True, size=12, color="0F2942")
    fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    hfont = Font(bold=True, color="FFFFFF", size=10)
    for c in range(1, col_count + 1):
        cell = ws.cell(row=header_row, column=c)
        cell.fill = fill
        cell.font = hfont


def generate_steel_production_xlsx(out_dir: Path) -> Path:
    """Messy Indian plant log exercising 3-tier header mapper, lakh commas, and DD/MM/YYYY."""
    path = out_dir / "pune_steel_mill_q4_2026_production.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Q4_2026_ShopLog"

    ws["A1"] = "BharatForge Specialty Steel Works — Chakan, Pune (Shop Floor Log)"
    ws["A2"] = "Installation UN/LOCODE:"
    ws["B2"] = "INPNQ"
    ws["A3"] = "EU CN Code:"
    ws["B3"] = "72081000"
    ws["A4"] = "Production Route:"
    ws["B4"] = "DRI-EAF"
    ws["A5"] = "Reporting Period:"
    ws["B5"] = "2026-Q4"

    # Deliberately messy Indian headers!
    headers = [
        "Prod Date",
        "Qty MT",
        "Net Wt (Kgs)",
        "Coal Cons.",
        "Furnace Oil Ltrs",
        "Grid Power KWH",
        "Limestone Flux",
        "Graphite Electrodes",
        "Saleable Scrap MT",
        "Process Loss MT",
        "Metallic Input MT",
        "NCV Cert Ref",
    ]
    for col, h in enumerate(headers, start=1):
        ws.cell(row=7, column=col, value=h)
    _style_title_and_header(ws, 7, len(headers))

    # 4 batches totaling 1,000 MT net output; 12 MT coal batch deliberately lacks NCV lab cert!
    rows = [
        # Uses Indian lakh comma formatting in Net Wt (Kgs) and Grid Power KWH, DD/MM/YYYY dates!
        ["15/10/2026", "250.00", "2,50,000.00", "10.00", "4,500", "1,55,000", "10.50", "0.70", "20.00", "8.75", "280.00", "SGS-2026-Q4-001"],
        ["05/11/2026", "250.00", "2,50,000.00", "9.00", "4,750", "1,55,000", "10.50", "0.70", "20.00", "8.75", "280.00", "SGS-2026-Q4-001"],
        ["22/11/2026", "250.00", "2,50,000.00", "9.00", "4,625", "1,55,000", "10.50", "0.70", "20.00", "8.75", "280.00", "SGS-2026-Q4-001"],
        ["12/12/2026", "250.00", "2,50,000.00", "12.00", "4,625", "1,55,000", "10.50", "0.70", "20.00", "8.75", "280.00", ""],
    ]
    for r_idx, row in enumerate(rows, start=8):
        for c_idx, val in enumerate(row, start=1):
            ws.cell(row=r_idx, column=c_idx, value=val)

    wb.save(path)
    return path


def generate_aluminum_production_xlsx(out_dir: Path) -> Path:
    """Clean secondary/recycled aluminum extrusion run (CN 76042100, 120t)."""
    path = out_dir / "pune_aluminum_q4_2026_production.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Alu_Extrusion_Q4"

    ws["A1"] = "Deccan Precision Aluminum Extrusions — Pune (Secondary Remelt)"
    ws["A2"] = "Installation UN/LOCODE:"
    ws["B2"] = "INPNQ"
    ws["A3"] = "EU CN Code:"
    ws["B3"] = "76042100"
    ws["A4"] = "Production Route:"
    ws["B4"] = "SECONDARY_RECYCLED"
    ws["A5"] = "Reporting Period:"
    ws["B5"] = "2026-Q4"

    headers = [
        "Production Date",
        "Qty MT",
        "Natural Gas (MT)",
        "Solar PPA MWh",
        "Grid Power KWH",
        "Saleable Scrap MT",
        "Process Loss MT",
        "Metallic Input MT",
    ]
    for col, h in enumerate(headers, start=1):
        ws.cell(row=7, column=col, value=h)
    _style_title_and_header(ws, 7, len(headers))

    rows = [
        ["18/10/2026", "40.00", "6.20", "32.00", "8,000", "1.40", "0.60", "42.00"],
        ["19/11/2026", "40.00", "6.10", "31.50", "7,500", "1.30", "0.70", "42.00"],
        ["10/12/2026", "40.00", "6.20", "32.50", "7,500", "1.30", "0.70", "42.00"],
    ]
    for r_idx, row in enumerate(rows, start=8):
        for c_idx, val in enumerate(row, start=1):
            ws.cell(row=r_idx, column=c_idx, value=val)

    wb.save(path)
    return path


def generate_bad_mass_balance_xlsx(out_dir: Path) -> Path:
    """Intentionally broken plant Excel to test ERR_MASS_BALANCE_VIOLATION & ERR_THERMODYNAMIC_BOUND."""
    path = out_dir / "bad_mass_balance_test.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Broken_Fixture"

    ws["A1"] = "Broken Mass Balance & Thermodynamic Test Fixture"
    ws["A2"] = "EU CN Code:"
    ws["B2"] = "72081000"
    ws["A3"] = "Production Route:"
    ws["B3"] = "DRI-EAF"

    headers = [
        "Prod Date",
        "Qty MT",
        "Coal Cons.",
        "Furnace Oil Ltrs",
        "Grid Power KWH",
        "Saleable Scrap MT",
        "Process Loss MT",
        "Metallic Input MT",
    ]
    for col, h in enumerate(headers, start=1):
        ws.cell(row=5, column=col, value=h)
    _style_title_and_header(ws, 5, len(headers))

    # Impossible yield: 1000 MT output from only 650 MT metallic input! And extreme coal (6500 MT -> >11 tCO2/t)!
    ws.append(["01/12/2026", "1000.00", "6500.00", "1,50,000", "9,50,000", "25.00", "10.00", "650.00"])
    wb.save(path)
    return path


def generate_export_shipping_bills_csv(out_dir: Path) -> Path:
    """Indian 8-digit ITC-HS -> EU 8-digit CN export bills across 3 covered + 1 de minimis buyer."""
    path = out_dir / "export_shipping_bills_q4_2026.csv"
    rows = [
        {
            "shipping_bill_no": "SB-JNPT-2026-88410",
            "shipment_date": "28/10/2026",
            "buyer_name": "RheinMetallbau GmbH",
            "buyer_eori": "DE123456789012",
            "buyer_country": "DE",
            "buyer_email": "cbam-desk@rheinmetallbau.example.de",
            "itc_hs_code": "72081010",
            "quantity_mt": "650.00",
            "production_route": "DRI-EAF",
        },
        {
            "shipping_bill_no": "SB-JNPT-2026-89104",
            "shipment_date": "19/11/2026",
            "buyer_name": "Rotterdam Industrial Alloys BV",
            "buyer_eori": "NL987654321098",
            "buyer_country": "NL",
            "buyer_email": "imports@rotterdam-alloys.example.nl",
            "itc_hs_code": "72081090",
            "quantity_mt": "350.00",
            "production_route": "DRI-EAF",
        },
        {
            "shipping_bill_no": "SB-JNPT-2026-90211",
            "shipment_date": "04/12/2026",
            "buyer_name": "Nordic Extrusion AB",
            "buyer_eori": "SE556677889900",
            "buyer_country": "SE",
            "buyer_email": "compliance@nordic-extrusion.example.se",
            "itc_hs_code": "76042190",
            "quantity_mt": "120.00",
            "production_route": "SECONDARY_RECYCLED",
        },
        {
            "shipping_bill_no": "SB-JNPT-2026-91005",
            "shipment_date": "15/12/2026",
            "buyer_name": "Alpine MicroParts GmbH",
            "buyer_eori": "AT1122334455",
            "buyer_country": "AT",
            "buyer_email": "logistics@alpine-microparts.example.at",
            "itc_hs_code": "76042190",
            "quantity_mt": "32.00",
            "production_route": "SECONDARY_RECYCLED",
        },
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _write_evidence_pdf(path: Path, title: str, subtitle: str, kv_rows: list[tuple[str, str]], footer: str) -> Path:
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0F2942")
    title_style = ParagraphStyle("EvTitle", parent=styles["Heading1"], fontSize=16, textColor=navy, spaceAfter=4)
    sub_style = ParagraphStyle("EvSub", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=14)
    foot_style = ParagraphStyle("EvFoot", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#64748B"), spaceBefore=14)

    table_data = [["Field", "Verified Value"]] + [[k, v] for k, v in kv_rows]
    table = Table(table_data, colWidths=[65 * mm, 108 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story = [
        Paragraph(title, title_style),
        Paragraph(subtitle, sub_style),
        table,
        Spacer(1, 10),
        Paragraph(footer, foot_style),
    ]
    doc.build(story)
    return path


def generate_evidence_pdfs(out_dir: Path) -> list[Path]:
    paths: list[Path] = []
    paths.append(
        _write_evidence_pdf(
            out_dir / "msedcl_electricity_bill_q4_2026.pdf",
            "MSEDCL — Maharashtra State Electricity Distribution Co. Ltd.",
            "HT Industrial Utility Invoice | Billing Quarter: Q4 2026 (Oct–Dec 2026)",
            [
                ("Consumer Name", "BharatForge Specialty Steel Works, Chakan, Pune"),
                ("Meter ID", "MSEDCL-HT-PNQ-44029"),
                ("Sanctioned Load", "12,500 kVA"),
                ("Consumption", "620,000 kWh"),
                ("Equivalent Energy (MWh)", "620.00 MWh"),
                ("Grid Emission Factor Ref", "India CEA Baseline v20 (0.716 tCO2/MWh)"),
                ("Invoice Date", "31/12/2026"),
            ],
            "Synthetic verifiable fixture generated for EU CBAM evidence lineage & SHA-256 vault demonstration.",
        )
    )
    paths.append(
        _write_evidence_pdf(
            out_dir / "sgs_coal_ncv_lab_cert_q4_2026.pdf",
            "SGS India Pvt. Ltd. — Coal & Coke Testing Laboratory",
            "ISO/IEC 17025 Accredited Proximate & Ultimate Analysis Certificate",
            [
                ("Certificate No", "SGS-2026-Q4-001"),
                ("Sample Description", "Indian Steam / Thermal Coal (Batches 1-3, 28.00 MT)"),
                ("Testing Standard", "ASTM D5865 / ISO 1928"),
                ("Tested NCV", "19.20 GJ/t"),
                ("Carbon Content", "52.4 %"),
                ("Ash Content", "28.1 %"),
                ("Moisture (As Received)", "10.6 %"),
                ("Note", "Batch 4 (12.00 MT) pending lab submission — triggers FLAG_MISSING_NCV_LAB_CERT."),
            ],
            "Synthetic accredited laboratory certificate fixture linked to coal batches 1–3.",
        )
    )
    paths.append(
        _write_evidence_pdf(
            out_dir / "weighbridge_scrap_log_q4_2026.pdf",
            "Automated Weighbridge Reconciliation Summary — Q4 2026",
            "Chakan Integrated Plant — Gate 2 & Melt Shop Electronic Scale",
            [
                ("Installation UN/LOCODE", "INPNQ"),
                ("Calibration Certificate", "W&M-MH-2026-7712 (Valid to 30/06/2027)"),
                ("Net Steel Output", "1,000.00 MT"),
                ("Saleable Scrap", "80.00 MT"),
                ("Process Loss", "35.00 MT"),
                ("Total Metallic Input", "1,120.00 MT"),
                ("Mass Balance Variance", "-0.45% (Within ±3.0% EC tolerance)"),
            ],
            "Synthetic weighbridge summary substantiating mass balance closure and scrap attribution.",
        )
    )
    paths.append(
        _write_evidence_pdf(
            out_dir / "captive_solar_ppa_contract.pdf",
            "Captive Solar Power Purchase Agreement (Direct-Line Proof)",
            "Deccan Precision Aluminum Extrusions — Qualifying Renewable PPA (IR (EU) 2025/2620)",
            [
                ("Agreement ID", "PPA-DECCAN-SOLAR-2025-09"),
                ("Generator", "Sahyadri Captive Solar SPV Pvt. Ltd. (Maharashtra)"),
                ("Contracted Capacity", "4.5 MW"),
                ("Quarterly Generation", "96.00 MWh"),
                ("Connection Type", "Direct-Line Captive Feeder (Zero Public Grid Wheeling)"),
                ("Temporal Correlation", "Hourly Metered Match Verified"),
                ("Environmental Attributes", "No double-counting of I-RECs / RECs attested"),
                ("Claimed EF", "0.000 tCO2/MWh"),
            ],
            "Synthetic PPA contract substantiating zero-emission electricity eligibility under Annex IV Section D.2.4.",
        )
    )
    return paths


def generate_tier2_pig_iron_xlsx(out_dir: Path) -> Path:
    """Actual SEE sheet returned by Tier-2 supplier Kalinga Pig Iron Ltd. (UN/LOCODE INBBI)."""
    path = out_dir / "tier2_pig_iron_supplier_see.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Supplier_SEE_Declaration"
    ws["A1"] = "EU CBAM Tier-2 Precursor Supplier SEE Communication Sheet"
    ws["A1"].font = Font(bold=True, size=12, color="0F2942")

    rows = [
        ("Supplier Legal Name:", "Kalinga Pig Iron Ltd."),
        ("UN/LOCODE:", "INBBI"),
        ("Country of Origin:", "IN"),
        ("CBAM CN Code:", "72011000"),
        ("Precursor Name:", "Non-alloy Pig Iron (BF-BOF)"),
        ("Reporting Period:", "2026-Q4"),
        ("Quantity Supplied (MT):", "350.00"),
        ("Actual Direct SEE (tCO2/t):", "1.9200"),
        ("Actual Indirect SEE (tCO2/t):", "0.0950"),
        ("Verifier / Internal Ref:", "DNV-IN-2026-Q4-8821"),
    ]
    for r_idx, (k, v) in enumerate(rows, start=3):
        ws.cell(row=r_idx, column=1, value=k).font = Font(bold=True)
        ws.cell(row=r_idx, column=2, value=v)
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 34
    wb.save(path)
    return path


def generate_all_synthetic_files(out_dir: Path | None = None) -> dict[str, str]:
    settings = get_settings()
    target = out_dir or Path(settings.synthetic_data_dir)
    target.mkdir(parents=True, exist_ok=True)

    steel = generate_steel_production_xlsx(target)
    alum = generate_aluminum_production_xlsx(target)
    bad = generate_bad_mass_balance_xlsx(target)
    csv_bills = generate_export_shipping_bills_csv(target)
    pdfs = generate_evidence_pdfs(target)
    pig_iron = generate_tier2_pig_iron_xlsx(target)

    manifest = {
        "steel_production_xlsx": str(steel),
        "aluminum_production_xlsx": str(alum),
        "bad_mass_balance_xlsx": str(bad),
        "shipping_bills_csv": str(csv_bills),
        "tier2_pig_iron_see_xlsx": str(pig_iron),
    }
    for p in pdfs:
        manifest[p.stem] = str(p)
    return manifest


def main() -> None:
    manifest = generate_all_synthetic_files()
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
