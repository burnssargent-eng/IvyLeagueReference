"""Generate the static site from data/ivyref.db into site/.

Usage: python -m ivyref.build
Then preview: python -m http.server 8000 --directory site
"""
import datetime as dt
import json
import shutil
import sqlite3
from collections import defaultdict
from html import escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from . import stats as S
from .db import DB, ROOT
from .stats import ADV, C, Col, table

OUT = ROOT / "site"
SITE_URL = "https://ivyleaguereference.pages.dev"  # used for sitemap.xml and robots.txt
HERE = Path(__file__).resolve().parent
ENV = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True)
BASE = ENV.get_template("base.html")
BUILT = dt.date.today().isoformat()
PLAYER_SPAN = ""  # set in main() from the data, e.g. "2004-05 onward"
FULL_SCHEDULE_ERA = 2003  # before this the source is missing some non-conference games
PARTIAL = ("Overall record may be incomplete: the data source is missing some non-conference games "
           "before 2002-03. Ivy League records are complete.")
SEASON_NOTES = {2021: "The Ivy League canceled the 2020-21 season because of the COVID-19 pandemic. No games were played."}

# ---------------------------------------------------------------- helpers

def label(season):
    return f"{season - 1}-{str(season)[2:]}"


def write(path, title, body, crumbs=None):
    p = OUT / path.lstrip("/")
    if path.endswith("/"):
        p = p / "index.html"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(BASE.render(title=title, body=Markup(body), crumbs=crumbs or [], built=BUILT,
                                 player_span=PLAYER_SPAN))


def h1(title, sub=""):
    return f'<h1>{escape(title)}</h1>' + (f'<p class="sub">{sub}</p>' if sub else "")


def meta_box(lines, color=None):
    style = f' style="border-left-color:#{color}"' if color else ""
    return f'<div class="meta"{style}>' + "".join(f"<p>{l}</p>" for l in lines if l) + "</div>"


def ht(inches):
    return f"{inches // 12}-{inches % 12}" if inches else ""


def fmt_date(iso):
    if not iso:
        return ""
    return iso[:10]


def nice_date(iso):
    try:
        d = dt.date.fromisoformat(iso[:10])
        return d.strftime("%a, %b ") + str(d.day) + d.strftime(", %Y")
    except (TypeError, ValueError):
        return iso or ""


def wl_pct(w, l):
    return S.div(w, (w or 0) + (l or 0))


def links_row(items):
    return '<p class="links">' + " | ".join(f'<a href="{h}">{escape(n)}</a>' for n, h in items) + "</p>"


def grid(boxes):
    return '<div class="grid">' + "".join(boxes) + "</div>"


# ---------------------------------------------------------------- load

class Data:
    def __init__(self):
        con = sqlite3.connect(DB)
        con.row_factory = sqlite3.Row
        q = lambda sql, *a: [dict(r) for r in con.execute(sql, a)]  # noqa: E731
        self.teams = {t["team_id"]: t for t in q("SELECT * FROM teams")}
        self.team_seasons = {(t["team_id"], t["season"]): t for t in q("SELECT * FROM team_seasons")}
        self.ivy_by_season = defaultdict(set)
        for (tid, s), t in self.team_seasons.items():
            if t["conference"] in ("Ivy", "Ivy League") or self.teams.get(tid, {}).get("is_ivy"):
                self.ivy_by_season[s].add(tid)
        self.ivy_ids = {t for t, v in self.teams.items() if v["is_ivy"]}
        self.games = {gm["game_id"]: gm for gm in q("SELECT * FROM games ORDER BY date")}
        self.team_games = defaultdict(dict)  # game_id -> team_id -> row
        for r in q("SELECT * FROM team_games"):
            self.team_games[r["game_id"]][r["team_id"]] = S.ratios(r)
        self.players = {p["player_id"]: p for p in q("SELECT * FROM players")}
        self.rosters = defaultdict(list)  # (team, season) -> rows
        self.roster_by_player = defaultdict(list)
        for r in q("SELECT * FROM rosters"):
            self.rosters[(r["team_id"], r["season"])].append(r)
            self.roster_by_player[r["player_id"]].append(r)
        self.pseasons = q("SELECT * FROM player_seasons ORDER BY season, team_id")
        for r in self.pseasons:
            S.ratios(r)
            r["ts"] = r["ts"] if r["ts"] is not None else r.get("ts_calc")
            r["efg"] = r["efg"] if r["efg"] is not None else r.get("efg_calc")
        self.ps_by_player = defaultdict(list)
        self.ps_by_team = defaultdict(list)
        for r in self.pseasons:
            self.ps_by_player[r["player_id"]].append(r)
            self.ps_by_team[(r["team_id"], r["season"])].append(r)
        self.pgames = q("SELECT * FROM player_games")
        self.pg_by_game = defaultdict(list)
        self.pg_by_player = defaultdict(list)
        for r in self.pgames:
            S.ratios(r)
            self.pg_by_game[r["game_id"]].append(r)
            self.pg_by_player[r["player_id"]].append(r)
        self.polls = q("SELECT * FROM polls")
        self.draft = q("SELECT * FROM draft ORDER BY year, overall")
        self.seasons = sorted({g["season"] for g in self.games.values()} | set(self.ivy_by_season))
        self.box_seasons = sorted({g["season"] for g in self.team_games_iter_games()})
        self.compute_records()
        self.compute_polls()
        self.compute_leaders()

    def team_games_iter_games(self):
        for gid in self.team_games:
            if gid in self.games:
                yield self.games[gid]

    # -------- urls
    def team_url(self, tid, season=None):
        t = self.teams.get(tid)
        if not t or tid not in self.ivy_ids:
            return None
        return f"/schools/{t['slug']}/{season}.html" if season else f"/schools/{t['slug']}/"

    def team_link(self, tid, season=None, name=None):
        t = self.teams.get(tid, {})
        name = name or t.get("school") or "?"
        u = self.team_url(tid, season)
        return (name, u) if u else name

    def player_url(self, pid):
        p = self.players.get(pid)
        return f"/players/{p['slug']}.html" if p and p["is_ivy"] else None

    def player_link(self, pid, name=None):
        p = self.players.get(pid, {})
        name = name or p.get("name") or "?"
        u = self.player_url(pid)
        return (name, u) if u else name

    def is_ivy(self, tid, season):
        return tid in self.ivy_by_season.get(season, self.ivy_ids)

    @staticmethod
    def final(gm):
        return gm["home_pts"] is not None and gm["away_pts"] is not None and \
            (gm["home_pts"] or gm["away_pts"]) and (gm["status"] in (None, "final", "Final", "STATUS_FINAL"))

    def is_conf_tourney(self, gm):
        # The API files the Ivy tournament as regular season with no tournament name; it is only
        # marked by gameType TRNMNT between two Ivy schools, and by the game notes.
        t = (gm["tournament"] or "").lower()
        notes = (gm["notes"] or "").lower()
        both = self.is_ivy(gm["home_id"], gm["season"]) and self.is_ivy(gm["away_id"], gm["season"])
        return "ivy" in t or "ivy league tournament" in notes or (
            both and not t and (gm["game_type"] == "TRNMNT" or gm["season_type"] == "postseason"))

    # -------- records, standings, postseason
    def compute_records(self):
        rec = defaultdict(lambda: defaultdict(int))
        self.post = defaultdict(lambda: defaultdict(lambda: [0, 0]))  # (tid,s) -> tourney -> [w,l]
        self.team_sched = defaultdict(list)  # (tid, s) -> games
        self.h2h = defaultdict(lambda: [0, 0])  # (tid, opp) -> [w, l]
        for gm in self.games.values():
            s = gm["season"]
            for side, opp in (("home", "away"), ("away", "home")):
                tid = gm[f"{side}_id"]
                if not self.is_ivy(tid, s) and tid not in self.ivy_ids:
                    continue
                self.team_sched[(tid, s)].append(gm)
                if not self.final(gm):
                    continue
                won = gm[f"{side}_pts"] > gm[f"{opp}_pts"]
                r = rec[(tid, s)]
                r["w" if won else "l"] += 1
                oid = gm[f"{opp}_id"]
                self.h2h[(tid, oid)][0 if won else 1] += 1
                loc = "n" if gm["neutral"] else side[0]
                r[f"{loc}{'w' if won else 'l'}"] += 1
                both_ivy = self.is_ivy(tid, s) and self.is_ivy(oid, s)
                if both_ivy and gm["season_type"] != "postseason" and not self.is_conf_tourney(gm):
                    r["cw" if won else "cl"] += 1
                if gm["tournament"] or gm["season_type"] == "postseason" or self.is_conf_tourney(gm):
                    name = "Ivy Tournament" if self.is_conf_tourney(gm) else (gm["tournament"] or "Postseason")
                    self.post[(tid, s)][name][0 if won else 1] += 1
                r["pf"] += gm[f"{side}_pts"]
                r["pa"] += gm[f"{opp}_pts"]
        self.records = rec
        # a season is in progress while any of its games is not final
        # Only the latest season can be in progress; older seasons keep stale "scheduled" rows
        # for games that were never played.
        self.in_progress = {}
        latest = max((g["season"] for g in self.games.values()), default=None)
        if any(g["season"] == latest and (g["status"] or "").lower() in ("scheduled", "in_progress")
               for g in self.games.values()):
            self.in_progress[latest] = None
        for s in list(self.in_progress):
            done = [g["date"] for g in self.games.values() if g["season"] == s and self.final(g)]
            self.in_progress[s] = max(done) if done else None
        # conference finish & champions
        self.conf_rank = {}
        self.champions = defaultdict(list)
        for s, tids in self.ivy_by_season.items():
            rows = sorted(tids, key=lambda t: (-(wl_pct(rec[(t, s)]["cw"], rec[(t, s)]["cl"]) or 0),
                                               -rec[(t, s)]["cw"]))
            for t in rows:
                p = wl_pct(rec[(t, s)]["cw"], rec[(t, s)]["cl"]) or 0
                better = sum(1 for o in rows if (wl_pct(rec[(o, s)]["cw"], rec[(o, s)]["cl"]) or 0) > p)
                self.conf_rank[(t, s)] = better + 1
                if better == 0 and rec[(t, s)]["cw"] + rec[(t, s)]["cl"] > 0 and s not in self.in_progress:
                    self.champions[s].append(t)
                if rec[(t, s)]["cw"] + rec[(t, s)]["cl"] == 0:
                    self.conf_rank[(t, s)] = None

    def postseason_text(self, tid, s):
        out = []
        for name, (w, l) in sorted(self.post.get((tid, s), {}).items()):
            out.append(f"{name} ({w}-{l})")
        return "; ".join(out)

    def compute_polls(self):
        self.poll_summary = {}  # (tid, s) -> dict(pre, high, final, weeks)
        by = defaultdict(list)
        for p in self.polls:
            if (p["poll_type"] or "").lower() in ("ap", "ap top 25") and p["rank"]:
                by[(p["team_id"], p["season"])].append(p)
        self.ap_weeks = defaultdict(set)
        for p in self.polls:
            if (p["poll_type"] or "").lower().startswith("ap"):
                self.ap_weeks[p["season"]].add((p["season_type"] or "", p["week"] or 0))
        for key, rows in by.items():
            rows.sort(key=lambda p: (p["season_type"] != "preseason", p["week"] or 0))
            weeks = sorted(self.ap_weeks[key[1]], key=lambda w: (w[0] != "preseason", w[1]))
            pre = rows[0]["rank"] if weeks and (rows[0]["season_type"], rows[0]["week"] or 0) == weeks[0] else None
            final = rows[-1]["rank"] if weeks and (rows[-1]["season_type"], rows[-1]["week"] or 0) == weeks[-1] else None
            self.poll_summary[key] = dict(pre=pre, high=min(r["rank"] for r in rows), final=final, weeks=len(rows))

    # -------- league leaders per season (for bolding, like reference sites do)
    QUAL = {"fg_pct": ("fga", 100), "fg3_pct": ("fg3a", 40), "ft_pct": ("fta", 50), "ts": ("fga", 100),
            "efg": ("fga", 100), "fg2_pct": ("fg2a", 75)}

    def compute_leaders(self):
        self.lead_pg = set()   # (pid, season, key) led league per game
        self.lead_tot = set()  # (pid, season, key) led league in totals
        by_season = defaultdict(list)
        for r in self.pseasons:
            if r["g"]:
                by_season[r["season"]].append(r)
        for s, rows in by_season.items():
            maxg = max(r["g"] or 0 for r in rows)
            for key in ["pts", "trb", "ast", "stl", "blk", "orb", "drb", "fg", "fg3", "ft", "mp", "ws"]:
                best = max(rows, key=lambda r: r.get(key) or -1)
                if best.get(key):
                    self.lead_tot.add((best["player_id"], s, key))
                elig = [r for r in rows if (r["g"] or 0) >= 0.5 * maxg]
                if elig:
                    bpg = max(elig, key=lambda r: (r.get(key) or 0) / r["g"])
                    self.lead_pg.add((bpg["player_id"], s, key))
            for key, (att, mn) in self.QUAL.items():
                elig = [r for r in rows if (r.get(att) or 0) >= mn and r.get(key) is not None]
                if elig:
                    self.lead_pg.add((max(elig, key=lambda r: r[key])["player_id"], s, key))
                    self.lead_tot.add((max(elig, key=lambda r: r[key])["player_id"], s, key))


# ---------------------------------------------------------------- shared table builders

def player_season_row(d, r, mode, with_team=True, with_player=False):
    """mode: per_game | totals | per_40 | advanced"""
    base = dict(r)
    if mode == "per_game":
        base = S.per_game(r)
    elif mode == "per_40":
        base = S.per_40(r)
    base = S.ratios(base) if mode != "advanced" else base
    if mode in ("per_game", "per_40"):  # percentages come from totals, not averages
        for k in ("fg_pct", "fg2_pct", "fg3_pct", "ft_pct"):
            base[k] = r.get(k)
    base["season_l"] = (label(r["season"]), f"/seasons/{r['season']}.html")
    if with_team:
        base["team_l"] = d.team_link(r["team_id"], r["season"])
    if with_player:
        base["player_l"] = d.player_link(r["player_id"], r.get("name"))
    roster = next((x for x in d.roster_by_player.get(r["player_id"], [])
                   if x["season"] == r["season"] and x["team_id"] == r["team_id"]), None)
    base["class"] = roster["class"] if roster else None
    base["pos"] = (roster or {}).get("position") or r.get("position")
    return base


def player_cols(mode, lead_cols=("season_l", "team_l")):
    first = []
    for k in lead_cols:
        first.append({"season_l": Col("season_l", "Season", "str", "Season"),
                      "team_l": Col("team_l", "School", "str", "School"),
                      "player_l": Col("player_l", "Player", "str", "Player", "left"),
                      "class": Col("class", "Class", "str", "Class"),
                      "pos": Col("pos", "Pos", "str", "Position")}[k])
    if mode == "advanced":
        return first + [C("g:G"), C("mp:MP")] + ADV
    dec = mode in ("per_game", "per_40")
    mp = [C("mp:MP:1")] if mode == "per_game" else [C("mp:MP")]
    gcols = [C("g:G"), C("gs:GS")] if mode != "per_40" else [C("g:G")]
    return first + gcols + mp + S.shoot_cols(dec)


def career_row(rows, mode, labeltext):
    tot = S.sum_rows(rows)
    tot = S.ratios(tot)
    if mode == "advanced":
        for k in ("ows", "dws", "ws"):
            vals = [r.get(k) for r in rows if r.get(k) is not None]
            tot[k] = sum(vals) if vals else None
        tot["ws40"] = S.div(tot.get("ws"), tot.get("mp")) and tot["ws"] / tot["mp"] * 40
        tot["ts"], tot["efg"] = tot.get("ts_calc"), tot.get("efg_calc")
        tot["ast_tov"] = S.div(tot.get("ast"), tot.get("tov"))
    elif mode == "per_game":
        pct = {k: tot[k] for k in ("fg_pct", "fg2_pct", "fg3_pct", "ft_pct")}
        tot = dict(S.per_game(tot), **pct)
    elif mode == "per_40":
        pct = {k: tot[k] for k in ("fg_pct", "fg2_pct", "fg3_pct", "ft_pct")}
        tot = dict(S.per_40(tot), **pct)
    tot["season_l"] = labeltext
    return tot


def bold_map(d, rows, mode):
    leads = d.lead_tot if mode == "totals" else d.lead_pg
    out = defaultdict(set)
    for i, r in enumerate(rows):
        for key in ["pts", "trb", "ast", "stl", "blk", "orb", "drb", "fg", "fg3", "ft", "mp", "ws",
                    *d.QUAL]:
            if (r.get("player_id"), r.get("season"), key) in leads:
                out[key].add(i)
    return out


def game_result(d, gm, tid):
    side = "home" if gm["home_id"] == tid else "away"
    opp = "away" if side == "home" else "home"
    tp, op = gm[f"{side}_pts"], gm[f"{opp}_pts"]
    res = "" if tp is None or op is None else ("W" if tp > op else "L")
    loc = "N" if gm["neutral"] else ("" if side == "home" else "@")
    ot = len(json.loads(gm[f"{side}_periods"] or "[]")) - 2
    return dict(side=side, opp=opp, tp=tp, op=op, res=res, loc=loc, oid=gm[f"{opp}_id"],
                oname=gm[f"{opp}_name"], ot=("OT" if ot == 1 else f"{ot}OT") if ot > 0 else "")


def game_type(d, gm):
    if d.is_conf_tourney(gm):
        return "CTOURN"
    if gm["tournament"]:
        return gm["tournament"]
    if gm["season_type"] == "postseason":
        return "POST"
    return "CONF" if gm["conf_game"] and d.is_ivy(gm["home_id"], gm["season"]) and \
        d.is_ivy(gm["away_id"], gm["season"]) else "REG"


def box_url(d, gid):
    return f"/boxscores/{gid}.html"


# ---------------------------------------------------------------- pages: players

def build_players(d):
    ivy_players = [p for p in d.players.values() if p["is_ivy"]]
    search = []
    by_letter = defaultdict(list)
    for p in ivy_players:
        rows = sorted(d.ps_by_player.get(p["player_id"], []), key=lambda r: r["season"])
        ros = sorted(d.roster_by_player.get(p["player_id"], []), key=lambda r: r["season"])
        seasons = sorted({r["season"] for r in rows} | {r["season"] for r in ros if d.is_ivy(r["team_id"], r["season"])})
        teams = []
        for r in rows + ros:
            if d.is_ivy(r["team_id"], r["season"]) and r["team_id"] not in teams:
                teams.append(r["team_id"])
        if not seasons:
            gl = d.pg_by_player.get(p["player_id"], [])
            seasons = sorted({x["season"] for x in gl})
            teams = list(dict.fromkeys(x["team_id"] for x in gl if d.is_ivy(x["team_id"], x["season"])))
        yrs = "" if not seasons else label(seasons[0]) if len(seasons) == 1 else \
            f"{label(seasons[0])} to {label(seasons[-1])}"
        school_names = ", ".join(d.teams[t]["school"] for t in teams if t in d.teams)
        p["_seasons"], p["_teams"], p["_yrs"] = seasons, teams, yrs
        url = d.player_url(p["player_id"])
        search.append({"n": p["name"], "u": url, "d": f"{school_names} {yrs}".strip()})
        letter = ((p["last"] or p["name"] or "?")[0]).lower()
        by_letter[letter if letter.isalpha() else "other"].append(p)
        player_page(d, p, rows, ros, teams, school_names, yrs)

    # player index
    letters = "abcdefghijklmnopqrstuvwxyz"
    nav = '<p class="letters">' + " ".join(
        f'<a href="/players/{c}.html">{c.upper()}</a>' if by_letter.get(c) else f"<span>{c.upper()}</span>"
        for c in letters) + "</p>"
    write("/players/", "Players", h1("Ivy League Players Index") + nav +
          f"<p>{len(ivy_players):,} players with Ivy League statistics or roster entries.</p>",
          [("Home", "/"), ("Players", None)])
    for c, plist in by_letter.items():
        plist.sort(key=lambda p: ((p["last"] or p["name"] or "").lower(), (p["first"] or "").lower()))
        items = "".join(
            f'<p><a href="{d.player_url(p["player_id"])}">{escape(p["name"] or "")}</a> '
            f'({escape(p["_yrs"])}) <small>{escape(", ".join(d.teams[t]["school"] for t in p["_teams"] if t in d.teams))}</small></p>'
            for p in plist)
        write(f"/players/{c}.html", f"Players: {c.upper()}",
              h1(f"Players Index: {c.upper()}") + nav + f'<div class="plist">{items}</div>',
              [("Home", "/"), ("Players", "/players/"), (c.upper(), None)])
    return search


def player_page(d, p, rows, ros, teams, school_names, yrs):
    pid = p["player_id"]
    rows = [r for r in rows if d.is_ivy(r["team_id"], r["season"])]
    latest_roster = ros[-1] if ros else {}
    color = d.teams.get(teams[-1], {}).get("color") if teams else None
    bio = []
    pos = latest_roster.get("position") or p["position"]
    hw = ", ".join(x for x in [ht(latest_roster.get("height") or p["height"]),
                                f'{latest_roster.get("weight") or p["weight"]} lb' if (latest_roster.get("weight") or p["weight"]) else ""] if x)
    if pos or hw:
        bio.append(f"<strong>Position:</strong> {escape(pos or '')}" + (f" &nbsp;▪&nbsp; {hw}" if hw else ""))
    if p["hometown"] or p["state"]:
        bio.append(f"<strong>Hometown:</strong> {escape(', '.join(x for x in [p['hometown'], p['state']] if x))}")
    if p["dob"]:
        bio.append(f"<strong>Born:</strong> {escape(nice_date(p['dob']))}")
    if teams:
        bio.append("<strong>School:</strong> " + ", ".join(
            f'<a href="{d.team_url(t)}">{escape(d.teams[t]["school"])}</a>' for t in teams if t in d.teams))
    jerseys = sorted({r["jersey"] for r in ros if r.get("jersey")})
    if jerseys:
        bio.append(f"<strong>Number:</strong> {escape(', '.join(jerseys))}")
    dr = [x for x in d.draft if x["player_id"] == pid or (x["name"] == p["name"] and x["college_team_id"] in teams)]
    for x in dr:
        bio.append(f"<strong>NBA Draft:</strong> {escape(x['nba_team'] or '')}, round {x['round']}, pick {x['pick']} "
                   f"({x['overall']} overall), <a href=\"/draft/\">{x['year']} NBA Draft</a>")

    body = h1(p["name"] or "", escape(yrs)) + meta_box(bio, color)

    if rows:
        car = S.ratios(S.sum_rows(rows))
        summary = [("G", car.get("g"), "int"), ("PTS", S.div(car.get("pts"), car.get("g")), "1"),
                   ("TRB", S.div(car.get("trb"), car.get("g")), "1"), ("AST", S.div(car.get("ast"), car.get("g")), "1"),
                   ("FG%", car.get("fg_pct"), "pct"), ("3P%", car.get("fg3_pct"), "pct"),
                   ("FT%", car.get("ft_pct"), "pct"), ("eFG%", car.get("efg_calc"), "pct"),
                   ("WS", sum(r["ws"] for r in rows if r.get("ws") is not None) if any(r.get("ws") is not None for r in rows) else None, "1")]
        body += '<div class="summary"><span class="lbl">Career</span>' + "".join(
            f'<div><b>{k}</b><span>{S.FMT[f](v)}</span></div>' for k, v, f in summary) + "</div>"

        for mode, cap in (("per_game", "Per Game"), ("totals", "Totals"), ("per_40", "Per 40 Minutes"),
                          ("advanced", "Advanced")):
            tr = [player_season_row(d, r, mode) for r in rows]
            foot = [career_row(rows, mode, "Career")]
            if len(teams) > 1:
                for t in teams:
                    sub = [r for r in rows if r["team_id"] == t]
                    foot.append(career_row(sub, mode, f'{d.teams[t]["school"]} ({len(sub)} yrs)'))
            cols = player_cols(mode, ("season_l", "team_l", "class", "pos"))
            body += table(mode, cap, cols, tr, foot=foot, bold=bold_map(d, tr, mode) if mode != "advanced" else None,
                          note="Bold: led the Ivy League." if mode == "per_game" else None)

    gl = d.pg_by_player.get(pid, [])
    if gl:
        gseasons = sorted({x["season"] for x in gl})
        body += '<section class="table-wrap"><div class="section-head"><h2>Game Logs</h2></div><p>' + " ".join(
            f'<a class="pill" href="/players/{p["slug"]}/gamelog/{s}.html">{label(s)}</a>' for s in gseasons) + "</p></section>"
        # career highs
        highs = []
        for key, lab in (("pts", "Points"), ("trb", "Rebounds"), ("ast", "Assists"), ("stl", "Steals"),
                         ("blk", "Blocks"), ("fg", "Field goals"), ("fg3", "3-pointers"), ("ft", "Free throws"),
                         ("mp", "Minutes"), ("gmsc", "Game score")):
            best = max((x for x in gl if x.get(key) is not None), key=lambda x: x[key], default=None)
            if best and best[key]:
                gm = d.games.get(best["game_id"])
                gr = game_result(d, gm, best["team_id"]) if gm else None
                highs.append(dict(stat=lab, val=best[key],
                                  date=(fmt_date(gm["date"]), box_url(d, gm["game_id"])) if gm else None,
                                  opp=d.team_link(gr["oid"], gm["season"], gr["oname"]) if gr else None,
                                  loc=gr["loc"] if gr else ""))
        body += table("highs", "Career Highs (single game)", [
            Col("stat", "Stat", "str", ""), Col("val", "Value", "1" if True else "int", ""),
            Col("date", "Date", "str", "Date"), Col("loc", "", "str", ""), Col("opp", "Opponent", "str", "")],
            highs, sortable=False)
        for s in gseasons:
            gamelog_page(d, p, s, [x for x in gl if x["season"] == s])

    write(f"/players/{p['slug']}.html", f"{p['name']} College Stats", body,
          [("Home", "/"), ("Players", "/players/"), (p["name"], None)])


def gamelog_rows(d, logs):
    out = []
    logs = sorted(logs, key=lambda x: (d.games.get(x["game_id"]) or {}).get("date") or "")
    for i, x in enumerate(logs):
        gm = d.games.get(x["game_id"])
        if not gm:
            continue
        gr = game_result(d, gm, x["team_id"])
        r = dict(x)
        r.update(n=i + 1, date=(fmt_date(gm["date"]), box_url(d, gm["game_id"])),
                 team=d.team_link(x["team_id"], gm["season"]), loc=gr["loc"],
                 opp=d.team_link(gr["oid"], gm["season"], gr["oname"]),
                 res=f'{gr["res"]} {gr["tp"]}-{gr["op"]}' + (f' ({gr["ot"]})' if gr["ot"] else "") if gr["res"] else "",
                 gs=x["starter"], type=game_type(d, gm))
        out.append(r)
    return out


GAMELOG_COLS = [Col("n", "G", "int", "Game"), Col("date", "Date", "str", ""), Col("team", "School", "str", ""),
                Col("loc", "", "str", "@ = away, N = neutral"), Col("opp", "Opponent", "str", ""),
                Col("type", "Type", "str", "Game type"), Col("res", "Result", "str", ""),
                Col("gs", "GS", "int"), C("mp:MP")] + S.SHOOT + [C("gmsc:GmSc:1"), C("ortg:ORtg:1"), C("usg:USG%:pct100")]


def gamelog_page(d, p, s, logs):
    rows = gamelog_rows(d, logs)
    tot = S.ratios(S.sum_rows(logs))
    tot["n"] = len(rows)
    tot["date"] = "Totals"
    other = " ".join(f'<a class="pill" href="/players/{p["slug"]}/gamelog/{x}.html">{label(x)}</a>'
                     for x in p["_seasons"])
    body = h1(f"{p['name']} {label(s)} Game Log") + f"<p>{other}</p>" + table(
        "gamelog", f"{label(s)} Game Log", GAMELOG_COLS, rows, foot=[tot])
    write(f"/players/{p['slug']}/gamelog/{s}.html", f"{p['name']} {label(s)} Game Log", body,
          [("Home", "/"), ("Players", "/players/"), (p["name"], d.player_url(p["player_id"])),
           (f"{label(s)} Game Log", None)])


# ---------------------------------------------------------------- pages: schools

SCHED_COLS = [Col("n", "G", "int", "Game"), Col("date", "Date", "str", ""), Col("type", "Type", "str", "Game type"),
              Col("loc", "", "str", "@ = away, N = neutral"), Col("opp", "Opponent", "str", ""),
              Col("oconf", "Conf", "str", "Opponent conference"), Col("res", "W/L", "str", ""),
              C("tp:Tm"), C("op:Opp"), Col("ot", "OT", "str", "Overtime periods"),
              C("w:W"), C("l:L"), Col("streak", "Streak", "str", ""), Col("venue", "Arena", "str", "", "left")]


def schedule_rows(d, tid, s):
    games = sorted(d.team_sched.get((tid, s), []), key=lambda g: g["date"] or "")
    w = l = 0
    streak = ""
    out = []
    for i, gm in enumerate(games):
        gr = game_result(d, gm, tid)
        if gr["res"] and d.final(gm):
            w += gr["res"] == "W"
            l += gr["res"] == "L"
            if streak and streak[0] == gr["res"]:
                streak = f"{gr['res']} {int(streak.split()[1]) + 1}"
            else:
                streak = f"{gr['res']} 1"
        has_box = gm["game_id"] in d.team_games
        out.append(dict(n=i + 1, date=(fmt_date(gm["date"]), box_url(d, gm["game_id"])),
                        type=game_type(d, gm), loc=gr["loc"], opp=d.team_link(gr["oid"], s, gr["oname"]),
                        oconf=gm[f"{gr['opp']}_conf"], res=gr["res"], tp=gr["tp"], op=gr["op"], ot=gr["ot"],
                        w=w, l=l, streak=streak.replace(" ", " ") if gr["res"] else "", venue=gm["venue"],
                        _cls="" if has_box or s < 2003 else "nobox"))
    return out


def team_stat_totals(d, tid, s, opp=False):
    rows = []
    for gm in d.team_sched.get((tid, s), []):
        tg = d.team_games.get(gm["game_id"], {})
        if opp:
            row = next((v for k, v in tg.items() if k != tid), None)
        else:
            row = tg.get(tid)
        if row:
            rows.append(row)
    if not rows:
        return None
    tot = S.ratios(S.sum_rows(rows, S.COUNT + ["poss"]))
    tot["g"] = len(rows)
    tot["mp"] = sum(r["minutes"] or 40 for r in rows) * 5
    return tot


TEAM_COLS_TOT = [Col("who", "", "str", "", "left"), C("g:G"), C("mp:MP")] + S.SHOOT
TEAM_COLS_PG = [Col("who", "", "str", "", "left"), C("g:G"), C("mp:MP:1")] + S.shoot_cols(True)


def team_season_page(d, tid, s):
    t = d.teams[tid]
    rec = d.records.get((tid, s), {})
    ps = d.poll_summary.get((tid, s), {})
    ts = d.team_seasons.get((tid, s), {})
    prev_s = next((x for x in reversed(d.seasons) if x < s and (tid, x) in d.team_sched), None)
    next_s = next((x for x in d.seasons if x > s and (tid, x) in d.team_sched), None)
    pn = []
    if prev_s:
        pn.append((f"◀ {label(prev_s)} Season", f"/schools/{t['slug']}/{prev_s}.html"))
    pn.append((f"{t['school']} Index", f"/schools/{t['slug']}/"))
    if next_s:
        pn.append((f"{label(next_s)} Season ▶", f"/schools/{t['slug']}/{next_s}.html"))
    nav = links_row(pn)

    lines = [f"<strong>Record:</strong> {rec.get('w', 0)}-{rec.get('l', 0)} "
             f"({S.fpct(wl_pct(rec.get('w', 0), rec.get('l', 0)))} W-L%)"
             + (f" <small class='partial'>{PARTIAL}</small>" if s < FULL_SCHEDULE_ERA else "")]
    if d.is_ivy(tid, s):
        champ = " &nbsp;<b class='champ'>Ivy League Champions</b>" if tid in d.champions.get(s, []) else ""
        lines.append(f"<strong>Ivy League:</strong> {rec.get('cw', 0)}-{rec.get('cl', 0)}, "
                     f"{ordinal(d.conf_rank.get((tid, s))) + ' place' if d.conf_rank.get((tid, s)) else 'no games yet'} "
                     f"(<a href='/seasons/{s}.html'>{label(s)} Ivy League</a>){champ}")
    lines.append(f"<strong>Home:</strong> {rec.get('hw', 0)}-{rec.get('hl', 0)} &nbsp; "
                 f"<strong>Away:</strong> {rec.get('aw', 0)}-{rec.get('al', 0)} &nbsp; "
                 f"<strong>Neutral:</strong> {rec.get('nw', 0)}-{rec.get('nl', 0)}")
    g_ = rec.get("w", 0) + rec.get("l", 0)
    if g_:
        lines.append(f"<strong>PS/G:</strong> {rec['pf'] / g_:.1f} &nbsp; <strong>PA/G:</strong> {rec['pa'] / g_:.1f}")
    rl = []
    if ts.get("srs") is not None:
        rl.append(f"<strong>SRS:</strong> {ts['srs']:.2f}")
    if ts.get("elo") is not None:
        rl.append(f"<strong>Elo:</strong> {ts['elo']:.0f}")
    if ts.get("adj_net") is not None:
        rl.append(f"<strong>Adj. eff.:</strong> {ts['adj_ortg']:.1f} O / {ts['adj_drtg']:.1f} D "
                  f"({ts['adj_net']:+.1f}, {ordinal(ts['adj_rank']) + ' in Ivy' if ts['adj_rank'] else ''})")
    if rl:
        lines.append(" &nbsp; ".join(rl))
    if ps:
        lines.append(f"<strong>AP poll:</strong> Pre {ps['pre'] or '-'} &nbsp; High {ps['high']} &nbsp; Final {ps['final'] or '-'}")
    post = d.postseason_text(tid, s)
    if post:
        lines.append(f"<strong>Postseason:</strong> {escape(post)}")
    if t.get("venue"):
        lines.append(f"<strong>Arena:</strong> {escape(t['venue'])}")

    if s in d.in_progress:
        lines.insert(0, f"<em>Season in progress: stats through {fmt_date(d.in_progress[s]) or 'the first game'}.</em>")
    body = h1(f"{label(s)} {t['school']} {t.get('mascot') or ''} Roster and Stats") + nav + meta_box(lines, t.get("color"))

    # roster
    ros = d.rosters.get((tid, s), [])
    if ros:
        rr = []
        for r in sorted(ros, key=lambda r: int(r["jersey"]) if (r["jersey"] or "").isdigit() else 999):
            p = d.players.get(r["player_id"], {})
            rr.append(dict(no=r["jersey"], player=d.player_link(r["player_id"]), cls=r["class"], pos=r["position"],
                           ht=(r["height"], None, ht(r["height"])) if r["height"] else None, wt=r["weight"],
                           home=", ".join(x for x in [p.get("hometown"), p.get("state")] if x)))
        body += table("roster", "Roster", [
            Col("no", "#", "str", "Jersey"), Col("player", "Player", "str", "", "left"),
            Col("cls", "Class", "str", "Class (from first season on roster)"), Col("pos", "Pos", "str", "Position"),
            Col("ht", "Height", "int", "Height"), C("wt:Weight"), Col("home", "Hometown", "str", "", "left")], rr)

    prows = sorted(d.ps_by_team.get((tid, s), []), key=lambda r: -(r["mp"] or 0))
    if prows:
        for mode, cap in (("per_game", "Per Game"), ("totals", "Totals"), ("per_40", "Per 40 Minutes"),
                          ("advanced", "Advanced")):
            tr = [player_season_row(d, r, mode, with_team=False, with_player=True) for r in prows]
            if mode == "per_game":
                tr.sort(key=lambda r: -(r.get("pts") or 0))
            body += table(f"{mode}", cap, player_cols(mode, ("player_l", "class", "pos")), tr, rank=True,
                          bold=bold_map(d, tr, mode) if mode != "advanced" else None)

    tm, op = team_stat_totals(d, tid, s), team_stat_totals(d, tid, s, opp=True)
    if tm and op:
        tm["who"], op["who"] = "Team", "Opponent"
        pg = [dict(S.per_game(x), who=x["who"], **{k: x[k] for k in ("fg_pct", "fg2_pct", "fg3_pct", "ft_pct")})
              for x in (tm, op)]
        body += table("team_stats", "Team and Opponent Stats (per game)", TEAM_COLS_PG, pg, sortable=False)
        body += table("team_totals", "Team and Opponent Stats (totals)", TEAM_COLS_TOT, [tm, op], sortable=False)
        adv = [dict(who="Team", pace=S.div(tm["poss"], tm["mp"] / 5) and tm["poss"] / (tm["mp"] / 5) * 40,
                    ortg=S.div(tm["pts"], tm["poss"]) and 100 * tm["pts"] / tm["poss"],
                    drtg=S.div(op["pts"], op["poss"]) and 100 * op["pts"] / op["poss"],
                    ts=tm.get("ts_calc"), efg=tm.get("efg_calc"),
                    tov_pct=S.div(tm["tov"], tm["poss"]),
                    orb_pct=S.div(tm["orb"], (tm["orb"] or 0) + (op["drb"] or 0)),
                    ft_rate=S.div(tm["ft"], tm["fga"]),
                    o_efg=op.get("efg_calc"), o_tov=S.div(op["tov"], op["poss"]),
                    drb_pct=S.div(tm["drb"], (tm["drb"] or 0) + (op["orb"] or 0)),
                    o_ftr=S.div(op["ft"], op["fga"]))]
        body += table("team_adv", "Team Advanced and Four Factors", [
            Col("who", "", "str", ""), C("pace:Pace:1"), C("ortg:ORtg:1"), C("drtg:DRtg:1"),
            C("ts:TS%:pct"), C("efg:eFG%:pct"), Col("tov_pct", "TOV%", "pct100", "Turnovers per possession"),
            C("orb_pct:ORB%:pct100"), Col("ft_rate", "FT/FGA", "3", "Free throws made per FGA"),
            Col("o_efg", "Opp eFG%", "pct", ""), Col("o_tov", "Opp TOV%", "pct100", ""),
            Col("drb_pct", "DRB%", "pct100", "Defensive rebound %"), Col("o_ftr", "Opp FT/FGA", "3", "")],
            adv, sortable=False)

    body += table("schedule", "Schedule and Results", SCHED_COLS, schedule_rows(d, tid, s),
                  note="Type: REG = non-conference, CONF = Ivy League, CTOURN = Ivy League Tournament. "
                       "Gray rows have no box score.")
    write(f"/schools/{t['slug']}/{s}.html", f"{label(s)} {t['school']} Stats", body,
          [("Home", "/"), ("Schools", "/schools/"), (t["school"], f"/schools/{t['slug']}/"), (label(s), None)])


def ordinal(n):
    if not n:
        return "?"
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def build_schools(d):
    idx_rows = []
    search = []
    for tid in sorted(d.ivy_ids, key=lambda t: d.teams[t]["school"]):
        t = d.teams[tid]
        seasons = sorted(s for (x, s) in d.team_sched if x == tid)
        if not seasons:
            continue
        search.append({"n": t["school"], "u": f"/schools/{t['slug']}/", "d": "School"})
        rows = []
        W = L = CW = CL = titles = ncaa = ranked = 0
        for s in reversed(seasons):
            team_season_page(d, tid, s)
            rec = d.records.get((tid, s), {})
            ts = d.team_seasons.get((tid, s), {})
            ps = d.poll_summary.get((tid, s), {})
            top = max(d.ps_by_team.get((tid, s), []), key=lambda r: S.div(r["pts"], r["g"]) or 0, default=None)
            champ = tid in d.champions.get(s, [])
            W += rec.get("w", 0)
            L += rec.get("l", 0)
            CW += rec.get("cw", 0)
            CL += rec.get("cl", 0)
            titles += champ
            ncaa += "NCAA" in d.post.get((tid, s), {})
            ranked += bool(ps)
            rows.append(dict(
                season=(label(s), f"/schools/{t['slug']}/{s}.html"),
                conf=("Ivy", f"/seasons/{s}.html") if d.is_ivy(tid, s) else "",
                w=(rec.get("w", 0), None, f"{rec.get('w', 0)}†" if s < FULL_SCHEDULE_ERA else None),
                l=rec.get("l", 0), pct=wl_pct(rec.get("w", 0), rec.get("l", 0)),
                cw=rec.get("cw", 0), cl=rec.get("cl", 0), cpct=wl_pct(rec.get("cw", 0), rec.get("cl", 0)),
                fin=(ordinal(d.conf_rank.get((tid, s))) + ("*" if champ else "")) if d.conf_rank.get((tid, s)) else "",
                srs=ts.get("srs"), elo=ts.get("elo"), adj=ts.get("adj_net"),
                pre=ps.get("pre"), high=ps.get("high"), fin_ap=ps.get("final"),
                post=d.postseason_text(tid, s),
                top=(f"{top['name']} ({S.div(top['pts'], top['g']):.1f})", d.player_url(top["player_id"])) if top and top["g"] else "",
                _cls="champ-row" if champ else ""))
        body = h1(f"{t['school']} {t.get('mascot') or ''} Men's Basketball") + meta_box([
            f"<strong>Seasons:</strong> {len(seasons)} ({label(seasons[0])}"
            f"{'' if len(seasons) == 1 else ' to ' + label(seasons[-1])})",
            f"<strong>Record:</strong> {W}-{L}, {S.fpct(wl_pct(W, L))} W-L%"
            + (" <small class='partial'>(incomplete before 2002-03)</small>" if seasons[0] < FULL_SCHEDULE_ERA else ""),
            f"<strong>Ivy League record:</strong> {CW}-{CL}, {S.fpct(wl_pct(CW, CL))} W-L%",
            f"<strong>Ivy League titles (outright or shared):</strong> {titles}",
            f"<strong>NCAA Tournament appearances:</strong> {ncaa} &nbsp; <strong>Seasons in AP poll:</strong> {ranked}",
            f"<strong>Arena:</strong> {escape(t.get('venue') or '')}" if t.get("venue") else ""], t.get("color"))
        body += links_row([("All-time roster", f"/schools/{t['slug']}/players.html"),
                           ("School leaders", f"/schools/{t['slug']}/leaders.html"),
                           ("Opponent history", f"/schools/{t['slug']}/opponents.html")])
        body += table("seasons", "Season-by-Season", [
            Col("season", "Season", "str", ""), Col("conf", "Conf", "str", "Conference"), C("w:W"), C("l:L"),
            C("pct:W-L%:pct"), Col("cw", "Conf W", "int", "Ivy League wins"), Col("cl", "Conf L", "int", "Ivy League losses"),
            Col("cpct", "Conf W-L%", "pct", ""), Col("fin", "Finish", "str", "Ivy League finish (* = champion)"),
            C("srs:SRS:2"), C("elo:Elo:int"), Col("adj", "AdjEM", "1", "Adjusted efficiency margin"),
            Col("pre", "AP Pre", "int", "Preseason AP rank"), Col("high", "AP High", "int", "Highest AP rank"),
            Col("fin_ap", "AP Final", "int", "Final AP rank"), Col("post", "Postseason", "str", "", "left"),
            Col("top", "Leading Scorer", "str", "Points per game", "left")], rows,
            note="Highlighted rows: Ivy League champion (outright or shared, by regular-season conference record). "
                 "† " + PARTIAL)
        write(f"/schools/{t['slug']}/", f"{t['school']} Men's Basketball", body,
              [("Home", "/"), ("Schools", "/schools/"), (t["school"], None)])
        school_players_page(d, tid)
        school_leaders_page(d, tid)
        school_opponents_page(d, tid)
        idx_rows.append(dict(school=(t["school"], f"/schools/{t['slug']}/"), frm=label(seasons[0]), to=label(seasons[-1]),
                             yrs=len(seasons), w=W, l=L, pct=wl_pct(W, L), cw=CW, cl=CL, cpct=wl_pct(CW, CL),
                             titles=titles, ncaa=ncaa, ap=ranked))
    body = h1("Ivy League Schools") + table("schools", "Schools", [
        Col("school", "School", "str", "", "left"), Col("frm", "From", "str", ""), Col("to", "To", "str", ""),
        C("yrs:Yrs"), C("w:W"), C("l:L"), C("pct:W-L%:pct"), Col("cw", "Conf W", "int", ""), Col("cl", "Conf L", "int", ""),
        Col("cpct", "Conf W-L%", "pct", ""), Col("titles", "Ivy Titles", "int", "Outright or shared"),
        Col("ncaa", "NCAA", "int", "NCAA Tournament appearances"), Col("ap", "AP", "int", "Seasons ranked in AP poll")],
        idx_rows)
    write("/schools/", "Ivy League Schools", body, [("Home", "/"), ("Schools", None)])
    return search


def school_players_page(d, tid):
    t = d.teams[tid]
    by = defaultdict(list)
    for (x, s), rows in d.ps_by_team.items():
        if x == tid:
            for r in rows:
                by[r["player_id"]].append(r)
    for (x, s), ros in d.rosters.items():
        if x == tid:
            for r in ros:
                by.setdefault(r["player_id"], [])
    out = []
    for pid, rows in by.items():
        p = d.players.get(pid)
        if not p:
            continue
        ss = sorted({r["season"] for r in rows} | {r["season"] for r in d.roster_by_player[pid] if r["team_id"] == tid})
        tot = S.ratios(S.sum_rows(rows)) if rows else {}
        out.append(dict(player=d.player_link(pid), frm=label(ss[0]) if ss else "", to=label(ss[-1]) if ss else "",
                        yrs=len(ss), g=tot.get("g"), mp=tot.get("mp"), pts=tot.get("pts"), trb=tot.get("trb"),
                        ast=tot.get("ast"), stl=tot.get("stl"), blk=tot.get("blk"), fg_pct=tot.get("fg_pct"),
                        fg3_pct=tot.get("fg3_pct"), ft_pct=tot.get("ft_pct"),
                        ppg=S.div(tot.get("pts"), tot.get("g")), rpg=S.div(tot.get("trb"), tot.get("g")),
                        apg=S.div(tot.get("ast"), tot.get("g")), _last=ss[-1] if ss else 0))
    out.sort(key=lambda r: (-r["_last"], -(r["pts"] or 0)))
    body = h1(f"{t['school']} All-Time Roster") + table("players", "Players", [
        Col("player", "Player", "str", "", "left"), Col("frm", "From", "str", ""), Col("to", "To", "str", ""),
        C("yrs:Yrs"), C("g:G"), C("mp:MP"), C("pts:PTS"), C("trb:TRB"), C("ast:AST"), C("stl:STL"), C("blk:BLK"),
        C("fg_pct:FG%:pct"), C("fg3_pct:3P%:pct"), C("ft_pct:FT%:pct"),
        Col("ppg", "PTS/G", "1", "Points per game"), Col("rpg", "TRB/G", "1", "Rebounds per game"),
        Col("apg", "AST/G", "1", "Assists per game")], out)
    write(f"/schools/{t['slug']}/players.html", f"{t['school']} All-Time Roster", body,
          [("Home", "/"), ("Schools", "/schools/"), (t["school"], f"/schools/{t['slug']}/"), ("Players", None)])


def school_leaders_page(d, tid):
    t = d.teams[tid]
    rows = [r for r in d.pseasons if r["team_id"] == tid]
    games = [r for r in d.pgames if r["team_id"] == tid]
    body = h1(f"{t['school']} Career and Season Leaders") + leader_grids(d, rows, games, 10)
    write(f"/schools/{t['slug']}/leaders.html", f"{t['school']} Leaders", body,
          [("Home", "/"), ("Schools", "/schools/"), (t["school"], f"/schools/{t['slug']}/"), ("Leaders", None)])


def school_opponents_page(d, tid):
    t = d.teams[tid]
    rows = []
    for (a, b), (w, l) in d.h2h.items():
        if a == tid:
            meetings = [gm for gm in d.games.values()
                        if {gm["home_id"], gm["away_id"]} == {a, b} and d.final(gm)]
            last = max(meetings, key=lambda g: g["date"] or "", default=None)
            rows.append(dict(opp=d.team_link(b, name=d.teams.get(b, {}).get("school")), g=w + l, w=w, l=l,
                             pct=wl_pct(w, l),
                             first=label(min(g["season"] for g in meetings)) if meetings else "",
                             last=(fmt_date(last["date"]), box_url(d, last["game_id"])) if last else ""))
    rows.sort(key=lambda r: -r["g"])
    body = h1(f"{t['school']} Opponent History") + table("opponents", "Record vs. Opponents", [
        Col("opp", "Opponent", "str", "", "left"), C("g:G"), C("w:W"), C("l:L"), C("pct:W-L%:pct"),
        Col("first", "First", "str", "First season met (in data)"), Col("last", "Last Game", "str", "")], rows)
    write(f"/schools/{t['slug']}/opponents.html", f"{t['school']} Opponent History", body,
          [("Home", "/"), ("Schools", "/schools/"), (t["school"], f"/schools/{t['slug']}/"), ("Opponents", None)])


# ---------------------------------------------------------------- leaders

LEAD_STATS = [  # key, label, kind(total|pg|pct), fmt, career qualifier, season qualifier
    ("pts", "Points", "total", "int"), ("trb", "Total Rebounds", "total", "int"),
    ("ast", "Assists", "total", "int"), ("stl", "Steals", "total", "int"), ("blk", "Blocks", "total", "int"),
    ("fg", "Field Goals", "total", "int"), ("fg3", "3-Point Field Goals", "total", "int"),
    ("ft", "Free Throws", "total", "int"), ("orb", "Offensive Rebounds", "total", "int"),
    ("g", "Games Played", "total", "int"), ("mp", "Minutes Played", "total", "int"),
    ("ws", "Win Shares", "total", "1"),
    ("ppg", "Points Per Game", "pg", "1"), ("rpg", "Rebounds Per Game", "pg", "1"),
    ("apg", "Assists Per Game", "pg", "1"), ("spg", "Steals Per Game", "pg", "1"),
    ("bpg", "Blocks Per Game", "pg", "1"), ("mpg", "Minutes Per Game", "pg", "1"),
    ("fg_pct", "Field Goal Pct", "pct", "pct"), ("fg3_pct", "3-Point Field Goal Pct", "pct", "pct"),
    ("ft_pct", "Free Throw Pct", "pct", "pct"), ("ts", "True Shooting Pct", "pct", "pct"),
]
PG_BASE = {"ppg": "pts", "rpg": "trb", "apg": "ast", "spg": "stl", "bpg": "blk", "mpg": "mp"}
PCT_ATT = {"fg_pct": ("fga", 300, 100), "fg3_pct": ("fg3a", 150, 50), "ft_pct": ("fta", 150, 60),
           "ts": ("fga", 300, 100)}
GAME_STATS = [("pts", "Points"), ("trb", "Rebounds"), ("ast", "Assists"), ("stl", "Steals"), ("blk", "Blocks"),
              ("fg3", "3-Point Field Goals"), ("fg", "Field Goals"), ("ft", "Free Throws"), ("gmsc", "Game Score")]


def stat_value(r, key):
    if key in PG_BASE:
        return S.div(r.get(PG_BASE[key]), r.get("g"))
    if key == "ts":
        return r.get("ts_calc") if r.get("ts_calc") is not None else r.get("ts")
    return r.get(key)


def ranked(d, rows, key, kind, career, n):
    """rows: player season rows; career=True aggregates by player."""
    if career:
        agg = defaultdict(list)
        for r in rows:
            agg[r["player_id"]].append(r)
        cand = []
        for pid, rs in agg.items():
            tot = S.ratios(S.sum_rows(rs))
            wsv = [r["ws"] for r in rs if r.get("ws") is not None]
            tot["ws"] = sum(wsv) if wsv else None
            tot["player_id"] = pid
            tot["_sub"] = f"{label(min(r['season'] for r in rs))[:4]}-{str(max(r['season'] for r in rs))}"
            tot["_teams"] = {r["team_id"] for r in rs}
            cand.append(tot)
    else:
        cand = []
        for r in rows:
            c = dict(r)
            c["_sub"] = f"{label(r['season'])}"
            cand.append(c)
    if kind == "pg":
        cand = [c for c in cand if (c.get("g") or 0) >= (50 if career else 15)]
    if kind == "pct":
        att, cq, sq = PCT_ATT[key]
        cand = [c for c in cand if (c.get(att) or 0) >= (cq if career else sq)]
    cand = [c for c in cand if stat_value(c, key) is not None]
    cand.sort(key=lambda c: -stat_value(c, key))
    return cand[:n]


def leader_grids(d, rows, games, n):
    out = "<h2 class='grid-title'>Career Leaders</h2>"
    out += grid(leaders_boxes(d, rows, True, n))
    out += "<h2 class='grid-title'>Single-Season Leaders</h2>"
    out += grid(leaders_boxes(d, rows, False, n))
    out += "<h2 class='grid-title'>Single-Game Highs</h2>"
    out += grid(game_boxes(d, games, n))
    return out


def leaders_boxes(d, rows, career, n):
    boxes = []
    for key, lab, kind, fmt in LEAD_STATS:
        if career is False and key == "g":
            continue
        top = ranked(d, rows, key, kind, career, n)
        items = [(d.players.get(c["player_id"], {}).get("name", "?"), d.player_url(c["player_id"]) or "#",
                  stat_value(c, key), c["_sub"]) for c in top]
        if items:
            boxes.append(S.leaders_box(lab, items, fmt).replace(
                "<h4>", f'<h4><a href="/leaders/{key}_{"career" if career else "season"}.html">', 1).replace(
                "</h4>", "</a></h4>", 1))
    return boxes


def game_boxes(d, games, n):
    boxes = []
    for key, lab in GAME_STATS:
        top = sorted((g for g in games if g.get(key) is not None), key=lambda g: -g[key])[:n]
        items = [(g["name"] or "?", d.player_url(g["player_id"]) or "#", g[key],
                  fmt_date((d.games.get(g["game_id"]) or {}).get("date"))) for g in top]
        if items:
            boxes.append(S.leaders_box(lab, items, "1" if key == "gmsc" else "int").replace(
                "<h4>", f'<h4><a href="/leaders/{key}_game.html">', 1).replace("</h4>", "</a></h4>", 1))
    return boxes


def build_leaders(d):
    ivy_rows = [r for r in d.pseasons if d.is_ivy(r["team_id"], r["season"])]
    ivy_games = [g for g in d.pgames if d.is_ivy(g["team_id"], g["season"])]
    ps_seasons = sorted({r["season"] for r in d.pseasons})
    span = f"{label(ps_seasons[0])} to {label(ps_seasons[-1])}" if ps_seasons else ""
    body = h1("Ivy League Leaders and Records",
              f"Player statistics in this database cover {span}. Records before then are not included.")
    body += ('<p class="note">Qualifiers: per-game career leaders need 50 games, single-season 15 games. '
             "FG% / TS%: 300 FGA career, 100 season. 3P%: 150 / 50 3PA. FT%: 150 / 60 FTA.</p>")
    body += leader_grids(d, ivy_rows, ivy_games, 10)
    write("/leaders/", "Ivy League Leaders", body, [("Home", "/"), ("Leaders", None)])

    for key, lab, kind, fmt in LEAD_STATS:
        for career in (True, False):
            if not career and key == "g":
                continue
            top = ranked(d, ivy_rows, key, kind, career, 250)
            rows = []
            for c in top:
                p = d.players.get(c["player_id"], {})
                teams = c.get("_teams") or {c.get("team_id")}
                rows.append(dict(player=d.player_link(c["player_id"]), val=stat_value(c, key),
                                 yrs=c["_sub"] if career else (label(c["season"]), f"/seasons/{c['season']}.html"),
                                 school=", ".join(d.teams[t]["school"] for t in teams if t in d.teams),
                                 g=c.get("g")))
            which = "Career" if career else "Single-Season"
            body = h1(f"{which} Leaders: {lab}") + table("leaders", f"{which} {lab}", [
                Col("player", "Player", "str", "", "left"), Col("val", lab, fmt, ""),
                Col("yrs", "Years" if career else "Season", "str", ""), Col("school", "School", "str", ""),
                C("g:G")], rows, rank=True)
            write(f"/leaders/{key}_{'career' if career else 'season'}.html", f"{which} {lab} Leaders", body,
                  [("Home", "/"), ("Leaders", "/leaders/"), (f"{which} {lab}", None)])
    for key, lab in GAME_STATS:
        top = sorted((g for g in ivy_games if g.get(key) is not None), key=lambda g: -g[key])[:250]
        rows = []
        for g in top:
            gm = d.games.get(g["game_id"])
            gr = game_result(d, gm, g["team_id"]) if gm else {}
            rows.append(dict(player=d.player_link(g["player_id"], g["name"]), val=g[key],
                             date=(fmt_date(gm["date"]), box_url(d, g["game_id"])) if gm else "",
                             team=d.team_link(g["team_id"], g["season"]), loc=gr.get("loc", ""),
                             opp=d.team_link(gr.get("oid"), g["season"], gr.get("oname")) if gr else "",
                             res=f'{gr["res"]} {gr["tp"]}-{gr["op"]}' if gr.get("res") else "",
                             mp=g.get("mp"), pts=g.get("pts"), trb=g.get("trb"), ast=g.get("ast")))
        body = h1(f"Single-Game Highs: {lab}") + table("game_leaders", f"Single-Game {lab}", [
            Col("player", "Player", "str", "", "left"), Col("val", lab, "1" if key == "gmsc" else "int", ""),
            Col("date", "Date", "str", ""), Col("team", "School", "str", ""), Col("loc", "", "str", ""),
            Col("opp", "Opponent", "str", ""), Col("res", "Result", "str", ""), C("mp:MP"), C("pts:PTS"),
            C("trb:TRB"), C("ast:AST")], rows, rank=True)
        write(f"/leaders/{key}_game.html", f"Single-Game {lab} Leaders", body,
              [("Home", "/"), ("Leaders", "/leaders/"), (f"Single-Game {lab}", None)])


# ---------------------------------------------------------------- seasons

def standings_rows(d, s):
    rows = []
    for tid in d.ivy_by_season.get(s, []):
        if tid not in d.teams:
            continue
        rec = d.records.get((tid, s), {})
        ts = d.team_seasons.get((tid, s), {})
        ps = d.poll_summary.get((tid, s), {})
        g_ = rec.get("w", 0) + rec.get("l", 0)
        champ = tid in d.champions.get(s, [])
        rows.append(dict(team=(d.teams[tid]["school"] + ("*" if champ else ""), d.team_url(tid, s)),
                         cw=rec.get("cw", 0), cl=rec.get("cl", 0), cpct=wl_pct(rec.get("cw", 0), rec.get("cl", 0)),
                         w=(rec.get("w", 0), None, f"{rec.get('w', 0)}†" if s < FULL_SCHEDULE_ERA else None),
                l=rec.get("l", 0), pct=wl_pct(rec.get("w", 0), rec.get("l", 0)),
                         pf=S.div(rec.get("pf"), g_), pa=S.div(rec.get("pa"), g_),
                         srs=ts.get("srs"), elo=ts.get("elo"), adj=ts.get("adj_net"),
                         pre=ps.get("pre"), high=ps.get("high"), fin=ps.get("final"),
                         post=d.postseason_text(tid, s), _cls="champ-row" if champ else ""))
    rows.sort(key=lambda r: (-(r["cpct"] or 0), -r["cw"], -(r["pct"] or 0)))
    return rows


STAND_COLS = [Col("team", "School", "str", "* = Ivy League champion", "left"), Col("cw", "Conf W", "int", "Ivy wins"),
              Col("cl", "Conf L", "int", "Ivy losses"), Col("cpct", "Conf W-L%", "pct", ""), C("w:W"), C("l:L"),
              C("pct:W-L%:pct"), Col("pf", "PS/G", "1", "Points scored per game"),
              Col("pa", "PA/G", "1", "Points allowed per game"), C("srs:SRS:2"), C("elo:Elo:int"),
              Col("adj", "AdjEM", "1", "Adjusted efficiency margin"), Col("pre", "AP Pre", "int", ""),
              Col("high", "AP High", "int", ""), Col("fin", "AP Final", "int", ""),
              Col("post", "Postseason", "str", "", "left")]


def build_seasons(d):
    idx = []
    search = []
    for s in d.seasons:
        if not d.ivy_by_season.get(s):
            continue
        search.append({"n": f"{label(s)} Ivy League", "u": f"/seasons/{s}.html", "d": "Season"})
        st = standings_rows(d, s)
        champs = [d.teams[t]["school"] for t in d.champions.get(s, []) if t in d.teams]
        tourney = [gm for gm in d.games.values() if gm["season"] == s and d.is_conf_tourney(gm)]
        t_final = max(tourney, key=lambda g: g["date"] or "", default=None)
        t_champ = None
        if t_final and d.final(t_final):
            t_champ = t_final["home_id"] if t_final["home_pts"] > t_final["away_pts"] else t_final["away_id"]
        rows = [r for r in d.pseasons if r["season"] == s and d.is_ivy(r["team_id"], r["season"])]
        top = {}
        for key, lab in (("ppg", "PTS"), ("rpg", "TRB"), ("apg", "AST"), ("ws", "WS")):
            c = ranked(d, rows, key, "pg" if key != "ws" else "total", False, 1)
            if c:
                top[lab] = (d.players[c[0]["player_id"]]["name"], d.player_url(c[0]["player_id"]), stat_value(c[0], key))
        idx.append(dict(season=(label(s), f"/seasons/{s}.html"),
                        champ=", ".join(champs),
                        tchamp=d.team_link(t_champ, s) if t_champ else "",
                        pts=(f"{top['PTS'][0]} ({top['PTS'][2]:.1f})", top["PTS"][1]) if "PTS" in top else "",
                        trb=(f"{top['TRB'][0]} ({top['TRB'][2]:.1f})", top["TRB"][1]) if "TRB" in top else "",
                        ast=(f"{top['AST'][0]} ({top['AST'][2]:.1f})", top["AST"][1]) if "AST" in top else "",
                        ws=(f"{top['WS'][0]} ({top['WS'][2]:.1f})", top["WS"][1]) if "WS" in top else ""))

        prev_s = s - 1 if d.ivy_by_season.get(s - 1) else None
        next_s = s + 1 if d.ivy_by_season.get(s + 1) else None
        nav = links_row(([(f"◀ {label(prev_s)}", f"/seasons/{prev_s}.html")] if prev_s else []) +
                        [("Player stats", f"/seasons/{s}-players.html"), ("Schedule and results", f"/seasons/{s}-schedule.html"),
                         ("Box scores", f"/boxscores/{s}.html")] +
                        ([(f"{label(next_s)} ▶", f"/seasons/{next_s}.html")] if next_s else []))
        lines = [f"<strong>Regular season champion:</strong> {escape(', '.join(champs) or '-')}"]
        if s in d.in_progress:
            lines = [f"<em>Season in progress: results through {fmt_date(d.in_progress[s]) or 'the first game'}.</em>"]
        if t_champ:
            lines.append(f"<strong>Ivy League Tournament champion:</strong> {escape(d.teams[t_champ]['school'])}")
        for lab, v in top.items():
            lines.append(f"<strong>{lab} leader:</strong> <a href='{v[1]}'>{escape(v[0])}</a> ({v[2]:.1f})")
        body = h1(f"{label(s)} Ivy League Men's Basketball") + nav
        if s in SEASON_NOTES:
            body += meta_box([escape(SEASON_NOTES[s])])
            write(f"/seasons/{s}.html", f"{label(s)} Ivy League Season", body,
                  [("Home", "/"), ("Seasons", "/seasons/"), (label(s), None)])
            idx[-1]["champ"] = "Season canceled"
            continue
        body += meta_box(lines)
        body += table("standings", "Standings", STAND_COLS, st,
                      note="Conference record is regular-season Ivy League games only."
                           + (" " + PARTIAL if s < FULL_SCHEDULE_ERA else ""))

        # team stats
        tstats, ostats, adv = [], [], []
        for tid in d.ivy_by_season[s]:
            tm, op = team_stat_totals(d, tid, s), team_stat_totals(d, tid, s, opp=True)
            if not (tm and op):
                continue
            pct = lambda x: {k: x[k] for k in ("fg_pct", "fg2_pct", "fg3_pct", "ft_pct")}  # noqa: E731
            tstats.append(dict(S.per_game(tm), **pct(tm), who=d.team_link(tid, s)))
            ostats.append(dict(S.per_game(op), **pct(op), who=d.team_link(tid, s)))
            poss_g = S.div(tm["poss"], tm["g"])
            adv.append(dict(who=d.team_link(tid, s),
                            pace=S.div(tm["poss"], tm["mp"] / 5) and tm["poss"] / (tm["mp"] / 5) * 40,
                            ortg=S.div(tm["pts"], tm["poss"]) and 100 * tm["pts"] / tm["poss"],
                            drtg=S.div(op["pts"], op["poss"]) and 100 * op["pts"] / op["poss"],
                            net=(S.div(tm["pts"] - op["pts"], tm["poss"]) or 0) * 100 if tm["poss"] else None,
                            ts=tm.get("ts_calc"), efg=tm.get("efg_calc"), tov_pct=S.div(tm["tov"], tm["poss"]),
                            orb_pct=S.div(tm["orb"], (tm["orb"] or 0) + (op["drb"] or 0)),
                            o_efg=op.get("efg_calc"), o_tov=S.div(op["tov"], op["poss"]), poss=poss_g))
        if tstats:
            body += table("team_stats", "Team Per Game Stats", TEAM_COLS_PG[:1] + TEAM_COLS_PG[1:], tstats)
            body += table("opp_stats", "Opponent Per Game Stats", TEAM_COLS_PG, ostats)
            body += table("team_adv", "Team Advanced Stats", [
                Col("who", "School", "str", "", "left"), Col("poss", "Poss/G", "1", "Possessions per game"),
                C("pace:Pace:1"), C("ortg:ORtg:1"), C("drtg:DRtg:1"), Col("net", "NRtg", "1", "Net rating"),
                C("ts:TS%:pct"), C("efg:eFG%:pct"), Col("tov_pct", "TOV%", "pct100", ""), C("orb_pct:ORB%:pct100"),
                Col("o_efg", "Opp eFG%", "pct", ""), Col("o_tov", "Opp TOV%", "pct100", "")], adv)

        if rows:
            boxes = []
            for key, lab, kind, fmt in LEAD_STATS:
                if key in ("g", "mp"):
                    continue
                top5 = ranked(d, rows, key, kind, False, 5)
                if top5:
                    boxes.append(S.leaders_box(lab, [(d.players[c["player_id"]]["name"], d.player_url(c["player_id"]),
                                                      stat_value(c, key), d.teams.get(c["team_id"], {}).get("abbreviation") or "")
                                                     for c in top5], fmt))
            body += "<h2 class='grid-title'>League Leaders</h2>" + grid(boxes)

        post = [gm for gm in d.games.values() if gm["season"] == s and (gm["tournament"] or gm["season_type"] == "postseason"
                                                                      or d.is_conf_tourney(gm))
                and (d.is_ivy(gm["home_id"], s) or d.is_ivy(gm["away_id"], s))]
        if post:
            pr = []
            for gm in sorted(post, key=lambda g: g["date"] or ""):
                pr.append(dict(date=(fmt_date(gm["date"]), box_url(d, gm["game_id"])),
                               ev="Ivy League Tournament" if d.is_conf_tourney(gm) else (gm["tournament"] or "Postseason"),
                               away=d.team_link(gm["away_id"], s, gm["away_name"]), ap=gm["away_pts"],
                               home=d.team_link(gm["home_id"], s, gm["home_name"]), hp=gm["home_pts"],
                               notes=gm["notes"]))
            body += table("postseason", "Postseason", [
                Col("date", "Date", "str", ""), Col("ev", "Event", "str", "", "left"), Col("away", "Team", "str", "", "left"),
                C("ap:Pts"), Col("home", "Team", "str", "", "left"), C("hp:Pts"),
                Col("notes", "Notes", "str", "", "left")], pr, sortable=False)

        write(f"/seasons/{s}.html", f"{label(s)} Ivy League Season Summary", body,
              [("Home", "/"), ("Seasons", "/seasons/"), (label(s), None)])
        season_players_page(d, s, rows)
        season_schedule_page(d, s)

    body = h1("Ivy League Seasons") + table("seasons", "Seasons", [
        Col("season", "Season", "str", ""), Col("champ", "Regular Season Champion", "str", "", "left"),
        Col("tchamp", "Tournament Champion", "str", "", "left"), Col("pts", "Points Leader", "str", "PTS/G", "left"),
        Col("trb", "Rebounds Leader", "str", "TRB/G", "left"), Col("ast", "Assists Leader", "str", "AST/G", "left"),
        Col("ws", "Win Shares Leader", "str", "", "left")], list(reversed(idx)))
    write("/seasons/", "Ivy League Seasons", body, [("Home", "/"), ("Seasons", None)])
    return search, idx


def season_players_page(d, s, rows):
    if not rows:
        return
    body = h1(f"{label(s)} Ivy League Player Stats")
    for mode, cap in (("per_game", "Per Game"), ("totals", "Totals"), ("per_40", "Per 40 Minutes"),
                      ("advanced", "Advanced")):
        tr = [player_season_row(d, r, mode, with_player=True) for r in rows]
        tr.sort(key=lambda r: -(r.get("pts") or 0) if mode != "advanced" else -(r.get("ws") or 0))
        body += table(mode, cap, player_cols(mode, ("player_l", "team_l", "class", "pos")), tr, rank=True,
                      bold=bold_map(d, tr, mode) if mode != "advanced" else None)
    write(f"/seasons/{s}-players.html", f"{label(s)} Ivy League Player Stats", body,
          [("Home", "/"), ("Seasons", "/seasons/"), (label(s), f"/seasons/{s}.html"), ("Player Stats", None)])


def season_schedule_page(d, s):
    games = sorted((gm for gm in d.games.values() if gm["season"] == s and
                    (d.is_ivy(gm["home_id"], s) or d.is_ivy(gm["away_id"], s))), key=lambda g: g["date"] or "")
    rows = []
    for gm in games:
        ot = len(json.loads(gm["home_periods"] or "[]")) - 2
        rows.append(dict(date=(fmt_date(gm["date"]), box_url(d, gm["game_id"])),
                         away=d.team_link(gm["away_id"], s, gm["away_name"]), ap=gm["away_pts"],
                         home=d.team_link(gm["home_id"], s, gm["home_name"]), hp=gm["home_pts"],
                         ot=("OT" if ot == 1 else f"{ot}OT") if ot > 0 else "", type=game_type(d, gm),
                         att=gm["attendance"], venue=gm["venue"]))
    body = h1(f"{label(s)} Ivy League Schedule and Results") + table("schedule", "Schedule", [
        Col("date", "Date", "str", ""), Col("away", "Visitor", "str", "", "left"), C("ap:PTS"),
        Col("home", "Home", "str", "", "left"), C("hp:PTS"), Col("ot", "OT", "str", ""),
        Col("type", "Type", "str", ""), Col("att", "Attend.", "int", "Attendance"),
        Col("venue", "Arena", "str", "", "left")], rows)
    write(f"/seasons/{s}-schedule.html", f"{label(s)} Ivy League Schedule", body,
          [("Home", "/"), ("Seasons", "/seasons/"), (label(s), f"/seasons/{s}.html"), ("Schedule", None)])


# ---------------------------------------------------------------- box scores

BOX_COLS = [Col("player", "Starters", "str", "", "left"), C("mp:MP")] + S.SHOOT + [C("gmsc:GmSc:1"),
                                                                                  C("ortg:ORtg:1"), C("usg:USG%:pct100")]


def build_boxscores(d):
    by_season = defaultdict(list)
    for gm in d.games.values():
        s = gm["season"]
        if not (d.is_ivy(gm["home_id"], s) or d.is_ivy(gm["away_id"], s)):
            continue
        by_season[s].append(gm)
        boxscore_page(d, gm)
    for s, games in by_season.items():
        days = defaultdict(list)
        for gm in sorted(games, key=lambda g: g["date"] or ""):
            days[fmt_date(gm["date"])].append(gm)
        html = h1(f"{label(s)} Ivy League Box Scores")
        for day, gms in days.items():
            html += f"<h3 class='day'>{escape(nice_date(day))}</h3><div class='scores'>"
            for gm in gms:
                win_home = d.final(gm) and gm["home_pts"] > gm["away_pts"]
                html += (f"<div class='game'><table>"
                         f"<tr class='{'' if win_home else 'winner'}'><td>{team_html(d, gm['away_id'], s, gm['away_name'])}</td><td class='r'>{gm['away_pts'] if gm['away_pts'] is not None else ''}</td></tr>"
                         f"<tr class='{'winner' if win_home else ''}'><td>{team_html(d, gm['home_id'], s, gm['home_name'])}</td><td class='r'>{gm['home_pts'] if gm['home_pts'] is not None else ''}</td></tr>"
                         f"</table><a class='final' href='{box_url(d, gm['game_id'])}'>"
                         f"{'Box Score' if gm['game_id'] in d.team_games else 'Final'}</a></div>")
            html += "</div>"
        write(f"/boxscores/{s}.html", f"{label(s)} Box Scores", html,
              [("Home", "/"), ("Box Scores", "/boxscores/"), (label(s), None)])
    body = h1("Ivy League Box Scores") + "<p>" + " ".join(
        f'<a class="pill" href="/boxscores/{s}.html">{label(s)}</a>' for s in sorted(by_season, reverse=True)) + "</p>"
    write("/boxscores/", "Box Scores", body, [("Home", "/"), ("Box Scores", None)])


def team_html(d, tid, s, name):
    u = d.team_url(tid, s)
    return f'<a href="{u}">{escape(name or "")}</a>' if u else escape(name or "")


def boxscore_page(d, gm):
    s = gm["season"]
    hp, ap = json.loads(gm["home_periods"] or "[]"), json.loads(gm["away_periods"] or "[]")
    n = max(len(hp), len(ap))
    per_cols = [Col("team", "", "str", "", "left")] + [
        Col(f"p{i}", "1st 2nd".split()[i] if i < 2 else ("OT" if i == 2 else f"{i - 1}OT"), "int", "") for i in range(n)
    ] + [C("t:T")]
    lines = []
    for side, periods in (("away", ap), ("home", hp)):
        r = dict(team=d.team_link(gm[f"{side}_id"], s, gm[f"{side}_name"]), t=gm[f"{side}_pts"])
        for i, v in enumerate(periods):
            r[f"p{i}"] = v
        lines.append(r)
    title = f"{gm['away_name']} {gm['away_pts'] if gm['away_pts'] is not None else ''} {'vs.' if gm['neutral'] else '@'} " \
            f"{gm['home_name']} {gm['home_pts'] if gm['home_pts'] is not None else ''}"
    meta = [f"<strong>{escape(nice_date(gm['date']))}</strong>",
            escape(", ".join(x for x in [gm["venue"], gm["city"], gm["state"]] if x)),
            f"<strong>Attendance:</strong> {gm['attendance']:,}" if gm["attendance"] else "",
            f"<strong>Event:</strong> {escape(gm['tournament'])}" if gm["tournament"] else "",
            escape(gm["notes"]) if gm["notes"] else ""]
    body = h1(title.strip()) + meta_box(meta) + table("line_score", "Line Score", per_cols, lines, sortable=False)
    tg = d.team_games.get(gm["game_id"], {})
    if tg:
        ff = []
        for side in ("away", "home"):
            x = tg.get(gm[f"{side}_id"])
            if x:
                ff.append(dict(team=d.team_link(gm[f"{side}_id"], s, gm[f"{side}_name"]), pace=x["pace"],
                               efg=x["efg"] if x["efg"] is not None else x.get("efg_calc"),
                               tov=x["tov_pct"], orb=x["orb_pct"], ftr=x["ft_rate"], ortg=x["ortg"], poss=x["poss"]))
        body += table("four_factors", "Four Factors", [
            Col("team", "", "str", "", "left"), C("poss:Poss:1"), C("pace:Pace:1"), C("efg:eFG%:pct"),
            Col("tov", "TOV%", "pct100", "Turnover percentage"), C("orb:ORB%:pct100"),
            Col("ftr", "FTr", "pct", "Free throw rate"), C("ortg:ORtg:1")], ff, sortable=False)
    for side in ("away", "home"):
        tid = gm[f"{side}_id"]
        players = [p for p in d.pg_by_game.get(gm["game_id"], []) if p["team_id"] == tid]
        team_tot = tg.get(tid)
        if not players and not team_tot:
            continue
        starters = sorted([p for p in players if p["starter"]], key=lambda p: -(p["mp"] or 0))
        bench = sorted([p for p in players if not p["starter"]], key=lambda p: -(p["mp"] or 0))
        rows = []
        for p in starters:
            rows.append(dict(p, player=d.player_link(p["player_id"], p["name"])))
        if bench:
            rows.append(dict(player="Reserves", _cls="thead"))
            for p in bench:
                rows.append(dict(p, player=d.player_link(p["player_id"], p["name"]) if (p["mp"] or p["pts"]) else
                                 d.player_link(p["player_id"], p["name"])))
        foot = None
        if team_tot:
            foot = [dict(team_tot, player="Team Totals", mp=(team_tot["minutes"] or 40) * 5, gmsc=None, usg=None)]
        name = gm[f"{side}_name"] or ""
        body += table(f"box_{side}", f"{name} ({gm[f'{side}_pts'] if gm[f'{side}_pts'] is not None else ''}) Basic Box Score",
                      BOX_COLS, rows, foot=foot, sortable=False)
    if not tg and s >= 2003:
        body += "<p class='note'>No box score is available for this game.</p>"
    write(f"/boxscores/{gm['game_id']}.html", f"{title} Box Score", body,
          [("Home", "/"), ("Box Scores", "/boxscores/"), (label(s), f"/boxscores/{s}.html"), ("Box Score", None)])


# ---------------------------------------------------------------- misc pages

def build_h2h(d):
    ivy = sorted((t for t in d.ivy_ids if t in d.teams), key=lambda t: d.teams[t]["school"])
    cols = [Col("team", "", "str", "", "left")] + [Col(f"t{t}", d.teams[t]["abbreviation"] or d.teams[t]["school"][:4],
                                                       "str", d.teams[t]["school"]) for t in ivy]
    rows = []
    for a in ivy:
        r = dict(team=d.team_link(a))
        for b in ivy:
            w, l = d.h2h.get((a, b), [0, 0])
            r[f"t{b}"] = "" if a == b else f"{w}-{l}"
        rows.append(r)
    body = h1("Ivy League Head-to-Head Records") + "<p>Read across: row school's record against column school, all games in the database.</p>"
    body += table("h2h", "All-Time Head-to-Head", cols, rows, sortable=False)
    write("/h2h/", "Head-to-Head Records", body, [("Home", "/"), ("Head-to-Head", None)])


def build_polls(d):
    rows = []
    for (tid, s), ps in sorted(d.poll_summary.items(), key=lambda kv: (-kv[0][1], kv[1]["high"])):
        rows.append(dict(season=(label(s), f"/seasons/{s}.html"), team=d.team_link(tid, s), pre=ps["pre"],
                         high=ps["high"], fin=ps["final"], weeks=ps["weeks"]))
    body = h1("Ivy League Teams in the AP Poll") + table("ap", "AP Top 25 Appearances", [
        Col("season", "Season", "str", ""), Col("team", "School", "str", "", "left"), Col("pre", "Pre", "int", "Preseason rank"),
        Col("high", "High", "int", "Highest rank"), Col("fin", "Final", "int", "Final rank"),
        Col("weeks", "Weeks", "int", "Weeks ranked")], rows)
    weekly = defaultdict(list)
    for p in d.polls:
        weekly[p["season"]].append(p)
    for s in sorted(weekly, reverse=True):
        wr = [dict(week=(p["season_type"] or "")[:4].title() + f" wk {p['week']}", date=fmt_date(p["poll_date"]),
                   poll=p["poll_type"] or "", team=d.team_link(p["team_id"], s),
                   rank=p["rank"] if p["rank"] else ("RV", None, "RV"),
                   pts=p["points"], fpv=p["first_place"])
              for p in sorted(weekly[s], key=lambda p: (p["poll_type"] or "", p["season_type"] != "preseason", p["week"] or 0))]
        body += table(f"polls_{s}", f"{label(s)} Weekly Rankings", [
            Col("week", "Week", "str", ""), Col("date", "Date", "str", ""), Col("poll", "Poll", "str", ""),
            Col("team", "School", "str", "", "left"), Col("rank", "Rank", "int", "RV = receiving votes"), C("pts:Points"),
            Col("fpv", "1st", "int", "First-place votes")], wr)
    write("/polls/", "Ivy League Poll History", body, [("Home", "/"), ("Polls", None)])


def build_draft(d):
    rows = [dict(year=x["year"], rd=x["round"], pick=x["pick"], ovr=x["overall"],
                 player=d.player_link(x["player_id"], x["name"]) if x["player_id"] in d.players else x["name"],
                 school=d.team_link(x["college_team_id"]), team=x["nba_team"]) for x in d.draft]
    body = h1("Ivy League Players in the NBA Draft") + table("draft", "Draft Picks", [
        C("year:Year"), C("rd:Rd"), C("pick:Pick"), Col("ovr", "Overall", "int", ""),
        Col("player", "Player", "str", "", "left"), Col("school", "School", "str", ""),
        Col("team", "NBA Team", "str", "", "left")], list(reversed(rows)),
        note="Draft data begins with 2001." if rows else None) if rows else "<p>No Ivy League draft picks in the data.</p>"
    write("/draft/", "NBA Draft", body, [("Home", "/"), ("NBA Draft", None)])


def build_glossary():
    rows = [dict(k=k, v=v) for k, v in S.GLOSSARY.items()]
    body = h1("Glossary") + table("glossary", "Stat Abbreviations", [
        Col("k", "Abbrev.", "str", ""), Col("v", "Meaning", "str", "", "left")], rows, sortable=False)
    body += ("<p>Advanced player metrics (ORtg, DRtg, USG%, PORPAG, Win Shares) are computed by CollegeBasketballData.com. "
             "Team pace and ratings on season pages are computed here from box-score possessions.</p>")
    write("/about/glossary.html", "Glossary", body, [("Home", "/"), ("Glossary", None)])


def build_home(d, season_idx):
    latest = max((s for s in d.seasons if d.ivy_by_season.get(s)), default=None)
    body = ('<div class="hero"><h1>Ivy League Men\'s Basketball Stats, History and Records</h1>'
            '<p>Every Ivy League player, season, game and box score in the database, with leaders and records.</p></div>')
    if latest:
        body += f"<h2 class='grid-title'><a href='/seasons/{latest}.html'>{label(latest)} Standings</a></h2>"
        body += table("standings", f"{label(latest)} Standings", STAND_COLS[:7] + STAND_COLS[7:9], standings_rows(d, latest))
        rows = [r for r in d.pseasons if r["season"] == latest and d.is_ivy(r["team_id"], latest)]
        boxes = []
        for key, lab, kind, fmt in LEAD_STATS:
            if key in ("ppg", "rpg", "apg", "spg", "bpg", "fg3_pct"):
                top = ranked(d, rows, key, kind, False, 5)
                boxes.append(S.leaders_box(lab, [(d.players[c["player_id"]]["name"], d.player_url(c["player_id"]),
                                                  stat_value(c, key), d.teams.get(c["team_id"], {}).get("abbreviation") or "")
                                                 for c in top], fmt))
        body += f"<h2 class='grid-title'>{label(latest)} Leaders</h2>" + grid(boxes)
    sch = "".join(f'<li><a href="/schools/{d.teams[t]["slug"]}/">{escape(d.teams[t]["school"])}</a></li>'
                  for t in sorted(d.ivy_ids, key=lambda t: d.teams[t]["school"]) if t in d.teams)
    body += f"<h2 class='grid-title'>Schools</h2><ul class='inline'>{sch}</ul>"
    body += "<h2 class='grid-title'>Seasons</h2><p>" + " ".join(
        f'<a class="pill" href="/seasons/{s}.html">{label(s)}</a>' for s in sorted(d.ivy_by_season, reverse=True)) + "</p>"
    write("/", "Ivy League Men's Basketball Stats and History", body)


# ---------------------------------------------------------------- player season finder

FINDER_COLS = ["name", "url", "school", "abbr", "team_url", "season", "cls", "pos",
               "g", "gs", "mp_pg", "pts_pg", "trb_pg", "orb_pg", "drb_pg", "ast_pg", "stl_pg", "blk_pg",
               "tov_pg", "pf_pg", "fga_pg", "fg3_pg", "fg3a_pg", "fta_pg", "fg_pct", "fg2_pct", "fg3_pct",
               "ft_pct", "efg", "ts", "usg", "ortg", "drtg", "ws", "ws40", "pts", "trb", "ast", "fg3", "mp"]


def build_finder(d):
    """Write /data/player-seasons.json (computed stats only, never raw API responses) and /finder/."""
    rows = []
    for r in d.pseasons:
        if not d.is_ivy(r["team_id"], r["season"]) or not r["g"]:
            continue
        p = d.players.get(r["player_id"], {})
        t = d.teams.get(r["team_id"], {})
        roster = next((x for x in d.roster_by_player.get(r["player_id"], [])
                       if x["season"] == r["season"] and x["team_id"] == r["team_id"]), {})
        pg = lambda k: None if r.get(k) is None else round(r[k] / r["g"], 2)  # noqa: E731
        rnd = lambda v, n=3: None if v is None else round(v, n)  # noqa: E731
        vals = dict(
            name=p.get("name") or r["name"], url=d.player_url(r["player_id"]), school=t.get("school"),
            abbr=t.get("abbreviation"), team_url=d.team_url(r["team_id"], r["season"]), season=r["season"],
            cls=roster.get("class"), pos=roster.get("position") or r.get("position"),
            g=r["g"], gs=r["gs"], mp_pg=pg("mp"), pts_pg=pg("pts"), trb_pg=pg("trb"), orb_pg=pg("orb"),
            drb_pg=pg("drb"), ast_pg=pg("ast"), stl_pg=pg("stl"), blk_pg=pg("blk"), tov_pg=pg("tov"),
            pf_pg=pg("pf"), fga_pg=pg("fga"), fg3_pg=pg("fg3"), fg3a_pg=pg("fg3a"), fta_pg=pg("fta"),
            fg_pct=rnd(r.get("fg_pct")), fg2_pct=rnd(r.get("fg2_pct")), fg3_pct=rnd(r.get("fg3_pct")),
            ft_pct=rnd(r.get("ft_pct")), efg=rnd(r.get("efg")), ts=rnd(r.get("ts")), usg=rnd(r.get("usg"), 1),
            ortg=rnd(r.get("ortg"), 1), drtg=rnd(r.get("drtg"), 1), ws=rnd(r.get("ws"), 2),
            ws40=rnd(r.get("ws40"), 3), pts=r.get("pts"), trb=r.get("trb"), ast=r.get("ast"),
            fg3=r.get("fg3"), mp=r.get("mp"))
        rows.append([vals[c] for c in FINDER_COLS])
    (OUT / "data").mkdir(exist_ok=True)
    (OUT / "data" / "player-seasons.json").write_text(
        json.dumps({"cols": FINDER_COLS, "rows": rows}, separators=(",", ":")))
    schools = sorted(d.teams[t]["school"] for t in d.ivy_ids if t in d.teams)
    seasons = sorted({r[FINDER_COLS.index("season")] for r in rows})
    opt = lambda vals, sel=None: "".join(  # noqa: E731
        f'<option value="{escape(str(v))}"{" selected" if v == sel else ""}>{escape(str(lab))}</option>'
        for v, lab in vals)
    season_opts = [(s, label(s)) for s in seasons]
    body = h1("Player Season Finder", f"Find Ivy League player-seasons ({label(seasons[0])} to {label(seasons[-1])}) "
              "that meet every condition you set.") if seasons else h1("Player Season Finder")
    body += f"""
<form id="finder" class="finder" autocomplete="off">
  <fieldset><legend>Statistical conditions (all must be true)</legend>
    <div id="conds"></div>
    <button type="button" id="addcond" class="btn-link">+ Add condition</button>
    <p class="note">Percentages: type .550 or 55. Per-game stats are averages. Add a minimum like FGA/G &ge; 5
    to keep small samples out of percentage searches.</p>
  </fieldset>
  <fieldset><legend>Filters</legend>
    <label>From <select name="from">{opt(season_opts, seasons[0] if seasons else None)}</select></label>
    <label>To <select name="to">{opt(season_opts, seasons[-1] if seasons else None)}</select></label>
    <label>School <select name="school"><option value="">Any</option>{opt([(s, s) for s in schools])}</select></label>
    <label>Class <select name="cls"><option value="">Any</option>{opt([(c, c) for c in ("FR", "SO", "JR", "SR", "GR")])}</select></label>
    <label>Position <select name="pos"><option value="">Any</option>{opt([(p, p) for p in ("Guard", "Forward", "Center")])}</select></label>
    <label>Min games <input name="ming" type="number" min="0" value="10" style="width:4em"></label>
  </fieldset>
  <p><button type="submit" class="btn">Find players</button> <button type="button" id="reset" class="btn-link">Reset</button>
  <span id="status" class="note"></span></p>
</form>
<div id="results"></div>
<script src="/static/finder.js"></script>"""
    write("/finder/", "Player Season Finder", body, [("Home", "/"), ("Finder", None)])
    return len(rows)


def write_sitemap():
    """sitemap.xml + robots.txt. URLs use Cloudflare Pages' canonical form: no .html, and
    index.html served as its folder, so Google is never sent through a redirect."""
    urls = []
    for f in sorted(OUT.rglob("*.html")):
        rel = f.relative_to(OUT).as_posix()
        if rel.endswith("index.html"):
            rel = rel[: -len("index.html")]
        else:
            rel = rel[: -len(".html")]
        urls.append(f"{SITE_URL}/{rel}")
    if len(urls) > 50000:
        raise SystemExit("sitemap over 50,000 URLs: split it into a sitemap index")
    body = "".join(f"<url><loc>{escape(u)}</loc></url>\n" for u in urls)
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "</urlset>\n")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n")
    print(f"sitemap: {len(urls):,} URLs")


def main():
    if not DB.exists():
        raise SystemExit("Run python -m ivyref.db first.")
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "static").mkdir(parents=True)
    for f in (HERE / "static").iterdir():
        shutil.copy(f, OUT / "static" / f.name)
    d = Data()
    global PLAYER_SPAN
    ps_seasons = sorted({r["season"] for r in d.pseasons})
    PLAYER_SPAN = f"{label(ps_seasons[0])} onward" if ps_seasons else "no seasons yet"
    search = [{"n": "Player Season Finder", "u": "/finder/", "d": "Tool"}]
    print("players…"); search += build_players(d)
    print("schools…"); search += build_schools(d)
    print("seasons…"); s_search, idx = build_seasons(d); search += s_search
    print("leaders…"); build_leaders(d)
    print("box scores…"); build_boxscores(d)
    build_h2h(d); build_polls(d); build_draft(d); build_glossary(); build_home(d, idx)
    print(f"finder: {build_finder(d):,} player-seasons")
    (OUT / "search.json").write_text(json.dumps([x for x in search if x["u"]]))
    write_sitemap()
    n = sum(1 for _ in OUT.rglob("*.html"))
    print(f"Wrote {n:,} pages to {OUT}")


if __name__ == "__main__":
    main()
