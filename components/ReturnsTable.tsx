import { portfolioData } from '@/lib/data';

const cell = (v: number) => (
  <td
    className="text-right px-4 py-2.5"
    style={{ color: v > 0 ? '#15803d' : v < 0 ? '#dc2626' : '#8A847C' }}
  >
    {v > 0 ? '+' : ''}{v.toFixed(2)}%
  </td>
);

export default function ReturnsTable() {
  const rows = [...portfolioData].reverse();
  return (
    <div className="overflow-x-auto border border-border bg-surface">
      <table className="w-full min-w-[480px] text-sm">
        <thead>
          <tr className="border-b border-border text-[10px] uppercase tracking-widest text-ink-muted">
            <th className="text-left  font-medium px-4 py-3">Date</th>
            <th className="text-right font-medium px-4 py-3">Invested Portfolio</th>
            <th className="text-right font-medium px-4 py-3">Total Portfolio (w/ Cash)</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {rows.map(r => (
            <tr key={r.date} className="border-b border-border last:border-0">
              <td className="px-4 py-2.5 font-sans font-medium text-ink">{r.date}</td>
              {cell(r.invested)}
              {cell(r.total)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
