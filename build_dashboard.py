#!/usr/bin/env python3
"""Build the Dopamine Supreme Bets live dashboard (Picks Arena) index.html.

The dashboard is generated from the SAME source files the app itself is
pushed from, so the page can never drift from the app again:

  Game picks : ~/workspace/nfl-betting/slate_push_<date>.json
               (the exact payload pushed to the app Daily Slate;
               rows marked Pass are not picks and are not shown)
  Parlays    : ~/workspace/goals/nfl-betting-analytics-environment/hidden_files/parlays_push_<date>.json
               (tickets, featured5x, playerProps, sectionOutlierUrls:
               the exact payload pushed to the app Parlays tab)
  Results    : hidden_files/all_sports_results_<date>.md (latest graded
               night on or before the dashboard date), including the
               PARLAYS section graded leg by leg
  Records    : hidden_files/all_sports_records.json (season record)

Usage: python3 build_dashboard.py [--date YYYY-MM-DD] [--out index.html]
Prints the counts it rendered so a short render is obvious.
"""

import argparse
import html
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path.home()
SLATE_DIR = HOME / "workspace" / "nfl-betting"
HIDDEN = (HOME / "workspace" / "goals" /
          "nfl-betting-analytics-environment" / "hidden_files")

SPORT_NAMES = {
    "NBA": "NBA",
    "NHL": "NHL",
    "NCAAB": "College Basketball",
    "NCAAF": "College Football",
    "NFL": "NFL",
}


def fmt_line(value):
    """218.0 -> '218', 207.5 -> '207.5', -5.5 -> '-5.5'."""
    f = float(value)
    if f == int(f):
        return str(int(f))
    return str(f)


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def game_picks(date_str):
    """Non-Pass rows from the app slate payload, grouped by market."""
    slate = load_json(SLATE_DIR / f"slate_push_{date_str}.json")
    groups = {"Totals": [], "Spreads": [], "Moneyline": []}
    for row in slate.get("games", []):
        if row.get("direction") == "Pass":
            continue
        market = row.get("market")
        matchup = row.get("matchup", "")
        away, _, home = matchup.partition(" at ")
        if market == "Totals":
            text = f"{matchup} {row['direction']} {fmt_line(row['line'])}"
        elif market in ("Spreads", "Moneyline"):
            side = away if row["direction"] == "Away" else home
            if market == "Spreads":
                text = f"{side} {fmt_line(row['line'])}"
            else:
                text = f"{side} ML"
        else:
            continue
        groups[market].append(text)
    return groups


def parse_results(path):
    """Parse one graded all-sports results file."""
    text = path.read_text(encoding="utf-8")
    out = {"sports": [], "sport_lines": {}, "parlays": [],
           "night": None, "night_pct": None, "parlay_record": None}

    summary = re.search(r"## Night summary(.*?)(?=\n## )", text, re.S)
    if summary:
        for line in summary.group(1).splitlines():
            m = re.match(r"- (.+?) as posted: (\d+-\d+) \(([\d.]+%)\)", line)
            if m:
                out["sports"].append((m.group(1), m.group(2), m.group(3)))
            m = re.match(
                r"- (NBA|NHL|NCAAB|NCAAF|NFL|College Basketball|"
                r"College Football): (\d+-\d+) \(([\d.]+%)\)", line)
            if m:
                out["sports"].append((m.group(1), m.group(2), m.group(3)))
            m = re.search(r"Overall last night: (\d+-\d+) \(([\d.]+%)\)", line)
            if m:
                out["night"], out["night_pct"] = m.group(1), m.group(2)
            m = re.search(
                r"Night overall[^:]*: (\d+-\d+) \(([\d.]+%)\)", line)
            if m:
                out["night"], out["night_pct"] = m.group(1), m.group(2)
            m = re.search(r"Parlays \(separate[^:]*: (\d+-\d+)", line)
            if m:
                out["parlay_record"] = m.group(1)
    if not out["parlay_record"]:
        m = re.search(r"Parlay numbers: record (\d+-\d+)", text)
        if m:
            out["parlay_record"] = m.group(1)

    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            title = line[3:].strip()
            if title == "PARLAYS":
                current = "parlays"
            elif re.match(r"^.+? picks, as posted", title):
                current = re.match(
                    r"^(.+?) picks, as posted", title).group(1).strip()
                out["sport_lines"].setdefault(current, [])
            elif "lines, as posted" in title or title.endswith("as posted"):
                current = re.sub(r",? as posted.*$", "", title).strip()
                out["sport_lines"].setdefault(current, [])
            else:
                current = None
            continue
        if current == "parlays":
            m = re.match(r"(?:\*\*)?(Parlay \d+ [+-]\d+) ([✅❌])(?:\*\*)?", line)
            if m:
                out["parlays"].append({"name": m.group(1),
                                       "mark": m.group(2), "legs": []})
            elif line.startswith(("✅", "❌")) and out["parlays"]:
                out["parlays"][-1]["legs"].append(line)
        elif current:
            if line.startswith(("✅", "❌")):
                out["sport_lines"][current].append(line)
    return out


def latest_results(date_str):
    """Most recent graded results file dated on or before date_str."""
    day = datetime.strptime(date_str, "%Y-%m-%d").date()
    for back in range(0, 8):
        cand = HIDDEN / f"all_sports_results_{day - timedelta(days=back)}.md"
        if cand.exists():
            return cand
    return None


def season_records():
    data = load_json(HIDDEN / "all_sports_records.json")
    rows, wins, losses = [], 0, 0
    for key in ("NBA", "NHL", "NCAAB", "NCAAF", "NFL"):
        rec = data.get("records", {}).get(key)
        if not rec:
            continue
        w, l = int(rec["wins"]), int(rec["losses"])
        wins += w
        losses += l
        pct = f"{100.0 * w / (w + l):.1f}%" if (w + l) else "0.0%"
        rows.append((SPORT_NAMES.get(key, key), f"{w}-{l}", pct))
    pct = f"{100.0 * wins / (wins + losses):.1f}%" if (wins + losses) else "0.0%"
    return rows, f"{wins}-{losses}", pct


CSS = """
:root{ --gold:#ffd60a; --bg:#000000; --panel:#0d0d0d; --panel2:#161616;
  --line:#3a3a3a; --white:#ffffff; --dim:#d8d8d8; }
*{ box-sizing:border-box; }
html{ color-scheme:dark; }
body{ margin:0; background:var(--bg); color:var(--white);
  font-family:"Rajdhani", system-ui, sans-serif; font-size:18px;
  line-height:1.4; }
.wrap{ max-width:900px; margin:0 auto; padding:16px 14px 60px; }
header{ border:2px solid var(--gold); background:var(--panel);
  padding:18px 16px; text-align:center; margin-bottom:16px; }
header h1{ margin:0; font-size:32px; font-weight:700; letter-spacing:2px;
  color:var(--white); text-transform:uppercase; }
header .sub{ color:var(--gold); font-weight:700; letter-spacing:3px;
  font-size:19px; text-transform:uppercase; margin-top:2px; }
header .dateline{ margin-top:6px; font-weight:600; letter-spacing:1px;
  text-transform:uppercase; }
.statgrid{ display:grid; grid-template-columns:repeat(2,1fr); gap:8px;
  margin-top:14px; }
@media (min-width:700px){ .statgrid{ grid-template-columns:repeat(4,1fr); } }
.stat{ background:#000; border:1px solid var(--line); padding:10px 6px; }
.stat .num{ display:block; font-size:24px; font-weight:700; color:var(--white); }
.stat .lbl{ font-size:13px; font-weight:700; letter-spacing:2px;
  text-transform:uppercase; color:var(--gold); }
.livebtn{ display:block; margin-top:14px; padding:13px 10px;
  background:var(--gold); color:#000; font-size:21px; font-weight:700;
  letter-spacing:2px; text-transform:uppercase; text-decoration:none; }
details{ background:var(--panel); border:1px solid var(--line);
  margin-bottom:12px; }
summary{ cursor:pointer; padding:14px 16px; font-size:22px; font-weight:700;
  letter-spacing:2px; text-transform:uppercase; color:var(--white);
  list-style:none; }
summary::-webkit-details-marker{ display:none; }
summary .count{ color:var(--gold); }
details details{ background:var(--panel2); margin:0 12px 12px; }
details details summary{ font-size:19px; padding:11px 14px; }
.body{ padding:0 16px 14px; }
ul.picks{ list-style:none; margin:0; padding:0 16px 14px; }
ul.picks li{ padding:7px 0; border-bottom:1px solid #262626; font-weight:600;
  font-size:19px; }
ul.picks li:last-child{ border-bottom:none; }
.prop-detail{ display:block; font-size:15px; color:var(--dim); font-weight:600; }
.parlay{ background:var(--panel2); border:1px solid var(--line);
  margin:0 12px 12px; }
.parlay summary{ font-size:19px; padding:11px 14px; }
.parlay ul{ list-style:none; margin:0; padding:0 14px 10px; }
.parlay ul li{ padding:5px 0; font-weight:600; border-bottom:1px solid #262626; }
.parlay ul li:last-child{ border-bottom:none; }
.slip{ display:inline-block; margin:4px 14px 14px; padding:10px 18px;
  background:var(--gold); color:#000; font-weight:700; letter-spacing:1px;
  text-decoration:none; text-transform:uppercase; }
.result-line{ padding:6px 0; border-bottom:1px solid #262626; font-weight:600; }
.result-line:last-child{ border-bottom:none; }
.note{ color:var(--dim); font-weight:600; }
footer{ text-align:center; color:var(--dim); font-weight:600;
  letter-spacing:1px; margin-top:20px; text-transform:uppercase;
  font-size:14px; }
"""


def esc(s):
    return html.escape(str(s), quote=True)


def build(date_str):
    groups = game_picks(date_str)
    payload = load_json(HIDDEN / f"parlays_push_{date_str}.json")
    tickets = payload.get("tickets", [])
    fivex = payload.get("featured5x") or {}
    props = payload.get("playerProps", [])
    section_urls = payload.get("sectionOutlierUrls", {})

    n_games = sum(len(v) for v in groups.values())
    n_props = len(props)
    n_picks = n_games + n_props

    res_path = latest_results(date_str)
    results = parse_results(res_path) if res_path else None
    season_rows, season_rec, season_pct = season_records()

    day = datetime.strptime(date_str, "%Y-%m-%d")
    date_label = day.strftime("%A, %B %-d, %Y")
    res_label = ""
    if res_path:
        rday = datetime.strptime(
            res_path.stem.replace("all_sports_results_", ""), "%Y-%m-%d")
        res_label = rday.strftime("%m.%d.%y")

    parts = []
    parts.append("<!doctype html>\n<html lang=\"en\">\n<head>")
    parts.append("<meta charset=\"utf-8\" />")
    parts.append("<meta name=\"viewport\" content=\"width=device-width, "
                 "initial-scale=1\" />")
    parts.append("<meta name=\"color-scheme\" content=\"dark\" />")
    parts.append("<title>Dopamine Supreme Bets | Picks Arena</title>")
    parts.append("<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\" />")
    parts.append("<link rel=\"preconnect\" href=\"https://fonts.gstatic.com\" "
                 "crossorigin />")
    parts.append("<link href=\"https://fonts.googleapis.com/css2?"
                 "family=Rajdhani:wght@500;600;700&display=swap\" "
                 "rel=\"stylesheet\" />")
    parts.append(f"<style>{CSS}</style>\n</head>\n<body>\n<div class=\"wrap\">")

    # ---------- header ----------
    parts.append("<header>")
    parts.append("<h1>Dopamine Supreme Bets</h1>")
    parts.append("<div class=\"sub\">Picks Arena</div>")
    parts.append(f"<div class=\"dateline\">{esc(date_label)}</div>")
    parts.append("<div class=\"statgrid\">")
    parts.append(f"<div class=\"stat\"><span class=\"num\">{n_picks}</span>"
                 "<span class=\"lbl\">Picks Today</span></div>")
    parts.append(f"<div class=\"stat\"><span class=\"num\">{len(tickets)}</span>"
                 "<span class=\"lbl\">Parlays Today</span></div>")
    if results and results["night"]:
        parts.append(f"<div class=\"stat\"><span class=\"num\">"
                     f"{esc(results['night'])}</span>"
                     "<span class=\"lbl\">Last Night</span></div>")
    parts.append(f"<div class=\"stat\"><span class=\"num\">{esc(season_rec)}"
                 f"</span><span class=\"lbl\">Season Record "
                 f"({esc(season_pct)})</span></div>")
    parts.append("</div>")
    parts.append("<a class=\"livebtn\" href=\"live.html\">"
                 "&#9679; Live In-Game Tracker</a>")
    parts.append("</header>")

    # ---------- today's picks ----------
    parts.append("<details>")
    parts.append(f"<summary>Today's Picks "
                 f"<span class=\"count\">| {n_picks} picks</span></summary>")
    for market in ("Totals", "Spreads", "Moneyline"):
        rows = groups[market]
        if not rows:
            continue
        parts.append("<details>")
        parts.append(f"<summary>{market} "
                     f"<span class=\"count\">| {len(rows)}</span></summary>")
        parts.append("<ul class=\"picks\">")
        for text in rows:
            parts.append(f"<li class=\"pick-row\">{esc(text)}</li>")
        parts.append("</ul></details>")
    if props:
        parts.append("<details>")
        parts.append(f"<summary>NBA Player Props "
                     f"<span class=\"count\">| {len(props)}</span></summary>")
        parts.append("<ul class=\"picks\">")
        for p in props:
            line = (f"{p['player']} {p['direction']} {fmt_line(p['line'])} "
                    f"{p.get('stat', 'Points')}")
            detail_bits = []
            if p.get("hitRate"):
                detail_bits.append(f"Hit rate {p['hitRate']} last 5")
            if p.get("seasonAvg") is not None:
                detail_bits.append(f"Season average {p['seasonAvg']}")
            if p.get("matchup"):
                detail_bits.append(str(p["matchup"]))
            detail = ""
            if detail_bits:
                detail = (f"<span class=\"prop-detail\">"
                          f"{esc(' | '.join(detail_bits))}</span>")
            parts.append(f"<li class=\"prop-row\">{esc(line)}{detail}</li>")
        parts.append("</ul>")
        props_url = section_urls.get("NBA-Player Props")
        if props_url:
            parts.append(f"<a class=\"slip\" href=\"{esc(props_url)}\" "
                         "target=\"_blank\" rel=\"noopener\">"
                         "Copy This Slip</a>")
        parts.append("</details>")
    parts.append("</details>")

    # ---------- parlays ----------
    parts.append("<details>")
    parts.append(f"<summary>Parlays "
                 f"<span class=\"count\">| {len(tickets)} + the 5X</span>"
                 "</summary>")
    if fivex:
        odds = ""
        m = re.search(r"([+-]\d+)\s*$", fivex.get("name", ""))
        if m:
            odds = f" {m.group(1)}"
        parts.append("<details class=\"parlay fivex\">")
        parts.append(f"<summary>5X Parlay of the Day"
                     f"<span class=\"count\">{esc(odds)}</span></summary>")
        parts.append("<ul>")
        for leg in fivex.get("legs", []):
            parts.append(f"<li>{esc(leg)}</li>")
        parts.append("</ul>")
        if fivex.get("outlierUrl"):
            parts.append(f"<a class=\"slip\" href=\"{esc(fivex['outlierUrl'])}\""
                         " target=\"_blank\" rel=\"noopener\">"
                         "Copy This Parlay</a>")
        parts.append("</details>")
    for t in tickets:
        parts.append("<details class=\"parlay\">")
        parts.append(f"<summary>{esc(t.get('name', ''))}</summary>")
        parts.append("<ul>")
        for leg in t.get("legs", []):
            parts.append(f"<li>{esc(leg)}</li>")
        parts.append("</ul>")
        if t.get("outlierUrl"):
            parts.append(f"<a class=\"slip\" href=\"{esc(t['outlierUrl'])}\" "
                         "target=\"_blank\" rel=\"noopener\">"
                         "Copy This Parlay</a>")
        parts.append("</details>")
    parts.append("</details>")

    # ---------- results ----------
    if results:
        parts.append("<details>")
        parts.append(f"<summary>Results for {esc(res_label)} "
                     f"<span class=\"count\">| {esc(results['night'] or '')} "
                     f"({esc(results['night_pct'] or '')})</span></summary>")
        if results["sports"]:
            parts.append("<div class=\"body\">")
            for sport, rec, pct in results["sports"]:
                parts.append(f"<div class=\"result-line\">"
                             f"{esc(SPORT_NAMES.get(sport, sport))}: "
                             f"{esc(rec)} ({esc(pct)})</div>")
            parts.append("</div>")
        for sport, lines in results["sport_lines"].items():
            if not lines:
                continue
            parts.append("<details>")
            parts.append(f"<summary>{esc(sport)} "
                         f"<span class=\"count\">| {len(lines)}</span>"
                         "</summary>")
            parts.append("<div class=\"body\">")
            for line in lines:
                parts.append(f"<div class=\"result-line\">{esc(line)}</div>")
            parts.append("</div></details>")
        if results["parlays"]:
            parts.append("<details>")
            parts.append(f"<summary>Parlay Results "
                         f"<span class=\"count\">| "
                         f"{esc(results['parlay_record'] or '')}</span>"
                         "</summary>")
            for par in results["parlays"]:
                parts.append("<div class=\"body\">")
                parts.append(f"<div class=\"result-line\">"
                             f"{esc(par['name'])} {esc(par['mark'])}</div>")
                for leg in par["legs"]:
                    parts.append(f"<div class=\"result-line\">{esc(leg)}</div>")
                parts.append("</div>")
            parts.append("</details>")
        parts.append("<div class=\"body\">")
        parts.append("<div class=\"result-line\">Season Record: "
                     f"{esc(season_rec)} ({esc(season_pct)})</div>")
        for name, rec, pct in season_rows:
            parts.append(f"<div class=\"result-line\">{esc(name)}: "
                         f"{esc(rec)} ({esc(pct)})</div>")
        parts.append("</div>")
        parts.append("</details>")

    parts.append("<footer>Dopamine Supreme Bets | Picks Arena</footer>")
    parts.append("</div>\n</body>\n</html>")
    page = "\n".join(parts)

    counts = {
        "game_picks": n_games,
        "totals": len(groups["Totals"]),
        "spreads": len(groups["Spreads"]),
        "moneylines": len(groups["Moneyline"]),
        "props": n_props,
        "total_picks": n_picks,
        "parlays": len(tickets),
        "fivex": bool(fivex),
        "results_date": res_label,
        "results_night": results["night"] if results else None,
        "results_parlays": len(results["parlays"]) if results else 0,
        "results_parlay_record": results["parlay_record"] if results else None,
        "season": f"{season_rec} ({season_pct})",
    }
    return page, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None,
                    help="YYYY-MM-DD, default today in America/Chicago")
    ap.add_argument("--out", default=None,
                    help="output path, default index.html beside this script")
    args = ap.parse_args()
    date_str = args.date or datetime.now(
        ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
    out = Path(args.out) if args.out else Path(__file__).with_name("index.html")
    page, counts = build(date_str)
    out.write_text(page, encoding="utf-8")
    print(f"Wrote {out} for {date_str}")
    print(json.dumps(counts, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
