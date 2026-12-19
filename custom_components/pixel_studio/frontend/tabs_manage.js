// Pixel Studio: library + playlists, weekly schedule, settings.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, thumb, animate, debounce, esc, title, segHtml, wireControls, rangeHtml, wireRange, TYPE_LABELS, TYPE_ICONS, dialog } = ui;

const clone = (o) => JSON.parse(JSON.stringify(o));
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const RULE_COLORS = ["#ef5350", "#ffa726", "#d4e157", "#66bb6a", "#26c6da", "#42a5f5", "#7e57c2", "#ec407a", "#8d6e63", "#26a69a"];
const CLOCK_NAMES = { big: "Big", small: "Small", analog: "Analog", binary: "Binary", date: "Date", time_date: "Time + date", countdown: "Countdown", weather: "Weather" };

function fmtSeconds(s) {
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.round((s / 60) * 10) / 10} min`;
  return `${Math.round((s / 3600) * 10) / 10} h`;
}

/** A library item's (light) action: the summary may carry it as action or light, or just a type. */
const lightOf = (i) => i?.action || i?.light || { type: i?.type };
const itemType = (i) => lightOf(i).type || i?.type || "";

// ------------------------------------------------------------ action helpers
async function actionLabel(app, a) {
  if (!a) return "Keep what is showing";
  const cat = await app.catalogue.catch(() => ({ effects: [], gallery: [] }));
  const st = (e) => app.hass?.states?.[e]?.attributes?.friendly_name || e || "?";
  switch (a.type) {
    case "item":
      return app.library.items.find((i) => i.id === a.id)?.name || "Missing library item";
    case "playlist":
      return `Playlist · ${app.library.playlists.find((p) => p.id === a.id)?.name || "missing"}`;
    case "effect":
      return cat.effects.find((e) => e.id === a.effect)?.name || a.effect;
    case "gallery":
      return cat.gallery.find((g) => g.id === a.id)?.name || a.id;
    case "clock":
      return a.style === "countdown" ? `Countdown${a.label ? " · " + a.label : ""}` : `Clock (${(CLOCK_NAMES[a.style] || title(a.style || "big")).toLowerCase()})`;
    case "home": {
      const n = a.screens?.length || 0;
      return `Home · ${st(a.screens?.[0]?.entity)}${n > 1 ? ` +${n - 1}` : ""}`;
    }
    case "ai":
      return `AI usage · ${(a.pages || ["claude", "codex", "spend"]).join(", ")}`;
    case "nowplaying":
      return `Now playing · ${st(a.entity)}`;
    case "camera":
      return `Camera · ${st(a.entity)}`;
    case "image":
      return `Web image · ${String(a.url || "").replace(/^https?:\/\//i, "").split(/[/?#]/)[0]}`;
    case "slot":
      return `GIF slot ${a.slot}`;
    case "native_clock":
      return `Panel clock (style ${Number(a.style || 0) + 1})`;
    case "scoreboard":
      return `Scoreboard ${a.p1 ?? 0}:${a.p2 ?? 0}`;
    case "off":
      return "Turn the panel off";
    case "text":
      return `Text "${String(a.text || "").slice(0, 24)}"`;
    default:
      return TYPE_LABELS[a.type] || a.type;
  }
}
function keyOf(a) {
  if (!a) return "none";
  switch (a.type) {
    case "item":
      return `item:${a.id}`;
    case "playlist":
      return `playlist:${a.id}`;
    case "effect":
      return (a.params && Object.keys(a.params).length) || a.playback === "native" ? "custom" : `effect:${a.effect}`;
    case "gallery":
      return a.playback === "native" ? "custom" : `gallery:${a.id}`;
    case "clock":
      return a.style === "countdown" || a.style === "weather" || (a.seconds && a.seconds !== "off") || (a.background && a.background !== "black")
        ? "custom"
        : `clock:${a.style || "big"}`;
    case "slot":
      return `slot:${a.slot}`;
    case "native_clock":
      return a.show_date === false || a.format_24 === false ? "custom" : `nclock:${a.style || 0}`;
    case "off":
      return "off";
    default:
      return "custom";
  }
}
function actionFromKey(key, current) {
  if (key === "none") return null;
  if (key === "custom") return current;
  if (key === "off") return { type: "off" };
  const [t, v] = key.split(":");
  if (t === "item" || t === "playlist") return { type: t, id: v };
  if (t === "effect") return { type: "effect", effect: v, params: {} };
  if (t === "gallery") return { type: "gallery", id: v };
  if (t === "clock") return { type: "clock", style: v, hours_color: "white", minutes_color: "yellow" };
  if (t === "slot") return { type: "slot", slot: Number(v) };
  if (t === "nclock") return { type: "native_clock", style: Number(v), show_date: true, format_24: true };
  return current;
}
async function pickerHtml(app, id, current, { allowNone = false } = {}) {
  const cat = await app.catalogue.catch(() => ({ effects: [], gallery: [] }));
  const key = keyOf(current);
  const opt = (v, l) => `<option value="${esc(v)}" ${v === key ? "selected" : ""}>${esc(l)}</option>`;
  const lib = app.library;
  const clocks = (app.info.clock_styles?.length ? app.info.clock_styles : Object.keys(CLOCK_NAMES)).filter((s) => s !== "countdown" && s !== "weather");
  const ncount = Array.isArray(app.info.native_clock_styles) ? app.info.native_clock_styles.length : Number(app.info.native_clock_styles) || 9;
  let html = `<select id="${esc(id)}" style="max-width:100%">`;
  if (allowNone) html += opt("none", "Keep whatever is showing");
  if (key === "custom") html += opt("custom", `This design: ${await actionLabel(app, current)}`);
  if (lib.items.length) html += `<optgroup label="Library">${lib.items.map((i) => opt(`item:${i.id}`, (i.favorite ? "★ " : "") + i.name)).join("")}</optgroup>`;
  if (lib.playlists.length) html += `<optgroup label="Playlists">${lib.playlists.map((p) => opt(`playlist:${p.id}`, p.name)).join("")}</optgroup>`;
  html += `<optgroup label="Basics">${clocks.map((s) => opt(`clock:${s}`, `Clock (${(CLOCK_NAMES[s] || title(s)).toLowerCase()})`)).join("")}${opt("off", "Turn the panel off")}</optgroup>`;
  html += `<optgroup label="Effects">${cat.effects.map((e) => opt(`effect:${e.id}`, e.name)).join("")}</optgroup>`;
  html += `<optgroup label="Gallery">${cat.gallery.map((g) => opt(`gallery:${g.id}`, g.name)).join("")}</optgroup>`;
  html += `<optgroup label="The panel's own">${Array.from({ length: ncount }, (_, i) => opt(`nclock:${i}`, `Panel clock, style ${i + 1}`)).join("")}${Array.from(
    { length: Number(app.info.max_slot) || 30 },
    (_, i) => opt(`slot:${i + 1}`, `Stored GIF, slot ${i + 1}`),
  ).join("")}</optgroup>`;
  return html + `</select>`;
}

// ===================================================================== Library
class LibraryTab extends Tab {
  static id = "library";
  static label = "Library";
  static icon = "mdi:bookshelf";
  static noSave = true;
  constructor(app) {
    super(app);
    this.sub = "items";
    this.filter = "all";
    this.q = "";
    this.sel = null;
    this.pl = null; // playlist draft
    this.prev = {};
    app.on((what) => what === "library" && this._mounted && this._refresh());
  }
  html() {
    return `<div class="row" style="margin-top:0">${segHtml("lb_sub", [["items", "Saved designs"], ["playlists", "Playlists"]], "items")}
        <span style="flex:1"></span>
        ${this.app.isAdmin ? `<button class="sec" id="lb_export" title="Save all designs to a file"><ha-icon icon="mdi:export"></ha-icon>Export</button>
          <button class="sec" id="lb_import" title="Add designs from an exported file"><ha-icon icon="mdi:import"></ha-icon>Import</button>
          <input type="file" id="lb_file" accept=".json,application/json" class="hide">` : ""}</div>
      <div data-sub="items">
        <div class="filters" id="lb_f"></div>
        <div class="grid-thumbs" id="lb_grid" style="grid-template-columns:repeat(auto-fill,minmax(110px,1fr))"></div>
        <div class="paramsbox hide" id="lb_detail"></div>
      </div>
      <div data-sub="playlists" class="hide">
        <div class="plgrid">
          <div><div class="list" id="pl_list"></div><button class="sec" id="pl_new" style="margin-top:8px"><ha-icon icon="mdi:playlist-plus"></ha-icon>New playlist</button></div>
          <div id="pl_edit"></div>
        </div>
      </div>`;
  }
  mount() {
    wireControls(this.pane, (name, v) => {
      if (name !== "lb_sub") return;
      this.sub = v;
      this.$$("[data-sub]").forEach((s) => s.classList.toggle("hide", s.dataset.sub !== v));
      this.app.stopPreview();
      this.changed();
    });
    this.$("#lb_export")?.addEventListener("click", () => this._export());
    this.$("#lb_import")?.addEventListener("click", () => this.$("#lb_file").click());
    this.$("#lb_file")?.addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      ev.target.value = "";
      if (f) this._import(f);
    });
    this.$("#pl_new").addEventListener("click", () => this._editPlaylist(null));
    this._refresh();
  }
  show() {
    if (this.sel) this.app.previewAction({ type: "item", id: this.sel }, { label: this._item(this.sel)?.name });
  }
  async _export() {
    try {
      const data = await this.app.ws({ type: "pixel_studio/library/export" });
      if (!data.items.length) return this.app.toast("The library is empty");
      const blob = new Blob([JSON.stringify(data)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `pixel-studio-library-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    } catch {}
  }
  async _import(file) {
    let records;
    try {
      const doc = JSON.parse(await file.text());
      // A Pixel Studio export, or any file with a list of designs.
      records = Array.isArray(doc) ? doc : doc.items || doc.designs || doc.data?.items || doc.data?.designs;
      if (!Array.isArray(records)) throw new Error();
    } catch {
      return this.app.toast("That file has no designs Pixel Studio can read", true);
    }
    // Send in batches that stay well under the websocket message limit.
    let added = 0, skipped = 0, batch = [], size = 0;
    const flush = async () => {
      if (!batch.length) return;
      const r = await this.app.ws({ type: "pixel_studio/library/import", items: batch });
      added += r.added;
      skipped += r.skipped;
      batch = [];
      size = 0;
    };
    try {
      for (const rec of records) {
        const n = JSON.stringify(rec).length;
        if (batch.length && (size + n > 1_000_000 || batch.length >= 50)) await flush();
        batch.push(rec);
        size += n;
      }
      await flush();
    } catch {
      return;
    }
    this.app.toast(added ? `Imported ${added} design${added > 1 ? "s" : ""}${skipped ? `, skipped ${skipped}` : ""}` : "Nothing new to import");
  }
  _item(id) {
    return this.app.library.items.find((i) => i.id === id);
  }
  _refresh() {
    const items = this.app.library.items;
    if (this.sel && !this._item(this.sel)) this.sel = null;
    // filters
    const types = [...new Set(items.map(itemType))];
    const fs = [["all", "All", items.length], ["fav", "★ Favourites", items.filter((i) => i.favorite).length], ...types.map((t) => [t, TYPE_LABELS[t] || t, items.filter((i) => itemType(i) === t).length])];
    if (!fs.some(([k]) => k === this.filter)) this.filter = "all";
    this.$("#lb_f").innerHTML =
      fs.map(([k, l, n]) => `<button class="fchip ${k === this.filter ? "on" : ""}" data-f="${k}">${esc(l)}<span class="n">${n}</span></button>`).join("") +
      `<input type="search" id="lb_q" placeholder="Search…" value="${esc(this.q)}" style="margin-left:auto;width:150px">`;
    this.$("#lb_f").onclick = (ev) => {
      const b = ev.target.closest("[data-f]");
      if (!b) return;
      this.filter = b.dataset.f;
      this._refresh();
    };
    this.$("#lb_q").oninput = (ev) => {
      this.q = ev.target.value.toLowerCase();
      this._grid();
    };
    this._grid();
    this._detail();
    this._plList();
    if (this.pl) {
      const saved = this.pl.id && this.app.library.playlists.find((p) => p.id === this.pl.id);
      if (this.pl.id && !saved) this.pl = null;
      this._plEditor();
    }
    this.changed();
  }
  _grid() {
    const list = this.app.library.items
      .filter((i) => this.filter === "all" || (this.filter === "fav" ? i.favorite : itemType(i) === this.filter))
      .filter((i) => !this.q || i.name.toLowerCase().includes(this.q))
      .sort((a, b) => (b.favorite - a.favorite) || String(b.updated || "").localeCompare(String(a.updated || "")));
    const grid = this.$("#lb_grid");
    if (!this.app.library.items.length) {
      grid.innerHTML = `<div class="empty" style="grid-column:1/-1"><ha-icon icon="mdi:bookmark-outline"></ha-icon>Nothing saved yet.<br>
        Make something in any tab and press <b>Save</b>. It lands here, ready for playlists and the schedule.</div>`;
      return;
    }
    if (!list.length) {
      grid.innerHTML = `<div class="empty" style="grid-column:1/-1">No matches.</div>`;
      return;
    }
    grid.innerHTML = list
      .map(
        (i) => `<button class="tile ${i.id === this.sel ? "on" : ""}" data-id="${i.id}"><canvas></canvas>
        <div class="corner">${i.favorite ? `<span class="tag" style="background:rgba(255,193,7,.9);color:#000">★</span>` : ""}<span class="tag"><ha-icon icon="${TYPE_ICONS[itemType(i)] || "mdi:circle"}" style="--mdc-icon-size:11px"></ha-icon></span></div>
        <div class="t" style="font-size:12px">${esc(i.name)}</div></button>`,
      )
      .join("");
    grid.querySelectorAll(".tile").forEach((tile) => {
      const item = this._item(tile.dataset.id);
      const canvas = tile.querySelector("canvas");
      const iw = item.w || this.app.size.w;
      const ih = item.h || this.app.size.h;
      const g = thumb(canvas, item.thumb, iw, ih);
      let stop = null;
      tile.addEventListener("mouseenter", async () => {
        const res = await this._prev(item);
        if (res?.frames?.length > 1 && tile.matches(":hover")) stop = animate(g, res.frames, res.durations, { w: res.w, h: res.h });
      });
      tile.addEventListener("mouseleave", () => {
        stop?.();
        g.set(item.thumb, iw, ih);
      });
      tile.addEventListener("click", () => this._select(item.id));
      tile.addEventListener("dblclick", () => this.app.play({ type: "item", id: item.id }, null, item.name));
    });
  }
  _prev(item) {
    const k = `${item.id}:${item.updated}`;
    if (!this.prev[k])
      this.prev[k] = this.app
        .ws({ type: "pixel_studio/preview_action", action: { type: "item", id: item.id }, frames: 24 }, { quiet: true })
        .catch(() => null);
    return this.prev[k];
  }
  _select(id) {
    this.sel = id;
    this.$$("#lb_grid .tile").forEach((t) => t.classList.toggle("on", t.dataset.id === id));
    this._detail();
    const item = this._item(id);
    this.app.previewAction({ type: "item", id }, { label: item.name });
    this.changed();
  }
  async _detail() {
    const box = this.$("#lb_detail");
    const item = this.sel && this._item(this.sel);
    box.classList.toggle("hide", !item);
    if (!item) return;
    const t = itemType(item);
    const light = lightOf(item);
    const editable = ["picture", "animation", "effect", "text", "gallery", "clock", "live", "home", "ai", "nowplaying", "camera", "image"].includes(t);
    const admin = this.app.isAdmin;
    const info = [TYPE_LABELS[t] || t];
    if (t === "animation" && light.frame_count) info.push(`${light.frame_count} frames`);
    if (light.playback === "native") info.push("smooth GIF");
    if (t !== "item") info.push(await actionLabel(this.app, light));
    box.innerHTML = `<h3 style="gap:6px"><ha-icon icon="${TYPE_ICONS[t]}"></ha-icon>${esc(item.name)}</h3>
      <div class="hint">${esc([...new Set(info)].join(" · "))}${item.updated ? ` · saved ${new Date(item.updated).toLocaleDateString()}` : ""}</div>
      <div class="row">
        <button class="act" data-a="play"><ha-icon icon="mdi:play"></ha-icon>Show now</button>
        ${editable ? `<button class="sec" data-a="edit"><ha-icon icon="mdi:pencil-outline"></ha-icon>Open in editor</button>` : ""}
        ${admin ? `<button class="sec" data-a="fav"><ha-icon icon="${item.favorite ? "mdi:star" : "mdi:star-outline"}"></ha-icon>${item.favorite ? "Unfavourite" : "Favourite"}</button>
        <button class="sec" data-a="rename"><ha-icon icon="mdi:rename-outline"></ha-icon>Rename</button>
        <button class="sec" data-a="pl"><ha-icon icon="mdi:playlist-plus"></ha-icon>Add to playlist</button>
        <button class="sec" data-a="del" style="color:var(--error-color,#c62828)"><ha-icon icon="mdi:delete-outline"></ha-icon>Delete</button>` : ""}
      </div>
      <div class="hint">Automation: <code>pixel_studio.play</code> with <code>item: "${esc(item.name)}"</code></div>`;
    box.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => this._do(b.dataset.a, item)));
  }
  async _do(a, item) {
    const app = this.app;
    if (a === "play") return app.play({ type: "item", id: item.id }, null, item.name);
    if (a === "fav") return app.ws({ type: "pixel_studio/library/update", item_id: item.id, favorite: !item.favorite });
    if (a === "rename") {
      const r = await dialog(app.shadowRoot, { heading: "Rename", fields: [{ key: "name", label: "Name", value: item.name }], ok: "Rename" });
      if (r?.name) await app.ws({ type: "pixel_studio/library/update", item_id: item.id, name: r.name });
      return;
    }
    if (a === "del") {
      const used = app.library.playlists.filter((p) => p.steps.some((s) => s.item === item.id)).length;
      const r = await dialog(app.shadowRoot, {
        heading: `Delete "${item.name}"?`,
        body: used ? `It is also removed from ${used} playlist${used > 1 ? "s" : ""}. Schedule rules that use it stop working.` : "This cannot be undone.",
        ok: "Delete",
        danger: true,
      });
      if (r) {
        await app.ws({ type: "pixel_studio/library/delete", item_id: item.id });
        app.toast("Deleted");
      }
      return;
    }
    if (a === "pl") {
      if (!app.library.playlists.length) {
        this.pl = { id: null, name: "My playlist", steps: [{ item: item.id, seconds: 60 }], loop: true, shuffle: false };
        this._openPlaylists();
        return;
      }
      const r = await dialog(app.shadowRoot, {
        heading: `Add "${item.name}" to a playlist`,
        fields: [
          { key: "pl", label: "Playlist", type: "select", options: app.library.playlists.map((p) => [p.id, p.name]), value: app.library.playlists[0].id },
          { key: "sec", label: "Show it for (seconds)", type: "number", value: 60, min: 3, max: 86400 },
        ],
        ok: "Add",
      });
      if (!r) return;
      const p = app.library.playlists.find((x) => x.id === r.pl);
      if (!p) return;
      try {
        await app.ws({
          type: "pixel_studio/playlist/save",
          playlist_id: p.id,
          name: p.name,
          loop: p.loop,
          shuffle: p.shuffle,
          steps: [...p.steps, { item: item.id, seconds: Math.max(3, Number(r.sec) || 60) }],
        });
        app.toast(`Added to "${p.name}"`);
      } catch {}
      return;
    }
    if (a === "edit") {
      const full = await app.ws({ type: "pixel_studio/library/get", item_id: item.id });
      const act = full.action;
      if (act.type === "picture") app.openTab("draw", { frames: [act.frame], w: act.w, h: act.h, itemId: item.id, name: item.name });
      else if (act.type === "animation")
        app.openTab("draw", { frames: act.frames, durations: act.durations, w: act.w, h: act.h, playback: act.playback, itemId: item.id, name: item.name });
      else if (act.type === "effect") {
        app.openTab("effects");
        await app.tabs.effects.load(act);
      } else if (act.type === "ai") {
        app.openTab("ai");
        app.tabs.ai.load(act);
      } else if (act.type === "nowplaying") {
        app.openTab("nowplaying");
        app.tabs.nowplaying.load(act);
      } else if (act.type === "camera" || act.type === "image") {
        app.openTab("camera");
        app.tabs.camera.load(act);
      } else if (act.type === "text") {
        app.openTab("text");
        app.tabs.text.load(act);
      } else if (act.type === "clock" || act.type === "live") {
        app.openTab("clock");
        app.tabs.clock.load(act);
      } else if (act.type === "home") {
        app.openTab("home");
        app.tabs.home.load(act);
      } else if (act.type === "gallery") {
        app.openTab("gallery");
        await app.tabs.gallery.load(act);
      }
    }
  }
  _openPlaylists() {
    this.sub = "playlists";
    ui.setSeg(this.pane, "lb_sub", "playlists");
    this.$$("[data-sub]").forEach((s) => s.classList.toggle("hide", s.dataset.sub !== "playlists"));
    this._plList();
    this._plEditor();
    this.changed();
  }

  // ---- playlists
  _plList() {
    const list = this.$("#pl_list");
    const pls = this.app.library.playlists;
    list.innerHTML = pls.length
      ? pls
          .map((p) => {
            const total = p.steps.reduce((a, s) => a + s.seconds, 0);
            return `<div class="li ${this.pl?.id === p.id ? "on" : ""}" data-id="${p.id}" style="cursor:pointer">
            <ha-icon icon="mdi:playlist-play"></ha-icon><div class="grow"><div class="t">${esc(p.name)}</div>
            <div class="d">${p.steps.length} step${p.steps.length === 1 ? "" : "s"} · ${fmtSeconds(total)}${p.loop ? " · loops" : ""}${p.shuffle ? " · shuffle" : ""}</div></div></div>`;
          })
          .join("")
      : `<div class="hint">No playlists yet.</div>`;
    list.querySelectorAll(".li").forEach((li) => li.addEventListener("click", () => this._editPlaylist(li.dataset.id)));
  }
  _editPlaylist(id) {
    const p = id && this.app.library.playlists.find((x) => x.id === id);
    this.pl = p ? clone(p) : { id: null, name: "New playlist", steps: [], loop: true, shuffle: false };
    this.plDirty = !p;
    this._plList();
    this._plEditor();
    this.changed();
  }
  _plEditor() {
    const box = this.$("#pl_edit");
    const pl = this.pl;
    if (!pl) {
      box.innerHTML = `<div class="empty"><ha-icon icon="mdi:playlist-music-outline"></ha-icon>A playlist plays saved designs one after another,<br>for example fire, then the clock, then a cat, round and round.</div>`;
      return;
    }
    const items = this.app.library.items;
    const admin = this.app.isAdmin;
    const total = pl.steps.reduce((a, s) => a + Number(s.seconds || 0), 0);
    box.innerHTML = `<div class="row" style="margin-top:0"><input type="text" id="pl_name" value="${esc(pl.name)}" maxlength="80" style="flex:1;font-size:16px">
        ${this.plDirty ? `<span class="tag" style="background:var(--warning-color,#ef6c00)">unsaved</span>` : ""}</div>
      <div class="list" id="pl_steps">${
        pl.steps.length
          ? pl.steps
              .map((s, i) => {
                const it = items.find((x) => x.id === s.item);
                return `<div class="li" data-i="${i}"><canvas></canvas><div class="grow"><div class="t">${esc(it?.name || "Missing item")}</div>
              <div class="d">${it ? TYPE_LABELS[itemType(it)] || itemType(it) : ""}</div></div>
              <input type="number" data-sec="${i}" value="${s.seconds}" min="3" max="86400" title="seconds" style="width:80px"><span class="lbl">s</span>
              <button class="iconbtn small ghost" data-up="${i}" title="Earlier"><ha-icon icon="mdi:chevron-up"></ha-icon></button>
              <button class="iconbtn small ghost" data-dn="${i}" title="Later"><ha-icon icon="mdi:chevron-down"></ha-icon></button>
              <button class="iconbtn small ghost" data-rm="${i}" title="Remove"><ha-icon icon="mdi:close"></ha-icon></button></div>`;
              })
              .join("")
          : `<div class="hint">Add saved designs below.</div>`
      }</div>
      ${
        items.length
          ? `<div class="row"><select id="pl_add" style="flex:1;max-width:320px">${items.map((i) => `<option value="${i.id}">${esc(i.name)}</option>`).join("")}</select>
             <input type="number" id="pl_addsec" value="60" min="3" max="86400"><span class="lbl">s</span>
             <button class="sec" id="pl_addbtn"><ha-icon icon="mdi:plus"></ha-icon>Add</button></div>`
          : `<div class="hint">Save some designs first with any tab's Save button.</div>`
      }
      <div class="row"><label><input type="checkbox" id="pl_loop" ${pl.loop ? "checked" : ""}> Loop</label>
        <label><input type="checkbox" id="pl_shuffle" ${pl.shuffle ? "checked" : ""}> Shuffle</label>
        <span class="hint">One round: ${fmtSeconds(total)}</span></div>
      ${
        admin
          ? `<div class="row"><button class="act" id="pl_save" ${pl.steps.length ? "" : "disabled"}><ha-icon icon="mdi:content-save-outline"></ha-icon>Save</button>
        ${pl.id ? `<button class="sec" id="pl_del" style="color:var(--error-color,#c62828)"><ha-icon icon="mdi:delete-outline"></ha-icon>Delete</button>` : ""}</div>`
          : ""
      }`;
    box.querySelectorAll("#pl_steps .li").forEach((li) => {
      const s = pl.steps[Number(li.dataset.i)];
      const it = items.find((x) => x.id === s.item);
      thumb(li.querySelector("canvas"), it?.thumb, it?.w || this.app.size.w, it?.h || this.app.size.h);
    });
    const dirty = () => {
      this.plDirty = true;
      this._plEditor();
      this.changed();
    };
    box.querySelector("#pl_name").addEventListener("change", (ev) => {
      pl.name = ev.target.value;
      dirty();
    });
    box.querySelectorAll("[data-sec]").forEach((inp) =>
      inp.addEventListener("change", () => {
        pl.steps[Number(inp.dataset.sec)].seconds = Math.max(3, Number(inp.value) || 60);
        dirty();
      }),
    );
    const move = (i, d) => {
      const j = i + d;
      if (j < 0 || j >= pl.steps.length) return;
      [pl.steps[i], pl.steps[j]] = [pl.steps[j], pl.steps[i]];
      dirty();
    };
    box.querySelectorAll("[data-up]").forEach((b) => b.addEventListener("click", () => move(Number(b.dataset.up), -1)));
    box.querySelectorAll("[data-dn]").forEach((b) => b.addEventListener("click", () => move(Number(b.dataset.dn), 1)));
    box.querySelectorAll("[data-rm]").forEach((b) =>
      b.addEventListener("click", () => {
        pl.steps.splice(Number(b.dataset.rm), 1);
        dirty();
      }),
    );
    box.querySelector("#pl_addbtn")?.addEventListener("click", () => {
      pl.steps.push({ item: box.querySelector("#pl_add").value, seconds: Math.max(3, Number(box.querySelector("#pl_addsec").value) || 60) });
      dirty();
    });
    box.querySelector("#pl_loop").addEventListener("change", (ev) => {
      pl.loop = ev.target.checked;
      dirty();
    });
    box.querySelector("#pl_shuffle").addEventListener("change", (ev) => {
      pl.shuffle = ev.target.checked;
      dirty();
    });
    box.querySelector("#pl_save")?.addEventListener("click", async () => {
      try {
        const r = await this.app.ws({ type: "pixel_studio/playlist/save", name: pl.name, steps: pl.steps, loop: pl.loop, shuffle: pl.shuffle, ...(pl.id ? { playlist_id: pl.id } : {}) });
        pl.id = r.playlist_id;
        this.plDirty = false;
        this.app.toast(`Playlist "${pl.name}" saved`);
        this.changed();
      } catch {}
    });
    box.querySelector("#pl_del")?.addEventListener("click", async () => {
      const r = await dialog(this.app.shadowRoot, { heading: `Delete playlist "${pl.name}"?`, body: "The designs in it are kept.", ok: "Delete", danger: true });
      if (!r) return;
      await this.app.ws({ type: "pixel_studio/playlist/delete", playlist_id: pl.id });
      this.pl = null;
      this.app.toast("Playlist deleted");
    });
  }
  action() {
    if (this.sub === "playlists") return this.pl?.id ? { type: "playlist", id: this.pl.id } : null;
    return this.sel ? { type: "item", id: this.sel } : null;
  }
  describe() {
    if (this.sub === "playlists") return this.pl ? `Playlist · ${this.pl.name}${this.plDirty ? " (saved version)" : ""}` : "";
    return this._item(this.sel)?.name || "";
  }
  get emptyText() {
    return this.sub === "playlists" ? "Save the playlist to play it" : "Pick a saved design";
  }
}

// ==================================================================== Schedule
function parseWhen(v) {
  const m = /^\s*(sunrise|sunset)\s*(?:([+-])\s*(\d+))?\s*$/i.exec(v || "");
  if (m) return { kind: m[1].toLowerCase(), offset: (m[2] === "-" ? -1 : 1) * Number(m[3] || 0), time: "" };
  return { kind: "time", offset: 0, time: v || "18:00" };
}
function fmtWhen(w) {
  if (w.kind === "time") return w.time;
  return w.offset ? `${w.kind}${w.offset > 0 ? "+" : "-"}${Math.abs(w.offset)}` : w.kind;
}
function whenLabel(v) {
  const w = parseWhen(v);
  if (w.kind === "time") return w.time;
  return `${title(w.kind)}${w.offset ? ` ${w.offset > 0 ? "+" : "−"}${Math.abs(w.offset)} min` : ""}`;
}
function daysLabel(days) {
  const d = [...days].sort();
  if (d.length === 7) return "Every day";
  if (d.join() === "0,1,2,3,4") return "Weekdays";
  if (d.join() === "5,6") return "Weekends";
  return d.map((x) => DAYS[x]).join(", ");
}

class ScheduleTab extends Tab {
  static id = "schedule";
  static label = "Schedule";
  static icon = "mdi:calendar-clock";
  static dock = false;
  constructor(app) {
    super(app);
    this.draft = null;
    this.dirty = false;
    this.editing = null; // index or "new"
    this.timeline = debounce(() => this._timeline(), 250);
    app.on((what) => {
      if (!this._mounted) return;
      if (what === "schedule" && !this.dirty) this._load();
      else if (what === "schedule") this._status();
      if (what === "library") this._rules();
    });
  }
  html() {
    return `<div class="schedbox" id="sc_head" style="margin-bottom:14px"></div>
      <div id="sc_tl"></div>
      <div class="row" style="justify-content:space-between;margin-top:16px"><h3 style="margin:0">Rules <span class="hint" style="font-weight:400">(the first matching rule wins)</span></h3>
        ${this.app.isAdmin ? `<button class="sec" id="sc_add"><ha-icon icon="mdi:plus"></ha-icon>Add rule</button>` : ""}</div>
      <div class="list" id="sc_rules"></div>
      <div id="sc_editor"></div>
      <h3>Outside the rules</h3>
      <div class="field"><label>Show</label><div id="sc_fb"></div></div>
      <div class="dock hide" id="sc_savebar" style="margin:16px -16px -16px;position:sticky;bottom:0">
        <div class="grow"><ha-icon icon="mdi:content-save-alert-outline"></ha-icon> Unsaved changes</div>
        <button class="sec" id="sc_discard">Discard</button><button class="act" id="sc_save"><ha-icon icon="mdi:content-save-outline"></ha-icon>Save schedule</button>
      </div>`;
  }
  mount() {
    this.$("#sc_add")?.addEventListener("click", () => this._edit("new"));
    this.$("#sc_discard").addEventListener("click", () => {
      this.dirty = false;
      this.editing = null;
      this._load();
    });
    this.$("#sc_save").addEventListener("click", () => this._save());
    this._load();
  }
  show() {
    this.app.stopPreview();
    this._timeline();
  }
  _load() {
    const sc = this.app.schedule;
    if (!sc) {
      this.$("#sc_head").innerHTML = "Loading…";
      return;
    }
    this.draft = clone(sc.config);
    this.dirty = false;
    this._status();
    this._rules();
    this._fallback();
    this._timeline();
    this._savebar();
  }
  _setDirty() {
    this.dirty = true;
    this._savebar();
    this._rules();
    this.timeline();
  }
  _savebar() {
    this.$("#sc_savebar").classList.toggle("hide", !this.dirty);
  }
  _status() {
    const sc = this.app.schedule;
    const st = sc.status || {};
    const on = sc.config.enabled;
    const fmt = (iso) => (iso ? new Date(iso).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "");
    this.$("#sc_head").innerHTML = `<label class="switch"><input type="checkbox" id="sc_on" ${on ? "checked" : ""} ${this.app.isAdmin ? "" : "disabled"}><span></span></label>
      <div class="grow"><b>${on ? "Schedule is on" : "Schedule is off"}</b><br><span class="muted">${
        st.active ? `Now: ${esc(st.active)} until ${fmt(st.until)}` : "No rule right now"
      }${st.next ? ` · next: ${esc(st.next)} ${fmt(st.next_at)}` : ""}</span></div>
      ${on ? `<button class="sec" id="sc_resume" title="Apply the current rule again (after a manual show)"><ha-icon icon="mdi:play-pause"></ha-icon>Resume</button>` : ""}`;
    this.$("#sc_on").addEventListener("change", (ev) => {
      if (this.dirty) {
        this.draft.enabled = ev.target.checked;
        this._save();
      } else this.app.setScheduleEnabled(ev.target.checked);
    });
    this.$("#sc_resume")?.addEventListener("click", () => this.app.ws({ type: "pixel_studio/schedule/resume" }).then(() => this.app.toast("Schedule resumed")).catch(() => {}));
  }
  async _rules() {
    if (!this.draft) return;
    const box = this.$("#sc_rules");
    const rules = this.draft.rules;
    const admin = this.app.isAdmin;
    if (!rules.length) {
      box.innerHTML = `<div class="empty"><ha-icon icon="mdi:calendar-plus"></ha-icon>No rules yet. A rule says <i>what</i> to show and <i>when</i>,
        for example "Fire, every day from sunset to 23:00".</div>`;
      return;
    }
    const labels = await Promise.all(rules.map((r) => actionLabel(this.app, r.action)));
    box.innerHTML = rules
      .map(
        (r, i) => `<div class="li ${r.enabled ? "" : "off"} ${this.editing === i ? "on" : ""}" data-i="${i}">
        <span class="swatch" style="background:${RULE_COLORS[i % RULE_COLORS.length]}"></span>
        ${admin ? `<label class="switch" title="Rule on/off"><input type="checkbox" data-en="${i}" ${r.enabled ? "checked" : ""}><span></span></label>` : ""}
        <div class="grow"><div class="t">${esc(r.name)}</div><div class="d">${esc(this._deviceName(r.panel))} · ${esc(daysLabel(r.days))} · ${esc(whenLabel(r.start))} → ${esc(whenLabel(r.end))} · ${esc(labels[i])}${r.brightness ? ` · ${r.brightness}%` : ""}</div></div>
        ${
          admin
            ? `<button class="iconbtn small ghost" data-up="${i}" title="Higher priority"><ha-icon icon="mdi:chevron-up"></ha-icon></button>
        <button class="iconbtn small ghost" data-dn="${i}" title="Lower priority"><ha-icon icon="mdi:chevron-down"></ha-icon></button>
        <button class="iconbtn small ghost" data-ed="${i}" title="Edit"><ha-icon icon="mdi:pencil-outline"></ha-icon></button>
        <button class="iconbtn small ghost" data-rm="${i}" title="Delete"><ha-icon icon="mdi:delete-outline"></ha-icon></button>`
            : ""
        }</div>`,
      )
      .join("");
    const move = (i, d) => {
      const j = i + d;
      if (j < 0 || j >= rules.length) return;
      [rules[i], rules[j]] = [rules[j], rules[i]];
      this.editing = null;
      this.$("#sc_editor").innerHTML = "";
      this._setDirty();
    };
    box.querySelectorAll("[data-en]").forEach((c) =>
      c.addEventListener("change", () => {
        rules[Number(c.dataset.en)].enabled = c.checked;
        this._setDirty();
      }),
    );
    box.querySelectorAll("[data-up]").forEach((b) => b.addEventListener("click", () => move(Number(b.dataset.up), -1)));
    box.querySelectorAll("[data-dn]").forEach((b) => b.addEventListener("click", () => move(Number(b.dataset.dn), 1)));
    box.querySelectorAll("[data-ed]").forEach((b) => b.addEventListener("click", () => this._edit(Number(b.dataset.ed))));
    box.querySelectorAll("[data-rm]").forEach((b) =>
      b.addEventListener("click", async () => {
        const i = Number(b.dataset.rm);
        const r = await dialog(this.app.shadowRoot, { heading: `Delete rule "${rules[i].name}"?`, ok: "Delete", danger: true });
        if (!r) return;
        rules.splice(i, 1);
        this.editing = null;
        this.$("#sc_editor").innerHTML = "";
        this._setDirty();
      }),
    );
  }
  _deviceName(address) {
    if (!address) return "All devices";
    return this.app.info.panels.find((p) => p.address.toUpperCase() === address.toUpperCase())?.name || address;
  }
  _deviceOptions(address) {
    const known = this.app.info.panels.map((p) => p.address);
    const mine = known.find((a) => a.toUpperCase() === (address || "").toUpperCase()) || address || "";
    if (mine && !known.includes(mine)) known.push(mine); // a device that is away now: keep the choice
    return ["", ...known].map((a) => `<option value="${esc(a)}" ${a === mine ? "selected" : ""}>${esc(this._deviceName(a))}</option>`).join("");
  }
  async _fallback() {
    const box = this.$("#sc_fb");
    box.innerHTML = (await pickerHtml(this.app, "sc_fbsel", this.draft.fallback, { allowNone: true })) +
      `<div class="hint" style="margin-top:4px">When no rule applies. "Keep whatever is showing" leaves the panel alone.</div>`;
    const sel = box.querySelector("select");
    sel.disabled = !this.app.isAdmin;
    sel.addEventListener("change", () => {
      this.draft.fallback = actionFromKey(sel.value, this.draft.fallback);
      this._setDirty();
    });
  }
  async _edit(index) {
    const isNew = index === "new";
    const rule = isNew
      ? { id: null, name: "", enabled: true, days: [0, 1, 2, 3, 4, 5, 6], start: "sunset", end: "23:00", action: { type: "clock", style: "big", hours_color: "white", minutes_color: "yellow" }, brightness: null, panel: this.app.target }
      : clone(this.draft.rules[index]);
    this.editing = index;
    this._rules();
    const box = this.$("#sc_editor");
    const timeEditor = (key) => {
      const w = parseWhen(rule[key]);
      return `<div class="row" style="margin:0" data-when="${key}">${segHtml(`sc_${key}k`, [["time", "Time"], ["sunrise", "Sunrise"], ["sunset", "Sunset"]], w.kind)}
        <input type="time" data-t value="${esc(w.kind === "time" ? w.time : "18:00")}" class="${w.kind === "time" ? "" : "hide"}">
        <span class="${w.kind === "time" ? "hide" : ""}" data-o><input type="number" value="${w.offset}" step="5" min="-720" max="720" style="width:80px"> <span class="lbl">min (− before, + after)</span></span></div>`;
    };
    box.innerHTML = `<div class="paramsbox"><h3>${isNew ? "New rule" : "Edit rule"}</h3>
      <div class="field"><label>Name</label><input type="text" id="se_name" value="${esc(rule.name)}" placeholder="e.g. Evening tree" maxlength="80"></div>
      <div class="field"><label>Device</label><div><select id="se_panel">${this._deviceOptions(rule.panel)}</select>
        <div class="hint" style="margin-top:4px">"All devices" leaves a device alone while its status board is on.</div></div></div>
      <div class="field"><label>Days</label><div><div class="chips" id="se_days">${DAYS.map((d, i) => `<button class="fchip ${rule.days.includes(i) ? "on" : ""}" data-d="${i}">${d}</button>`).join("")}</div>
        <div class="row" style="margin:6px 0 0"><button class="link" data-p="all">Every day</button>·<button class="link" data-p="wd">Weekdays</button>·<button class="link" data-p="we">Weekends</button></div></div></div>
      <div class="field"><label>From</label>${timeEditor("start")}</div>
      <div class="field"><label>Until</label>${timeEditor("end")}</div>
      <div class="field"><label>Show</label><div>${await pickerHtml(this.app, "se_action", rule.action)}
        <div class="hint" style="margin-top:4px">Your own designs appear here once saved to the library.</div></div></div>
      <div class="field"><label>Brightness</label><div class="row" style="margin:0"><label><input type="checkbox" id="se_bon" ${rule.brightness ? "checked" : ""}> Set to</label>
        ${rangeHtml("se_br", { min: 1, max: 100, value: rule.brightness || 60, unit: "%" })}</div></div>
      <div class="hint" id="se_err" style="color:var(--error-color,#c62828)"></div>
      <div class="row"><button class="act" id="se_ok">${isNew ? "Add rule" : "Apply"}</button><button class="sec" id="se_cancel">Cancel</button>
        <span class="hint">Then press <b>Save schedule</b>.</span></div></div>`;
    box.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const days = new Set(rule.days);
    const paintDays = () => box.querySelectorAll("[data-d]").forEach((b) => b.classList.toggle("on", days.has(Number(b.dataset.d))));
    box.querySelectorAll("[data-d]").forEach((b) =>
      b.addEventListener("click", () => {
        const d = Number(b.dataset.d);
        days.has(d) ? days.delete(d) : days.add(d);
        paintDays();
      }),
    );
    box.querySelectorAll("[data-p]").forEach((b) =>
      b.addEventListener("click", () => {
        days.clear();
        ({ all: [0, 1, 2, 3, 4, 5, 6], wd: [0, 1, 2, 3, 4], we: [5, 6] })[b.dataset.p].forEach((d) => days.add(d));
        paintDays();
      }),
    );
    const kinds = { start: parseWhen(rule.start).kind, end: parseWhen(rule.end).kind };
    wireControls(box, (name, v) => {
      const key = name === "sc_startk" ? "start" : name === "sc_endk" ? "end" : null;
      if (!key) return;
      kinds[key] = v;
      const row = box.querySelector(`[data-when="${key}"]`);
      row.querySelector("[data-t]").classList.toggle("hide", v !== "time");
      row.querySelector("[data-o]").classList.toggle("hide", v === "time");
    });
    wireRange(box, "se_br", () => (box.querySelector("#se_bon").checked = true), "%");
    const read = (key) => {
      const row = box.querySelector(`[data-when="${key}"]`);
      return fmtWhen({ kind: kinds[key], time: row.querySelector("[data-t]").value, offset: Number(row.querySelector("[data-o] input").value) || 0 });
    };
    box.querySelector("#se_cancel").addEventListener("click", () => {
      this.editing = null;
      box.innerHTML = "";
      this._rules();
    });
    box.querySelector("#se_ok").addEventListener("click", async () => {
      const out = {
        ...rule,
        name: box.querySelector("#se_name").value.trim(),
        panel: box.querySelector("#se_panel").value || null,
        days: [...days].sort(),
        start: read("start"),
        end: read("end"),
        action: actionFromKey(box.querySelector("#se_action").value, rule.action),
        brightness: box.querySelector("#se_bon").checked ? Number(box.querySelector("#se_br").value) : null,
      };
      const err = !out.days.length ? "Pick at least one day." : !out.start || !out.end ? "Set both times." : out.start === out.end ? "Start and end are the same." : "";
      if (err) {
        box.querySelector("#se_err").textContent = err;
        return;
      }
      if (!out.name) out.name = await actionLabel(this.app, out.action);
      if (isNew) this.draft.rules.push(out);
      else this.draft.rules[index] = out;
      this.editing = null;
      box.innerHTML = "";
      this._setDirty();
    });
  }
  async _timeline() {
    const el = this.$("#sc_tl");
    if (!this.draft || !el) return;
    let res;
    try {
      res = await this.app.ws({ type: "pixel_studio/schedule/preview", rules: this.draft.rules.map((r) => ({ days: r.days, start: r.start, end: r.end })) }, { quiet: true });
    } catch {
      return;
    }
    const rows = DAYS.map(() => []);
    // Later rules first, so earlier (stronger) rules paint over them.
    for (let i = res.rules.length - 1; i >= 0; i--) {
      const rule = this.draft.rules[i];
      for (const [s, e] of res.rules[i].windows || []) {
        for (let d = 0; d < 7; d++) {
          const a = Math.max(s, d * 24);
          const b = Math.min(e, (d + 1) * 24);
          if (b > a) rows[d].push({ i, a: a - d * 24, b: b - d * 24, off: !rule.enabled });
        }
      }
    }
    const today = Math.floor(res.now_hours / 24);
    const nowH = res.now_hours - today * 24;
    const hhmm = (h) => `${String(Math.floor(h)).padStart(2, "0")}:${String(Math.round((h % 1) * 60)).padStart(2, "0")}`;
    el.innerHTML = `<div style="display:grid;grid-template-columns:38px 1fr;gap:3px 8px;font-size:11px;align-items:center">
      <span></span><div style="position:relative;height:14px;color:var(--secondary-text-color)">${[0, 6, 12, 18, 24]
        .map((h) => `<span style="position:absolute;left:${(h / 24) * 100}%;transform:translateX(${h === 24 ? "-100%" : h ? "-50%" : "0"})">${String(h).padStart(2, "0")}</span>`)
        .join("")}</div>
      ${rows
        .map(
          (bars, d) => `<span style="${d === today ? "font-weight:600;color:var(--primary-color)" : "color:var(--secondary-text-color)"}">${DAYS[d]}</span>
        <div style="position:relative;height:22px;border-radius:5px;background:var(--secondary-background-color);overflow:hidden">
          ${[6, 12, 18].map((h) => `<span style="position:absolute;left:${(h / 24) * 100}%;top:0;bottom:0;width:1px;background:var(--divider-color)"></span>`).join("")}
          ${bars
            .map(
              (b) => `<span data-rule="${b.i}" title="${esc(this.draft.rules[b.i].name)}: ${hhmm(b.a)} to ${hhmm(b.b)}" style="position:absolute;top:2px;bottom:2px;left:${(b.a / 24) * 100}%;width:${((b.b - b.a) / 24) * 100}%;
              background:${RULE_COLORS[b.i % RULE_COLORS.length]};opacity:${b.off ? 0.25 : 0.9};border-radius:4px;cursor:pointer"></span>`,
            )
            .join("")}
          ${d === today ? `<span style="position:absolute;left:${(nowH / 24) * 100}%;top:0;bottom:0;width:2px;background:var(--primary-text-color)" title="now"></span>` : ""}
        </div>`,
        )
        .join("")}</div>`;
    if (this.app.isAdmin) el.querySelectorAll("[data-rule]").forEach((b) => b.addEventListener("click", () => this._edit(Number(b.dataset.rule))));
  }
  async _save() {
    try {
      await this.app.ws({ type: "pixel_studio/schedule/save", config: this.draft });
      this.dirty = false;
      this._savebar();
      this.app.toast("Schedule saved");
    } catch {}
  }
}


// ==================================================================== Settings
class SettingsTab extends Tab {
  static id = "settings";
  static label = "Settings";
  static icon = "mdi:cog-outline";
  static dock = false;
  html() {
    const info = this.app.info;
    const n = info.panels.length;
    return `<h3>This page</h3>
      <div class="field"><label>Preview pace</label><label><input type="checkbox" id="st_real" ${this.app.prefs.realSpeed ? "checked" : ""}> Play previews at the panel's real frame rate</label></div>
      <div class="field"><label>Tiles</label><label><input type="checkbox" id="st_anim" ${this.app.prefs.animateTiles ? "checked" : ""}> Animate effect and gallery tiles</label></div>
      <p class="hint">Previews are drawn here in the browser and are not sent. Streamed animations reach the panel at a few frames a second over Bluetooth;
        with the first option on, the preview skips frames the same way. Smooth GIFs always preview at full speed.</p>
      <h3>Panel</h3>
      <p class="hint">Brightness, power, orientation, the panel's own clock and stored GIFs are on the <button class="link" id="st_dev">Device</button> tab.</p>
      <h3>Automations</h3>
      <p class="hint">Saved designs and playlists can be played from automations and scripts, for example:</p>
      <pre style="background:var(--secondary-background-color);padding:12px;border-radius:var(--fe-ctl-r);font-size:12px;overflow:auto">action: pixel_studio.play
data:
  item: "Evening fire"      # or playlist: "Party loop"
  duration: 3600            # seconds, optional</pre>
      <p class="hint">See Developer tools, Actions, for every <code>pixel_studio</code> action and its options.</p>
      <h3>About</h3>
      <p class="hint">Pixel Studio ${esc(info.version)} · ${n} panel${n === 1 ? "" : "s"}${n ? ` · ${info.panels.map((p) => `${esc(p.name || p.address)} (${esc(p.width ?? "?")}×${esc(p.height ?? "?")})`).join(", ")}` : ""}</p>`;
  }
  mount() {
    this.$("#st_real").addEventListener("change", (ev) => this.app.savePrefs({ realSpeed: ev.target.checked }));
    this.$("#st_anim").addEventListener("change", (ev) => {
      this.app.savePrefs({ animateTiles: ev.target.checked });
      this.app.toast("Applies when the tiles are drawn again");
    });
    this.$("#st_dev").addEventListener("click", () => this.app.openTab("device"));
  }
  show() {
    this.app.stopPreview();
  }
}

export const MANAGE_TABS = [LibraryTab, ScheduleTab, SettingsTab];
