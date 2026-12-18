// Pixel Studio: Draw tab. A w x h RGB pixel editor with frames for animations.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const {
  Tab, LedGrid, thumb, esc, colorHtml, setColor, segHtml, wireControls, setSeg, playbackHtml, toFrame, blankFrame, frameB64, touchFrame,
  hexToRgb, rgbToHex, colorHex,
} = ui;

const MAX_FRAMES = 120;
const TOOLS = [
  ["pen", "Pencil", "mdi:pencil"], ["line", "Line", "mdi:vector-line"], ["rect", "Box", "mdi:rectangle-outline"],
  ["fill", "Fill", "mdi:format-color-fill"], ["pick", "Pick", "mdi:eyedropper"], ["erase", "Eraser", "mdi:eraser"],
];
const KEYS = { b: "pen", p: "pen", l: "line", r: "rect", f: "fill", i: "pick", e: "erase" };

export class DrawTab extends Tab {
  static id = "draw";
  static label = "Draw";
  static icon = "mdi:draw";
  constructor(app) {
    super(app);
    const { w, h } = app.size;
    this.w = w;
    this.h = h;
    this.frames = [blankFrame(w, h)];
    this.ms = [500];
    this.cur = 0;
    this.color = "red";
    this.rgb = [255, 0, 0];
    this.recent = (app.prefs.recentColors || []).filter((c) => /^#[0-9a-f]{6}$/i.test(c)).slice(0, 12);
    this.tool = "pen";
    this.filled = false;
    this.mirror = false;
    this.onion = false;
    this.playback = "stream";
    this.undo = [];
    this.redo = [];
    this.editing = null; // {id, name} of a library item being edited
    app.on((what) => {
      if (what !== "size" || !this._mounted) return;
      // A fresh, empty drawing follows the panel's size.
      const { w: pw, h: ph } = this.app.size;
      if ((pw !== this.w || ph !== this.h) && this._isEmpty()) this._resize(pw, ph);
    });
  }
  html() {
    return `<div class="editor" id="dr_editor">
      <div>
        <canvas class="grid" id="dr_canvas"></canvas>
        <div class="row" style="justify-content:space-between;margin-top:8px">
          <span class="hint" id="dr_pos">&nbsp;</span>
          <span><button class="iconbtn small" id="dr_undo" title="Undo (Ctrl+Z)"><ha-icon icon="mdi:undo"></ha-icon></button>
          <button class="iconbtn small" id="dr_redo" title="Redo (Ctrl+Y)"><ha-icon icon="mdi:redo"></ha-icon></button></span>
        </div>
        <div class="hint" id="dr_editing"></div>
      </div>
      <div>
        <div class="row" style="margin-top:0;gap:6px" id="dr_tools">${TOOLS.map(
          ([v, l, icon]) => `<button class="iconbtn ${v === this.tool ? "on" : ""}" data-tool="${v}" title="${esc(l)}"><ha-icon icon="${icon}"></ha-icon></button>`,
        ).join("")}
          <span style="width:8px"></span>
          <button class="iconbtn" id="dr_mirror" title="Mirror drawing left and right"><ha-icon icon="mdi:mirror-rectangle"></ha-icon></button>
          <label class="lbl" id="dr_filledrow"><input type="checkbox" id="dr_filled"> Filled box</label>
        </div>
        <div class="row">${colorHtml("dr_color", this.color)}</div>
        <div class="row" id="dr_recentrow"><span class="lbl">Recent</span><div class="chips" id="dr_recent"></div></div>
        <div class="row" style="gap:6px">
          <button class="iconbtn small" data-op="left" title="Move left"><ha-icon icon="mdi:arrow-left"></ha-icon></button>
          <button class="iconbtn small" data-op="right" title="Move right"><ha-icon icon="mdi:arrow-right"></ha-icon></button>
          <button class="iconbtn small" data-op="up" title="Move up"><ha-icon icon="mdi:arrow-up"></ha-icon></button>
          <button class="iconbtn small" data-op="down" title="Move down"><ha-icon icon="mdi:arrow-down"></ha-icon></button>
          <button class="iconbtn small" data-op="fliph" title="Flip left and right"><ha-icon icon="mdi:flip-horizontal"></ha-icon></button>
          <button class="iconbtn small" data-op="flipv" title="Flip up and down"><ha-icon icon="mdi:flip-vertical"></ha-icon></button>
          <button class="iconbtn small" data-op="rot" title="Rotate 90°"><ha-icon icon="mdi:rotate-right"></ha-icon></button>
          <button class="iconbtn small" data-op="clear" title="Clear"><ha-icon icon="mdi:delete-sweep-outline"></ha-icon></button>
          <button class="iconbtn small" data-op="grab" title="Copy what the panel shows"><ha-icon icon="mdi:monitor-arrow-down"></ha-icon></button>
        </div>
        <h3>Frames <span class="hint" id="dr_size" style="font-weight:400"></span></h3>
        <div class="strip" id="dr_strip"></div>
        <div class="row">
          <button class="sec" id="dr_add"><ha-icon icon="mdi:plus"></ha-icon>New</button>
          <button class="sec" id="dr_dup"><ha-icon icon="mdi:content-duplicate"></ha-icon>Copy</button>
          <button class="iconbtn small" id="dr_ml" title="Move frame earlier"><ha-icon icon="mdi:chevron-left"></ha-icon></button>
          <button class="iconbtn small" id="dr_mr" title="Move frame later"><ha-icon icon="mdi:chevron-right"></ha-icon></button>
          <button class="iconbtn small" id="dr_del" title="Delete frame"><ha-icon icon="mdi:delete-outline"></ha-icon></button>
        </div>
        <div id="dr_animrow">
          <div class="row"><span class="lbl">All frames</span><input type="number" id="dr_allms" min="20" max="60000" step="50" value="500"><span class="lbl">ms</span>
            <button class="sec" id="dr_setall">Set</button>
            <label><input type="checkbox" id="dr_onion"> Onion skin</label>
            <button class="sec" id="dr_play"><ha-icon icon="mdi:play-circle-outline"></ha-icon>Preview</button></div>
          ${playbackHtml("dr_playback", this.playback)}
          ${this.app.isAdmin && this.app.caps.has("slots") ? `<div class="row"><button class="sec" id="dr_slot"><ha-icon icon="mdi:sd"></ha-icon>Store in a GIF slot</button></div>` : ""}
        </div>
        <div class="row"><label><input type="checkbox" id="dr_live"> Live: send to the panel after every stroke</label></div>
        <p class="hint">Keys: <kbd>B</kbd> pencil, <kbd>L</kbd> line, <kbd>R</kbd> box, <kbd>F</kbd> fill, <kbd>I</kbd> pick, <kbd>E</kbd> eraser, <kbd>Ctrl</kbd>+<kbd>Z</kbd> undo.
          Right-click picks a colour, Shift-click erases.</p>
      </div></div>`;
  }
  mount() {
    this.grid = new LedGrid(this.$("#dr_canvas"), {
      editable: true,
      w: this.w,
      h: this.h,
      onPaint: (x, y, start, ev) => this._paint(x, y, start, ev),
      onStrokeEnd: () => this._strokeEnd(),
      onHover: (p) => {
        this.$("#dr_pos").textContent = p ? `x ${p[0] + 1} · y ${p[1] + 1}` : " ";
        this.grid.cursor = p;
        this.grid.draw();
      },
    });
    this.$("#dr_canvas").addEventListener("contextmenu", (ev) => {
      ev.preventDefault();
      const p = this.grid._cellAt(ev);
      if (p) this._pickAt(p[0], p[1]);
    });
    this.$("#dr_tools").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-tool]");
      if (b) this._setTool(b.dataset.tool);
    });
    this.$("#dr_mirror").addEventListener("click", () => {
      this.mirror = !this.mirror;
      this.$("#dr_mirror").classList.toggle("on", this.mirror);
      this._draw();
    });
    this.$("#dr_filled").addEventListener("change", (ev) => (this.filled = ev.target.checked));
    wireControls(this.pane, (name, v) => {
      if (name === "dr_color") this._setColor(v, false);
      if (name === "dr_playback") {
        this.playback = v;
        this.changed();
      }
    });
    this.$("#dr_recent").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-rc]");
      if (b) this._setColor(b.dataset.rc);
    });
    this.$$("[data-op]").forEach((b) => b.addEventListener("click", () => this._op(b.dataset.op)));
    this.$("#dr_add").addEventListener("click", () => this._addFrame(blankFrame(this.w, this.h)));
    this.$("#dr_dup").addEventListener("click", () => this._addFrame(ui.cloneFrame(this.frame)));
    this.$("#dr_del").addEventListener("click", () => this._delFrame());
    this.$("#dr_ml").addEventListener("click", () => this._moveFrame(-1));
    this.$("#dr_mr").addEventListener("click", () => this._moveFrame(1));
    this.$("#dr_setall").addEventListener("click", () => {
      const v = Math.max(20, Number(this.$("#dr_allms").value) || 500);
      this._snapshotUndo();
      this.ms = this.frames.map(() => v);
      this._strip();
      this.changed();
    });
    this.$("#dr_onion").addEventListener("change", (ev) => {
      this.onion = ev.target.checked;
      this._draw();
    });
    this.$("#dr_play").addEventListener("click", () =>
      this.app.previewFrames(this.frames, this.ms, { label: "Animation", streamed: this.playback !== "native", w: this.w, h: this.h }),
    );
    this.$("#dr_slot")?.addEventListener("click", () => this.app.storeInSlot(this.action()));
    this.$("#dr_undo").addEventListener("click", () => this._undo());
    this.$("#dr_redo").addEventListener("click", () => this._redo());
    this.pane.tabIndex = -1;
    this.pane.addEventListener("keydown", (ev) => {
      const tag = ev.target.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const k = ev.key.toLowerCase();
      if (ev.ctrlKey || ev.metaKey) {
        if (k === "z") {
          ev.preventDefault();
          ev.shiftKey ? this._redo() : this._undo();
        } else if (k === "y") {
          ev.preventDefault();
          this._redo();
        }
      } else if (!ev.altKey && KEYS[k]) this._setTool(KEYS[k]);
    });
    this._setColor(this.color, false);
    this._recent();
    const { w: pw, h: ph } = this.app.size;
    if ((pw !== this.w || ph !== this.h) && this._isEmpty()) {
      this.w = pw;
      this.h = ph;
      this.frames = [blankFrame(pw, ph)];
    }
    this._layout();
    this._strip();
    this._draw();
  }
  get frame() {
    return this.frames[this.cur];
  }
  _isEmpty() {
    return !this.editing && this.frames.length === 1 && !this.undo.length && this.frame.rgb.every((v) => v === 0);
  }
  _layout() {
    this.$("#dr_editor").classList.toggle("wide", this.w / this.h >= 2);
    this.$("#dr_size").textContent = `${this.w}×${this.h}`;
    this.$('[data-op="rot"]').disabled = this.w !== this.h;
    this.$("#dr_filledrow").classList.toggle("hide", this.tool !== "rect");
  }
  _resize(w, h) {
    this.w = w;
    this.h = h;
    this.frames = [blankFrame(w, h)];
    this.ms = [500];
    this.cur = 0;
    this.undo = [];
    this.redo = [];
    this._layout();
    this._strip();
    this._draw();
  }
  show(payload) {
    if (payload?.frames?.length) {
      this._snapshotUndo();
      const pw = Number(payload.w) || this.app.size.w;
      const ph = Number(payload.h) || this.app.size.h;
      const frames = payload.frames.slice(0, MAX_FRAMES).map((f) => ui.cloneFrame(toFrame(f, pw, ph)));
      this.w = frames[0].w;
      this.h = frames[0].h;
      this.frames = frames.filter((f) => f.w === this.w && f.h === this.h);
      const d = payload.durations;
      this.ms = this.frames.map((_, i) => Math.max(20, Math.round(Number(Array.isArray(d) ? d[i] : d) || 500)));
      this.cur = 0;
      this.playback = payload.playback === "native" ? "native" : "stream";
      setSeg(this.pane, "dr_playback", this.playback);
      this.editing = payload.itemId ? { id: payload.itemId, name: payload.name } : null;
      this.$("#dr_editing").innerHTML = this.editing
        ? `Editing library item <b>${esc(this.editing.name)}</b>. Save updates it.`
        : payload.name ? `Copied from ${esc(payload.name)}.` : "";
      this._layout();
      this._strip();
      this.app.toast(`Loaded ${payload.name || "picture"} into Draw`);
    }
    this.app.stopPreview();
    requestAnimationFrame(() => this._draw());
    this.changed();
  }
  _draw() {
    this.grid.ghost = this.onion && this.cur > 0 ? this.frames[this.cur - 1] : null;
    this.grid.guide = this.mirror ? this.w / 2 : null;
    this.grid.set(this.frame);
    const c = this.$(`#dr_strip canvas[data-i="${this.cur}"]`);
    if (c) thumb(c, this.frame);
  }
  _setTool(t) {
    this.tool = t;
    this.$$("#dr_tools [data-tool]").forEach((b) => b.classList.toggle("on", b.dataset.tool === t));
    this.$("#dr_filledrow").classList.toggle("hide", t !== "rect");
  }
  /** v: a colour name or #rrggbb. */
  _setColor(v, mark = true) {
    this.color = v;
    this.rgb = hexToRgb(colorHex(v));
    if (mark) setColor(this.pane, "dr_color", v);
    if (this.tool === "erase" || this.tool === "pick") this._setTool("pen");
  }
  _remember() {
    const hex = rgbToHex(...this.rgb);
    if (hex === "#000000") return;
    this.recent = [hex, ...this.recent.filter((c) => c !== hex)].slice(0, 12);
    this.app.savePrefs({ recentColors: this.recent });
    this._recent();
  }
  _recent() {
    this.$("#dr_recentrow").classList.toggle("hide", !this.recent.length);
    this.$("#dr_recent").innerHTML = this.recent
      .map((c) => `<button class="chip" data-rc="${esc(c)}" style="background:${esc(c)}" title="${esc(c)}"></button>`)
      .join("");
  }
  _pickAt(x, y) {
    const f = this.frame.rgb;
    const i = (y * this.w + x) * 3;
    const hex = rgbToHex(f[i], f[i + 1], f[i + 2]);
    if (hex === "#000000") return this._setTool("erase");
    this._setColor(hex);
    this._remember();
  }
  _snapshotUndo() {
    this.undo.push({ frames: this.frames.map((f) => f.rgb.slice()), ms: this.ms.slice(), cur: this.cur, w: this.w, h: this.h });
    if (this.undo.length > 60) this.undo.shift();
    this.redo = [];
  }
  _restore(s) {
    this.w = s.w;
    this.h = s.h;
    this.frames = s.frames.map((rgb) => ({ w: s.w, h: s.h, rgb }));
    this.ms = s.ms;
    this.cur = Math.min(s.cur, this.frames.length - 1);
    this._layout();
    this._strip();
    this._draw();
    this.changed();
  }
  _undo() {
    const s = this.undo.pop();
    if (!s) return;
    this.redo.push({ frames: this.frames.map((f) => f.rgb.slice()), ms: this.ms.slice(), cur: this.cur, w: this.w, h: this.h });
    this._restore(s);
  }
  _redo() {
    const s = this.redo.pop();
    if (!s) return;
    this.undo.push({ frames: this.frames.map((f) => f.rgb.slice()), ms: this.ms.slice(), cur: this.cur, w: this.w, h: this.h });
    this._restore(s);
  }
  _put(rgb, x, y, c) {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return;
    const xs = this.mirror ? [x, this.w - 1 - x] : [x];
    for (const xx of xs) {
      const i = (y * this.w + xx) * 3;
      rgb[i] = c[0];
      rgb[i + 1] = c[1];
      rgb[i + 2] = c[2];
    }
  }
  _paint(x, y, start, ev) {
    const f = this.frame;
    const erase = this.tool === "erase" || (ev?.shiftKey && this.tool === "pen");
    const color = erase ? [0, 0, 0] : this.rgb;
    if (this.tool === "pick") {
      if (start) this._pickAt(x, y);
      return;
    }
    if (start) {
      this._snapshotUndo();
      this._base = f.rgb.slice();
      this._start = [x, y];
      this._stroked = true;
    }
    if (this.tool === "fill") {
      if (!start) return;
      this._fill(f.rgb, x, y, color);
      if (this.mirror) this._fill(f.rgb, this.w - 1 - x, y, color);
    } else if (this.tool === "line" || this.tool === "rect") {
      f.rgb.set(this._base);
      const [x0, y0] = this._start;
      if (this.tool === "line") {
        const n = Math.max(Math.abs(x - x0), Math.abs(y - y0), 1);
        for (let k = 0; k <= n; k++) this._put(f.rgb, Math.round(x0 + ((x - x0) * k) / n), Math.round(y0 + ((y - y0) * k) / n), color);
      } else {
        const [ax, bx] = [Math.min(x0, x), Math.max(x0, x)];
        const [ay, by] = [Math.min(y0, y), Math.max(y0, y)];
        for (let yy = ay; yy <= by; yy++)
          for (let xx = ax; xx <= bx; xx++) if (this.filled || yy === ay || yy === by || xx === ax || xx === bx) this._put(f.rgb, xx, yy, color);
      }
    } else this._put(f.rgb, x, y, color);
    touchFrame(f);
    this._draw();
  }
  _fill(rgb, x, y, c) {
    const w = this.w;
    const h = this.h;
    const at = (xx, yy) => (yy * w + xx) * 3;
    const i0 = at(x, y);
    const t = [rgb[i0], rgb[i0 + 1], rgb[i0 + 2]];
    if (t[0] === c[0] && t[1] === c[1] && t[2] === c[2]) return;
    const stack = [[x, y]];
    while (stack.length) {
      const [cx, cy] = stack.pop();
      if (cx < 0 || cy < 0 || cx >= w || cy >= h) continue;
      const j = at(cx, cy);
      if (rgb[j] !== t[0] || rgb[j + 1] !== t[1] || rgb[j + 2] !== t[2]) continue;
      rgb[j] = c[0];
      rgb[j + 1] = c[1];
      rgb[j + 2] = c[2];
      stack.push([cx + 1, cy], [cx - 1, cy], [cx, cy + 1], [cx, cy - 1]);
    }
  }
  _strokeEnd() {
    if (!this._stroked) return;
    this._stroked = false;
    if (this.tool !== "erase") this._remember();
    this._draw();
    this.changed();
    if (this.$("#dr_live").checked) this._liveSend();
  }
  _op(op) {
    const { w, h } = this;
    if (op === "grab") {
      const snap = this.app.snapshot;
      if (!snap?.frame) return this.app.toast("Nothing to copy yet", true);
      const { w: pw, h: ph } = this.app.size;
      const src = toFrame(snap.frame, pw, ph);
      if (src.w !== w || src.h !== h) {
        if (this.frames.length > 1) return this.app.toast(`The panel is ${src.w}×${src.h}, this drawing is ${w}×${h}`, true);
        this._snapshotUndo();
        this.w = src.w;
        this.h = src.h;
        this.frames = [ui.cloneFrame(src)];
        this._layout();
        this._strip();
      } else {
        this._snapshotUndo();
        this.frame.rgb.set(src.rgb);
        touchFrame(this.frame);
      }
    } else {
      if (op === "rot" && w !== h) return;
      this._snapshotUndo();
      const src = this.frame.rgb.slice();
      const at = (x, y) => (((y + h) % h) * w + ((x + w) % w)) * 3;
      const map = {
        left: (x, y) => at(x + 1, y),
        right: (x, y) => at(x - 1, y),
        up: (x, y) => at(x, y + 1),
        down: (x, y) => at(x, y - 1),
        fliph: (x, y) => at(w - 1 - x, y),
        flipv: (x, y) => at(x, h - 1 - y),
        rot: (x, y) => at(y, h - 1 - x),
        clear: () => -1,
      }[op];
      const out = this.frame.rgb;
      for (let y = 0; y < h; y++)
        for (let x = 0; x < w; x++) {
          const j = map(x, y);
          const i = (y * w + x) * 3;
          out[i] = j < 0 ? 0 : src[j];
          out[i + 1] = j < 0 ? 0 : src[j + 1];
          out[i + 2] = j < 0 ? 0 : src[j + 2];
        }
      touchFrame(this.frame);
    }
    this._draw();
    this.changed();
    if (this.$("#dr_live").checked) this._liveSend();
  }
  _addFrame(f) {
    if (this.frames.length >= MAX_FRAMES) return this.app.toast(`At most ${MAX_FRAMES} frames`, true);
    this._snapshotUndo();
    this.frames.splice(this.cur + 1, 0, f);
    this.ms.splice(this.cur + 1, 0, this.ms[this.cur] || 500);
    this.cur += 1;
    this._strip();
    this._draw();
    this.changed();
  }
  _delFrame() {
    this._snapshotUndo();
    if (this.frames.length === 1) {
      this.frames = [blankFrame(this.w, this.h)];
      this.ms = [500];
    } else {
      this.frames.splice(this.cur, 1);
      this.ms.splice(this.cur, 1);
      this.cur = Math.min(this.cur, this.frames.length - 1);
    }
    this._strip();
    this._draw();
    this.changed();
  }
  _moveFrame(d) {
    const j = this.cur + d;
    if (j < 0 || j >= this.frames.length) return;
    this._snapshotUndo();
    [this.frames[this.cur], this.frames[j]] = [this.frames[j], this.frames[this.cur]];
    [this.ms[this.cur], this.ms[j]] = [this.ms[j], this.ms[this.cur]];
    this.cur = j;
    this._strip();
    this._draw();
  }
  _strip() {
    const s = this.$("#dr_strip");
    const anim = this.frames.length > 1;
    s.innerHTML = this.frames
      .map((_, i) => `<div class="tile ${i === this.cur ? "on" : ""}" data-i="${i}">
        <canvas data-i="${i}"></canvas>${anim ? `<input type="number" data-ms="${i}" min="20" max="60000" step="50" value="${this.ms[i]}" title="Frame ${i + 1}: ms">` : `<div class="d" style="text-align:center">1</div>`}</div>`)
      .join("");
    s.querySelectorAll("canvas").forEach((c) => thumb(c, this.frames[Number(c.dataset.i)]));
    s.querySelectorAll(".tile").forEach((t) =>
      t.addEventListener("click", (ev) => {
        if (ev.target.tagName === "INPUT") return;
        this.cur = Number(t.dataset.i);
        s.querySelectorAll(".tile").forEach((x) => x.classList.toggle("on", x === t));
        this.app.stopPreview();
        this._draw();
      }),
    );
    s.querySelectorAll("[data-ms]").forEach((inp) =>
      inp.addEventListener("change", () => {
        this.ms[Number(inp.dataset.ms)] = Math.max(20, Math.min(60000, Number(inp.value) || 500));
        inp.value = this.ms[Number(inp.dataset.ms)];
        this.changed();
      }),
    );
    this.$("#dr_animrow").classList.toggle("hide", !anim);
    this.$(`#dr_strip .tile[data-i="${this.cur}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  async _liveSend() {
    if (this._busy) {
      this._dirty = true;
      return;
    }
    this._busy = true;
    try {
      await this.app.ws({ type: "pixel_studio/play_action", panel: this.app.target, action: { type: "picture", frame: frameB64(this.frame), w: this.w, h: this.h } });
    } catch {}
    this._busy = false;
    if (this._dirty) {
      this._dirty = false;
      this._liveSend();
    }
  }
  action() {
    if (this.frames.length === 1) return { type: "picture", frame: frameB64(this.frame), w: this.w, h: this.h };
    return {
      type: "animation",
      frames: this.frames.map(frameB64),
      durations: this.ms.slice(),
      loops: 0,
      w: this.w,
      h: this.h,
      playback: this.playback,
    };
  }
  describe() {
    return this.frames.length > 1 ? `Drawing · ${this.frames.length} frames${this.playback === "native" ? " · smooth GIF" : ""}` : "Drawing";
  }
  suggestName() {
    return this.editing?.name || "My drawing";
  }
  editingId() {
    return this.editing?.id || null;
  }
}
