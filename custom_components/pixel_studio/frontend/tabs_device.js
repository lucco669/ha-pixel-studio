// Pixel Studio: Device tab. The device's own features (brightness, power, and whatever it has:
// orientation, clock, scoreboard, stopwatch, stored GIFs, built-in scenes, music mode) and its link.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, thumb, esc, segHtml, wireControls, setSeg, rangeHtml, wireRange, setRange, dialog } = ui;

// Joined screens: one block per screen, filled from the snapshot.
const SCREENS = `<div id="dv_screens" class="hide"></div>`;
const r0 = (v) => (v === null || v === undefined ? "-" : String(v));

const ago = (iso) => {
  if (!iso) return "-";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (!isFinite(s)) return "-";
  if (s < 5) return "just now";
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(iso).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
};
const r1 = (v, d = 1) => (typeof v === "number" ? String(Math.round(v * 10 ** d) / 10 ** d) : v ?? "-");

export class DeviceTab extends Tab {
  static id = "device";
  static label = "Device";
  static icon = "mdi:led-strip-variant";
  static dock = false;
  constructor(app) {
    super(app);
    this.slot = 1;
    this.slots = null; // what the backend knows about stored GIFs, if it can tell
    this.clock = { style: 0, show_date: true, format_24: true };
    this.score = { p1: 0, p2: 0 };
    this.scene = 1;
    this.sceneSpeed = 50;
    this.music = { mode: 1, sensitivity: 60 };
    app.on((what) => {
      if (!this._mounted) return;
      if (what === "snapshot") {
        // Another kind of device: rebuild the controls it has.
        const key = this._key();
        if (this._capsKey !== undefined && key !== this._capsKey) {
          this.pane.innerHTML = this.html();
          this.mount();
        }
        this._status();
      }
      if (what === "slots") this._loadSlots();
    });
  }
  get clockStyles() {
    const n = this.app.info.native_clock_styles;
    if (Array.isArray(n)) return n.map((x, i) => (typeof x === "object" ? [Number(x.id ?? i), x.name || `Style ${i + 1}`] : [i, String(x)]));
    return Array.from({ length: Number(n) || 9 }, (_, i) => [i, `Style ${i + 1}`]);
  }
  get dev() {
    return (this.app.snapshot || this.app.info.panels.find((p) => p.address === this.app.target) || {}).device || {};
  }
  html() {
    const admin = this.app.isAdmin;
    const caps = this.app.caps;
    this._capsKey = this._key();
    const dev = this.dev;
    const max = Number(dev.max_slot || this.app.info.max_slot) || 30;
    const head = `<h3>${esc(dev.family_name || "Device")}</h3>
      ${dev.frame_seconds >= 0.8 ? `<p class="hint" style="margin-top:0">A full picture takes about ${Math.round(dev.frame_seconds * 10) / 10} s on this device; animations where few pixels change run faster.</p>` : ""}
      <div class="field"><label>Power</label><label class="switch"><input type="checkbox" id="dv_power"><span></span></label></div>
      <div class="field"><label>Brightness</label>${rangeHtml("dv_bri", { min: 1, max: 100, value: this.app.snapshot?.brightness ?? 50, unit: "%" })}</div>
      <div class="field"><label>Orientation</label>${segHtml("dv_rot", this._angles().map((a) => [String(a), `${a}°`]), this._orientation())}</div>
      <div class="field"><label>Mirror</label><label class="switch"><input type="checkbox" id="dv_mirror"><span></span></label></div>
      <p class="hint">Hung upside down or seen from behind? Turn and mirror the pictures to match. ${caps.has("orientation") ? "The panel turns by itself where it can (a quarter turn of a panel that isn't square is done here); mirroring is done before each picture is sent." : "Every picture is turned before it is sent."} A quarter turn of a long screen swaps its width and height (128x16 hung on its side draws as 16x128), and what it shows starts again at the new size. The preview here keeps showing the picture the way the room sees it. The device's own clocks, text, scenes and music mode can't be mirrored.</p>
      <div class="row"><button class="sec" id="dv_blink"><ha-icon icon="mdi:flash-outline"></ha-icon>Blink to find it</button></div>`;
    const names = dev.scene_names || {};
    const scenes = caps.has("scenes")
      ? `<h3>Built-in scenes</h3>
      <p class="hint" style="margin-top:0">The device animates these by itself: smooth, and no Bluetooth traffic once started.</p>
      <div class="filters" id="dv_scenes">${Array.from({ length: Number(dev.scenes) || 0 }, (_, i) => i + 1)
        .map((n) => `<button class="fchip ${n === this.scene ? "on" : ""}" data-scene="${n}" title="${esc(names[n] || `Scene ${n}`)}">${names[n] ? esc(`${n} ${names[n]}`) : n}</button>`)
        .join("")}</div>
      <div class="field"><label>Speed</label>${rangeHtml("dv_sspeed", { min: 0, max: 100, value: this.sceneSpeed })}</div>
      <div class="row"><button class="act" id="dv_scenego"><ha-icon icon="mdi:play"></ha-icon>Show scene</button></div>`
      : "";
    const music = caps.has("music")
      ? `<h3>Music mode</h3>
      <p class="hint" style="margin-top:0">Reacts to sound with the device's own microphone.</p>
      <div class="field"><label>Mode</label>${segHtml("dv_mmode", [["1", "1"], ["2", "2"], ["3", "3"], ["4", "4"]], String(this.music.mode))}</div>
      <div class="field"><label>Sensitivity</label>${rangeHtml("dv_msens", { min: 1, max: 100, value: this.music.sensitivity })}</div>
      <div class="row"><button class="act" id="dv_musicgo"><ha-icon icon="mdi:music"></ha-icon>Start music mode</button></div>`
      : "";
    const SW = ["#ffffff", "#ffb46b", "#ff2a00", "#ff8800", "#ffe100", "#4cff00", "#00ffb0", "#00c8ff", "#0040ff", "#8a00ff", "#ff00c8"];
    const color = caps.has("solid")
      ? `<h3>Colour</h3>
      <p class="hint" style="margin-top:0">One colour on the whole device. For moving colours, use Effects.</p>
      <div class="filters" id="dv_sw">${SW.map((c) => `<button class="fchip" data-col="${c}" title="${c}" style="background:${c};width:34px;height:30px;padding:0"></button>`).join("")}
        <input type="color" id="dv_col" value="#ff8800" title="Any colour" style="width:44px;height:30px;border:none;background:none;padding:0"></div>`
      : "";
    if (!caps.has("native_clock")) {
      return `${head}${color}${scenes}${music}
      <h3>Connection</h3>
      <div class="statgrid" id="dv_link"></div>
      <div class="errbar hide" id="dv_err" style="margin-top:8px"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span></span></div>
      ${SCREENS}`;
    }
    return `${head}${scenes}${music}

      <h3>Panel clock</h3>
      <p class="hint" style="margin-top:0">The panel's own clock. It keeps time by itself, so it needs no Bluetooth traffic once shown.</p>
      <div class="filters" id="dv_clock">${this.clockStyles.map(([v, l]) => `<button class="fchip ${v === this.clock.style ? "on" : ""}" data-cs="${esc(v)}">${esc(l)}</button>`).join("")}</div>
      <div class="row"><label><input type="checkbox" id="dv_date" ${this.clock.show_date ? "checked" : ""}> Show the date</label>
        <label><input type="checkbox" id="dv_24" ${this.clock.format_24 ? "checked" : ""}> 24 hours</label>
        <button class="act" id="dv_clockgo"><ha-icon icon="mdi:clock-outline"></ha-icon>Show clock</button></div>

      <h3>Scoreboard</h3>
      <div class="row" style="gap:22px">
        <div class="score"><span class="lbl">Left</span><button class="iconbtn" data-sc="p1:-1" title="Left minus one"><ha-icon icon="mdi:minus"></ha-icon></button>
          <b id="dv_p1">0</b><button class="iconbtn" data-sc="p1:1" title="Left plus one"><ha-icon icon="mdi:plus"></ha-icon></button></div>
        <div class="score"><span class="lbl">Right</span><button class="iconbtn" data-sc="p2:-1" title="Right minus one"><ha-icon icon="mdi:minus"></ha-icon></button>
          <b id="dv_p2">0</b><button class="iconbtn" data-sc="p2:1" title="Right plus one"><ha-icon icon="mdi:plus"></ha-icon></button></div>
        <button class="sec" id="dv_screset"><ha-icon icon="mdi:restore"></ha-icon>Reset</button>
      </div>

      <h3>Stopwatch</h3>
      <div class="row"><button class="sec" data-tm="start"><ha-icon icon="mdi:play"></ha-icon>Start</button>
        <button class="sec" data-tm="pause"><ha-icon icon="mdi:pause"></ha-icon>Pause</button>
        <button class="sec" data-tm="stop"><ha-icon icon="mdi:stop"></ha-icon>Stop</button></div>

      <h3>Stored GIFs</h3>
      <p class="hint" style="margin-top:0">The panel keeps up to ${max} GIFs and plays them by itself. Store one from Effects, Gallery, Image or Draw.</p>
      <div class="slots" id="dv_slots"></div>
      <div class="row"><span class="lbl" id="dv_slotname"></span>
        <button class="act" id="dv_slotshow"><ha-icon icon="mdi:play"></ha-icon>Show slot</button>
        ${admin ? `<button class="sec" id="dv_slotdel" style="color:var(--error-color,#c62828)"><ha-icon icon="mdi:delete-outline"></ha-icon>Delete</button>` : ""}</div>

      <h3>Bluetooth link</h3>
      <div class="statgrid" id="dv_link"></div>
      <div class="errbar hide" id="dv_err" style="margin-top:8px"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span></span></div>
      ${SCREENS}`;
  }
  mount() {
    this.$("#dv_blink").addEventListener("click", () => this.app.native({ command: "identify" }, "Blinked"));
    this.$$("#dv_scenes [data-scene]").forEach((b) =>
      b.addEventListener("click", () => {
        this.scene = Number(b.dataset.scene);
        this.$$("#dv_scenes .fchip").forEach((x) => x.classList.toggle("on", x === b));
      }),
    );
    if (this.$("#dv_sspeed")) wireRange(this.pane, "dv_sspeed", (v) => (this.sceneSpeed = Number(v)));
    this.$("#dv_scenego")?.addEventListener("click", () => {
      this.app.stopPreview();
      this.app.native({ command: "scene", scene: this.scene, speed: this.sceneSpeed }, `Scene ${this.scene}`);
    });
    if (this.$("#dv_msens")) wireRange(this.pane, "dv_msens", (v) => (this.music.sensitivity = Number(v)));
    this.$("#dv_musicgo")?.addEventListener("click", () => {
      this.app.stopPreview();
      this.app.native({ command: "music", mode: this.music.mode, sensitivity: this.music.sensitivity }, "Music mode on");
    });
    const showColor = (c) => {
      this.app.stopPreview();
      this.app.native({ command: "color", value: c }, "Colour shown");
    };
    this.$$("#dv_sw [data-col]").forEach((b) => b.addEventListener("click", () => showColor(b.dataset.col)));
    this.$("#dv_col")?.addEventListener("change", (ev) => showColor(ev.target.value));
    this._mountPanel();
    this.$("#dv_screens").addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-blink]");
      if (!b) return;
      b.disabled = true;
      try {
        await this.app.ws({ type: "pixel_studio/devices/identify", address: b.dataset.blink });
        this.app.toast("Blinked");
      } catch {}
      b.disabled = false;
    });
    this._status();
  }
  _mountPanel() {
    this.$("#dv_power").addEventListener("change", (ev) => this.app.native({ command: "power", value: ev.target.checked }, ev.target.checked ? "Panel on" : "Panel off"));
    this.$("#dv_mirror").addEventListener("change", (ev) => this.app.native({ command: "mirror", value: ev.target.checked }, ev.target.checked ? "Pictures mirrored" : "Mirror off"));
    wireRange(this.pane, "dv_bri", (v, final) => final && this.app.native({ command: "brightness", value: v }), "%");
    wireControls(this.pane, (name, v) => {
      if (name === "dv_rot") this.app.native({ command: "orientation", value: Number(v) }, `Turned to ${v}°`);
      if (name === "dv_mmode") this.music.mode = Number(v);
    });
    if (!this.$("#dv_clock")) return;
    this.$("#dv_clock").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-cs]");
      if (!b) return;
      this.clock.style = Number(b.dataset.cs);
      this.$$("#dv_clock .fchip").forEach((x) => x.classList.toggle("on", x === b));
    });
    this.$("#dv_date").addEventListener("change", (ev) => (this.clock.show_date = ev.target.checked));
    this.$("#dv_24").addEventListener("change", (ev) => (this.clock.format_24 = ev.target.checked));
    this.$("#dv_clockgo").addEventListener("click", () => {
      this.app.stopPreview();
      this.app.native({ command: "clock", style: this.clock.style, show_date: this.clock.show_date, format_24: this.clock.format_24 }, "Panel clock on");
    });
    this.$$("[data-sc]").forEach((b) =>
      b.addEventListener("click", () => {
        const [k, d] = b.dataset.sc.split(":");
        this.score[k] = Math.max(0, Math.min(999, this.score[k] + Number(d)));
        this._sendScore();
      }),
    );
    this.$("#dv_screset").addEventListener("click", () => {
      this.score = { p1: 0, p2: 0 };
      this._sendScore();
    });
    this.$$("[data-tm]").forEach((b) =>
      b.addEventListener("click", () => {
        this.app.stopPreview();
        this.app.native({ command: "timer", action: b.dataset.tm }, `Stopwatch: ${b.dataset.tm}`);
      }),
    );
    this.$("#dv_slotshow").addEventListener("click", () => this._slotOp("show"));
    this.$("#dv_slotdel")?.addEventListener("click", () => this._slotOp("delete"));
    this._slotGrid();
    this._loadSlots();
  }
  show() {
    this.app.stopPreview();
    this._status();
  }
  _key() {
    return [...this.app.caps].sort().join(",") + "|" + this._angles().join(",");
  }
  _angles() {
    const a = this.app.snapshot?.orientations;
    return Array.isArray(a) && a.length ? a : [0, 90, 180, 270];
  }
  _orientation() {
    const o = Number(this.app.snapshot?.orientation);
    if (!isFinite(o)) return "0";
    return String(o > 3 ? o : o * 90);
  }
  _sendScore() {
    this.$("#dv_p1").textContent = this.score.p1;
    this.$("#dv_p2").textContent = this.score.p2;
    clearTimeout(this._scoreT);
    // Quick taps are merged into one update.
    this._scoreT = setTimeout(() => this.app.native({ command: "scoreboard", p1: this.score.p1, p2: this.score.p2 }), 250);
  }
  async _loadSlots() {
    if (!this.$("#dv_slots")) return;
    // Optional: a backend that remembers its uploads can list them (pixel_studio/slots).
    try {
      const r = await this.app.ws({ type: "pixel_studio/slots", panel: this.app.target }, { quiet: true });
      this.slots = Object.fromEntries((r.slots || []).map((s) => [Number(s.slot), s]));
    } catch {
      this.slots = null;
    }
    this._slotGrid();
  }
  _slotGrid() {
    const max = Number(this.app.info.max_slot) || 30;
    const box = this.$("#dv_slots");
    box.innerHTML = Array.from({ length: max }, (_, i) => i + 1)
      .map((n) => {
        const s = this.slots?.[n];
        return `<button class="tile ${n === this.slot ? "on" : ""}" data-slot="${n}" title="${esc(s?.name || `Slot ${n}`)}">
          ${s?.thumb ? `<canvas></canvas>` : ""}<div class="t" style="justify-content:center;font-size:${s?.thumb ? 12 : 16}px"><span>${n}</span></div></button>`;
      })
      .join("");
    box.querySelectorAll("[data-slot]").forEach((b) => {
      const s = this.slots?.[Number(b.dataset.slot)];
      const c = b.querySelector("canvas");
      if (c) thumb(c, s.thumb, s.w || this.app.size.w, s.h || this.app.size.h);
      b.addEventListener("click", () => {
        this.slot = Number(b.dataset.slot);
        box.querySelectorAll("[data-slot]").forEach((x) => x.classList.toggle("on", x === b));
        this._slotName();
      });
      b.addEventListener("dblclick", () => this._slotOp("show"));
    });
    this._slotName();
  }
  _slotName() {
    const s = this.slots?.[this.slot];
    this.$("#dv_slotname").textContent = `Slot ${this.slot}${s?.name ? `: ${s.name}` : this.slots && !s ? " (empty)" : ""}`;
  }
  async _slotOp(op) {
    const n = this.slot;
    if (op === "delete") {
      const ok = await dialog(this.app.shadowRoot, { heading: `Delete slot ${n}?`, body: "The GIF stored in this slot is removed from the panel.", ok: "Delete", danger: true });
      if (!ok) return;
    } else this.app.stopPreview();
    try {
      await this.app.ws({ type: "pixel_studio/slot", panel: this.app.target, op, slot: n });
      this.app.toast(op === "show" ? `Showing slot ${n}` : `Slot ${n} deleted`);
      if (op === "delete") this._loadSlots();
    } catch {}
  }
  _status() {
    const snap = this.app.snapshot;
    if (!snap || !this.$("#dv_link")) return;
    const link = snap.link || {};
    const st = snap.status || {};
    const pw = this.$("#dv_power");
    pw.checked = link.power !== false;
    pw.disabled = !link.available && link.available !== undefined;
    if (this.app.shadowRoot.activeElement !== this.$("#dv_bri") && snap.brightness !== undefined && snap.brightness !== null) setRange(this.pane, "dv_bri", snap.brightness, "%");
    if (this.$("#dv_rot")) setSeg(this.pane, "dv_rot", this._orientation());
    if (this.$("#dv_mirror")) this.$("#dv_mirror").checked = !!snap.mirror;
    const members = Array.isArray(link.members) ? link.members : null;
    const up = members ? members.filter((m) => m.connected && !m.catching_up).length : 0;
    const cells = [
      members
        ? [up === members.length ? "connected" : `${up} of ${members.length} screens`, "link"]
        : [link.connected ? "connected" : link.available === false ? "out of reach" : "not connected", "link"],
      [link.via || link.source || "-", "via"],
      [link.rssi ?? "-", members ? "weakest RSSI dBm" : "RSSI dBm"],
      members ? [members.length, "screens"] : [link.mtu ?? "-", "MTU"],
      [r1(st.fps), "frames / s"],
      [r1(st.last_upload_s, 2), "last upload s"],
      [st.frames_sent ?? "-", "frames sent"],
      [ago(st.updated), "updated"],
      [`${snap.width ?? "?"}×${snap.height ?? "?"}`, "LEDs"],
    ];
    this.$("#dv_link").innerHTML = cells.map(([v, l]) => `<div class="stat"><b title="${esc(v)}">${esc(v)}</b>${esc(l)}</div>`).join("");
    this._screens(members, link.arrangement);
    const err = link.error || st.error;
    const bar = this.$("#dv_err");
    bar.classList.toggle("hide", !err);
    bar.querySelector("span").textContent = err || "";
  }
  _screens(members, arrangement) {
    const box = this.$("#dv_screens");
    if (!box) return;
    box.classList.toggle("hide", !members);
    if (!members) return;
    const n = members.length;
    const where = (i) => {
      if (n === 2) return arrangement === "column" ? ["top", "bottom"][i] : ["left", "right"][i];
      return arrangement === "column" ? `${i + 1}. from the top` : `${i + 1}. from the left`;
    };
    const admin = this.app.isAdmin;
    const html = members
      .map((m, i) => {
        const state = m.catching_up ? (m.connected ? "catching up" : "reconnecting") : m.connected ? "connected" : m.available === false ? "out of reach" : "not connected";
        const cells = [
          [state, "link"],
          [m.via || m.source || "-", "via"],
          [r0(m.rssi), "RSSI dBm"],
          [r0(m.mtu), "MTU"],
          ["\u0000" + i, "pictures sent"],
          [m.pipeline > 1 ? "overlapped" : m.pipeline === 1 ? "one by one" : "-", "frames"],
        ];
        const short = String(m.address || "").replace(/:/g, "").slice(-4);
        return `<div class="scr"><div class="row" style="margin:14px 0 0;align-items:center">
            <b>Screen ${i + 1}</b><span class="lbl">${esc(where(i))} · ${esc(short)}</span><span style="flex:1"></span>
            ${admin ? `<button class="sec" data-blink="${esc(m.address)}" title="Flash only this screen"><ha-icon icon="mdi:flash-outline"></ha-icon>Blink</button>` : ""}</div>
          <div class="statgrid">${cells.map(([v, l]) => `<div class="stat"><b title="${esc(v)}">${esc(v)}</b>${esc(l)}</div>`).join("")}</div>
          ${m.error ? `<div class="errbar" style="margin-top:6px"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${esc(m.error)}</span></div>` : ""}</div>`;
      })
      .join("");
    const head = `<h3>Screens</h3><p class="hint" style="margin-top:0">Each screen has its own Bluetooth link. One that drops out reconnects by itself and catches up; the others keep playing.
      To change the order or put them side by side or stacked, open Pixel Studio in Settings, Devices &amp; services and choose Reconfigure on this entry.</p>`;
    const next = head + html;
    // Rebuild only when something but the counters changed, so the buttons are not replaced every frame.
    if (next !== this._screensHtml) {
      this._screensHtml = next;
      box.innerHTML = next.replace(/ title="\u0000\d+"/g, "").replace(/>\u0000(\d+)</g, (_, i) => `><span data-up="${i}"></span><`);
    }
    box.querySelectorAll("[data-up]").forEach((e) => (e.textContent = r0(members[Number(e.dataset.up)]?.uploads)));
  }
}
