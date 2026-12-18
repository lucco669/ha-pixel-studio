// Pixel Studio: AI usage tab (Claude and Codex limits from Agent Cube, API spend).
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, thumb, debounce, esc, rangeHtml, wireRange, setRange, limiter } = ui;

const queue = limiter(2);
const PAGES = [
  ["claude", "Claude", "sensor.agent_cube_claude", "5-hour and weekly limits, busy or idle"],
  ["codex", "Codex", "sensor.agent_cube_codex", "5-hour and weekly limits, busy or idle"],
  ["both", "Claude + Codex", "", ""],
  ["spend", "API spend", "sensor.koszty_api_w_tym_miesiacu", "This month in USD, today, top providers"],
];

export class AiTab extends Tab {
  static id = "ai";
  static label = "AI usage";
  static icon = "mdi:robot-outline";
  constructor(app) {
    super(app);
    this.pages = ["claude", "codex", "spend"];
    this.seconds = 8;
    this.preview = debounce(() => this.action() && this.app.previewAction(this.action(), { label: "AI usage", frames: 6 }), 300);
  }
  html() {
    return `<h3>Pages</h3>
      <div class="grid-thumbs" id="ai_pages" style="grid-template-columns:repeat(auto-fill,minmax(110px,1fr))">${PAGES.map(
        ([id, name]) => `<button class="tile ${this.pages.includes(id) ? "on" : ""}" data-p="${id}"><canvas></canvas><div class="t"><span>${esc(name)}</span></div></button>`,
      ).join("")}</div>
      <div class="field"><label>Seconds per page</label>${rangeHtml("ai_sec", { min: 3, max: 60, value: this.seconds, unit: " s" })}</div>
      <div class="list" id="ai_status"></div>
      <div class="row"><button class="sec" id="ai_refresh"><ha-icon icon="mdi:refresh"></ha-icon>Refresh preview</button></div>
      <p class="hint">Claude and Codex come from Agent Cube on the PC (it needs a Home Assistant token in its Settings). Bars go green to red as a limit fills; the label switches to the time left until it resets.</p>`;
  }
  mount() {
    this.$("#ai_pages").addEventListener("click", (ev) => {
      const t = ev.target.closest("[data-p]");
      if (!t) return;
      const id = t.dataset.p;
      const on = this.pages.includes(id);
      if (on && this.pages.length === 1) return;
      this.pages = on ? this.pages.filter((p) => p !== id) : PAGES.map((p) => p[0]).filter((p) => p === id || this.pages.includes(p));
      t.classList.toggle("on", !on);
      this.preview();
      this.changed();
    });
    wireRange(this.pane, "ai_sec", (v) => {
      this.seconds = v;
      this.changed();
    }, " s");
    this.$("#ai_refresh").addEventListener("click", () => {
      this._thumbs();
      this._status();
      this.preview();
    });
  }
  show() {
    this._thumbs();
    this._status();
    this.preview();
  }
  _status() {
    const states = this.app.hass?.states || {};
    this.$("#ai_status").innerHTML = PAGES.filter((p) => p[2]).map(([, name, e, d]) => {
      const st = states[e];
      const ok = st && !["unknown", "unavailable"].includes(st.state);
      const unit = st?.attributes?.unit_of_measurement ? " " + st.attributes.unit_of_measurement : "";
      const line = ok ? `${e}: ${st.state}${unit}` : `${e}: no data yet. ${d}`;
      return `<div class="li"><ha-icon icon="${ok ? "mdi:check-circle" : "mdi:alert-circle-outline"}" style="color:${ok ? "var(--success-color,#4caf50)" : "var(--warning-color,#ff9800)"}"></ha-icon>
        <div class="grow"><div class="t">${esc(name)}</div><div class="d">${esc(line)}</div></div></div>`;
    }).join("");
  }
  _thumbs() {
    const serial = (this._ts = (this._ts || 0) + 1);
    this.$$("#ai_pages .tile").forEach((t) => {
      const action = { type: "ai", pages: [t.dataset.p] };
      queue(() => this.app.ws({ type: "pixel_studio/thumbnail", action }, { quiet: true }))
        .then((r) => serial === this._ts && thumb(t.querySelector("canvas"), r.frame, r.w, r.h))
        .catch(() => {});
    });
  }
  action() {
    return this.pages.length ? { type: "ai", pages: [...this.pages], seconds: this.seconds } : null;
  }
  describe() {
    return `AI usage · ${this.pages.map((p) => PAGES.find((x) => x[0] === p)[1]).join(", ")}`;
  }
  get emptyText() {
    return "Pick at least one page";
  }
  load(a) {
    this.pages = Array.isArray(a.pages) && a.pages.length ? a.pages.filter((p) => PAGES.some((x) => x[0] === p)) : this.pages;
    this.seconds = Number(a.seconds) || 8;
    this.$$("#ai_pages .tile").forEach((x) => x.classList.toggle("on", this.pages.includes(x.dataset.p)));
    setRange(this.pane, "ai_sec", this.seconds, " s");
    this.preview();
    this.changed();
  }
}
