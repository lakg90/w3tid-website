import { NextResponse } from "next/server";
import { HOLDINGS, INCEPTION, CONTRIBUTED_CAPITAL } from "@/lib/portfolio";

export const revalidate = 60;

export type PortfolioAsset = {
  symbol: string; name: string; category: string; color: string;
  units: number; avgBuy: number;
  price: number | null; change24h: number | null;
  value: number | null; costBasis: number;
  gainLoss: number | null; returnPct: number | null;
  weight: number | null;
};

export type PortfolioData = {
  assets: PortfolioAsset[];
  total_value: number | null;
  total_cost: number;            // capital contributed
  realised_gains: number;        // book cost minus contributed capital
  deployed_value: number | null;
  deployed_cost: number;
  total_return_pct: number | null;
  invested_return_pct: number | null;
  cash_weight: number | null;
  day_change_value: number | null;   // 24h $ change of the deployed book
  fund_index: number | null;          // indexed to 100 at inception
  btc_index: number | null;
  btc_price: number | null;
  updated_at: string;
  stale?: boolean;
};

// ── WHY THE KEY, AND WHY THE FALLBACK — 2026-09-29 ──────────────────────────
// The page went blank-dashes in production because CoinGecko stopped serving
// UNKEYED requests: api.coingecko.com now answers curl-shaped and datacenter
// traffic with a CloudFront 403, so this route's price lookup returned {} and
// every derived figure nulled out. The fix is their free Demo tier — the
// `x-cg-demo-api-key` header below (30 req/min; this route needs one call a
// minute). Set COINGECKO_DEMO_KEY in Vercel. Without it the code still tries
// unkeyed rather than refusing, so a future policy loosening heals on its own.
//
// ⚠️ LAST-GOOD PRICES, NOT NULLS, ON A BLIP. A fund page whose every figure is
// "—" reads as "the fund is down", which is worse than a price a few minutes
// stale. One transient 403/timeout used to blank the whole page for the cache
// window; now the previous successful fetch keeps serving, with `stale` set so
// the UI could say so if it ever wants to. Module scope survives between
// invocations on a warm serverless instance and costs nothing on a cold one —
// a cold start with a dead API still shows dashes, which is then the truth.
let lastGood: { prices: Record<string, { usd: number; usd_24h_change: number }>; at: number } | null = null;

export async function GET() {
  const ids = HOLDINGS.map((h) => h.coingeckoId).filter((x): x is string => !!x);
  let prices: Record<string, { usd: number; usd_24h_change: number }> = {};
  let stale = false;
  try {
    const key = process.env.COINGECKO_DEMO_KEY?.trim();
    const res = await fetch(
      `https://api.coingecko.com/api/v3/simple/price?ids=${ids.join(",")}&vs_currencies=usd&include_24hr_change=true`,
      {
        headers: key ? { "x-cg-demo-api-key": key } : undefined,
        next: { revalidate: 60 },
      }
    );
    if (res.ok) prices = await res.json();
  } catch { /* fall through */ }
  if (Object.keys(prices).length) {
    lastGood = { prices, at: Date.now() };
  } else if (lastGood && Date.now() - lastGood.at < 60 * 60 * 1000) {
    prices = lastGood.prices;
    stale = true;
  }

  const assets: PortfolioAsset[] = HOLDINGS.map((h) => {
    const px = h.coingeckoId ? prices[h.coingeckoId]?.usd ?? null : 1;
    const chg = h.coingeckoId ? prices[h.coingeckoId]?.usd_24h_change ?? null : 0;
    const costBasis = h.units * h.avgBuy;
    const value = px != null ? h.units * px : null;
    const gainLoss = value != null ? value - costBasis : null;
    const returnPct = px != null && h.avgBuy > 0 ? (px / h.avgBuy - 1) * 100 : null;
    return {
      symbol: h.symbol, name: h.name, category: h.category, color: h.color,
      units: h.units, avgBuy: h.avgBuy,
      price: px, change24h: chg,
      value, costBasis, gainLoss, returnPct, weight: null,
    };
  });

  const total_value = assets.every((a) => a.value != null)
    ? assets.reduce((s, a) => s + (a.value ?? 0), 0) : null;
  // Cost basis is capital contributed, not the sum of the lines: the cash line
  // carries realised trade gains, which are a return, not an investment.
  const book_cost = assets.reduce((s, a) => s + a.costBasis, 0);
  const total_cost = CONTRIBUTED_CAPITAL;
  const realised_gains = book_cost - total_cost;

  const deployed = assets.filter((a) => a.category !== "Reserve");
  const deployed_value = deployed.every((a) => a.value != null)
    ? deployed.reduce((s, a) => s + (a.value ?? 0), 0) : null;
  const deployed_cost = deployed.reduce((s, a) => s + a.costBasis, 0);

  // weights
  if (total_value && total_value > 0) {
    for (const a of assets) a.weight = a.value != null ? (a.value / total_value) * 100 : null;
  }

  const cashAsset = assets.find((a) => a.category === "Reserve");
  const day_change_value = deployed.every((a) => a.value != null && a.change24h != null)
    ? deployed.reduce((s, a) => s + (a.value ?? 0) * (a.change24h ?? 0) / 100, 0) : null;

  const btc = assets.find((a) => a.symbol === "BTC");

  const data: PortfolioData = {
    assets,
    total_value,
    total_cost,
    realised_gains,
    deployed_value,
    deployed_cost,
    total_return_pct:    total_value != null && total_cost > 0 ? (total_value / total_cost - 1) * 100 : null,
    invested_return_pct: deployed_value != null && deployed_cost > 0 ? (deployed_value / deployed_cost - 1) * 100 : null,
    cash_weight:         cashAsset?.weight ?? null,
    day_change_value,
    fund_index:          total_value != null && total_cost > 0 ? (total_value / total_cost) * 100 : null,
    btc_index:           btc?.price != null ? (btc.price / INCEPTION.btcPrice) * 100 : null,
    btc_price:           btc?.price ?? null,
    updated_at:          new Date().toISOString(), stale,
  };

  return NextResponse.json(data);
}
