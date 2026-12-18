// Pixel Studio: main page. The live mirror (what the panel shows), tabs, and the shared action bar.
const V = new URL(import.meta.url).search;
const load = (f) => import(new URL(`./${f}${V}`, import.meta.url).href);
const ui = await load("ui.js");
const { CREATE_TABS } = await load("tabs_create.js");
const { MANAGE_TABS } = await load("tabs_manage.js");
const { DevicesTab } = await load("tabs_devices.js");
const { StatusTab } = await load("tabs_status.js");
const { esc, LedGrid, STYLE, DURATIONS, animate, TYPE_LABELS } = ui;

const ORIGIN = { page: "from Pixel Studio", manual: "by a service or automation", schedule: "by the schedule" };
const PREF = "pixel_studio.prefs";
// Commands that act on (or render for) one device: the selected one unless the caller names another.
const PER_DEVICE = new Set([
  "info", "subscribe", "effect_preview", "thumbnail", "preview_action", "play_action", "stop", "convert", "play",
  "upload_gif", "slot", "native", "slots", "speed_test", "fetch_image", "status_get", "status_set",
].map((t) => `pixel_studio/${t}`));
// Tabs that make pictures: they need a real pixel matrix, not a handful of light zones.
const PICTURE_TABS = new Set(["gallery", "text", "image", "draw", "clock", "home", "ai", "nowplaying", "camera"]);
const isMatrix = ({ w, h }) => w >= 8 && h >= 8;
const DEFAULTS = { realSpeed: true, animateTiles: true, tab: "effects", duration: "" };

function prefs() {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(PREF) || "{}") };
  } catch {
    return { ...DEFAULTS };
  }
}

function hhmm(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const now = new Date();
  const t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return t;
  const tomorrow = new Date(now.getTime() + 86400000);
  if (d.toDateString() === tomorrow.toDateString()) return `tomorrow ${t}`;
  return `${d.toLocaleDateString([], { weekday: "short" })} ${t}`;
}
const num = (v, digits = 1) => (v === null || v === undefined || v === "" ? "-" : typeof v === "number" ? String(Math.round(v * 10 ** digits) / 10 ** digits) : String(v));

class PixelStudioPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.prefs = prefs();
    this.tabs = {};
    this.library = { items: [], playlists: [] };
    this.schedule = null;
    this._listeners = new Set();
    // HA may set these before the element is upgraded; the own properties
    // would then hide the setters below, so re-apply them through the class.
    for (const key of ["narrow", "panel", "route", "hass"]) {
      if (Object.prototype.hasOwnProperty.call(this, key)) {
        const value = this[key];
        delete this[key];
        this[key] = value;
      }
    }
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._init();
  }
  get hass() {
    return this._hass;
  }
  set narrow(v) {
    this._narrow = v;
  }
  get isAdmin() {
    return !!this._hass?.user?.is_admin;
  }
  /** The panel's size in LEDs (from the latest snapshot). */
  get size() {
    const s = this.snapshot || this.info?.panels?.find((p) => p.address === this.target) || this.info?.panels?.[0] || {};
    return { w: Number(s.width) || 32, h: Number(s.height) || 32 };
  }

  savePrefs(patch) {
    Object.assign(this.prefs, patch);
    try {
      localStorage.setItem(PREF, JSON.stringify(this.prefs));
    } catch {}
  }

  $(id) {
    return this.shadowRoot.getElementById(id);
  }

  // ------------------------------------------------------------------ setup
  async _init() {
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <div class="top"><ha-menu-button></ha-menu-button><h1>Pixel Studio</h1></div>
      <div id="body"><div class="layout"><div class="card stage">Loading…</div></div></div>
      <div class="toast" id="toast"></div>`;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    menu.hass = this._hass;
    menu.narrow = this._narrow;
    try {
      this.info = await this._hass.callWS({ type: "pixel_studio/info" });
    } catch (e) {
      this.$("body").innerHTML = `<div class="layout"><div class="card stage"><div class="errbar">${esc(e.message)}</div></div></div>`;
      return;
    }
    ui.setColors(this.info.colors, this.info.palettes);
    if (!this.info.panels?.length) {
      // No device yet: only the device finder.
      const tab = new DevicesTab(this);
      this.tabs = { devices: tab };
      this.$("body").innerHTML = `<div class="layout"><div class="card work" style="grid-column:1 / -1">
        <div class="empty" style="padding:8px 0 0"><ha-icon icon="mdi:led-strip-variant"></ha-icon>
        No device yet. Switch yours on near a Bluetooth proxy: it shows up below, ready to add.</div>
        <section class="pane" data-pane="devices"></section></div></div>`;
      tab.pane = this.shadowRoot.querySelector('[data-pane="devices"]');
      tab.pane.innerHTML = tab.html();
      tab.mount();
      tab.show();
      return;
    }
    this.catalogue = this._hass.callWS({ type: "pixel_studio/catalogue" }).then((cat) => {
      if (cat.palettes && !Object.keys(this.info.palettes || {}).length) ui.setColors(this.info.colors, cat.palettes);
      return cat;
    });
    this.catalogue.catch(() => {});
    // The device picked last time, else the first one.
    const saved = this.info.panels.find((p) => p.address === this.prefs.panel);
    this.target = (saved || this.info.panels[0]).address; // tabs read the panel's size while they are built
    this._render();
    this._selectPanel(this.target);
    this._subscribeShared();
  }

  disconnectedCallback() {
    for (const k of ["_unsub", "_unsubLib", "_unsubSched"]) {
      this[k]?.then((u) => u()).catch(() => {});
      this[k] = null;
    }
    this._stopAnim?.();
    this._stopAnim = null;
  }
  connectedCallback() {
    if (this._hass && this.target && !this._unsub) {
      this._selectPanel(this.target);
      this._subscribeShared();
    }
  }

  _subscribeShared() {
    this._unsubLib = this._hass.connection.subscribeMessage((lib) => {
      this.library = lib;
      this.emit("library");
    }, { type: "pixel_studio/library/subscribe" });
    this._unsubSched = this._hass.connection.subscribeMessage((s) => {
      this.schedule = s;
      this._renderSched();
      this.emit("schedule");
    }, { type: "pixel_studio/schedule/subscribe" });
  }

  /** Tabs listen to shared data changes ("library", "schedule", "snapshot", "size"). */
  on(fn) {
    this._listeners.add(fn);
  }
  emit(what) {
    for (const fn of this._listeners) {
      try {
        fn(what);
      } catch (e) {
        console.error(e);
      }
    }
  }

  _selectPanel(address) {
    const old = this.size;
    if (this.target !== address) this.snapshot = null;
    this.target = address;
    this.savePrefs({ panel: address });
    const sel = this.$("panelsel");
    if (sel && sel.value !== address) sel.value = address;
    const size = this.size;
    if (this.stage && (old.w !== size.w || old.h !== size.h)) this.emit("size");
    this._applyTabs();
    this._unsub?.then((u) => u()).catch(() => {});
    this._unsub = this._hass.connection.subscribeMessage((snap) => this._onSnapshot(snap), {
      type: "pixel_studio/subscribe",
      panel: address,
    });
    this._unsub.catch((e) => this.toast(e.message || String(e), true));
  }

  _render() {
    const all = [...CREATE_TABS, null, ...MANAGE_TABS, StatusTab, DevicesTab];
    for (const T of all) if (T) this.tabs[T.id] = new T(this);
    const multi = this.info.panels.length > 1;
    const { w, h } = this.size;
    this.$("body").innerHTML = `
    <div class="layout">
      <div class="card stage">
        ${multi ? `<select id="panelsel">${this.info.panels.map((c) => `<option value="${esc(c.address)}">${esc(c.name || c.address)}${c.device?.family_name ? ` · ${esc(c.device.family_name)}` : ""}</option>`).join("")}</select>` : ""}
        <div class="screen">
          <canvas class="grid" id="stage"></canvas>
          <button class="pill live" id="pill"><span class="dot"></span><span id="pilltext">Live</span></button>
        </div>
        <div class="now">
          <div class="what"><div class="name" id="nowname">-</div><div class="sub" id="nowsub"></div></div>
          <button class="iconbtn" id="stop" title="Stop (keep the last picture)"><ha-icon icon="mdi:stop"></ha-icon></button>
          <button class="iconbtn" id="power" title="Panel power"><ha-icon icon="mdi:power"></ha-icon></button>
        </div>
        <div class="slider"><ha-icon icon="mdi:brightness-6"></ha-icon><input type="range" id="brightness" min="1" max="100"><output id="bval"></output></div>
        <div class="errbar hide" id="error"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span id="errtext"></span></div>
        <div class="schedbox" id="sched"></div>
        <details class="stats"><summary>Connection details ▾</summary>
          <div class="statgrid">
            <div class="stat"><b id="s_link">-</b>link</div>
            <div class="stat"><b id="s_fps">-</b>frames / s</div>
            <div class="stat"><b id="s_up">-</b>last upload s</div>
            <div class="stat"><b id="s_rssi">-</b>RSSI dBm</div>
            <div class="stat"><b id="s_mtu">-</b>MTU</div>
            <div class="stat"><b id="s_frames">-</b>frames sent</div>
            <div class="stat" style="grid-column:1 / -1"><b id="s_src">-</b>via</div>
          </div>
        </details>
      </div>
      <div class="card work">
        <nav class="tabbar" id="tabbar"><div class="tabs" id="tabs">${all
          .filter((T) => !T || T.id !== "settings")
          .map((T) => (T ? `<button data-tab="${T.id}" title="${esc(T.label)}"><ha-icon icon="${T.icon}"></ha-icon><span>${esc(T.label)}</span></button>` : `<div class="sep"></div>`))
          .join("")}</div>${
          this.tabs.settings ? `<button class="gear" data-tab="settings" title="Settings"><ha-icon icon="mdi:cog-outline"></ha-icon></button>` : ""
        }</nav>
        ${Object.values(this.tabs).map((t) => `<section class="pane hide" data-pane="${t.constructor.id}"></section>`).join("")}
        <div class="dock hide" id="dock">
          <canvas class="mini" id="dockmini" title="Back to the big preview"></canvas>
          <div class="grow" id="docktext"></div>
          <select id="dur" title="How long">${DURATIONS.map(([v, l]) => `<option value="${v}" ${v === this.prefs.duration ? "selected" : ""}>${l}</option>`).join("")}</select>
          <button class="sec" id="save" title="Save to library"><ha-icon icon="mdi:bookmark-plus-outline"></ha-icon><span class="wide">Save</span></button>
          <button class="act" id="show"><ha-icon icon="mdi:play"></ha-icon>Show<span class="wide">&nbsp;on panel</span></button>
        </div>
      </div>
    </div>`;

    this.stage = new LedGrid(this.$("stage"), { w, h });
    // Phones: a small copy of the stage in the bottom bar, since the big one scrolls away.
    const mini = new LedGrid(this.$("dockmini"), { mini: true, w, h });
    const setStage = this.stage.set.bind(this.stage);
    this.stage.set = (frame, fw, fh) => {
      setStage(frame, fw, fh);
      if (this.$("dockmini").offsetWidth) mini.set(this.stage.frame);
    };
    this.$("dockmini").addEventListener("click", () => this.$("stage").scrollIntoView({ behavior: "smooth", block: "center" }));
    this.$("panelsel")?.addEventListener("change", (ev) => this._selectPanel(ev.target.value));
    this.$("pill").addEventListener("click", () => this.previewing && this.stopPreview());
    this.$("stop").addEventListener("click", () => this.ws({ type: "pixel_studio/stop", panel: this.target }).then(() => this.toast("Stopped")).catch(() => {}));
    this.$("power").addEventListener("click", () => {
      const on = this.snapshot?.link?.power !== false;
      this.native({ command: "power", value: !on }, on ? "Panel off" : "Panel on");
    });
    const br = this.$("brightness");
    br.addEventListener("input", () => (this.$("bval").textContent = br.value + "%"));
    br.addEventListener("change", () => this.native({ command: "brightness", value: Number(br.value) }));
    this.$("tabbar").addEventListener("click", (ev) => {
      const t = ev.target.closest("button[data-tab]")?.dataset.tab;
      if (t) this.openTab(t);
    });
    // One row of tabs: labels drop to icons (the open tab keeps its label) when they don't fit.
    const bar = this.$("tabbar");
    const strip = this.$("tabs");
    this._fitTabs = () => {
      bar.classList.remove("compact");
      if (strip.scrollWidth > strip.clientWidth + 1) bar.classList.add("compact");
      const on = strip.querySelector("button.on");
      if (on) {
        const left = on.offsetLeft - strip.offsetLeft;
        if (left < strip.scrollLeft) strip.scrollLeft = left - 8;
        else if (left + on.offsetWidth > strip.scrollLeft + strip.clientWidth)
          strip.scrollLeft = left + on.offsetWidth - strip.clientWidth + 8;
      }
    };
    new ResizeObserver(() => this._fitTabs()).observe(bar);
    strip.addEventListener(
      "wheel",
      (ev) => {
        if (strip.scrollWidth <= strip.clientWidth || Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) return;
        strip.scrollLeft += ev.deltaY;
        ev.preventDefault();
      },
      { passive: false }
    );
    this.$("dur").addEventListener("change", (ev) => this.savePrefs({ duration: ev.target.value }));
    this.$("show").addEventListener("click", () => this._dockShow());
    this.$("save").addEventListener("click", () => this._dockSave());
    this.shadowRoot.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && this.previewing) this.stopPreview();
    });

    for (const t of Object.values(this.tabs)) {
      const pane = this.shadowRoot.querySelector(`[data-pane="${t.constructor.id}"]`);
      t.pane = pane;
    }
    this.$("panelsel") && (this.$("panelsel").value = this.target);
    this.openTab(this.tabs[this.prefs.tab] ? this.prefs.tab : "effects");
    this._applyTabs();
  }

  /** Show only the tabs that make sense for the selected device. */
  _applyTabs() {
    // Long screens (joined screens, 128x16 and up): the preview gets the whole width and
    // the picture tiles get fewer, wider columns, so they are not thin strips.
    const layout = this.shadowRoot.querySelector(".layout");
    const { w, h } = this.size;
    layout?.classList.toggle("wide", w >= h * 3);
    layout?.classList.toggle("tall", h >= w * 3);
    const bar = this.$("tabbar");
    if (!bar) return;
    const matrix = isMatrix(this.size);
    bar.querySelectorAll("button[data-tab]").forEach((b) => b.classList.toggle("hide", !matrix && PICTURE_TABS.has(b.dataset.tab)));
    if (!matrix && this.current && PICTURE_TABS.has(this.current.constructor.id)) this.openTab("effects");
    this._fitTabs?.();
  }

  openTab(id, payload) {
    const tab = this.tabs[id];
    if (!tab) return;
    if (!isMatrix(this.size) && PICTURE_TABS.has(id)) return this.openTab("effects", payload);
    if (this.current && this.current !== tab) this.current.hide?.();
    this.current = tab;
    this.savePrefs({ tab: id });
    if (!tab._mounted) {
      tab._mounted = true;
      tab.pane.innerHTML = tab.html();
      const r = tab.mount();
      if (r?.catch) r.catch((e) => console.error(e));
    }
    this.$("tabbar").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.tab === id));
    this._fitTabs?.();
    this.shadowRoot.querySelectorAll("[data-pane]").forEach((p) => p.classList.toggle("hide", p !== tab.pane));
    tab.show?.(payload);
    this.updateDock();
  }

  /** Switch to a device and show its own controls (from the Devices tab). */
  openDevice(address) {
    if (!this.info.panels.some((p) => p.address === address)) return;
    const sel = this.$("panelsel");
    if (sel) sel.value = address;
    this._selectPanel(address);
    this.openTab("device");
  }
  /** What the selected device can do by itself ("gif", "scenes", ...). */
  get caps() {
    const s = this.snapshot || this.info?.panels?.find((p) => p.address === this.target) || {};
    return new Set(s.device?.caps || []);
  }

  // ---------------------------------------------------------------- the dock
  updateDock() {
    const tab = this.current;
    const dock = this.$("dock");
    const has = tab && tab.constructor.dock !== false;
    dock.classList.toggle("hide", !has);
    if (!has) return;
    const action = tab.action?.();
    this.$("show").disabled = !action;
    this.$("save").disabled = !action || !this.isAdmin || ["off", "playlist", "item"].includes(action?.type);
    this.$("save").classList.toggle("hide", tab.constructor.noSave === true);
    this.$("docktext").textContent = action ? tab.describe?.() || TYPE_LABELS[action.type] : tab.emptyText || "Pick something to show";
  }
  async _dockShow() {
    const action = this.current?.action?.();
    if (!action) return;
    const v = this.$("dur").value;
    await this.play(action, v ? Number(v) : null, this.current.describe?.());
  }
  async _dockSave() {
    const action = this.current?.action?.();
    if (!action) return;
    await this.saveToLibrary(action, this.current.suggestName?.() || this.current.describe?.() || "My design", {
      id: this.current.editingId?.() || null,
    });
  }

  // ------------------------------------------------------------------ actions
  async ws(msg, { quiet = false } = {}) {
    if (this.target && msg.panel === undefined && PER_DEVICE.has(msg.type)) msg = { ...msg, panel: this.target };
    try {
      return await this._hass.callWS(msg);
    } catch (e) {
      if (!quiet) this.toast(e.message || String(e), true);
      throw e;
    }
  }
  /** The panel's own features (brightness, power, orientation, clock, scoreboard, timer). */
  async native(data, okText = null) {
    try {
      await this.ws({ type: "pixel_studio/native", panel: this.target, ...data });
      if (okText) this.toast(okText);
      return true;
    } catch {
      return false;
    }
  }
  async play(action, duration = null, label = null) {
    this.stopPreview();
    try {
      await this.ws({
        type: "pixel_studio/play_action",
        panel: this.target,
        action,
        ...(duration ? { duration } : {}),
        ...(label ? { name: String(label).slice(0, 80) } : {}),
      });
      const what = label || TYPE_LABELS[action.type] || "it";
      const gif = action.playback === "native" ? " (uploading the GIF first)" : "";
      this.toast(action.type === "off" ? "Panel off" : `Showing ${what}${duration ? ` for ${DURATIONS.find(([v]) => Number(v) === duration)?.[1] || duration + " s"}` : ""}${gif}`);
      return true;
    } catch {
      return false;
    }
  }
  async saveToLibrary(action, name, { id = null } = {}) {
    const res = await ui.dialog(this.shadowRoot, {
      heading: id ? "Update library item" : "Save to library",
      fields: [
        { key: "name", label: "Name", value: name },
        { key: "favorite", label: "Favourite ★", type: "checkbox", value: false },
        ...(id ? [{ key: "copy", label: "Save as a new copy instead", type: "checkbox", value: false }] : []),
      ],
      ok: "Save",
    });
    if (!res || !res.name) return null;
    try {
      const out = await this.ws({ type: "pixel_studio/library/save", name: res.name, action, ...(id && !res.copy ? { item_id: id } : {}), favorite: res.favorite });
      this.toast(`Saved "${res.name}" to the library`);
      return out.item_id;
    } catch {
      return null;
    }
  }
  /** Bake an action into a GIF and store it in one of the panel's slots (admin). */
  async storeInSlot(action) {
    const max = Number(this.info.max_slot) || 30;
    const res = await ui.dialog(this.shadowRoot, {
      heading: "Store as a GIF on the panel",
      body: `The panel keeps it in a slot and can play it by itself, also without Home Assistant. Uploading is slow (about 5 KB a second).`,
      fields: [{ key: "slot", label: "Slot", type: "select", options: Array.from({ length: max }, (_, i) => [String(i + 1), `Slot ${i + 1}`]), value: String(this._lastSlot || 1) }],
      ok: "Upload",
    });
    if (!res) return null;
    const slot = Number(res.slot);
    this._lastSlot = slot;
    this.toast(`Uploading to slot ${slot}…`);
    try {
      const out = await this.ws({ type: "pixel_studio/upload_gif", panel: this.target, slot, action });
      this.toast(`Stored in slot ${slot}${out?.bytes ? ` (${Math.round(out.bytes / 102.4) / 10} KB in ${num(out.seconds)} s)` : ""}`);
      this.emit("slots");
      return out;
    } catch {
      return null;
    }
  }

  toast(text, err = false) {
    const t = this.$("toast");
    if (!t) return;
    t.textContent = text;
    t.classList.toggle("err", !!err);
    t.classList.add("show");
    clearTimeout(this._toastT);
    this._toastT = setTimeout(() => t.classList.remove("show"), err ? 5000 : 2400);
  }

  // ---------------------------------------------------------------- preview
  /** Shortest ms between streamed frames, so previews look like what the link can do. */
  get linkMs() {
    if (!this.prefs.realSpeed) return 0;
    const st = this.snapshot?.status || {};
    const fps = Number(st.fps) > 0 && st.state === "playing" ? Number(st.fps) : 6;
    return Math.min(1500, 1000 / Math.max(0.5, fps));
  }
  /** Play frames (base64 or frame objects) on the stage, marked as a preview. */
  previewFrames(frames, durations, { streamed = true, label = "Preview", w, h } = {}) {
    this._stopAnim?.();
    if (!frames?.length) return;
    this.previewing = true;
    this._pill(label);
    const size = w && h ? { w, h } : this.size;
    this._stopAnim = animate(this.stage, frames, durations, { minMs: streamed ? this.linkMs : 0, w: size.w, h: size.h });
  }
  async previewAction(action, { label = "Preview", frames = 48 } = {}) {
    const serial = (this._pv = (this._pv || 0) + 1);
    try {
      const res = await this.ws({ type: "pixel_studio/preview_action", action, frames, panel: this.target }, { quiet: true });
      if (serial !== this._pv) return res;
      if (!res.frames?.length) {
        this.stopPreview();
        this._pill("Plays on the panel only", true);
      } else this.previewFrames(res.frames, res.durations, { streamed: res.streamed && !res.native, label, w: res.w, h: res.h });
      return res;
    } catch (e) {
      if (serial === this._pv) this._pill(e.message || "Preview failed", true);
      return null;
    }
  }
  stopPreview() {
    this._pv = (this._pv || 0) + 1;
    this._stopAnim?.();
    this._stopAnim = null;
    this.previewing = false;
    this._pill();
    if (this.snapshot) this._showLive();
  }
  _showLive() {
    const s = this.snapshot;
    const { w, h } = this.size;
    if (s.frame) this.stage.set(s.frame, w, h);
    else this.stage.set(null, w, h);
  }
  _pill(label, note = false) {
    const pill = this.$("pill");
    if (!pill) return;
    if (!this.previewing && !note) {
      const link = this.snapshot?.link;
      const members = Array.isArray(link?.members) ? link.members : null;
      const on = members ? members.filter((m) => m.connected).length : link?.connected !== false ? 1 : 0;
      const all = on === (members?.length || 1);
      pill.className = all ? "pill live" : on ? "pill" : "pill down";
      this.$("pilltext").textContent = all ? (members ? "Live on all screens" : "Live on panel") : on ? `${on} of ${members.length} screens connected` : members ? "Screens not connected" : "Panel not connected";
      pill.title = "";
      return;
    }
    pill.className = "pill preview";
    this.$("pilltext").textContent = `${label} · not sent  ✕`;
    pill.title = "Back to what the panel shows";
    if (note) this.previewing = true;
  }

  // --------------------------------------------------------------- snapshot
  _onSnapshot(snap) {
    const old = this.size;
    this.snapshot = snap;
    const size = this.size;
    if (!this.previewing) this._showLive();
    if (old.w !== size.w || old.h !== size.h) {
      this.emit("size");
      this._applyTabs();
    }
    const s = snap.status || {};
    const link = snap.link || {};
    const showing = s.item || s.job;
    this.$("nowname").textContent = showing ? showing : s.state === "idle" || !s.state ? "Nothing running" : s.state;
    const parts = [];
    if (s.state === "playing") parts.push(Number(s.fps) > 0 ? `Playing · ${num(s.fps)} fps` : "Playing");
    else if (s.state === "uploading") parts.push("Uploading");
    else parts.push(showing ? "Finished, the last picture stays" : "Idle");
    if (s.origin && ORIGIN[s.origin] && showing) parts.push(ORIGIN[s.origin]);
    this.$("nowsub").textContent = parts.join(" · ");
    const err = s.error || link.error || (link.available === false ? "The panel is out of reach" : "");
    this.$("error").classList.toggle("hide", !err);
    this.$("errtext").textContent = err || "";
    const br = this.$("brightness");
    if (this.shadowRoot.activeElement !== br && snap.brightness !== undefined && snap.brightness !== null) br.value = snap.brightness;
    this.$("bval").textContent = (snap.brightness ?? "-") + "%";
    this.$("power").classList.toggle("on", link.power !== false);
    this.$("power").title = link.power === false ? "Turn the panel on" : "Turn the panel off";
    const set = (id, v) => (this.$(id).textContent = v === null || v === undefined || v === "" ? "-" : v);
    const screens = Array.isArray(link.members) ? link.members : null;
    const up = screens ? screens.filter((m) => m.connected && !m.catching_up).length : 0;
    set("s_link", screens ? (up === screens.length ? "connected" : `${up} of ${screens.length} screens`) : link.connected ? "connected" : link.available === false ? "out of reach" : "idle");
    set("s_fps", num(s.fps));
    set("s_up", num(s.last_upload_s, 2));
    set("s_rssi", link.rssi);
    const mtus = screens ? screens.map((m) => m.mtu).filter(Boolean) : [];
    set("s_mtu", screens ? (mtus.length ? Math.min(...mtus) : null) : link.mtu);
    set("s_frames", s.frames_sent);
    set("s_src", link.via || link.source);
    if (!this.previewing) this._pill();
    this._renderSched();
    this.emit("snapshot");
  }

  _renderSched() {
    const box = this.$("sched");
    if (!box) return;
    const sc = this.schedule;
    if (!sc) {
      box.innerHTML = "";
      box.classList.add("hide");
      return;
    }
    box.classList.remove("hide");
    const on = sc.config.enabled;
    const st = sc.status || {};
    const origin = this.snapshot?.status?.origin;
    let text;
    if (!sc.config.rules.length) text = `<b>Schedule</b><br><span class="muted">No rules yet</span>`;
    else if (!on) text = `<b>Schedule is off</b><br><span class="muted">${sc.config.rules.length} rule${sc.config.rules.length > 1 ? "s" : ""} waiting</span>`;
    else {
      const now = st.active ? `Now: <b>${esc(st.active)}</b>${st.until ? ` until ${esc(hhmm(st.until))}` : ""}` : "Nothing scheduled right now";
      const next = st.next ? `<br><span class="muted">Next: ${esc(st.next)} · ${esc(hhmm(st.next_at))}</span>` : "";
      text = now + next;
    }
    const override = on && origin && origin !== "schedule" && (st.active || sc.config.fallback);
    box.innerHTML = `<ha-icon icon="mdi:calendar-clock"></ha-icon><div class="grow">${text}${
      override ? `<br><span class="muted">Paused by a manual show · </span><button class="link" id="resume">Resume</button>` : ""
    }</div>${
      sc.config.rules.length
        ? `<label class="switch" title="Schedule on/off"><input type="checkbox" id="schedon" ${on ? "checked" : ""} ${this.isAdmin ? "" : "disabled"}><span></span></label>`
        : `<button class="link" id="schedgo">Set up</button>`
    }`;
    box.querySelector("#resume")?.addEventListener("click", () => this.ws({ type: "pixel_studio/schedule/resume" }).then(() => this.toast("Schedule resumed")).catch(() => {}));
    box.querySelector("#schedgo")?.addEventListener("click", () => this.openTab("schedule"));
    box.querySelector("#schedon")?.addEventListener("change", (ev) => this.setScheduleEnabled(ev.target.checked));
  }
  async setScheduleEnabled(enabled) {
    const cfg = this.schedule.config;
    try {
      await this.ws({ type: "pixel_studio/schedule/save", config: { enabled, rules: cfg.rules, fallback: cfg.fallback } });
      this.toast(enabled ? "Schedule on" : "Schedule off");
    } catch {
      this._renderSched();
    }
  }
}

if (!customElements.get("pixel-studio-panel")) customElements.define("pixel-studio-panel", PixelStudioPanel);
