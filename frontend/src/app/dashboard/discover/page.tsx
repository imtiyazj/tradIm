"use client";
import { useEffect, useMemo, useState } from "react";
import { API_URL, authFetch } from "@/lib/api";
import { useTradingMode, useOrderGate } from "@/lib/tradingMode";

interface DiscoveryPick {
  symbol:           string;
  signal:           string;
  confidence:       number;
  reasoning:        string;
  price:            number;
  change_pct:       number;
  catalysts:        string[];
  risks:            string[];
  suggested_action: string;
  sector?:          string;
  momentum?:        number;
  rsi?:             number | null;
  earnings_days?:   number | null;
}

interface SizeInfo {
  dollars:         number;
  shares:          number;
  stop_loss:       number;
  take_profit:     number;
  portfolio_pct:   number;
  confidence_tier: string;
  tradeable:       boolean;
  price:           number;
  portfolio_value: number;
}

interface TradeModalProps {
  symbol:     string;
  price:      number;
  side:       "buy" | "sell";
  confidence?: number;
  onClose:    () => void;
  showToast:  (msg: string) => void;
}

function TradeModal({ symbol, price, side, confidence, onClose, showToast }: TradeModalProps) {
  const [qty, setQty]             = useState("1");
  const [loading, setLoading]     = useState(false);
  const [sizeInfo, setSizeInfo]   = useState<SizeInfo | null>(null);
  const [loadingSize, setLoadingSize] = useState(false);

  const total    = (parseFloat(qty) || 0) * price;
  const isBuy    = side === "buy";
  const useBracket = isBuy;
  const mode     = useTradingMode();
  const gate     = useOrderGate(mode, total);

  // Prefill qty from /api/trade/size when opening for a buy with confidence
  useEffect(() => {
    if (!isBuy || confidence == null || confidence < 0.65) return;
    setLoadingSize(true);
    authFetch(`${API_URL}/api/trade/size?symbol=${symbol}&confidence=${confidence}`)
      .then(r => r.json())
      .then((data: SizeInfo & { detail?: string }) => {
        if (!data.detail && data.shares > 0) {
          setSizeInfo(data);
          setQty(String(data.shares));
        }
      })
      .catch(() => { /* ignore — user can enter manually */ })
      .finally(() => setLoadingSize(false));
  }, [symbol, confidence, isBuy]);

  const submit = async () => {
    const parsedQty = parseFloat(qty);
    if (!parsedQty || parsedQty <= 0) { showToast("Enter a valid quantity"); return; }
    if (!gate.allowed) return;
    setLoading(true);
    try {
      const res = await authFetch(`${API_URL}/api/trade`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({
          symbol,
          qty:         parsedQty,
          side,
          confidence:  confidence ?? null,
          auto_size:   false,
          use_bracket: useBracket,
        }),
      });
      const data = await res.json();
      if (!res.ok) { showToast(data.detail || "Order failed"); return; }
      showToast(`✓ ${mode.label} ${side.toUpperCase()} ${parsedQty} ${symbol} submitted (order ${data.order_id?.slice(0, 8)}…)`);
      onClose();
    } catch {
      showToast("Order failed — check backend logs");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        position: "fixed", inset: 0, background: "rgba(0,0,0,0.6)",
        display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000,
      }}
      onClick={onClose}
    >
      <div
        style={{
          background: "var(--bg2)", border: "1px solid var(--border2)",
          borderRadius: "var(--radius)", padding: 28, minWidth: 340, maxWidth: 440,
        }}
        onClick={e => e.stopPropagation()}
      >
        <div style={{ fontFamily: "var(--mono)", fontWeight: 600, fontSize: 16, marginBottom: 4 }}>
          {isBuy ? "📈" : "📉"} {mode.label} {side.toUpperCase()} — {symbol}
        </div>
        <div style={{ fontSize: 12, color: "var(--text3)", marginBottom: 16 }}>
          {useBracket
            ? `Places a bracket order (with stop-loss + take-profit) on Alpaca ${mode.isLive ? "live trading — real money" : "paper trading"}.`
            : mode.isLive
              ? "Places a market order on Alpaca live trading — real money."
              : "Places a market order on Alpaca paper trading. No real money involved."}
        </div>

        {/* Auto-size info panel */}
        {loadingSize && (
          <div style={{ marginBottom: 14 }}>
            <div className="skeleton" style={{ height: 12, marginBottom: 6, borderRadius: 4 }} />
            <div className="skeleton" style={{ height: 12, width: "70%", borderRadius: 4 }} />
          </div>
        )}
        {!loadingSize && sizeInfo && isBuy && (
          <div style={{
            background: "var(--bg3)", borderRadius: "var(--radius)",
            padding: "10px 14px", marginBottom: 14, fontSize: 12,
            display: "flex", flexDirection: "column", gap: 5,
          }}>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span style={{ color: "var(--text3)", fontFamily: "var(--mono)" }}>Portfolio allocation</span>
              <span style={{ color: "var(--text)", fontFamily: "var(--mono)" }}>
                {sizeInfo.portfolio_pct}% (${sizeInfo.dollars.toFixed(2)})
              </span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span style={{ color: "var(--red)", fontFamily: "var(--mono)" }}>Stop-loss</span>
              <span style={{ color: "var(--red)", fontFamily: "var(--mono)" }}>
                ${sizeInfo.stop_loss.toFixed(2)}  (-7%)
              </span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span style={{ color: "var(--green)", fontFamily: "var(--mono)" }}>Take-profit</span>
              <span style={{ color: "var(--green)", fontFamily: "var(--mono)" }}>
                ${sizeInfo.take_profit.toFixed(2)}  (+15%)
              </span>
            </div>
          </div>
        )}

        <label style={{ fontSize: 12, color: "var(--text2)", display: "block", marginBottom: 6 }}>
          Shares
        </label>
        <input
          type="number"
          min="0.001"
          step="1"
          value={qty}
          onChange={e => setQty(e.target.value)}
          style={{
            width: "100%", padding: "8px 12px", background: "var(--bg3)",
            border: "1px solid var(--border2)", borderRadius: "var(--radius)",
            color: "var(--text)", fontFamily: "var(--mono)", fontSize: 14,
            boxSizing: "border-box", marginBottom: 12,
          }}
          autoFocus
        />

        <div style={{
          display: "flex", justifyContent: "space-between",
          fontSize: 12, color: "var(--text3)", marginBottom: 20,
        }}>
          <span>Price: <strong style={{ color: "var(--text)" }}>${price.toFixed(2)}</strong></span>
          <span>Est. total: <strong style={{ color: "var(--text)" }}>${total.toFixed(2)}</strong></span>
        </div>

        {gate.notice}

        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-ghost" onClick={onClose} style={{ flex: 1 }} disabled={loading}>
            Cancel
          </button>
          <button
            className={`btn ${isBuy ? "btn-primary" : ""}`}
            style={{ flex: 1, background: !isBuy ? "var(--red)" : undefined }}
            onClick={submit}
            disabled={loading || !gate.allowed}
          >
            {loading ? "Placing…" : `${isBuy ? "Buy" : "Sell"} (${mode.label})`}
          </button>
        </div>
      </div>
    </div>
  );
}


// ── Data shapes ───────────────────────────────────────────────────────────────

interface DiscoveryResult {
  top_picks:  DiscoveryPick[];
  summary:    string;
  candidates: number;
  screened:   number;
  compliant:  number;
  timings?:   Record<string, number>;
  run_at:     string;
}

interface ScanRow {
  symbol:       string;
  sector:       string;
  industry:     string;
  price:        number;
  change_pct:   number;
  volume:       number;
  volume_ratio: number | null;
  momentum:     number;
  halal_status: "compliant" | "doubtful" | "non_compliant" | "unknown" | "unscreened";
  halal_notes:  string;
}

interface ScanResult {
  rows:      ScanRow[];
  sectors:   string[];
  screening: { running: boolean; done: number; total: number };
  run_at:    string;
}

// ── Filters + sorting ─────────────────────────────────────────────────────────

type Move = "any" | "up" | "down" | "up2" | "down2";
type HalalFilter = "compliant" | "doubtful" | "all";
type SortKey = "symbol" | "sector" | "price" | "change_pct" | "volume_ratio" | "momentum";

interface Filters {
  search:      string;
  sectors:     string[];
  minPrice:    string;
  maxPrice:    string;
  move:        Move;
  minVolRatio: number;
  halal:       HalalFilter;
}

const DEFAULT_FILTERS: Filters = {
  search: "", sectors: [], minPrice: "10", maxPrice: "", move: "any", minVolRatio: 0, halal: "compliant",
};

const FILTERS_KEY = "tradim.discover.filters";

function loadFilters(): Filters {
  try {
    const saved = localStorage.getItem(FILTERS_KEY);
    return saved ? { ...DEFAULT_FILTERS, ...JSON.parse(saved) } : DEFAULT_FILTERS;
  } catch {
    return DEFAULT_FILTERS;
  }
}

/** Every filter except halal status — shared by the table and the AI run. */
function passesMarketFilters(r: ScanRow, f: Filters): boolean {
  const q = f.search.trim().toUpperCase();
  if (q && !r.symbol.includes(q) && !r.industry.toUpperCase().includes(q)) return false;
  if (f.sectors.length && !f.sectors.includes(r.sector)) return false;
  const min = parseFloat(f.minPrice), max = parseFloat(f.maxPrice);
  if (!isNaN(min) && r.price < min) return false;
  if (!isNaN(max) && r.price > max) return false;
  if (f.move === "up" && r.change_pct <= 0) return false;
  if (f.move === "down" && r.change_pct >= 0) return false;
  if (f.move === "up2" && r.change_pct < 2) return false;
  if (f.move === "down2" && r.change_pct > -2) return false;
  if (f.minVolRatio && (r.volume_ratio ?? 0) < f.minVolRatio) return false;
  return true;
}

function passesHalalFilter(r: ScanRow, halal: HalalFilter): boolean {
  if (halal === "all") return true;
  if (r.halal_status === "compliant") return true;
  return halal === "doubtful" && r.halal_status === "doubtful";
}

const HALAL_BADGE: Record<ScanRow["halal_status"], [string, string]> = {
  compliant:     ["badge-green", "halal ✓"],
  doubtful:      ["badge-amber", "doubtful"],
  non_compliant: ["badge-red", "not halal"],
  unknown:       ["badge-muted", "unknown"],
  unscreened:    ["badge-muted", "screening…"],
};

const selectStyle: React.CSSProperties = {
  background: "var(--bg3)", border: "1px solid var(--border2)", color: "var(--text)",
  borderRadius: "var(--radius)", padding: "7px 10px", fontFamily: "var(--mono)", fontSize: 12, cursor: "pointer",
};

const pct = (v: number) => `${v >= 0 ? "▲" : "▼"} ${Math.abs(v).toFixed(2)}%`;

function timeAgo(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  return hours < 24 ? `${hours} h ago` : new Date(iso).toLocaleDateString();
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function DiscoverPage() {
  const mode = useTradingMode();
  const [tab, setTab]             = useState<"scan" | "picks">("scan");
  const [scan, setScan]           = useState<ScanResult | null>(null);
  const [scanError, setScanError] = useState("");
  const [filters, setFilters]     = useState<Filters>(DEFAULT_FILTERS);
  const [sort, setSort]           = useState<{ key: SortKey; desc: boolean }>({ key: "momentum", desc: true });

  const [ai, setAi]               = useState<DiscoveryResult | null>(null);
  const [aiRunning, setAiRunning] = useState(false);
  const [elapsed, setElapsed]     = useState(0);
  const [topN, setTopN]           = useState(10);
  const [skipEarnings, setSkipEarnings] = useState(true);
  const [pickSort, setPickSort]   = useState<"rank" | "confidence" | "price" | "change_pct" | "symbol">("rank");
  const [pickSignal, setPickSignal] = useState<"all" | "buy" | "watch" | "avoid">("all");
  const [minConfidence, setMinConfidence] = useState(0);

  const [toast, setToast]         = useState("");
  const [tradeModal, setTradeModal] = useState<{ symbol: string; price: number; side: "buy"|"sell"; confidence?: number } | null>(null);
  const showToast = (msg: string) => { setToast(msg); setTimeout(() => setToast(""), 3000); };

  const update = (patch: Partial<Filters>) => setFilters(f => {
    const next = { ...f, ...patch };
    try { localStorage.setItem(FILTERS_KEY, JSON.stringify(next)); } catch { /* storage unavailable */ }
    return next;
  });

  const loadScan = async () => {
    try {
      const res = await authFetch(`${API_URL}/api/discover/scan`);
      if (!res.ok) throw new Error(`Scan failed (${res.status})`);
      setScan(await res.json());
      setScanError("");
    } catch (e: unknown) {
      setScanError(e instanceof Error ? e.message : "Scan failed");
    }
  };

  useEffect(() => {
    setFilters(loadFilters());
    loadScan();
    authFetch(`${API_URL}/api/discover/latest`)
      .then(r => (r.ok ? r.json() : null))
      .then((latest: DiscoveryResult | null) => { if (latest) { setAi(latest); setTab("picks"); } })
      .catch(() => {});
  }, []);

  // While the background screen is running, refresh halal statuses.
  useEffect(() => {
    if (!scan?.screening.running) return;
    const id = setTimeout(loadScan, 5000);
    return () => clearTimeout(id);
  }, [scan]);

  useEffect(() => {
    if (!aiRunning) return;
    const started = Date.now();
    const id = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(id);
  }, [aiRunning]);

  const marketMatches = useMemo(
    () => (scan?.rows ?? []).filter(r => passesMarketFilters(r, filters)),
    [scan, filters],
  );

  const rows = useMemo(() => {
    const list = marketMatches.filter(r => passesHalalFilter(r, filters.halal));
    const dir = sort.desc ? -1 : 1;
    return [...list].sort((a, b) => {
      const av = a[sort.key] ?? -Infinity, bv = b[sort.key] ?? -Infinity;
      return (typeof av === "string" ? av.localeCompare(bv as string) : (av as number) - (bv as number)) * dir;
    });
  }, [marketMatches, filters.halal, sort]);

  // The AI run screens anything unscreened itself, so those go along too.
  const aiSymbols = useMemo(
    () => marketMatches
      .filter(r => r.halal_status === "compliant" || r.halal_status === "unscreened"
        || (filters.halal !== "compliant" && r.halal_status === "doubtful"))
      .map(r => r.symbol),
    [marketMatches, filters.halal],
  );

  const runAi = async () => {
    if (!aiSymbols.length) { showToast("No stocks match these filters"); return; }
    setAiRunning(true);
    setElapsed(0);
    try {
      const res = await authFetch(`${API_URL}/api/discover/run`, {
        method: "POST",
        body: JSON.stringify({
          symbols: aiSymbols,
          top_n: topN,
          include_doubtful: filters.halal !== "compliant",
          exclude_earnings_days: skipEarnings ? 5 : null,
        }),
      });
      if (!res.ok) throw new Error(`AI discovery failed (${res.status})`);
      setAi(await res.json());
      setTab("picks");
      loadScan();  // the run screened some stocks; refresh their badges
    } catch (e: unknown) {
      showToast(e instanceof Error ? e.message : "AI discovery failed");
    } finally {
      setAiRunning(false);
    }
  };

  // The page filters (sector, price, move, volume, search) narrow the picks
  // too, judged on today's scan data where there is a row for the stock.
  const scanRows = useMemo(() => new Map((scan?.rows ?? []).map(r => [r.symbol, r])), [scan]);
  const picksMatchingFilters = useMemo(() => (ai?.top_picks ?? []).filter(p => {
    const row = scanRows.get(p.symbol);
    return passesMarketFilters(row ?? {
      symbol: p.symbol, sector: p.sector ?? "", industry: "", price: p.price, change_pct: p.change_pct,
      volume: 0, volume_ratio: null, momentum: p.momentum ?? 0, halal_status: "compliant", halal_notes: "",
    }, filters);
  }), [ai, scanRows, filters]);

  const picks = useMemo(() => {
    const list = picksMatchingFilters.filter(p =>
      (pickSignal === "all" || p.signal === pickSignal) && (p.confidence ?? 0) * 100 >= minConfidence);
    if (pickSort === "rank") return list;
    return [...list].sort((a, b) =>
      pickSort === "symbol" ? a.symbol.localeCompare(b.symbol)
        : pickSort === "price" ? a.price - b.price
          : (b[pickSort] ?? 0) - (a[pickSort] ?? 0));
  }, [picksMatchingFilters, pickSort, pickSignal, minConfidence]);

  const filtersActive = JSON.stringify(filters) !== JSON.stringify(DEFAULT_FILTERS);

  const sortHeader = (key: SortKey, label: string, align: "left" | "right" = "right") => (
    <th
      style={{ textAlign: align, cursor: "pointer", userSelect: "none", color: sort.key === key ? "var(--text)" : undefined }}
      onClick={() => setSort(s => ({ key, desc: s.key === key ? !s.desc : key !== "symbol" && key !== "sector" }))}
    >
      {label}{sort.key === key ? (sort.desc ? " ↓" : " ↑") : ""}
    </th>
  );

  return (
    <div>
      {/* Header */}
      <div className="page-header" style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 16 }}>
        <div>
          <h1 className="page-title">Discover</h1>
          <p className="page-sub">
            {scan ? `${scan.rows.length} stocks scanned · ${rows.length} match your filters` : "Scanning the halal universe…"}
            {scan?.screening.running && ` · halal screening ${scan.screening.done}/${scan.screening.total} in background`}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", justifyContent: "flex-end" }}>
          <select value={topN} onChange={e => setTopN(Number(e.target.value))} style={selectStyle} disabled={aiRunning}>
            {[5, 10, 15, 20].map(n => <option key={n} value={n}>Top {n}</option>)}
          </select>
          <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12, color: "var(--text2)", cursor: "pointer" }}>
            <input type="checkbox" checked={skipEarnings} onChange={e => setSkipEarnings(e.target.checked)} disabled={aiRunning} />
            Skip earnings ≤5 days
          </label>
          <button className="btn btn-primary" onClick={runAi} disabled={aiRunning || !scan}>
            {aiRunning ? `Analysing… ${elapsed}s` : `⚡ AI picks from ${aiSymbols.length} stocks`}
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="card" style={{ marginBottom: 16, padding: "14px 16px" }}>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          <input className="input" placeholder="Search symbol or industry" value={filters.search}
                 onChange={e => update({ search: e.target.value })} style={{ width: 200 }} />
          <span style={{ fontSize: 12, color: "var(--text3)", fontFamily: "var(--mono)" }}>Price $</span>
          <input className="input" type="number" min="0" placeholder="min" value={filters.minPrice}
                 onChange={e => update({ minPrice: e.target.value })} style={{ width: 80 }} />
          <span style={{ color: "var(--text3)" }}>–</span>
          <input className="input" type="number" min="0" placeholder="max" value={filters.maxPrice}
                 onChange={e => update({ maxPrice: e.target.value })} style={{ width: 80 }} />
          <select value={filters.move} onChange={e => update({ move: e.target.value as Move })} style={selectStyle}>
            <option value="any">Any move today</option>
            <option value="up">Up today</option>
            <option value="down">Down today</option>
            <option value="up2">Up 2%+</option>
            <option value="down2">Down 2%+</option>
          </select>
          <select value={filters.minVolRatio} onChange={e => update({ minVolRatio: Number(e.target.value) })} style={selectStyle}>
            <option value={0}>Any volume</option>
            <option value={1}>Volume ≥ yesterday</option>
            <option value={1.5}>Volume ≥ 1.5× yesterday</option>
            <option value={2}>Volume ≥ 2× yesterday</option>
          </select>
          <select value={filters.halal} onChange={e => update({ halal: e.target.value as HalalFilter })} style={selectStyle}>
            <option value="compliant">Halal only</option>
            <option value="doubtful">Halal + doubtful</option>
            <option value="all">All, incl. not halal</option>
          </select>
          {filtersActive && (
            <button className="btn btn-ghost" style={{ fontSize: 11, padding: "5px 10px" }}
                    onClick={() => update(DEFAULT_FILTERS)}>Reset</button>
          )}
        </div>
        {scan && (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 }}>
            {scan.sectors.map(sector => {
              const on = filters.sectors.includes(sector);
              return (
                <button key={sector}
                  onClick={() => update({ sectors: on ? filters.sectors.filter(s => s !== sector) : [...filters.sectors, sector] })}
                  style={{
                    fontFamily: "var(--mono)", fontSize: 11, padding: "4px 10px", borderRadius: 999, cursor: "pointer",
                    border: `1px solid ${on ? "var(--green)" : "var(--border2)"}`,
                    background: on ? "var(--green-dim)" : "transparent",
                    color: on ? "var(--green)" : "var(--text2)",
                  }}>
                  {sector}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Tabs */}
      <div style={{ display: "flex", gap: 4, marginBottom: 16, borderBottom: "1px solid var(--border)" }}>
        {([["scan", `Market scan (${rows.length})`], ["picks", `AI picks${ai ? ` (${picks.length})` : ""}`]] as const).map(([key, label]) => (
          <button key={key} onClick={() => setTab(key)}
            style={{
              background: "none", border: "none", cursor: "pointer", padding: "8px 14px",
              fontFamily: "var(--mono)", fontSize: 12,
              color: tab === key ? "var(--text)" : "var(--text3)",
              borderBottom: `2px solid ${tab === key ? "var(--green)" : "transparent"}`,
            }}>
            {label}
          </button>
        ))}
      </div>

      {tab === "scan" && (
        scanError ? (
          <div className="card" style={{ padding: 32, textAlign: "center" }}>
            <p style={{ color: "var(--red)", fontFamily: "var(--mono)", fontSize: 13, marginBottom: 12 }}>{scanError}</p>
            <button className="btn btn-ghost" onClick={loadScan}>Try again</button>
          </div>
        ) : !scan ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {[0, 1, 2, 3, 4, 5].map(i => <div key={i} className="skeleton" style={{ height: 40 }} />)}
          </div>
        ) : (
          <div className="card" style={{ padding: 0, overflowX: "auto" }}>
            <table className="table">
              <thead>
                <tr>
                  {sortHeader("symbol", "Symbol", "left")}
                  {sortHeader("sector", "Sector", "left")}
                  {sortHeader("price", "Price")}
                  {sortHeader("change_pct", "Today")}
                  {sortHeader("volume_ratio", "Vol vs yday")}
                  {sortHeader("momentum", "Momentum")}
                  <th>Halal</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr><td colSpan={8} style={{ textAlign: "center", padding: 32, color: "var(--text3)", fontFamily: "var(--mono)", fontSize: 12 }}>
                    No stocks match these filters.
                  </td></tr>
                )}
                {rows.map(r => {
                  const [badgeClass, badgeText] = HALAL_BADGE[r.halal_status] ?? HALAL_BADGE.unknown;
                  return (
                    <tr key={r.symbol}>
                      <td>
                        <div style={{ fontFamily: "var(--mono)", fontWeight: 500 }}>{r.symbol}</div>
                        {r.industry && <div style={{ fontSize: 11, color: "var(--text3)" }}>{r.industry}</div>}
                      </td>
                      <td style={{ fontSize: 12, color: "var(--text2)" }}>{r.sector}</td>
                      <td style={{ textAlign: "right", fontFamily: "var(--mono)", whiteSpace: "nowrap" }}>${r.price.toFixed(2)}</td>
                      <td style={{ textAlign: "right", fontFamily: "var(--mono)", fontSize: 12, whiteSpace: "nowrap", color: r.change_pct >= 0 ? "var(--green)" : "var(--red)" }}>
                        {pct(r.change_pct)}
                      </td>
                      <td style={{ textAlign: "right", fontFamily: "var(--mono)", fontSize: 12, color: "var(--text2)" }}>
                        {r.volume_ratio != null ? `${r.volume_ratio.toFixed(2)}×` : "—"}
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <div className="conf-bar" style={{ width: 60, marginLeft: "auto" }}>
                          <div className="conf-fill" style={{ width: `${r.momentum * 100}%`, background: "var(--blue)" }} />
                        </div>
                      </td>
                      <td style={{ whiteSpace: "nowrap" }}><span className={`badge ${badgeClass}`} title={r.halal_notes}>{badgeText}</span></td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                        <button className="btn btn-ghost" style={{ fontSize: 11, padding: "4px 8px" }}
                                onClick={() => addToWatchlist(r.symbol, showToast)}>+ Watch</button>{" "}
                        {r.halal_status === "compliant" && (
                          <button className="btn btn-primary" style={{ fontSize: 11, padding: "4px 8px" }}
                                  onClick={() => setTradeModal({ symbol: r.symbol, price: r.price, side: "buy" })}>
                            Buy
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )
      )}

      {tab === "picks" && (
        !ai ? (
          <div className="card" style={{ textAlign: "center", padding: 48 }}>
            <p style={{ color: "var(--text3)", fontFamily: "var(--mono)", fontSize: 13 }}>
              No AI picks yet. Narrow the list with the filters, then click <strong style={{ color: "var(--text)" }}>AI picks</strong>.
              Claude ranks the 20 strongest halal stocks that match.
            </p>
          </div>
        ) : (
          <>
            <div className="card" style={{ marginBottom: 16 }}>
              <div className="card-header">
                <span className="card-title">Market overview</span>
                <span
                  style={{ fontFamily: "var(--mono)", fontSize: 10, color: "var(--text3)" }}
                  title={ai.timings ? Object.entries(ai.timings).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}s`).join("\n") : undefined}
                >
                  {timeAgo(ai.run_at)}{ai.timings?.total != null && ` · took ${Math.round(ai.timings.total)}s`}
                </span>
              </div>
              {ai.summary && <p style={{ fontSize: 13, color: "var(--text2)", lineHeight: 1.75 }}>{ai.summary}</p>}
              <div style={{ display: "flex", gap: 16, marginTop: 12, fontFamily: "var(--mono)", fontSize: 12, color: "var(--text3)", flexWrap: "wrap" }}>
                <span><span style={{ color: "var(--text)" }}>{ai.candidates}</span> candidates</span>
                <span><span style={{ color: "var(--text)" }}>{ai.screened}</span> checked for halal</span>
                <span><span style={{ color: "var(--green)" }}>{ai.compliant}</span> sent to Claude</span>
              </div>
            </div>

            <div style={{ display: "flex", gap: 8, marginBottom: 12, alignItems: "center", flexWrap: "wrap" }}>
              <select value={pickSort} onChange={e => setPickSort(e.target.value as typeof pickSort)} style={selectStyle}>
                <option value="rank">Claude&apos;s ranking</option>
                <option value="confidence">Confidence</option>
                <option value="change_pct">Today&apos;s move</option>
                <option value="price">Price (low → high)</option>
                <option value="symbol">Symbol</option>
              </select>
              <select value={pickSignal} onChange={e => setPickSignal(e.target.value as typeof pickSignal)} style={selectStyle}>
                <option value="all">All signals</option>
                <option value="buy">Buy</option>
                <option value="watch">Watch</option>
                <option value="avoid">Avoid</option>
              </select>
              <select value={minConfidence} onChange={e => setMinConfidence(Number(e.target.value))} style={selectStyle}>
                <option value={0}>Any confidence</option>
                <option value={65}>65%+ (tradeable)</option>
                <option value={75}>75%+</option>
                <option value={85}>85%+</option>
              </select>
            </div>

            {picks.length < ai.top_picks.length && (
              <p style={{ fontFamily: "var(--mono)", fontSize: 12, color: "var(--text3)", marginBottom: 12 }}>
                Showing {picks.length} of {ai.top_picks.length} picks: the rest don&apos;t match your filters.
                {picks.length === 0 && " Run AI picks again to analyse stocks that do."}
              </p>
            )}

            {picks.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {picks.map(pick => (
                  <PickCard key={pick.symbol} pick={pick} rank={ai.top_picks.indexOf(pick) + 1}
                            buyLabel={`Buy (${mode.label})`}
                            onWatch={() => addToWatchlist(pick.symbol, showToast)}
                            onBuy={() => setTradeModal({ symbol: pick.symbol, price: pick.price || 0, side: "buy", confidence: pick.confidence })} />
                ))}
              </div>
            )}
          </>
        )
      )}

      {toast && <div className="toast">{toast}</div>}

      {tradeModal && (
        <TradeModal
          symbol={tradeModal.symbol}
          price={tradeModal.price}
          side={tradeModal.side}
          confidence={tradeModal.confidence}
          onClose={() => setTradeModal(null)}
          showToast={showToast}
        />
      )}
    </div>
  );
}

// ── Pick card ─────────────────────────────────────────────────────────────────

const signalColor: Record<string, string> = { buy: "var(--green)", watch: "var(--amber)", avoid: "var(--red)" };
const signalBadgeClass: Record<string, string> = { buy: "badge-green", watch: "badge-amber", avoid: "badge-red" };

function PickCard({ pick, rank, buyLabel, onWatch, onBuy }: {
  pick: DiscoveryPick; rank: number; buyLabel: string; onWatch: () => void; onBuy: () => void;
}) {
  const facts = [
    pick.sector,
    pick.rsi != null ? `RSI ${pick.rsi.toFixed(0)}` : null,
    pick.earnings_days != null ? `earnings in ${pick.earnings_days}d` : null,
  ].filter(Boolean);

  return (
    <div className="card" style={{ borderLeft: `3px solid ${signalColor[pick.signal] || "var(--text3)"}`, padding: "20px 24px" }}>
      <div style={{ display: "flex", alignItems: "flex-start", gap: 16 }}>
        <div style={{
          fontFamily: "var(--mono)", fontSize: 11, color: "var(--text3)", background: "var(--bg3)",
          borderRadius: "var(--radius)", padding: "4px 8px", flexShrink: 0, marginTop: 2,
        }}>
          #{rank}
        </div>

        <div style={{ flex: 1 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
            <span style={{ fontFamily: "var(--mono)", fontWeight: 500, fontSize: 20 }}>{pick.symbol}</span>
            <span className={`badge ${signalBadgeClass[pick.signal] || "badge-muted"}`}>{pick.signal}</span>
            <span className="badge badge-green">halal ✓</span>
            <span style={{ fontFamily: "var(--mono)", fontSize: 12, color: pick.change_pct >= 0 ? "var(--green)" : "var(--red)" }}>
              {pct(pick.change_pct)}
            </span>
            {facts.length > 0 && (
              <span style={{ fontFamily: "var(--mono)", fontSize: 11, color: "var(--text3)" }}>· {facts.join(" · ")}</span>
            )}
          </div>

          <p style={{ fontSize: 13, color: "var(--text2)", lineHeight: 1.65, marginBottom: 12 }}>{pick.reasoning}</p>

          <div className="grid-2" style={{ gap: 12, marginBottom: 12 }}>
            {pick.catalysts?.length > 0 && (
              <div style={{ background: "var(--green-dim)", borderRadius: "var(--radius)", padding: "10px 12px" }}>
                <div style={{ fontFamily: "var(--mono)", fontSize: 10, color: "var(--green)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6 }}>
                  Catalysts
                </div>
                {pick.catalysts.map((c, i) => (
                  <div key={i} style={{ fontSize: 12, color: "var(--text2)", marginBottom: 3 }}>↑ {c}</div>
                ))}
              </div>
            )}
            {pick.risks?.length > 0 && (
              <div style={{ background: "var(--red-dim)", borderRadius: "var(--radius)", padding: "10px 12px" }}>
                <div style={{ fontFamily: "var(--mono)", fontSize: 10, color: "var(--red)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6 }}>
                  Risks
                </div>
                {pick.risks.map((r, i) => (
                  <div key={i} style={{ fontSize: 12, color: "var(--text2)", marginBottom: 3 }}>↓ {r}</div>
                ))}
              </div>
            )}
          </div>

          {pick.suggested_action && (
            <div style={{ background: "var(--bg3)", borderRadius: "var(--radius)", padding: "8px 12px", borderLeft: "2px solid var(--border2)" }}>
              <span style={{ fontFamily: "var(--mono)", fontSize: 10, color: "var(--text3)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                Suggested action:{" "}
              </span>
              <span style={{ fontSize: 12, color: "var(--text2)" }}>{pick.suggested_action}</span>
            </div>
          )}
        </div>

        <div style={{ textAlign: "right", flexShrink: 0 }}>
          <div style={{ fontFamily: "var(--mono)", fontSize: 22, fontWeight: 500, marginBottom: 4 }}>
            ${pick.price.toFixed(2)}
          </div>
          {pick.confidence != null && (
            <div>
              <div style={{ fontFamily: "var(--mono)", fontSize: 28, fontWeight: 500, color: signalColor[pick.signal] || "var(--text)", lineHeight: 1 }}>
                {(pick.confidence * 100).toFixed(0)}
                <span style={{ fontSize: 13, color: "var(--text3)" }}>%</span>
              </div>
              <div style={{ fontSize: 10, color: "var(--text3)", textTransform: "uppercase", letterSpacing: "0.06em", marginTop: 2 }}>
                confidence
              </div>
              <div className="conf-bar" style={{ marginTop: 6, width: 60, marginLeft: "auto" }}>
                <div className="conf-fill" style={{ width: `${pick.confidence * 100}%`, background: signalColor[pick.signal] || "var(--text3)" }} />
              </div>
            </div>
          )}
          <button className="btn btn-ghost" style={{ marginTop: 12, fontSize: 11, padding: "5px 10px" }} onClick={onWatch}>
            + Watchlist
          </button>
          <button className="btn btn-primary" style={{ marginTop: 8, fontSize: 11, padding: "5px 10px", display: "block", width: "100%" }} onClick={onBuy}>
            {buyLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

async function addToWatchlist(symbol: string, showToast: (msg: string) => void) {
  try {
    const res = await authFetch(`${API_URL}/api/watchlist`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol }),
    });
    if (res.status === 409) { showToast(`${symbol} already on watchlist`); return; }
    if (!res.ok) {
      const err = await res.json();
      showToast(err.detail || `Failed to add ${symbol}`);
      return;
    }
    showToast(`✓ ${symbol} added to watchlist`);
  } catch {
    showToast(`Failed to add ${symbol}`);
  }
}
