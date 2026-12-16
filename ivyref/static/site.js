// Sortable tables, CSV export, table links, and site search. No dependencies.
(function () {
  // ---------- sorting ----------
  function makeSortable(tbl) {
    tbl.querySelectorAll("thead th").forEach(function (th, idx) {
      th.addEventListener("click", function () {
        var tbody = tbl.tBodies[0];
        var rows = Array.prototype.slice.call(tbody.rows).filter(function (r) { return !r.classList.contains("thead"); });
        var desc = !th.classList.contains("sort-desc");
        tbl.querySelectorAll("thead th").forEach(function (h) { h.classList.remove("sort-desc", "sort-asc"); });
        th.classList.add(desc ? "sort-desc" : "sort-asc");
        rows.sort(function (a, b) {
          var x = a.cells[idx] ? a.cells[idx].getAttribute("data-sort") : "";
          var y = b.cells[idx] ? b.cells[idx].getAttribute("data-sort") : "";
          if (x === "" && y === "") return 0;
          if (x === "") return 1;
          if (y === "") return -1;
          var nx = parseFloat(x), ny = parseFloat(y);
          var c = (!isNaN(nx) && !isNaN(ny) && /^-?[\d.e+-]+$/i.test(x) && /^-?[\d.e+-]+$/i.test(y)) ? nx - ny : x.localeCompare(y);
          return desc ? -c : c;
        });
        rows.forEach(function (r) { tbody.appendChild(r); });
        var rk = tbl.querySelector('thead th[data-stat="_rk"]');
        if (rk) {  // keep rank numbers 1..n after a re-sort
          var ri = Array.prototype.indexOf.call(rk.parentNode.children, rk);
          rows.forEach(function (r, i) { if (r.cells[ri]) r.cells[ri].textContent = i + 1; });
        }
      });
    });
  }
  document.querySelectorAll("table.sortable").forEach(makeSortable);

  // ---------- CSV export ----------
  function toCSV(tbl) {
    var lines = [];
    tbl.querySelectorAll("tr").forEach(function (tr) {
      var cells = Array.prototype.map.call(tr.cells, function (c) {
        var t = c.textContent.trim();
        return /[",]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;
      });
      lines.push(cells.join(","));
    });
    return lines.join("\n");
  }
  function bindCsv(b) {
    b.addEventListener("click", function () {
      var tbl = document.getElementById(b.getAttribute("data-for"));
      var box = document.createElement("div");
      box.id = "csvbox";
      box.innerHTML = '<textarea readonly></textarea><div><button class="dl">Download .csv</button><button class="cp">Copy</button><button class="x">Close</button></div>';
      box.querySelector("textarea").value = toCSV(tbl);
      document.body.appendChild(box);
      box.querySelector(".x").onclick = function () { box.remove(); };
      box.querySelector(".cp").onclick = function () { navigator.clipboard.writeText(box.querySelector("textarea").value); };
      box.querySelector(".dl").onclick = function () {
        var a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([box.querySelector("textarea").value], { type: "text/csv" }));
        a.download = (document.title.split("|")[0].trim() + " " + tbl.id).replace(/[^\w-]+/g, "_") + ".csv";
        a.click();
      };
    });
  }
  document.querySelectorAll("button.csv").forEach(bindCsv);
  window.IVY = { makeSortable: makeSortable, bindCsv: bindCsv };
  document.querySelectorAll("button.share-link").forEach(function (b) {
    b.addEventListener("click", function () {
      var url = location.href.split("#")[0] + "#all_" + b.getAttribute("data-for");
      navigator.clipboard.writeText(url);
      b.textContent = "Copied!";
      setTimeout(function () { b.textContent = "Link to table"; }, 1500);
    });
  });

  // ---------- search ----------
  var q = document.getElementById("q"), res = document.getElementById("qres"), idx = null, sel = -1;
  function load(cb) {
    if (idx) return cb();
    fetch("/search.json").then(function (r) { return r.json(); }).then(function (j) { idx = j; cb(); });
  }
  function norm(s) { return (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(); }
  function render() {
    var v = norm(q.value.trim());
    res.innerHTML = "";
    sel = -1;
    if (v.length < 2) return;
    var terms = v.split(/\s+/);
    var hits = idx.filter(function (x) {
      var n = norm(x.n + " " + x.d);
      return terms.every(function (t) { return n.indexOf(t) >= 0; });
    }).sort(function (a, b) {
      return (norm(a.n).indexOf(v) === 0 ? 0 : 1) - (norm(b.n).indexOf(v) === 0 ? 0 : 1);
    }).slice(0, 12);
    hits.forEach(function (h) {
      var li = document.createElement("li");
      li.innerHTML = '<a href="' + h.u + '"></a>';
      li.firstChild.textContent = h.n + " ";
      var sm = document.createElement("small");
      sm.textContent = h.d;
      li.firstChild.appendChild(sm);
      res.appendChild(li);
    });
  }
  if (q) {
    q.addEventListener("input", function () { load(render); });
    q.addEventListener("keydown", function (e) {
      var items = res.querySelectorAll("li");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        sel = Math.max(0, Math.min(items.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
        items.forEach(function (li, i) { li.classList.toggle("sel", i === sel); });
      } else if (e.key === "Enter" && items.length) {
        location.href = items[Math.max(sel, 0)].firstChild.getAttribute("href");
      } else if (e.key === "Escape") { res.innerHTML = ""; }
    });
    document.addEventListener("click", function (e) { if (!e.target.closest(".search")) res.innerHTML = ""; });
  }
})();
