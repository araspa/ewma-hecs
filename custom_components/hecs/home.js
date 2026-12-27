// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
// HA supplies the current user's layout. Only the visible cards receive state.
function installHecsHome() {
  if (customElements.get("hecs-home")) return;
  const css = `
:host{display:block;min-width:0;container-type:inline-size;color:var(--primary-text-color,#172334);
  font:400 1rem/1.45 var(--primary-font-family,Roboto,sans-serif);
  --sea:#006b64;--focus:#265ea9}
:host([dark]){--sea:#6cdecc;--focus:#8bc5ff}
*{box-sizing:border-box;min-width:0}
[hidden]{display:none!important}
nav,.overview,.notice{max-width:1250px;margin:auto;padding:16px 24px 0}
nav{display:flex;gap:4px;border-bottom:1px solid color-mix(in srgb,currentColor 20%,transparent)}
button{min-height:46px;color:inherit;font:inherit;font-weight:550;cursor:pointer;padding:6px 18px;
  background:none;border:none;border-bottom:3px solid transparent;overflow-wrap:anywhere;touch-action:manipulation}
button[aria-selected=true]{border-color:currentColor;color:var(--sea);font-weight:700}
button:focus-visible{outline:3px solid var(--focus);outline-offset:-3px}
@media(hover:hover){button:hover{background:color-mix(in srgb,var(--sea) 8%,transparent)}}
.overview{display:grid;grid-template-columns:1fr 1fr;align-items:start;gap:16px;padding-bottom:24px}
.notice button{color:var(--sea);text-decoration:underline}
.support{max-width:760px;margin:8px auto 24px;padding:0 16px;overflow-wrap:anywhere}
.support summary,.support a,.support button{cursor:pointer;color:var(--sea);font-weight:650;
  min-height:46px;padding:12px 0;box-sizing:border-box}
.support a{display:inline-block;text-decoration:underline}
.support summary:focus-visible,.support a:focus-visible,.support textarea:focus-visible{outline:3px solid var(--focus)}
.support p{margin:0 0 8px}
.support button{padding-inline:12px;border:1px solid;border-radius:10px;margin-bottom:12px}
.support textarea{display:block;width:100%;max-width:100%;background:inherit;color:inherit;
  font:1rem/1.45 monospace;border:1px solid;border-radius:8px;padding:10px;resize:vertical}
.support [hidden]{display:none!important}
@container(max-width:860px){
  nav,.overview,.notice{max-width:680px;padding:10px 12px 0}
  .overview{grid-template-columns:1fr;gap:12px;padding-bottom:16px}
  nav button{flex:auto;padding:6px 4px}
}
@container(max-width:400px){nav,.overview,.notice{padding-inline:4px}}
@media(forced-colors:active){button[aria-selected=true]{border-color:Highlight}}
`;
  // Safari before 16.4 cannot make a style sheet in a script: it gets a style element.
  let shared = null;
  try {
    if ("adoptedStyleSheets" in ShadowRoot.prototype && typeof CSSStyleSheet === "function") {
      shared = new CSSStyleSheet();
      shared.replaceSync(plain(css));
    }
  } catch {
    shared = null;
  }
  // What an older Safari does not know: sizes and layouts that follow the card, and
  // mixed colours. The screen's width and the nearest plain colour stand in for them.
  function plain(text) {
    if (!CSS.supports("container-type", "inline-size")) {
      text = text
        .replace(/@container ?\(max-width:860px\)/g, "@media (max-width:1200px)")
        .replace(/@container/g, "@media")
        .replace(/clamp\(([^,]+),[^,]*cq[iw],[^)]*\)/g, "$1");
    }
    if (!CSS.supports("color", "color-mix(in srgb,red,blue)")) {
      text = text.replace(
        /color-mix\(in srgb,(.+?) (\d+)%,(var\([^)]*\)|transparent)\)/g,
        (_, first, share, second) => {
          if (Number(share) > 50) return first;
          return second === "transparent" ? "#8886" : second;
        },
      );
    }
    return text;
  }
  function styles(root) {
    if (shared) {
      try {
        root.adoptedStyleSheets = [shared];
        return [];
      } catch {
        // Some embedded browsers expose the setter but reject the sheet.
      }
    }
    const element = document.createElement("style");
    element.textContent = plain(css);
    return [element];
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    return node;
  }

  const defined = (name) => !!customElements.get(name);

  function withExtras(power, extras) {
    const devices = [...(power.devices || [])];
    const reserved = ["grid", "home", "battery", "solar"];
    for (const device of extras) {
      if (
        !device?.key ||
        !device.name ||
        reserved.includes(device.key) ||
        devices.some(
          (d) =>
            d.key === device.key ||
            (device.climate && d.climate === device.climate) ||
            (device.power && d.power === device.power),
        )
      )
        continue;
      devices.push(device);
    }
    return { ...power, devices };
  }

  class HecsHome extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this.active = "overview";
      this.cards = [];
      this.request = 0;
      this.away = 0;
      this.nav = element("nav");
      this.nav.setAttribute("role", "tablist");
      this.nav.setAttribute("aria-label", "HECS views");
      this.nav.hidden = true;
      this.panels = {};
      for (const name of ["Overview", "Energy", "Cars"]) {
        const key = name.toLowerCase();
        const tab = element("button", name);
        const panel = element("div");
        tab.id = "tab-" + key;
        tab.type = "button";
        tab.setAttribute("role", "tab");
        tab.setAttribute("aria-controls", key);
        tab.addEventListener("click", () => this.select(key));
        panel.id = panel.className = key;
        panel.hidden = true;
        panel.setAttribute("role", "tabpanel");
        panel.setAttribute("aria-labelledby", tab.id);
        this.nav.append(tab);
        this.panels[key] = panel;
      }
      this.nav.addEventListener("keydown", (event) => {
        const tabs = [...this.nav.children].filter((b) => !b.hidden);
        const index = tabs.indexOf(event.target);
        const next = {
          Home: 0,
          End: tabs.length - 1,
          ArrowLeft: (index + tabs.length - 1) % tabs.length,
          ArrowRight: (index + 1) % tabs.length,
        }[event.key];
        if (!Number.isInteger(next)) return;
        event.preventDefault();
        tabs[next].focus();
        tabs[next].click();
      });
      this.notice = element("div");
      this.notice.className = "notice";
      this.message = element("span");
      this.message.setAttribute("role", "status");
      this.retry = element("button", "Try again");
      this.retry.type = "button";
      this.retry.addEventListener("click", () =>
        this.partial ? location.reload() : this.load(),
      );
      this.notice.append(this.message, this.retry);
      this.status("Waiting for Home Assistant…");
      this.shadowRoot.append(
        ...styles(this.shadowRoot),
        this.notice,
        this.nav,
        ...Object.values(this.panels),
        this.supportPanel(),
      );
    }
    // The report is requested only by an admin gesture. An open tab must
    // discard it on disconnect, navigation, user change or permission loss.
    supportPanel() {
      this.reportId = 0;
      this.support = element("details");
      this.support.className = "support";
      this.support.hidden = true;
      const title = element("summary", "Help and diagnostics");
      const privacy = element("p",
        "Create a private file for troubleshooting. It includes recent HECS warnings, " +
        "decisions, meter values, rates and 24 hours of energy readings. " +
        "It also holds the hours ahead: expected use, sun, prices and battery level. " +
        "It can reveal routines. Review before sharing privately. Nothing is uploaded.");
      this.createReport = element("button", "Prepare support report");
      this.createReport.type = "button";
      this.createReport.addEventListener("click", () => this.prepareReport());
      this.reportStatus = element("p");
      this.reportStatus.setAttribute("role", "status");
      this.file = element("a", "Download JSON");
      this.file.download = "hecs-support.json";
      // Lovelace owns the boolean card.preview flag in both editor and normal views.
      this.reportPreview = element("textarea");
      this.reportPreview.readOnly = true;
      this.reportPreview.setAttribute("aria-label", "Support report preview. Select text to copy.");
      this.reportPreview.rows = 9;
      this.file.hidden = this.reportPreview.hidden = true;
      this.support.append(title, privacy, this.createReport, this.reportStatus, this.file, this.reportPreview);
      this.support.addEventListener("toggle", () => {
        if (!this.support.open) this.discardReport();
      });
      return this.support;
    }
    discardReport() {
      ++this.reportId;
      if (this.file.hasAttribute("href")) URL.revokeObjectURL(this.file.href);
      this.file.removeAttribute("href");
      this.file.hidden = this.reportPreview.hidden = true;
      this.reportPreview.value = "";
      this.reportStatus.textContent = "";
      this.createReport.disabled = false;
    }
    async prepareReport() {
      if (!this.ha?.user?.is_admin || !this.ha.connected || !this.support.open) return;
      this.discardReport();
      const id = this.reportId;
      this.createReport.disabled = true;
      this.reportStatus.textContent = "Preparing the report…";
      let timer;
      try {
        const report = await Promise.race([
          this.ha.callWS({ type: "hecs/support" }),
          new Promise((_, reject) => {
            timer = setTimeout(() => reject(new Error("timeout")), 15000);
          }),
        ]);
        if (id !== this.reportId || !this.ha.user?.is_admin || !this.support.open) return;
        if (report?.schema !== "hecs-support/1") throw new Error("Unknown report");
        const text = JSON.stringify(report, null, 2);
        this.reportPreview.value = text;
        this.reportPreview.hidden = false;
        this.file.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
        this.file.hidden = false;
        this.reportStatus.textContent =
          "Review the snapshot below. Download the file or copy its text. " +
          "Include what happened and when. The log resets when HECS reloads.";
      } catch {
        if (id === this.reportId) this.reportStatus.textContent = this.reportPreview.hidden
          ? "Could not prepare the report. Check HECS is loaded and try again."
          : "This browser cannot download the file. Select the text below to copy it.";
      } finally {
        clearTimeout(timer);
        if (id === this.reportId) this.createReport.disabled = false;
      }
    }
    getCardSize() {
      return 14;
    }
    getGridOptions() {
      return { columns: 12, rows: "auto", min_columns: 8 };
    }
    status(message, retry = false) {
      this.notice.hidden = !message;
      // A screen reader reads out every change, even to the same words.
      if (this.message.textContent !== message)
        this.message.textContent = message;
      this.retry.hidden = !retry;
    }
    setConfig(config) {
      const extras = config.extras ?? [];
      if (!Array.isArray(extras)) throw Error("HECS extras must be a list.");
      const key = JSON.stringify(extras);
      if (key === this.key) return;
      this.key = key;
      this.extras = extras;
      if (this.page) this.select(this.active, true);
      else this.load();
    }
    connectedCallback() {
      this.load();
    }
    disconnectedCallback() {
      this.cancel();
    }
    set hass(ha) {
      const user = ha.user?.id;
      const reconnect = !this.ha?.connected && ha.connected;
      if (this.ha && this.ha.user?.id !== user) {
        this.cancel();
        this.clear();
        this.active = "overview";
      }
      const allowed = ha.connected && ha.user?.is_admin === true;
      if (!allowed && !this.support.hidden) {
        this.discardReport();
        this.support.open = false;
      }
      this.support.hidden = !allowed;
      this.ha = ha;
      this.toggleAttribute("dark", !!ha.themes?.darkMode);
      for (const card of this.cards) card.hass = ha;
      if (!ha.connected) {
        this.cancel();
        this.wait = 0;
        this.status(this.page ? "" : "Waiting for Home Assistant…");
      } else if (reconnect || (!this.page && !this.failed)) this.load();
      else if (this.page) this.follow();
    }
    // HECS stops and starts again when its options change, and then the page can
    // be another one. Home Assistant marks the entities of a stopped integration
    // "restored". Ask again shortly after the last of them has returned.
    follow() {
      const away = Object.values(this.page.compact.entities || {}).filter(
        (id) => this.ha.states[id]?.attributes?.restored,
      ).length;
      if (away < this.away && !this.pending) {
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.load(true), 2000);
      }
      this.away = away;
    }
    cancel() {
      this.discardReport();
      this.support.open = false;
      ++this.request;
      clearTimeout(this.timer);
      this.pending = false;
    }
    clear() {
      this.panels[this.active].replaceChildren();
      this.panels[this.active].hidden = true;
      this.cards = [];
      this.page = null;
      this.failed = false;
      this.nav.hidden = true;
    }
    fail(late = false) {
      this.cancel();
      this.clear();
      this.failed = true;
      // The page fetches each HECS file once. When one is missing, only a
      // refresh fetches it again, and asking the integration would not help.
      this.partial =
        late && !["hecs-power-flow", "hecs-overview"].every(defined);
      this.retry.textContent = this.partial ? "Refresh" : "Try again";
      this.status(
        this.partial
          ? "HECS could not load all its parts. Refresh this page. " +
              "In the phone app, close the app and open it again."
          : "HECS could not load. Check the integration and try again.",
        true,
      );
      // After a restart HECS starts later than the connection. Ask again after
      // 5 seconds, then less often, up to once a minute.
      this.wait = Math.min(60000, this.wait ? this.wait * 2 : 5000);
      this.timer = setTimeout(() => this.load(true), this.wait);
    }
    async load(quiet = false) {
      if (
        !this.isConnected ||
        !this.ha?.connected ||
        !this.extras ||
        this.pending
      )
        return;
      const request = ++this.request;
      this.pending = true;
      this.failed = false;
      if (!quiet) this.status(this.page ? "" : "Loading HECS…");
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.fail(true), 15000);
      try {
        const [layout] = await Promise.all([
          this.ha.callWS({ type: "hecs/home" }),
          customElements.whenDefined("hecs-power-flow"),
          customElements.whenDefined("hecs-overview"),
        ]);
        if (request !== this.request) return;
        if (!layout?.power || !layout.compact || !layout.energy)
          throw Error("Incomplete HECS layout");
        this.cancel();
        this.away = 0;
        this.status("");
        if (JSON.stringify(layout) === JSON.stringify(this.page)) return;
        // Not `this.layout`: Home Assistant writes its own `layout` on every card.
        this.page = layout;
        this.nav.lastElementChild.hidden = !layout.cars;
        this.select(
          this.active === "cars" && !layout.cars ? "overview" : this.active,
          true,
        );
        if (this.page) this.wait = 0;
      } catch {
        if (request === this.request) this.fail();
      }
    }
    select(key, refresh = false) {
      if (!this.page || (key === this.active && !refresh)) return;
      try {
        const { power, compact } = this.page;
        const configs =
          key === "overview"
            ? [withExtras(power, this.extras), compact]
            : [this.page[key]];
        const cards = configs.map((config, i) => {
          const flow = key === "overview" && !i;
          const card = element(flow ? "hecs-power-flow" : "hecs-overview");
          card.setConfig(config);
          card.hass = this.ha;
          return card;
        });
        this.panels[this.active].replaceChildren();
        this.panels[this.active].hidden = true;
        if (this.active !== key && this.support.open) {
          this.discardReport();
          this.support.open = false;
        }
        this.active = key;
        this.cards = cards;
        this.panels[key].replaceChildren(...cards);
        this.panels[key].hidden = false;
        this.nav.hidden = false;
        for (const tab of this.nav.children) {
          const selected = tab.getAttribute("aria-controls") === key;
          tab.setAttribute("aria-selected", String(selected));
          tab.tabIndex = selected ? 0 : -1;
        }
      } catch {
        this.fail();
      }
    }
  }
  customElements.define("hecs-home", HecsHome);
}

// The frontend can replace the native registry during startup, however late that
// is. Register after a while without it, and once more when it has started.
function startHecsHome(attempt = 0) {
  const started =
    document.querySelector("home-assistant")?.hass || window.loadCardHelpers;
  if (started || attempt >= 80) installHecsHome();
  if (!started)
    setTimeout(
      () => startHecsHome(attempt + 1),
      Math.min(500, 25 * (attempt + 1)),
    );
}
startHecsHome();
