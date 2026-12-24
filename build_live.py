#!/usr/bin/env python3
"""Build the Dopamine Supreme Bets LIVE in-game pick tracker (live.html).

The card embedded in the page comes from the SAME source files the app
itself is pushed from, so the tracker can never drift from the app:

  Game picks : ~/workspace/nfl-betting/slate_push_<date>.json
               (the exact payload pushed to the app Daily Slate;
               rows marked Pass are not picks and are not shown)
  Parlays    : ~/workspace/goals/nfl-betting-analytics-environment/hidden_files/parlays_push_<date>.json
               (tickets, featured5x, playerProps: the exact payload
               pushed to the app Parlays tab)

The page itself is static. All live behavior is client-side JavaScript:
it polls the public ESPN scoreboard API every 60 seconds and pulls the
ESPN box score (summary endpoint) for started games to grade player
props. No server, no build step at view time.

Usage: python3 build_live.py [--date YYYY-MM-DD] [--out live.html]
Prints the counts it rendered so a short render is obvious.
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path.home()
SLATE_DIR = HOME / "workspace" / "nfl-betting"
HIDDEN = (HOME / "workspace" / "goals" /
          "nfl-betting-analytics-environment" / "hidden_files")


def fmt_line(value):
    """218.0 -> '218', 207.5 -> '207.5', -5.5 -> '-5.5'."""
    f = float(value)
    if f == int(f):
        return str(int(f))
    return str(f)


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def build_card(date_str):
    """Return (card_dict, warnings). Card units are the single source of
    truth: every game pick and player prop is a unit, and every parlay
    leg points at a unit id so a leg and its pick can never disagree."""
    slate = load_json(SLATE_DIR / f"slate_push_{date_str}.json")
    payload = load_json(HIDDEN / f"parlays_push_{date_str}.json")

    units = []
    groups = {"Totals": [], "Spreads": [], "Moneyline": []}
    prop_ids = []
    warnings = []

    # matchup -> tip time, from every slate row (Pass rows included, so
    # props on games with no game pick still get a tip time).
    tip_by_matchup = {}
    for row in slate.get("games", []):
        if row.get("tip_off_at"):
            tip_by_matchup[row.get("matchup", "")] = row["tip_off_at"]

    total_idx = {}   # (matchup, direction, line) -> unit id
    spread_idx = {}  # (team, line) -> unit id
    ml_idx = {}      # team -> unit id
    prop_idx = {}    # player lower -> unit id

    for row in slate.get("games", []):
        if row.get("direction") == "Pass":
            continue
        matchup = row.get("matchup", "")
        away, _, home = matchup.partition(" at ")
        market = row.get("market")
        tip = row.get("tip_off_at") or tip_by_matchup.get(matchup)
        uid = len(units)
        if market == "Totals":
            units.append({
                "id": uid, "kind": "total", "matchup": matchup,
                "away": away, "home": home,
                "direction": row["direction"], "line": float(row["line"]),
                "label": f"{matchup} {row['direction']} "
                         f"{fmt_line(row['line'])}",
                "tip": tip,
            })
            total_idx[(matchup, row["direction"], float(row["line"]))] = uid
            groups["Totals"].append(uid)
        elif market in ("Spreads", "Moneyline"):
            side = away if row["direction"] == "Away" else home
            side_key = "away" if row["direction"] == "Away" else "home"
            if market == "Spreads":
                line = float(row["line"])
                sign = "+" if line > 0 else ""
                units.append({
                    "id": uid, "kind": "spread", "matchup": matchup,
                    "away": away, "home": home, "side": side_key,
                    "team": side, "line": line,
                    "label": f"{side} {sign}{fmt_line(line)}",
                    "tip": tip,
                })
                spread_idx[(side, line)] = uid
                groups["Spreads"].append(uid)
            else:
                units.append({
                    "id": uid, "kind": "ml", "matchup": matchup,
                    "away": away, "home": home, "side": side_key,
                    "team": side,
                    "label": f"{side} ML",
                    "tip": tip,
                })
                ml_idx[side] = uid
                groups["Moneyline"].append(uid)

    for p in payload.get("playerProps", []):
        matchup = p.get("matchup", "")
        away, _, home = matchup.partition(" at ")
        uid = len(units)
        units.append({
            "id": uid, "kind": "prop",
            "player": p["player"], "matchup": matchup,
            "away": away, "home": home,
            "direction": p.get("direction", "Over"),
            "line": float(p["line"]),
            "label": f"{p['player']} {p.get('direction', 'Over')} "
                     f"{fmt_line(p['line'])} Points",
            "tip": tip_by_matchup.get(matchup) or p.get("tipOffAt"),
        })
        prop_idx[p["player"].lower()] = uid
        prop_ids.append(uid)

    def resolve_leg(text):
        """Map one parlay leg string to a unit id, creating a fallback
        unit from the leg text alone if it is not on the card."""
        m = re.match(r"^(.+?) at (.+?) (Over|Under) ([0-9.]+)$", text)
        if m:
            matchup = f"{m.group(1)} at {m.group(2)}"
            key = (matchup, m.group(3), float(m.group(4)))
            if key in total_idx:
                return total_idx[key]
            uid = len(units)
            units.append({
                "id": uid, "kind": "total", "matchup": matchup,
                "away": m.group(1), "home": m.group(2),
                "direction": m.group(3), "line": float(m.group(4)),
                "label": text, "tip": tip_by_matchup.get(matchup),
            })
            total_idx[key] = uid
            warnings.append(f"leg not on card, made standalone: {text}")
            return uid
        m = re.match(r"^(.+?) ML$", text)
        if m:
            team = m.group(1)
            if team in ml_idx:
                return ml_idx[team]
            # find the game this team plays in from the slate rows
            for row in slate.get("games", []):
                matchup = row.get("matchup", "")
                away, _, home = matchup.partition(" at ")
                if team in (away, home):
                    uid = len(units)
                    units.append({
                        "id": uid, "kind": "ml", "matchup": matchup,
                        "away": away, "home": home,
                        "side": "away" if team == away else "home",
                        "team": team, "label": text,
                        "tip": tip_by_matchup.get(matchup),
                    })
                    ml_idx[team] = uid
                    warnings.append(
                        f"leg not on card, made standalone: {text}")
                    return uid
            warnings.append(f"leg could not be resolved: {text}")
            return None
        m = re.match(r"^(.+?) ([+-][0-9.]+)$", text)
        if m:
            team, line = m.group(1), float(m.group(2))
            if (team, line) in spread_idx:
                return spread_idx[(team, line)]
            warnings.append(f"leg could not be resolved: {text}")
            return None
        m = re.match(r"^(.+?) (Over|Under) ([0-9.]+)$", text)
        if m:
            player = m.group(1)
            if player.lower() in prop_idx:
                return prop_idx[player.lower()]
            warnings.append(f"leg could not be resolved: {text}")
            return None
        warnings.append(f"leg could not be parsed: {text}")
        return None

    parlays = []
    tickets = []
    fivex = payload.get("featured5x")
    if fivex:
        tickets.append(fivex)
    tickets.extend(payload.get("tickets", []))
    for t in tickets:
        leg_ids, leg_labels = [], []
        for leg in t.get("legs", []):
            uid = resolve_leg(leg)
            if uid is not None:
                leg_ids.append(uid)
                leg_labels.append(leg)
        parlays.append({
            "name": t.get("name", "Parlay"),
            "url": t.get("outlierUrl"),
            "legIds": leg_ids,
            "legLabels": leg_labels,
        })

    day = datetime.strptime(date_str, "%Y-%m-%d")
    card = {
        "date": date_str,
        "datesParam": date_str.replace("-", ""),
        "dateLabel": day.strftime("%A, %B %-d, %Y"),
        "units": units,
        "groups": groups,
        "propIds": prop_ids,
        "parlays": parlays,
    }
    return card, warnings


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
.record{ margin-top:14px; border:1px solid var(--gold); padding:12px 8px;
  font-size:23px; font-weight:700; letter-spacing:1px;
  text-transform:uppercase; }
.record .sub2{ display:block; font-size:17px; color:var(--white);
  margin-top:2px; }
.updated{ margin-top:10px; font-size:15px; font-weight:600;
  color:var(--dim); letter-spacing:1px; text-transform:uppercase; }
.backlink{ display:block; margin-top:12px; color:var(--gold);
  font-weight:700; letter-spacing:2px; text-transform:uppercase;
  text-decoration:none; font-size:17px; }
h2.sec{ font-size:24px; font-weight:700; letter-spacing:2px;
  text-transform:uppercase; margin:22px 0 4px; color:var(--white); }
h3.subsec{ font-size:19px; font-weight:700; letter-spacing:2px;
  text-transform:uppercase; margin:14px 0 2px; color:var(--gold); }
.pick{ background:var(--panel); border:1px solid var(--line);
  border-left:4px solid var(--line); padding:11px 14px; margin-bottom:9px; }
.pick.good{ border-left-color:var(--gold); }
.pick-top{ display:flex; justify-content:space-between; align-items:center;
  gap:10px; }
.pick-label{ font-size:20px; font-weight:700; }
.tag{ font-size:15px; font-weight:700; letter-spacing:1px;
  text-transform:uppercase; padding:3px 10px; white-space:nowrap;
  border:1px solid var(--white); color:var(--white); background:#000; }
.tag.good{ background:var(--gold); color:#000; border-color:var(--gold); }
.tag.dim{ border-color:var(--line); color:var(--dim); }
.pick-detail{ margin-top:3px; font-size:16.5px; font-weight:600;
  color:var(--white); }
.parlay{ background:var(--panel); border:1px solid var(--line);
  padding:13px 14px; margin-bottom:12px; }
.parlay-top{ display:flex; justify-content:space-between; align-items:center;
  gap:10px; }
.parlay-name{ font-size:21px; font-weight:700; letter-spacing:1px;
  text-transform:uppercase; }
.parlay ul{ list-style:none; margin:10px 0 4px; padding:0; }
.parlay li{ display:flex; justify-content:space-between; gap:10px;
  padding:6px 0; border-bottom:1px solid #262626; font-weight:600;
  font-size:17.5px; }
.parlay li:last-child{ border-bottom:none; }
.parlay li .tag{ font-size:13px; padding:2px 8px; }
.slip{ display:inline-block; margin-top:10px; padding:10px 18px;
  background:var(--gold); color:#000; font-weight:700; letter-spacing:1px;
  text-decoration:none; text-transform:uppercase; }
footer{ text-align:center; color:var(--dim); font-weight:600;
  letter-spacing:1px; margin-top:20px; text-transform:uppercase;
  font-size:14px; }
"""

JS = r"""
const CARD = /*__CARD__*/;
const SB_URL = 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=' + CARD.datesParam;
const SUM_URL = 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event=';

let games = {};     // "awayNick@homeNick" (normalized) -> live game state
let playerPts = {}; // normalized player name -> {pts, dnp, found}

function norm(s){ return (s || '').toLowerCase().replace(/[^a-z0-9]/g, ''); }
function gameKey(a, h){ return norm(a) + '@' + norm(h); }
function fmt(n){ const v = Math.round(n * 10) / 10; return (v % 1 === 0) ? String(v) : v.toFixed(1); }
function fmtSigned(n){ const v = Math.round(n * 10) / 10; return (v > 0 ? '+' : '') + fmt(v); }
function tipLabel(tip){
  if(!tip) return 'tip time TBA';
  const d = new Date(tip);
  if(isNaN(d)) return 'tip time TBA';
  return 'tips ' + d.toLocaleTimeString('en-US', {timeZone: 'America/Chicago', hour: 'numeric', minute: '2-digit'}) + ' CT';
}
async function fetchJSON(url){
  const r = await fetch(url);
  if(!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

/* ---------- status engine ----------
   Every unit resolves to:
   { tag, good, dim, detail, outcome }
   outcome: 'win' | 'loss' | 'push' | 'void' | 'pending'
   (win/loss/push/void only once the game is final)            */
function scheduled(u){
  const g = games[gameKey(u.away, u.home)];
  const tip = u.tip || (g && g.startTime);
  return { tag: 'SCHEDULED', good: false, dim: true, outcome: 'pending',
           detail: 'Not started | ' + tipLabel(tip) };
}
function clockText(g){
  if(g.state === 'post') return 'FINAL';
  if(g.period >= 5) return 'OT' + (g.period - 4) + ' ' + g.displayClock;
  return 'Q' + g.period + ' ' + g.displayClock;
}
function scoreText(u, g){
  return u.away + ' ' + g.awayScore + ' - ' + u.home + ' ' + g.homeScore;
}
function elapsedMinutes(g){
  // minutes of game time played, from period + seconds left on the clock
  if(g.clock == null) return null;
  const left = g.clock / 60;
  if(g.period <= 4) return (g.period - 1) * 12 + (12 - left);
  return 48 + (g.period - 5) * 5 + (5 - left);
}

function totalStatus(u, g){
  const combined = g.awayScore + g.homeScore;
  const base = scoreText(u, g) + ' | Now ' + combined + ' pts | Line ' + fmt(u.line);
  if(g.state === 'post'){
    if(combined === u.line)
      return { tag: 'PUSH', good: false, dim: true, outcome: 'push',
               detail: base + ' | FINAL' };
    const won = (u.direction === 'Over') ? (combined > u.line) : (combined < u.line);
    return { tag: won ? 'WIN' : 'LOSS', good: won, dim: false,
             outcome: won ? 'win' : 'loss', detail: base + ' | FINAL' };
  }
  const ct = clockText(g);
  if(combined > u.line){
    if(u.direction === 'Over')
      return { tag: 'WINNING', good: true, dim: false, outcome: 'pending',
               detail: base + ' | Over is in, it cannot lose | ' + ct };
    return { tag: 'LOSING', good: false, dim: false, outcome: 'pending',
             detail: base + ' | Already over the line | ' + ct };
  }
  if(combined === u.line){
    return { tag: 'TIED', good: false, dim: true, outcome: 'pending',
             detail: base + ' | Sitting exactly on the line | ' + ct };
  }
  const el = elapsedMinutes(g);
  if(el && el >= 2 && g.period <= 4){
    const proj = combined * 48 / el;
    const margin = (u.direction === 'Over') ? (proj - u.line) : (u.line - proj);
    const winning = margin > 0;
    return { tag: winning ? 'WINNING' : 'LOSING', good: winning, dim: false,
             outcome: 'pending',
             detail: base + ' | Pace projects ' + fmt(proj) + ' (' + fmtSigned(margin) + ' vs the line) | ' + ct };
  }
  const winningNow = (u.direction === 'Over') ? false : true;
  return { tag: winningNow ? 'WINNING' : 'LOSING', good: winningNow, dim: false,
           outcome: 'pending',
           detail: base + ' | ' + ct };
}

function spreadStatus(u, g){
  const teamScore = (u.side === 'away') ? g.awayScore : g.homeScore;
  const oppScore = (u.side === 'away') ? g.homeScore : g.awayScore;
  const adj = (teamScore - oppScore) + u.line;
  const base = scoreText(u, g) + ' | ' + u.team + ' ' + fmtSigned(u.line) +
               ' is ' + (adj > 0 ? 'covering by ' + fmt(adj) :
                          adj < 0 ? 'down ' + fmt(-adj) + ' against the number' :
                                    'exactly on the number');
  if(g.state === 'post'){
    if(adj === 0)
      return { tag: 'PUSH', good: false, dim: true, outcome: 'push', detail: base + ' | FINAL' };
    const won = adj > 0;
    return { tag: won ? 'WIN' : 'LOSS', good: won, dim: false,
             outcome: won ? 'win' : 'loss', detail: base + ' | FINAL' };
  }
  if(adj === 0)
    return { tag: 'TIED', good: false, dim: true, outcome: 'pending', detail: base + ' | ' + clockText(g) };
  const winning = adj > 0;
  return { tag: winning ? 'WINNING' : 'LOSING', good: winning, dim: false,
           outcome: 'pending', detail: base + ' | ' + clockText(g) };
}

function mlStatus(u, g){
  const teamScore = (u.side === 'away') ? g.awayScore : g.homeScore;
  const oppScore = (u.side === 'away') ? g.homeScore : g.awayScore;
  const diff = teamScore - oppScore;
  const base = scoreText(u, g) + ' | ' + u.team +
               (diff > 0 ? ' leads by ' + diff : diff < 0 ? ' trails by ' + (-diff) : ' is tied');
  if(g.state === 'post'){
    const won = diff > 0;
    return { tag: won ? 'WIN' : 'LOSS', good: won, dim: false,
             outcome: won ? 'win' : 'loss', detail: base + ' | FINAL' };
  }
  if(diff === 0)
    return { tag: 'TIED', good: false, dim: true, outcome: 'pending', detail: base + ' | ' + clockText(g) };
  const winning = diff > 0;
  return { tag: winning ? 'WINNING' : 'LOSING', good: winning, dim: false,
           outcome: 'pending', detail: base + ' | ' + clockText(g) };
}

function propStatus(u, g){
  const p = playerPts[norm(u.player)];
  const ct = clockText(g);
  if(g.state === 'post'){
    if(!p || !p.found || p.dnp)
      return { tag: 'VOID', good: false, dim: true, outcome: 'void',
               detail: u.player + ' did not play | FINAL' };
    const won = p.pts > u.line;
    return { tag: won ? 'WIN' : 'LOSS', good: won, dim: false,
             outcome: won ? 'win' : 'loss',
             detail: u.player + ' finished with ' + p.pts + ' pts | Line ' + fmt(u.line) + ' | FINAL' };
  }
  if(!p || !p.found)
    return { tag: 'NO STATS YET', good: false, dim: true, outcome: 'pending',
             detail: u.player + ' has no stats yet | Line ' + fmt(u.line) + ' | ' + ct + ' | ' + scoreText(u, g) };
  const pts = p.dnp ? 0 : p.pts;
  if(pts > u.line)
    return { tag: 'WINNING', good: true, dim: false, outcome: 'pending',
             detail: u.player + ' has ' + pts + ' pts | Over is in | Line ' + fmt(u.line) + ' | ' + ct };
  const target = Math.floor(u.line) + 1;
  const need = target - pts;
  return { tag: 'NEEDS ' + need + ' MORE', good: false, dim: false, outcome: 'pending',
           detail: u.player + ' has ' + pts + ' pts | Needs ' + need + ' more | Line ' + fmt(u.line) + ' | ' + ct + ' | ' + scoreText(u, g) };
}

function unitStatus(u){
  const g = games[gameKey(u.away, u.home)];
  if(!g || g.state === 'pre') return scheduled(u);
  if(u.kind === 'total') return totalStatus(u, g);
  if(u.kind === 'spread') return spreadStatus(u, g);
  if(u.kind === 'ml') return mlStatus(u, g);
  return propStatus(u, g);
}

function parlayStatus(p, statuses){
  const legs = p.legIds.map(id => statuses[id]);
  if(legs.some(s => s.outcome === 'loss'))
    return { tag: 'DEAD', good: false, note: 'A leg has lost. This parlay is done.' };
  const allFinal = legs.every(s => s.outcome !== 'pending');
  if(allFinal){
    if(legs.some(s => s.outcome === 'win'))
      return { tag: 'CASHED', good: true, note: 'Every leg is in. This parlay cashed.' };
    return { tag: 'PUSH', good: false, note: 'Every leg pushed or was void.' };
  }
  const inCount = legs.filter(s => s.outcome === 'win').length;
  const liveWin = legs.filter(s => s.outcome === 'pending' && s.good).length;
  let note = 'Still alive.';
  if(inCount) note += ' ' + inCount + ' leg' + (inCount > 1 ? 's' : '') + ' already in.';
  if(liveWin) note += ' ' + liveWin + ' more winning right now.';
  return { tag: 'ALIVE', good: liveWin > 0 || inCount > 0, note: note };
}

/* ---------- rendering ---------- */
function esc(s){
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
function tagHTML(s){
  return '<span class="tag' + (s.good ? ' good' : '') + (s.dim ? ' dim' : '') + '">' + esc(s.tag) + '</span>';
}
function pickHTML(u, s){
  return '<div class="pick' + (s.good ? ' good' : '') + '">' +
    '<div class="pick-top"><span class="pick-label">' + esc(u.label) + '</span>' + tagHTML(s) + '</div>' +
    '<div class="pick-detail">' + esc(s.detail) + '</div></div>';
}
function render(){
  const statuses = {};
  CARD.units.forEach(u => { statuses[u.id] = unitStatus(u); });

  let html = '';
  ['Totals', 'Spreads', 'Moneyline'].forEach(function(market){
    const ids = CARD.groups[market] || [];
    if(!ids.length) return;
    html += '<h3 class="subsec">' + market + '</h3>';
    ids.forEach(id => { const u = CARD.units[id]; html += pickHTML(u, statuses[id]); });
  });
  document.getElementById('gamePicks').innerHTML = html;

  html = '';
  CARD.propIds.forEach(id => { const u = CARD.units[id]; html += pickHTML(u, statuses[id]); });
  document.getElementById('props').innerHTML = html;

  html = '';
  let pCash = 0, pDead = 0, pAlive = 0;
  CARD.parlays.forEach(function(p){
    const ps = parlayStatus(p, statuses);
    if(ps.tag === 'CASHED') pCash++; else if(ps.tag === 'DEAD') pDead++; else if(ps.tag === 'ALIVE') pAlive++;
    html += '<div class="parlay"><div class="parlay-top"><span class="parlay-name">' + esc(p.name) +
      '</span>' + tagHTML({tag: ps.tag, good: ps.good, dim: ps.tag === 'PUSH'}) + '</div>';
    html += '<div class="pick-detail">' + esc(ps.note) + '</div><ul>';
    p.legIds.forEach(function(id, i){
      const s = statuses[id];
      html += '<li><span>' + esc(p.legLabels[i]) + '</span>' + tagHTML(s) + '</li>';
    });
    html += '</ul>';
    if(p.url) html += '<a class="slip" href="' + esc(p.url) + '" target="_blank" rel="noopener">Open This Slip</a>';
    html += '</div>';
  });
  document.getElementById('parlays').innerHTML = html;

  let w = 0, l = 0, push = 0, vd = 0, pend = 0;
  CARD.units.forEach(function(u){
    const o = statuses[u.id].outcome;
    if(o === 'win') w++; else if(o === 'loss') l++;
    else if(o === 'push') push++; else if(o === 'void') vd++;
    else pend++;
  });
  // the record counts the 35 card picks only (game picks + props);
  // parlay legs point at those same units, so nothing double counts.
  let rec = 'SETTLED ' + w + '-' + l;
  if(push) rec += ' | ' + push + ' PUSH';
  if(vd) rec += ' | ' + vd + ' VOID';
  rec += ' | ' + pend + ' PENDING';
  document.getElementById('recordLine').textContent = rec;
  document.getElementById('parlayLine').textContent =
    'PARLAYS: ' + pCash + ' CASHED | ' + pDead + ' DEAD | ' + pAlive + ' ALIVE';
}

/* ---------- polling ---------- */
async function refresh(){
  try{
    const sb = await fetchJSON(SB_URL);
    const fresh = {};
    const started = [];
    (sb.events || []).forEach(function(ev){
      const comp = (ev.competitions || [])[0];
      if(!comp) return;
      const st = comp.status || {};
      const tt = st.type || {};
      let away = null, home = null;
      (comp.competitors || []).forEach(function(c){
        const nm = (c.team && (c.team.shortDisplayName || c.team.displayName)) || '';
        const rec = { nick: nm, score: parseInt(c.score || '0', 10) || 0 };
        if(c.homeAway === 'away') away = rec;
        else if(c.homeAway === 'home') home = rec;
      });
      if(!away || !home) return;
      const g = { eventId: ev.id, state: tt.state || 'pre',
                  startTime: ev.date || null,
                  completed: !!tt.completed, period: st.period || 0,
                  clock: (typeof st.clock === 'number') ? st.clock : null,
                  displayClock: st.displayClock || '',
                  awayScore: away.score, homeScore: home.score };
      fresh[gameKey(away.nick, home.nick)] = g;
      if(g.state === 'in' || g.state === 'post') started.push(g);
    });
    games = fresh;
    await Promise.all(started.map(async function(g){
      try{
        const s = await fetchJSON(SUM_URL + g.eventId);
        const blocks = (s.boxscore && s.boxscore.players) || [];
        blocks.forEach(function(block){
          (block.statistics || []).forEach(function(stat){
            const labels = stat.labels || [];
            const pi = labels.indexOf('PTS');
            if(pi < 0) return;
            (stat.athletes || []).forEach(function(a){
              const nm = a.athlete && a.athlete.displayName;
              if(!nm) return;
              const key = norm(nm);
              if(a.didNotPlay){ playerPts[key] = { pts: 0, dnp: true, found: true }; return; }
              const raw = (a.stats || [])[pi];
              const pts = (raw == null) ? 0 : parseInt(raw, 10);
              playerPts[key] = { pts: isNaN(pts) ? 0 : pts, dnp: false, found: true };
            });
          });
        });
      }catch(e){ /* keep whatever we already had for this game */ }
    }));
    render();
    document.getElementById('updated').textContent = 'Last updated ' +
      new Date().toLocaleTimeString('en-US', {timeZone: 'America/Chicago', hour: 'numeric', minute: '2-digit', second: '2-digit'}) +
      ' CT | Auto-refreshes every 60 seconds';
  }catch(e){
    document.getElementById('updated').textContent = 'Live update failed | Retrying in 60 seconds';
  }
}

render();
refresh();
setInterval(refresh, 60000);
document.addEventListener('visibilitychange', function(){
  if(!document.hidden) refresh();
});
"""

HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="color-scheme" content="dark" />
<title>Dopamine Supreme Bets | Live Pick Tracker</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Rajdhani:wght@500;600;700&display=swap" rel="stylesheet" />
<style>/*__CSS__*/</style>
</head>
<body>
<div class="wrap">
<header>
<h1>Dopamine Supreme Bets</h1>
<div class="sub">Live Pick Tracker</div>
<div class="dateline">/*__DATELINE__*/</div>
<div class="record"><span id="recordLine">LOADING LIVE SCORES</span><span class="sub2" id="parlayLine"></span></div>
<div class="updated" id="updated">Loading live scores | Auto-refreshes every 60 seconds</div>
<a class="backlink" href="index.html">&larr; Back to Picks Arena</a>
</header>
<h2 class="sec">Game Picks</h2>
<div id="gamePicks"></div>
<h2 class="sec">Player Props</h2>
<div id="props"></div>
<h2 class="sec">Parlays</h2>
<div id="parlays"></div>
<footer>Dopamine Supreme Bets | Live Pick Tracker</footer>
</div>
<script>/*__JS__*/</script>
</body>
</html>
"""


def build(date_str, out_path):
    card, warnings = build_card(date_str)
    card_json = json.dumps(card, ensure_ascii=False)
    html_out = (HTML_TEMPLATE
                .replace("/*__CSS__*/", CSS)
                .replace("/*__DATELINE__*/", card["dateLabel"])
                .replace("/*__JS__*/", JS.replace("/*__CARD__*/", card_json)))
    Path(out_path).write_text(html_out, encoding="utf-8")
    n_games = sum(len(v) for v in card["groups"].values())
    print(f"date={date_str} game_picks={n_games} "
          f"props={len(card['propIds'])} parlays={len(card['parlays'])} "
          f"units={len(card['units'])} out={out_path}")
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)
    return card


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None,
                    help="YYYY-MM-DD, default today in America/Chicago")
    ap.add_argument("--out", default="live.html")
    args = ap.parse_args()
    date_str = args.date or datetime.now(
        ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
    build(date_str, args.out)


if __name__ == "__main__":
    main()
