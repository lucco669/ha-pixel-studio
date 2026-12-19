// Pixel Studio: Status tab. Turns a device into a status board: every zone (or tile) watches
// one part of the house or server and shows green, orange, red, or blue for no data.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, esc } = ui;

const LEVEL_NAMES = { ok: "OK", warn: "Warning", err: "Error", none: "No data" };
const RULES = [
  ["number", "Number with limits"],
  ["state", "States"],
  ["level", "Template gives ok / warn / err"],
];
const blankCheck = () => ({ entity: "", attribute: "", template: "", rule: "state", warn: null, error: null, below: false, ok_states: [], warn_states: [], error_states: [], stale_minutes: null, name: "" });
const list = (v) => (Array.isArray(v) ? v.join(", ") : v || "");
const numOrNull = (v) => (v === "" || v === null || v === undefined || isNaN(Number(v)) ? null : Number(v));

const CSS = `
.st-top{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.st-top label{display:flex;align-items:center;gap:6px;font-weight:600}
.st-grid{display:grid;gap:6px;margin:6px 0 12px}
.st-cell{border-radius:12px;padding:8px;min-height:58px;cursor:pointer;color:#fff;text-shadow:0 1px 2px #0008;border:2px solid transparent;display:flex;flex-direction:column;gap:2px;font-size:12px;overflow:hidden}
.st-cell b{font-size:14px}
.st-cell.sel{border-color:var(--primary-text-color,#fff);box-shadow:0 0 0 2px var(--primary-color,#03a9f4)}
.st-cell .why{opacity:.92;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.st-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}
.st-row > span{min-width:110px;font-size:13px;opacity:.8}
.st-row input[type=text],.st-row input[type=number],.st-row select{flex:1;min-width:120px}
.st-check{border:1px solid var(--divider-color,#3334);border-radius:12px;padding:8px 10px;margin:8px 0}
.st-check textarea{width:100%;min-height:70px;font-family:monospace;font-size:12px;box-sizing:border-box}
.st-res{font-size:12px;margin-top:4px}
.st-dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:-1px}
.st-colors{display:flex;gap:14px;flex-wrap:wrap;font-size:13px}
.st-colors label{display:flex;align-items:center;gap:5px}
.st-save{display:flex;gap:8px;align-items:center;margin-top:10px}
.st-dirty{font-size:12px;color:var(--warning-color,#ef6c00)}
`;

export class StatusTab extends Tab {
  static id = "status";
  static label = "Status";
  static icon = "mdi:list-status";
  static dock = false;
  constructor(app) {
    super(app);
    this.sel = 0;
    this.data = null;
    this.cfg = null;
    this.dirty = false;
    this._target = null;
    app.on((what) => {
      if (!this._mounted || this.app.current !== this) return;
      if (what === "snapshot" && this.app.target !== this._target) this.load();
    });
  }
  html() {
    return `<style>${CSS}</style>
      <div class="st-top">
        <label><input type="checkbox" id="st_on"> Show the status board</label>
        <span class="hint" id="st_hint"></span>
      </div>
      <div id="st_size"></div>
      <div class="st-grid" id="st_grid"></div>
      <div id="st_edit"></div>
      <h3>Colours</h3>
      <div class="st-colors" id="st_colors"></div>
      <div class="st-save"><button id="st_save">Save</button><button class="sec" id="st_undo">Undo changes</button><span class="st-dirty hide" id="st_dirty">Not saved</span></div>
      <datalist id="st_ents"></datalist><datalist id="st_attrs"></datalist>`;
  }
  mount() {
    this._mounted = true;
    this.$("#st_on").addEventListener("change", (ev) => this._toggle(ev.target.checked));
    this.$("#st_save").addEventListener("click", () => this.save());
    this.$("#st_undo").addEventListener("click", () => this.load());
    this.$("#st_grid").addEventListener("click", (ev) => {
      const c = ev.target.closest("[data-i]");
      if (!c) return;
      this.sel = Number(c.dataset.i);
      this._grid();
      this._editor();
    });
  }
  show() {
    this.app.stopPreview?.();
    this.load();
    clearInterval(this._t);
    this._t = setInterval(() => this.poll(), 10000);
  }
  hide() {
    clearInterval(this._t);
    this._t = null;
  }
  async load() {
    this._target = this.app.target;
    try {
      this.data = await this.app.ws({ type: "pixel_studio/status_get" }, { quiet: true });
    } catch (e) {
      this.$("#st_grid").innerHTML = `<div class="errbar"><span>${esc(e.message || e)}</span></div>`;
      return;
    }
    this.cfg = JSON.parse(JSON.stringify(this.data.config));
    this._setDirty(false);
    this._fillEntities();
    this._render();
  }
  async poll() {
    if (this.app.target !== this._target) return this.load();
    try {
      const d = await this.app.ws({ type: "pixel_studio/status_get" }, { quiet: true });
      this.data.results = d.results;
      this.data.config.enabled = d.config.enabled;
      if (!this.dirty) this.cfg.enabled = d.config.enabled;
      this.$("#st_on").checked = !!this.cfg.enabled;
      this._grid();
      this._results();
    } catch {
      /* next poll */
    }
  }
  get cells() {
    const n = this._cols * this._rows;
    while (this.cfg.cells.length < n) this.cfg.cells.push({ label: "", checks: [] });
    return this.cfg.cells;
  }
  get _cols() {
    return this.cfg.cols || this.data.cols;
  }
  get _rows() {
    return this.cfg.rows || this.data.rows;
  }
  get matrix() {
    const { w, h } = this.app.size || {};
    return w * h > 16;
  }
  _setDirty(on) {
    this.dirty = on;
    this.$("#st_dirty").classList.toggle("hide", !on);
  }
  _fillEntities() {
    const ids = Object.keys(this.app.hass?.states || {}).sort();
    this.$("#st_ents").innerHTML = ids.map((id) => `<option value="${esc(id)}">`).join("");
  }
  _render() {
    this.$("#st_on").checked = !!this.cfg.enabled;
    this.$("#st_hint").textContent = this.cfg.enabled
      ? "Starting anything else on this device turns the board off. Wi-Fi panels and bars go dark 5 minutes after Home Assistant stops updating them, so old colours never stay up."
      : "Off: the zones below still show what they would display.";
    this.$("#st_size").innerHTML = this.matrix
      ? `<div class="st-row"><span>Tiles</span><select id="st_cols">${[1, 2, 3, 4, 5, 6].map((n) => `<option ${n === this._cols ? "selected" : ""}>${n}</option>`).join("")}</select> across, <select id="st_rows">${[1, 2, 3, 4].map((n) => `<option ${n === this._rows ? "selected" : ""}>${n}</option>`).join("")}</select> down</div>`
      : "";
    if (this.matrix) {
      for (const k of ["cols", "rows"])
        this.$(`#st_${k}`).addEventListener("change", (ev) => {
          this.cfg[k] = Number(ev.target.value);
          this.sel = 0;
          this._setDirty(true);
          this._grid();
          this._editor();
        });
    }
    const colors = { ...this.data.colors, ...(this.cfg.colors || {}) };
    this.$("#st_colors").innerHTML = Object.entries(LEVEL_NAMES)
      .map(([k, l]) => `<label><input type="color" data-c="${k}" value="${esc(colors[k])}"> ${l}</label>`)
      .join("");
    this.$$("#st_colors input").forEach((el) =>
      el.addEventListener("input", () => {
        this.cfg.colors = { ...(this.cfg.colors || {}), [el.dataset.c]: el.value };
        this._setDirty(true);
        this._grid();
      }),
    );
    if (this.sel >= this._cols * this._rows) this.sel = 0;
    this._grid();
    this._editor();
  }
  _color(level) {
    return { ...this.data.colors, ...(this.cfg.colors || {}) }[level] || "#666";
  }
  _grid() {
    const cols = this._cols;
    const res = this.data.results || [];
    const cells = this.cells;
    const g = this.$("#st_grid");
    g.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
    g.innerHTML = cells
      .slice(0, cols * this._rows)
      .map((c, i) => {
        const r = res[i] || { level: "none", checks: [] };
        const why = r.checks.find((x) => x.level === r.level)?.why || (c.checks.length ? "" : "nothing to watch yet");
        return `<div class="st-cell ${i === this.sel ? "sel" : ""}" data-i="${i}" style="background:${esc(this._color(r.level))}">
          <b>${esc(c.label || `Zone ${i + 1}`)}</b><span>${esc(LEVEL_NAMES[r.level])}</span><span class="why" title="${esc(why)}">${esc(why)}</span></div>`;
      })
      .join("");
  }
  _editor() {
    const cell = this.cells[this.sel];
    const box = this.$("#st_edit");
    box.innerHTML = `<h3>Zone ${this.sel + 1}</h3>
      <div class="st-row"><span>Name</span><input type="text" id="st_label" value="${esc(cell.label)}" placeholder="What the sticker says, e.g. Internet"></div>
      <div class="hint">The worst check wins: error, then warning, then no data, then OK.</div>
      <div id="st_checks">${cell.checks.map((c, j) => this._checkHtml(c, j)).join("")}</div>
      <button class="sec" id="st_add">+ Add a check</button>`;
    this.$("#st_label").addEventListener("input", (ev) => {
      cell.label = ev.target.value;
      this._setDirty(true);
      this._grid();
    });
    this.$("#st_add").addEventListener("click", () => {
      cell.checks.push(blankCheck());
      this._setDirty(true);
      this._editor();
    });
    this.$$("#st_checks [data-j]").forEach((card) => this._wireCheck(card, cell.checks[Number(card.dataset.j)], cell));
    this._results();
  }
  _checkHtml(c, j) {
    const src = c.template ? "template" : "entity";
    return `<div class="st-check" data-j="${j}">
      <div class="st-row"><span>Watch</span>
        <select data-k="src"><option value="entity" ${src === "entity" ? "selected" : ""}>An entity</option><option value="template" ${src === "template" ? "selected" : ""}>A template</option></select>
        <button class="sec" data-k="del" title="Remove this check"><ha-icon icon="mdi:delete-outline"></ha-icon></button></div>
      ${
        src === "entity"
          ? `<div class="st-row"><span>Entity</span><input type="text" list="st_ents" data-k="entity" value="${esc(c.entity)}" placeholder="sensor.something"></div>
             <div class="st-row"><span>Attribute</span><input type="text" list="st_attrs" data-k="attribute" value="${esc(c.attribute)}" placeholder="optional: leave empty for the state"></div>
             <div class="st-row"><span>No data after</span><input type="number" min="0" data-k="stale_minutes" value="${esc(c.stale_minutes ?? "")}" placeholder="optional"> min of silence</div>
             <p class="hint">Only for sensors that report all the time. One that reports only when it changes, such as a connection or a problem sensor, would look dead while it is fine.</p>`
          : `<textarea data-k="template" placeholder="{{ states('sensor.x') }}">${esc(c.template)}</textarea>`
      }
      <div class="st-row"><span>Rule</span><select data-k="rule">${RULES.map(([v, l]) => `<option value="${v}" ${c.rule === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      ${
        c.rule === "number"
          ? `<div class="st-row"><span>Warning at</span><input type="number" step="any" data-k="warn" value="${esc(c.warn ?? "")}"><span style="min-width:0">Error at</span><input type="number" step="any" data-k="error" value="${esc(c.error ?? "")}"></div>
             <div class="st-row"><span></span><label><input type="checkbox" data-k="below" ${c.below ? "checked" : ""}> Lower is worse (warn and error at or below the limit)</label></div>`
          : c.rule === "state"
            ? `<div class="st-row"><span>Error when</span><input type="text" data-k="error_states" value="${esc(list(c.error_states))}" placeholder="off, problem"></div>
               <div class="st-row"><span>Warning when</span><input type="text" data-k="warn_states" value="${esc(list(c.warn_states))}" placeholder="optional"></div>
               <div class="st-row"><span>OK only when</span><input type="text" data-k="ok_states" value="${esc(list(c.ok_states))}" placeholder="optional: anything else is an error"></div>`
            : `<div class="hint">The value should be ok, warn, err or none (also: on/off, warning, error).</div>`
      }
      <div class="st-row"><span>Label</span><input type="text" data-k="name" value="${esc(c.name)}" placeholder="optional: how it reads in the reason"></div>
      <div class="st-res" data-res="${j}"></div>
    </div>`;
  }
  _wireCheck(card, c, cell) {
    const rebuild = () => {
      this._setDirty(true);
      this._editor();
    };
    card.querySelectorAll("[data-k]").forEach((el) => {
      const k = el.dataset.k;
      if (k === "del") {
        el.addEventListener("click", () => {
          cell.checks.splice(cell.checks.indexOf(c), 1);
          rebuild();
        });
        return;
      }
      const ev = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "input";
      el.addEventListener(ev, () => {
        if (k === "src") {
          if (el.value === "template") {
            c.template = c.entity ? `{{ states('${c.entity}') }}` : "{{ }}";
            c.entity = "";
            c.attribute = "";
          } else c.template = "";
          return rebuild();
        }
        if (k === "rule") {
          c.rule = el.value;
          return rebuild();
        }
        if (k === "below") c.below = el.checked;
        else if (k === "warn" || k === "error" || k === "stale_minutes") c[k] = numOrNull(el.value);
        else if (k.endsWith("_states")) c[k] = el.value.split(",").map((s) => s.trim()).filter(Boolean);
        else c[k] = el.value;
        if (k === "entity") this._attrs(c.entity);
        this._setDirty(true);
      });
      if (k === "attribute") el.addEventListener("focus", () => this._attrs(c.entity));
    });
  }
  _attrs(entity) {
    const st = this.app.hass?.states?.[entity];
    this.$("#st_attrs").innerHTML = st ? Object.keys(st.attributes).map((a) => `<option value="${esc(a)}">`).join("") : "";
  }
  _results() {
    const r = (this.data.results || [])[this.sel];
    this.$$("[data-res]").forEach((el) => {
      const c = r?.checks?.[Number(el.dataset.res)];
      el.innerHTML = c && !this.dirty
        ? `<span class="st-dot" style="background:${esc(this._color(c.level))}"></span>${esc(LEVEL_NAMES[c.level])}: ${esc(c.why)}`
        : this.dirty
          ? `<span class="hint">Save to see the result</span>`
          : "";
    });
  }
  async _toggle(on) {
    this.cfg.enabled = on;
    await this.save(on ? "Status board on" : "Status board off");
  }
  async save(msg = "Status board saved") {
    const cfg = { ...this.cfg, cells: this.cells.slice(0, this._cols * this._rows) };
    try {
      this.data = await this.app.ws({ type: "pixel_studio/status_set", config: cfg });
    } catch {
      return; // ws() already showed the error
    }
    this.cfg = JSON.parse(JSON.stringify(this.data.config));
    this._setDirty(false);
    this._render();
    this.app.toast(msg);
  }
}
