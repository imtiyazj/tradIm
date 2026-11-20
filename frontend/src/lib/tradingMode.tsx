"use client";
import { useEffect, useState } from "react";
import { api, HealthResponse } from "@/lib/api";

// Trading mode comes from the backend (/health), never from the frontend's own
// config — the backend's ALPACA_BASE_URL is what decides where orders go.

export interface TradingMode {
  loaded:      boolean;
  isLive:      boolean;
  /** False when the backend is live but LIVE_TRADING_ENABLED isn't set. */
  canTrade:    boolean;
  environment: string;
  /** "Paper" | "LIVE" — for button and toast text. */
  label:       string;
}

let cached: Promise<HealthResponse> | null = null;

export function useTradingMode(): TradingMode {
  const [health, setHealth] = useState<HealthResponse | null>(null);

  useEffect(() => {
    if (!cached) cached = api.health().catch(err => { cached = null; throw err; });
    let alive = true;
    cached.then(h => { if (alive) setHealth(h); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  const isLive = health?.alpaca_mode === "live";
  return {
    loaded:      !!health,
    isLive,
    canTrade:    !!health && (!isLive || health.live_trading_enabled),
    environment: health?.environment ?? "",
    label:       isLive ? "LIVE" : "Paper",
  };
}

/** Small PAPER / LIVE pill for the sidebar and page headers. */
export function TradingModeBadge() {
  const mode = useTradingMode();
  if (!mode.loaded) return null;
  return (
    <span
      className={`badge ${mode.isLive ? "badge-red" : "badge-amber"}`}
      title={mode.isLive ? "Orders use real money" : "Orders are simulated — no real money"}
    >
      {mode.isLive ? "● LIVE · real money" : "● PAPER"}
    </span>
  );
}

/**
 * Notice + acknowledgement shown inside order modals. In live mode the order
 * button stays disabled until the user ticks the real-money checkbox.
 * Returns whether the order may be submitted.
 */
export function useOrderGate(mode: TradingMode, total: number) {
  const [ack, setAck] = useState(false);
  const allowed = mode.canTrade && (!mode.isLive || ack);

  const notice = !mode.loaded ? null : !mode.canTrade ? (
    <div style={liveBox}>
      Live trading is disabled on the server. Set <code>LIVE_TRADING_ENABLED=true</code> on
      the production backend to place real-money orders.
    </div>
  ) : mode.isLive ? (
    <label style={{ ...liveBox, display: "flex", gap: 8, alignItems: "flex-start", cursor: "pointer" }}>
      <input type="checkbox" checked={ack} onChange={e => setAck(e.target.checked)} style={{ marginTop: 2 }} />
      <span>
        <strong>LIVE order — real money.</strong> I understand this places a real order
        of about ${total.toFixed(2)} on my Alpaca brokerage account.
      </span>
    </label>
  ) : null;

  return { allowed, notice };
}

const liveBox: React.CSSProperties = {
  background: "var(--red-dim)",
  border: "1px solid var(--red)",
  borderRadius: "var(--radius)",
  color: "var(--text)",
  fontSize: 12,
  lineHeight: 1.5,
  padding: "10px 12px",
  marginBottom: 14,
};
