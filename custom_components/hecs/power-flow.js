// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
// Live meters and HECS allocations. This card only opens Home Assistant entity dialogs.
function installPowerFlow() {
  const tag = "hecs-power-flow";
  if (customElements.get(tag)) return;
  const css = `
:host{display:block;container-type:inline-size;color:var(--primary-text-color,#172b39);
 font:400 1rem/1.35 var(--primary-font-family,Roboto,system-ui,sans-serif);--paper:var(--ha-card-background,var(--card-background-color,#fff));
 --rule:color-mix(in srgb,currentColor 18%,transparent);--muted:color-mix(in srgb,currentColor 76%,var(--paper));
 --solar:#b16b00;--grid:#7351ae;--home:#006759;--battery:#00836c;--car:#ab3971;
 --hvac:#316ab5;--water:#ad4a24;--pool:#007491;--load:#5e6f37;--appliance:#825b47}
:host([dark]){--paper:var(--ha-card-background,var(--card-background-color,#171c21));--solar:#ffc552;
 --grid:#c3acff;--home:#65e4c3;--battery:#51c6aa;--car:#ff99c4;--hvac:#8cbdf9;
 --water:#f69a7b;--pool:#65daf6;--load:#bccd91;--appliance:#e3bda6}
*{box-sizing:border-box} [hidden]{display:none!important}
article{background:var(--paper);border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--rule));
 border-radius:var(--ha-card-border-radius,16px);padding:clamp(10px,3.2cqw,20px);font-variant-numeric:tabular-nums}
header,.line{display:flex;align-items:center;justify-content:space-between;gap:8px}
header{flex-wrap:wrap} h2{flex:1;margin:0;font-weight:600;font-size:clamp(1.05rem,4.6cqw,1.35rem);line-height:1.22}
small,.stamp{font-size:.82rem;color:var(--muted)}
.stamp{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums} .alert{margin:8px 0 0;font-weight:500}
button,summary{color:inherit;cursor:pointer;font:inherit;touch-action:manipulation;background:none;border:0;padding:0;
 min-height:44px;overflow-wrap:anywhere;line-height:1.3}
button:disabled{cursor:default} button:focus-visible,summary:focus-visible{outline:3px solid var(--home);outline-offset:2px}
.map{position:relative;isolation:isolate;display:grid;direction:ltr;grid-template-columns:repeat(3,minmax(0,1fr));
 max-width:570px;margin:clamp(16px,4cqw,26px) auto;row-gap:clamp(26px,7.8cqw,46px);align-items:center}
.map.pair{grid-template-columns:repeat(2,minmax(0,1fr))}
@container(max-width:335px){h2{font-size:1rem}.stamp{font-size:.75rem}.map{row-gap:23px}}
.wires{position:absolute;width:100%;height:100%;inset:0;pointer-events:none;z-index:-1;overflow:visible}
.node{display:flex;flex-direction:column;align-items:center;text-align:center;align-self:start;
 gap:4px;width:100%;border-radius:8px;min-width:0;--tone:var(--load);font-size:clamp(.78rem,3.4cqw,.92rem)}
.node.below{flex-direction:column-reverse}
.name{font-weight:550;max-width:100%;padding:1px 3px;background:var(--paper);line-height:1.18}
.node[data-key=home] .name{background:none}
.ring{display:flex;align-items:center;justify-content:center;flex-direction:column;
 width:min(86%,122px);aspect-ratio:1;min-width:0;line-height:1.2;gap:clamp(1px,.58cqw,4px);border-radius:50%;
 background:var(--paper);border:2px solid var(--tone);
 box-shadow:inset 0 0 0 3px color-mix(in srgb,var(--tone) 7%,var(--paper))}
.node[data-key=home]{align-self:center}
.node[data-key=home] .ring{background:color-mix(in srgb,var(--home) 7%,var(--paper));width:min(92%,130px);
 border:3px solid var(--home);box-shadow:0 0 0 4px var(--paper)}
.node:hover .ring,.node:focus-visible .ring{background:color-mix(in srgb,var(--tone) 10%,var(--paper))}
.icon{width:clamp(18px,5.6cqw,29px);height:auto;color:var(--tone);flex:none}
.value{font-size:clamp(.79rem,3.6cqw,1.07rem);font-weight:650;max-width:100%;overflow-wrap:anywhere}
.context{font-size:clamp(.75rem,3.05cqw,.85rem);max-width:100%}
.value.minor{font-size:clamp(.73rem,3.1cqw,.86rem);font-weight:500}
.context:empty,.value:empty{display:none}
.node[data-key=home] .value{font-size:clamp(.88rem,4cqw,1.23rem)}
.node[data-key=home] .value.minor{font-size:.75rem}
.node.quiet .ring{border-style:dashed;border-width:1.5px}
.node.missing .ring{border-color:var(--muted)}
.more{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:0 auto 12px;gap:18px 0;max-width:570px}
.route{fill:none;stroke-linecap:round;stroke-linejoin:round}
.signal{stroke-width:4.5;stroke-dasharray:.1 38;animation:current 4s linear infinite}
@keyframes current{to{stroke-dashoffset:-38.1}}
@media(prefers-reduced-motion:reduce){.signal{animation:none;display:none}}
details{border-top:1px solid var(--rule)}
summary{color:var(--home);font-size:.94rem;font-weight:600;padding:12px 0 4px}
.line{min-height:44px;width:100%;padding:7px 0;text-align:left;border-bottom:1px solid var(--rule);font-size:.9rem}
.line b{font-weight:550;text-align:right}
.note{margin:8px 0;font-size:.88rem;color:var(--muted)}
@container(max-width:310px){.ring{width:94%}.name{font-size:.75rem}.icon{width:17px}.value.minor{font-size:.68rem}}
@media(forced-colors:active){.route{stroke:CanvasText}.signal{display:none}.arrow{fill:CanvasText}.ring{border-color:ButtonText}}
`;
  // Safari before 16.4 cannot make a style sheet in a script: it gets a style element.
  let shared = null;
  try {
    if (
      "adoptedStyleSheets" in ShadowRoot.prototype &&
      typeof CSSStyleSheet === "function"
    ) {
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
        // Some web views can construct a sheet but cannot adopt it.
      }
    }
    const element = document.createElement("style");
    element.textContent = plain(css);
    return [element];
  }
  function el(name, cls = "", label = "") {
    const e = document.createElement(name);
    e.className = cls;
    e.textContent = label;
    return e;
  }
  function svg(name, attrs) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, val] of Object.entries(attrs)) e.setAttribute(key, val);
    return e;
  }
  const symbols = {
    home: "M3 11 12 3l9 8M5 10v11h5v-7h4v7h5V10",
    solar:
      "M3 12h18l2 9H1l2-9Zm5 0-1 9m9-9 1 9M2 16h20M8 9a4 4 0 0 1 8 0M12 1v1M5 4l1 1m13-1-1 1",
    battery: "M9 2h6M6 5h12v17H6zM13 8l-3 6h4l-3 5",
    grid: "M6 22 12 2l6 20M4 7h16M2 12h20M8 17h8M4 7v2m16-2v2M2 12v2m20-2v2",
    car: "M3 10l3-6h12l3 6v9H3zM3 10h18M6 14h2m8 0h2M5 19v2m14-2v2",
    pool: "M2 14q2-3 5 0t5 0 5 0 5 0M2 20q2-3 5 0t5 0 5 0 5 0M6 12V5a2 2 0 0 1 4 0m4 7V5a2 2 0 0 1 4 0M6 9h8",
    hvac: "M12 3v18M4 7l16 10M4 17 20 7M9 4l3 3 3-3M9 20l3-3 3 3M4 10l4-1-1-4m10 14-1-4 4-1m0-4-4-1 1-4M7 19l1-4-4-1",
    water: "M12 2C8 8 5 11 5 15a7 7 0 1 0 14 0c0-4-3-7-7-13ZM9 15q0 3 3 3",
    load: "M8 3v6m8-6v6M5 9h14v3a7 7 0 0 1-14 0zM12 19v3",
    appliance: "M4 3h16v18H4zM4 8h16M7 5.5h1M8 14a4 4 0 1 0 8 0 4 4 0 0 0-8 0",
  };
  const labels = {
    home: "Home",
    grid: "Grid",
    solar: "Solar",
    battery: "Battery",
  };
  // The same words as NOT_PLUGGED in readings.py, and off.
  const disconnected = new Set([
    "off",
    "away",
    "available",
    "disconnected",
    "ev_disconnected",
    "ev_not_connected",
    "no_vehicle",
    "not_connected",
    "not_plugged_in",
    "notconnected",
    "unplugged",
    "vehicle_not_connected",
    "a",
    "a1",
    "a2",
    "nocar",
    "no_car",
  ]);
  const valid = (v) =>
    v != null &&
    !["", "none", "unknown", "unavailable"].includes(
      String(v).trim().toLowerCase(),
    );
  const num = (v) =>
    valid(v) && Number.isFinite(Number(v)) ? Number(v) : null;
  function reading(s) {
    // HECS reads a power sensor without a unit as W, and setup accepts it.
    const { unit_of_measurement: unit, device_class: kind } =
      s?.attributes || {};
    // The other units are those Home Assistant converts, as power() in readings.py.
    const scale = {
      W: 1,
      kW: 1000,
      MW: 1e6,
      GW: 1e9,
      TW: 1e12,
      mW: 0.001,
      "BTU/h": 0.29307107,
    }[unit || (kind === "power" ? "W" : "")];
    const n = num(s?.state);
    return !Number.isFinite(scale) || n === null ? null : n * scale;
  }
  function watts(s) {
    const w = reading(s);
    return w === null || w < 0 ? null : w;
  }
  const paths = [
    ["solar", "home"],
    ["grid", "home"],
    ["battery", "home"],
    ["solar", "grid"],
    ["grid", "battery"],
    ["battery", "grid"],
    ["solar", "battery"],
  ];
  const routeKey = (a, b) => "flow_" + a + "_" + (b === "home" ? "house" : b);
  const name = (x) => labels[x] || "Load";
  function sum(values) {
    return values.some((v) => v === null)
      ? null
      : values.reduce((a, b) => a + b, 0);
  }
  class HecsPowerFlow extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this.observer = new ResizeObserver(() => this.draw());
    }
    connectedCallback() {
      if (this.map) this.observe();
      if (this.ha && this.cfg) this.update();
    }
    disconnectedCallback() {
      this.observer.disconnect();
      clearTimeout(this.expiry);
    }
    getCardSize() {
      return (
        8 + Math.ceil(Math.max(0, (this.devices?.length || 0) - 5) / 3) * 3
      );
    }
    getGridOptions() {
      return { columns: 12, rows: "auto", min_columns: 8 };
    }
    setConfig(cfg) {
      if (!cfg?.entities)
        throw Error("Generate the card with HECS Get power flow card.");
      this.cfg = cfg;
      this.ids = cfg.entities;
      this.devices = cfg.devices || [];
      const keys = new Set(Object.keys(labels));
      for (const d of this.devices) {
        if (!d.key || keys.has(d.key))
          throw Error("Give each load a unique key.");
        keys.add(d.key);
      }
      this.refs = [
        ...new Set(
          [
            ...Object.values(this.ids),
            ...this.devices.flatMap((d) => [
              d.power,
              d.home_power,
              d.soc,
              d.status,
              d.tracker,
              d.plugged,
              d.temperature,
              d.climate,
            ]),
          ].filter(Boolean),
        ),
      ];
      this.build();
      if (this.ha) this.update();
    }
    set hass(ha) {
      const old = this.ha;
      this.ha = ha;
      if (!this.cfg) return;
      if (
        !old ||
        old.connected !== ha.connected ||
        old.themes?.darkMode !== ha.themes?.darkMode ||
        ["language", "time_format", "number_format"].some(
          (k) => old.locale?.[k] !== ha.locale?.[k],
        ) ||
        this.refs.some((id) => old.states[id] !== ha.states[id])
      )
        this.update();
    }
    state(id) {
      return this.ha.states[id];
    }
    fmt(v) {
      // The number style of the profile, with the same examples Home Assistant uses.
      const { language, number_format: style } = this.ha.locale || {};
      const like = {
        comma_decimal: "en-US",
        decimal_comma: "de",
        space_comma: "fr",
        quote_decimal: "de-CH",
        none: "en-US",
      };
      // Adding 0 keeps a value that rounds to zero from showing as -0.
      return new Intl.NumberFormat(
        style === "system" ? undefined : like[style] || language,
        { useGrouping: style === "none" ? false : undefined },
      ).format(Number(v.toFixed(2)) + 0);
    }
    formatPower(w) {
      return w === null
        ? "Unavailable"
        : Math.round(w) >= 1000
          ? this.fmt(w / 1000) + " kW"
          : w > 0 && w < 1
            ? "<1 W"
            : this.fmt(Math.round(w)) + " W";
    }
    percent(s) {
      const v = num(s?.state);
      return v !== null && v >= 0 && v <= 100 ? this.fmt(v) + "%" : "";
    }
    temp(s) {
      if (!s) return "";
      const t = num(s.state),
        u = s.attributes?.unit_of_measurement;
      return t !== null && ["°C", "°F", "K"].includes(u) ? this.fmt(t) + u : "";
    }
    open(id) {
      if (!this.state(id)) return;
      this.dispatchEvent(
        new CustomEvent("hass-more-info", {
          bubbles: true,
          composed: true,
          detail: { entityId: id },
        }),
      );
    }
    observe() {
      this.observer.disconnect();
      this.observer.observe(this.map);
      for (const it of this.nodes.values()) this.observer.observe(it.ring);
    }
    node(key, title, kind, cell) {
      if (!Object.prototype.hasOwnProperty.call(symbols, kind)) kind = "load";
      const button = el("button", "node");
      button.type = "button";
      button.dataset.key = key;
      button.style.setProperty("--tone", "var(--" + kind + ")");
      if (cell) {
        const noTopRow = !this.cfg.solar && this.devices.length <= 1;
        button.style.gridRow = cell[1] - Number(noTopRow);
        button.style.gridColumn = cell[0];
        if (cell[1] === 3) button.classList.add("below");
      }
      const ring = el("span", "ring"),
        label = el("span", "name", title);
      label.dir = "auto";
      const symbol = svg("svg", {
        viewBox: "0 0 24 24",
        class: "icon",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": 1.8,
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
        "aria-hidden": true,
      });
      symbol.append(svg("path", { d: symbols[kind] }));
      const context = el("span", "context"),
        value = el("span", "value");
      if (key === "home") ring.append(label);
      else button.append(label);
      ring.append(context, symbol, value);
      button.append(ring);
      const item = { key, button, ring, context, value, kind, title, cell };
      this.nodes.set(key, item);
      button.addEventListener("click", () => this.open(item.target));
      (cell ? this.map : this.more).append(button);
    }
    build() {
      this.nodes = new Map();
      this.routes = [];
      this.rows = [];
      const root = el("article"),
        header = el("header");
      this.stamp = el("span", "stamp");
      this.alert = el("p", "alert");
      this.alert.setAttribute("role", "status");
      header.append(
        el("h2", "", this.cfg.title || "Power consumption now"),
        this.stamp,
      );
      this.map = el("div", "map");
      this.more = el("div", "more");
      this.wires = svg("svg", { class: "wires", "aria-hidden": true });
      this.map.append(this.wires);
      const { solar, battery } = this.cfg;
      const n = this.devices.length;
      const pair = !n;
      if (pair) this.map.classList.add("pair");
      if (solar) this.node("solar", "Solar", "solar", [2, 1]);
      this.node("grid", "Grid", "grid", [1, 2]);
      this.node("home", "Home", "home", [2, 2]);
      if (battery) this.node("battery", "Battery", "battery", [2, 3]);
      const cells =
        n === 1
          ? [[3, 2]]
          : n === 2
            ? [
                [3, 1],
                [3, 3],
              ]
            : n === 3
              ? [
                  [3, 1],
                  [3, 2],
                  [3, 3],
                ]
              : [
                  [1, 1],
                  [3, 1],
                  [3, 2],
                  [3, 3],
                  [1, 3],
                ];
      this.devices.forEach((d, i) =>
        this.node(d.key, d.name || "Load", d.kind, cells[i]),
      );
      this.more.hidden = n <= 5;
      const details = el("details");
      details.append(
        el("summary", "", "Flow readings and sources"),
        el(
          "p",
          "note",
          "Home already includes the devices drawing power here. HECS estimates the paths between meters. " +
            // The arrows stand only beside a charge level.
            (battery && this.ids.level
              ? "On the battery, ↓ means charging and ↑ means discharging. "
              : "") +
            "Select a reading for its source or largest path.",
        ),
      );
      this.totals = el("p", "note");
      details.append(this.totals);
      const addRow = (title, id, site = false) => {
        if (!id) return;
        const b = el("button", "line"),
          v = el("b");
        b.type = "button";
        b.append(el("span", "", title), v);
        b.addEventListener("click", () => this.open(id));
        details.append(b);
        this.rows.push({ b, v, id, site });
      };
      for (const [a, b] of paths) {
        if (!this.nodes.has(a) || !this.nodes.has(b)) continue;
        this.route(a, b, a);
        addRow(
          name(a) + " to " + name(b).toLowerCase(),
          this.ids[routeKey(a, b)],
          true,
        );
      }
      addRow("Home demand", this.ids.house_power, true);
      addRow("Battery level", this.ids.level);
      for (const d of this.devices) {
        if (this.nodes.get(d.key).cell)
          this.route("home", d.key, this.nodes.get(d.key).kind);
        for (const [key, title] of [
          [
            "power",
            d.kind === "car" ? "charger reading (any location)" : "power",
          ],
          ["soc", "charge"],
          ["temperature", "temperature"],
          ["status", "status"],
        ]) {
          if (d[key]) addRow((d.name || "Device") + " " + title, d[key]);
        }
      }
      root.append(header, this.alert, this.map, this.more, details);
      this.shadowRoot.replaceChildren(...styles(this.shadowRoot), root);
      if (this.isConnected) this.observe();
    }
    route(a, b, kind) {
      const group = svg("g", {}),
        line = svg("path", { class: "route" }),
        pulse = svg("path", {
          class: "route signal",
          stroke: "var(--" + kind + ")",
        }),
        arrow = svg("path", {
          class: "arrow",
          d: "M-4 -4L4 0L-4 4Z",
          fill: "var(--" + kind + ")",
        });
      group.append(line, pulse, arrow);
      this.wires.append(group);
      this.routes.push({ a, b, group, line, pulse, arrow, kind });
    }
    draw() {
      if (!this.map?.isConnected || !this.map.clientWidth) return;
      const box = this.map.getBoundingClientRect(),
        centers = new Map();
      for (const it of this.nodes.values()) {
        if (!it.cell) continue;
        const r = it.ring.getBoundingClientRect();
        centers.set(it.key, {
          x: r.left + r.width / 2 - box.left,
          y: r.top + r.height / 2 - box.top,
          r: r.width / 2,
        });
      }
      for (const { a, b, line, pulse, arrow } of this.routes) {
        const p = centers.get(a),
          q = centers.get(b);
        let d = "M" + p.x + " " + p.y + " L" + q.x + " " + q.y;
        if (a === "solar" && b === "battery") {
          const h = centers.get("home"),
            g = centers.get("grid"),
            xx = (g.x + g.r + h.x - h.r) / 2;
          d =
            "M" +
            p.x +
            " " +
            p.y +
            " C" +
            xx +
            " " +
            p.y +
            " " +
            xx +
            " " +
            (p.y + 15) +
            " " +
            xx +
            " " +
            (p.y + p.r + 22) +
            " V" +
            (q.y - q.r - 22) +
            " C" +
            xx +
            " " +
            (q.y - 15) +
            " " +
            xx +
            " " +
            q.y +
            " " +
            q.x +
            " " +
            q.y;
        } else if (a !== "home" && b !== "home") {
          const x = (p.x + q.x) / 2 + (a === "grid" ? -4 : 0);
          d =
            "M" +
            p.x +
            " " +
            p.y +
            " C" +
            x +
            " " +
            p.y +
            " " +
            x +
            " " +
            q.y +
            " " +
            q.x +
            " " +
            q.y;
        }
        line.setAttribute("d", d);
        pulse.setAttribute("d", d);
        // Keep arrowheads clear of crossings near the grid and the left-hand loads.
        const len = line.getTotalLength();
        const fraction =
          a === "solar" && b === "battery"
            ? 0.7
            : a === "home" && q.x < p.x
              ? 0.72
              : a !== "home" && b !== "home"
                ? a === "grid"
                  ? 0.72
                  : 0.28
                : 0.5;
        const t = Math.max(1, p.r + (len - p.r - q.r) * fraction);
        const pt = line.getPointAtLength(t),
          toward = line.getPointAtLength(t + 1);
        arrow.setAttribute(
          "transform",
          "translate(" +
            pt.x +
            " " +
            pt.y +
            ") rotate(" +
            (Math.atan2(toward.y - pt.y, toward.x - pt.x) * 180) / Math.PI +
            ")",
        );
      }
    }
    display(key, value, context, target, inactive = false) {
      const it = this.nodes.get(key);
      if (!it) return;
      it.target = target;
      it.button.disabled = !this.state(target);
      it.button.classList.toggle("quiet", inactive);
      it.button.classList.toggle("missing", value === "Unavailable");
      it.value.classList.toggle("minor", value.length >= 9);
      if (it.value.textContent !== value) it.value.textContent = value;
      if (it.context.textContent !== context) it.context.textContent = context;
    }
    device(d) {
      if (this.ha.connected === false) {
        this.display(d.key, "Unavailable", "", undefined);
        return null;
      }
      const state = (key) => this.state(d[key]);
      const raw = (key) => state(key)?.state;
      const climate = state("climate"),
        plug = raw("plugged"),
        location = raw("tracker");
      // An idle meter can read a little below zero. Further below, it answers
      // but cannot be right, such as a clamp that faces the wrong way.
      const metered = reading(state("power"));
      const backwards = metered !== null && metered < -5;
      let power = metered === null || backwards ? null : Math.max(0, metered);
      let note =
        this.percent(state("soc")) || this.temp(state("temperature"));
      let reason = "";
      if (d.kind === "car") {
        const position = state("tracker");
        // Home Assistant does not tell a browser when a tracker last reported.
        // The HECS car status knows. Turned off or silent, it confirms nothing.
        const hecs = state("status")?.attributes;
        const confirmed = hecs?.home_confirmed;
        if (
          !d.tracker ||
          !/^(binary_sensor|device_tracker)\./.test(d.tracker) ||
          !valid(location) ||
          position?.attributes?.restored
        )
          reason = "Location unknown";
        else if (
          (d.tracker &&
            String(location).trim().toLowerCase() !==
              (d.tracker.startsWith("binary_sensor.") ? "on" : "home")) ||
          String(raw("status")).trim().toLowerCase() === "away"
        )
          reason = "Away";
        else if (
          confirmed === false ||
          (confirmed !== true && d.status && !valid(raw("status")))
        )
          reason = "Location unknown";
        else if (d.plugged && !valid(plug)) reason = "Plug unknown";
        else if (
          disconnected.has(
            String(plug).trim().toLowerCase().replace(/[- ]/g, "_"),
          )
        )
          // At the integration's 300 W charging threshold the plug and meter
          // disagree. Keep the raw reading in details without claiming a flow.
          reason = power >= 300 ? "Check plug" : "Unplugged";
        // A car that just came home can still show the power of the charger it
        // left. HECS counts power here only once plug and meter reported at home.
        else if (power > 0 && d.plugged && hecs?.plugged === null)
          reason = "Plug unknown";
        else if (power > 0 && d.home_power) {
          // The raw charger can report before HECS validates its latest
          // value. A previous home reading cannot confirm a different one.
          const home = watts(state("home_power"));
          if (
            home === null ||
            home === 0 ||
            Math.abs(home - power) > Math.max(5, home * 0.01)
          )
            reason = "Power unknown";
        }
      }
      if (reason) power = null;
      if (climate && valid(climate.state)) {
        const t = num(climate.attributes?.current_temperature);
        const unit = this.ha.config?.unit_system?.temperature;
        if (!note && t !== null && unit) note = this.fmt(t) + unit;
      }
      let text =
        reason || (backwards ? "Check meter" : this.formatPower(power));
      if (!d.power && !reason) {
        if (d.climate && !valid(climate?.state)) text = "Unavailable";
        else if (climate && valid(climate.state)) {
          const action = climate.attributes?.hvac_action;
          const mode = valid(action) ? action : climate.state;
          text =
            {
              cooling: "Cooling",
              heating: "Heating",
              preheating: "Preheating",
              defrosting: "Defrosting",
              drying: "Drying",
              auto: "Auto",
              heat_cool: "Auto",
              heat: "Heat mode",
              cool: "Cool mode",
              off: "Off",
              idle: "Idle",
              dry: "Dry",
              fan: "Fan",
              fan_only: "Fan",
            }[mode] || "Climate";
        } else if (
          d.status?.startsWith("binary_sensor.") &&
          valid(raw("status"))
        )
          text = raw("status") === "on" ? "Running" : "Idle";
        else text = "No meter";
      }
      this.display(
        d.key,
        text,
        note,
        reason
          ? d.soc || d.status || d.plugged || d.power
          : d.power || d.temperature || d.status || d.soc,
        power === 0 || !!reason,
      );
      return power;
    }
    update() {
      this.toggleAttribute("dark", !!this.ha.themes?.darkMode);
      const house = this.state(this.ids.house_power),
        attrs = house?.attributes || {};
      const snapshot = attrs.flow_power_kw;
      const time = attrs.flow_sample_time;
      const age = Date.now() - Date.parse(time);
      const stale = Number.isFinite(age) && age >= 300000;
      const modern = [
        "flow_power_kw",
        "flow_power_valid",
        "flow_sample_time",
      ].some((key) => Object.prototype.hasOwnProperty.call(attrs, key));
      const required = ["grid_in", "grid_out"];
      if (this.cfg.solar) required.push("solar");
      if (this.cfg.battery) required.push("battery_in", "battery_out");
      const invalid =
        modern &&
        (attrs.flow_power_valid !== true ||
          !Number.isFinite(age) ||
          age < -60000 ||
          required.some(
            (key) => !Number.isFinite(snapshot?.[key]) || snapshot[key] < 0,
          ));
      clearTimeout(this.expiry);
      if (this.isConnected && !stale && Number.isFinite(age))
        this.expiry = setTimeout(
          () => this.update(),
          Math.min(300000, 300010 - age),
        );
      const offline = this.ha.connected === false;
      const block = offline || stale || invalid || watts(house) === null;
      const flow = (a, b) =>
        block ? null : watts(this.state(this.ids[routeKey(a, b)]));
      const amount = (key, parts) => {
        if (block) return null;
        if (snapshot != null) {
          const n = num(snapshot[key]);
          return n === null || n < 0 ? null : n * 1000;
        }
        return sum(
          parts
            .filter(([a, b]) => this.nodes.has(a) && this.nodes.has(b))
            .map(([a, b]) => flow(a, b)),
        );
      };
      const into = (key) => paths.filter((p) => p[1] === key),
        out = (key) => paths.filter((p) => p[0] === key);
      const gridIn = amount("grid_in", out("grid")),
        gridOut = amount("grid_out", into("grid"));
      const charge = amount("battery_in", into("battery")),
        drain = amount("battery_out", out("battery"));
      const sun = amount("solar", out("solar"));
      const level = offline ? "" : this.percent(this.state(this.ids.level));
      this.display(
        "home",
        this.formatPower(block ? null : watts(house)),
        "",
        this.ids.house_power,
      );
      this.totals.textContent = [
        "Grid import " + this.formatPower(gridIn),
        "export " + this.formatPower(gridOut),
        ...(this.cfg.battery
          ? [
              "Battery charging " + this.formatPower(charge),
              "discharging " + this.formatPower(drain),
            ]
          : []),
      ].join(" · ");
      // The totals are attributes of the home sensor, whose own history shows
      // only home use. Open the path that carries most of a total instead.
      const largest = (parts) =>
        parts
          .map(([a, b]) => ({
            id: this.ids[routeKey(a, b)],
            w: flow(a, b) ?? 0,
          }))
          .filter(({ id }) => this.state(id))
          .reduce((best, path) => (path.w > best.w ? path : best), {
            id: this.ids.house_power,
            w: -1,
          }).id;
      this.display(
        "solar",
        this.formatPower(sun),
        "",
        largest(out("solar")),
        sun === 0,
      );
      const dual = (key, one, two, first, second, extra, id) => {
        let top = extra,
          text = "Unavailable";
        if (one !== null && two !== null) {
          if (one > 0 && two > 0) {
            top = first + " " + this.formatPower(one);
            text = second + " " + this.formatPower(two);
          } else {
            const dir = one > 0 ? first : two > 0 ? second : "Idle";
            text = this.formatPower(Math.max(one, two));
            if (extra) text = (one > 0 ? "↓ " : two > 0 ? "↑ " : "") + text;
            else top = dir;
          }
        }
        this.display(key, text, top, id, one === 0 && two === 0);
        const node = this.nodes.get(key);
        if (node)
          node.button.setAttribute(
            "aria-label",
            [
              node.title,
              extra,
              one === null || two === null
                ? "Unavailable"
                : first +
                  " " +
                  this.formatPower(one) +
                  ", " +
                  second +
                  " " +
                  this.formatPower(two),
            ]
              .filter(Boolean)
              .join(", "),
          );
      };
      dual(
        "grid",
        gridIn,
        gridOut,
        "Import",
        "Export",
        "",
        largest(gridOut > 0 ? into("grid") : out("grid")),
      );
      dual(
        "battery",
        charge,
        drain,
        "Charging",
        "Discharging",
        level,
        this.ids.level ||
          largest(charge > 0 ? into("battery") : out("battery")),
      );
      const deviceWatts = new Map(
        this.devices.map((d) => [d.key, this.device(d)]),
      );
      // Readings on separate phases or different reporting cycles need not
      // match the allocation. Keep both totals, flag differences beyond rounding.
      const differs = (meter, parts) => {
        const estimate = sum(
          parts
            .filter(([a, b]) => this.nodes.has(a) && this.nodes.has(b))
            .map(([a, b]) => flow(a, b)),
        );
        return (
          estimate !== null &&
          Math.abs(meter - estimate) > Math.max(5, meter * 0.01)
        );
      };
      const unmatched =
        !block &&
        modern &&
        (differs(gridIn, out("grid")) ||
          differs(gridOut, into("grid")) ||
          differs(watts(house), into("home")) ||
          (this.cfg.solar && differs(sun, out("solar"))) ||
          (this.cfg.battery &&
            (differs(charge, into("battery")) ||
              differs(drain, out("battery")))));
      let partial = false;
      for (const r of this.routes) {
        const sub = r.a === "home";
        const w = block ? null : sub ? deviceWatts.get(r.b) : flow(r.a, r.b);
        const active = w !== null && w > 0;
        if (w === null && !sub) partial = true;
        const visible = sub || active || r.b === "home";
        r.group.style.visibility = visible ? "visible" : "hidden";
        r.arrow.style.visibility = active ? "visible" : "hidden";
        r.line.setAttribute(
          "stroke",
          active ? "var(--" + r.kind + ")" : "var(--rule)",
        );
        r.line.setAttribute(
          "stroke-width",
          active ? String(1.6 + Math.min(2.4, w / 1600)) : "1.4",
        );
        r.line.setAttribute("opacity", active ? ".76" : "1");
        r.pulse.style.display = active ? "" : "none";
      }
      for (const row of this.rows) {
        const st = this.state(row.id);
        row.b.disabled = !st;
        const u = st?.attributes?.unit_of_measurement;
        row.v.textContent =
          offline || (row.site && block) || !valid(st?.state)
            ? "Unavailable"
            : this.ha.formatEntityState
              ? this.ha.formatEntityState(st)
              : st.state + (u ? " " + u : "");
      }
      this.alert.textContent = offline
        ? "Disconnected. Waiting for Home Assistant."
        : !this.ids.house_power
          ? "The HECS sensor House usage now is turned off. Turn it on, then refresh this page or generate the card again."
          : stale
            ? "The last HECS update looks at least five minutes old. If HECS is running, check the clock on this device."
            : age < -60000
              ? "The clock on this device is behind Home Assistant. Check the time on both."
              : block
                ? "Waiting for valid site readings."
                : partial
                  ? "Some flow readings are unavailable."
                  : unmatched
                    ? "Estimated paths differ from meter totals."
                    : "";
      this.alert.hidden = !this.alert.textContent;
      // Without a clock style in the profile the language decides.
      const { language, time_format: style } = this.ha.locale || {};
      this.stamp.textContent =
        time && Number.isFinite(age) && !invalid
          ? "HECS " +
            new Intl.DateTimeFormat(language, {
              hour: "2-digit",
              minute: "2-digit",
              hourCycle:
                style === "system"
                  ? new Intl.DateTimeFormat(undefined, {
                      hour: "numeric",
                    }).resolvedOptions().hourCycle
                  : { 12: "h12", 24: "h23" }[style],
              timeZone: this.ha.config?.time_zone,
            }).format(new Date(time))
          : "";
    }
  }
  customElements.define(tag, HecsPowerFlow);
}
// The frontend can replace the native registry during startup, however late that
// is. Register after a while without it, and once more when it has started.
function startPowerFlow(attempt = 0) {
  const app = document.querySelector("home-assistant");
  const started =
    location.protocol === "about:" || app?.hass || window.loadCardHelpers;
  if (started || attempt >= 80) installPowerFlow();
  if (!started)
    setTimeout(
      () => startPowerFlow(attempt + 1),
      Math.min(500, 25 * (attempt + 1)),
    );
}
startPowerFlow();
