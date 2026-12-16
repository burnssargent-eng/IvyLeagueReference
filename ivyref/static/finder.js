// Player Season Finder: filters /data/player-seasons.json in the browser.
(function () {
  // key, label, format, help. Format: "1" one decimal, "pct" .xxx, "int", "2", "3".
  var STATS = [
    ["pts_pg", "PTS/G", "1", "Points per game"], ["trb_pg", "TRB/G", "1", "Rebounds per game"],
    ["ast_pg", "AST/G", "1", "Assists per game"], ["stl_pg", "STL/G", "1", "Steals per game"],
    ["blk_pg", "BLK/G", "1", "Blocks per game"], ["tov_pg", "TOV/G", "1", "Turnovers per game"],
    ["orb_pg", "ORB/G", "1", "Offensive rebounds per game"], ["drb_pg", "DRB/G", "1", "Defensive rebounds per game"],
    ["mp_pg", "MP/G", "1", "Minutes per game"], ["fga_pg", "FGA/G", "1", "Field goal attempts per game"],
    ["fg3_pg", "3P/G", "1", "3-pointers made per game"], ["fg3a_pg", "3PA/G", "1", "3-point attempts per game"],
    ["fta_pg", "FTA/G", "1", "Free throw attempts per game"], ["pf_pg", "PF/G", "1", "Fouls per game"],
    ["fg_pct", "FG%", "pct", "Field goal percentage"], ["fg2_pct", "2P%", "pct", "2-point percentage"],
    ["fg3_pct", "3P%", "pct", "3-point percentage"], ["ft_pct", "FT%", "pct", "Free throw percentage"],
    ["efg", "eFG%", "pct", "Effective field goal percentage"], ["ts", "TS%", "pct", "True shooting percentage"],
    ["usg", "USG%", "1", "Usage percentage"], ["ortg", "ORtg", "1", "Offensive rating"],
    ["drtg", "DRtg", "1", "Defensive rating"], ["ws", "WS", "2", "Win shares"], ["ws40", "WS/40", "3", "Win shares per 40"],
    ["g", "G", "int", "Games"], ["gs", "GS", "int", "Games started"], ["pts", "PTS", "int", "Total points"],
    ["trb", "TRB", "int", "Total rebounds"], ["ast", "AST", "int", "Total assists"], ["fg3", "3P", "int", "Total 3-pointers"],
    ["mp", "MP", "int", "Total minutes"]
  ];
  var BY = {}; STATS.forEach(function (s) { BY[s[0]] = s; });
  var SHOW = ["g", "gs", "mp_pg", "pts_pg", "trb_pg", "ast_pg", "stl_pg", "blk_pg", "tov_pg",
              "fg_pct", "fg3_pct", "ft_pct", "efg", "ts", "usg", "ortg", "ws"];
  var OPS = { ge: "≥", le: "≤", eq: "=" };
  var form = document.getElementById("finder"), conds = document.getElementById("conds");
  var out = document.getElementById("results"), status = document.getElementById("status");
  var data = null, sortKey = null;

  function fmt(v, f) {
    if (v === null || v === undefined || v === "") return "";
    if (f === "pct") { var s = v.toFixed(3); return s.charAt(0) === "0" ? s.slice(1) : s; }
    if (f === "int") return String(Math.round(v));
    return v.toFixed(f === "1" ? 1 : f === "2" ? 2 : 3);
  }
  function esc(s) { var d = document.createElement("div"); d.textContent = s == null ? "" : String(s); return d.innerHTML; }

  function addCond(key, op, val) {
    var row = document.createElement("div");
    row.className = "cond";
    row.innerHTML = '<select class="stat">' + STATS.map(function (s) {
      return '<option value="' + s[0] + '" title="' + esc(s[3]) + '">' + esc(s[1]) + "</option>";
    }).join("") + '</select> <select class="op">' + Object.keys(OPS).map(function (o) {
      return '<option value="' + o + '">' + OPS[o] + "</option>";
    }).join("") + '</select> <input class="val" type="text" inputmode="decimal" size="7" placeholder="value">' +
      ' <button type="button" class="btn-link rm" title="Remove">✕</button>';
    row.querySelector(".stat").value = key || "pts_pg";
    row.querySelector(".op").value = op || "ge";
    row.querySelector(".val").value = val == null ? "" : val;
    row.querySelector(".rm").onclick = function () { row.remove(); };
    conds.appendChild(row);
  }

  function readConds() {
    var list = [], bad = [];
    conds.querySelectorAll(".cond").forEach(function (row) {
      var key = row.querySelector(".stat").value, op = row.querySelector(".op").value;
      var raw = row.querySelector(".val").value.trim();
      if (raw === "") return;
      var v = parseFloat(raw);
      if (isNaN(v)) { bad.push(BY[key][1]); return; }
      if (BY[key][2] === "pct" && v > 1) v = v / 100;  // 55 -> .550
      list.push({ key: key, op: op, v: v, raw: raw });
    });
    return { list: list, bad: bad };
  }

  function pass(val, c) {
    if (val === null || val === undefined) return false;
    if (c.op === "ge") return val >= c.v - 1e-9;
    if (c.op === "le") return val <= c.v + 1e-9;
    var f = BY[c.key][2], tol = f === "pct" ? 0.0005 : f === "int" ? 0.5 : 0.05;
    return Math.abs(val - c.v) < tol;
  }

  function writeUrl(cs) {
    var p = new URLSearchParams();
    if (cs.length) p.set("f", cs.map(function (c) { return c.key + ":" + c.op + ":" + c.raw; }).join(","));
    ["from", "to", "school", "cls", "pos", "ming"].forEach(function (n) {
      var el = form.elements[n];
      if (el && el.value !== "" && !(n === "ming" && el.value === "10") &&
          !(n === "from" && el.selectedIndex === 0) && !(n === "to" && el.selectedIndex === el.options.length - 1))
        p.set(n, el.value);
    });
    if (sortKey) p.set("sort", sortKey);
    var q = p.toString();
    history.replaceState(null, "", location.pathname + (q ? "?" + q : ""));
  }

  function run() {
    var rc = readConds();
    if (rc.bad.length) { status.textContent = "Not a number: " + rc.bad.join(", "); return; }
    var cs = rc.list;
    var col = {}; data.cols.forEach(function (c, i) { col[c] = i; });
    var from = +form.elements.from.value, to = +form.elements.to.value;
    var school = form.elements.school.value, cls = form.elements.cls.value, pos = form.elements.pos.value;
    var ming = +form.elements.ming.value || 0;
    var hits = data.rows.filter(function (r) {
      if (r[col.season] < from || r[col.season] > to) return false;
      if (school && r[col.school] !== school) return false;
      if (cls && r[col.cls] !== cls) return false;
      if (pos && (r[col.pos] || "").indexOf(pos) < 0) return false;
      if ((r[col.g] || 0) < ming) return false;
      for (var i = 0; i < cs.length; i++) if (!pass(r[col[cs[i].key]], cs[i])) return false;
      return true;
    });
    var key = sortKey && col[sortKey] !== undefined ? sortKey : (cs.length ? cs[0].key : "pts_pg");
    var asc = cs.length && cs[0].key === key && cs[0].op === "le";
    hits.sort(function (a, b) {
      var x = a[col[key]], y = b[col[key]];
      if (x == null) return 1; if (y == null) return -1;
      return asc ? x - y : y - x;
    });
    writeUrl(cs);
    render(hits, col, cs, key, asc);
  }

  function render(hits, col, cs, key, asc) {
    var shown = SHOW.slice();
    cs.forEach(function (c) { if (shown.indexOf(c.key) < 0) shown.push(c.key); });
    var condKeys = cs.map(function (c) { return c.key; });
    var desc = cs.length ? cs.map(function (c) { return BY[c.key][1] + " " + OPS[c.op] + " " + fmt(c.v, BY[c.key][2] === "int" ? "1" : BY[c.key][2]).replace(/\.0$/, ""); }).join(" and ") : "no stat conditions";
    status.textContent = "";
    if (!hits.length) {
      out.innerHTML = '<p class="none">No player-seasons match ' + esc(desc) + ".</p>";
      return;
    }
    var head = '<th data-stat="_rk" data-tip="Rank">Rk</th><th data-stat="player" class="left">Player</th>' +
      '<th data-stat="season">Season</th><th data-stat="school">School</th><th data-stat="cls">Class</th><th data-stat="pos">Pos</th>' +
      shown.map(function (k) {
        var s = BY[k], cls = condKeys.indexOf(k) >= 0 ? ' class="cond-col"' : "";
        var sorted = k === key ? (asc ? " sort-asc" : " sort-desc") : "";
        return '<th data-stat="' + k + '" data-tip="' + esc(s[3]) + '"' + (cls || sorted ? ' class="' + (cls ? "cond-col" : "") + sorted + '"' : "") + ">" + esc(s[1]) + "</th>";
      }).join("");
    var body = hits.map(function (r, i) {
      var season = r[col.season], lab = (season - 1) + "-" + String(season).slice(2);
      var player = r[col.url] ? '<a href="' + r[col.url] + '">' + esc(r[col.name]) + "</a>" : esc(r[col.name]);
      var team = r[col.team_url] ? '<a href="' + r[col.team_url] + '">' + esc(r[col.school]) + "</a>" : esc(r[col.school]);
      return "<tr><td data-stat=\"_rk\">" + (i + 1) + '</td><td data-stat="player" data-sort="' + esc(r[col.name]) + '">' + player +
        '</td><td data-stat="season" data-sort="' + season + '"><a href="/seasons/' + season + '.html">' + lab +
        '</a></td><td data-stat="school" data-sort="' + esc(r[col.school]) + '">' + team +
        '</td><td data-stat="cls" data-sort="' + esc(r[col.cls] || "") + '">' + esc(r[col.cls] || "") +
        '</td><td data-stat="pos" data-sort="' + esc(r[col.pos] || "") + '">' + esc(r[col.pos] || "") + "</td>" +
        shown.map(function (k) {
          var v = r[col[k]], c = condKeys.indexOf(k) >= 0 ? ' class="leader"' : "";
          return '<td data-stat="' + k + '" data-sort="' + (v == null ? "" : v) + '"' + c + ">" + fmt(v, BY[k][2]) + "</td>";
        }).join("") + "</tr>";
    }).join("");
    out.innerHTML = '<section class="table-wrap" id="all_finder"><div class="section-head"><h2>' + hits.length +
      " player-season" + (hits.length === 1 ? "" : "s") + " with " + esc(desc) + '</h2><div class="tools">' +
      '<button class="csv" data-for="finder_results">Get as CSV</button>' +
      '<button class="share-link" data-for="finder_results">Copy link</button></div></div>' +
      '<div class="scroll"><table id="finder_results" class="stats sortable"><thead><tr>' + head +
      "</tr></thead><tbody>" + body + "</tbody></table></div>" +
      '<p class="note">Highlighted columns are your conditions. Click any column to re-sort.</p></section>';
    var tbl = document.getElementById("finder_results");
    window.IVY.makeSortable(tbl);
    tbl.querySelectorAll("thead th").forEach(function (th) {
      th.addEventListener("click", function () {
        sortKey = th.getAttribute("data-stat");
        if (sortKey && BY[sortKey]) writeUrl(readConds().list);
      });
    });
    window.IVY.bindCsv(out.querySelector("button.csv"));
    out.querySelector("button.share-link").onclick = function (e) {
      navigator.clipboard.writeText(location.href);
      e.target.textContent = "Copied!";
      setTimeout(function () { e.target.textContent = "Copy link"; }, 1500);
    };
  }

  function loadFromUrl() {
    var p = new URLSearchParams(location.search);
    conds.innerHTML = "";
    var f = p.get("f");
    if (f) f.split(",").forEach(function (part) {
      var bits = part.split(":");
      if (BY[bits[0]] && OPS[bits[1]]) addCond(bits[0], bits[1], bits.slice(2).join(":"));
    });
    if (!conds.children.length) { addCond("pts_pg", "ge", ""); }
    ["from", "to", "school", "cls", "pos", "ming"].forEach(function (n) {
      if (p.has(n) && form.elements[n]) form.elements[n].value = p.get(n);
    });
    sortKey = p.get("sort");
    return !!f || p.toString() !== "";
  }

  document.getElementById("addcond").onclick = function () { addCond("efg", "ge", ""); };
  document.getElementById("reset").onclick = function () {
    history.replaceState(null, "", location.pathname);
    form.reset(); sortKey = null; out.innerHTML = ""; loadFromUrl();
  };
  form.addEventListener("submit", function (e) { e.preventDefault(); sortKey = null; if (data) run(); });

  var auto = loadFromUrl();
  status.textContent = "Loading data…";
  fetch("/data/player-seasons.json").then(function (r) { return r.json(); }).then(function (j) {
    data = j;
    status.textContent = "";
    if (auto) run();
  }).catch(function () { status.textContent = "Could not load the data file."; });
})();
