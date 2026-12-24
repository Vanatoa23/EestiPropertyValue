"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const NBSP = "\u00a0";
  const TIERS = {
    descriptive: "50 or more sales",
    limited: "Limited: 20 to 49 sales",
    sparse: "Sparse: 5 to 19 sales",
    withheld: "No price shown",
  };
  const STALE_DAYS = 60;
  const data = window.EPV_DATA;

  function fail(text) {
    $("loading").hidden = true;
    $("app").hidden = true;
    $("failure-text").textContent = text;
    $("failure").hidden = false;
  }

  function el(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  }

  function svg(tag, attributes = {}, text) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  const bandName = (band) =>
    `${EPV.format(band.lower.replace(".00", ""))} to ${EPV.format(band.upper)}${NBSP}m²`;
  const quarterName = (quarter) => quarter.replace("Q", " Q");
  const sales = (count) => `${EPV.format(count)} ${count === 1 ? "sale" : "sales"}`;
  const price = (text, whole) => `${EPV.format(text, whole)}${NBSP}€/m²`;

  const state = { district: 0, area: null, quarter: 0 };
  const series = (band) => data.cells[state.district][band];

  function readAddress() {
    const wanted = new URLSearchParams(location.hash.slice(1));
    const district = data.districts.findIndex((item) => item.code === wanted.get("d"));
    const quarter = data.quarters.indexOf(wanted.get("q"));
    if (district >= 0) state.district = district;
    if (quarter >= 0) state.quarter = quarter;
    const area = wanted.get("a") || "50";
    $("district").value = String(state.district);
    $("quarter").value = String(state.quarter);
    $("area").value = area.replace(".", ",");
  }

  function writeAddress() {
    const parts = new URLSearchParams({
      d: data.districts[state.district].code,
      a: $("area").value.trim().replace(",", "."),
      q: data.quarters[state.quarter],
    });
    history.replaceState(null, "", `#${parts}`);
  }

  function alternatives(band) {
    const list = el("ul", { class: "choices" });
    const offer = (label, action) => {
      const button = el("button", { type: "button" }, label);
      button.addEventListener("click", () => {
        action();
        update();
        $("result").focus();
      });
      list.append(el("li", {}, button));
    };
    const cells = series(band);
    const nearest = cells
      .map((cell, index) => ({ cell, index, gap: Math.abs(index - state.quarter) }))
      .filter((item) => item.cell.median !== null)
      .sort((a, b) => a.gap - b.gap || b.index - a.index)[0];
    if (nearest) {
      offer(`Same size, ${quarterName(data.quarters[nearest.index])} (${sales(nearest.cell.count)})`, () => {
        state.quarter = nearest.index;
        $("quarter").value = String(nearest.index);
      });
    }
    data.bands.forEach((other, index) => {
      const cell = series(index)[state.quarter];
      if (index === band || cell.median === null) return;
      offer(`Same quarter, ${bandName(other)} (${sales(cell.count)})`, () => {
        $("area").value = EPV.format(other.lower.replace(".00", ""));
      });
    });
    if (!list.children.length) return [];
    return [el("p", { class: "choices-title" }, "Other groups that have a price. They describe different sales:"), list];
  }

  function showAnswer(band) {
    const cell = series(band)[state.quarter];
    const badge = el("p", { class: `badge ${cell.tier}` }, TIERS[cell.tier]);
    const message = el("p", {}, cell.message);
    if (cell.median === null) {
      const count = cell.count === null ? [] : [el("p", { class: "muted" }, `Published number of sales: ${cell.count}`)];
      $("answer").replaceChildren(badge, message, ...count, ...alternatives(band));
      return `No price shown. ${cell.message}`;
    }
    const facts = el("dl", { class: "facts" });
    for (const [name, value] of [
      ["Sales in the group", EPV.format(cell.count)],
      ["Mean", price(cell.mean, true)],
      ["Standard deviation", price(cell.sd, true)],
    ]) facts.append(el("div", {}, el("dt", {}, name), el("dd", {}, value)));
    const total = EPV.format(EPV.illustration(cell.median, state.area));
    $("answer").replaceChildren(
      el("p", { class: "hero" }, el("span", { class: "figure" }, EPV.format(cell.median, true)), `${NBSP}€/m²`),
      el("p", { class: "muted" }, "Published median sale price"),
      badge,
      facts,
      message,
      el("p", { class: "illustration" }, el("strong", {}, "Illustrative calculation. "),
        `${price(cell.median)} × ${$("area").value.trim().replace(".", ",")}${NBSP}m² is about ${total}${NBSP}€. ` +
        "This multiplies a group statistic; it does not estimate what your apartment is worth.")
    );
    return `Median ${price(cell.median, true)}, ${sales(cell.count)}. ${TIERS[cell.tier]}.`;
  }

  function drawChart(band) {
    const cells = series(band);
    const box = $("chart");
    const width = Math.max(box.clientWidth, 240);
    const plot = { left: 46, right: width - 10, top: 26, bottom: 210 };
    const highest = Math.max(0, ...cells.map((cell) => Number(cell.median)));
    if (highest >= 10000) plot.left = 72;
    const strip = { top: 262, bottom: 312 };
    const slot = (plot.right - plot.left) / cells.length;
    const x = (index) => plot.left + slot * (index + 0.5);
    const priced = cells.filter((cell) => cell.median !== null);
    const root = svg("svg", { viewBox: `0 0 ${width} 338`, width, height: 338, role: "img", "aria-label": $("history-text").textContent });

    root.append(svg("text", { x: 0, y: 12, class: "axis" }, "Median, €/m²"));
    if (priced.length) {
      const step = EPV.niceStep(highest * 1.05, 4);
      const top = Math.ceil((highest * 1.05) / step) * step;
      const y = (value) => plot.bottom - (value / top) * (plot.bottom - plot.top);
      for (let value = 0; value <= top; value += step) {
        root.append(svg("line", { x1: plot.left, x2: plot.right, y1: y(value), y2: y(value), class: value ? "grid" : "baseline" }));
        root.append(svg("text", { x: plot.left - 6, y: y(value) + 4, class: "axis end" }, EPV.format(value)));
      }
      root.append(svg("line", { x1: x(state.quarter), x2: x(state.quarter), y1: plot.top, y2: strip.bottom, class: "selected" }));
      for (const run of EPV.runs(cells)) {
        const points = run.map((index) => `${x(index)},${y(Number(cells[index].median))}`).join(" ");
        root.append(svg("polyline", { points, class: "line" }));
      }
      cells.forEach((cell, index) => {
        const cx = x(index);
        const size = index === state.quarter ? 5.5 : width < 480 ? 3 : 4;
        if (cell.median === null) {
          const cy = plot.bottom - 7;
          root.append(svg("path", { d: `M${cx - 3} ${cy - 3} l6 6 M${cx + 3} ${cy - 3} l-6 6`, class: "none" }));
          return;
        }
        const cy = y(Number(cell.median));
        root.append(cell.tier === "sparse"
          ? svg("path", { d: `M${cx} ${cy - size - 1} l${size + 1} ${size + 1} l${-size - 1} ${size + 1} l${-size - 1} ${-size - 1}Z`, class: "dot sparse" })
          : svg("circle", { cx, cy, r: size, class: `dot ${cell.tier}` }));
      });
    } else {
      root.append(svg("text", { x: plot.left, y: 110, class: "axis" }, "No quarter has a published price."));
    }

    const most = Math.max(1, ...cells.map((cell) => cell.count || 0));
    root.append(svg("text", { x: 0, y: strip.top - 12, class: "axis" }, "Number of sales"));
    root.append(svg("text", { x: plot.left - 6, y: strip.top + 5, class: "axis end" }, EPV.format(most)));
    root.append(svg("text", { x: plot.left - 6, y: strip.bottom + 4, class: "axis end" }, "0"));
    root.append(svg("line", { x1: plot.left, x2: plot.right, y1: strip.bottom, y2: strip.bottom, class: "baseline" }));
    cells.forEach((cell, index) => {
      const height = ((cell.count || 0) / most) * (strip.bottom - strip.top);
      if (height) root.append(svg("rect", { x: x(index) - (slot - 2) / 2, y: strip.bottom - height, width: slot - 2, height, rx: 1.5, class: index === state.quarter ? "bar on" : "bar" }));
      const [year, number] = data.quarters[index].split("Q");
      if (number === "1" && (width >= 480 || (Number(year) - 2018) % 2 === 0)) {
        root.append(svg("text", { x: x(index) - slot / 2, y: 332, class: "axis" }, year));
      }
    });

    const tip = el("div", { class: "tip", hidden: "" });
    const hit = svg("rect", { x: plot.left, y: 0, width: plot.right - plot.left, height: 338, class: "hit" });
    const at = (event) => {
      const offset = event.clientX - root.getBoundingClientRect().left - plot.left;
      return Math.min(cells.length - 1, Math.max(0, Math.floor(offset / slot)));
    };
    hit.addEventListener("pointermove", (event) => {
      const index = at(event);
      const cell = cells[index];
      tip.replaceChildren(
        el("strong", {}, quarterName(data.quarters[index])),
        el("span", {}, cell.median === null ? "No price shown" : `Median ${price(cell.median, true)}`),
        el("span", {}, cell.count === null ? "No sales listed" : sales(cell.count))
      );
      tip.hidden = false;
      tip.style.left = `${Math.min(Math.max(x(index) - tip.offsetWidth / 2, 0), width - tip.offsetWidth)}px`;
    });
    hit.addEventListener("pointerleave", () => { tip.hidden = true; });
    hit.addEventListener("click", (event) => {
      state.quarter = at(event);
      $("quarter").value = String(state.quarter);
      update();
    });
    root.append(hit);
    box.replaceChildren(root, tip);
  }

  function showHistory(band, name) {
    const cells = series(band);
    const count = cells.filter((cell) => cell.median !== null).length;
    $("history-text").textContent =
      `${name}: ${count} of ${cells.length} quarters have a published median.` +
      (count < cells.length ? " Gaps are left open, never filled in." : "");
    $("table-caption").textContent = name;
    $("rows").replaceChildren(...cells.map((cell, index) => {
      const row = el("tr", {}, el("th", { scope: "row" }, quarterName(data.quarters[index])));
      const values = [cell.count === null ? "not listed" : EPV.format(cell.count),
        ...["median", "mean", "sd"].map((key) => (cell[key] === null ? "–" : EPV.format(cell[key]))),
        cell.tier === "withheld" ? "no price shown" : cell.tier];
      row.append(...values.map((value) => el("td", {}, value)));
      if (index === state.quarter) row.className = "current";
      return row;
    }).reverse());
    drawChart(band);
  }

  function update() {
    const area = EPV.parseArea($("area").value);
    $("area-error").textContent = area.error || "";
    $("area").setAttribute("aria-invalid", String(Boolean(area.error)));
    $("history").hidden = Boolean(area.error);
    if (area.error) {
      state.area = null;
      $("segment").textContent = "No group selected";
      $("answer").replaceChildren(el("p", { class: "muted" }, "Correct the area to see the statistics."));
      $("announce").textContent = "";
      return;
    }
    state.area = area.value;
    const band = EPV.bandIndex(data.bands, area.value);
    const name = `${data.districts[state.district].name}, ${bandName(data.bands[band])}`;
    $("segment").textContent = `${name}, ${quarterName(data.quarters[state.quarter])}`;
    $("announce").textContent = `${$("segment").textContent}. ${showAnswer(band)}`;
    showHistory(band, name);
    writeAddress();
  }

  function showSource() {
    const taken = new Date(data.extracted);
    const day = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "Europe/Tallinn" }).format(taken);
    const add = (name, ...value) => $("provenance").append(el("div", {}, el("dt", {}, name), el("dd", {}, ...value)));
    add("Source", data.synthetic ? "Invented test data" : el("a", { href: "https://statistika.kataster.ee/", rel: "noopener noreferrer" }, data.attribution));
    add("Report", "Apartment ownerships sold as dwellings, purchase-sale transactions, no trimming");
    add("Extracted", day);
    add("Status", "Informative, not an official extract. The source corrects past figures.");
    add("Data fingerprint", el("code", {}, data.fingerprint.slice(0, 16)));
    const age = Math.floor((Date.now() - taken) / 86400000);
    if (!data.synthetic && age > STALE_DAYS) {
      $("stale").textContent = `This extract is ${age} days old. The source may have corrected some figures since.`;
      $("stale").hidden = false;
    }
  }

  function start() {
    $("synthetic").hidden = !data.synthetic;
    if (data.synthetic) document.title = `Synthetic data: ${document.title}`;
    $("district").append(...data.districts.map((item, index) => el("option", { value: index }, item.name)));
    $("quarter").append(...data.quarters.map((item, index) => el("option", { value: index }, quarterName(item))).reverse());
    showSource();
    state.quarter = data.quarters.length - 1;
    readAddress();
    $("loading").hidden = true;
    $("app").hidden = false;
    update();
    $("district").addEventListener("change", () => { state.district = Number($("district").value); update(); });
    $("quarter").addEventListener("change", () => { state.quarter = Number($("quarter").value); update(); });
    $("area").addEventListener("input", update);
    $("form").addEventListener("submit", (event) => { event.preventDefault(); $("result").focus(); });
    window.addEventListener("hashchange", () => {
      if (!location.hash.startsWith("#d=")) return;
      readAddress();
      update();
    });
    document.querySelector(".skip").addEventListener("click", (event) => { event.preventDefault(); $("result").focus(); });
    document.addEventListener("keydown", (event) => {
      const tip = document.querySelector(".tip");
      if (event.key === "Escape" && tip) tip.hidden = true;
    });
    let width = $("chart").clientWidth;
    new ResizeObserver(() => {
      if (state.area === null || $("chart").clientWidth === width) return;
      width = $("chart").clientWidth;
      drawChart(EPV.bandIndex(data.bands, state.area));
    }).observe($("chart"));
  }

  if (!data) return fail("The file data.js is missing or damaged. Build the explorer again with the explore command.");
  if (data.schema !== 1) return fail("This data was made for another version of the page. Build the explorer again.");
  if (!EPV.isComplete(data)) return fail("The data file is incomplete. Build the explorer again with the explore command.");
  start();
})();
