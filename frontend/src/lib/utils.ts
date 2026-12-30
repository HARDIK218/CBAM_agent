import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatEur(val: string | number | null | undefined, whole = false): string {
  const num = Number(val ?? 0);
  return new Intl.NumberFormat("en-IE", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  }).format(num);
}

export function formatGbp(val: string | number | null | undefined, whole = false): string {
  const num = Number(val ?? 0);
  return new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: "GBP",
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  }).format(num);
}

export function formatNum(val: string | number | null | undefined, digits = 2): string {
  const num = Number(val ?? 0);
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(num);
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function shortProductName(cnCode: string): string {
  const map: Record<string, string> = {
    "72081000": "Steel Coils (HRC)",
    "76042100": "Aluminium Profiles",
    "72011000": "Pig Iron",
    "72031000": "Sponge Iron (DRI)",
    "72071100": "Steel Billets",
    "72131000": "Wire Rods",
    "73181500": "Steel Fasteners",
    "76011000": "Unwrought Aluminium",
    "76061200": "Aluminium Sheets",
    "25232900": "Portland Cement",
    "31021010": "Urea Fertiliser",
    "28041000": "Hydrogen",
  };
  return map[cnCode] ?? `CN ${cnCode}`;
}

export function humanRoute(route: string): string {
  const map: Record<string, string> = {
    "DRI-EAF": "DRI + EAF",
    "BF-BOF": "BF-BOF",
    "DRI-COAL": "DRI (Coal)",
    EAF: "Scrap EAF",
    PRIMARY: "Primary",
    SECONDARY_RECYCLED: "Secondary Recycled",
    DOWNSTREAM_FORMING: "Downstream Forming",
    DRY_KILN: "Dry Kiln",
    NATURAL_GAS_SMR: "Gas SMR",
    ELECTROLYSIS_GRID: "Grid Electrolysis",
  };
  return map[route] ?? route;
}

export function humanMaterial(code: string): string {
  const map: Record<string, string> = {
    INDIAN_STEAM_COAL: "Thermal coal",
    IMPORTED_COKING_COAL: "Coking coal",
    PET_COKE: "Pet coke",
    NATURAL_GAS: "Natural gas",
    FURNACE_OIL: "Furnace oil",
    DIESEL: "Diesel (HSD)",
    LIMESTONE_FLUX: "Limestone flux",
    GRAPHITE_ELECTRODES: "Graphite electrodes",
    GRID_ELECTRICITY: "Grid electricity",
    CAPTIVE_SOLAR_PPA: "Captive solar PPA",
    IN_CEA_GRID_EF: "India CEA grid avg.",
  };
  return map[code] ?? code.replace(/_/g, " ").toLowerCase();
}

export function humanCategory(cat: string): string {
  const map: Record<string, string> = {
    FUEL: "Fuel",
    PROCESS_MATERIAL: "Process",
    ELECTRICITY: "Power",
    SOLID_FUEL: "Solid fuel",
    LIQUID_FUEL: "Liquid fuel",
    GASEOUS_FUEL: "Gas",
    GRID_EF: "Electricity",
  };
  return map[cat] ?? cat;
}

export function humanDocType(docType: string): string {
  const map: Record<string, string> = {
    PRODUCTION_LOG: "Production log",
    SHIPPING_BILLS: "Export bills",
    UTILITY_BILL: "Power bill",
    NCV_LAB_CERT: "Lab certificate",
    WEIGHBRIDGE_LOG: "Weighbridge log",
    PPA_CONTRACT: "Solar PPA contract",
    SUPPLIER_SEE_SHEET: "Supplier SEE sheet",
    TALLY_PRIME_EXPORT: "Tally Prime export",
  };
  return map[docType] ?? "Evidence document";
}

export function humanStatus(status: string): string {
  const map: Record<string, string> = {
    APPROVED: "Signed off",
    AUDIT_REVIEW: "In review",
    HITL_HOLD: "Blocked",
    VERIFIED_ACTUAL: "Verified actual",
    PENDING_VERIFICATION_APPROVAL: "Staged (review)",
    REMINDED: "Awaiting reply",
    PENDING: "Pending",
    OVERDUE_FALLBACK: "Default applied",
    SENT: "Sent",
    MOCK_SENT: "Sent (sandbox)",
    DELIVERED: "Delivered",
    RECEIVED: "Replied",
    SATISFACTORY_READY: "Satisfactory Ready",
    SATISFACTORY_WITH_COMMENTS_RISK: "Comments Risk",
    UNSATISFACTORY_MATERIAL_RISK: "Material Risk",
  };
  return map[status] ?? status;
}

export function humanSector(sector: string): string {
  const map: Record<string, string> = {
    IRON_STEEL: "Iron & Steel",
    ALUMINUM: "Aluminium",
    ALUMINIUM: "Aluminium",
    CEMENT: "Cement",
    FERTILIZER: "Fertiliser",
    FERTILISER: "Fertiliser",
    HYDROGEN: "Hydrogen",
  };
  return map[sector] ?? sector;
}

export function countryName(code: string): string {
  const map: Record<string, string> = {
    DE: "Germany",
    NL: "Netherlands",
    SE: "Sweden",
    AT: "Austria",
    NO: "Norway (EEA)",
    IS: "Iceland (EEA)",
    UK: "United Kingdom",
    IN: "India",
  };
  return map[code] ?? code;
}

export function cleanProse(text: string): string {
  return text
    .replaceAll("INDIAN_STEAM_COAL", "thermal coal")
    .replaceAll("IMPORTED_COKING_COAL", "coking coal")
    .replaceAll("PET_COKE", "pet coke")
    .replaceAll("FURNACE_OIL", "furnace oil")
    .replaceAll("CAPTIVE_SOLAR_PPA", "captive solar")
    .replaceAll("GRID_ELECTRICITY", "grid electricity")
    .replace(/(\d+)\.000000\b/g, "$1")
    .replace(/(\d+\.\d{2})0000\b/g, "$1");
}
