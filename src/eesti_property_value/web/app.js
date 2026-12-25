"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const NBSP = "\u00a0";
  const DASH = "\u2013";
  const UNIT = NBSP + "\u20ac/m\u00b2";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const LABELS = {
    descriptive: "Descriptive: 50 or more sales",
    limited: "Limited: 20 to 49 sales",
    sparse: "Sparse: 5 to 19 sales",
  };
  const WORDS = { descriptive: "Descriptive", limited: "Limited", sparse: "Sparse" };
  const MASKED = {
    suppressed: "No price: masked",
    no_transactions: "No price: no sales",
    missing: "No price: no row",
  };

  let data = null;
  try {
    data = JSON.parse($("data").textContent);
  } catch (error) {
    data = null;
  }
  if (!data || !EPV.isComplete(data)) {
    $("loading").hidden = true;
    $("failure").hidden = false;
    return;
  }

  const el = (tag, attrs, ...children) => {
    const node = document.createElement(tag);
    for (const name in attrs) node.setAttribute(name, attrs[name]);
    node.append(...children);
    return node;
  };
  const svg = (tag, attrs, text) => {
    const node = document.createElementNS(SVG_NS, tag);
    for (const name in attrs) node.setAttribute(name, attrs[name]);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const price = (value) => EPV.format(value) + UNIT;
  const marker = (tier) => {
    const shapes = {
      descriptive: ["circle", { class: "mk-filled", cx: 8, cy: 8, r: 5 }],
      limited: ["circle", { class: "mk-open", cx: 8, cy: 8, r: 4 }],
      sparse: ["path", { class: "mk-diamond", d: "M8 2 14 8 8 14 2 8Z" }],
      withheld: ["path", { class: "mk-x", d: "M4 4 12 12M12 4 4 12" }],
    }[tier];
    const root = svg("svg", { viewBox: "0 0 16 16", "aria-hidden": "true" });
    root.append(svg(shapes[0], shapes[1]));
    return root;
  };

  let attempted = false;
  let lastKey = "";
  let lastErrorArea = null;
  let cur = null;
  let chartWidth = 0;

  const announce = (text) => {
    $("announce").textContent = text;
  };

  function showPrompt() {
    $("area-error").textContent = "";
    $("area").removeAttribute("aria-invalid");
    $("result-title").textContent = "No group selected";
    $("answer").replaceChildren(el("p", {}, "Enter the apartment area to see the statistics."));
    $("history").hidden = true;
    $("rows").replaceChildren();
    cur = null;
  }

  function showError(text) {
    $("area-error").textContent = text;
    $("area").setAttribute("aria-invalid", "true");
    $("result-title").textContent = "No group selected";
    $("answer").replaceChildren(el("p", {}, "Correct the area to see the statistics."));
    $("history").hidden = true;
    $("rows").replaceChildren();
    cur = null;
  }

  function showAnswer(cell, areaValue) {
    const labelText = cell.status === "available" ? LABELS[cell.tier] : "No price";
    const message = cell.status === "available" ? data.messages[cell.tier] : data.messages[cell.status];
    const badge = el("p", { "data-field": "label" }, marker(cell.status === "available" ? cell.tier : "withheld"), labelText);
    const msg = el("p", { "data-field": "message" }, message);
    if (cell.status !== "available") {
      const parts = [badge, msg];
      if (cell.count !== null) parts.push(el("p", {}, "Published number of sales: ", el("span", { "data-field": "count" }, EPV.format(cell.count))));
      $("answer").replaceChildren(...parts);
      return `${$("result-title").textContent}. No price shown. ${message}`;
    }
    const fact = (term, field, value) => el("div", {}, el("dt", {}, term), el("dd", { "data-field": field }, value));
    const areaText = EPV.format((areaValue / 100).toFixed(2));
    const total = EPV.format(EPV.illustration(cell.median, areaValue)) + NBSP + "EUR";
    $("answer").replaceChildren(
      el("figure", {},
        el("p", { "data-field": "median" }, EPV.format(cell.median), el("span", { class: "unit" }, UNIT)),
        el("figcaption", {}, "Published median sale price")),
      badge,
      el("dl", {},
        fact("Sales", "count", EPV.format(cell.count)),
        fact("Mean", "mean", price(cell.mean)),
        fact("Standard deviation", "sd", price(cell.sd))),
      msg,
      el("p", { class: "illustration" },
        `Median ${price(cell.median)} \u00d7 ${areaText} m\u00b2 is about `,
        el("span", { "data-field": "illustration" }, total),
        ". This is a calculation from a group statistic, not an estimate of what a home is worth."));
    return `${$("result-title").textContent}. Median ${price(cell.median)}, ${EPV.format(cell.count)} sales, ${labelText}.`;
  }

  function drawChart(cells, selected) {
    const box = $("chart");
    const width = Math.max(box.clientWidth || 280, 200);
    const height = 280;
    chartWidth = width;
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, width, height });
    if (!cells.some((cell) => cell.median !== null)) {
      root.append(
        svg("text", { x: width / 2, y: height / 2 - 20, "text-anchor": "middle", class: "empty" }, "No quarter of this"),
        svg("text", { x: width / 2, y: height / 2, "text-anchor": "middle", class: "empty" }, "group has a published"),
        svg("text", { x: width / 2, y: height / 2 + 20, "text-anchor": "middle", class: "empty" }, "price."));
      box.replaceChildren(root);
      return;
    }
    const scale = EPV.scale(Math.max(...cells.map((cell) => (cell.median === null ? 0 : Number(cell.median)))));
    const count = Math.round(scale.top / scale.step);
    const ticks = [];
    for (let k = 0; k <= count; k++) ticks.push(EPV.format(String(Math.round(k * scale.step * 10000) / 10000)));
    const left = Math.ceil(Math.max(...ticks.map((t) => t.length)) * 7.5) + 8;
    const right = width - 8;
    const top = 26;
    const bottom = height - 34;
    const slot = (right - left) / cells.length;
    const x = (i) => left + slot * (i + 0.5);
    const y = (v) => bottom - (v / scale.top) * (bottom - top);
    root.append(svg("text", { x: 0, y: 14, class: "unit" }, "Median, \u20ac/m\u00b2"));
    for (let k = 0; k <= count; k++) {
      const v = k * scale.step;
      root.append(
        svg("line", { x1: left, x2: right, y1: y(v), y2: y(v), class: k === 0 ? "axis-line" : "grid" }),
        svg("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end", class: "axis" }, ticks[k]));
    }
    const stride = 4 * slot >= 36 ? 1 : 2;
    cells.forEach((cell, i) => {
      const parts = data.quarters[i].split("Q");
      if (parts[1] !== "1" || (Number(parts[0]) - 2018) % stride !== 0) return;
      root.append(svg("text", { x: x(i), y: height - 8, "text-anchor": "middle", class: "axis" }, parts[0]));
    });
    root.append(svg("line", { x1: x(selected), x2: x(selected), y1: top, y2: bottom, class: "sel-line" }));
    for (const run of EPV.runs(cells)) {
      root.append(svg("polyline", { points: run.map((i) => `${x(i)},${y(Number(cells[i].median))}`).join(" "), class: "line" }));
    }
    cells.forEach((cell, i) => {
      const cx = x(i);
      const big = i === selected;
      if (cell.median === null) {
        const cy = bottom - 6;
        const s = big ? 4.5 : 3;
        root.append(svg("path", { d: `M${cx - s} ${cy - s} L${cx + s} ${cy + s} M${cx + s} ${cy - s} L${cx - s} ${cy + s}`, class: "mk-x" }));
        return;
      }
      const cy = y(Number(cell.median));
      const r = big ? 5 : 3.5;
      if (cell.tier === "sparse") {
        root.append(svg("path", { d: `M${cx} ${cy - r - 1} L${cx + r + 1} ${cy} L${cx} ${cy + r + 1} L${cx - r - 1} ${cy} Z`, class: "mk-diamond" }));
      } else {
        root.append(svg("circle", { cx, cy, r, class: cell.tier === "descriptive" ? "mk-filled" : "mk-open" }));
      }
    });
    box.replaceChildren(root);
  }

  function showHistory(di, band, qi, name) {
    const cells = data.cells[di][band];
    const priced = cells.filter((cell) => cell.median !== null).length;
    $("history-text").textContent = `${name}: ${priced} of ${cells.length} quarters have a published median.`;
    $("rows").replaceChildren(...cells.map((cell, i) => {
      const row = el("tr", { "data-quarter": data.quarters[i] },
        el("th", { scope: "row" }, EPV.quarterText(data.quarters[i])),
        el("td", {}, cell.count === null ? DASH : EPV.format(cell.count)),
        el("td", {}, cell.median === null ? DASH : EPV.format(cell.median)),
        el("td", {}, cell.mean === null ? DASH : EPV.format(cell.mean)),
        el("td", {}, cell.sd === null ? DASH : EPV.format(cell.sd)),
        el("td", {}, cell.status === "available" ? WORDS[cell.tier] : MASKED[cell.status]));
      if (i === qi) row.setAttribute("aria-current", "true");
      return row;
    }));
    $("history").hidden = false;
    drawChart(cells, qi);
    const region = $("table-region");
    region.scrollTop = Math.max(0, $("rows").children[qi].offsetTop - region.clientHeight / 2);
  }

  function update() {
    const d = $("district").value;
    const q = $("quarter").value;
    const a = $("area").value;
    const key = `${d}\n${a}\n${q}\n${attempted}`;
    if (key === lastKey) return;
    lastKey = key;
    const area = EPV.parseArea(a);
    if (area.error) {
      if (attempted) {
        const areaKey = `${a}\n${attempted}`;
        const fresh = areaKey !== lastErrorArea;
        lastErrorArea = areaKey;
        showError(area.error);
        if (fresh) announce(area.error);
      } else {
        showPrompt();
      }
      return;
    }
    lastErrorArea = null;
    const di = data.districts.findIndex((item) => item.code === d);
    const qi = data.quarters.indexOf(q);
    const band = EPV.bandIndex(data.bands, area.value);
    cur = { di, band, qi };
    const name = `${data.districts[di].name}, ${EPV.bandText(data.bands[band])}`;
    $("result-title").textContent = `${name}, ${EPV.quarterText(q)}`;
    $("area-error").textContent = "";
    $("area").removeAttribute("aria-invalid");
    announce(showAnswer(data.cells[di][band][qi], area.value));
    showHistory(di, band, qi, name);
  }

  function showSource() {
    const prov = $("provenance");
    const add = (term, value) => prov.append(el("div", {}, el("dt", {}, term), el("dd", {}, value)));
    if (data.synthetic) add("Numbers", "These numbers are invented. They only use the format of this source.");
    add("Publisher", data.attribution);
    add("Source address", data.endpoint);
    add("Extracted from", EPV.timeText(data.extracted_from_utc));
    add("Extracted to", EPV.timeText(data.extracted_to_utc));
    add("Snapshot SHA-256", data.snapshot_sha256);
    const age = EPV.ageInDays(data.extracted_to_utc, Date.now());
    if (age > 60) {
      $("stale").textContent = `This extract is ${EPV.format(age)} days old. The source may have corrected figures since.`;
      $("stale").hidden = false;
    }
    $("note").textContent = data.note;
    $("population").textContent = data.population;
    $("limits").textContent = data.limits;
  }

  function start() {
    showSource();
    const district = $("district");
    district.append(...data.districts.map((item) => el("option", { value: item.code }, item.name)));
    district.value = data.districts[0].code;
    const quarter = $("quarter");
    quarter.append(...data.quarters.map((item) => el("option", { value: item }, EPV.quarterText(item))).reverse());
    quarter.value = data.quarters[data.quarters.length - 1];
    $("area").value = "";
    district.addEventListener("change", update);
    quarter.addEventListener("change", update);
    $("area").addEventListener("change", () => {
      attempted = true;
      update();
    });
    $("form").addEventListener("submit", (event) => {
      event.preventDefault();
      attempted = true;
      update();
    });
    document.querySelector("a.skip").addEventListener("click", (event) => {
      event.preventDefault();
      $("result").focus();
    });
    new ResizeObserver(() => {
      const w = $("chart").clientWidth;
      if (!cur || $("history").hidden || !w || w === chartWidth) return;
      drawChart(data.cells[cur.di][cur.band], cur.qi);
    }).observe($("chart"));
    $("loading").hidden = true;
    $("app").hidden = false;
    update();
  }

  start();
})();
