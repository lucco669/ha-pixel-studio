// Pixel Studio: shared bits. RGB frames, LED canvases, colour inputs, small UI helpers and styles.

// ------------------------------------------------------------------ frames
// A frame on the page is {w, h, rgb: Uint8Array(w*h*3)}. On the wire it is base64 RGB plus w and h.

export function b64ToBytes(b64) {
  const bin = atob(b64 || "");
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
export function bytesToB64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
export const blankFrame = (w, h) => ({ w, h, rgb: new Uint8Array(w * h * 3) });
export const cloneFrame = (f) => ({ w: f.w, h: f.h, rgb: f.rgb.slice() });

/** Anything frame-like (frame object, base64 string, null) to a frame object. */
export function toFrame(x, w = 32, h = 32) {
  if (!x) return blankFrame(w, h);
  if (typeof x === "object" && x.rgb) return x;
  let rgb;
  try {
    rgb = b64ToBytes(String(x));
  } catch {
    return blankFrame(w, h);
  }
  if (rgb.length === w * h * 3) return { w, h, rgb };
  // Wrong size given: a square frame is the usual case (gallery thumbs are 32x32).
  const n = Math.round(Math.sqrt(rgb.length / 3));
  if (n * n * 3 === rgb.length) return { w: n, h: n, rgb };
  const out = blankFrame(w, h);
  out.rgb.set(rgb.subarray(0, out.rgb.length));
  return out;
}
export const frameB64 = (f) => bytesToB64(f.rgb);

/** A w x h canvas holding the frame's pixels (cached on the frame), for scaled drawing. */
function pixelCanvas(f) {
  if (f._c && f._cv === f._ver) return f._c;
  const c = f._c || document.createElement("canvas");
  c.width = f.w;
  c.height = f.h;
  const ctx = c.getContext("2d");
  const img = ctx.createImageData(f.w, f.h);
  const d = img.data;
  const s = f.rgb;
  for (let i = 0, j = 0; i < s.length; i += 3, j += 4) {
    d[j] = s[i];
    d[j + 1] = s[i + 1];
    d[j + 2] = s[i + 2];
    d[j + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  f._c = c;
  f._cv = f._ver;
  return c;
}
/** Call after changing a frame's pixels in place. */
export const touchFrame = (f) => {
  f._ver = (f._ver || 0) + 1;
  return f;
};

// ------------------------------------------------------------------ colours
let COLORS = {}; // name -> "#rrggbb", from info.colors
let PALETTES = {}; // name -> ["#rrggbb", ...]
export function setColors(colors, palettes) {
  if (Array.isArray(colors)) colors = Object.fromEntries(colors.map((c) => [c, null]));
  COLORS = colors || {};
  PALETTES = palettes || {};
}
export const colorNames = () => Object.keys(COLORS);
export const paletteNames = () => Object.keys(PALETTES);
export const RAINBOW_CSS = "conic-gradient(red, yellow, lime, cyan, blue, magenta, red)";
const HEX = /^#[0-9a-f]{6}$/i;
const stopCss = (s) => (Array.isArray(s) ? `rgb(${s.join(",")})` : String(s));
export function colorCss(v) {
  if (v === "rainbow") return RAINBOW_CSS;
  if (HEX.test(v || "")) return v;
  const c = COLORS[v];
  if (Array.isArray(c)) return stopCss(c);
  return c || "#888";
}
export function paletteCss(name) {
  const stops = PALETTES[name];
  return stops?.length ? `linear-gradient(90deg,${stops.map(stopCss).join(",")})` : RAINBOW_CSS;
}
export function hexToRgb(hex) {
  const m = HEX.exec(hex || "") ? hex : "#ffffff";
  return [parseInt(m.slice(1, 3), 16), parseInt(m.slice(3, 5), 16), parseInt(m.slice(5, 7), 16)];
}
export const rgbToHex = (r, g, b) => "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("");
/** Any colour value as #rrggbb (rainbow and unknown names give white). */
export function colorHex(v) {
  if (HEX.test(v || "")) return v.toLowerCase();
  const c = COLORS[v];
  if (Array.isArray(c)) return rgbToHex(...c);
  if (HEX.test(c || "")) return c.toLowerCase();
  return "#ffffff";
}
const DARK = ["off", "black", "none"];

/**
 * A colour input: swatches of the named colours plus a native picker for any colour.
 * Value: a colour name, "#rrggbb" or "rainbow". Options: rainbow (offer it), bg (offer black first),
 * names (limit the swatches).
 */
export function colorHtml(name, value, { rainbow = false, bg = false, names = null } = {}) {
  let list = names ? names.filter((n) => n in COLORS || n === "rainbow") : colorNames().filter((n) => !DARK.includes(n));
  list = list.filter((n) => n !== "rainbow");
  if (bg) list = ["black", ...list.filter((n) => !DARK.includes(n))].filter((n) => n in COLORS);
  const v = String(value ?? "");
  const custom = HEX.test(v) && !list.some((n) => colorHex(n) === v.toLowerCase() && n === v);
  const chip = (c) => {
    const cls = c === "rainbow" ? "chip rainbow" : DARK.includes(c) ? "chip offc" : "chip";
    const style = c === "rainbow" || DARK.includes(c) ? "" : `style="background:${esc(colorCss(c))}"`;
    const label = c === "rainbow" ? "Rainbow" : title(c);
    return `<button class="${cls}${v === c ? " on" : ""}" data-c="${esc(c)}" ${style} title="${esc(label)}" aria-label="${esc(label)}"></button>`;
  };
  return `<div class="chips" data-colors="${esc(name)}">${rainbow ? chip("rainbow") : ""}${list.map(chip).join("")}
    <label class="chip pick${custom ? " on" : ""}" title="Any colour" style="background:${esc(custom ? v : "var(--secondary-background-color)")}">
      <input type="color" value="${esc(colorHex(v === "rainbow" ? "white" : v))}" aria-label="Any colour"><ha-icon icon="mdi:eyedropper-variant"></ha-icon></label></div>`;
}
/** Mark the value in a colour input (after a load). */
export function setColor(root, name, value) {
  const box = root.querySelector(`[data-colors="${name}"]`);
  if (!box) return;
  let hit = false;
  box.querySelectorAll("[data-c]").forEach((c) => {
    const on = c.dataset.c === value;
    hit = hit || on;
    c.classList.toggle("on", on);
  });
  const pick = box.querySelector(".pick");
  const custom = !hit && HEX.test(value || "");
  pick.classList.toggle("on", custom);
  pick.style.background = custom ? value : "var(--secondary-background-color)";
  if (custom) pick.querySelector("input").value = value;
}

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const title = (s) => String(s ?? "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

// ------------------------------------------------------------------ LED canvas
const UNLIT = "#16181e";
const GAP = "#07080b";
const masks = new Map();
/** Dark overlay with a round hole per LED, integer cell size, cached per size. */
function ledMask(cell, w, h) {
  const key = `${cell}:${w}x${h}`;
  let m = masks.get(key);
  if (m) return m;
  if (masks.size > 24) masks.delete(masks.keys().next().value);
  const one = document.createElement("canvas");
  one.width = one.height = cell;
  const o = one.getContext("2d");
  o.fillStyle = GAP;
  o.fillRect(0, 0, cell, cell);
  o.globalCompositeOperation = "destination-out";
  o.beginPath();
  if (cell >= 5) o.arc(cell / 2, cell / 2, cell * 0.4, 0, Math.PI * 2);
  else o.rect(0, 0, cell - 1, cell - 1);
  o.fill();
  m = document.createElement("canvas");
  m.width = cell * w;
  m.height = cell * h;
  const ctx = m.getContext("2d");
  ctx.fillStyle = ctx.createPattern(one, "repeat");
  ctx.fillRect(0, 0, m.width, m.height);
  masks.set(key, m);
  return m;
}
let GLOW = null;
const glowOk = (ctx) => (GLOW ??= typeof ctx.filter === "string");
const miniRO = typeof ResizeObserver !== "undefined" ? new ResizeObserver((es) => es.forEach((e) => e.target._grid?.draw())) : null;

/** A w x h LED canvas: round dots on a dark background. mini = no glow, for thumbnails. */
export class LedGrid {
  constructor(canvas, { w = 32, h = 32, editable = false, mini = false, onPaint = null, onStrokeEnd = null, onHover = null } = {}) {
    this.canvas = canvas;
    canvas._grid = this;
    this.mini = mini;
    this.onPaint = onPaint;
    this.onStrokeEnd = onStrokeEnd;
    this.onHover = onHover;
    this.ghost = null; // onion skin: another frame, drawn faintly
    this.cursor = null; // [x, y] cells to outline
    this.guide = null; // x of a vertical guide line (mirror drawing)
    this.ctx = canvas.getContext("2d");
    this.frame = blankFrame(w, h);
    this._aspect();
    if (editable) this._bindPointer();
    if (mini) miniRO?.observe(canvas);
    else new ResizeObserver(() => this.draw()).observe(canvas);
  }
  get w() {
    return this.frame.w;
  }
  get h() {
    return this.frame.h;
  }
  _aspect() {
    const a = `${this.frame.w} / ${this.frame.h}`;
    if (this.canvas.style.aspectRatio !== a) this.canvas.style.aspectRatio = a;
  }
  /** Show a frame: a frame object or base64 (w, h tell its size). */
  set(frame, w = this.w, h = this.h) {
    this.frame = toFrame(frame, w, h);
    this._aspect();
    this.draw();
  }
  draw() {
    const c = this.canvas;
    const f = this.frame;
    const css = c.clientWidth || (this.mini ? 96 : 320);
    const dpr = window.devicePixelRatio || 1;
    const cell = Math.max(1, Math.ceil((css * dpr) / f.w));
    const W = cell * f.w;
    const H = cell * f.h;
    if (c.width !== W || c.height !== H) {
      c.width = W;
      c.height = H;
    }
    const ctx = this.ctx;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = UNLIT;
    ctx.fillRect(0, 0, W, H);
    if (this.ghost && this.ghost.w === f.w && this.ghost.h === f.h) {
      ctx.globalAlpha = 0.3;
      ctx.drawImage(pixelCanvas(this.ghost), 0, 0, W, H);
      ctx.globalAlpha = 1;
    }
    ctx.globalCompositeOperation = "lighter";
    ctx.drawImage(pixelCanvas(f), 0, 0, W, H);
    ctx.globalCompositeOperation = "source-over";
    if (cell >= 3) ctx.drawImage(ledMask(cell, f.w, f.h), 0, 0);
    if (!this.mini && !this.onPaint && cell >= 6 && glowOk(ctx)) {
      // Soft light between the dots, like the real panel through a diffuser.
      ctx.globalCompositeOperation = "lighter";
      ctx.globalAlpha = 0.4;
      ctx.filter = `blur(${Math.round(cell * 0.45)}px)`;
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(pixelCanvas(f), 0, 0, W, H);
      ctx.filter = "none";
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = "source-over";
    }
    if (this.guide !== null) {
      ctx.fillStyle = "rgba(3,169,244,.55)";
      ctx.fillRect(Math.round(this.guide * cell) - 1, 0, 2, H);
    }
    if (this.cursor) {
      const [x, y] = this.cursor;
      ctx.strokeStyle = "rgba(255,255,255,.7)";
      ctx.lineWidth = Math.max(1, dpr);
      ctx.strokeRect(x * cell + 0.5, y * cell + 0.5, cell - 1, cell - 1);
    }
  }
  _cellAt(ev) {
    const rect = this.canvas.getBoundingClientRect();
    const x = Math.floor(((ev.clientX - rect.left) / rect.width) * this.w);
    const y = Math.floor(((ev.clientY - rect.top) / rect.height) * this.h);
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return null;
    return [x, y];
  }
  _bindPointer() {
    let down = false;
    let last = null;
    this.canvas.style.touchAction = "none";
    this.canvas.style.cursor = "crosshair";
    this.canvas.addEventListener("pointerdown", (ev) => {
      if (ev.button === 2) return;
      down = true;
      this.canvas.setPointerCapture(ev.pointerId);
      const p = this._cellAt(ev);
      if (p) {
        last = p;
        this.onPaint?.(p[0], p[1], true, ev);
      }
    });
    this.canvas.addEventListener("pointermove", (ev) => {
      const p = this._cellAt(ev);
      if (this.onHover) this.onHover(p, down);
      if (!down || !p) return;
      if (last && (last[0] !== p[0] || last[1] !== p[1])) {
        const steps = Math.max(Math.abs(p[0] - last[0]), Math.abs(p[1] - last[1]));
        for (let i = 1; i <= steps; i++) {
          const x = Math.round(last[0] + ((p[0] - last[0]) * i) / steps);
          const y = Math.round(last[1] + ((p[1] - last[1]) * i) / steps);
          this.onPaint?.(x, y, false, ev);
        }
      }
      last = p;
    });
    this.canvas.addEventListener("pointerleave", () => this.onHover?.(null, down));
    const end = (ev) => {
      if (!down) return;
      down = false;
      const p = ev && this._cellAt(ev);
      last = null;
      this.onStrokeEnd?.(p);
    };
    this.canvas.addEventListener("pointerup", end);
    this.canvas.addEventListener("pointercancel", () => end(null));
  }
}

/** Draw one frame into a small canvas (thumbnails). */
export function thumb(canvas, frame, w = 32, h = 32) {
  const g = canvas._grid || new LedGrid(canvas, { mini: true, w, h });
  g.set(frame, w, h);
  return g;
}

// ------------------------------------------------------------------ animation
// One requestAnimationFrame loop for every running animation (stage and tiles).
const running = new Set();
let rafId = 0;
function tick(now) {
  rafId = 0;
  for (const a of running) a(now);
  if (running.size) rafId = requestAnimationFrame(tick);
}

/**
 * Play frames on a grid, time-based like the engine: frames have durations (ms, or one number);
 * minMs throttles redraws to mimic the link's real frame rate (frames are skipped, time keeps going).
 * Returns stop().
 */
export function animate(grid, frames, durations, { minMs = 0, w, h } = {}) {
  if (!frames?.length) return () => {};
  const fw = w || grid.w;
  const fh = h || grid.h;
  const list = frames.map((f) => toFrame(f, fw, fh));
  const ms = list.map((_, i) => Math.max(20, Number(Array.isArray(durations) ? durations[i] : durations) || 100));
  grid.set(list[0]);
  if (list.length < 2) return () => {};
  const total = ms.reduce((a, b) => a + b, 0);
  let t0 = null;
  let shown = 0;
  let lastDraw = 0;
  const step = (now) => {
    if (t0 === null) t0 = now;
    let t = (now - t0) % total;
    let i = 0;
    while (t >= ms[i]) t -= ms[i++];
    if (i === shown || now - lastDraw < minMs) return;
    shown = i;
    lastDraw = now;
    grid.set(list[i]);
  };
  running.add(step);
  if (!rafId) rafId = requestAnimationFrame(tick);
  return () => running.delete(step);
}

/** Calls fn(true) when the element scrolls into view (and is shown), fn(false) when it leaves. */
const seen = typeof IntersectionObserver !== "undefined"
  ? new IntersectionObserver((es) => es.forEach((e) => e.target._seen?.(e.isIntersecting)), { rootMargin: "80px" })
  : null;
export function whenVisible(el, fn) {
  el._seen = fn;
  if (seen) seen.observe(el);
  else fn(true);
  return () => {
    seen?.unobserve(el);
    el._seen = null;
  };
}

/**
 * A tile canvas that loads its frames when visible and animates them while visible.
 * load() resolves to {frames, durations, w, h} or null. Returns a stop function.
 */
export function liveTile(canvas, load, { still = null, w = 32, h = 32, animateTiles = true } = {}) {
  const g = thumb(canvas, still, w, h);
  let stop = null;
  let res = null;
  let alive = true;
  const off = whenVisible(canvas, async (on) => {
    if (!on) {
      stop?.();
      stop = null;
      return;
    }
    if (!res) res = await load();
    if (!alive || !res?.frames?.length || stop) return;
    if (animateTiles && res.frames.length > 1) stop = animate(g, res.frames, res.durations, { w: res.w, h: res.h });
    else g.set(res.frames[Math.min(res.frames.length - 1, res.still ?? 0)], res.w, res.h);
  });
  return () => {
    alive = false;
    stop?.();
    off();
  };
}

export function debounce(fn, ms = 250) {
  let t;
  return (...a) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...a), ms);
  };
}

/** Run promise-returning jobs at most n at a time (tile previews). */
export function limiter(n = 3) {
  let active = 0;
  const queue = [];
  const next = () => {
    if (active >= n || !queue.length) return;
    active++;
    const [fn, ok, ko] = queue.shift();
    fn().then(ok, ko).finally(() => {
      active--;
      next();
    });
  };
  return (fn) => new Promise((ok, ko) => {
    queue.push([fn, ok, ko]);
    next();
  });
}

export function segHtml(id, options, value) {
  return `<div class="seg" id="${esc(id)}">${options
    .map(([v, label]) => `<button data-v="${esc(v)}" class="${String(v) === String(value) ? "on" : ""}">${esc(label)}</button>`)
    .join("")}</div>`;
}

/** Wire colour inputs and seg controls inside root; onChange(name, value). */
export function wireControls(root, onChange) {
  root.querySelectorAll("[data-colors]").forEach((box) => {
    const name = box.dataset.colors;
    const pick = box.querySelector(".pick");
    box.addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-c]");
      if (!b) return;
      box.querySelectorAll("[data-c]").forEach((c) => c.classList.toggle("on", c === b));
      pick?.classList.remove("on");
      if (pick) pick.style.background = "var(--secondary-background-color)";
      onChange(name, b.dataset.c);
    });
    pick?.querySelector("input").addEventListener("input", (ev) => {
      box.querySelectorAll("[data-c]").forEach((c) => c.classList.remove("on"));
      pick.classList.add("on");
      pick.style.background = ev.target.value;
      onChange(name, ev.target.value);
    });
  });
  root.querySelectorAll(".seg[id]").forEach((seg) =>
    seg.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-v]");
      if (!b) return;
      seg.querySelectorAll("button").forEach((c) => c.classList.toggle("on", c === b));
      onChange(seg.id, b.dataset.v);
    }),
  );
}
export function setSeg(root, id, value) {
  root.querySelector(`#${id}`)?.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === String(value)));
}

/** Live (streamed) or Smooth GIF (native) playback for loopable things. */
export const playbackHtml = (id, value) =>
  `<div class="field"><label>Playback</label><div>${segHtml(id, [["stream", "Live"], ["native", "Smooth GIF"]], value || "stream")}
    <div class="hint" style="margin-top:4px">Smooth GIF: uploaded once, then the panel loops it by itself. The upload takes a few seconds.</div></div></div>`;

export const TYPE_LABELS = {
  picture: "Picture", animation: "Animation", text: "Text", clock: "Clock", live: "Live text", effect: "Effect",
  gallery: "Gallery", item: "Library item", playlist: "Playlist", off: "Off", home: "Home screen", ai: "AI usage",
  nowplaying: "Now playing", camera: "Camera", image: "Web image", slot: "GIF slot", native_clock: "Panel clock", scoreboard: "Scoreboard",
};
export const TYPE_ICONS = {
  picture: "mdi:image", animation: "mdi:filmstrip", text: "mdi:format-text", clock: "mdi:clock-digital", live: "mdi:code-braces",
  effect: "mdi:creation", gallery: "mdi:image-multiple", item: "mdi:bookshelf", playlist: "mdi:playlist-play", off: "mdi:power",
  home: "mdi:home-analytics", ai: "mdi:robot-outline", nowplaying: "mdi:music-circle", camera: "mdi:cctv", image: "mdi:web", slot: "mdi:sd",
  native_clock: "mdi:clock-outline", scoreboard: "mdi:scoreboard-outline",
};

export const DURATIONS = [
  ["", "until stopped"], ["30", "30 s"], ["60", "1 min"], ["300", "5 min"], ["900", "15 min"], ["1800", "30 min"], ["3600", "1 h"], ["7200", "2 h"],
];

export const STYLE = `
:host { display:block; min-height:100%; background: var(--primary-background-color); color: var(--primary-text-color);
  font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); --fe-gap:16px; --fe-r:12px;
  /* one shape for every control: buttons, fields, chips, tabs */ --fe-ctl-r:10px; --fe-ctl-h:36px; --fe-box-r:12px; }
* { box-sizing: border-box; }
ha-icon { --mdc-icon-size: 20px; }
.top { display:flex; align-items:center; gap:12px; height:56px; padding:0 16px; background: var(--app-header-background-color, var(--primary-color));
  color: var(--app-header-text-color, #fff); }
.top h1 { font-size:20px; font-weight:400; margin:0; flex:1; }
:host([embedded]) .top { display:none; }
.layout { display:grid; grid-template-columns: minmax(280px, 400px) minmax(0, 1fr); gap:var(--fe-gap); padding:var(--fe-gap); max-width:1500px; margin:0 auto; align-items:start; }
@media (max-width: 920px) { .layout { grid-template-columns: 1fr; padding:10px; gap:10px; } }
.layout.wide { grid-template-columns: minmax(0, 1fr); }
.layout.wide .stage { position:static; }
.layout.wide .pill { position:static; align-self:flex-start; margin-top:6px; }
.layout.wide .screen { display:flex; flex-direction:column; }
.layout.wide .grid-cards { grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); }
.layout.wide .strip .tile { width:160px; }
.layout.tall .tile canvas { max-height:220px; object-fit:contain; }
.layout.tall .strip .tile canvas { max-height:96px; }
.card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, var(--fe-r));
  box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); border: var(--ha-card-border-width, 0) solid var(--divider-color); }
.stage { position:sticky; top:12px; padding:14px; display:flex; flex-direction:column; gap:12px; }
@media (max-width: 920px) { .stage { position:static; } }
.stage > select { width:100%; }
.screen { position:relative; }
canvas.grid { width:100%; display:block; border-radius:var(--fe-box-r); background:#07080b; image-rendering: pixelated; }
.screen canvas.grid { max-height:62vh; object-fit:contain; }
.pill { position:absolute; top:8px; left:8px; display:flex; align-items:center; gap:6px; padding:3px 10px 3px 8px; border-radius:20px;
  font-size:12px; font-weight:500; background:rgba(0,0,0,.6); color:#fff; backdrop-filter: blur(4px); border:none; font-family:inherit; }
.pill .dot { width:8px; height:8px; border-radius:50%; background:#777; }
.pill.live .dot { background:#4caf50; box-shadow:0 0 6px #4caf50; }
.pill.down .dot { background:#ef5350; box-shadow:0 0 6px #ef5350; }
.pill.preview { background: rgba(2,136,209,.85); cursor:pointer; }
.pill.preview .dot { background:#fff; }
.now { display:flex; align-items:center; gap:10px; min-height:40px; }
.now .what { flex:1; min-width:0; }
.now .name { font-size:16px; font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.now .sub { font-size:12px; color: var(--secondary-text-color); }
.iconbtn { display:inline-flex; align-items:center; justify-content:center; width:var(--fe-ctl-h); height:var(--fe-ctl-h); border-radius:var(--fe-ctl-r); padding:0; border:none; cursor:pointer;
  background: var(--secondary-background-color); color: var(--primary-text-color); flex:none; }
.iconbtn:hover { filter: brightness(1.15); }
.iconbtn.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
.iconbtn.danger { background: var(--error-color, #c62828); color:#fff; }
.iconbtn.small { width:30px; height:30px; border-radius:8px; } .iconbtn.small ha-icon { --mdc-icon-size:17px; }
.iconbtn.ghost { background:none; }
.slider { display:flex; align-items:center; gap:10px; font-size:13px; color: var(--secondary-text-color); }
.slider input { flex:1; }
.schedbox { border-radius:var(--fe-box-r); padding:10px 12px; background: var(--secondary-background-color); font-size:13px; display:flex; gap:10px; align-items:center; }
.schedbox .grow { flex:1; min-width:0; line-height:1.4; }
.schedbox b { font-weight:500; }
details.stats summary { cursor:pointer; font-size:12px; color: var(--secondary-text-color); list-style:none; }
details.stats summary::-webkit-details-marker { display:none; }
.statgrid { display:grid; grid-template-columns: repeat(3, 1fr); gap:6px; margin-top:8px; }
.stat { background: var(--secondary-background-color); border-radius:var(--fe-ctl-r); padding:6px 8px; font-size:11px; color: var(--secondary-text-color); min-width:0; }
.stat b { display:block; font-size:15px; color: var(--primary-text-color); font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.errbar { background: rgba(198,40,40,.12); color: var(--error-color, #c62828); border-radius:var(--fe-ctl-r); padding:8px 10px; font-size:13px; display:flex; gap:8px; align-items:flex-start; }
.work { display:flex; flex-direction:column; min-height:520px; min-width:0; }
.tabbar { display:flex; align-items:center; gap:8px; border-bottom:1px solid var(--divider-color); padding:8px 10px; }
.tabbar .tabs { display:flex; align-items:center; gap:4px; flex:1; min-width:0; overflow-x:auto; scrollbar-width:none; }
.tabbar .tabs::-webkit-scrollbar { display:none; }
.tabbar button { display:inline-flex; align-items:center; gap:6px; height:var(--fe-ctl-h); padding:0 12px; background:none; border:none; font-size:14px; white-space:nowrap;
  color: var(--secondary-text-color); cursor:pointer; border-radius:var(--fe-ctl-r); font-family:inherit; flex:none; }
.tabbar button:hover { background: var(--secondary-background-color); color: var(--primary-text-color); }
.tabbar button.on { color: var(--primary-color); background: rgba(var(--rgb-primary-color, 3, 169, 244), .14); font-weight:500; }
.tabbar .sep { width:1px; height:20px; background: var(--divider-color); margin:0 4px; flex:none; }
/* Too many tabs for one row: icons only, the open tab keeps its label. */
.tabbar.compact .tabs button { padding:0 10px; }
.tabbar.compact .tabs button span { display:none; }
.tabbar.compact .tabs button.on span { display:inline; }
/* Settings sits apart, at the far end, as an icon button. */
.tabbar .gear { width:var(--fe-ctl-h); padding:0; justify-content:center; border:1px solid var(--divider-color); }
.tabbar .gear.on { border-color: transparent; }
.pane { padding:16px; flex:1; }
.pane.hide { display:none; }
.dock { position:sticky; bottom:0; z-index:2; display:flex; flex-wrap:wrap; align-items:center; gap:8px; border-top:1px solid var(--divider-color);
  padding:10px 14px calc(10px + var(--safe-area-inset-bottom, 0px));
  background: var(--card-background-color); border-radius: 0 0 var(--fe-r) var(--fe-r); }
.dock canvas.mini { display:none; width:40px; height:40px; object-fit:contain; border-radius:8px; flex:none; cursor:pointer; background:#07080b; }
@media (max-width: 600px) {
  .dock { flex-wrap:nowrap; gap:6px; padding:8px 10px calc(8px + var(--safe-area-inset-bottom, 0px)); border-radius:0; }
  .dock canvas.mini { display:block; }
  .dock .grow { display:none; }
  .dock select { flex:1; min-width:0; }
  .dock #save { width:var(--fe-ctl-h); padding:0; }
  .dock .wide { display:none; }
  .grid-cards .tile .d { display:none; }
  .grid-cards { grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); }
  .pane { padding:12px; }
}
.dock .grow { flex:1; min-width:120px; font-size:13px; color: var(--secondary-text-color); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.dock.hide { display:none; }
button.act, button.sec, button.warn { display:inline-flex; align-items:center; justify-content:center; gap:6px; border:none; border-radius:var(--fe-ctl-r);
  height:var(--fe-ctl-h); padding:0 14px; font-size:14px; font-family:inherit; white-space:nowrap;
  cursor:pointer; font-weight:500; }
button.act { background: var(--primary-color); color: var(--text-primary-color, #fff); }
button.sec { background: var(--secondary-background-color); color: var(--primary-text-color); }
button.warn { background: var(--error-color, #c62828); color:#fff; }
button.act ha-icon, button.sec ha-icon, button.warn ha-icon { --mdc-icon-size:18px; }
button:disabled { opacity:.45; cursor:default; }
button.link { background:none; border:none; color: var(--primary-color); cursor:pointer; padding:0; font: inherit; }
textarea, input[type=text], input[type=number], input[type=time], input[type=search], input[type=url], select { font: inherit; font-size:14px; color: var(--primary-text-color);
  background: var(--secondary-background-color); border:1px solid var(--divider-color); border-radius:var(--fe-ctl-r); height:var(--fe-ctl-h); padding:0 10px; max-width:100%; }
textarea { width:100%; height:auto; min-height:72px; padding:8px 10px; resize:vertical; line-height:1.4; }
textarea:focus, input:focus, select:focus { outline:none; border-color: var(--primary-color); }
input[type=number] { width:76px; }
input[type=range] { accent-color: var(--primary-color); }
input[type=checkbox] { accent-color: var(--primary-color); width:16px; height:16px; vertical-align:middle; }
.field { display:grid; grid-template-columns: 130px 1fr; gap:8px 12px; align-items:center; margin:10px 0; }
.field > label, .lbl { font-size:13px; color: var(--secondary-text-color); }
@media (max-width: 600px) { .field { grid-template-columns: 1fr; gap:4px; } }
.row { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; margin:10px 0; }
.rng { display:flex; align-items:center; gap:10px; } .rng input { flex:1; max-width:260px; } .rng output { min-width:44px; font-size:13px; font-variant-numeric: tabular-nums; }
.chips { display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
.chip { width:26px; height:26px; border-radius:50%; border:2px solid rgba(127,127,127,.25); cursor:pointer; padding:0; transition: transform .1s; flex:none; }
.chip.on { border-color: var(--primary-text-color); transform: scale(1.15); box-shadow: 0 0 0 2px var(--card-background-color) inset; }
.chip.rainbow { background: conic-gradient(red, yellow, lime, cyan, blue, magenta, red); }
.chip.offc { background: #111; border:2px dashed #666; }
.chip.offc.on { border-style:solid; border-color: var(--primary-text-color); }
.chip.pick { position:relative; display:inline-flex; align-items:center; justify-content:center; overflow:hidden; color: var(--secondary-text-color); }
.chip.pick ha-icon { --mdc-icon-size:14px; pointer-events:none; }
.chip.pick.on ha-icon { color:#fff; filter: drop-shadow(0 0 2px #000); }
.chip.pick input { position:absolute; inset:0; width:100%; height:100%; opacity:0; cursor:pointer; border:none; padding:0; }
.seg { display:inline-flex; flex-wrap:wrap; border:1px solid var(--divider-color); border-radius:var(--fe-ctl-r); overflow:hidden; }
.seg button { background:none; border:none; height:calc(var(--fe-ctl-h) - 2px); padding:0 13px; cursor:pointer; color: var(--primary-text-color); font-size:14px; font-family:inherit; }
.seg button + button { border-left:1px solid var(--divider-color); }
.seg button.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
.filters { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px; align-items:center; }
.fchip { display:inline-flex; align-items:center; gap:4px; border:1px solid var(--divider-color); background:none; color: var(--primary-text-color); border-radius:var(--fe-ctl-r);
  height:var(--fe-ctl-h); padding:0 12px; font-size:14px; font-family:inherit; cursor:pointer; }
.fchip.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
.fchip .n { opacity:.6; margin-left:4px; font-size:11px; }
.fchip ha-icon { --mdc-icon-size:16px; }
.hint { font-size:12px; color: var(--secondary-text-color); line-height:1.5; }
.muted { color: var(--secondary-text-color); }
h3 { font-size:15px; font-weight:500; margin:18px 0 8px; }
h3:first-child { margin-top:0; }
.grid-cards { display:grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap:10px; }
.grid-thumbs { display:grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); gap:8px; }
.tile { position:relative; border-radius:var(--fe-box-r); background: var(--secondary-background-color); border:2px solid transparent; cursor:pointer; padding:6px;
  display:flex; flex-direction:column; gap:6px; text-align:left; color: inherit; font: inherit; transition: border-color .12s, transform .12s; min-width:0; }
.tile:hover { transform: translateY(-1px); }
.tile.on { border-color: var(--primary-color); }
.tile canvas { width:100%; border-radius:6px; display:block; background:#07080b; }
.tile .t { display:flex; align-items:center; gap:6px; font-size:13px; font-weight:500; line-height:18px; min-width:0; }
.tile .t ha-icon { --mdc-icon-size:16px; flex:none; display:flex; opacity:.7; }
.tile .t span { min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tile .d { font-size:11px; color: var(--secondary-text-color); line-height:1.35; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:3; overflow:hidden; }
.tile .tune { margin-top:auto; display:flex; align-items:center; gap:4px; font-size:11px; color: var(--primary-color); }
.tile .tune ha-icon { --mdc-icon-size:14px; display:flex; }
.tile .corner { position:absolute; top:10px; right:10px; display:flex; gap:4px; }
.tag { font-size:10px; padding:2px 6px; border-radius:6px; background: rgba(0,0,0,.55); color:#fff; text-transform:uppercase; letter-spacing:.04em; }
.tag.smooth { background: rgba(46,125,50,.85); }
.tag.anim { background: rgba(2,136,209,.85); }
.paramsbox { margin-top:14px; padding:14px; border-radius:var(--fe-box-r); background: var(--secondary-background-color); }
.paramsbox h3 { margin-top:0; display:flex; align-items:center; gap:8px; }
.paramsbox.inline { grid-column:1 / -1; margin:2px 0 6px; position:relative; border:2px solid var(--primary-color); }
.paramsbox.inline::before { content:""; position:absolute; top:-9px; left:calc(var(--arrow-x, 40px) - 8px); width:14px; height:14px;
  background: var(--secondary-background-color); border-left:2px solid var(--primary-color); border-top:2px solid var(--primary-color); transform:rotate(45deg); }
.paramsbox .pfields { display:grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap:4px 22px; margin-top:6px; }
.paramsbox h3 .iconbtn { background:none; border:none; color:inherit; cursor:pointer; padding:4px; display:flex; opacity:.7; }
.paramsbox h3 .iconbtn:hover { opacity:1; }
.paramsbox .field { grid-template-columns: 110px 1fr; }
.paramsbox .seg { border:none; border-radius:0; overflow:visible; gap:6px; }
.paramsbox .seg button { border:1px solid var(--divider-color); border-radius:var(--fe-ctl-r); padding:0 12px; }
.paramsbox .seg button + button { border-left:1px solid var(--divider-color); }
.paramsbox .seg button.on { border-color: var(--primary-color); }
@media (max-width: 600px) { .paramsbox .field { grid-template-columns: 1fr; } }
.palchip { padding:0 10px 0 6px; gap:6px; }
.palchip i { width:28px; height:12px; border-radius:6px; display:inline-block; }
.empty { text-align:center; padding:36px 12px; color: var(--secondary-text-color); }
.empty ha-icon { --mdc-icon-size:40px; opacity:.5; display:block; margin:0 auto 8px; }
.drop { border:2px dashed var(--divider-color); border-radius:var(--fe-box-r); padding:26px; text-align:center; cursor:pointer; color: var(--secondary-text-color); transition: border-color .15s, background .15s; }
.drop.over { border-color: var(--primary-color); background: rgba(3,169,244,.06); }
.drop ha-icon { --mdc-icon-size:36px; display:block; margin:0 auto 6px; opacity:.7; }
.toast { position:fixed; left:50%; bottom:calc(80px + var(--safe-area-inset-bottom, 0px)); transform: translateX(-50%) translateY(20px); opacity:0; transition: all .2s; z-index:20;
  background:#323232; color:#fff; padding:10px 18px; border-radius:var(--fe-ctl-r); font-size:14px; box-shadow:0 3px 10px rgba(0,0,0,.3); pointer-events:none; max-width:90vw; }
.toast.show { opacity:1; transform: translateX(-50%) translateY(0); }
.toast.err { background: var(--error-color, #c62828); }
.modal-bg { position:fixed; inset:0; background: rgba(0,0,0,.45); z-index:30; display:flex; align-items:center; justify-content:center;
  padding:16px 16px calc(16px + var(--safe-area-inset-bottom, 0px)); }
.modal { background: var(--card-background-color); border-radius:16px; padding:20px; width:min(420px, 100%); box-shadow: 0 10px 30px rgba(0,0,0,.4); }
.modal h2 { margin:0 0 12px; font-size:18px; font-weight:500; }
.modal .btns { display:flex; justify-content:flex-end; gap:8px; margin-top:16px; }
.modal input[type=text] { width:100%; }
.list { display:flex; flex-direction:column; gap:6px; }
.li { display:flex; align-items:center; gap:10px; padding:8px; border-radius:var(--fe-box-r); background: var(--secondary-background-color); border:2px solid transparent; }
.li.on { border-color: var(--primary-color); }
.li.off { opacity:.55; }
.li canvas { width:42px; height:42px; object-fit:contain; border-radius:6px; flex:none; background:#07080b; }
.li .grow { flex:1; min-width:0; }
.li .t { font-size:14px; font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.li .d { font-size:12px; color: var(--secondary-text-color); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.swatch { width:12px; height:12px; border-radius:3px; flex:none; }
.switch { position:relative; width:40px; height:22px; flex:none; display:inline-block; }
.switch input { opacity:0; width:0; height:0; }
.switch span { position:absolute; inset:0; border-radius:11px; background: var(--disabled-color, #888); cursor:pointer; transition:.15s; }
.switch span::before { content:""; position:absolute; width:16px; height:16px; left:3px; top:3px; border-radius:50%; background:#fff; transition:.15s; }
.switch input:checked + span { background: var(--primary-color); }
.switch input:checked + span::before { transform: translateX(18px); }
.switch input:disabled + span { opacity:.5; cursor:default; }
.plgrid { display:grid; grid-template-columns: minmax(180px, 240px) 1fr; gap:14px; }
@media (max-width: 700px) { .plgrid { grid-template-columns: 1fr; } }
.editor { display:grid; grid-template-columns: minmax(220px, 460px) 1fr; gap:16px; }
.editor.wide { grid-template-columns: 1fr; }
@media (max-width: 1100px) { .editor { grid-template-columns: 1fr; } .editor:not(.wide) canvas.grid { max-width:460px; } }
.strip { display:flex; gap:6px; overflow-x:auto; padding-bottom:4px; }
.strip .tile { width:64px; flex:none; padding:3px; gap:2px; }
.strip input { width:100%; height:24px; padding:0 4px; font-size:11px; border-radius:6px; text-align:center; }
.slots { display:grid; grid-template-columns: repeat(auto-fill, minmax(64px, 1fr)); gap:6px; }
.slots .tile { align-items:center; justify-content:center; min-height:52px; padding:4px; }
.score { display:flex; align-items:center; gap:10px; }
.score b { font-size:28px; font-weight:500; min-width:44px; text-align:center; font-variant-numeric: tabular-nums; }
.hide { display:none !important; }
kbd { font-size:11px; padding:1px 5px; border-radius:4px; border:1px solid var(--divider-color); background: var(--secondary-background-color); }
code { font-size:12px; }
`;

/** Small modal dialog. fields: [{key,label,type,value}] resolves to values or null. */
export function dialog(root, { heading, body = "", fields = [], ok = "OK", danger = false }) {
  return new Promise((resolve) => {
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" role="dialog"><h2>${esc(heading)}</h2>${body ? `<div class="hint" style="font-size:14px">${body}</div>` : ""}
      ${fields
        .map((f) =>
          f.type === "checkbox"
            ? `<div class="row"><label><input type="checkbox" data-k="${esc(f.key)}" ${f.value ? "checked" : ""}> ${esc(f.label)}</label></div>`
            : f.type === "select"
              ? `<div style="margin-top:12px"><div class="lbl" style="margin-bottom:4px">${esc(f.label)}</div><select data-k="${esc(f.key)}" style="width:100%">${f.options
                  .map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(f.value) ? "selected" : ""}>${esc(l)}</option>`)
                  .join("")}</select></div>`
              : f.type === "number"
                ? `<div style="margin-top:12px"><div class="lbl" style="margin-bottom:4px">${esc(f.label)}</div><input type="number" data-k="${esc(f.key)}" value="${esc(f.value ?? "")}" min="${esc(f.min ?? "")}" max="${esc(f.max ?? "")}"></div>`
                : `<div style="margin-top:12px"><div class="lbl" style="margin-bottom:4px">${esc(f.label)}</div><input type="text" data-k="${esc(f.key)}" value="${esc(f.value ?? "")}" maxlength="80"></div>`,
        )
        .join("")}
      <div class="btns"><button class="sec" data-r="0">Cancel</button><button class="${danger ? "warn" : "act"}" data-r="1">${esc(ok)}</button></div></div>`;
    const done = (yes) => {
      const out = {};
      bg.querySelectorAll("[data-k]").forEach((i) => (out[i.dataset.k] = i.type === "checkbox" ? i.checked : i.value.trim()));
      bg.remove();
      resolve(yes ? out : null);
    };
    bg.addEventListener("click", (ev) => {
      if (ev.target === bg) done(false);
      const r = ev.target.closest("[data-r]");
      if (r) done(r.dataset.r === "1");
    });
    bg.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") done(false);
      if (ev.key === "Enter" && ev.target.tagName === "INPUT") done(true);
    });
    root.appendChild(bg);
    (bg.querySelector("input[type=text]") || bg.querySelector("[data-r='1']")).focus();
  });
}

/** Base for the page's tabs. A tab draws its pane, and may offer an action for the shared bar. */
export class Tab {
  static id = "";
  static label = "";
  static icon = "mdi:circle";
  static dock = true;
  constructor(app) {
    this.app = app;
  }
  $(sel) {
    return this.pane.querySelector(sel);
  }
  $$(sel) {
    return [...this.pane.querySelectorAll(sel)];
  }
  html() {
    return "";
  }
  mount() {}
  show() {}
  hide() {}
  action() {
    return null;
  }
  describe() {
    return "";
  }
  changed() {
    if (this.app.current === this) this.app.updateDock();
  }
}

export function rangeHtml(id, { min, max, step = 1, value, unit = "" }) {
  return `<div class="rng"><input type="range" id="${esc(id)}" min="${esc(min)}" max="${esc(max)}" step="${esc(step)}" value="${esc(value)}"><output id="${esc(id)}_o">${esc(value)}${esc(unit)}</output></div>`;
}
export function wireRange(root, id, onInput, unit = "", fmt = (v) => v) {
  const el = root.querySelector(`#${id}`);
  const out = root.querySelector(`#${id}_o`);
  el.addEventListener("input", () => {
    out.textContent = fmt(el.value) + unit;
    onInput(Number(el.value), false);
  });
  el.addEventListener("change", () => onInput(Number(el.value), true));
  return el;
}
export function setRange(root, id, value, unit = "") {
  const el = root.querySelector(`#${id}`);
  if (!el) return;
  el.value = value;
  const out = root.querySelector(`#${id}_o`);
  if (out) out.textContent = value + unit;
}
