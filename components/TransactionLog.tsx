'use client';

import { useMemo, useState } from 'react';
import sheet from '@/lib/fund-sheet.json';

// Every dated row of the spreadsheet's Transaction List, synced by
// `npm run sync-sheet`. This replaced the returns log, which answered "what was
// the fund worth" — a question the charts above it already answer twice. This
// answers the one they do not: what did we actually DO, and when.

type Trade = {
  iso: string; date: string; kind: string; asset: string;
  counter: string | null; units: number | null; price: number | null;
  value: number | null; note: string | null;
};

const TRADES = (sheet.transactions as Trade[]) ?? [];

const usd = (n: number, dp = 0) =>
  `$${n.toLocaleString('en-US', { minimumFractionDigits: dp, maximumFractionDigits: dp })}`;

// A leg settled in another coin is a rotation, not a purchase — the fund did not
// deploy fresh capital, it changed its mind about what it already held.
const action = (t: Trade) =>
  t.kind === 'sell' ? (t.counter && t.counter !== 'USDT' ? 'ROTATE' : 'SELL') : 'BUY';

const PERIODS = [
  { key: 'all',  label: 'All time', days: null },
  { key: 'ytd',  label: '2026',     days: null },
  { key: '90',   label: '90 days',  days: 90 },
  { key: '30',   label: '30 days',  days: 30 },
] as const;

export default function TransactionLog() {
  const [period, setPeriod] = useState<string>('all');

  const shown = useMemo(() => {
    if (period === 'all') return TRADES;
    if (period === 'ytd') return TRADES.filter(t => t.iso >= '2026-01-01');
    const days = PERIODS.find(p => p.key === period)?.days;
    if (!days) return TRADES;
    const cutoff = new Date();
    cutoff.setUTCDate(cutoff.getUTCDate() - days);
    return TRADES.filter(t => t.iso >= cutoff.toISOString().slice(0, 10));
  }, [period]);

  // Newest first, grouped by day — the fund trades in bursts, so the day is the
  // unit that reads as a decision rather than a list of fills.
  const days = useMemo(() => {
    const by = new Map<string, Trade[]>();
    for (const t of [...shown].sort((a, b) => b.iso.localeCompare(a.iso))) {
      const bucket = by.get(t.iso);
      if (bucket) bucket.push(t);
      else by.set(t.iso, [t]);
    }
    return Array.from(by.entries());
  }, [shown]);

  const deployed = shown.filter(t => t.kind === 'buy').reduce((s, t) => s + (t.value ?? 0), 0);
  const assets = new Set(shown.map(t => t.asset)).size;

  return (
    <div>
      {/* Period filter + what the period contains */}
      <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
        <div className="flex gap-px bg-border border border-border">
          {PERIODS.map(p => (
            <button
              key={p.key}
              onClick={() => setPeriod(p.key)}
              aria-pressed={period === p.key}
              className={`px-4 py-2 text-[11px] font-sans uppercase tracking-widest transition-colors duration-150 ${
                period === p.key
                  ? 'bg-ink text-white'
                  : 'bg-surface text-ink-muted hover:text-ink hover:bg-surface-subtle'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="flex gap-7">
          {[
            { label: 'Transactions', value: String(shown.length) },
            { label: 'Capital Deployed', value: usd(deployed) },
            { label: 'Assets Touched', value: String(assets) },
          ].map(s => (
            <div key={s.label}>
              <p className="label-caps mb-1">{s.label}</p>
              <p className="font-sans font-semibold text-sm text-ink tabular-nums">{s.value}</p>
            </div>
          ))}
        </div>
      </div>

      <div className="border border-border bg-surface">
        {days.length === 0 && (
          <p className="px-5 py-8 text-sm font-sans text-ink-muted">No transactions in this period.</p>
        )}

        {days.map(([iso, trades]) => {
          const dayTotal = trades.reduce((s, t) => s + (t.kind === 'buy' ? (t.value ?? 0) : 0), 0);
          return (
            <div key={iso} className="border-b border-border last:border-0">
              {/* Day header */}
              <div className="flex items-baseline justify-between px-5 py-2.5 bg-surface-subtle border-b border-border">
                <p className="font-sans font-semibold text-xs text-ink tracking-tight">{trades[0].date}</p>
                <p className="text-[10px] font-sans text-ink-muted uppercase tracking-widest tabular-nums">
                  {trades.length} {trades.length === 1 ? 'trade' : 'trades'}
                  {dayTotal > 0 && <span className="text-ink-secondary"> · {usd(dayTotal)}</span>}
                </p>
              </div>

              {trades.map((t, i) => {
                const act = action(t);
                return (
                  <div
                    key={`${iso}-${t.asset}-${i}`}
                    className="grid grid-cols-[62px_1fr_auto] md:grid-cols-[62px_90px_1fr_auto] items-baseline gap-x-4 px-5 py-3 border-b border-border/60 last:border-0 text-sm"
                  >
                    <span
                      className={`text-[10px] font-sans font-medium uppercase tracking-widest ${
                        act === 'BUY' ? 'text-gold-dark' : 'text-ink-muted'
                      }`}
                    >
                      {act}
                    </span>

                    <span className="font-sans font-medium text-ink">
                      {t.asset}
                      {act === 'ROTATE' && <span className="text-ink-muted font-normal"> → {t.counter}</span>}
                    </span>

                    <span className="text-xs font-sans text-ink-muted tabular-nums col-span-1 md:col-auto">
                      {t.units != null
                        ? `${t.units.toLocaleString('en-US', { maximumFractionDigits: 8 })} @ ${t.price != null ? usd(t.price, 2) : '—'}`
                        : t.note ?? ''}
                    </span>

                    <span className="text-right font-sans font-medium text-ink tabular-nums">
                      {t.value != null ? usd(t.value, 2) : '—'}
                    </span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
}
