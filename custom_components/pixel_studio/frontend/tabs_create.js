// Pixel Studio: tabs that make something to show: effects, gallery, text, image, clock.
// Draw, Home, Now playing, Camera and Device live in their own files and are added to the list here.
const V = new URL(import.meta.url).search;
const imp = (f) => import(new URL(`./${f}${V}`, import.meta.url).href);
const ui = await imp("ui.js");
const {
  Tab, thumb, liveTile, limiter, debounce, esc, title, colorHtml, setColor, segHtml, wireControls, setSeg, rangeHtml, wireRange,
  setRange, playbackHtml, paletteCss, paletteNames,
} = ui;
const { DrawTab } = await imp("tabs_draw.js");
const { HomeTab } = await imp("tabs_home.js");
const { NowPlayingTab, CameraTab } = await imp("tabs_media.js");
const { AiTab } = await imp("tabs_ai.js");
const { DeviceTab } = await imp("tabs_device.js");

const queue = limiter(3); // tile previews: a few at a time

/** Categories to filter chips: [id, label, icon]. Accepts a list of {id,name,icon} or a {id: name} map. */
function catList(cats) {
  if (Array.isArray(cats)) return cats.map((c) => [c.id, c.name || title(c.id), c.icon || ""]);
  return Object.entries(cats || {}).map(([k, v]) => [k, typeof v === "string" ? v : v?.name || title(k), v?.icon || ""]);
}

// ===================================================================== Effects
// Effects made of large colour fields: the ones that still look like something on a handful of
// zones (light panels: 3x2). Fine detail (text, sprites, stars) turns into noise there.
const ZONE_EFFECTS = new Set([
  "plasma", "rainbow_wave", "kaleidoscope", "metaballs", "lava_lamp", "breathe", "twinkle",
  "fire", "ocean", "aurora", "thunderstorm", "fireflies", "candles", "underwater",
  "galaxy", "nebula", "clouds", "sunrise", "color_wash", "glow_orbs",
  "disco", "confetti", "heartbeat", "baubles",
]);

class EffectsTab extends Tab {
  static id = "effects";
  static label = "Effects";
  static icon = "mdi:creation";
  constructor(app) {
    super(app);
    this.filter = "all";
    this.sel = null;
    this.params = {};
    this.playback = "stream";
    this.cache = {};
    this.stops = [];
    this.preview = debounce(() => this._preview(), 300);
    app.on((what) => {
      if (what === "size" && this._mounted && this.effects) {
        this.cache = {};
        this._chips();
        this._grid();
        if (this.sel && app.current === this) this.preview();
      }
    });
  }
  html() {
    return `<div class="filters" id="ef_f"></div>
      <div class="grid-cards" id="ef_grid"><div class="hint">Loading effects…</div></div>
      <div class="paramsbox inline hide" id="ef_params"></div>
      <p class="hint" style="margin-top:14px">Effects are drawn in Home Assistant and streamed to the panel, as fast as Bluetooth allows (a few frames a second).
      On light panels and other devices with a few zones, only effects made of big colour fields are listed.
      Effects marked <b>GIF</b> repeat exactly, so they can also play as a <b>Smooth GIF</b> that the panel loops by itself.</p>`;
  }
  async mount() {
    let cat;
    try {
      cat = await this.app.catalogue;
    } catch (e) {
      this.$("#ef_grid").innerHTML = `<div class="errbar">${esc(e.message || e)}</div>`;
      return;
    }
    this.effects = cat.effects || [];
    this.cats = catList(cat.categories);
    this._chips();
    this.$("#ef_f").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-f]");
      if (!b) return;
      this.filter = b.dataset.f;
      this.$$("#ef_f .fchip").forEach((c) => c.classList.toggle("on", c === b));
      this._grid();
    });
    this._grid();
  }
  show() {
    if (this.sel) this.preview();
  }
  /** Effects that read well on this device: all on a pixel matrix, colour fields on a few zones. */
  get usable() {
    const { w, h } = this.app.size;
    return w >= 8 && h >= 8 ? this.effects : this.effects.filter((e) => ZONE_EFFECTS.has(e.id));
  }
  _chips() {
    const list = this.usable;
    const count = (c) => list.filter((e) => c === "all" || e.category === c).length;
    if (this.filter !== "all" && !count(this.filter)) this.filter = "all";
    this.$("#ef_f").innerHTML = [["all", "All", ""], ...this.cats.filter(([k]) => count(k))]
      .map(([k, l, icon]) => `<button class="fchip ${k === this.filter ? "on" : ""}" data-f="${esc(k)}">${icon ? `<ha-icon icon="${esc(icon)}"></ha-icon>` : ""}${esc(l)}<span class="n">${count(k)}</span></button>`)
      .join("");
  }
  _grid() {
    this.stops.forEach((s) => s());
    this.stops = [];
    const list = this.usable.filter((e) => this.filter === "all" || e.category === this.filter);
    const grid = this.$("#ef_grid");
    const box = this.$("#ef_params");
    if (box.parentNode === grid) grid.after(box);
    grid.innerHTML = list.length
      ? list
          .map(
            (e) => `<button class="tile ${this.sel?.id === e.id ? "on" : ""}" data-id="${esc(e.id)}">
          <canvas></canvas>
          <div class="corner">${e.loopable && this.app.caps.has("gif") ? `<span class="tag smooth" title="Can play as a smooth GIF">gif</span>` : ""}</div>
          <div class="t"><ha-icon icon="${esc(e.icon || "mdi:creation")}"></ha-icon><span>${esc(e.name)}</span></div>
          <div class="d">${esc(e.description)}</div>
          ${e.params?.length ? `<div class="tune"><ha-icon icon="mdi:tune-variant"></ha-icon>${e.params.length} setting${e.params.length > 1 ? "s" : ""}</div>` : ""}</button>`,
          )
          .join("")
      : `<div class="empty" style="grid-column:1/-1">No effects here.</div>`;
    const { w, h } = this.app.size;
    grid.querySelectorAll(".tile").forEach((tile) => {
      const e = this.effects.find((x) => x.id === tile.dataset.id);
      this.stops.push(liveTile(tile.querySelector("canvas"), () => this._thumb(e), { w, h, animateTiles: this.app.prefs.animateTiles }));
      tile.addEventListener("click", () => this.select(e));
    });
    if (!this._ro) {
      // Keep the settings under the selected tile's row when the grid reflows.
      this._ro = new ResizeObserver(debounce(() => this._placeParams(false), 100));
      this._ro.observe(grid);
    }
    this._placeParams(false);
  }
  _placeParams(scroll) {
    const grid = this.$("#ef_grid");
    const box = this.$("#ef_params");
    const tile = this.sel && !this.paramsClosed && grid.querySelector(`.tile[data-id="${CSS.escape(this.sel.id)}"]`);
    if (!tile) {
      box.classList.add("hide");
      if (box.parentNode === grid) grid.after(box);
      return;
    }
    box.classList.remove("hide");
    // The last tile in the selected tile's row; the settings open right below it.
    const tiles = [...grid.querySelectorAll(".tile")];
    const top = tile.offsetTop;
    let last = tile;
    for (const t of tiles.slice(tiles.indexOf(tile) + 1)) {
      if (t.offsetTop !== top) break;
      last = t;
    }
    if (last.nextElementSibling !== box) last.after(box);
    const col = tile.offsetLeft + tile.offsetWidth / 2 - box.offsetLeft;
    box.style.setProperty("--arrow-x", `${Math.max(20, col)}px`);
    if (scroll) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  _thumb(e) {
    if (!this.cache[e.id])
      this.cache[e.id] = queue(() => this.app.ws({ type: "pixel_studio/effect_preview", effect: e.id, params: {}, frames: 24 }, { quiet: true }))
        .then((r) => ({ frames: r.frames, durations: Math.round(1000 / (r.fps || e.fps || 8)), w: r.w, h: r.h, still: 6 }))
        .catch(() => null);
    return this.cache[e.id];
  }
  select(e, params = null, playback = null) {
    this.sel = e;
    this.paramsClosed = false;
    this.params = {};
    for (const p of e.params || []) this.params[p.key] = p.default;
    if (params) Object.assign(this.params, params);
    this.playback = e.loopable && playback === "native" ? "native" : "stream";
    this.$$("#ef_grid .tile").forEach((t) => t.classList.toggle("on", t.dataset.id === e.id));
    this._paramsForm();
    this._placeParams(true);
    this.preview();
    this.changed();
  }
  async _preview() {
    const e = this.sel;
    if (!e || this.app.current !== this) return;
    const serial = (this._serial = (this._serial || 0) + 1);
    try {
      const r = await this.app.ws({ type: "pixel_studio/effect_preview", effect: e.id, params: { ...this.params }, frames: 64 }, { quiet: true });
      if (serial !== this._serial || this.app.current !== this) return;
      this.app.previewFrames(r.frames, Math.round(1000 / (r.fps || 8)), { streamed: this.playback !== "native", label: e.name, w: r.w, h: r.h });
    } catch (err) {
      if (serial === this._serial) this.app._pill(err.message || "Preview failed", true);
    }
  }
  _paramsForm() {
    const e = this.sel;
    const box = this.$("#ef_params");
    const pals = new Set(paletteNames());
    const field = (p) => {
      const v = this.params[p.key];
      const id = `ep_${p.key}`;
      let input;
      if (p.kind === "int") input = rangeHtml(id, { min: p.min ?? 0, max: p.max ?? 100, value: v });
      else if (p.kind === "bool") input = `<label class="switch"><input type="checkbox" id="${esc(id)}" ${v ? "checked" : ""}><span></span></label>`;
      else if (p.kind === "choice")
        input = (p.options || []).length > 6
          ? `<select id="${esc(id)}">${p.options.map((o) => `<option value="${esc(o)}" ${o === v ? "selected" : ""}>${esc(title(o))}</option>`).join("")}</select>`
          : segHtml(id, (p.options || []).map((o) => [o, title(o)]), v);
      else if (p.kind === "palette") {
        const opts = p.options || [];
        const pl = opts.filter((o) => pals.has(o));
        const cols = opts.filter((o) => !pals.has(o));
        input = `<div class="chips" data-pal="${esc(p.key)}">${pl
          .map((name) => `<button class="fchip palchip ${v === name ? "on" : ""}" data-c="${esc(name)}"><i style="background:${esc(paletteCss(name))}"></i>${esc(title(name))}</button>`)
          .join("")}</div><div style="margin-top:6px">${colorHtml(id, pals.has(v) ? "" : v, { names: cols })}</div>`;
      } else if (p.kind === "color") input = colorHtml(id, v, { names: p.options || null });
      else input = `<input type="text" id="${esc(id)}" value="${esc(v ?? "")}">`;
      return `<div class="field"><label>${esc(p.label)}</label><div>${input}</div></div>`;
    };
    const admin = this.app.isAdmin;
    box.innerHTML = `<h3><ha-icon icon="${esc(e.icon || "mdi:creation")}"></ha-icon>${esc(e.name)}
        ${e.loopable && this.app.caps.has("gif") ? `<span class="tag smooth" style="margin-left:4px">gif</span>` : ""}
        <span style="flex:1"></span><button class="link" id="ep_reset">Reset</button>
        <button class="iconbtn" id="ep_close" title="Close"><ha-icon icon="mdi:close"></ha-icon></button></h3>
      <div class="hint">${esc(e.description)}</div>
      ${e.params?.length ? `<div class="pfields">${e.params.map(field).join("")}</div>` : `<div class="hint" style="margin-top:8px">This effect has no settings.</div>`}
      ${e.loopable && this.app.caps.has("gif") ? playbackHtml("ep_playback", this.playback) : ""}
      ${e.loopable && admin && this.app.caps.has("slots") ? `<div class="row"><button class="sec" id="ep_slot"><ha-icon icon="mdi:sd"></ha-icon>Store in a GIF slot</button></div>` : ""}`;
    box.querySelector("#ep_close").addEventListener("click", () => {
      this.paramsClosed = true;
      this._placeParams(false);
    });
    const set = (key, value) => {
      this.params[key] = value;
      this.preview();
      this.changed();
    };
    for (const p of e.params || []) {
      const id = `ep_${p.key}`;
      if (p.kind === "int") wireRange(box, id, (v) => set(p.key, v));
      if (p.kind === "bool") box.querySelector(`#${id}`).addEventListener("change", (ev) => set(p.key, ev.target.checked));
      if (p.kind === "choice" && box.querySelector(`select#${id}`)) box.querySelector(`#${id}`).addEventListener("change", (ev) => set(p.key, ev.target.value));
    }
    wireControls(box, (name, value) => {
      if (name === "ep_playback") {
        this.playback = value;
        this.preview();
        this.changed();
        return;
      }
      const key = name.replace(/^ep_/, "");
      if (key === name) return;
      box.querySelectorAll(`[data-pal="${CSS.escape(key)}"] .fchip`).forEach((c) => c.classList.remove("on"));
      set(key, value);
    });
    box.querySelectorAll("[data-pal]").forEach((pal) =>
      pal.addEventListener("click", (ev) => {
        const b = ev.target.closest("[data-c]");
        if (!b) return;
        pal.querySelectorAll(".fchip").forEach((c) => c.classList.toggle("on", c === b));
        setColor(box, `ep_${pal.dataset.pal}`, "");
        set(pal.dataset.pal, b.dataset.c);
      }),
    );
    box.querySelector("#ep_reset").addEventListener("click", () => this.select(e));
    box.querySelector("#ep_slot")?.addEventListener("click", () => this.app.storeInSlot(this.action()));
  }
  action() {
    return this.sel ? { type: "effect", effect: this.sel.id, params: { ...this.params }, playback: this.playback } : null;
  }
  describe() {
    return this.sel ? `${this.sel.name}${this.playback === "native" ? " · smooth GIF" : ""}` : "";
  }
  get emptyText() {
    return "Pick an effect";
  }
  async load(action) {
    await this.app.catalogue;
    const e = this.effects?.find((x) => x.id === action.effect);
    if (e) this.select(e, action.params || {}, action.playback);
  }
}

// ===================================================================== Gallery
class GalleryTab extends Tab {
  static id = "gallery";
  static label = "Gallery";
  static icon = "mdi:image-multiple";
  constructor(app) {
    super(app);
    this.cat = "all";
    this.q = "";
    this.sel = null;
    this.playback = "stream";
    this.cache = {};
    this.stops = [];
    app.on((what) => {
      if (what === "size" && this._mounted && this.entries) {
        this.cache = {};
        this._grid();
      }
    });
  }
  html() {
    return `<div class="filters" id="ga_f"></div>
      <div class="grid-thumbs" id="ga_grid"><div class="hint">Loading…</div></div>
      <div class="paramsbox hide" id="ga_opts"></div>`;
  }
  async mount() {
    let cat;
    try {
      cat = await this.app.catalogue;
    } catch (e) {
      this.$("#ga_grid").innerHTML = `<div class="errbar">${esc(e.message || e)}</div>`;
      return;
    }
    this.entries = cat.gallery || [];
    this.cats = catList(cat.gallery_categories);
    this.catName = Object.fromEntries(this.cats.map(([k, l]) => [k, l]));
    const count = (c) => this.entries.filter((e) => c === "all" || e.category === c).length;
    this.$("#ga_f").innerHTML =
      [["all", "All", ""], ...this.cats.filter(([k]) => count(k))]
        .map(([k, l, icon]) => `<button class="fchip ${k === this.cat ? "on" : ""}" data-f="${esc(k)}">${icon ? `<ha-icon icon="${esc(icon)}"></ha-icon>` : ""}${esc(l)}<span class="n">${count(k)}</span></button>`)
        .join("") + `<input type="search" id="ga_q" placeholder="Search…" style="margin-left:auto;width:150px">`;
    this.$("#ga_f").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-f]");
      if (!b) return;
      this.cat = b.dataset.f;
      this.$$("#ga_f .fchip").forEach((c) => c.classList.toggle("on", c === b));
      this._grid();
    });
    this.$("#ga_q").addEventListener("input", (ev) => {
      this.q = ev.target.value.toLowerCase();
      this._grid();
    });
    this._grid();
  }
  show() {
    if (this.sel) this._preview();
  }
  _frames(e, frames = 36) {
    const k = `${e.id}:${frames}`;
    if (!this.cache[k])
      this.cache[k] = queue(() => this.app.ws({ type: "pixel_studio/preview_action", action: { type: "gallery", id: e.id }, frames }, { quiet: true })).catch(() => null);
    return this.cache[k];
  }
  _grid() {
    this.stops.forEach((s) => s());
    this.stops = [];
    const list = this.entries.filter(
      (e) => (this.cat === "all" || e.category === this.cat) && (!this.q || e.name.toLowerCase().includes(this.q) || e.id.includes(this.q)),
    );
    const grid = this.$("#ga_grid");
    if (!list.length) {
      grid.innerHTML = `<div class="empty" style="grid-column:1/-1">Nothing matches "${esc(this.q)}".</div>`;
      return;
    }
    grid.innerHTML = list
      .map(
        (e) => `<button class="tile ${this.sel?.id === e.id ? "on" : ""}" data-id="${esc(e.id)}" title="${esc(e.name)}"><canvas></canvas>
        ${e.animated ? `<div class="corner"><span class="tag anim">${esc(e.frames || "")}f</span></div>` : ""}
        <div class="t" style="font-size:12px"><span>${esc(e.name)}</span></div></button>`,
      )
      .join("");
    grid.querySelectorAll(".tile").forEach((tile) => {
      const e = this.entries.find((x) => x.id === tile.dataset.id);
      const canvas = tile.querySelector("canvas");
      if (e.animated) this.stops.push(liveTile(canvas, () => this._frames(e), { still: e.thumb, w: 32, h: 32, animateTiles: this.app.prefs.animateTiles }));
      else thumb(canvas, e.thumb, 32, 32);
      tile.addEventListener("click", () => this.select(e));
    });
  }
  select(e, playback = null) {
    this.sel = e;
    if (playback) this.playback = playback;
    this.$$("#ga_grid .tile").forEach((t) => t.classList.toggle("on", t.dataset.id === e.id));
    const box = this.$("#ga_opts");
    box.classList.remove("hide");
    const admin = this.app.isAdmin;
    box.innerHTML = `<h3>${esc(e.name)} <span class="muted" style="font-weight:400;font-size:13px">· ${esc(this.catName[e.category] || title(e.category))}${e.animated ? ` · animation, ${esc(e.frames)} frames` : " · picture"}</span></h3>
      ${e.animated && this.app.caps.has("gif") ? playbackHtml("ga_playback", this.playback) : ""}
      <div class="row"><button class="sec" id="ga_edit"><ha-icon icon="mdi:draw"></ha-icon>Edit in Draw</button>
        ${admin && e.animated && this.app.caps.has("slots") ? `<button class="sec" id="ga_slot"><ha-icon icon="mdi:sd"></ha-icon>Store in a GIF slot</button>` : ""}</div>`;
    wireControls(box, (name, v) => {
      if (name !== "ga_playback") return;
      this.playback = v;
      this._preview();
      this.changed();
    });
    box.querySelector("#ga_edit").addEventListener("click", async () => {
      const r = await this._frames(e, 120);
      if (r?.frames?.length) this.app.openTab("draw", { frames: r.frames, durations: r.durations, w: r.w, h: r.h, name: e.name });
    });
    box.querySelector("#ga_slot")?.addEventListener("click", () => this.app.storeInSlot({ type: "gallery", id: e.id }));
    this._preview();
    this.changed();
  }
  _preview() {
    if (this.sel) this.app.previewAction(this.action(), { label: this.sel.name });
  }
  action() {
    if (!this.sel) return null;
    return { type: "gallery", id: this.sel.id, playback: this.sel.animated ? this.playback : "stream" };
  }
  describe() {
    return this.sel ? `${this.sel.name}${this.sel.animated && this.playback === "native" ? " · smooth GIF" : ""}` : "";
  }
  get emptyText() {
    return "Pick a picture";
  }
  async load(action) {
    await this.app.catalogue;
    const e = this.entries?.find((g) => g.id === action.id);
    if (e) this.select(e, action.playback);
  }
}

// ======================================================================== Text
const TEXT_DEFAULTS = { mode: "auto", font: "normal", scale: "1", color: "white", background: "black" };

class TextTab extends Tab {
  static id = "text";
  static label = "Text";
  static icon = "mdi:format-text";
  constructor(app) {
    super(app);
    this.s = { ...TEXT_DEFAULTS };
    this.preview = debounce(() => this.action() && this.app.previewAction(this.action(), { label: "Text", frames: 120 }), 450);
  }
  get fonts() {
    const f = this.app.info.fonts || ["normal"];
    return Array.isArray(f) ? f : Object.keys(f);
  }
  html() {
    const fonts = this.fonts;
    if (!fonts.includes(this.s.font)) this.s.font = fonts[0];
    return `<textarea id="tx_txt" placeholder="Type a message… Polish letters, ♥ → ← ° work" maxlength="500"></textarea>
      <div class="field"><label>Mode</label>${segHtml("tx_mode", [["auto", "Auto"], ["static", "Pages"], ["scroll", "Scroll"]], this.s.mode)}</div>
      <div class="field"><label>Font</label><div class="row" style="margin:0">${
        fonts.length > 5
          ? `<select id="tx_fontsel">${fonts.map((f) => `<option value="${esc(f)}" ${f === this.s.font ? "selected" : ""}>${esc(title(f))}</option>`).join("")}</select>`
          : segHtml("tx_font", fonts.map((f) => [f, title(f)]), this.s.font)
      }
        ${segHtml("tx_scale", [["1", "1×"], ["2", "2×"], ["3", "3×"]], this.s.scale)}</div></div>
      <div class="field"><label>Colour</label>${colorHtml("tx_color", this.s.color, { rainbow: true })}</div>
      <div class="field"><label>Background</label>${colorHtml("tx_bg", this.s.background, { bg: true })}</div>
      <div class="field" data-for="scroll"><label>Scroll speed</label><div class="row" style="margin:0">${rangeHtml("tx_speed", { min: 4, max: 80, value: 20, unit: " px/s" })}</div></div>
      <div class="field" data-for="static"><label>Seconds per page</label><input type="number" id="tx_hold" min="0" step="0.5" value="3"></div>
      <div class="field"><label>Repeat</label><label class="switch"><input type="checkbox" id="tx_loop"><span></span></label></div>
      <p class="hint"><b>Auto</b> shows short text as one picture and scrolls longer text. Scrolling is streamed frame by frame, so very fast speeds skip pixels.</p>`;
  }
  mount() {
    wireControls(this.pane, (name, v) => {
      const key = { tx_mode: "mode", tx_font: "font", tx_scale: "scale", tx_color: "color", tx_bg: "background" }[name];
      if (!key) return;
      this.s[key] = v;
      if (key === "mode") this._rows();
      this.preview();
      this.changed();
    });
    this.$("#tx_fontsel")?.addEventListener("change", (ev) => {
      this.s.font = ev.target.value;
      this.preview();
    });
    this.$("#tx_txt").addEventListener("input", () => {
      this.preview();
      this.changed();
    });
    for (const id of ["tx_hold", "tx_loop"]) this.$(`#${id}`).addEventListener("change", () => this.preview());
    wireRange(this.pane, "tx_speed", (v, final) => final && this.preview(), " px/s");
    this._rows();
  }
  show() {
    if (this.action()) this.preview();
  }
  _rows() {
    const m = this.s.mode;
    this.$$("[data-for]").forEach((r) => r.classList.toggle("hide", !(r.dataset.for === m || m === "auto")));
  }
  action() {
    const text = this.$("#tx_txt")?.value || "";
    if (!text.trim()) return null;
    return {
      type: "text",
      text,
      mode: this.s.mode,
      font: this.s.font,
      scale: Number(this.s.scale),
      color: this.s.color,
      background: this.s.background,
      speed: Number(this.$("#tx_speed").value) || 20,
      hold: Number(this.$("#tx_hold").value) || 0,
      loops: this.$("#tx_loop").checked ? 0 : 1,
    };
  }
  describe() {
    const t = this.$("#tx_txt")?.value.trim() || "";
    return `"${t.length > 28 ? t.slice(0, 27) + "…" : t}"`;
  }
  suggestName() {
    return this.$("#tx_txt")?.value.trim().slice(0, 40);
  }
  get emptyText() {
    return "Type some text";
  }
  load(a) {
    this.$("#tx_txt").value = a.text || "";
    for (const [k, id] of [["mode", "tx_mode"], ["font", "tx_font"], ["scale", "tx_scale"]]) {
      if (a[k] !== undefined && a[k] !== null) {
        this.s[k] = String(a[k]);
        setSeg(this.pane, id, a[k]);
      }
    }
    if (this.$("#tx_fontsel")) this.$("#tx_fontsel").value = this.s.font;
    this.s.color = a.color || "white";
    this.s.background = a.background || "black";
    setColor(this.pane, "tx_color", this.s.color);
    setColor(this.pane, "tx_bg", this.s.background);
    if (a.speed) setRange(this.pane, "tx_speed", a.speed, " px/s");
    if (a.hold !== undefined) this.$("#tx_hold").value = a.hold;
    this.$("#tx_loop").checked = a.loops === 0;
    this._rows();
    this.preview();
    this.changed();
  }
}

// ======================================================================= Image
const IMG_DEFAULTS = {
  fit: "contain", rotate: "0", mirror: false, zoom: 1, pan_x: 0, pan_y: 0,
  brightness: 1, contrast: 1, saturation: 1, hue_shift: 0, frame_step: 1, max_frames: 120,
};
const IMG_RANGES = [
  // id, key, unit
  ["im_zoom", "zoom", "×"], ["im_panx", "pan_x", ""], ["im_pany", "pan_y", ""], ["im_bri", "brightness", ""], ["im_con", "contrast", ""],
  ["im_sat", "saturation", ""], ["im_hue", "hue_shift", "°"], ["im_step", "frame_step", ""],
];

class ImageTab extends Tab {
  static id = "image";
  static label = "Image";
  static icon = "mdi:image-plus";
  constructor(app) {
    super(app);
    this.o = { ...IMG_DEFAULTS };
    this.image = null;
    this.result = null;
    this.playback = "stream";
    this.reconvert = debounce(() => this._convert(), 250);
  }
  html() {
    const { w, h } = this.app.size;
    return `<div class="drop" id="im_drop" tabindex="0"><ha-icon icon="mdi:image-plus"></ha-icon>
        <b>Drop an image or GIF</b>, click to choose, or paste with <kbd>Ctrl</kbd>+<kbd>V</kbd>
        <div class="hint">PNG, JPG, WebP, GIF up to 8 MB. Converted to <span id="im_size">${w}×${h}</span> in Home Assistant.</div></div>
      <input type="file" id="im_file" accept="image/*" class="hide">
      ${this.app.isAdmin ? `<div class="row" id="im_urlrow"><input type="url" id="im_url" placeholder="…or an address: https://…, /local/… or /media/local/…" style="flex:1;min-width:0">
        <button class="sec" id="im_urlgo"><ha-icon icon="mdi:link-variant"></ha-icon>Load</button></div>` : ""}
      <div id="im_tools" class="hide">
        <div class="row" id="im_info"></div>
        <div class="strip" id="im_strip"></div>
        <h3>Framing</h3>
        <div class="field"><label>Fit</label>${segHtml("im_fit", [["contain", "Whole picture"], ["cover", "Fill"], ["stretch", "Stretch"]], "contain")}</div>
        <div class="field"><label>Rotate</label><div class="row" style="margin:0">${segHtml("im_rot", [["0", "0°"], ["90", "90°"], ["180", "180°"], ["270", "270°"]], "0")}
          <label><input type="checkbox" id="im_mirror"> Mirror</label></div></div>
        <div class="field"><label>Zoom</label>${rangeHtml("im_zoom", { min: 1, max: 8, step: 0.25, value: 1, unit: "×" })}</div>
        <div class="field" data-pan><label>Move ↔</label>${rangeHtml("im_panx", { min: -1, max: 1, step: 0.05, value: 0 })}</div>
        <div class="field" data-pan><label>Move ↕</label>${rangeHtml("im_pany", { min: -1, max: 1, step: 0.05, value: 0 })}</div>
        <h3>Colours</h3>
        <div class="field"><label>Brightness</label>${rangeHtml("im_bri", { min: 0.2, max: 2, step: 0.05, value: 1 })}</div>
        <div class="field"><label>Contrast</label>${rangeHtml("im_con", { min: 0.2, max: 2.5, step: 0.05, value: 1 })}</div>
        <div class="field"><label>Saturation</label>${rangeHtml("im_sat", { min: 0, max: 3, step: 0.1, value: 1 })}</div>
        <div class="field"><label>Shift hue</label>${rangeHtml("im_hue", { min: -180, max: 180, step: 5, value: 0, unit: "°" })}</div>
        <div id="im_anim">
          <h3>Animation</h3>
          <div class="field"><label>Use every</label><div class="row" style="margin:0">${rangeHtml("im_step", { min: 1, max: 10, value: 1 })}<span class="hint">th frame</span></div></div>
          <div class="field"><label>Frames at most</label><input type="number" id="im_max" min="1" max="300" value="120"></div>
          <div class="field"><label>Seconds per frame</label><div class="row" style="margin:0"><input type="number" id="im_int" min="0" max="60" step="0.05" placeholder="GIF"><span class="hint">empty = the GIF's own timing</span></div></div>
          <div class="field"><label>Repeat</label><label class="switch"><input type="checkbox" id="im_loop" checked><span></span></label></div>
          ${this.app.caps.has("gif") ? playbackHtml("im_playback", "stream") : ""}
        </div>
        <div class="row"><button class="sec" id="im_reset"><ha-icon icon="mdi:restore"></ha-icon>Reset</button>
          <button class="sec" id="im_draw"><ha-icon icon="mdi:draw"></ha-icon>Edit in Draw</button>
          ${this.app.isAdmin && this.app.caps.has("slots") ? `<button class="sec" id="im_slot"><ha-icon icon="mdi:sd"></ha-icon>Store in a GIF slot</button>` : ""}
          <button class="sec" id="im_new"><ha-icon icon="mdi:image-plus"></ha-icon>Other image</button></div>
      </div>
      <p class="hint">Full colour. Bold shapes, logos, emoji and pixel art read best at this size; for photos try Fill and a little zoom.</p>`;
  }
  mount() {
    const drop = this.$("#im_drop");
    drop.addEventListener("click", () => this.$("#im_file").click());
    drop.addEventListener("keydown", (ev) => ev.key === "Enter" && this.$("#im_file").click());
    drop.addEventListener("dragover", (ev) => {
      ev.preventDefault();
      drop.classList.add("over");
    });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (ev) => {
      ev.preventDefault();
      drop.classList.remove("over");
      const f = ev.dataTransfer.files[0];
      if (f) this._load(f);
    });
    this.$("#im_file").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      ev.target.value = "";
      if (f) this._load(f);
    });
    const loadUrl = () => this._loadUrl(this.$("#im_url").value.trim());
    this.$("#im_urlgo")?.addEventListener("click", loadUrl);
    this.$("#im_url")?.addEventListener("keydown", (ev) => ev.key === "Enter" && loadUrl());
    this._paste = (ev) => {
      if (this.app.current !== this || !this.app.isConnected) return;
      const f = [...(ev.clipboardData?.files || [])].find((x) => x.type.startsWith("image/"));
      if (f) {
        ev.preventDefault();
        this._load(f);
      }
    };
    window.addEventListener("paste", this._paste);
    wireControls(this.pane, (name, v) => {
      if (name === "im_fit") this.o.fit = v;
      else if (name === "im_rot") this.o.rotate = v;
      else if (name === "im_playback") {
        this.playback = v;
        this._previewResult();
        this.changed();
        return;
      } else return;
      this._panRows();
      this.reconvert();
    });
    this.$("#im_mirror").addEventListener("change", (ev) => {
      this.o.mirror = ev.target.checked;
      this.reconvert();
    });
    for (const [id, key, unit] of IMG_RANGES)
      wireRange(this.pane, id, (v, final) => {
        this.o[key] = v;
        if (id === "im_zoom") this._panRows();
        if (final) this.reconvert();
      }, unit);
    this.$("#im_max").addEventListener("change", (ev) => {
      this.o.max_frames = Math.max(1, Math.min(300, Number(ev.target.value) || 120));
      this.reconvert();
    });
    this.$("#im_int").addEventListener("change", () => this._previewResult());
    this.$("#im_reset").addEventListener("click", () => this._reset());
    this.$("#im_new").addEventListener("click", () => this.$("#im_file").click());
    this.$("#im_draw").addEventListener("click", () => {
      const r = this.result;
      if (r) this.app.openTab("draw", { frames: r.frames, durations: this._durations(), w: r.w, h: r.h, name: this.image?.name });
    });
    this.$("#im_slot")?.addEventListener("click", () => this.action() && this.app.storeInSlot(this.action()));
    this.app.on((what) => {
      if (what !== "size") return;
      const { w, h } = this.app.size;
      this.$("#im_size").textContent = `${w}×${h}`;
      if (this.image) this.reconvert();
    });
    this._panRows();
  }
  show() {
    if (this.result) this._previewResult();
  }
  _panRows() {
    const show = this.o.zoom > 1 || this.o.fit === "cover";
    this.$$("[data-pan]").forEach((r) => r.classList.toggle("hide", !show));
  }
  _reset() {
    this.o = { ...IMG_DEFAULTS };
    setSeg(this.pane, "im_fit", "contain");
    setSeg(this.pane, "im_rot", "0");
    this.$("#im_mirror").checked = false;
    for (const [id, key, unit] of IMG_RANGES) setRange(this.pane, id, IMG_DEFAULTS[key], unit);
    this.$("#im_max").value = IMG_DEFAULTS.max_frames;
    this._panRows();
    this._convert();
  }
  _load(file) {
    if (file.size > 8 * 1024 * 1024) {
      this.app.toast("That image is larger than 8 MB", true);
      return;
    }
    const r = new FileReader();
    r.onload = () => this._use({ name: file.name || "pasted image", data: r.result });
    r.readAsDataURL(file);
  }
  async _loadUrl(url) {
    if (!url) return;
    const btn = this.$("#im_urlgo");
    btn.disabled = true;
    try {
      const res = await this.app.ws({ type: "pixel_studio/fetch_image", url });
      const name = decodeURIComponent(url.split("?")[0].split("/").filter(Boolean).pop() || "image");
      this._use({ name, data: res.data });
    } catch {
    } finally {
      btn.disabled = false;
    }
  }
  _use(image) {
    this.image = image;
    this.$("#im_drop").classList.add("hide");
    this.$("#im_urlrow")?.classList.add("hide");
    this.$("#im_tools").classList.remove("hide");
    this._convert();
  }
  async _convert() {
    if (!this.image) return;
    const serial = (this._serial = (this._serial || 0) + 1);
    this.$("#im_info").innerHTML = `<span class="hint">Converting ${esc(this.image.name)}…</span>`;
    try {
      const o = this.o;
      const res = await this.app.ws(
        {
          type: "pixel_studio/convert",
          data: this.image.data,
          fit: o.fit,
          rotate: Number(o.rotate),
          zoom: o.zoom,
          pan_x: o.pan_x,
          pan_y: o.pan_y,
          mirror: o.mirror,
          brightness: o.brightness,
          contrast: o.contrast,
          saturation: o.saturation,
          hue_shift: o.hue_shift,
          frame_step: o.frame_step,
          max_frames: o.max_frames,
        },
        { quiet: true },
      );
      if (serial !== this._serial) return;
      this.result = res;
      const n = res.frames.length;
      this.$("#im_info").innerHTML = `<ha-icon icon="mdi:check-circle-outline" style="color:var(--success-color,#2e7d32)"></ha-icon>
        <span><b>${esc(this.image.name)}</b> · ${n > 1 ? `${n} frames` : "still picture"} · ${esc(res.w)}×${esc(res.h)}. Preview on the left, not sent yet.</span>`;
      this.$("#im_anim").classList.toggle("hide", n < 2);
      this._strip();
      this._previewResult();
      this.changed();
    } catch (e) {
      if (serial === this._serial) this.$("#im_info").innerHTML = `<div class="errbar">${esc(e.message || e)}</div>`;
    }
  }
  _strip() {
    const r = this.result;
    const s = this.$("#im_strip");
    if (!r || r.frames.length < 2) {
      s.innerHTML = "";
      return;
    }
    const shown = r.frames.slice(0, 40);
    s.innerHTML = shown.map((_, i) => `<div class="tile" style="cursor:default"><canvas data-i="${i}"></canvas><div class="d" style="text-align:center">${i + 1}</div></div>`).join("") +
      (r.frames.length > shown.length ? `<div class="hint" style="align-self:center">+${r.frames.length - shown.length}</div>` : "");
    s.querySelectorAll("canvas").forEach((c) => thumb(c, r.frames[Number(c.dataset.i)], r.w, r.h));
  }
  _durations() {
    const iv = this.$("#im_int").value;
    return iv === "" ? this.result.durations : this.result.frames.map(() => Math.max(20, Math.round(Number(iv) * 1000)));
  }
  _previewResult() {
    const r = this.result;
    if (!r) return;
    this.app.previewFrames(r.frames, r.frames.length > 1 ? this._durations() : 1000, {
      streamed: r.frames.length > 1 && this.playback !== "native",
      label: "Image",
      w: r.w,
      h: r.h,
    });
  }
  action() {
    const r = this.result;
    if (!r) return null;
    if (r.frames.length === 1) return { type: "picture", frame: r.frames[0], w: r.w, h: r.h };
    return { type: "animation", frames: r.frames, durations: this._durations(), loops: this.$("#im_loop").checked ? 0 : 1, w: r.w, h: r.h, playback: this.playback };
  }
  describe() {
    return this.image ? `${this.image.name}${this.result?.frames.length > 1 && this.playback === "native" ? " · smooth GIF" : ""}` : "";
  }
  suggestName() {
    return (this.image?.name || "Image").replace(/\.[a-z0-9]+$/i, "");
  }
  get emptyText() {
    return "Add an image";
  }
}

// ======================================================================= Clock
const TEMPLATES = [
  ["Time", "{{ now().strftime('%H:%M') }}"],
  ["Date", "{{ now().strftime('%d.%m') }}"],
  ["Day", "{{ now().strftime('%a') }}"],
  ["Outside", "{{ state_attr('weather.forecast_home', 'temperature') | round(0) }}°"],
  ["Sun", "{{ 'Day' if is_state('sun.sun', 'above_horizon') else 'Night' }}"],
  ["Christmas", "{{ ((as_datetime(now().year ~ '-12-24') - now()).days + 1) }} days"],
];
const STYLE_INFO = {
  big: ["Big", "Hours over minutes."],
  small: ["Small", "Time on one line."],
  analog: ["Analog", "Hands on a dial; the accent colour marks the hours."],
  binary: ["Binary", "Read each column bottom-up: 1, 2, 4, 8."],
  date: ["Date", "Weekday, day and month. Changes once a day."],
  time_date: ["Time + date", "Time on top, the weekday and the date below."],
  countdown: ["Countdown", "Days left; on the last day hours and minutes, in the last hour minutes and seconds."],
  weather: ["Weather", "Time, a weather icon and the temperature, coloured from cold blue to hot red."],
};
const SECONDS_LABELS = { off: "Off", dot: "Running dot", fill: "Filling border" };
const TARGETS = [["Christmas", "12-24"], ["New Year", "01-01"], ["Tonight 18:00", "18:00"]];
const usesLang = (st) => /date|day|countdown|week|calendar/.test(st);
const usesWeather = (st) => /weather/.test(st);
const isCountdown = (st) => /countdown/.test(st);

class ClockTab extends Tab {
  static id = "clock";
  static label = "Clock";
  static icon = "mdi:clock-digital";
  constructor(app) {
    super(app);
    this.sub = "clock";
    this.s = {
      style: "big", hours: "white", minutes: "yellow", accent: "cyan", background: "black", seconds: "off", lang: "auto",
      target: "12-24", label: "XMAS", weather: "", temp: "", lcolor: "white", lmode: "auto", lfont: "normal",
    };
    this.preview = debounce(() => this.action() && this.app.previewAction(this.action(), { label: this.sub === "clock" ? "Clock" : "Live text", frames: 30 }), 400);
    app.on((what) => what === "size" && this._mounted && this._thumbs());
  }
  get styles() {
    return this.app.info.clock_styles?.length ? this.app.info.clock_styles : Object.keys(STYLE_INFO);
  }
  get fonts() {
    const f = this.app.info.fonts || ["normal"];
    return Array.isArray(f) ? f : Object.keys(f);
  }
  html() {
    if (!this.styles.includes(this.s.style)) this.s.style = this.styles[0];
    return `<div class="row" style="margin-top:0">${segHtml("ck_sub", [["clock", "Clock"], ["live", "Live text"]], "clock")}</div>
      <div data-sub="clock">
        <div class="grid-thumbs" id="ck_styles" style="grid-template-columns:repeat(auto-fill,minmax(96px,1fr))">${this.styles
          .map((v) => `<button class="tile ${v === this.s.style ? "on" : ""}" data-st="${esc(v)}" title="${esc(STYLE_INFO[v]?.[1] || "")}"><canvas></canvas><div class="t"><span>${esc(STYLE_INFO[v]?.[0] || title(v))}</span></div></button>`)
          .join("")}</div>
        <div id="ck_form"></div>
      </div>
      <div data-sub="live" class="hide">
        <textarea id="ck_tpl" placeholder="{{ states('sensor.outdoor_temperature') }}°"></textarea>
        <div class="filters" style="margin-top:6px"><span class="lbl">Examples:</span>${TEMPLATES.map(([l], i) => `<button class="fchip" data-tpl="${i}">${esc(l)}</button>`).join("")}</div>
        <div class="field"><label>Mode</label>${segHtml("ck_lmode", [["auto", "Auto"], ["static", "Still"], ["scroll", "Scroll"]], "auto")}</div>
        <div class="field"><label>Font</label><select id="ck_lfont">${this.fonts.map((f) => `<option value="${esc(f)}">${esc(title(f))}</option>`).join("")}</select></div>
        <div class="field"><label>Refresh every</label><div class="row" style="margin:0"><input type="number" id="ck_int" min="1" value="30"><span class="lbl">seconds</span></div></div>
        <div class="field"><label>Colour</label>${colorHtml("ck_lc", "white", { rainbow: true })}</div>
        <p class="hint">Any Home Assistant template. Unchanged text is not sent again. For sensors drawn nicely (icons, graphs, colours) use the <b>Home</b> tab.</p>
      </div>`;
  }
  mount() {
    const states = this.app.hass?.states || {};
    this.s.weather = Object.keys(states).find((e) => e.startsWith("weather.")) || "";
    wireControls(this.pane.querySelector("[data-sub=live]"), (name, v) => {
      if (name === "ck_lc") this.s.lcolor = v;
      if (name === "ck_lmode") this.s.lmode = v;
      this.preview();
      this.changed();
    });
    this.$("#ck_lfont").addEventListener("change", (ev) => {
      this.s.lfont = ev.target.value;
      this.preview();
    });
    wireControls(this.pane.querySelector(".row"), (name, v) => {
      this.sub = v;
      this.$$("[data-sub]").forEach((s) => s.classList.toggle("hide", s.dataset.sub !== v));
      this.preview();
      this.changed();
    });
    this.$$("#ck_styles .tile").forEach((t) =>
      t.addEventListener("click", () => {
        this.s.style = t.dataset.st;
        this.$$("#ck_styles .tile").forEach((x) => x.classList.toggle("on", x === t));
        this._form();
        this.preview();
        this.changed();
      }),
    );
    this.$("#ck_tpl").addEventListener("input", () => {
      this.preview();
      this.changed();
    });
    this.$("#ck_int").addEventListener("change", () => this.changed());
    this.$$("[data-tpl]").forEach((b) =>
      b.addEventListener("click", () => {
        this.$("#ck_tpl").value = TEMPLATES[Number(b.dataset.tpl)][1];
        this.preview();
        this.changed();
      }),
    );
    this._form();
    this._thumbs();
  }
  _thumbs() {
    const serial = (this._ts = (this._ts || 0) + 1);
    this.$$("#ck_styles .tile").forEach((t) => {
      const action = this._clock(t.dataset.st);
      queue(() => this.app.ws({ type: "pixel_studio/thumbnail", action }, { quiet: true }))
        .then((r) => serial === this._ts && thumb(t.querySelector("canvas"), r.frame, r.w, r.h))
        .catch(() => {});
    });
  }
  _form() {
    const s = this.s;
    const st = s.style;
    const states = this.app.hass?.states || {};
    const weathers = Object.keys(states).filter((e) => e.startsWith("weather.")).sort();
    const temps = Object.values(states)
      .filter((x) => x.entity_id.startsWith("sensor.") && x.attributes.device_class === "temperature")
      .sort((a, b) => (a.attributes.friendly_name || "").localeCompare(b.attributes.friendly_name || ""));
    const labels = st === "analog" ? ["Hour hand", "Minute hand"] : st === "date" ? ["Day", "Month"] : isCountdown(st) ? ["Number", "Second part"] : ["Hours", "Minutes"];
    const modes = this.app.info.seconds_modes?.length ? this.app.info.seconds_modes : ["off", "dot", "fill"];
    if (!modes.includes(s.seconds)) s.seconds = modes[0];
    this.$("#ck_form").innerHTML = `
      <div class="field"><label>${labels[0]}</label>${colorHtml("ck_h", s.hours)}</div>
      <div class="field"><label>${labels[1]}</label>${colorHtml("ck_m", s.minutes)}</div>
      <div class="field"><label>Accent</label>${colorHtml("ck_a", s.accent)}</div>
      <div class="field"><label>Background</label>${colorHtml("ck_bg", s.background, { bg: true })}</div>
      <div class="field"><label>Seconds</label>${segHtml("ck_sec", modes.map((m) => [m, SECONDS_LABELS[m] || title(m)]), s.seconds)}</div>
      ${usesLang(st) ? `<div class="field"><label>Language</label>${segHtml("ck_lang", [["auto", "Auto"], ["en", "English"], ["pl", "Polski"]], s.lang)}</div>` : ""}
      ${isCountdown(st) ? `<div class="field"><label>Count down to</label><div><input type="text" id="ck_target" value="${esc(s.target)}" placeholder="12-24 · 2026-12-24 18:00 · 18:30" style="width:100%">
          <div class="filters" style="margin:6px 0 0">${TARGETS.map(([l, v]) => `<button class="fchip" data-tg="${esc(v)}">${esc(l)}</button>`).join("")}</div></div></div>
        <div class="field"><label>Label</label><input type="text" id="ck_label" maxlength="8" value="${esc(s.label)}" placeholder="e.g. XMAS" style="width:120px"></div>` : ""}
      ${usesWeather(st) ? `<div class="field"><label>Weather</label><select id="ck_weather"><option value="">None</option>${weathers.map((e) => `<option value="${esc(e)}" ${e === s.weather ? "selected" : ""}>${esc(states[e].attributes.friendly_name || e)}</option>`).join("")}</select></div>
        <div class="field"><label>Temperature from</label><select id="ck_temp"><option value="">The weather entity</option>${temps.map((x) => `<option value="${esc(x.entity_id)}" ${x.entity_id === s.temp ? "selected" : ""}>${esc(x.attributes.friendly_name || x.entity_id)}</option>`).join("")}</select></div>` : ""}
      <p class="hint">${esc(STYLE_INFO[st]?.[1] || "")}</p>`;
    const form = this.$("#ck_form");
    const upd = (thumbs = false) => {
      if (thumbs) this._thumbs();
      this.preview();
      this.changed();
    };
    wireControls(form, (name, v) => {
      const key = { ck_h: "hours", ck_m: "minutes", ck_a: "accent", ck_bg: "background", ck_sec: "seconds", ck_lang: "lang" }[name];
      if (key) s[key] = v;
      upd(["ck_h", "ck_m", "ck_a", "ck_bg"].includes(name));
    });
    form.querySelector("#ck_target")?.addEventListener("input", debounce((ev) => ((s.target = ev.target.value.trim()), upd()), 400));
    form.querySelector("#ck_label")?.addEventListener("input", debounce((ev) => ((s.label = ev.target.value.trim().toUpperCase()), upd()), 400));
    form.querySelectorAll("[data-tg]").forEach((b) =>
      b.addEventListener("click", () => {
        s.target = b.dataset.tg;
        form.querySelector("#ck_target").value = s.target;
        upd();
      }),
    );
    form.querySelector("#ck_weather")?.addEventListener("change", (ev) => ((s.weather = ev.target.value), upd()));
    form.querySelector("#ck_temp")?.addEventListener("change", (ev) => ((s.temp = ev.target.value), upd()));
  }
  show() {
    this.preview();
  }
  _clock(style = this.s.style) {
    const s = this.s;
    const a = {
      type: "clock", style, hours_color: s.hours, minutes_color: s.minutes, accent_color: s.accent, background: s.background, seconds: s.seconds,
    };
    if (usesLang(style)) a.lang = s.lang;
    if (isCountdown(style)) Object.assign(a, { target: s.target || "12-24", label: s.label });
    if (usesWeather(style)) {
      if (s.weather) a.weather_entity = s.weather;
      if (s.temp) a.temperature_entity = s.temp;
    }
    return a;
  }
  action() {
    if (this.sub === "clock") return this._clock();
    const template = this.$("#ck_tpl")?.value.trim();
    if (!template) return null;
    return { type: "live", template, mode: this.s.lmode, font: this.s.lfont, interval: Number(this.$("#ck_int").value) || 30, color: this.s.lcolor };
  }
  describe() {
    if (this.sub !== "clock") return "Live text";
    const name = STYLE_INFO[this.s.style]?.[0] || title(this.s.style);
    return isCountdown(this.s.style) && this.s.label ? `Countdown · ${this.s.label}` : `Clock (${name.toLowerCase()})`;
  }
  get emptyText() {
    return "Write a template";
  }
  load(action) {
    const sub = action.type === "live" ? "live" : "clock";
    this.sub = sub;
    setSeg(this.pane, "ck_sub", sub);
    this.$$("[data-sub]").forEach((x) => x.classList.toggle("hide", x.dataset.sub !== sub));
    if (sub === "live") {
      this.$("#ck_tpl").value = action.template || "";
      this.$("#ck_int").value = action.interval || 30;
      this.s.lmode = action.mode || "auto";
      this.s.lcolor = action.color || "white";
      this.s.lfont = action.font || this.s.lfont;
      this.$("#ck_lfont").value = this.s.lfont;
      setSeg(this.pane, "ck_lmode", this.s.lmode);
      setColor(this.pane, "ck_lc", this.s.lcolor);
    } else {
      const s = this.s;
      Object.assign(s, {
        style: action.style || "big",
        hours: action.hours_color ?? "white",
        minutes: action.minutes_color ?? "yellow",
        accent: action.accent_color ?? "cyan",
        background: action.background ?? "black",
        seconds: action.seconds || "off",
        lang: action.lang || "auto",
        target: action.target || s.target,
        label: action.label ?? s.label,
        weather: action.weather_entity || s.weather,
        temp: action.temperature_entity || "",
      });
      this.$$("#ck_styles .tile").forEach((x) => x.classList.toggle("on", x.dataset.st === s.style));
      this._form();
      this._thumbs();
    }
    this.preview();
    this.changed();
  }
}

export const CREATE_TABS = [EffectsTab, GalleryTab, TextTab, ImageTab, DrawTab, ClockTab, HomeTab, AiTab, NowPlayingTab, CameraTab, DeviceTab];
