import sheet from "./fund-sheet.json";

// ── Fund holdings (positions) ─────────────────────────────────────────────────
// Units, average buy and cost come from the W3T Portfolio spreadsheet: update the
// sheet, run `npm run sync-sheet -- --write` (writes lib/fund-sheet.json). Don't
// edit numbers here. This file only adds what the sheet doesn't know — display
// name, category, CoinGecko price id and chart colour. Live prices and all derived
// metrics are computed by /api/portfolio.

export type Holding = {
  symbol:      string;
  name:        string;
  category:    "Blue Chip Crypto" | "Mid Cap" | "Commodity" | "Reserve";
  coingeckoId: string | null; // null = cash / stablecoin (price = $1)
  units:       number;
  avgBuy:      number;        // average purchase price (USD)
  color:       string;
};

// A new coin in the sheet needs an entry here; the sync script refuses until it has one.
const ASSET_META: Record<string, Omit<Holding, "symbol" | "units" | "avgBuy">> = {
  BTC:  { name: "Bitcoin",     category: "Blue Chip Crypto", coingeckoId: "bitcoin",  color: "#D4A017" },
  ETH:  { name: "Ethereum",    category: "Blue Chip Crypto", coingeckoId: "ethereum", color: "#8A847C" },
  XMR:  { name: "Monero",      category: "Mid Cap",          coingeckoId: "monero",   color: "#4A4540" },
  PAXG: { name: "PAX Gold",    category: "Commodity",        coingeckoId: "pax-gold", color: "#A07810" },
  CASH: { name: "Cash (USDT)", category: "Reserve",          coingeckoId: null,       color: "#C8C0B0" },
};

export const HOLDINGS: Holding[] = sheet.holdings.map((h) => {
  const meta = ASSET_META[h.symbol];
  if (!meta) {
    throw new Error(`lib/portfolio.ts: "${h.symbol}" is in fund-sheet.json but has no ASSET_META entry.`);
  }
  return { symbol: h.symbol, units: h.units, avgBuy: h.avgBuy, ...meta };
});

// Inception benchmark (from sheet) for indexed comparisons.
export const INCEPTION = { date: "Nov 2025", btcPrice: 109574 };
