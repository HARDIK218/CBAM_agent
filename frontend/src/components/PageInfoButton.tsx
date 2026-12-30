import { useEffect, useRef, useState } from "react";
import { Info, X } from "lucide-react";

export interface PageGuide {
  title: string;
  overview: string;
  howToUse: string[];
  howItHelps: string[];
}

export const PAGE_GUIDES: Record<string, PageGuide> = {
  home: {
    title: "Global Corridors",
    overview: "Live overview of your active India-to-Europe CBAM shipments alongside major global trade routes entering the EU and UK.",
    howToUse: [
      "Drag anywhere on the globe to rotate and inspect routes across continents.",
      "Use the toggle to view all global benchmark routes or isolate your active shipments.",
      "Select any shipment card below to jump directly into its Summary figures.",
    ],
    howItHelps: [
      "Gives management an instant visual picture of export exposure by destination hub.",
      "Distinguishes live verified shipments (emerald) from global reference trade flows.",
      "One click takes you straight into fee breakdowns and compliance readiness.",
    ],
  },
  summary: {
    title: "Summary",
    overview: "Your executive view of CBAM fees, savings against EU defaults, carbon intensity, and buyer allocations for the selected product run.",
    howToUse: [
      "Switch between your exported products (e.g., Steel Coils or Aluminium Profiles) using the selector in the top bar.",
      "Toggle EU or UK to compare liability under EU CBAM (2026+) and UK CBAM (2027+) using the same factory data.",
      "Hover over any bar in the Emissions chart to inspect exact intensity values.",
      "Review the Buyers table to see each importer’s allocated tonnage, fee, and savings.",
    ],
    howItHelps: [
      "Shows immediately how much money verified emissions data saves versus paying default penalty rates.",
      "Highlights any open supplier penalties or warnings blocking quarter sign-off.",
      "Eliminates recalculating separate spreadsheets when selling into both EU and UK markets.",
    ],
  },
  suppliers: {
    title: "Suppliers",
    overview: "Track upstream material suppliers whose emissions carry forward into your finished exports.",
    howToUse: [
      "Check the coverage bar to confirm what share of purchased tonnage has verified supplier emissions.",
      "Send WhatsApp or email reminders to pending suppliers within business hours.",
      "Record verified figures when a supplier returns their signed report, or simulate replies via Test reply.",
      "Review recent outreach activity in the Messages list below.",
    ],
    howItHelps: [
      "Prevents expensive default mark-up penalties on missing Tier-2 supplier data.",
      "Catches physically unrealistic replies before they corrupt your quarterly declaration.",
      "Keeps one clean record of every supplier request and reply for your auditor.",
    ],
  },
  inputs: {
    title: "Inputs & Proof",
    overview: "Upload bills, lab reports, production sheets, or Tally exports and verify the supporting files attached to each line item.",
    howToUse: [
      "Click Upload to attach PDFs, Excel logs, or scanned bills; figures are converted into standard units automatically.",
      "Use Import Tally to pull fuel, power, and dispatch vouchers straight from Tally XML or CSV exports.",
      "Add single bills manually whenever needed and attach the invoice photo or PDF.",
      "Click Verify on any stored file to confirm it has not been altered since upload.",
    ],
    howItHelps: [
      "Eliminates manual unit conversions across MT, kg, litres, kWh, and lakh-formatted Indian sheets.",
      "Flags low-confidence scans or mismatched meter readings before sign-off.",
      "Links every number directly to its source document for audit readiness.",
    ],
  },
  strategy: {
    title: "Strategy & Quotes",
    overview: "Optimize supplier sourcing, power mix, and export pricing before signing EU, EEA, or UK sales contracts.",
    howToUse: [
      "Toggle EU or UK at the top right, adjust solar and scrap caps, and click Update mix to find the lowest total landed cost.",
      "Hover points on the Cost vs. emissions chart to compare current versus optimal scenarios.",
      "Use the Export quote calculator to check destination, delivery year, tonnage, and target margin.",
      "Inspect the Downstream BOM table to see how pre-consumer versus post-consumer scrap affects finished goods.",
    ],
    howItHelps: [
      "Shows the real trade-off between material cost and carbon fees across suppliers.",
      "Prevents signing under-priced export orders by calculating the exact FOB price that protects your margin.",
      "Prepares complex multi-level assemblies for downstream CBAM reporting.",
    ],
  },
  monitoring: {
    title: "Monitoring Plan",
    overview: "Maintain your 22-element English Monitoring Plan required when reporting actual emissions.",
    howToUse: [
      "Scan the top summary for incomplete elements and overdue meter calibration dates.",
      "Click Edit on any row to update its status, procedure note, meter ID, or next calibration date.",
      "Download the finished plan in PDF, JSON, or CSV whenever an auditor requests it.",
    ],
    howItHelps: [
      "Auto-fills most mandatory sections directly from your plant data and linked documents.",
      "Alerts you before expired meter calibrations put an audit at risk.",
      "Version-tracks every update automatically for clean regulatory history.",
    ],
  },
  review: {
    title: "Review & Sign Off",
    overview: "Assess audit risk against the 5% materiality threshold, close open flags, and seal the quarter for release.",
    howToUse: [
      "Inspect the Risk breakdown chart to see which fuel or supplier streams drive the largest uncertainty.",
      "Work through the recommended top actions first to lower audit risk fastest.",
      "Resolve open warnings and blockers, then enter your name and sign off to lock the quarter.",
    ],
    howItHelps: [
      "Predicts how an accredited verifier is likely to judge your report before you pay for verification.",
      "Prevents releasing declarations while critical math or evidence blockers remain open.",
      "Creates a tamper-evident approval record tied to the exact quarterly numbers.",
    ],
  },
  files_rules: {
    title: "Buyer Files & Rules",
    overview: "Download isolated customer packets, verifier audit packs, operator portal JSON, and check official rules and rates.",
    howToUse: [
      "Share Buyer Excel and Buyer PDF directly with the named importer.",
      "Share Verifier ZIP strictly with your accredited auditor under NDA.",
      "Use Operator Portal JSON for EU operator registration submissions without buyer names.",
      "Switch to Rules & rates to search official guidance citations and inspect EU, UK, ETS, and fuel tables.",
    ],
    howItHelps: [
      "Keeps competing buyers and total plant volumes completely confidential.",
      "Gives auditors a ready-to-verify package with every source file and monitoring plan included.",
      "Answers edge-case regulatory questions with citations instead of guesswork.",
    ],
  },
};

export function PageInfoButton({ pageId }: { pageId: string }) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const guide = PAGE_GUIDES[pageId];

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  if (!guide) return null;

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={`About ${guide.title}`}
        aria-expanded={open}
        title={`About ${guide.title}`}
        className={`h-8 w-8 rounded-full border flex items-center justify-center transition-colors cursor-pointer ${
          open
            ? "border-[#111827] bg-[#111827] text-white"
            : "border-[#E4E4E7] bg-white text-[#52525B] hover:border-[#A1A1AA] hover:text-[#111827]"
        }`}
      >
        <Info className="h-4 w-4" strokeWidth={1.9} />
      </button>

      {open && (
        <>
          <div
            className="fixed inset-0 z-30"
            onClick={() => setOpen(false)}
            aria-hidden
          />
          <div
            role="dialog"
            aria-label={`${guide.title} guide`}
            className="animate-popover-enter fixed sm:absolute right-4 sm:right-0 top-14 sm:top-10 z-40 w-[min(360px,calc(100vw-32px))] rounded-xl border border-[#E4E4E7] bg-white p-5 shadow-[0_12px_32px_rgba(15,23,42,0.12)]"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="text-[14px] font-semibold tracking-[-0.015em] text-[#111827]">
                  {guide.title}
                </div>
                <p className="mt-1 text-[12.5px] leading-relaxed text-[#52525B]">
                  {guide.overview}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close guide"
                className="p-1 rounded-md text-[#71717A] hover:bg-[#F4F4F5] hover:text-[#111827] cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="mt-4 pt-3.5 border-t border-[#F4F4F5] space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-[0.05em] text-[#71717A]">
                How to use this page
              </div>
              <ol className="space-y-1.5 text-[12.5px] leading-relaxed text-[#3F3F46] list-decimal pl-4">
                {guide.howToUse.map((step, i) => (
                  <li key={i}>{step}</li>
                ))}
              </ol>
            </div>

            <div className="mt-4 pt-3.5 border-t border-[#F4F4F5] space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-[0.05em] text-[#71717A]">
                How it helps
              </div>
              <ul className="space-y-1.5 text-[12.5px] leading-relaxed text-[#3F3F46]">
                {guide.howItHelps.map((pt, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="mt-2 h-1 w-1 rounded-full bg-[#10B981] shrink-0" />
                    <span>{pt}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
