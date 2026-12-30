from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from backend.app.engines.unit_normalizer import parse_indian_decimal


@dataclass
class TallyMappedEntry:
    voucher_number: str
    voucher_date: str
    voucher_type: str
    ledger_name: str
    entry_kind: str  # FUEL | ELECTRICITY | PROCESS_MATERIAL | EXPORT_DISPATCH | IGNORED
    material_code: Optional[str]
    quantity: Decimal
    unit: str
    amount_inr: Decimal
    narration: str


@dataclass
class TallyImportResult:
    source_format: str  # TALLY_XML | TALLY_CSV
    company_name: str
    total_vouchers_scanned: int
    mapped_entries: list[TallyMappedEntry] = field(default_factory=list)
    ignored_vouchers: int = 0


_LEDGER_MAP: list[tuple[tuple[str, ...], str, str, str]] = [
    (("coking coal", "met coal"), "FUEL", "IMPORTED_COKING_COAL", "t"),
    (("steam coal", "thermal coal", "coal"), "FUEL", "INDIAN_STEAM_COAL", "t"),
    (("pet coke", "petcoke"), "FUEL", "PET_COKE", "t"),
    (("furnace oil", "hfo", "fo "), "FUEL", "FURNACE_OIL", "Ltrs"),
    (("diesel", "hsd"), "FUEL", "DIESEL", "Ltrs"),
    (("natural gas", "png "), "FUEL", "NATURAL_GAS", "t"),
    (("limestone", "caco3", "flux"), "PROCESS_MATERIAL", "LIMESTONE_FLUX", "t"),
    (("graphite", "electrode"), "PROCESS_MATERIAL", "GRAPHITE_ELECTRODES", "t"),
    (("solar ppa", "captive solar", "green power"), "ELECTRICITY", "CAPTIVE_SOLAR_PPA", "kWh"),
    (("msedcl", "discom", "electricity", "grid power", "ht power", "power charges"), "ELECTRICITY", "GRID_ELECTRICITY", "kWh"),
    (("export sales", "cbam export", "eu dispatch"), "EXPORT_DISPATCH", "EXPORT_SALES", "t"),
]


def _classify_ledger(name: str, narration: str = "") -> tuple[str, Optional[str], str]:
    text = f"{name} {narration}".lower()
    for tokens, kind, code, default_unit in _LEDGER_MAP:
        if any(tok in text for tok in tokens):
            return kind, code, default_unit
    return "IGNORED", None, "t"


def _parse_tally_qty(raw_qty: str, fallback_unit: str) -> tuple[Decimal, str]:
    text = (raw_qty or "").strip()
    if not text:
        return Decimal("0"), fallback_unit
    parts = text.split()
    num = parse_indian_decimal(parts[0])
    unit_raw = parts[1].lower() if len(parts) > 1 else fallback_unit.lower()
    if unit_raw in {"mt", "ton", "tons", "tonne", "tonnes", "t"}:
        return abs(num), "t"
    if unit_raw in {"kg", "kgs"}:
        return abs(num), "kg"
    if unit_raw in {"ltr", "ltrs", "l", "litre", "litres"}:
        return abs(num), "Ltrs"
    if unit_raw in {"kwh", "unit", "units"}:
        return abs(num), "kWh"
    if unit_raw in {"mwh"}:
        return abs(num), "MWh"
    return abs(num), fallback_unit


def parse_tally_prime_xml(xml_bytes: bytes) -> TallyImportResult:
    """Deterministically parse Tally Prime XML (ENVELOPE > BODY > IMPORTDATA > REQUESTDATA > TALLYMESSAGE > VOUCHER)."""
    root = ET.fromstring(xml_bytes.decode("utf-8-sig", errors="replace"))
    company_el = root.find(".//STATICVARIABLES/SVCURRENTCOMPANY")
    company_name = company_el.text.strip() if company_el is not None and company_el.text else "Tally Prime Export"

    vouchers = root.findall(".//TALLYMESSAGE/VOUCHER")
    if not vouchers:
        vouchers = root.findall(".//VOUCHER")

    mapped: list[TallyMappedEntry] = []
    ignored = 0

    for v in vouchers:
        v_no = (v.findtext("VOUCHERNUMBER") or "").strip()
        v_date = (v.findtext("DATE") or "").strip()
        v_type = (v.findtext("VOUCHERTYPENAME") or v.attrib.get("VCHTYPE", "")).strip()
        narration = (v.findtext("NARRATION") or "").strip()

        found_in_voucher = False

        # Inventory entries (coal, furnace oil, diesel, export dispatch)
        inv_nodes = v.findall(".//ALLINVENTORYENTRIES.LIST") + v.findall(".//INVENTORYENTRIES.LIST")
        for inv in inv_nodes:
            item_name = (inv.findtext("STOCKITEMNAME") or "").strip()
            raw_qty = (inv.findtext("ACTUALQTY") or inv.findtext("BILLEDQTY") or "").strip()
            raw_amt = (inv.findtext("AMOUNT") or "0").strip()
            kind, code, default_unit = _classify_ledger(item_name, narration)
            if kind == "IGNORED":
                continue
            qty, unit = _parse_tally_qty(raw_qty, default_unit)
            if qty <= Decimal("0"):
                continue
            amt = abs(parse_indian_decimal(raw_amt))
            mapped.append(
                TallyMappedEntry(
                    voucher_number=v_no,
                    voucher_date=v_date,
                    voucher_type=v_type,
                    ledger_name=item_name,
                    entry_kind=kind,
                    material_code=code,
                    quantity=qty,
                    unit=unit,
                    amount_inr=amt,
                    narration=narration,
                )
            )
            found_in_voucher = True

        # Ledger entries (DISCOM electricity vouchers, utility bills without stock items)
        if not found_in_voucher:
            led_nodes = v.findall(".//ALLLEDGERENTRIES.LIST") + v.findall(".//LEDGERENTRIES.LIST")
            for led in led_nodes:
                l_name = (led.findtext("LEDGERNAME") or "").strip()
                raw_amt = (led.findtext("AMOUNT") or "0").strip()
                kind, code, default_unit = _classify_ledger(l_name, narration)
                if kind == "IGNORED":
                    continue
                # Extract billed units from narration if present (e.g. "24,500 kWh" or "1200 Ltrs")
                raw_qty = ""
                for tok in narration.replace(",", "").split():
                    if any(ch.isdigit() for ch in tok):
                        idx = narration.replace(",", "").find(tok)
                        tail = narration.replace(",", "")[idx:].split()[:2]
                        if len(tail) == 2 and tail[1].lower().strip(".,;") in {
                            "kwh", "mwh", "mt", "t", "kg", "kgs", "ltr", "ltrs", "l", "units",
                        }:
                            raw_qty = f"{tail[0]} {tail[1].strip('.,;')}"
                            break
                qty, unit = _parse_tally_qty(raw_qty, default_unit)
                if qty <= Decimal("0"):
                    continue
                mapped.append(
                    TallyMappedEntry(
                        voucher_number=v_no,
                        voucher_date=v_date,
                        voucher_type=v_type,
                        ledger_name=l_name,
                        entry_kind=kind,
                        material_code=code,
                        quantity=qty,
                        unit=unit,
                        amount_inr=abs(parse_indian_decimal(raw_amt)),
                        narration=narration,
                    )
                )
                found_in_voucher = True

        if not found_in_voucher:
            ignored += 1

    return TallyImportResult(
        source_format="TALLY_XML",
        company_name=company_name,
        total_vouchers_scanned=len(vouchers),
        mapped_entries=mapped,
        ignored_vouchers=ignored,
    )


def parse_tally_csv(csv_bytes: bytes) -> TallyImportResult:
    """Parse Tally Purchase/Power Ledger CSV exports deterministically."""
    text = csv_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    mapped: list[TallyMappedEntry] = []
    scanned = 0
    ignored = 0

    for row in reader:
        scanned += 1
        ledger = (row.get("Particulars") or row.get("Ledger") or row.get("ledger_name") or "").strip()
        narration = (row.get("Narration") or row.get("narration") or "").strip()
        kind, code, default_unit = _classify_ledger(ledger, narration)
        if kind == "IGNORED":
            ignored += 1
            continue
        raw_qty = (row.get("Quantity") or row.get("quantity") or "").strip()
        raw_unit = (row.get("Unit") or row.get("unit") or default_unit).strip()
        qty, unit = _parse_tally_qty(f"{raw_qty} {raw_unit}", default_unit)
        if qty <= Decimal("0"):
            ignored += 1
            continue
        amt = abs(parse_indian_decimal(row.get("Amount") or row.get("amount_inr") or "0"))
        mapped.append(
            TallyMappedEntry(
                voucher_number=(row.get("Voucher No") or row.get("voucher_no") or f"CSV-{scanned}").strip(),
                voucher_date=(row.get("Date") or row.get("date") or "").strip(),
                voucher_type=(row.get("Voucher Type") or "Purchase").strip(),
                ledger_name=ledger,
                entry_kind=kind,
                material_code=code,
                quantity=qty,
                unit=unit,
                amount_inr=amt,
                narration=narration,
            )
        )

    return TallyImportResult(
        source_format="TALLY_CSV",
        company_name="Tally CSV Daybook",
        total_vouchers_scanned=scanned,
        mapped_entries=mapped,
        ignored_vouchers=ignored,
    )
