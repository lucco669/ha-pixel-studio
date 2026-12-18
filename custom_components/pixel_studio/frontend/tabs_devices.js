// Pixel Studio: Devices tab. Every Bluetooth adapter and proxy, its free connection slots,
// and every device each of them hears: which ones Pixel Studio drives, can add, or will support.
const V = new URL(import.meta.url).search;
const ui = await import(new URL(`./ui.js${V}`, import.meta.url).href);
const { Tab, esc } = ui;

const STATUS = {
  added: ["In Pixel Studio", "ok"],
  supported: ["Supported", "go"],
  in_use: ["Used by another integration", "warn"],
  planned: ["Recognised, driver planned", "plan"],
  other: ["Another integration", "dim"],
  unknown: ["Unknown", "dim"],
};
const FILTERS = [
  ["mine", "Supported"],
  ["named", "All named"],
  ["everything", "Everything"],
];

function bars(rssi) {
  const n = rssi == null ? 0 : rssi > -60 ? 4 : rssi > -70 ? 3 : rssi > -80 ? 2 : rssi > -90 ? 1 : 0;
  return `<span class="bars" title="${rssi ?? "?"} dBm">${[1, 2, 3, 4].map((i) => `<i class="${i <= n ? "on" : ""}" style="height:${i * 3 + 2}px"></i>`).join("")}</span>`;
}
const age = (s) => (s == null ? "" : s < 2 ? "now" : s < 60 ? `${Math.round(s)} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : "long ago");

const CSS = `
.dv-scanners{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px;margin-bottom:6px}
.dv-sc{border:1px solid var(--divider-color,#3334);border-radius:12px;padding:8px 10px;font-size:13px}
.dv-sc b{display:block;font-size:14px;margin-bottom:2px}
.dv-sc .muted{opacity:.65}
.dv-slot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:3px;background:var(--divider-color,#8884)}
.dv-slot.used{background:var(--primary-color,#03a9f4)}
.dv-list{display:flex;flex-direction:column;gap:8px}
.dv-dev{border:1px solid var(--divider-color,#3334);border-radius:12px;padding:10px 12px;display:grid;grid-template-columns:1fr auto;gap:6px 10px;align-items:start}
.dv-dev .nm{font-weight:600}
.dv-dev .sub{font-size:12px;opacity:.7}
.dv-dev .heard{grid-column:1 / -1;display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px}
.dv-dev .heard span.src{opacity:.85}
.dv-dev .btns{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.badge{display:inline-block;font-size:11px;border-radius:999px;padding:1px 8px;margin-left:6px;vertical-align:1px;border:1px solid currentColor}
.badge.ok{color:var(--success-color,#2e7d32)}.badge.go{color:var(--primary-color,#03a9f4)}
.badge.warn{color:var(--warning-color,#ef6c00)}.badge.plan{color:#8e6bd8}.badge.dim{opacity:.55}
.bars{display:inline-flex;align-items:flex-end;gap:1px;margin-right:4px;vertical-align:-1px}
.bars i{display:block;width:3px;background:var(--divider-color,#8885);border-radius:1px}
.bars i.on{background:var(--primary-text-color,#222)}
.dv-best{font-weight:600}
`;

export class DevicesTab extends Tab {
  static id = "devices";
  static label = "Devices";
  static icon = "mdi:bluetooth-connect";
  static dock = false;
  constructor(app) {
    super(app);
    this.filter = "mine";
    this.data = null;
    this.busy = new Set();
  }
  html() {
    return `<style>${CSS}</style>
      <h3>Bluetooth adapters and proxies</h3>
      <p class="hint" style="margin-top:0">Each one hears devices near it. Proxies with free slots can hold a connection; every streaming device takes one slot.</p>
      <div class="dv-scanners" id="dv_sc"><div class="hint">Looking…</div></div>
      <h3>Devices in range</h3>
      <div class="filters" id="dv_f">${FILTERS.map(([v, l]) => `<button class="fchip ${v === this.filter ? "on" : ""}" data-f="${v}">${l}</button>`).join("")}</div>
      <div class="dv-list" id="dv_list"></div>
      <h3>What Pixel Studio drives</h3>
      <div id="dv_fam" class="hint"></div>`;
  }
  mount() {
    this.$("#dv_f").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-f]");
      if (!b) return;
      this.filter = b.dataset.f;
      this.$$("#dv_f .fchip").forEach((x) => x.classList.toggle("on", x === b));
      this.refresh();
    });
    this.$("#dv_list").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-op]");
      if (b) this._op(b.dataset.op, b.dataset.addr);
    });
    this.refresh();
  }
  show() {
    this.app.stopPreview?.();
    this.refresh();
    clearInterval(this._t);
    this._t = setInterval(() => this.refresh(), 5000);
  }
  hide() {
    clearInterval(this._t);
    this._t = null;
  }
  async refresh() {
    try {
      this.data = await this.app.ws({ type: "pixel_studio/devices", everything: this.filter === "everything" }, { quiet: true });
    } catch (e) {
      this.$("#dv_list").innerHTML = `<div class="errbar"><span>${esc(e.message || e)}</span></div>`;
      return;
    }
    this._render();
  }
  _render() {
    const d = this.data;
    const names = d.source_names || {};
    this.$("#dv_sc").innerHTML = d.scanners.length
      ? d.scanners
          .map((s) => {
            const sl = s.slots;
            const slots = sl
              ? `<div>${Array.from({ length: sl.slots }, (_, i) => `<span class="dv-slot ${i < sl.slots - sl.free ? "used" : ""}"></span>`).join("")}
                 ${sl.free} of ${sl.slots} slots free</div>${
                   sl.holders?.length ? `<div class="muted">${sl.holders.map((h) => esc(h.name || h.address)).join(", ")}</div>` : ""
                 }`
              : `<div class="muted">${s.connectable ? "local adapter" : "listens only"}</div>`;
            return `<div class="dv-sc"><b>${esc(s.name)}</b><div class="muted">${esc(s.source)} · ${s.connectable ? "can connect" : "passive"} · heard ${esc(age(s.last_detection_s))}</div>${slots}</div>`;
          })
          .join("")
      : `<div class="hint">Home Assistant has no Bluetooth adapter or proxy.</div>`;

    let list = d.devices;
    if (this.filter === "mine") list = list.filter((x) => ["added", "supported", "in_use"].includes(x.status));
    const admin = this.app.isAdmin;
    this.$("#dv_list").innerHTML = list.length
      ? list
          .map((x) => {
            const [label, cls] = STATUS[x.status] || STATUS.unknown;
            const owner = x.status === "in_use" || x.status === "other" ? (x.owner ? ` (${esc(x.owner)})` : "") : "";
            const fam = x.family_name ? `${esc(x.family_name)}${x.app && x.app !== "various" && x.app !== "varies" ? ` · app: ${esc(x.app)}` : ""}` : x.uuids?.length ? `services ${x.uuids.map((u) => esc(u.slice(4, 8))).join(", ")}` : "";
            const heard = x.transport === "group"
              ? x.link?.connected
                ? `<span>all screens connected</span>`
                : `<span class="sub">not all screens connected${x.link?.error ? ` (${esc(x.link.error)})` : ""}</span>`
              : x.transport === "wifi"
              ? x.link?.connected
                ? `<span>connected over ${esc(x.link.source || "Wi-Fi")}</span>`
                : `<span class="sub">not connected${x.link?.error ? ` (${esc(x.link.error)})` : ""}</span>`
              : x.heard.length
              ? x.heard
                  .map((h) => `<span class="${h.source === x.best ? "dv-best" : ""}">${bars(h.rssi)}<span class="src">${esc(names[h.source] || h.source)}</span> ${h.rssi ?? "?"} dBm${h.age_s != null && h.age_s > 5 ? `, ${esc(age(h.age_s))}` : ""}${h.connectable ? "" : " (listens only)"}</span>`)
                  .join("")
              : x.link?.connected
              ? `<span>connected via ${esc(names[x.link.source?.toUpperCase?.()] || x.link.source || "?")}, silent while connected</span>`
              : `<span class="sub">not heard right now</span>`;
            const busy = this.busy.has(x.address);
            const btns = [];
            if (admin && x.status === "supported") btns.push(`<button class="act" data-op="add" data-addr="${esc(x.address)}" ${busy ? "disabled" : ""}><ha-icon icon="mdi:plus"></ha-icon>Add</button>`);
            if (admin && (x.status === "supported" || x.status === "added")) btns.push(`<button class="sec" data-op="blink" data-addr="${esc(x.address)}" ${busy ? "disabled" : ""} title="Flash it so you can find it"><ha-icon icon="mdi:flash-outline"></ha-icon>Blink</button>`);
            if (x.status === "added" && !x.part_of) btns.push(`<button class="sec" data-op="open" data-addr="${esc(x.address)}"><ha-icon icon="mdi:arrow-right"></ha-icon>Open</button>`);
            return `<div class="dv-dev"><div><span class="nm">${esc(x.name || "(no name)")}</span><span class="badge ${cls}">${label}${owner}</span>
                <div class="sub">${fam ? fam + " · " : ""}${esc(x.address)}${x.connectable ? "" : " · not connectable"}${x.part_of ? ` · part of ${esc(x.part_of)}` : ""}</div></div>
              <div class="btns">${btns.join("")}</div><div class="heard">${heard}</div>${
                x.status === "in_use" ? `<div class="sub" style="grid-column:1 / -1">To move it to Pixel Studio, disable its ${esc(x.owner)} entry in Settings, Devices &amp; services; it then shows Add here.</div>` : ""
              }</div>`;
          })
          .join("")
      : `<div class="hint">${this.filter === "mine" ? "No supported device heard right now. Switch it on near a proxy, or look at All named." : "Nothing heard."}</div>`;

    this.$("#dv_fam").innerHTML =
      `Supported: ${d.drivers.map((f) => `<b>${esc(f.name)}</b> (app: ${esc(f.app)})`).join(", ")}.<br>` +
      `Recognised, driver planned: ${d.planned.map((f) => esc(f.name)).join(", ")}.`;
  }
  async _op(op, address) {
    const x = this.data?.devices.find((d) => d.address === address);
    if (!x) return;
    if (op === "open") {
      this.app.openDevice?.(address);
      return;
    }
    this.busy.add(address);
    this._render();
    try {
      if (op === "add") {
        const r = await this.app.ws({ type: "pixel_studio/devices/add", address, driver: x.family, ...(x.name ? { name: x.name } : {}) });
        this.app.toast(`Added ${r.title || x.name || address}. Reloading…`);
        setTimeout(() => location.reload(), 1200);
      } else if (op === "blink") {
        this.app.toast(`Blinking ${x.name || address}…`);
        await this.app.ws({ type: "pixel_studio/devices/identify", address, ...(x.family && x.status !== "added" ? { driver: x.family } : {}) });
        this.app.toast("Done");
      }
    } catch {
      // the toast already shows the error
    } finally {
      this.busy.delete(address);
      this._render();
    }
  }
}
