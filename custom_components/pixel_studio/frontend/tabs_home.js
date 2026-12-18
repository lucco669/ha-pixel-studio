// Pixel Studio: Home tab. Home Assistant entities as small screens (value, graph, icon...), taking turns.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, thumb, debounce, esc, title, colorHtml, setColor, segHtml, wireControls, rangeHtml, wireRange, setRange } = ui;

const clone = (o) => JSON.parse(JSON.stringify(o));
const ICONS = [
  "sun", "moon", "partly", "cloud", "rain", "pouring", "snow", "storm", "fog", "wind", "snowflake", "thermometer", "drop", "bolt",
  "solar", "home", "battery", "door", "door_open", "window", "window_open", "person", "leaf", "bulb", "fire", "gauge", "plug", "water", "dot",
];
const COLOR_MODES = [
  ["auto", "Auto"], ["temperature", "Temperature"], ["humidity", "Humidity"], ["battery", "Battery"], ["co2", "CO₂"], ["scale", "Min to max"], ["fixed", "One colour"],
];
const DOMAINS = [
  ["all", "All"], ["sensor", "Sensors"], ["binary_sensor", "Binary"], ["weather", "Weather"], ["climate", "Climate"], ["energy", "Power & energy"],
];
const STYLE_LABELS = { value: "Big value", graph: "Graph", icon: "Icon", gauge: "Gauge", bar: "Bar", ring: "Ring" };
const styleLabel = (v) => STYLE_LABELS[v] || title(v);
const SHOWABLE = ["sensor", "binary_sensor", "weather", "climate", "input_number", "number", "counter", "sun"];

// ---------------------------------------------------------------- entity helpers
const dcOf = (st) => st?.attributes?.device_class || "";
const nameOf = (st) => st?.attributes?.friendly_name || st?.entity_id || "";
const isNum = (v) => v !== null && v !== "" && !isNaN(Number(v));
const SOLAR = /(pv|solar|fotow|inverter|falown|produc|slonecz|słonecz)/i;
const OUTDOOR = /(outdoor|outside|exterior|zewn|na_zewn|ogrod|ogród|garden|balkon|balcony|taras)/i;
const INDOOR = /(indoor|inside|living|salon|room|pokoj|pokój|sypial|bedroom|kitchen|kuchni|wewn|biuro|office)/i;
const TODAY = /(today|daily|dzis|dziś|dzien|dzień|_day|day_)/i;

function find(states, test, prefer) {
  const all = Object.values(states).filter(test);
  if (!prefer) return all;
  return [...all.filter((s) => prefer.test(s.entity_id) || prefer.test(nameOf(s))), ...all.filter((s) => !(prefer.test(s.entity_id) || prefer.test(nameOf(s))))];
}
const sensorDc = (dc) => (s) => s.entity_id.startsWith("sensor.") && dcOf(s) === dc && isNum(s.state);

const PRESETS = [
  {
    id: "outdoor", label: "Outdoor temperature", icon: "mdi:thermometer",
    build(states) {
      const named = find(states, sensorDc("temperature")).filter((s) => OUTDOOR.test(s.entity_id) || OUTDOOR.test(nameOf(s)));
      const weather = find(states, (s) => s.entity_id.startsWith("weather.") && isNum(s.attributes.temperature));
      const e = named[0] || weather[0];
      if (!e) return [];
      return [
        { entity: e.entity_id, style: "value", label: "OUT", color: "temperature" },
        { entity: e.entity_id, style: "graph", label: "24H", color: "temperature", hours: 24 },
      ];
    },
  },
  {
    id: "pv", label: "PV power now", icon: "mdi:solar-power",
    build(states) {
      const pv = find(states, sensorDc("power")).filter((s) => SOLAR.test(s.entity_id) || SOLAR.test(nameOf(s)));
      const e = pv[0];
      if (!e) return [];
      return [
        { entity: e.entity_id, style: "value", icon: "solar", color: "yellow", bar: true },
        { entity: e.entity_id, style: "graph", label: "PV", color: "yellow", hours: 12 },
      ];
    },
  },
  {
    id: "energy", label: "Energy today", icon: "mdi:lightning-bolt",
    build(states) {
      const list = find(states, sensorDc("energy")).filter((s) => TODAY.test(s.entity_id) || TODAY.test(nameOf(s)));
      const sorted = [...list.filter((s) => SOLAR.test(s.entity_id) || SOLAR.test(nameOf(s))), ...list.filter((s) => !(SOLAR.test(s.entity_id) || SOLAR.test(nameOf(s))))];
      const e = sorted[0];
      if (!e) return [];
      const solar = SOLAR.test(e.entity_id) || SOLAR.test(nameOf(e));
      return [{ entity: e.entity_id, style: "value", icon: solar ? "solar" : "bolt", color: solar ? "yellow" : "lime" }];
    },
  },
  {
    id: "indoor", label: "Indoor climate", icon: "mdi:home-thermometer",
    build(states) {
      const out = [];
      const climate = find(states, (s) => s.entity_id.startsWith("climate.") && isNum(s.attributes.current_temperature));
      const temp = find(states, sensorDc("temperature")).filter((s) => INDOOR.test(s.entity_id) || INDOOR.test(nameOf(s)));
      const hum = find(states, sensorDc("humidity")).filter((s) => !OUTDOOR.test(s.entity_id) && !OUTDOOR.test(nameOf(s)));
      if (climate[0]) out.push({ entity: climate[0].entity_id, style: "value", color: "temperature" });
      else if (temp[0]) out.push({ entity: temp[0].entity_id, style: "value", label: "IN", color: "temperature" });
      if (hum[0]) out.push({ entity: hum[0].entity_id, style: "value", color: "humidity", bar: true });
      return out;
    },
  },
  {
    id: "openings", label: "Doors & windows", icon: "mdi:door-open",
    build(states) {
      return find(states, (s) => s.entity_id.startsWith("binary_sensor.") && ["door", "window", "garage_door", "opening"].includes(dcOf(s)))
        .slice(0, 4)
        .map((s) => ({ entity: s.entity_id, style: "icon" }));
    },
  },
];

function defaultsFor(st) {
  const domain = st.entity_id.split(".")[0];
  const dc = dcOf(st);
  if (domain === "binary_sensor") return { style: "icon" };
  if (domain === "weather") return { style: "value", color: "temperature" };
  if (domain === "climate") return { style: "value", color: "temperature" };
  if (dc === "temperature") return { style: "value", color: "temperature" };
  if (dc === "humidity") return { style: "value", color: "humidity", bar: true };
  if (dc === "battery") return { style: "value", color: "battery", bar: true };
  if (dc === "power" && (SOLAR.test(st.entity_id) || SOLAR.test(nameOf(st)))) return { style: "value", icon: "solar", color: "yellow", bar: true };
  return { style: "value" };
}

// ============================================================================ tab
export class HomeTab extends Tab {
  static id = "home";
  static label = "Home";
  static icon = "mdi:home-analytics";
  constructor(app) {
    super(app);
    this.screens = [];
    this.sel = -1;
    this.seconds = 10;
    this.background = "black";
    this.domain = "all";
    this.preview = debounce(() => this._preview(), 350);
  }
  get states() {
    return this.app.hass?.states || {};
  }
  get styles() {
    const st = this.app.info.home_styles;
    return Array.isArray(st) && st.length ? st : ["value", "graph", "icon"];
  }
  html() {
    return `<div class="filters" id="hm_presets"><span class="lbl">Quick start:</span>${PRESETS.map(
      (p) => `<button class="fchip" data-p="${p.id}"><ha-icon icon="${p.icon}" style="--mdc-icon-size:16px"></ha-icon>&nbsp;${esc(p.label)}</button>`,
    ).join("")}</div>
      <div class="list" id="hm_list"></div>
      <div class="row" id="hm_rot"><span class="lbl" style="min-width:120px">Each screen</span>${rangeHtml("hm_sec", { min: 4, max: 60, value: 10, unit: " s" })}</div>
      <div class="row" id="hm_bgrow"><span class="lbl" style="min-width:120px">Background</span>${colorHtml("hm_bg", this.background, { bg: true })}</div>
      <div class="paramsbox hide" id="hm_edit"></div>
      <h3 style="margin-top:18px">Add an entity</h3>
      <div class="filters" id="hm_dom">${DOMAINS.map(([d, l]) => `<button class="fchip ${d === "all" ? "on" : ""}" data-d="${d}">${l}</button>`).join("")}</div>
      <input type="search" id="hm_q" placeholder="Search by name or entity id" style="width:100%">
      <div class="list" id="hm_res" style="margin-top:8px;max-height:340px;overflow:auto"></div>
      <p class="hint">Each screen redraws when its entity changes. Graphs use the recorder's history; several screens take turns.</p>`;
  }
  mount() {
    this.$("#hm_presets").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-p]");
      if (!b) return;
      const p = PRESETS.find((x) => x.id === b.dataset.p);
      const add = p.build(this.states);
      if (!add.length) return this.app.toast(`No matching entity found for "${p.label}". Add one below.`, true);
      this.screens.push(...add);
      this.sel = this.screens.length - add.length;
      this._refresh();
    });
    wireRange(this.pane, "hm_sec", (v) => {
      this.seconds = v;
      this.changed();
    }, " s");
    wireControls(this.$("#hm_bgrow"), (name, v) => {
      this.background = v;
      this.preview();
      this.changed();
    });
    this.$("#hm_dom").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-d]");
      if (!b) return;
      this.domain = b.dataset.d;
      this.$$("#hm_dom .fchip").forEach((c) => c.classList.toggle("on", c === b));
      this._results();
    });
    this.$("#hm_q").addEventListener("input", debounce(() => this._results(), 150));
    this._refresh();
    this._results();
  }
  show() {
    this._results();
    if (this.screens.length) this.preview();
  }

  // ----------------------------------------------------------------- picker
  _results() {
    const box = this.$("#hm_res");
    if (!box) return;
    const q = this.$("#hm_q").value.trim().toLowerCase();
    const words = q.split(/\s+/).filter(Boolean);
    const list = Object.values(this.states)
      .filter((s) => SHOWABLE.includes(s.entity_id.split(".")[0]))
      .filter((s) => {
        const d = s.entity_id.split(".")[0];
        if (this.domain === "energy") return ["power", "energy"].includes(dcOf(s));
        return this.domain === "all" || d === this.domain;
      })
      .filter((s) => {
        const hay = `${s.entity_id} ${nameOf(s)}`.toLowerCase();
        return words.every((w) => hay.includes(w));
      })
      .sort((a, b) => nameOf(a).localeCompare(nameOf(b)))
      .slice(0, 60);
    if (!list.length) {
      box.innerHTML = `<div class="hint">Nothing matches.</div>`;
      return;
    }
    box.innerHTML = list
      .map((s) => {
        const unit = s.attributes.unit_of_measurement || "";
        const val = s.entity_id.startsWith("weather.") ? `${s.state} · ${s.attributes.temperature ?? ""}°` : `${s.state} ${unit}`;
        return `<button class="li" data-e="${esc(s.entity_id)}" style="width:100%;text-align:left;cursor:pointer;color:inherit;font:inherit">
          <ha-state-icon></ha-state-icon>
          <div class="grow"><div class="t">${esc(nameOf(s))}</div><div class="d">${esc(s.entity_id)}</div></div>
          <span class="muted" style="font-size:13px;white-space:nowrap">${esc(val)}</span>
          <ha-icon icon="mdi:plus"></ha-icon></button>`;
      })
      .join("");
    box.querySelectorAll("ha-state-icon").forEach((el, i) => {
      el.hass = this.app.hass;
      el.stateObj = list[i];
    });
    box.querySelectorAll("[data-e]").forEach((b) =>
      b.addEventListener("click", () => {
        const st = this.states[b.dataset.e];
        if (!st) return;
        if (this.screens.length >= 12) return this.app.toast("Up to 12 screens", true);
        this.screens.push({ entity: st.entity_id, ...defaultsFor(st) });
        this.sel = this.screens.length - 1;
        this._refresh();
      }),
    );
  }

  // ----------------------------------------------------------------- list + editor
  _refresh() {
    this._list();
    this._editor();
    this.$("#hm_rot").classList.toggle("hide", this.screens.length < 2);
    this.$("#hm_bgrow").classList.toggle("hide", !this.screens.length);
    this.preview();
    this.changed();
  }
  _list() {
    const box = this.$("#hm_list");
    if (!this.screens.length) {
      box.innerHTML = `<div class="empty"><ha-icon icon="mdi:home-analytics"></ha-icon>Pick a quick start above or add entities below:<br>temperatures, PV power, energy, doors, the weather…</div>`;
      return;
    }
    box.innerHTML = this.screens
      .map((s, i) => {
        const st = this.states[s.entity];
        const unit = st?.attributes?.unit_of_measurement || "";
        return `<div class="li ${i === this.sel ? "on" : ""}" data-i="${i}" style="cursor:pointer">
          <canvas></canvas>
          <div class="grow"><div class="t">${esc(nameOf(st) || s.entity)}</div>
            <div class="d">${esc(s.style === "graph" ? `Graph · ${s.hours || 24} h` : styleLabel(s.style || "value"))} · ${esc(st ? `${st.state} ${unit}` : "missing")}</div></div>
          <button class="iconbtn small ghost" data-a="up" title="Earlier" ${i === 0 ? "disabled" : ""}><ha-icon icon="mdi:arrow-up"></ha-icon></button>
          <button class="iconbtn small ghost" data-a="down" title="Later" ${i === this.screens.length - 1 ? "disabled" : ""}><ha-icon icon="mdi:arrow-down"></ha-icon></button>
          <button class="iconbtn small ghost" data-a="del" title="Remove"><ha-icon icon="mdi:close"></ha-icon></button></div>`;
      })
      .join("");
    if (this._frames) this._thumbs(this._frames);
    box.querySelectorAll("[data-i]").forEach((li) =>
      li.addEventListener("click", (ev) => {
        const i = Number(li.dataset.i);
        const a = ev.target.closest("[data-a]")?.dataset.a;
        if (a === "del") {
          this.screens.splice(i, 1);
          this.sel = Math.min(this.sel, this.screens.length - 1);
        } else if (a === "up" || a === "down") {
          const j = a === "up" ? i - 1 : i + 1;
          [this.screens[i], this.screens[j]] = [this.screens[j], this.screens[i]];
          this.sel = j;
        } else this.sel = i;
        this._refresh();
      }),
    );
  }
  _thumbs(frames) {
    const { w, h } = this._size || this.app.size;
    this.$$("#hm_list canvas").forEach((c, i) => frames[i] && thumb(c, frames[i], w, h));
  }
  _editor() {
    const box = this.$("#hm_edit");
    const s = this.screens[this.sel];
    box.classList.toggle("hide", !s);
    if (!s) return;
    const st = this.states[s.entity];
    const numericAttrs = Object.entries(st?.attributes || {})
      .filter(([k, v]) => isNum(v) && typeof v !== "boolean" && !["friendly_name", "supported_features"].includes(k))
      .map(([k]) => k);
    const mode = s.color && !COLOR_MODES.some(([m]) => m === s.color) ? "fixed" : s.color || "auto";
    const style = s.style || "value";
    box.innerHTML = `<h3><ha-icon icon="mdi:monitor-dashboard"></ha-icon>${esc(nameOf(st) || s.entity)}<span style="flex:1"></span>
        <span class="muted" style="font-size:12px;font-weight:400">${esc(s.entity)}</span></h3>
      <div class="field"><label>Show as</label>${segHtml("hs_style", this.styles.map((v) => [v, styleLabel(v)]), style)}</div>
      ${numericAttrs.length ? `<div class="field"><label>Value</label><select id="hs_attr"><option value="">State</option>${numericAttrs
        .map((a) => `<option value="${esc(a)}" ${s.attribute === a ? "selected" : ""}>${esc(a.replace(/_/g, " "))}</option>`)
        .join("")}</select></div>` : ""}
      <div class="field"><label>Label</label><div class="row" style="margin:0"><input type="text" id="hs_label" maxlength="5" value="${esc(s.label || "")}" placeholder="unit" style="width:90px">
        <span class="hint">up to 5 letters, e.g. OUT, PV, DAY</span></div></div>
      <div class="field"><label>Icon</label><select id="hs_icon"><option value="auto">Automatic</option><option value="none" ${s.icon === "none" ? "selected" : ""}>No icon</option>${ICONS.map(
        (n) => `<option value="${n}" ${s.icon === n ? "selected" : ""}>${n.replace(/_/g, " ")}</option>`,
      ).join("")}</select></div>
      <div class="field"><label>Colour</label><div>${segHtml("hs_cmode", COLOR_MODES, mode)}
        <div id="hs_fixed" class="${mode === "fixed" ? "" : "hide"}" style="margin-top:8px">${colorHtml("hs_color", mode === "fixed" ? s.color : "white")}</div></div></div>
      <div class="field"><label>Range</label><div class="row" style="margin:0"><input type="number" id="hs_min" placeholder="min" value="${esc(s.min ?? "")}">
        <span class="muted">to</span><input type="number" id="hs_max" placeholder="max" value="${esc(s.max ?? "")}"><span class="hint">empty = automatic</span></div></div>
      <div class="field ${style === "value" ? "" : "hide"}"><label>Level bar</label><label class="switch"><input type="checkbox" id="hs_bar" ${s.bar ? "checked" : ""}><span></span></label></div>
      <div class="field ${style === "graph" ? "" : "hide"}"><label>History</label>${segHtml("hs_hours", [["3", "3 h"], ["6", "6 h"], ["12", "12 h"], ["24", "24 h"], ["48", "2 days"], ["168", "week"]], String(s.hours || 24))}</div>
      <div class="field ${style === "icon" ? "hide" : ""}"><label>Decimals</label>${segHtml("hs_dec", [["auto", "Auto"], ["0", "0"], ["1", "1"], ["2", "2"]], String(s.decimals ?? "auto"))}</div>`;
    const set = (k, v, redraw = false) => {
      if (v === "" || v === null || v === undefined) delete s[k];
      else s[k] = v;
      if (redraw) this._editor();
      this._list();
      this.preview();
      this.changed();
    };
    wireControls(box, (name, v) => {
      if (name === "hs_style") set("style", v, true);
      else if (name === "hs_cmode") {
        box.querySelector("#hs_fixed").classList.toggle("hide", v !== "fixed");
        if (v === "fixed") setColor(box, "hs_color", "white");
        set("color", v === "fixed" ? "white" : v);
      } else if (name === "hs_color") set("color", v);
      else if (name === "hs_hours") set("hours", Number(v));
      else if (name === "hs_dec") set("decimals", v === "auto" ? "" : Number(v));
    });
    box.querySelector("#hs_attr")?.addEventListener("change", (ev) => set("attribute", ev.target.value));
    box.querySelector("#hs_label").addEventListener("input", debounce((ev) => set("label", ev.target.value.trim().toUpperCase()), 300));
    box.querySelector("#hs_icon").addEventListener("change", (ev) => set("icon", ev.target.value === "auto" ? "" : ev.target.value));
    for (const k of ["min", "max"])
      box.querySelector(`#hs_${k}`).addEventListener("change", (ev) => set(k, ev.target.value === "" ? "" : Number(ev.target.value)));
    box.querySelector("#hs_bar").addEventListener("change", (ev) => set("bar", ev.target.checked || ""));
  }

  async _preview() {
    const action = this.action();
    if (!action) return this.app.stopPreview();
    const res = await this.app.previewAction(action, { label: "Home" });
    if (res?.frames) {
      this._size = { w: res.w || this.app.size.w, h: res.h || this.app.size.h };
      this._frames = res.frames;
      this._thumbs(res.frames);
    }
  }

  // ----------------------------------------------------------------- dock
  action() {
    if (!this.screens.length) return null;
    return { type: "home", screens: clone(this.screens), seconds: this.seconds, background: this.background };
  }
  describe() {
    if (!this.screens.length) return "";
    const first = nameOf(this.states[this.screens[0].entity]) || this.screens[0].entity;
    return this.screens.length > 1 ? `Home · ${first} +${this.screens.length - 1}` : `Home · ${first}`;
  }
  suggestName() {
    return this.describe() || "Home screen";
  }
  get emptyText() {
    return "Add an entity";
  }
  load(action) {
    this.screens = clone(action.screens || []);
    this.seconds = Number(action.seconds) || 10;
    this.background = action.background || "black";
    this.sel = this.screens.length ? 0 : -1;
    setRange(this.pane, "hm_sec", this.seconds, " s");
    setColor(this.pane, "hm_bg", this.background);
    this._refresh();
  }
}
