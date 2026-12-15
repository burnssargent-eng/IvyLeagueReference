"""Stat column definitions, derived-stat math, and HTML table rendering."""
from html import escape

COUNT = ["fg", "fga", "fg2", "fg2a", "fg3", "fg3a", "ft", "fta",
         "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "pts"]

GLOSSARY = {
    "G": "Games", "GS": "Games started", "MP": "Minutes played", "FG": "Field goals",
    "FGA": "Field goal attempts", "FG%": "Field goal percentage", "2P": "2-point field goals",
    "2PA": "2-point attempts", "2P%": "2-point percentage", "3P": "3-point field goals",
    "3PA": "3-point attempts", "3P%": "3-point percentage", "FT": "Free throws",
    "FTA": "Free throw attempts", "FT%": "Free throw percentage", "ORB": "Offensive rebounds",
    "DRB": "Defensive rebounds", "TRB": "Total rebounds", "AST": "Assists", "STL": "Steals",
    "BLK": "Blocks", "TOV": "Turnovers", "PF": "Personal fouls", "PTS": "Points",
    "TS%": "True shooting %: PTS / (2 * (FGA + 0.44 * FTA))",
    "eFG%": "Effective FG%: (FG + 0.5 * 3P) / FGA", "3PAr": "3-point attempt rate: 3PA / FGA",
    "FTr": "Free throw rate: FTA / FGA", "ORB%": "Offensive rebound percentage",
    "ORB/TRB": "Share of the player's rebounds that were offensive",
    "USG%": "Usage percentage: share of team possessions used while on the floor",
    "AST/TO": "Assist-to-turnover ratio",
    "ORtg": "Offensive rating: points produced per 100 possessions",
    "DRtg": "Defensive rating: points allowed per 100 possessions",
    "NetRtg": "ORtg minus DRtg", "PORPAG": "Points over replacement per adjusted game",
    "OWS": "Offensive win shares", "DWS": "Defensive win shares", "WS": "Win shares",
    "WS/40": "Win shares per 40 minutes", "GmSc": "Game score (Hollinger)",
    "SRS": "Simple Rating System: margin of victory adjusted for schedule strength",
    "Elo": "Elo rating at season end", "AdjO": "Adjusted offensive efficiency",
    "AdjD": "Adjusted defensive efficiency", "AdjEM": "Adjusted efficiency margin",
    "Pace": "Possessions per 40 minutes", "Poss": "Possessions",
    "W": "Wins", "L": "Losses", "W-L%": "Win-loss percentage",
}


def div(a, b):
    if a is None or b in (None, 0):
        return None
    return a / b


def ratios(r):
    """Add shooting percentages and rate stats to a dict of counting stats."""
    r["fg_pct"] = div(r.get("fg"), r.get("fga"))
    r["fg2_pct"] = div(r.get("fg2"), r.get("fg2a"))
    r["fg3_pct"] = div(r.get("fg3"), r.get("fg3a"))
    r["ft_pct"] = div(r.get("ft"), r.get("fta"))
    if r.get("pts") is not None and r.get("fga") is not None and r.get("fta") is not None:
        r["ts_calc"] = div(r["pts"], 2 * (r["fga"] + 0.44 * r["fta"]))
    if r.get("fg") is not None and r.get("fg3") is not None:
        r["efg_calc"] = div(r["fg"] + 0.5 * r["fg3"], r.get("fga"))
    r["fg3a_rate"] = div(r.get("fg3a"), r.get("fga"))
    r["fta_rate"] = div(r.get("fta"), r.get("fga"))
    return r


def per(r, denom, keys=COUNT + ["mp"]):
    out = dict(r)
    for k in keys:
        out[k] = div(r.get(k), denom)
    return out


def per_game(r):
    return per(r, r.get("g"))


def per_40(r):
    out = per(r, r.get("mp"), COUNT)
    for k in COUNT:
        if out[k] is not None:
            out[k] *= 40
    return out


def sum_rows(rows, keys=COUNT + ["mp", "g", "gs"]):
    tot = {}
    for k in keys:
        vals = [r.get(k) for r in rows if r.get(k) is not None]
        tot[k] = sum(vals) if vals else None
    return tot


# ---------------- formatting ----------------

def f_int(v):
    return "" if v is None else f"{int(round(v)):,}" if abs(v) >= 10000 else str(int(round(v)))


def f1(v):
    return "" if v is None else f"{v:.1f}"


def f2(v):
    return "" if v is None else f"{v:.2f}"


def f3(v):
    return "" if v is None else f"{v:.3f}"


def fpct(v):
    """.452 style, as basketball box scores print percentages."""
    if v is None:
        return ""
    s = f"{v:.3f}"
    return s[1:] if s.startswith("0") else s


def fpct100(v):
    """Values already on a 0-100 scale, or 0-1 scale converted, shown as 23.4."""
    if v is None:
        return ""
    return f"{v * 100:.1f}" if abs(v) <= 1.5 else f"{v:.1f}"


def fstr(v):
    return "" if v is None else escape(str(v))


FMT = {"int": f_int, "1": f1, "2": f2, "3": f3, "pct": fpct, "pct100": fpct100, "str": fstr}


class Col:
    __slots__ = ("key", "label", "fmt", "tip", "cls")

    def __init__(self, key, label, fmt="int", tip=None, cls=None):
        self.key, self.label, self.fmt = key, label, fmt
        self.tip = tip if tip is not None else GLOSSARY.get(label, "")
        self.cls = cls


def C(spec):
    """'key:LABEL:fmt' shorthand -> Col."""
    parts = spec.split(":")
    return Col(parts[0], parts[1], parts[2] if len(parts) > 2 else "int")


SHOOT = [C(x) for x in (
    "fg:FG", "fga:FGA", "fg_pct:FG%:pct", "fg2:2P", "fg2a:2PA", "fg2_pct:2P%:pct",
    "fg3:3P", "fg3a:3PA", "fg3_pct:3P%:pct", "ft:FT", "fta:FTA", "ft_pct:FT%:pct",
    "orb:ORB", "drb:DRB", "trb:TRB", "ast:AST", "stl:STL", "blk:BLK", "tov:TOV", "pf:PF", "pts:PTS")]


def shoot_cols(decimal):
    """Shooting/box columns with counting stats as ints (totals) or 1-decimal (per game)."""
    if not decimal:
        return SHOOT
    return [Col(c.key, c.label, "1" if c.fmt == "int" else c.fmt) for c in SHOOT]


ADV = [C(x) for x in (
    "ts:TS%:pct", "efg:eFG%:pct", "fg3a_rate:3PAr:pct", "fta_rate:FTr:pct",
    "orb_pct:ORB/TRB:pct100", "usg:USG%:pct100", "ast_tov:AST/TO:2", "ortg:ORtg:1", "drtg:DRtg:1",
    "netrtg:NetRtg:1", "porpag:PORPAG:1", "ows:OWS:1", "dws:DWS:1", "ws:WS:1", "ws40:WS/40:3")]


# ---------------- HTML table ----------------

def cell(v, col):
    """v may be a raw value, or a (value, href) tuple, or (value, href, display)."""
    href = disp = None
    if isinstance(v, tuple):
        v, href, *rest = v
        disp = rest[0] if rest else None
    text = disp if disp is not None else FMT[col.fmt](v) if not isinstance(v, str) or col.fmt == "str" else escape(v)
    sort = "" if v is None else (escape(str(v)) if isinstance(v, str) else repr(round(v, 6)) if isinstance(v, float) else str(v))
    if href:
        text = f'<a href="{href}">{text}</a>'
    cls = f' class="{col.cls}"' if col.cls else ""
    return f'<td data-stat="{col.key}" data-sort="{sort}"{cls}>{text}</td>'


def table(tid, caption, cols, rows, foot=None, note=None, sortable=True, rank=False, bold=None):
    """Render a stats table. rows: list of dicts. foot: list of dicts (career/total rows).
    bold: dict key -> set of row indexes to highlight (league leaders)."""
    if not rows and not foot:
        return ""
    if rank:
        cols = [Col("_rk", "Rk", "int", "Rank")] + list(cols)
        rows = [dict(r, _rk=i + 1) for i, r in enumerate(rows)]
    head = "".join(
        f'<th data-stat="{c.key}"{f" data-tip={chr(34)}{escape(c.tip)}{chr(34)}" if c.tip else ""}'
        f'{" class=" + chr(34) + c.cls + chr(34) if c.cls else ""}>{escape(c.label)}</th>'
        for c in cols)
    body = []
    for i, r in enumerate(rows):
        tds = []
        for c in cols:
            td = cell(r.get(c.key), c)
            if bold and i in bold.get(c.key, ()):
                td = td.replace("<td ", '<td class="leader" ', 1)
            tds.append(td)
        cls = f' class="{r["_cls"]}"' if r.get("_cls") else ""
        body.append(f"<tr{cls}>{''.join(tds)}</tr>")
    tfoot = ""
    if foot:
        tfoot = "<tfoot>" + "".join(
            "<tr>" + "".join(cell(f.get(c.key), c) for c in cols) + "</tr>" for f in foot) + "</tfoot>"
    note_html = f'<p class="note">{note}</p>' if note else ""
    return f"""
<section class="table-wrap" id="all_{tid}">
  <div class="section-head"><h2>{escape(caption)}</h2>
    <div class="tools"><button class="csv" data-for="{tid}">Get as CSV</button>
    <button class="share-link" data-for="{tid}">Link to table</button></div></div>
  <div class="scroll"><table id="{tid}" class="stats{' sortable' if sortable else ''}">
    <thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody>{tfoot}</table></div>{note_html}
</section>"""


def leaders_box(title, rows, fmt="1"):
    """Small top-N box like a 'league leaders' panel. rows: (name, href, value, sub)."""
    items = "".join(
        f'<li><span class="lr">{i + 1}.</span> <a href="{h}">{escape(n)}</a>'
        f'{f" <small>{escape(s)}</small>" if s else ""} <span class="lv">{FMT[fmt](v)}</span></li>'
        for i, (n, h, v, s) in enumerate(rows))
    return f'<div class="leader-box"><h4>{escape(title)}</h4><ol>{items}</ol></div>'
