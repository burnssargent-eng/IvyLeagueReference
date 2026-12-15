"""Load the raw API cache into a SQLite database (data/ivyref.db).

Rebuilt from scratch every run: python -m ivyref.db
"""
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

from .api import RAW, ROOT

DB = ROOT / "data" / "ivyref.db"

# Source-data fixes. The API files Penn's 1955-56 to 1994-95 Ivy games under "Penn State (Beaver)"
# (id 1353): 14 games a season, every one against an Ivy school. Remap them to Penn (227), but only
# when the opponent is an Ivy school, so a genuine Penn State-Beaver game is never touched.
TEAM_ID_FIXES = {1353: (227, "Pennsylvania")}

SCHEMA = """
CREATE TABLE teams (
  team_id INTEGER PRIMARY KEY, school TEXT, mascot TEXT, abbreviation TEXT,
  display_name TEXT, color TEXT, alt_color TEXT, slug TEXT UNIQUE, is_ivy INTEGER DEFAULT 0,
  venue TEXT, city TEXT, state TEXT
);
CREATE TABLE team_seasons (
  team_id INTEGER, season INTEGER, conference TEXT,
  srs REAL, elo REAL, adj_ortg REAL, adj_drtg REAL, adj_net REAL, adj_rank INTEGER,
  games INTEGER, pace REAL, minutes REAL, team_stats TEXT, opp_stats TEXT,
  PRIMARY KEY (team_id, season)
);
CREATE TABLE games (
  game_id INTEGER PRIMARY KEY, season INTEGER, season_type TEXT, date TEXT,
  neutral INTEGER, conf_game INTEGER, game_type TEXT, tournament TEXT, notes TEXT,
  status TEXT, attendance INTEGER,
  home_id INTEGER, home_name TEXT, home_conf TEXT, home_seed INTEGER, home_pts INTEGER, home_periods TEXT,
  away_id INTEGER, away_name TEXT, away_conf TEXT, away_seed INTEGER, away_pts INTEGER, away_periods TEXT,
  venue TEXT, city TEXT, state TEXT
);
CREATE TABLE team_games (
  game_id INTEGER, team_id INTEGER, opp_id INTEGER, season INTEGER, is_home INTEGER,
  minutes REAL, pace REAL, poss REAL, pts INTEGER,
  fg INTEGER, fga INTEGER, fg2 INTEGER, fg2a INTEGER, fg3 INTEGER, fg3a INTEGER, ft INTEGER, fta INTEGER,
  orb INTEGER, drb INTEGER, trb INTEGER, ast INTEGER, stl INTEGER, blk INTEGER, tov INTEGER, pf INTEGER,
  ortg REAL, ts REAL, efg REAL, tov_pct REAL, orb_pct REAL, ft_rate REAL,
  paint_pts INTEGER, fb_pts INTEGER, pts_off_tov INTEGER, largest_lead INTEGER,
  PRIMARY KEY (game_id, team_id)
);
CREATE TABLE players (
  player_id INTEGER PRIMARY KEY, name TEXT, first TEXT, last TEXT, slug TEXT UNIQUE,
  position TEXT, height INTEGER, weight INTEGER, hometown TEXT, state TEXT, country TEXT,
  dob TEXT, is_ivy INTEGER DEFAULT 0
);
CREATE TABLE rosters (
  player_id INTEGER, team_id INTEGER, season INTEGER, jersey TEXT, position TEXT,
  height INTEGER, weight INTEGER, start_season INTEGER, end_season INTEGER, class TEXT,
  PRIMARY KEY (player_id, team_id, season)
);
CREATE TABLE player_seasons (
  player_id INTEGER, team_id INTEGER, season INTEGER, name TEXT, position TEXT,
  g INTEGER, gs INTEGER, mp REAL, pts INTEGER,
  fg INTEGER, fga INTEGER, fg2 INTEGER, fg2a INTEGER, fg3 INTEGER, fg3a INTEGER, ft INTEGER, fta INTEGER,
  orb INTEGER, drb INTEGER, trb INTEGER, ast INTEGER, stl INTEGER, blk INTEGER, tov INTEGER, pf INTEGER,
  usg REAL, ortg REAL, drtg REAL, netrtg REAL, porpag REAL, efg REAL, ts REAL,
  ast_tov REAL, ft_rate REAL, orb_pct REAL, ows REAL, dws REAL, ws REAL, ws40 REAL,
  PRIMARY KEY (player_id, team_id, season)
);
CREATE TABLE player_games (
  game_id INTEGER, player_id INTEGER, team_id INTEGER, opp_id INTEGER, season INTEGER,
  name TEXT, position TEXT, starter INTEGER, ejected INTEGER, mp REAL, pts INTEGER,
  fg INTEGER, fga INTEGER, fg2 INTEGER, fg2a INTEGER, fg3 INTEGER, fg3a INTEGER, ft INTEGER, fta INTEGER,
  orb INTEGER, drb INTEGER, trb INTEGER, ast INTEGER, stl INTEGER, blk INTEGER, tov INTEGER, pf INTEGER,
  gmsc REAL, ortg REAL, drtg REAL, usg REAL, ts REAL, efg REAL,
  PRIMARY KEY (game_id, player_id)
);
CREATE TABLE polls (
  season INTEGER, season_type TEXT, week INTEGER, poll_date TEXT, poll_type TEXT,
  team_id INTEGER, rank INTEGER, points INTEGER, first_place INTEGER
);
CREATE TABLE draft (
  player_id INTEGER, name TEXT, college_team_id INTEGER, year INTEGER, round INTEGER,
  pick INTEGER, overall INTEGER, nba_team TEXT
);
CREATE INDEX pg_player ON player_games(player_id);
CREATE INDEX pg_team ON player_games(team_id, season);
CREATE INDEX g_season ON games(season);
CREATE INDEX ps_season ON player_seasons(season);
"""


def slugify(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def raw_files(prefix):
    """Cached files for an endpoint, e.g. prefix 'games' matches games__*.json only."""
    for p in sorted(RAW.glob(f"{prefix}__*.json")):
        yield p, json.loads(p.read_text())


def g(d, *keys):
    for k in keys:
        if d is None:
            return None
        d = d.get(k) if isinstance(d, dict) else None
    return d


def num(v):
    if v is None:
        return None
    try:
        return int(v) if float(v).is_integer() else float(v)
    except (TypeError, ValueError):
        return None


def frac(v):
    """API rate stats on a 0-100 scale -> fraction."""
    v = num(v)
    return None if v is None else v / 100


def parse_height(h):
    """Heights may be inches (int) or strings like 6-7 / 6' 7\"."""
    if h is None:
        return None
    if isinstance(h, (int, float)):
        return int(h)
    m = re.match(r"\s*(\d)\D+(\d{1,2})", str(h))
    if m:
        return int(m.group(1)) * 12 + int(m.group(2))
    return num(h)


def shooting(d):
    return [num(g(d, k, "made")) for k in ("fieldGoals", "twoPointFieldGoals", "threePointFieldGoals", "freeThrows")], \
        [num(g(d, k, "attempted")) for k in ("fieldGoals", "twoPointFieldGoals", "threePointFieldGoals", "freeThrows")]


def box_cols(d):
    (fg, fg2, fg3, ft), (fga, fg2a, fg3a, fta) = shooting(d)
    return dict(
        fg=fg, fga=fga, fg2=fg2, fg2a=fg2a, fg3=fg3, fg3a=fg3a, ft=ft, fta=fta,
        orb=num(g(d, "rebounds", "offensive")), drb=num(g(d, "rebounds", "defensive")),
        trb=num(g(d, "rebounds", "total")), ast=num(d.get("assists")),
        stl=num(d.get("steals")), blk=num(d.get("blocks")),
    )


def insert(con, table, row):
    cols = ",".join(row)
    con.execute(f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({','.join('?' * len(row))})",
                list(row.values()))


def class_label(season, start):
    if not start:
        return None
    yr = season - start + 1
    return {1: "FR", 2: "SO", 3: "JR", 4: "SR"}.get(yr, "GR" if yr > 4 else None)


def build():
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)

    # ---- teams (Ivy membership per season) ----
    ivy_ids = set()
    for _, rows in raw_files("teams"):
        for t in rows:
            ivy_ids.add(t["id"])
            insert(con, "teams", dict(
                team_id=t["id"], school=t.get("school"), mascot=t.get("mascot"),
                abbreviation=t.get("abbreviation"), display_name=t.get("displayName"),
                color=t.get("primaryColor"), alt_color=t.get("secondaryColor"),
                slug=slugify(t.get("school")), is_ivy=1, venue=t.get("currentVenue"),
                city=t.get("currentCity"), state=t.get("currentState")))
    ivy_conf_seasons = {}
    for p, rows in raw_files("teams"):
        m = re.search(r"season-(\d+)", p.name)
        if m:
            for t in rows:
                ivy_conf_seasons.setdefault(int(m.group(1)), set()).add(t["id"])

    def ensure_team(tid, name, conf=None):
        if tid is None or tid in ivy_ids:
            return
        if not con.execute("SELECT 1 FROM teams WHERE team_id=?", (tid,)).fetchone():
            slug = slugify(name)
            if con.execute("SELECT 1 FROM teams WHERE slug=?", (slug,)).fetchone():
                slug = f"{slug}-{tid}"
            insert(con, "teams", dict(team_id=tid, school=name, slug=slug, is_ivy=0))

    for season, tids in ivy_conf_seasons.items():
        for tid in tids:
            insert(con, "team_seasons", dict(team_id=tid, season=season, conference="Ivy"))

    # ---- games ----
    fixed = 0
    for _, rows in raw_files("games"):
        for x in rows:
            for side, other in (("home", "away"), ("away", "home")):
                fix = TEAM_ID_FIXES.get(x.get(f"{side}TeamId"))
                if fix and x.get(f"{other}TeamId") in ivy_ids:
                    x[f"{side}TeamId"], x[f"{side}Team"] = fix
                    x[f"{side}Conference"] = "Ivy"
                    fixed += 1
            ensure_team(x.get("homeTeamId"), x.get("homeTeam"))
            ensure_team(x.get("awayTeamId"), x.get("awayTeam"))
            insert(con, "games", dict(
                game_id=x["id"], season=x.get("season"), season_type=x.get("seasonType"),
                date=x.get("startDate"), neutral=int(bool(x.get("neutralSite"))),
                conf_game=int(bool(x.get("conferenceGame"))), game_type=x.get("gameType"),
                tournament=x.get("tournament"), notes=x.get("gameNotes"), status=x.get("status"),
                attendance=num(x.get("attendance")),
                home_id=x.get("homeTeamId"), home_name=x.get("homeTeam"), home_conf=x.get("homeConference"),
                home_seed=num(x.get("homeSeed")), home_pts=num(x.get("homePoints")),
                home_periods=json.dumps(x.get("homePeriodPoints") or []),
                away_id=x.get("awayTeamId"), away_name=x.get("awayTeam"), away_conf=x.get("awayConference"),
                away_seed=num(x.get("awaySeed")), away_pts=num(x.get("awayPoints")),
                away_periods=json.dumps(x.get("awayPeriodPoints") or []),
                venue=x.get("venue"), city=x.get("city"), state=x.get("state")))

    print(f"  remapped {fixed} games via TEAM_ID_FIXES")
    con.execute("DELETE FROM teams WHERE team_id IN (%s) AND team_id NOT IN "
                "(SELECT home_id FROM games UNION SELECT away_id FROM games)" % ",".join(map(str, TEAM_ID_FIXES)))

    # ---- team box scores ----
    for _, rows in raw_files("games_teams"):
        for x in rows:
            ensure_team(x.get("teamId"), x.get("team"))
            for side, tid, oid in (("teamStats", x.get("teamId"), x.get("opponentId")),
                                   ("opponentStats", x.get("opponentId"), x.get("teamId"))):
                d = x.get(side) or {}
                if not d:
                    continue
                if side == "opponentStats":
                    ensure_team(tid, x.get("opponent"))
                row = dict(game_id=x["gameId"], team_id=tid, opp_id=oid, season=x.get("season"),
                           is_home=int(bool(x.get("isHome"))) if side == "teamStats" else int(not x.get("isHome")),
                           minutes=num(x.get("gameMinutes")), pace=num(x.get("pace")),
                           poss=num(d.get("possessions")), pts=num(g(d, "points", "total")),
                           **box_cols(d),
                           tov=num(g(d, "turnovers", "total")), pf=num(g(d, "fouls", "total")),
                           ortg=num(d.get("rating")), ts=frac(d.get("trueShooting")),
                           efg=frac(g(d, "fourFactors", "effectiveFieldGoalPct")),
                           tov_pct=frac(g(d, "fourFactors", "turnoverRatio")),
                           orb_pct=frac(g(d, "fourFactors", "offensiveReboundPct")),
                           ft_rate=frac(g(d, "fourFactors", "freeThrowRate")),
                           paint_pts=num(g(d, "points", "inPaint")), fb_pts=num(g(d, "points", "fastBreak")),
                           pts_off_tov=num(g(d, "points", "offTurnovers")),
                           largest_lead=num(g(d, "points", "largestLead")))
                if side == "opponentStats" and con.execute(
                        "SELECT 1 FROM team_games WHERE game_id=? AND team_id=?", (x["gameId"], tid)).fetchone():
                    continue  # prefer the team's own row
                insert(con, "team_games", row)

    # ---- team season stats ----
    for _, rows in raw_files("stats_team_season"):
        for x in rows:
            con.execute("""INSERT INTO team_seasons (team_id, season, conference) VALUES (?,?,?)
                           ON CONFLICT DO NOTHING""", (x["teamId"], x["season"], x.get("conference")))
            con.execute("""UPDATE team_seasons SET games=?, pace=?, minutes=?, team_stats=?, opp_stats=?
                           WHERE team_id=? AND season=?""",
                        (num(x.get("games")), num(x.get("pace")), num(x.get("totalMinutes")),
                         json.dumps(x.get("teamStats")), json.dumps(x.get("opponentStats")),
                         x["teamId"], x["season"]))

    # ---- ratings ----
    for name, col in (("ratings_srs", "srs"), ("ratings_elo", "elo")):
        for _, rows in raw_files(name):
            for x in rows:
                val = x.get("rating") if col == "srs" else x.get("elo")
                con.execute(f"UPDATE team_seasons SET {col}=? WHERE team_id=? AND season=?",
                            (num(val), x["teamId"], x["season"]))
    for _, rows in raw_files("ratings_adjusted"):
        for x in rows:
            con.execute("""UPDATE team_seasons SET adj_ortg=?, adj_drtg=?, adj_net=?, adj_rank=?
                           WHERE team_id=? AND season=?""",
                        (num(x.get("offensiveRating")), num(x.get("defensiveRating")),
                         num(x.get("netRating")), num(g(x, "rankings", "net")), x["teamId"], x["season"]))

    # ---- players: rosters first (bio), then season stats, then box scores ----
    used_slugs = {}

    def ensure_player(pid, name, first=None, last=None, ivy=False, **bio):
        if pid is None:
            return
        row = con.execute("SELECT is_ivy FROM players WHERE player_id=?", (pid,)).fetchone()
        if row:
            if ivy and not row[0]:
                con.execute("UPDATE players SET is_ivy=1 WHERE player_id=?", (pid,))
            sets = {k: v for k, v in bio.items() if v is not None}
            if sets:
                con.execute(f"UPDATE players SET {','.join(k + '=COALESCE(' + k + ',?)' for k in sets)} "
                            f"WHERE player_id=?", [*sets.values(), pid])
            return
        if not first and name and " " in name:
            first, last = name.split(" ", 1)
        base = slugify(f"{first or ''} {last or name or pid}")
        used_slugs[base] = used_slugs.get(base, 0) + 1
        insert(con, "players", dict(player_id=pid, name=name, first=first, last=last,
                                    slug=f"{base}-{used_slugs[base]}", is_ivy=int(ivy), **bio))

    for _, rosters in raw_files("teams_roster"):
        for r in rosters:
            tid, season = r.get("teamId"), r.get("season")
            ivy = tid in ivy_conf_seasons.get(season, ivy_ids)
            if not ivy:
                continue
            for p in r.get("players") or []:
                h = p.get("hometown") or {}
                ht = parse_height(p.get("height"))
                ensure_player(p["id"], p.get("name"), p.get("firstName"), p.get("lastName"), ivy=True,
                              position=p.get("position"), height=ht, weight=num(p.get("weight")),
                              hometown=h.get("city"), state=h.get("state"), country=h.get("country"),
                              dob=p.get("dateOfBirth"))
                insert(con, "rosters", {
                    "player_id": p["id"], "team_id": tid, "season": season, "jersey": p.get("jersey"),
                    "position": p.get("position"), "height": ht, "weight": num(p.get("weight")),
                    "start_season": num(p.get("startSeason")), "end_season": num(p.get("endSeason")),
                    "class": class_label(season, num(p.get("startSeason")))})

    for _, rows in raw_files("stats_player_season"):
        for x in rows:
            ivy = x.get("teamId") in ivy_conf_seasons.get(x.get("season"), ivy_ids)
            ensure_player(x.get("athleteId"), x.get("name"), ivy=ivy, position=x.get("position"))
            ws = x.get("winShares") or {}
            insert(con, "player_seasons", dict(
                player_id=x.get("athleteId"), team_id=x.get("teamId"), season=x.get("season"),
                name=x.get("name"), position=x.get("position"), g=num(x.get("games")),
                gs=num(x.get("starts")), mp=num(x.get("minutes")), pts=num(x.get("points")),
                **box_cols(x), tov=num(x.get("turnovers")), pf=num(x.get("fouls")),
                usg=num(x.get("usage")), ortg=num(x.get("offensiveRating")),
                drtg=num(x.get("defensiveRating")), netrtg=num(x.get("netRating")),
                porpag=num(x.get("PORPAG")), efg=frac(x.get("effectiveFieldGoalPct")),
                ts=num(x.get("trueShootingPct")), ast_tov=num(x.get("assistsTurnoverRatio")),
                ft_rate=frac(x.get("freeThrowRate")), orb_pct=frac(x.get("offensiveReboundPct")),
                ows=num(ws.get("offensive")), dws=num(ws.get("defensive")),
                ws=num(ws.get("total")), ws40=num(ws.get("totalPer40"))))

    for _, rows in raw_files("games_players"):
        for x in rows:
            tid = x.get("teamId")
            ensure_team(tid, x.get("team"))
            ivy = tid in ivy_conf_seasons.get(x.get("season"), ivy_ids)
            for p in x.get("players") or []:
                pid = p.get("athleteId")
                ensure_player(pid, p.get("name"), ivy=ivy, position=p.get("position"))
                insert(con, "player_games", dict(
                    game_id=x["gameId"], player_id=pid, team_id=tid, opp_id=x.get("opponentId"),
                    season=x.get("season"), name=p.get("name"), position=p.get("position"),
                    starter=int(bool(p.get("starter"))), ejected=int(bool(p.get("ejected"))),
                    mp=num(p.get("minutes")), pts=num(p.get("points")), **box_cols(p),
                    tov=num(p.get("turnovers")), pf=num(p.get("fouls")), gmsc=num(p.get("gameScore")),
                    ortg=num(p.get("offensiveRating")), drtg=num(p.get("defensiveRating")),
                    usg=num(p.get("usage")), ts=frac(p.get("trueShootingPct")),
                    efg=frac(p.get("effectiveFieldGoalPct"))))

    # ---- polls ----
    seen = set()
    for _, rows in raw_files("rankings"):
        for x in rows:
            key = (x.get("season"), x.get("seasonType"), x.get("week"), x.get("pollType"), x.get("teamId"))
            if key in seen or x.get("teamId") not in ivy_ids:
                continue
            seen.add(key)
            insert(con, "polls", dict(
                season=x.get("season"), season_type=x.get("seasonType"), week=num(x.get("week")),
                poll_date=x.get("pollDate"), poll_type=x.get("pollType"), team_id=x.get("teamId"),
                rank=num(x.get("ranking")), points=num(x.get("points")),
                first_place=num(x.get("firstPlaceVotes"))))

    # ---- NBA draft (Ivy alumni only) ----
    for _, rows in raw_files("draft_picks"):
        for x in rows:
            if x.get("sourceTeamCollegeId") in ivy_ids:
                insert(con, "draft", dict(
                    player_id=x.get("athleteId"), name=x.get("name"),
                    college_team_id=x.get("sourceTeamCollegeId"), year=num(x.get("year")),
                    round=num(x.get("round")), pick=num(x.get("pick")),
                    overall=num(x.get("overall")), nba_team=x.get("draftTeam")))

    con.commit()
    # Scale check: these are stored as fractions; the API mixes 0-1 and 0-100 by endpoint.
    for t, col in (("team_games", "efg"), ("team_games", "ts"), ("player_games", "efg"),
                   ("player_seasons", "ts"), ("player_seasons", "efg"), ("player_seasons", "ft_rate")):
        for season, avg in con.execute(f"SELECT season, AVG({col}) FROM {t} GROUP BY season"):
            if avg is not None and not 0.15 < avg < 1.0:
                print(f"  WARNING: {t}.{col} averages {avg:.2f} in {season}; check the API's scale")
    for t, n in con.execute("SELECT name, 0 FROM sqlite_master WHERE type='table'").fetchall():
        cnt = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:15} {cnt:>8,}")
    con.close()


if __name__ == "__main__":
    build()
