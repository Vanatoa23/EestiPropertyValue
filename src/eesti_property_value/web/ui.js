"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  let state = null;

  // --- Small helpers -------------------------------------------------------------------------------------------------

  // Make an element. Text goes in as text only, never as markup.
  function el(tag, options = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(options)) {
      if (name === "text") node.textContent = value;
      else if (name === "class") node.className = value;
      else node.setAttribute(name, value);
    }
    node.append(...children.filter((child) => child !== null));
    return node;
  }

  const fact = (term, value, note = null) =>
    el("div", {}, el("dt", { text: term }), el("dd", {}, value, note === null ? null : el("span", { class: "aside", text: note })));

  function show(node, text) {
    node.textContent = text;
    node.hidden = false;
  }

  // Send one request. Every refusal arrives as an error with code, row and text.
  async function request(path, type, body) {
    const refuse = (code, text) => Object.assign(new Error(code), { code, row: null, text });
    const options = { cache: "no-store", credentials: "omit", redirect: "error" };
    if (type !== null) {
      Object.assign(options, { method: "POST", body, headers: { "Content-Type": type, "X-Session-Token": state.token } });
    }
    let answer;
    try {
      const response = await fetch(path, options);
      answer = await response.json();
    } catch (error) {
      throw refuse("UNREACHABLE", "");
    }
    if (answer.error) throw Object.assign(refuse(answer.error.code, answer.error.text), { row: answer.error.row });
    return type === null ? answer : answer.result;
  }

  const send = (path, value) => request(path, "application/json", JSON.stringify(value));

  // Disable a button while its request runs, and say so on it.
  async function whileBusy(button, words, work) {
    const label = button.textContent;
    button.disabled = true;
    button.textContent = words;
    try {
      return await work();
    } finally {
      button.disabled = false;
      button.textContent = label;
    }
  }

  function markWrong(field, message, text) {
    message.textContent = text;
    field.setAttribute("aria-invalid", "true");
  }

  function clearWrong(field, message) {
    message.textContent = "";
    field.removeAttribute("aria-invalid");
  }

  // Two plain bars on one scale from zero. The numbers beside them say the same, so they are hidden from screen readers.
  function bars(first, second) {
    const widths = UI.barWidths(first.value, second.value);
    return el("div", { class: "bars", "aria-hidden": "true" }, ...[first, second].map((item, index) => {
      const bar = el("span", { class: "bar-fill " + (index === 0 ? "asking" : "reference") });
      bar.style.width = widths[index] + "%";
      return el("div", { class: "bar-row" }, el("span", { class: "bar-name", text: item.name }), el("span", { class: "bar-track" }, bar));
    }));
  }

  const invented = (yes) => (yes ? el("span", { class: "chip", text: "Invented" }) : null);

  const hashDetails = (summary, value) =>
    el("details", {}, el("summary", { text: summary }), el("p", { class: "hash", text: value }));

  // --- Views ---------------------------------------------------------------------------------------------------------

  const VIEWS = { apartments: "Apartments", land: "Land" };

  let view; // the one on the page, once the app has started

  function showView() {
    const moveFocus = view !== undefined;
    const name = view = UI.view(location.hash, view);
    for (const key of Object.keys(VIEWS)) {
      $("view-" + key).hidden = key !== name;
      if (key === name) $("link-" + key).setAttribute("aria-current", "page");
      else $("link-" + key).removeAttribute("aria-current");
    }
    document.title = VIEWS[name] + " - Estonian property prices";
    if (moveFocus) {
      $(name + "-title").focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }

  // Skip without changing the address, which names the view.
  $("skip").addEventListener("click", (event) => {
    event.preventDefault();
    $("main").scrollIntoView();
    $("main").focus({ preventScroll: true });
  });

  // --- Apartments: input ---------------------------------------------------------------------------------------------

  const entries = []; // one object for each typed listing, in the order on the page
  let nextEntry = 1;
  let screenTurn = 0;
  let screenVersion = 0; // counts the changes of the input

  const typing = () => $("screen-form").elements.entry.value === "rows";

  function showPanel() {
    $("rows-panel").hidden = !typing();
    $("file-panel").hidden = typing();
  }

  function inputChanged() {
    screenVersion += 1;
    $("screen-problem").hidden = true;
    if (!$("screen-results").hidden) $("screen-stale").hidden = false;
  }

  function addEntry() {
    const id = "entry-" + nextEntry++;
    const entry = { fields: {}, messages: {} };
    const field = (name, title, control, help) => {
      const key = id + "-" + name;
      control.id = key;
      control.setAttribute("aria-describedby", (help ? key + "-help " : "") + key + "-error");
      const message = el("p", { id: key + "-error", class: "error" });
      entry.fields[name] = control;
      entry.messages[name] = message;
      control.addEventListener("input", () => {
        clearWrong(control, message);
        inputChanged();
      });
      return el("div", { class: "field field-" + name }, el("label", { for: key, text: title }), control,
        help ? el("p", { id: key + "-help", class: "help", text: help }) : null, message);
    };
    const text = (mode) => el("input", { type: "text", autocomplete: "off", spellcheck: "false", inputmode: mode });
    const districts = el("select", {}, el("option", { value: "", text: "Choose a district" }),
      ...state.districts.map((name) => el("option", { value: name, text: name })));
    entry.legend = el("legend");
    entry.remove = el("button", { type: "button", class: "quiet", text: "Remove" });
    entry.remove.addEventListener("click", () => removeEntry(entry));
    entry.node = el("fieldset", { class: "entry" }, entry.legend, entry.remove,
      field("label", "Label", text("text"), "Your own name for it."),
      field("district", "District", districts, null),
      field("area_m2", "Area, m\u00b2", text("decimal"), "Like 48,5."),
      field("price_eur", "Asking price, \u20ac", text("numeric"), "Digits only, like 90000."));
    entries.push(entry);
    $("rows").append(entry.node);
    numberEntries();
    return entry;
  }

  function removeEntry(entry) {
    const index = entries.indexOf(entry);
    entries.splice(index, 1);
    entry.node.remove();
    numberEntries();
    inputChanged();
    entries[Math.min(index, entries.length - 1)].fields.label.focus();
  }

  function numberEntries() {
    entries.forEach((entry, index) => {
      entry.legend.textContent = "Entry " + (index + 1);
      entry.remove.hidden = entries.length === 1;
      entry.remove.setAttribute("aria-label", "Remove entry " + (index + 1));
    });
  }

  function clearScreenProblems() {
    $("screen-problem").hidden = true;
    clearWrong($("file"), $("file-error"));
    for (const entry of entries) {
      for (const name of UI.FIELDS) clearWrong(entry.fields[name], entry.messages[name]);
    }
  }

  // `sent` holds the entries as they were when the request left.
  function screenRefused(error, typed, sent) {
    const words = (error.row === null ? "" : UI.place(error.row, typed) + ": ") + error.text;
    const entry = typed && error.row !== null ? sent[error.row - 2] : undefined;
    if (entries.includes(entry)) {
      const name = UI.fieldOf(error.text);
      markWrong(entry.fields[name], entry.messages[name], words);
      entry.fields[name].focus();
    } else if (!typed && error.code.startsWith("LISTINGS_")) {
      markWrong($("file"), $("file-error"), UI.sentence(words));
      $("file").focus();
    } else {
      show($("screen-problem"), UI.failure(error));
      $("compare").focus();
    }
  }

  async function compare(event) {
    event.preventDefault();
    if ($("compare").disabled) return;
    clearScreenProblems();
    const typed = typing();
    const turn = ++screenTurn;
    const version = screenVersion;
    const sent = [...entries];
    let work;
    if (typed) {
      const rows = sent.map((entry) => Object.fromEntries(UI.FIELDS.map((name) => [name, entry.fields[name].value])));
      work = () => send("/api/screen/rows", { rows });
    } else {
      const file = $("file").files[0];
      if (!file) {
        markWrong($("file"), $("file-error"), "Choose a CSV file.");
        $("file").focus();
        return;
      }
      work = async () => {
        let bytes;
        try {
          bytes = await file.arrayBuffer();
        } catch (error) {
          throw Object.assign(new Error(), { code: "LISTINGS_UNREADABLE", row: null, text: "this file cannot be read. Choose it again." });
        }
        return request("/api/screen/file", "text/csv", bytes);
      };
    }
    $("screen-status").textContent = "";
    $("screen-stale").hidden = true;
    try {
      const result = await whileBusy($("compare"), "Comparing\u2026", work);
      if (turn !== screenTurn) return;
      showResults(result);
      $("screen-stale").hidden = version === screenVersion;
    } catch (error) {
      if (error.code === undefined) throw error;
      if (turn !== screenTurn) return;
      if (!$("screen-results").hidden) $("screen-stale").hidden = false;
      screenRefused(error, typed, sent);
    }
  }

  // --- Apartments: results -------------------------------------------------------------------------------------------

  function card(row, isInvented) {
    const facts = [
      fact("Your asking price", UI.euros(row.asking_price_eur)),
      fact("Asking price per m\u00b2", UI.perSquareMetre(row.asking_eur_m2)),
    ];
    let lead;
    let picture = null;
    if (row.ratio !== null) {
      const difference = UI.difference(row.diff_pct);
      lead = difference.figure === null
        ? el("p", { class: "lead words", text: UI.sentence(difference.words) })
        : el("p", { class: "lead" }, el("span", { class: "figure", text: difference.figure }), " ", difference.words);
      picture = bars({ name: "Asking", value: row.asking_eur_m2 }, { name: "Median", value: row.median });
      facts.push(fact("Group median", UI.perSquareMetre(row.median)), fact("Asking price / median", UI.number(row.ratio)));
    } else if (row.median !== null) {
      lead = el("p", { class: "lead" }, el("span", { class: "figure", text: UI.perSquareMetre(row.median) }), " group median");
    } else {
      lead = el("p", { class: "lead words", text: UI.WITHHELD[row.status] });
    }
    facts.push(fact("Number of sales", UI.sales(row.count), UI.EVIDENCE[row.tier] || null));
    if (row.sd !== null) facts.push(fact("Standard deviation", UI.perSquareMetre(row.sd)));
    return el("li", { class: "card result" },
      el("div", { class: "result-head" }, el("h5", { text: row.label }), invented(isInvented)),
      el("p", { class: "where", text: `${row.district}, ${UI.area(row.area)}, size band ${UI.band(row.band)}` }),
      el("div", { class: "result-body" }, el("div", {}, lead, picture), el("dl", { class: "facts" }, ...facts)),
      el("p", { class: "reason", text: row.reason }));
  }

  function showResults(result) {
    $("screen-note").textContent = result.note;
    $("screen-groups").replaceChildren(...UI.groups(result.rows).map((group) =>
      el("div", { class: "group" }, el("h4", { text: group.title }),
        el("ul", { class: "cards" }, ...group.rows.map((row) => card(row, result.synthetic))))));
    showStatistics(result, true);
    $("screen-results").hidden = false;
    $("screen-status").textContent = UI.results(result.rows.length);
    $("results-title").focus();
  }

  function showStatistics(data, complete) {
    $("data-facts").replaceChildren(
      fact("Sales in the twelve months", UI.months(data.window)),
      fact("Extraction time", UI.time(data.extracted.extracted_from_utc)));
    if (!complete) return;
    $("data-more").replaceChildren(
      el("p", { text: data.origin }), el("p", { text: data.population }), el("p", { text: data.limits }),
      el("dl", { class: "facts" },
        fact("Source", data.attribution, data.source),
        fact("Extraction", `${UI.time(data.extracted.extracted_from_utc)} to ${UI.time(data.extracted.extracted_to_utc)}`)),
      hashDetails("SHA-256 of the snapshot", data.snapshot_sha256));
    $("data-more").hidden = false;
  }

  function startApartments() {
    if (state.snapshot === null) {
      $("no-snapshot").hidden = false;
      return;
    }
    $("snapshot-banner").hidden = state.mode === "demo" || !state.snapshot.synthetic;
    showStatistics(state.snapshot, false);
    $("coverage").replaceChildren(...UI.coverage(state.snapshot.coverage).map((line) =>
      el("li", {}, el("span", { class: "count", text: line.count }), " ", el("span", { text: line.words }))));
    addEntry();
    showPanel();
    $("add-row").addEventListener("click", () => {
      const entry = addEntry();
      inputChanged();
      entry.fields.label.focus();
    });
    for (const option of $("screen-form").elements.entry) {
      option.addEventListener("change", () => {
        showPanel();
        inputChanged();
      });
    }
    $("file").addEventListener("change", () => {
      clearWrong($("file"), $("file-error"));
      inputChanged();
    });
    $("screen-form").addEventListener("submit", compare);
    $("apartments-app").hidden = false;
  }

  // --- Land ----------------------------------------------------------------------------------------------------------

  let landTurn = 0; // an edit starts a new turn, so that a late check cannot ask to confirm an old input
  let confirmed = null; // the checked values that wait for the confirmation

  const buildingOptions = () => [...document.querySelectorAll("input[name=buildings]")];

  const landFields = {
    tunnus: { message: $("tunnus-error"), controls: () => [$("tunnus")] },
    price: { message: $("price-error"), controls: () => [$("price")] },
    buildings: { message: $("buildings-error"), controls: () => [...buildingOptions(), $("buildings")] },
  };

  function closeConfirmation() {
    confirmed = null;
    $("confirmation").hidden = true;
  }

  function clearLandProblems() {
    $("land-problem").hidden = true;
    for (const field of Object.values(landFields)) field.controls().forEach((control) => clearWrong(control, field.message));
  }

  function landRefused(error) {
    const field = landFields[UI.landFieldOf(error.code)];
    if (field) {
      field.controls().forEach((control) => markWrong(control, field.message, UI.sentence(error.text)));
      field.controls()[0].focus();
    } else {
      show($("land-problem"), UI.failure(error));
      $("check").focus();
    }
  }

  function confirmationText(checked) {
    if (checked.demo) {
      return [
        el("p", {}, el("strong", { text: "This is the demo: nothing is sent." }),
          " \u201cSend identifier\u201d shows an invented parcel made on this computer."),
        el("p", { class: "help", text: "With real data, this step would name the public land cadastre service as the receiver and wait for your decision." }),
      ];
    }
    return [
      el("p", {}, "It will be sent to the public ", el("strong", { text: "land cadastre service of the Land and Spatial Development Board" }), "."),
      el("ul", {},
        el("li", { text: "That service also sees your internet address." }),
        el("li", { text: "The price and your answer about buildings stay on this computer." }),
        el("li", { text: "One request is sent. Nothing is repeated." })),
      el("p", { class: "help hash", text: "Address of the service: " + checked.destination }),
    ];
  }

  async function check(event) {
    event.preventDefault();
    if ($("check").disabled) return;
    clearLandProblems();
    closeConfirmation();
    const chosen = buildingOptions().find((option) => option.checked);
    const values = { tunnus: $("tunnus").value, price: $("price").value, includes_buildings: chosen ? chosen.value : "" };
    const turn = ++landTurn;
    try {
      const checked = await whileBusy($("check"), "Checking\u2026", () => send("/api/land/check", values));
      if (turn !== landTurn) return;
      confirmed = values;
      $("confirm-tunnus").textContent = checked.tunnus;
      $("confirm-text").replaceChildren(...confirmationText(checked));
      $("confirmation").hidden = false;
      $("confirm-title").focus();
    } catch (error) {
      if (error.code === undefined) throw error;
      if (turn === landTurn) landRefused(error);
    }
  }

  async function lookUp() {
    if (confirmed === null) return;
    const values = { ...confirmed, confirmed: true };
    confirmed = null; // one click, at most one request
    const turn = landTurn;
    $("land-status").textContent = "";
    $("check").disabled = true; // no newer answer can arrive before this one
    $("cancel").disabled = true;
    try {
      const result = await whileBusy($("send"), "Sending\u2026", () => send("/api/land/lookup", values));
      showParcel(result, turn !== landTurn);
    } catch (error) {
      if (error.code === undefined) throw error;
      $("check").disabled = false;
      landRefused(error);
    } finally {
      closeConfirmation();
      $("check").disabled = false;
      $("cancel").disabled = false;
    }
  }

  function showParcel(result, edited) {
    const land = result.land;
    const compared = land.ratio !== null;
    const lead = compared
      ? el("p", { class: "lead" }, el("span", { class: "figure", text: UI.number(land.ratio) }), " asking price / assessed land value")
      : el("p", { class: "lead" }, el("span", { class: "figure", text: UI.euros(land.assessed_land_value_eur) }), " assessed land value " + land.assessed_year);
    const picture = compared
      ? bars({ name: "Asking", value: land.asking_price_eur }, { name: "Assessed", value: land.assessed_land_value_eur })
      : null;
    const origin = result.demo
      ? [el("p", {}, el("strong", { text: "No request was sent." }), " This parcel and all its figures are invented.")]
      : [
        el("dl", { class: "facts" }, fact("Source", land.attribution, land.source), fact("Retrieved", UI.time(land.retrieved_at_utc))),
        hashDetails("SHA-256 of the answer", land.response_sha256),
      ];
    $("land-result").replaceChildren(
      el("div", { class: "result-head" }, el("h3", { id: "land-result-title", tabindex: "-1", text: "Parcel " + land.tunnus }), invented(result.demo)),
      el("p", { id: "land-stale", class: "notice", text: "You have changed your input since this result." }),
      lead,
      ...(picture ? [picture] : []),
      el("p", { class: "reason", text: land.comparison }),
      el("dl", { class: "facts" },
        fact("Area", UI.area(land.area_m2)),
        fact("Intended use", UI.uses(land.intended_use)),
        fact(`Assessed land value ${land.assessed_year}`, UI.euros(land.assessed_land_value_eur)),
        fact(`Assessed value per m\u00b2, ${land.assessed_year}`, UI.perSquareMetre(land.assessed_eur_m2)),
        fact("Your asking price", UI.euros(land.asking_price_eur)),
        fact("Asking price per m\u00b2 of land", UI.perSquareMetre(land.asking_eur_m2)),
        fact("Price includes buildings", land.includes_buildings)),
      el("p", { class: "notice", text: land.note }),
      ...origin);
    $("land-stale").hidden = !edited;
    $("land-steps").hidden = true;
    $("land-result").hidden = false;
    $("land-status").textContent = "1 result";
    $("land-result-title").focus();
  }

  function startLand() {
    for (const [name, field] of Object.entries(landFields)) {
      $(name).addEventListener("input", () => { // for the two answers about buildings this is their group
        landTurn += 1;
        field.controls().forEach((control) => clearWrong(control, field.message));
        $("land-problem").hidden = true;
        if (!$("send").disabled) closeConfirmation(); // a request that already runs is still shown as running
        if (!$("land-result").hidden) $("land-stale").hidden = false;
      });
    }
    $("land-form").addEventListener("submit", check);
    $("send").addEventListener("click", lookUp);
    $("cancel").addEventListener("click", () => {
      closeConfirmation();
      $("check").focus();
    });
  }

  // --- Start ---------------------------------------------------------------------------------------------------------

  async function start() {
    try {
      state = await request("/api/state", null);
    } catch (error) {
      $("loading").hidden = true;
      show($("failure"), UI.failure(error));
      return;
    }
    $("banner").hidden = state.mode !== "demo";
    $("quarterly-item").hidden = !state.quarterly;
    startApartments();
    startLand();
    $("loading").hidden = true;
    showView();
    window.addEventListener("hashchange", showView);
  }

  start();
})();
