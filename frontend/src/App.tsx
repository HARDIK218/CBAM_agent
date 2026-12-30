import { useCallback, useEffect, useState } from "react";
import {
  ChevronDown,
  ClipboardCheck,
  FileCheck2,
  FileSpreadsheet,
  FolderOutput,
  Globe,
  LayoutDashboard,
  RotateCw,
  TrendingDown,
  Users,
} from "lucide-react";
import { api } from "@/api";
import { PageInfoButton } from "@/components/PageInfoButton";
import { BuyersRulesPanel } from "@/components/panels/BuyersRulesPanel";
import { HomeGlobePanel } from "@/components/panels/HomeGlobePanel";
import { InputsPanel } from "@/components/panels/InputsPanel";
import { MonitoringPlanPanel } from "@/components/panels/MonitoringPlanPanel";
import { ReviewPanel } from "@/components/panels/ReviewPanel";
import { StrategyQuotesPanel } from "@/components/panels/StrategyQuotesPanel";
import { SummaryPanel } from "@/components/panels/SummaryPanel";
import { SuppliersPanel } from "@/components/panels/SuppliersPanel";
import { formatNum, shortProductName } from "@/lib/utils";
import type { OrganizationItem, OverviewResponse, RunDetailResponse } from "@/types";

type TabId =
  | "home"
  | "summary"
  | "suppliers"
  | "inputs"
  | "strategy"
  | "monitoring"
  | "review"
  | "files_rules";

interface NavItem {
  id: TabId;
  label: string;
  icon: typeof LayoutDashboard;
}

const NAV_GROUPS: Array<{ label: string; items: NavItem[] }> = [
  {
    label: "Core",
    items: [
      { id: "home", label: "Home", icon: Globe },
      { id: "summary", label: "Summary", icon: LayoutDashboard },
      { id: "suppliers", label: "Suppliers", icon: Users },
      { id: "inputs", label: "Inputs & Proof", icon: FileSpreadsheet },
    ],
  },
  {
    label: "Planning",
    items: [
      { id: "strategy", label: "Strategy & Quotes", icon: TrendingDown },
      { id: "monitoring", label: "Monitoring Plan", icon: FileCheck2 },
    ],
  },
  {
    label: "Release",
    items: [
      { id: "review", label: "Review & Sign Off", icon: ClipboardCheck },
      { id: "files_rules", label: "Buyer Files & Rules", icon: FolderOutput },
    ],
  },
];

const ALL_NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

export default function App() {
  const [tab, setTab] = useState<TabId>("home");
  const [orgs, setOrgs] = useState<OrganizationItem[]>([]);
  const [selectedOrgId, setSelectedOrgId] = useState<string>("");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [detail, setDetail] = useState<RunDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadData = useCallback(
    async (runIdOverride?: string, orgIdOverride?: string) => {
      setRefreshing(true);
      setError(null);
      try {
        const orgList = await api.getOrganizations();
        setOrgs(orgList);
        const orgToUse = orgIdOverride !== undefined ? orgIdOverride : selectedOrgId;
        const ov = await api.getOverview(orgToUse || undefined);
        setOverview(ov);

        const targetId =
          runIdOverride ||
          (ov.runs.some((r) => r.id === selectedRunId) ? selectedRunId : ov.runs[0]?.id) ||
          null;
        setSelectedRunId(targetId);
        if (targetId) {
          setDetail(await api.getRunDetail(targetId, orgToUse || undefined));
        } else {
          setDetail(null);
        }
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setRefreshing(false);
      }
    },
    [selectedRunId, selectedOrgId]
  );

  useEffect(() => {
    loadData();
  }, []);

  const handleOrgChange = async (orgId: string) => {
    setSelectedOrgId(orgId);
    await loadData(undefined, orgId);
  };

  const handleSelectRun = async (runId: string) => {
    setSelectedRunId(runId);
    setDetail(await api.getRunDetail(runId, selectedOrgId || undefined));
  };

  const pendingCount = detail?.summary.precursor_pending_count ?? 0;
  const reviewCount = (detail?.summary.open_blockers ?? 0) + (detail?.summary.open_warnings ?? 0);

  return (
    <div className="min-h-screen flex bg-[#FAFAFB] text-[#111827]">
      {/* Refined Quiet Sidebar (Linear / Mercury aesthetic) */}
      <aside className="hidden lg:flex w-[240px] sticky top-0 h-screen flex-col bg-[#F4F4F6] border-r border-[#E6E6EA] shrink-0">
        {/* Brand */}
        <div className="px-4 h-16 flex items-center gap-2.5">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" className="shrink-0" aria-hidden>
            <rect width="24" height="24" rx="6" fill="#111827" />
            <rect x="7" y="7" width="10" height="10" rx="2" stroke="white" strokeWidth="1.7" />
            <circle cx="12" cy="12" r="2" fill="#10B981" />
          </svg>
          <div className="leading-tight min-w-0">
            <div className="text-[13.5px] font-semibold tracking-[-0.02em] text-[#111827]">
              CBAM Desk
            </div>
          </div>
        </div>

        {/* Minimal Client Workspace Picker */}
        <div className="px-3 pb-4">
          <div className="relative">
            <select
              id="client-workspace-select"
              name="client_workspace"
              aria-label="Client workspace"
              value={selectedOrgId}
              onChange={(e) => handleOrgChange(e.target.value)}
              className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[12.5px] font-medium text-[#18181B] shadow-[0_1px_2px_rgba(0,0,0,0.03)]"
            >
              <option value="">All Workspaces</option>
              {orgs.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name.split("—")[0].trim()}
                </option>
              ))}
            </select>
            <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          </div>
        </div>

        {/* Grouped Navigation */}
        <nav className="flex-1 px-3 space-y-5 overflow-y-auto">
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              <div className="px-2.5 mb-1.5 text-[11px] font-medium text-[#71717A]">
                {group.label}
              </div>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = tab === item.id;
                  const count =
                    item.id === "suppliers"
                      ? pendingCount
                      : item.id === "review"
                      ? reviewCount
                      : 0;
                  return (
                    <button
                      key={item.id}
                      onClick={() => setTab(item.id)}
                      className={`w-full flex items-center justify-between rounded-lg px-2.5 py-2 text-[13px] transition-all cursor-pointer ${
                        active
                          ? "bg-white text-[#111827] font-medium shadow-[0_1px_2px_rgba(15,23,42,0.05)] ring-1 ring-[#E6E6EA]"
                          : "text-[#52525B] hover:bg-black/[0.03] hover:text-[#111827]"
                      }`}
                    >
                      <span className="flex items-center gap-2.5 truncate">
                        <Icon
                          className={`h-4 w-4 shrink-0 ${active ? "text-[#111827]" : "text-[#71717A]"}`}
                          strokeWidth={active ? 2 : 1.75}
                        />
                        <span className="truncate">{item.label}</span>
                      </span>
                      {count > 0 && (
                        <span className="text-[11px] font-medium tabular-nums text-[#B45309] bg-[#FEF3C7] rounded-full px-1.5 py-0.25">
                          {count}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* Quiet Period Footer */}
        {overview && (
          <div className="px-4 py-4 border-t border-[#E6E6EA] text-[12px] text-[#71717A] space-y-1">
            <div className="font-medium text-[#18181B]">
              {detail?.installation?.city ? `${detail.installation.city} Plant` : "Workspace"}
            </div>
            <div className="flex items-center justify-between tabular-nums">
              <span>{overview.active_ets_period}</span>
              <span className="font-mono text-[#52525B]">€{Number(overview.active_ets_price_eur).toFixed(0)}/t</span>
            </div>
          </div>
        )}
      </aside>

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Airy Top Bar with Product Switcher + Consistent Top-Right `i` Info Button */}
        <header className="sticky top-0 z-20 h-16 border-b border-[#EFEFF2] bg-[#FAFAFB] px-6 lg:px-10 flex items-center justify-between gap-4">
          <div className="flex items-center gap-5 min-w-0">
            <span className="text-[15px] font-semibold tracking-[-0.02em] text-[#111827] whitespace-nowrap">
              {ALL_NAV.find((n) => n.id === tab)?.label}
            </span>

            {tab !== "home" && overview && overview.runs.length > 0 && (
              <div className="hidden sm:flex items-center rounded-lg bg-[#EFEFF2] p-0.5">
                {overview.runs.map((r) => {
                  const active = r.id === selectedRunId;
                  return (
                    <button
                      key={r.id}
                      onClick={() => handleSelectRun(r.id)}
                      className={`rounded-md px-3 py-1 text-[12.5px] transition-all cursor-pointer whitespace-nowrap ${
                        active
                          ? "bg-white text-[#111827] font-medium shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                          : "text-[#52525B] hover:text-[#111827]"
                      }`}
                    >
                      {shortProductName(r.cn_code)}
                      <span className="text-[#71717A] tabular-nums ml-1.5 text-[11.5px]">
                        {formatNum(r.total_net_output_tonnes, 0)} t
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => loadData()}
              disabled={refreshing}
              aria-label="Refresh data"
              title="Refresh"
              className="h-8 w-8 rounded-full border border-[#E4E4E7] bg-white flex items-center justify-center text-[#52525B] hover:border-[#A1A1AA] hover:text-[#111827] transition-colors cursor-pointer"
            >
              <RotateCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            </button>
            <PageInfoButton pageId={tab} />
          </div>
        </header>

        {/* Mobile Nav */}
        <div className="lg:hidden border-b border-[#E6E6EA] bg-white px-4 py-2 overflow-x-auto flex gap-1">
          {ALL_NAV.map((item) => (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`shrink-0 rounded-md px-2.5 py-1 text-[12px] cursor-pointer ${
                tab === item.id
                  ? "bg-[#111827] text-white font-medium"
                  : "text-[#52525B]"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <main className="flex-1 w-full max-w-[1200px] mx-auto px-6 lg:px-10 py-8">
          {error && (
            <div className="mb-6 rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-[13px] text-[#B91C1C]">
              Could not reach the server: {error}.
            </div>
          )}

          {!overview ? (
            <div className="py-28 text-center text-[13px] text-[#71717A]">Loading…</div>
          ) : tab === "home" ? (
            <div key="home" className="animate-page-enter">
              <HomeGlobePanel
                overview={overview}
                onOpenSummary={async (runId) => {
                  if (runId) await handleSelectRun(runId);
                  setTab("summary");
                }}
              />
            </div>
          ) : !detail ? (
            <div className="surface-card p-14 text-center space-y-1.5">
              <div className="text-[15px] font-semibold text-[#111827]">No runs yet</div>
              <p className="text-[13px] text-[#71717A]">
                Select another workspace to view active runs.
              </p>
            </div>
          ) : (
            <div key={`${tab}-${detail.summary.id}`} className="animate-page-enter">
              {tab === "summary" ? (
                <SummaryPanel
                  overview={overview}
                  detail={detail}
                  onNavigate={(next) => setTab(next as TabId)}
                />
              ) : tab === "suppliers" ? (
                <SuppliersPanel
                  overview={overview}
                  detail={detail}
                  onRefresh={() => loadData(detail.summary.id)}
                />
              ) : tab === "inputs" ? (
                <InputsPanel detail={detail} onRefresh={() => loadData(detail.summary.id)} />
              ) : tab === "strategy" ? (
                <StrategyQuotesPanel detail={detail} />
              ) : tab === "monitoring" ? (
                <MonitoringPlanPanel detail={detail} />
              ) : tab === "review" ? (
                <ReviewPanel detail={detail} onRefresh={() => loadData(detail.summary.id)} />
              ) : (
                <BuyersRulesPanel detail={detail} />
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
