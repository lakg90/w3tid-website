#!/usr/bin/env python3
"""Sync fund figures from the W3T Portfolio spreadsheet into lib/fund-sheet.json.

What it syncs — the two things the sheet actually holds:
  holdings  units, average buy and cost of every open position, plus cash
            (tab "W3T Portfolio") -> lib/portfolio.ts -> /api/portfolio (live values)
  returns   cumulative Invested / Total return at each valuation date
            (tab "Returns") -> lib/data.ts -> returns chart
  trades    every buy, sale and conversion, dated
            (tab "Transaction List") -> components/TransactionLog -> /fund activity

NOT in the sheet, so still edited by hand in lib/data.ts:
  indexedData (Fund vs BTC), monthlyReturnsBar, swingTrade, fundReports.

Usage:
  npm run sync-sheet                                # dry run: show what would change
  npm run sync-sheet -- --write                     # write lib/fund-sheet.json
  npm run sync-sheet -- --write --allow-removals    # also drop dates the sheet no longer has
  npm run sync-sheet -- --write --holdings-only     # positions + trades; leave the returns log alone
  npm run sync-sheet -- "path/to/Other Sheet.xlsx"  # use a specific file

Excel must have SAVED the sheet: this reads the last saved values, not what is on screen.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import sys
import warnings
from decimal import ROUND_HALF_UP, Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "lib", "fund-sheet.json")
PORTFOLIO_TS = os.path.join(ROOT, "lib", "portfolio.ts")

try:
    import openpyxl
    from openpyxl.utils import get_column_letter
except ImportError:
    sys.exit("openpyxl is not installed. Run: pip install openpyxl")

errors: list[str] = []
notes: list[str] = []


class SheetError(Exception):
    pass


# ── Locating things ───────────────────────────────────────────────────────────

def find_workbook(arg: str | None) -> str:
    if arg:
        if not os.path.exists(arg):
            sys.exit(f"No such file: {arg}")
        return arg
    files = [f for f in glob.glob(os.path.join(ROOT, "W3T Portfolio*.xlsx"))
             if not os.path.basename(f).startswith("~$")]
    if not files:
        sys.exit("No 'W3T Portfolio*.xlsx' in the project folder. Pass the path explicitly.")
    files.sort(key=os.path.getmtime, reverse=True)
    if len(files) > 1:
        notes.append(f"{len(files)} portfolio sheets found; using the most recently saved one.")
    return files[0]


def excel_has_it_open(path: str) -> bool:
    folder, name = os.path.split(path)
    return any(os.path.basename(lock)[2:] in (name, name[2:])
               for lock in glob.glob(os.path.join(folder, "~$*")))


def find(ws, text: str, exact: bool = True):
    """Locate a label cell. exact=False matches a row whose label merely STARTS with
    `text`, so a heading the sheet annotates in place ("CASH HOLDINGS" becoming
    "CASH HOLDINGS inc. Trades") still resolves instead of halting the sync."""
    for row in ws.iter_rows():
        for c in row:
            if not isinstance(c.value, str):
                continue
            label = c.value.strip().lower()
            if label == text.lower() or (not exact and label.startswith(text.lower())):
                return c
    raise SheetError(f"Tab '{ws.title}': no cell reading '{text}'. Has the sheet been restructured?")


def col_in_row(ws, row: int, text: str) -> int:
    for c in ws[row]:
        if isinstance(c.value, str) and c.value.strip().lower() == text.lower():
            return c.column
    raise SheetError(f"Tab '{ws.title}': no '{text}' heading in row {row}. Has the sheet been restructured?")


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def pct(fraction: float) -> float:
    """0.00815 -> 0.82, rounding half away from zero the way a person would (float round gives 0.81)."""
    return float((Decimal(repr(fraction)) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# ── Reading ───────────────────────────────────────────────────────────────────

def read_holdings(wb) -> list[dict]:
    ws = wb["W3T Portfolio"]
    hdr = find(ws, "Purchase Price").row
    c_cost = col_in_row(ws, hdr, "Investment")
    c_avg = col_in_row(ws, hdr, "Purchase Price")
    c_units = col_in_row(ws, hdr, "# of Units")
    c_sym = c_cost - 1  # symbols sit in the unlabelled column left of "Investment"
    cash_row = find(ws, "CASH HOLDINGS", exact=False).row

    holdings, seen = [], set()
    for r in range(hdr + 1, cash_row):
        sym, units = ws.cell(r, c_sym).value, ws.cell(r, c_units).value
        if not isinstance(sym, str) or not sym.strip() or sym.strip().upper() == "X":
            continue
        sym = sym.strip().upper()
        if units in (None, "") or (is_num(units) and units == 0):
            continue  # closed position (LINK, SOL, ...)
        cost, avg = ws.cell(r, c_cost).value, ws.cell(r, c_avg).value
        if not all(is_num(v) for v in (units, cost, avg)):
            errors.append(f"'W3T Portfolio' row {r} ({sym}): Investment, Purchase Price and # of Units "
                          f"must all be numbers — got {cost!r}, {avg!r}, {units!r}")
            continue
        if sym in seen:
            errors.append(f"'W3T Portfolio' row {r}: {sym} is listed twice")
            continue
        seen.add(sym)
        if cost and abs(units * avg - cost) / cost > 0.005:
            errors.append(f"'W3T Portfolio' row {r} ({sym}): units × purchase price = ${units * avg:,.2f}, "
                          f"but Investment says ${cost:,.2f}")
        holdings.append({"symbol": sym, "units": round(units, 8), "avgBuy": round(avg, 2), "cost": round(cost, 2)})

    cash = ws.cell(cash_row, c_cost).value
    if not is_num(cash):
        errors.append(f"'W3T Portfolio'!{get_column_letter(c_cost)}{cash_row}: cash should be a number, got {cash!r}")
    else:
        holdings.append({"symbol": "CASH", "units": round(cash, 2), "avgBuy": 1, "cost": round(cash, 2)})

    # Cross-check against the sheet's own grand total.
    try:
        total_row = find(ws, "TOTAL PORTFOLIO w/ Cash").row
        total = ws.cell(total_row, c_avg).value
        ours = sum(h["cost"] for h in holdings)
        if is_num(total) and abs(total - ours) > 1:
            notes.append(f"Positions + cash add up to ${ours:,.2f}, but the sheet's "
                         f"'TOTAL PORTFOLIO w/ Cash' says ${total:,.2f}.")
    except SheetError:
        pass
    return holdings


def as_date(v, ref: str) -> dt.date | None:
    """A real date, or an unambiguous US-format string typed as text.

    The sheet carries one of these ('07/30/2026' in C32). Refusing it would drop a
    $500 BTC buy from the log, so it is accepted when the day field settles the
    order beyond doubt — and only then. A string where both fields could be a
    month is a coin toss, and a coin toss is an error.
    """
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", v)
        if m:
            a, b, y = (int(g) for g in m.groups())
            if b > 12 >= a:
                notes.append(f"{ref}: {v!r} is text, not a date. Read as {dt.date(y, a, b):%d %b %Y} "
                             f"because {b} cannot be a month — but retype it as a date.")
                return dt.date(y, a, b)
            errors.append(f"{ref}: {v!r} is text, and {a}/{b} could be either day/month order — "
                          f"retype it as a date")
            return None
    errors.append(f"{ref}: {v!r} is not a date")
    return None


def read_transactions(wb) -> list[dict]:
    """Every dated row of the Transaction List, oldest first."""
    ws = wb["Transaction List"]
    hdr = find(ws, "Date of Purchased").row
    c_date = find(ws, "Date of Purchased").column
    c_pair, c_qty, c_px, c_val = c_date + 1, c_date + 2, c_date + 3, c_date + 4

    out: list[dict] = []
    for r in range(hdr + 1, ws.max_row + 1):
        raw_date, pair = ws.cell(r, c_date).value, ws.cell(r, c_pair).value
        if raw_date in (None, "") and not isinstance(pair, str):
            continue
        if isinstance(pair, str) and pair.strip().lower().startswith("total exp"):
            break
        if raw_date in (None, ""):
            continue
        day = as_date(raw_date, f"Transaction List!{get_column_letter(c_date)}{r}")
        if day is None or not isinstance(pair, str) or not pair.strip():
            continue

        pair = pair.strip()
        sell = "(SALE)" in pair.upper()
        legs = pair.upper().replace("(SALE)", "").strip().split("/")
        asset = legs[0].strip()
        counter = legs[1].strip() if len(legs) > 1 else None

        qty, px, val = (ws.cell(r, c).value for c in (c_qty, c_px, c_val))
        note = qty.strip() if isinstance(qty, str) and qty.strip() else None

        out.append({
            "iso": day.isoformat(),
            "date": f"{day.day} {day:%b %Y}",
            # A leg priced in a coin rather than USDT is a rotation, not a purchase.
            "kind": "sell" if sell else "buy",
            "asset": asset,
            "counter": counter,
            "units": round(qty, 8) if is_num(qty) else None,
            "price": round(px, 2) if is_num(px) else None,
            "value": round(val, 2) if is_num(val) else None,
            "note": note,
        })

    if not out:
        raise SheetError("Tab 'Transaction List': no dated rows found.")
    out.sort(key=lambda t: t["iso"])
    return out


def label(day: dt.date, latest_year: int) -> str:
    text = f"{day.day} {day:%b}"
    return f"{text} '{day:%y}" if day.year != latest_year else text


def read_returns(wb) -> list[dict]:
    ws = wb["Returns"]
    first = find(ws, "Invested Portfolio")  # reading order -> the left-hand table
    hdr, c_inv = first.row, first.column
    c_tot, c_date = c_inv + 1, c_inv - 1
    if str(ws.cell(hdr, c_tot).value or "").strip().lower() != "total portfolio":
        raise SheetError("Tab 'Returns': expected 'Total Portfolio' right of 'Invested Portfolio'.")

    points: list[dict] = []
    first_seen: dict[dt.date, str] = {}
    for r in range(hdr + 1, ws.max_row + 1):
        d, inv, tot = (ws.cell(r, c).value for c in (c_date, c_inv, c_tot))
        if d is None and inv is None and tot is None:
            continue
        ref = f"Returns!{get_column_letter(c_date)}{r}"
        if isinstance(d, dt.datetime):
            day = d.date()
        elif isinstance(d, dt.date):
            day = d
        else:
            errors.append(f"{ref}: {d!r} is text, not a date — retype it as a date (e.g. 08/02/2026)")
            continue
        if not (is_num(inv) and is_num(tot)):
            errors.append(f"Returns row {r} ({day:%d %b %Y}): both returns must be numbers — got {inv!r}, {tot!r}")
            continue
        # Compare with the row directly above, so one mistyped date is reported once
        # rather than rejecting every correct row after it.
        if points and day < points[-1]["day"]:
            prev = points[-1]
            errors.append(f"{prev['ref']} ({prev['day']:%d %b %Y}) is followed by {ref} ({day:%d %b %Y}) — "
                          f"dates go backwards, so one of the two is a typo")
        if day in first_seen:
            errors.append(f"{first_seen[day]} and {ref} are both {day:%d %b %Y} — one of them is a typo")
        first_seen.setdefault(day, ref)
        if abs(inv) > 1 or abs(tot) > 1:
            notes.append(f"Returns row {r} ({day:%d %b %Y}): a return beyond ±100% — "
                         f"was it typed as a percentage (e.g. 5) instead of formatted as one (5%)?")
        points.append({"day": day, "ref": ref, "invested": pct(inv), "total": pct(tot)})

    if not points:
        raise SheetError("Tab 'Returns': no return rows found.")
    latest_year = points[-1]["day"].year
    return [{"iso": p["day"].isoformat(), "date": label(p["day"], latest_year),
             "invested": p["invested"], "total": p["total"]} for p in points]


def contributed_capital() -> float | None:
    """CONTRIBUTED_CAPITAL from lib/portfolio.ts — the fund's cost basis."""
    try:
        src = open(PORTFOLIO_TS, encoding="utf-8").read()
    except FileNotFoundError:
        return None
    m = re.search(r"CONTRIBUTED_CAPITAL\s*=\s*([\d_.]+)", src)
    return float(m.group(1).replace("_", "")) if m else None


def asset_meta_symbols() -> set[str] | None:
    """Symbols that lib/portfolio.ts knows how to price and colour."""
    try:
        src = open(PORTFOLIO_TS, encoding="utf-8").read()
    except FileNotFoundError:
        return None
    block = re.search(r"ASSET_META[^=]*=\s*\{(.*?)\n\};", src, re.S)
    return set(re.findall(r"^\s*([A-Z0-9]+)\s*:", block.group(1), re.M)) if block else None


# ── Diffing ───────────────────────────────────────────────────────────────────

def fmt_pct(v: float) -> str:
    return f"{v:+.2f}%"


def diff(old: dict | None, new: dict, allow_removals: bool) -> list[str]:
    lines: list[str] = []
    old = old or {"holdings": [], "returns": [], "transactions": []}

    oh = {h["symbol"]: h for h in old["holdings"]}
    nh = {h["symbol"]: h for h in new["holdings"]}
    for sym in nh.keys() - oh.keys():
        lines.append(f"  + {sym}: {nh[sym]['units']} units @ ${nh[sym]['avgBuy']:,.2f}")
    for sym in oh.keys() - nh.keys():
        lines.append(f"  - {sym}: position no longer in the sheet")
    for sym in nh.keys() & oh.keys():
        a, b = oh[sym], nh[sym]
        if (a["units"], a["avgBuy"]) != (b["units"], b["avgBuy"]):
            lines.append(f"  ~ {sym}: {a['units']} @ ${a['avgBuy']:,.2f}  ->  {b['units']} @ ${b['avgBuy']:,.2f}")

    ot = {(t["iso"], t["asset"], t["value"]) for t in old.get("transactions", [])}
    for t in new.get("transactions", []):
        if (t["iso"], t["asset"], t["value"]) not in ot:
            amount = f"${t['value']:,.2f}" if t["value"] is not None else "—"
            units = f"{t['units']}" if t["units"] is not None else (t["note"] or "")
            lines.append(f"  + trade {t['date']}: {t['kind']} {units} {t['asset']} @ "
                         f"{'$%s' % format(t['price'], ',.2f') if t['price'] is not None else '—'}  {amount}")

    orr = {p["iso"]: p for p in old["returns"]}
    nr = {p["iso"]: p for p in new["returns"]}
    for iso in sorted(nr.keys() - orr.keys()):
        p = nr[iso]
        lines.append(f"  + return {iso}: invested {fmt_pct(p['invested'])}, total {fmt_pct(p['total'])}")
    for iso in sorted(nr.keys() & orr.keys()):
        a, b = orr[iso], nr[iso]
        if (a["invested"], a["total"]) != (b["invested"], b["total"]):
            lines.append(f"  ~ return {iso}: {fmt_pct(a['invested'])} / {fmt_pct(a['total'])}  ->  "
                         f"{fmt_pct(b['invested'])} / {fmt_pct(b['total'])}")
    removed = sorted(orr.keys() - nr.keys())
    for iso in removed:
        lines.append(f"  - return {iso}: on the website but NOT in the sheet")
    if removed and not allow_removals:
        errors.append(f"{len(removed)} return date(s) on the website are missing from the sheet "
                      f"({', '.join(removed)}). Add them to the Returns tab, or rerun with "
                      f"--allow-removals if they really should go.")
    return lines


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description="Sync fund figures from the W3T Portfolio spreadsheet.")
    ap.add_argument("sheet", nargs="?", help="path to the .xlsx (default: newest 'W3T Portfolio*.xlsx')")
    ap.add_argument("--write", action="store_true", help="write lib/fund-sheet.json (default: dry run)")
    ap.add_argument("--allow-removals", action="store_true", help="allow dropping return dates not in the sheet")
    ap.add_argument("--holdings-only", action="store_true",
                    help="sync positions only; keep the returns log already on the site")
    args = ap.parse_args()

    path = find_workbook(args.sheet)
    print(f"Sheet: {os.path.basename(path)}  (saved {dt.datetime.fromtimestamp(os.path.getmtime(path)):%d %b %Y %H:%M})")
    if excel_has_it_open(path):
        notes.append("The sheet is open in Excel — unsaved edits are NOT included. Save first.")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # openpyxl complains about Excel's live-price web extension
        wb = openpyxl.load_workbook(path, data_only=True)

    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except FileNotFoundError:
        old = None

    new = {"holdings": [], "returns": [], "transactions": []}
    try:
        new["holdings"] = read_holdings(wb)
        new["transactions"] = read_transactions(wb)
        if args.holdings_only:
            if old is None:
                raise SheetError("--holdings-only needs an existing lib/fund-sheet.json to keep the returns from.")
            new["returns"] = old["returns"]
            notes.append("--holdings-only: Returns tab not read; the site's returns log is kept as it is.")
        else:
            new["returns"] = read_returns(wb)
    except (SheetError, KeyError) as e:
        errors.append(str(e))

    capital = contributed_capital()
    if capital is not None and new["holdings"]:
        book = sum(h["cost"] for h in new["holdings"])
        if abs(book - capital) > 0.01:
            notes.append(f"The sheet's lines total ${book:,.2f} against CONTRIBUTED_CAPITAL "
                         f"${capital:,.2f} in lib/portfolio.ts — a ${book - capital:,.2f} gap. "
                         f"That is right if it is realised trade gains sitting in cash; if capital "
                         f"was added or withdrawn, update CONTRIBUTED_CAPITAL to match.")

    known = asset_meta_symbols()
    if known is not None:
        for h in new["holdings"]:
            if h["symbol"] not in known:
                errors.append(f"{h['symbol']} is a new position — add it to ASSET_META in lib/portfolio.ts "
                              f"(name, category, CoinGecko id, colour) first")

    changes = diff(old, new, args.allow_removals) if new["holdings"] else []

    for n in notes:
        print(f"note: {n}")
    print("\nChanges:" if changes else "\nNo changes from the website's current figures.")
    for line in changes:
        print(line)

    if errors:
        print(f"\n{len(errors)} problem(s) — nothing written:")
        for e in errors:
            print(f"  ✗ {e}")
        return 1
    if not changes:
        return 0
    if not args.write:
        print("\nDry run. Rerun with --write to update lib/fund-sheet.json.")
        return 0

    out = {"source": os.path.basename(path), "syncedAt": dt.datetime.now().isoformat(timespec="seconds"), **new}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"\nWrote {os.path.relpath(OUT, ROOT)}. Check it with `npm run dev`, then commit and push.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
