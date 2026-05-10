#!/usr/bin/env python3
"""
Dividend stocks & ETFs dashboard (yfinance, pandas).

- Console: `python dashboard.py`
- Desktop UI (Tkinter): `python dashboard.py --gui`  (or `-g`) — needs Python built with Tcl/Tk
- Browser UI (no Tk): `python dashboard.py --html`  (or `-w`)
"""

from __future__ import annotations

import html
import os
import sys
import tempfile
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf


STOCKS = [
    "KO",
    "JNJ",
    "PG",
    "ABBV",
    "T",
    "VZ",
    "MO",
    # second batch (double listing)
    "PEP",
    "MCD",
    "WMT",
    "MRK",
    "XOM",
    "CVX",
    "O",
]
ETFS = [
    "VYM",
    "SCHD",
    "DVY",
    "JEPI",
    "HDV",
    # second batch
    "VIG",
    "DGRO",
    "SDY",
    "SPYD",
    "NOBL",
]


def _num(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _pct_from_ratio(ratio: float | None) -> float | None:
    if ratio is None:
        return None
    # Yahoo often stores yield as decimal (e.g. 0.03); sometimes already percent-like.
    if ratio > 1:
        return ratio
    return ratio * 100.0


def _ttm_dividend_yield_pct(ticker: yf.Ticker, price: float | None) -> float | None:
    """Trailing ~12 months of cash dividends / price, when dividend history exists."""
    if price is None or price <= 0:
        return None
    divs = ticker.dividends
    if divs is None or divs.empty:
        return None
    end = divs.index.max()
    window = divs[divs.index > end - pd.DateOffset(days=375)]
    ttm_usd = float(window.sum())
    if ttm_usd <= 0:
        return None
    return ttm_usd / price * 100.0


def fetch_row(asset_type: str, symbol: str) -> dict[str, Any]:
    ticker = yf.Ticker(symbol)
    info: dict[str, Any] = ticker.info or {}

    price = _num(
        info.get("currentPrice")
        or info.get("regularMarketPrice")
        or info.get("previousClose")
    )

    div_yield = _ttm_dividend_yield_pct(ticker, price)
    if div_yield is None:
        div_yield = _pct_from_ratio(_num(info.get("dividendYield")))
    if div_yield is None and price:
        rate = _num(info.get("dividendRate") or info.get("trailingAnnualDividendRate"))
        if rate is not None and price > 0:
            div_yield = rate / price * 100.0
    if div_yield is not None and div_yield > 25 and price:
        rate = _num(info.get("dividendRate") or info.get("trailingAnnualDividendRate"))
        if rate is not None and price > 0:
            alt = rate / price * 100.0
            if alt < div_yield:
                div_yield = alt

    low52 = _num(info.get("fiftyTwoWeekLow"))
    high52 = _num(info.get("fiftyTwoWeekHigh"))

    hist = ticker.history(period="ytd")
    ytd_pct: float | None = None
    if hist is not None and not hist.empty and "Close" in hist.columns:
        first = float(hist["Close"].iloc[0])
        last = float(hist["Close"].iloc[-1])
        if first > 0:
            ytd_pct = (last - first) / first * 100.0
        if price is None and last > 0:
            price = last

    return {
        "type": asset_type,
        "symbol": symbol,
        "price": price,
        "div_yield": div_yield,
        "low52": low52,
        "high52": high52,
        "ytd_pct": ytd_pct,
    }


def _fmt_money(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:,.2f}"


def _fmt_pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:.2f}%"


def print_table(
    rows: list[dict[str, Any]],
    *,
    heading: str,
    subheading: str | None = None,
) -> None:
    headers = ["Type", "Ticker", "Price", "Div yield", "52W low", "52W high", "YTD"]
    data = [
        [
            r["type"],
            r["symbol"],
            _fmt_money(r["price"]),
            _fmt_pct(r["div_yield"]),
            _fmt_money(r["low52"]),
            _fmt_money(r["high52"]),
            _fmt_pct(r["ytd_pct"]),
        ]
        for r in rows
    ]

    ncols = len(headers)
    widths = [len(h) for h in headers]
    for row in data:
        for j in range(ncols):
            widths[j] = max(widths[j], len(row[j]))

    sep_w = 3 * (ncols - 1)
    table_w = sum(widths) + sep_w
    left_cols = {0, 1}

    def cell(j: int, text: str) -> str:
        w = widths[j]
        return text.ljust(w) if j in left_cols else text.rjust(w)

    def line(cells: list[str]) -> str:
        return " │ ".join(cell(j, cells[j]) for j in range(ncols))

    print(heading.center(table_w))
    if subheading:
        print(subheading.center(table_w))
    print()
    rule = "─" * table_w
    print(line(headers))
    print(rule)
    for row in data:
        print(line(row))
    print(rule)


def by_dividend_yield_high_first(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same rows sorted by dividend yield descending; missing yield last."""
    return sorted(
        rows,
        key=lambda r: (r.get("div_yield") is None, -(r.get("div_yield") or 0.0)),
    )


def fetch_all_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sym in STOCKS:
        try:
            rows.append(fetch_row("Stock", sym))
        except Exception as e:  # noqa: BLE001 — surface fetch errors per symbol
            rows.append(
                {
                    "type": "Stock",
                    "symbol": sym,
                    "price": None,
                    "div_yield": None,
                    "low52": None,
                    "high52": None,
                    "ytd_pct": None,
                    "error": str(e),
                }
            )
    for sym in ETFS:
        try:
            rows.append(fetch_row("ETF", sym))
        except Exception as e:  # noqa: BLE001
            rows.append(
                {
                    "type": "ETF",
                    "symbol": sym,
                    "price": None,
                    "div_yield": None,
                    "low52": None,
                    "high52": None,
                    "ytd_pct": None,
                    "error": str(e),
                }
            )
    return rows


def _gui_tree_columns() -> tuple[tuple[str, str, int], ...]:
    # (column_id, heading, width)
    return (
        ("type", "Type", 72),
        ("symbol", "Ticker", 72),
        ("price", "Price", 88),
        ("div_yield", "Div yield", 88),
        ("low52", "52W low", 88),
        ("high52", "52W high", 88),
        ("ytd", "YTD", 72),
    )


def _gui_sort_tuple(col: str, r: dict[str, Any]) -> tuple[Any, ...]:
    """Sort key: missing numeric values sort last in ascending order."""
    if col == "type":
        return (0, (r.get("type") or "").lower())
    if col == "symbol":
        return (0, (r.get("symbol") or "").lower())
    if col == "price":
        v = r.get("price")
        return (1, 0.0) if v is None else (0, float(v))
    if col == "div_yield":
        v = r.get("div_yield")
        return (1, 0.0) if v is None else (0, float(v))
    if col == "low52":
        v = r.get("low52")
        return (1, 0.0) if v is None else (0, float(v))
    if col == "high52":
        v = r.get("high52")
        return (1, 0.0) if v is None else (0, float(v))
    if col == "ytd":
        v = r.get("ytd_pct")
        return (1, 0.0) if v is None else (0, float(v))
    return (0, "")


def _gui_fill_tree(
    tree: Any,
    rows: list[dict[str, Any]],
    *,
    attach_sort: bool = False,
) -> None:
    tree._rows_data = list(rows)  # type: ignore[attr-defined]
    for item in tree.get_children():
        tree.delete(item)
    for r in rows:
        tree.insert(
            "",
            "end",
            values=(
                r["type"],
                r["symbol"],
                _fmt_money(r["price"]),
                _fmt_pct(r["div_yield"]),
                _fmt_money(r["low52"]),
                _fmt_money(r["high52"]),
                _fmt_pct(r["ytd_pct"]),
            ),
        )
    if attach_sort:
        _gui_attach_sort_headers(tree)


def _gui_attach_sort_headers(tree: Any) -> None:
    cols_meta = _gui_tree_columns()

    def on_heading_click(col: str) -> None:
        rows: list[dict[str, Any]] = list(getattr(tree, "_rows_data", []))
        if not rows:
            return
        prev = getattr(tree, "_sort_state", None)
        if prev and prev[0] == col:
            reverse = not prev[1]
        else:
            reverse = False
        tree._sort_state = (col, reverse)  # type: ignore[attr-defined]
        rows.sort(key=lambda r, c=col: _gui_sort_tuple(c, r), reverse=reverse)
        tree._rows_data = rows  # type: ignore[attr-defined]
        _gui_fill_tree(tree, rows, attach_sort=False)
        _gui_refresh_heading_labels(tree, cols_meta)

    def bind_one(cid: str, heading_plain: str) -> None:
        tree.heading(
            cid,
            text=heading_plain,
            command=lambda c=cid: on_heading_click(c),
        )

    for cid, heading_plain, _w in cols_meta:
        bind_one(cid, heading_plain)
    _gui_refresh_heading_labels(tree, cols_meta)


def _gui_refresh_heading_labels(tree: Any, cols_meta: tuple[tuple[str, str, int], ...]) -> None:
    active = getattr(tree, "_sort_state", None)
    for cid, heading_plain, _w in cols_meta:
        label = heading_plain
        if active and active[0] == cid:
            label = heading_plain + (" ▼" if active[1] else " ▲")
        try:
            cmd = tree.heading(cid, "command")
        except Exception:
            cmd = None
        if cmd is not None:
            tree.heading(cid, text=label, command=cmd)
        else:
            tree.heading(cid, text=label)


def _tkinter_missing_help() -> None:
    print(
        "This Python was built without Tcl/Tk, so `tkinter` / `_tkinter` is missing.\n\n"
        "Fix (pick one):\n"
        "  • macOS: install Python from https://www.python.org/downloads/macos/ "
        "(includes Tk), then recreate the venv:\n"
        "      rm -rf .venv && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt\n"
        "  • Homebrew: install Tcl/Tk and a Python that links to it, e.g. `brew install tcl-tk`, "
        "then see `brew info python` for Tk notes.\n\n"
        "Workaround (no Tk): open the dashboard in your browser instead:\n"
        "  python dashboard.py --html\n",
        file=sys.stderr,
    )


def _html_sort_attr_str(val: str) -> str:
    return html.escape(val, quote=True)


def _html_sort_attr_num(v: float | None) -> str:
    return "nan" if v is None else html.escape(f"{float(v)}", quote=True)


def _html_table_block(title: str, subtitle: str | None, rows: list[dict[str, Any]]) -> str:
    headers = ("Type", "Ticker", "Price", "Div yield", "52W low", "52W high", "YTD")
    th = "".join(f'<th class="sortable">{html.escape(h)}</th>' for h in headers)
    body_rows: list[str] = []
    for r in rows:
        t = str(r["type"])
        sym = str(r["symbol"])
        body_rows.append(
            "<tr>"
            f'<td data-sort="{_html_sort_attr_str(t)}">{html.escape(t)}</td>'
            f'<td data-sort="{_html_sort_attr_str(sym)}">{html.escape(sym)}</td>'
            f'<td data-sort="{_html_sort_attr_num(r.get("price"))}">{html.escape(_fmt_money(r.get("price")))}</td>'
            f'<td data-sort="{_html_sort_attr_num(r.get("div_yield"))}">{html.escape(_fmt_pct(r.get("div_yield")))}</td>'
            f'<td data-sort="{_html_sort_attr_num(r.get("low52"))}">{html.escape(_fmt_money(r.get("low52")))}</td>'
            f'<td data-sort="{_html_sort_attr_num(r.get("high52"))}">{html.escape(_fmt_money(r.get("high52")))}</td>'
            f'<td data-sort="{_html_sort_attr_num(r.get("ytd_pct"))}">{html.escape(_fmt_pct(r.get("ytd_pct")))}</td>'
            "</tr>"
        )
    sub = f'<p class="sub">{html.escape(subtitle)}</p>' if subtitle else ""
    return (
        f"<section><h2>{html.escape(title)}</h2>{sub}"
        f'<div class="wrap"><table class="sortable"><thead><tr>{th}</tr></thead>'
        f"<tbody>{''.join(body_rows)}</tbody></table></div></section>"
    )


_HTML_SORT_SCRIPT = """
<script>
(function () {
  function sortTable(table, colIdx) {
    var thead = table.tHead;
    if (!thead || !thead.rows.length) return;
    var th = thead.rows[0].cells[colIdx];
    if (!th) return;
    var ascending = th.dataset.asc !== "1";
    for (var i = 0; i < thead.rows[0].cells.length; i++) {
      delete thead.rows[0].cells[i].dataset.asc;
    }
    th.dataset.asc = ascending ? "1" : "0";
    var tbody = table.tBodies[0];
    if (!tbody) return;
    var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr"));
    var numeric = colIdx >= 2;
    rows.sort(function (ra, rb) {
      var a = ra.cells[colIdx].getAttribute("data-sort") || "";
      var b = rb.cells[colIdx].getAttribute("data-sort") || "";
      var cmp;
      if (numeric) {
        var an = a === "nan" ? NaN : parseFloat(a);
        var bn = b === "nan" ? NaN : parseFloat(b);
        var aMiss = isNaN(an);
        var bMiss = isNaN(bn);
        if (aMiss && bMiss) cmp = 0;
        else if (aMiss) cmp = 1;
        else if (bMiss) cmp = -1;
        else cmp = an - bn;
        return ascending ? cmp : -cmp;
      }
      cmp = String(a).toLowerCase().localeCompare(String(b).toLowerCase());
      return ascending ? cmp : -cmp;
    });
    rows.forEach(function (tr) { tbody.appendChild(tr); });
  }
  document.querySelectorAll("table.sortable").forEach(function (table) {
    var ths = table.tHead && table.tHead.rows[0] ? table.tHead.rows[0].cells : [];
    for (var i = 0; i < ths.length; i++) {
      (function (colIdx) {
        ths[colIdx].addEventListener("click", function () { sortTable(table, colIdx); });
      })(i);
      ths[i].title = "Click to sort";
    }
  });
})();
</script>
"""


def run_html() -> int:
    """Write a temporary HTML file and open it in the default browser (stdlib only)."""
    rows = fetch_all_rows()
    as_of = datetime.now().strftime("%Y-%m-%d %H:%M")
    high = by_dividend_yield_high_first(rows)
    warnings = [r for r in rows if r.get("error")]
    warn_html = ""
    if warnings:
        parts = "; ".join(f"{html.escape(r['symbol'])}: {html.escape(str(r['error']))}" for r in warnings)
        warn_html = f'<p class="warn">Warnings: {parts}</p>'

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Dividend dashboard</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 24px; background: #fafafa; color: #111; }}
  h1 {{ font-size: 1.25rem; }}
  h2 {{ font-size: 1.05rem; margin: 1.25rem 0 0.35rem; }}
  p.sub {{ color: #555; margin: 0 0 0.75rem; font-size: 0.9rem; }}
  p.warn {{ color: #7a2e0e; background: #fff3e0; padding: 10px 12px; border-radius: 8px; }}
  .wrap {{ overflow-x: auto; border: 1px solid #ddd; border-radius: 8px; background: #fff; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 0.88rem; }}
  th, td {{ text-align: right; padding: 8px 10px; border-bottom: 1px solid #eee; }}
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) {{ text-align: left; }}
  th {{ background: #f0f0f0; font-weight: 600; position: sticky; top: 0; }}
  th.sortable {{ cursor: pointer; user-select: none; }}
  th.sortable:hover {{ background: #e4e4e4; }}
  tr:last-child td {{ border-bottom: none; }}
</style>
</head>
<body>
  <h1>Dividend dashboard</h1>
  {warn_html}
  {_html_table_block("Dividend stocks & ETFs", f"as of {as_of}", rows)}
  {_html_table_block("High yield ETF/stocks", "sorted by dividend yield (high to low)", high)}
{_HTML_SORT_SCRIPT}
</body>
</html>"""

    path = Path(tempfile.gettempdir()) / f"dividend-dashboard-{os.getpid()}.html"
    path.write_text(doc, encoding="utf-8")
    webbrowser.open(path.as_uri())
    print(f"Opened in browser: {path}")
    return 1 if warnings else 0


def run_gui() -> int:
    """Open a desktop window (Tkinter, included with Python on macOS)."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Dividend dashboard")
    root.minsize(820, 640)
    root.geometry("920x680")

    outer = ttk.Frame(root, padding=10)
    outer.pack(fill=tk.BOTH, expand=True)

    status = tk.StringVar(value="Loading market data…")
    ttk.Label(outer, textvariable=status).pack(anchor=tk.W)

    btn_row = ttk.Frame(outer)
    btn_row.pack(fill=tk.X, pady=(6, 0))

    tables_host = ttk.Frame(outer)
    tables_host.pack(fill=tk.BOTH, expand=True, pady=(10, 0))

    cols_meta = _gui_tree_columns()
    col_ids = tuple(c[0] for c in cols_meta)

    def make_section(parent: ttk.Frame, title: str, subtitle: str | None) -> Any:
        block = ttk.Frame(parent)
        block.pack(fill=tk.BOTH, expand=True, pady=(0, 14))
        ttk.Label(block, text=title, font=("", 14, "bold")).pack(anchor=tk.W)
        if subtitle:
            ttk.Label(block, text=subtitle, font=("", 10)).pack(anchor=tk.W, pady=(0, 6))
        tree = ttk.Treeview(block, columns=col_ids, show="headings", height=8)
        for cid, heading, width in cols_meta:
            tree.heading(cid, text=heading)
            anchor = tk.W if cid in ("type", "symbol") else tk.E
            tree.column(cid, width=width, minwidth=50, anchor=anchor, stretch=True)
        scroll = ttk.Scrollbar(block, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        return tree

    def render(rows: list[dict[str, Any]]) -> None:
        for w in tables_host.winfo_children():
            w.destroy()
        as_of = datetime.now().strftime("%Y-%m-%d %H:%M")
        tree_main = make_section(
            tables_host,
            "Dividend stocks & ETFs",
            f"as of {as_of}",
        )
        _gui_fill_tree(tree_main, rows, attach_sort=True)
        tree_high = make_section(
            tables_host,
            "High yield ETF/stocks",
            "sorted by dividend yield (high to low)",
        )
        _gui_fill_tree(tree_high, by_dividend_yield_high_first(rows), attach_sort=True)
        errs = [r for r in rows if r.get("error")]
        if errs:
            status.set("Loaded with warnings: " + "; ".join(f"{r['symbol']}: {r['error']}" for r in errs))
        else:
            status.set("Ready.")

    def load_async() -> None:
        status.set("Loading market data…")
        for w in tables_host.winfo_children():
            w.destroy()

        def work() -> None:
            data = fetch_all_rows()
            root.after(0, lambda: render(data))

        threading.Thread(target=work, daemon=True).start()

    ttk.Button(btn_row, text="Refresh", command=load_async).pack(side=tk.LEFT)

    load_async()
    root.mainloop()
    return 0


def main() -> int:
    if "--html" in sys.argv or "-w" in sys.argv:
        return run_html()
    if "--gui" in sys.argv or "-g" in sys.argv:
        try:
            return run_gui()
        except (ImportError, ModuleNotFoundError) as e:
            name = getattr(e, "name", "") or ""
            msg = str(e)
            if "_tkinter" in msg or name == "_tkinter" or "tkinter" in msg.lower():
                _tkinter_missing_help()
            else:
                print(f"{e}", file=sys.stderr)
            return 1

    rows = fetch_all_rows()
    as_of = datetime.now().strftime("%Y-%m-%d %H:%M")
    print_table(rows, heading="Dividend stocks & ETFs", subheading=f"as of {as_of}")
    print()
    print_table(
        by_dividend_yield_high_first(rows),
        heading="High yield ETF/stocks",
        subheading="sorted by dividend yield (high to low)",
    )
    errors = [r for r in rows if r.get("error")]
    if errors:
        print("\nWarnings:")
        for r in errors:
            print(f"  {r['symbol']}: {r['error']}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
