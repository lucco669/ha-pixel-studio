// Pixel Studio: Now playing (a media player's cover and progress) and Camera / web image tabs.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, thumb, debounce, esc, title, segHtml, wireControls, setSeg, limiter } = ui;

const queue = limiter(2);
const nameOf = (st) => st?.attributes?.friendly_name || st?.entity_id || "";

// ================================================================== Now playing
const NP_LABELS = {
  art: "Cover", art_progress: "Cover + progress", art_title: "Cover + title", title: "Title", spectrum: "Bars", vinyl: "Record", minimal: "Minimal",
};

export class NowPlayingTab extends Tab {
  static id = "nowplaying";
  static label = "Now playing";
  static icon = "mdi:music-circle";
  constructor(app) {
    super(app);
    this.entity = "";
    this.style = "";
    this.preview = debounce(() => this.action() && this.app.previewAction(this.action(), { label: "Now playing", frames: 40 }), 300);
  }
  get styles() {
    const s = this.app.info.nowplaying_styles;
    return Array.isArray(s) && s.length ? s : ["art_progress"];
  }
  get players() {
    return Object.values(this.app.hass?.states || {})
      .filter((s) => s.entity_id.startsWith("media_player."))
      .sort((a, b) => (b.state === "playing") - (a.state === "playing") || nameOf(a).localeCompare(nameOf(b)));
  }
  html() {
    if (!this.styles.includes(this.style)) this.style = this.styles.includes("art_progress") ? "art_progress" : this.styles[0];
    return `<h3>Player</h3>
      <div class="list" id="np_list" style="max-height:300px;overflow:auto"></div>
      <h3>Style</h3>
      <div class="grid-thumbs" id="np_styles" style="grid-template-columns:repeat(auto-fill,minmax(96px,1fr))">${this.styles
        .map((v) => `<button class="tile ${v === this.style ? "on" : ""}" data-st="${esc(v)}"><canvas></canvas><div class="t"><span>${esc(NP_LABELS[v] || title(v))}</span></div></button>`)
        .join("")}</div>
      <div class="row"><button class="sec" id="np_refresh"><ha-icon icon="mdi:refresh"></ha-icon>Refresh preview</button></div>
      <p class="hint">Shows the cover art, title and progress of what the player is playing, and follows it as tracks change.</p>`;
  }
  mount() {
    const playing = this.players.find((p) => p.state === "playing");
    this.entity = playing?.entity_id || this.players[0]?.entity_id || "";
    this.$("#np_styles").addEventListener("click", (ev) => {
      const t = ev.target.closest("[data-st]");
      if (!t) return;
      this.style = t.dataset.st;
      this.$$("#np_styles .tile").forEach((x) => x.classList.toggle("on", x === t));
      this.preview();
      this.changed();
    });
    this.$("#np_refresh").addEventListener("click", () => {
      this._list();
      this._thumbs();
      this.preview();
    });
    this._list();
    this._thumbs();
  }
  show() {
    this._list();
    if (this.entity) this.preview();
  }
  _list() {
    const box = this.$("#np_list");
    const list = this.players;
    if (!list.length) {
      box.innerHTML = `<div class="empty"><ha-icon icon="mdi:speaker-off"></ha-icon>No media players in Home Assistant.</div>`;
      return;
    }
    box.innerHTML = list
      .map((s) => {
        const a = s.attributes || {};
        const what = [a.media_title, a.media_artist].filter(Boolean).join(" · ") || title(s.state);
        return `<button class="li ${s.entity_id === this.entity ? "on" : ""}" data-e="${esc(s.entity_id)}" style="width:100%;text-align:left;cursor:pointer;color:inherit;font:inherit">
          <ha-icon icon="${s.state === "playing" ? "mdi:play-circle" : "mdi:speaker"}"></ha-icon>
          <div class="grow"><div class="t">${esc(nameOf(s))}</div><div class="d">${esc(what)}</div></div></button>`;
      })
      .join("");
    box.querySelectorAll("[data-e]").forEach((b) =>
      b.addEventListener("click", () => {
        this.entity = b.dataset.e;
        box.querySelectorAll("[data-e]").forEach((x) => x.classList.toggle("on", x === b));
        this._thumbs();
        this.preview();
        this.changed();
      }),
    );
  }
  _thumbs() {
    if (!this.entity) return;
    const serial = (this._ts = (this._ts || 0) + 1);
    this.$$("#np_styles .tile").forEach((t) => {
      const action = { type: "nowplaying", entity: this.entity, style: t.dataset.st };
      queue(() => this.app.ws({ type: "pixel_studio/thumbnail", action }, { quiet: true }))
        .then((r) => serial === this._ts && thumb(t.querySelector("canvas"), r.frame, r.w, r.h))
        .catch(() => {});
    });
  }
  action() {
    return this.entity ? { type: "nowplaying", entity: this.entity, style: this.style } : null;
  }
  describe() {
    return this.entity ? `Now playing · ${nameOf(this.app.hass?.states?.[this.entity]) || this.entity}` : "";
  }
  get emptyText() {
    return "Pick a media player";
  }
  load(a) {
    this.entity = a.entity || this.entity;
    if (a.style && this.styles.includes(a.style)) this.style = a.style;
    this.$$("#np_styles .tile").forEach((x) => x.classList.toggle("on", x.dataset.st === this.style));
    this._list();
    this._thumbs();
    this.preview();
    this.changed();
  }
}

// ============================================================ Camera & web image
const FITS = [["cover", "Fill"], ["contain", "Whole picture"]];

export class CameraTab extends Tab {
  static id = "camera";
  static label = "Camera & web";
  static icon = "mdi:cctv";
  constructor(app) {
    super(app);
    this.sub = "camera";
    this.s = { entity: "", cinterval: 2, cfit: "cover", url: "", winterval: 300, wfit: "contain" };
    this.preview = debounce(() => this.action() && this.app.previewAction(this.action(), { label: this.sub === "camera" ? "Camera" : "Web image", frames: 1 }), 400);
  }
  get cameras() {
    return Object.values(this.app.hass?.states || {})
      .filter((s) => s.entity_id.startsWith("camera."))
      .sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
  }
  html() {
    const cams = this.cameras;
    if (!this.s.entity) this.s.entity = cams[0]?.entity_id || "";
    const admin = this.app.isAdmin;
    return `<div class="row" style="margin-top:0">${segHtml("cm_sub", [["camera", "Camera"], ["web", "Web image"]], this.sub)}</div>
      <div data-sub="camera">
        ${cams.length
          ? `<div class="field"><label>Camera</label><select id="cm_entity">${cams.map((c) => `<option value="${esc(c.entity_id)}" ${c.entity_id === this.s.entity ? "selected" : ""}>${esc(nameOf(c))}</option>`).join("")}</select></div>`
          : `<div class="empty"><ha-icon icon="mdi:cctv-off"></ha-icon>No cameras in Home Assistant.</div>`}
        <div class="field"><label>New picture every</label><div class="row" style="margin:0"><input type="number" id="cm_cint" min="1" max="3600" step="1" value="${esc(this.s.cinterval)}"><span class="lbl">seconds</span></div></div>
        <div class="field"><label>Fit</label>${segHtml("cm_cfit", FITS, this.s.cfit)}</div>
        <p class="hint">A snapshot of the camera, scaled to the panel. Every picture is a full frame over Bluetooth, so a few seconds apart is the sensible minimum.</p>
      </div>
      <div data-sub="web" class="hide">
        ${admin
          ? `<div class="field"><label>Image address</label><input type="url" id="cm_url" value="${esc(this.s.url)}" placeholder="https://…/radar.png" style="width:100%"></div>
        <div class="field"><label>Reload every</label><div class="row" style="margin:0"><input type="number" id="cm_wint" min="10" max="86400" step="10" value="${esc(this.s.winterval)}"><span class="lbl">seconds</span></div></div>
        <div class="field"><label>Fit</label>${segHtml("cm_wfit", FITS, this.s.wfit)}</div>
        <p class="hint">Any picture on the web or on Home Assistant (/local/…): a weather radar, a chart, a webcam still. Animated GIFs play.</p>`
          : `<div class="empty"><ha-icon icon="mdi:shield-lock-outline"></ha-icon>Only administrators can show pictures from web addresses.</div>`}
      </div>`;
  }
  mount() {
    wireControls(this.pane, (name, v) => {
      if (name === "cm_sub") {
        this.sub = v;
        this.$$("[data-sub]").forEach((s) => s.classList.toggle("hide", s.dataset.sub !== v));
      } else if (name === "cm_cfit") this.s.cfit = v;
      else if (name === "cm_wfit") this.s.wfit = v;
      else return;
      this.preview();
      this.changed();
    });
    this.$("#cm_entity")?.addEventListener("change", (ev) => {
      this.s.entity = ev.target.value;
      this.preview();
      this.changed();
    });
    this.$("#cm_cint").addEventListener("change", (ev) => (this.s.cinterval = Math.max(1, Number(ev.target.value) || 2)));
    this.$("#cm_url")?.addEventListener("change", (ev) => {
      this.s.url = ev.target.value.trim();
      this.preview();
      this.changed();
    });
    this.$("#cm_url")?.addEventListener("input", (ev) => {
      this.s.url = ev.target.value.trim();
      this.changed();
    });
    this.$("#cm_wint")?.addEventListener("change", (ev) => (this.s.winterval = Math.max(10, Number(ev.target.value) || 300)));
  }
  show() {
    if (this.action()) this.preview();
  }
  action() {
    if (this.sub === "camera") return this.s.entity ? { type: "camera", entity: this.s.entity, interval: this.s.cinterval, fit: this.s.cfit } : null;
    return this.app.isAdmin && /^(https?:\/\/|\/)/i.test(this.s.url) ? { type: "image", url: this.s.url, interval: this.s.winterval, fit: this.s.wfit } : null;
  }
  describe() {
    if (this.sub === "camera") return `Camera · ${nameOf(this.app.hass?.states?.[this.s.entity]) || this.s.entity}`;
    const host = this.s.url.replace(/^https?:\/\//i, "").split(/[/?#]/)[0];
    return `Web image · ${host || this.s.url}`;
  }
  get emptyText() {
    return this.sub === "camera" ? "Pick a camera" : "Enter an image address";
  }
  load(a) {
    if (a.type === "camera") {
      this.sub = "camera";
      Object.assign(this.s, { entity: a.entity || this.s.entity, cinterval: a.interval || 2, cfit: a.fit || "cover" });
      if (this.$("#cm_entity")) this.$("#cm_entity").value = this.s.entity;
      this.$("#cm_cint").value = this.s.cinterval;
      setSeg(this.pane, "cm_cfit", this.s.cfit);
    } else {
      this.sub = "web";
      Object.assign(this.s, { url: a.url || "", winterval: a.interval || 300, wfit: a.fit || "contain" });
      if (this.$("#cm_url")) {
        this.$("#cm_url").value = this.s.url;
        this.$("#cm_wint").value = this.s.winterval;
        setSeg(this.pane, "cm_wfit", this.s.wfit);
      }
    }
    setSeg(this.pane, "cm_sub", this.sub);
    this.$$("[data-sub]").forEach((s) => s.classList.toggle("hide", s.dataset.sub !== this.sub));
    this.preview();
    this.changed();
  }
}
