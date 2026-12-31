// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
// The component reads only the current user's HA state. Commands stay in HA controls.
// HA installs its scoped element registry during startup. Register against the
// final registry so a cold load works just as it does after opening a dashboard.
function install() {
  if (customElements.get("hecs-overview")) return;
  const css = `
:host {
  container-type:inline-size;display:block;min-width:0;
  color:var(--primary-text-color);font:400 1rem/1.48 var(--primary-font-family,Roboto,sans-serif);
  --paper:var(--ha-card-background,var(--card-background-color,#fff));
  --rule:color-mix(in srgb,currentColor 16%,transparent);
  --quiet:color-mix(in srgb,var(--primary-text-color,#172334) 77%,var(--paper));
  --sea:#006b64;--sun:#ac5800;--cell:#6450b4;--grid:#265ea9;--danger:#a63218;
  --wash:color-mix(in srgb,var(--sea) 7%,var(--paper));
  --ink:var(--primary-text-color,#172334);
}
:host([dark]){--sea:#6cdecc;--sun:#ffc066;--cell:#bfb0ff;--grid:#8bc5ff;--danger:#ffad91}
*{box-sizing:border-box;min-width:0}
[hidden]{display:none!important}
:where(button,summary,input):focus-visible{outline:3px solid var(--grid);outline-offset:2px;z-index:2}
button,summary{cursor:pointer;font:inherit;color:inherit;min-height:44px;overflow-wrap:anywhere;text-align:start;touch-action:manipulation}
button{background:none;border:0;padding:0}
button:disabled{cursor:default}
@media(hover:hover){button:hover:not(:disabled),summary:hover{background:var(--wash)}}
main{max-width:1250px;margin:auto;padding:20px 24px 36px;overflow-wrap:anywhere}
main.compact{padding:0;border:1px solid var(--rule);border-radius:14px;background:var(--paper)}
h1,h2,h3,p{margin:0}
h1{font-size:1.55rem;letter-spacing:-.025em;line-height:1.25;font-weight:600}
h2{font-size:1.18rem;line-height:1.35;font-weight:600;letter-spacing:-.01em}
h3{font-size:1rem;font-weight:550}
small,.muted,.hint{font-size:.89rem;line-height:1.45;color:var(--quiet)}
small{display:block}
header,nav,.line,.metric,.barlabel,.readout,.meter{display:flex;align-items:center;gap:12px;justify-content:space-between}
.forecast-test{display:grid;gap:10px;background:var(--wash);padding:14px;border-radius:12px;margin-block:12px}
.forecast-test .line{flex-wrap:wrap;gap:4px 10px}
.forecast-test progress{accent-color:var(--sea);width:100%;height:10px}
.forecast-test details p{margin-bottom:8px}
.forecast-errors strong{display:block;margin-top:10px;font-weight:600}
header{flex-wrap:wrap;gap:8px 16px;margin-block-end:14px}
nav{flex-wrap:wrap;justify-content:start;gap:4px;background:var(--paper);border:1px solid var(--rule);padding:4px;border-radius:13px}
nav button{padding:5px 18px;text-align:center;border-radius:9px;font-size:.95rem;font-weight:550;flex:auto}
nav [aria-pressed=true],nav [aria-pressed=true]:hover{background:var(--sea);color:var(--paper);box-shadow:inset 0 -3px 0 color-mix(in srgb,currentColor 45%,transparent)}
.stage{color:var(--sea);font-weight:600;font-size:.92rem}
.lead{border-inline-start:4px solid var(--sea);padding:2px 14px;margin:18px 0 22px}
.lead button{display:block;font-size:1.14rem;line-height:1.4;font-weight:520;min-height:0;padding:4px 0;min-block-size:32px}
.warn{border-inline-start:4px solid var(--danger);padding:10px 14px;background:color-mix(in srgb,var(--danger) 8%,var(--paper));margin-bottom:12px}
.warn button{font-weight:600;text-decoration:underline;min-height:36px}
.columns{display:grid;grid-template-columns:minmax(0, .88fr) minmax(0,1.25fr);gap:18px;align-items:start}
.twins{grid-template-columns:repeat(2,minmax(0,1fr))}
.stack{display:grid;gap:16px;align-content:start}
section{padding:20px 22px;background:var(--paper);border:1px solid var(--rule);border-radius:var(--ha-card-border-radius,16px)}
section>h2,section>.line:first-child{margin-bottom:12px}
section>small{margin:4px 0 12px}
.totals{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,128px),1fr));gap:12px 20px;margin:14px 0 18px}
.total{display:grid;gap:3px;align-content:start;padding:2px 0}
.total b{font-size:clamp(1.25rem,4cqi,1.68rem);font-weight:550;line-height:1.2;letter-spacing:-.025em}
.total b,.value,.barlabel span:last-child,td,.readout{font-variant-numeric:tabular-nums}
.metric{width:100%;min-height:48px;padding:10px 0;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,auto) 12px;gap:10px;font-size:.96rem;border-block-start:1px solid var(--rule)}
.metric .value{font-weight:550;text-align:end;max-width:20em}
.arrow{width:8px;height:8px;border-top:2px solid currentColor;border-right:2px solid currentColor;transform:rotate(45deg);color:var(--quiet)}
.wide{display:grid;grid-template-columns:1fr 12px;gap:4px 10px}
.wide .value{grid-area:2/1;text-align:start;max-width:none}
.wide .arrow{grid-area:1/2/3}
.link,summary{color:var(--sea);font-weight:550}
.link{text-decoration:underline;text-underline-offset:3px}
details{border-block-start:1px solid var(--rule)}
summary{padding:13px 0}
.bar{width:100%;padding:10px 0;display:grid;gap:7px;font-size:.96rem}
.barlabel{gap:8px}.barlabel span:last-child{font-weight:550;text-align:end}
.track{display:block;background:color-mix(in srgb,var(--ink) 10%,var(--paper));border-radius:3px;position:relative;height:10px}
.fill{display:block;background:var(--paint,var(--sea));height:100%;border-radius:3px}
.tick{position:absolute;top:-5px;bottom:-5px;width:3px;background:var(--ink);border-inline:1px solid var(--paper);box-sizing:content-box;transform:translateX(-50%)}
.picture{width:100%;display:block;position:relative;border-radius:8px;overflow:hidden}
.picture img{display:block;width:100%}
.readout{flex-wrap:wrap;padding:12px 0;gap:4px 12px}
.readout strong{font-weight:550}
table{border-collapse:collapse;width:100%;font-size:.92rem}
td,th{padding:8px 0;border-block-end:1px solid var(--rule);text-align:end;font-weight:450}
th:first-child,td:first-child{text-align:start}
thead th{font-weight:600}
caption{text-align:start;font-size:.9rem;padding:8px 0}
.interval{display:grid;grid-template-columns:44px minmax(0,1fr) 44px;align-items:center;gap:8px}
.interval button{font-size:1.25rem;border:1px solid var(--rule);border-radius:9px;text-align:center}
.interval button:disabled{opacity:.45}
input[type=range]{width:100%;min-height:44px;accent-color:var(--sea);margin:0}
.native{display:grid;gap:10px;--ha-card-box-shadow:none;--ha-card-border-width:0px}
.native>*{display:block;min-width:0;max-width:100%}
.compact header{padding:16px 16px 0}.compact .lead,.compact .warn{margin:14px 16px}.compact section{padding:0 16px 16px;border:none}
.compact .columns{grid-template-columns:1fr}
.compact h1{font-size:1.2rem}
@container (max-width:860px){.columns{grid-template-columns:1fr}main{max-width:680px;padding:16px}.columns,.stack{gap:12px}}
@container (max-width:590px){
 main{padding:12px 8px 18px}header{padding:0 6px}nav{width:100%}nav button{padding:4px 7px}
 h1{font-size:1.25rem}.lead{margin:12px 5px 16px;padding-inline:10px}.lead button{font-size:1rem}
 section{padding:16px 14px}.totals{gap:12px}.compact header{padding:14px 10px 0}
 .barlabel,.line{flex-wrap:wrap}.metric .value{max-width:10em}.wide .value{max-width:none}
 .meter{flex-wrap:wrap}.metric{font-size:.94rem}
}
@container (max-width:360px){nav{display:grid;grid-template-columns:1fr 1fr}.totals{grid-template-columns:1fr 1fr}.total b{font-size:1.1rem}.metric{gap:6px}}
section{border-radius:18px;box-shadow:0 1px 2px rgba(15,40,58,.04)}
main{--ha-card-border-radius:16px}
nav button{font-weight:500}
header>div{display:flex;align-items:center;flex-wrap:wrap;gap:0 14px}
.lead{background:var(--wash);border-radius:0 12px 12px 0;padding:12px 16px;margin:14px 0 18px}
.lead button{font-size:1.13rem}.stage{min-height:36px}
.total{padding-block:5px}
.total b{font-size:clamp(1.15rem,2.1cqi,1.65rem)}
.total.time b{font-size:1.16rem;letter-spacing:0;line-height:1.4}
.total small,.barlabel span:first-child,.meter span:first-child{font-weight:500}
.total .chev{width:9px;height:9px;display:inline-block;transform:rotate(45deg);vertical-align:middle;margin-inline-start:8px;border-top:1.8px solid currentColor;border-right:1.8px solid currentColor}
.totals{margin:8px 0 14px}
.readings{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));border-radius:12px;background:var(--wash);margin-block:12px 18px;padding:10px;gap:7px}
.readings .total{padding:4px 6px}
.readings b{font-size:clamp(1.3rem,3.3cqi,1.95rem)}
.barlabel{font-size:.96rem}
.bar{padding:12px 0}
.track{border-radius:5px}.fill{border-radius:5px}
.battery-meter{display:grid;gap:14px;width:100%;padding:12px 2px 20px;color:var(--ink)}
.battery-meter .track{height:18px}
.battery-meter .barlabel{font-weight:600}
.outcome{color:var(--sea);font-size:1.3rem;font-weight:600}
.hint{padding-block:6px 10px}
.graphic{display:block;width:100%;height:auto;max-height:90px}
.distribution{display:grid;grid-template-columns:1fr minmax(52px,1.35fr) 1.15fr;margin:14px 0 6px;gap:0}
.distribution svg{height:100%;width:100%;align-self:stretch;position:absolute;inset:0;grid-column:2/3}
.distribution{position:relative;min-height:72px}
.from,.to{display:grid;grid-auto-rows:1fr;align-items:stretch;grid-column:1}
.to{grid-column:3}
.origin,.destination{display:grid;align-content:center;padding:10px 0;line-height:1.3;font-variant-numeric:tabular-nums}
.destination{padding-inline-start:10px;border-inline-start:3px solid var(--rule)}
.origin{padding-inline-end:7px;border-inline-end:3px solid var(--tone)}
.origin b,.destination b{font-size:1.03rem;font-weight:560}
.origin small,.destination small{font-size:.91rem}
.origin b{color:var(--tone)}
.distribution .destination{position:relative}
.destination::after{content:"";width:7px;height:7px;position:absolute;right:2px;top:50%;border-top:2px solid currentColor;border-right:2px solid currentColor;transform:rotate(45deg);color:var(--quiet)}
@container(max-width:520px){.distribution{grid-template-columns:minmax(0,1fr) minmax(40px,.8fr) minmax(0,1.15fr)}.origin b,.destination b{font-size:.94rem}.destination::after{display:none}}

.phases {font-variant-numeric:tabular-nums}
.phases .line{gap:4px 12px;flex-wrap:wrap}
.phases>.line:first-child{margin-bottom:6px}
.phases h2{font-size:1.25rem}
.phases .link{font-size:.94rem}
.phase-grid{display:grid;gap:20px 28px;align-items:start;margin-bottom:16px}
.phase-grid.paired{grid-template-columns:minmax(0,1.24fr) minmax(0,1fr)}
.phase-note{font-size:.91rem;color:var(--quiet)}
.phase-list{display:grid;gap:16px;margin-top:16px}
.phase-row{display:grid;gap:8px}
.phases .phase-row .line{display:grid;grid-template-columns:1fr auto 1fr}
.phase-row .phase-value{text-align:end}
.phase-row .track{height:12px}
.phase-row .fill{background:var(--grid)}
.phase-row[data-peak] .fill{background:var(--sea)}
.phase-row[data-peak] strong{color:var(--sea)}
.phase-row[data-alert] .fill{background:var(--danger)}
.phase-row[data-alert] strong,.phase-row[data-alert] .phase-value{color:var(--danger)}
.phase-value{font-size:1.04rem;font-weight:600}
.phase-row[data-gap] .track{background:none;border:1px dashed var(--quiet)}
.phase-cars{background:var(--wash);border-radius:14px;padding:14px 16px}
.phase-car{display:grid;gap:6px}
.phase-car+.phase-car{border-top:1px solid var(--rule);margin-top:12px;padding-top:12px}
.phase-car h3{font-weight:600}
.phase-car .mapping{font-weight:550;color:var(--sea);font-size:.93rem}
.phase-car p{font-size:.95rem}
.phases details small{padding-block:3px}
.phases summary{padding-bottom:4px}
@container(max-width:860px){.phase-grid.paired{grid-template-columns:minmax(0,1fr)}}
@container(max-width:590px){
  .phase-grid{gap:14px;margin-bottom:12px}.phase-list{gap:12px;margin-top:12px}
  .phase-cars{padding:12px}.phases .phase-row .line{display:flex;gap:2px 8px}.phases h2{font-size:1.13rem}
}
@media(forced-colors:active){.phase-row .track{outline:1px solid CanvasText}.phase-row .fill{forced-color-adjust:none;background:CanvasText}}
@media(forced-colors:active){.distribution path{fill:CanvasText}}
@container(max-width:590px){
  .lead{padding:8px 12px;margin-block:10px 14px}
  .lead button{font-size:1rem}header{gap:6px 12px}
  section>h2{margin-bottom:8px}section{border-radius:14px}
  .readings{padding:5px;gap:2px;margin:6px 0 14px}.readings b{font-size:1.18rem}
  .bar{padding:8px 0}.barlabel{font-size:.9rem}.totals{grid-template-columns:1fr 1fr}
  .total.time b{font-size:1rem}.total b{font-size:1.1rem}
  summary{padding:11px 0}
}
@container(max-width:290px){.readings,.totals,nav{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){*{transition:none;animation:none}}
@media(forced-colors:active){nav [aria-pressed=true],.track,.warn{outline:2px solid CanvasText}.fill,.tick{background:Highlight;forced-color-adjust:none}}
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
          // The empty part of a bar must differ from the paper behind it.
          const grey = second === "transparent" || first === "var(--ink)";
          return grey ? "#8886" : second;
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

  // Avoid interpreting entity names, translations or sensor values as markup.
  function el(tag, cls = "", text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function wrap(tag, cls, ...children) {
    const n = el(tag, cls);
    n.append(...children.filter(Boolean));
    return n;
  }
  const div = (cls, ...children) => wrap("div", cls, ...children);
  const panel = (title, ...children) =>
    wrap("section", "", el("h2", "", title), ...children);
  const fold = (title, ...children) =>
    wrap("details", "", el("summary", "", title), ...children);
  function button(cls, label, action) {
    const n = el("button", cls, label);
    n.type = "button";
    n.addEventListener("click", action);
    return n;
  }
  const missing = (v) =>
    v == null || ["", "unknown", "unavailable"].includes(v);
  const number = (v) =>
    !missing(v) && typeof v !== "boolean" && Number.isFinite(Number(v))
      ? Number(v)
      : null;
  const flowNames = {
    flow_solar_house: "Solar to home",
    flow_solar_battery: "Solar to battery",
    flow_solar_grid: "Solar to grid",
    flow_battery_house: "Battery to home",
    flow_battery_grid: "Battery to grid",
    flow_grid_house: "Grid to home",
    flow_grid_battery: "Grid to battery",
  };

  class HecsOverview extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
    }
    setConfig(config) {
      if (!config.entities || !config.groups?.length)
        throw new Error(
          "Generate a new HECS card in Developer tools → Actions.",
        );
      this.cfg = config;
      this.ids = config.entities;
      this.mounted = false;
      if (this.ha) this.mount();
    }
    set hass(hass) {
      const old = this.ha;
      this.ha = hass;
      if (!this.cfg) return;
      if (
        !this.mounted ||
        this.hasPhases(old) !== this.hasPhases(hass) ||
        old?.user?.id !== hass.user?.id ||
        old?.config?.time_zone !== hass.config?.time_zone ||
        ["language", "time_format", "number_format"].some(
          (k) => old?.locale?.[k] !== hass.locale?.[k],
        )
      ) {
        this.mount();
      } else {
        this.colours();
        for (const card of this.nativeCards) card.hass = hass;
        if (
          old.connected !== hass.connected ||
          Object.values(this.ids).some(
            (id) => old.states[id] !== hass.states[id],
          )
        )
          this.refresh();
      }
    }
    connectedCallback() {
      if (this.mounted) this.refresh();
    }
    disconnectedCallback() {
      clearTimeout(this.expiry);
      clearTimeout(this.phaseExpiry);
    }
    colours() {
      this.toggleAttribute("dark", !!this.ha.themes?.darkMode);
    }
    getCardSize() {
      return 10;
    }
    state(key) {
      return this.ha.states[this.ids[key]];
    }
    raw(key) {
      return this.state(key)?.state;
    }
    known(key) {
      return !missing(this.raw(key));
    }
    attr(key) {
      return this.state(key)?.attributes || {};
    }
    updated(key) {
      if (key !== "plan") return this.state(key)?.last_updated;
      // Home Assistant gives a picture a new token every five minutes, which
      // moves last_updated. Its state is the time it was drawn.
      return this.known(key) ? this.raw(key) : null;
    }
    value(key) {
      const s = this.state(key);
      if (missing(s?.state)) return "Unavailable";
      if (s.attributes.device_class === "timestamp")
        return this.time(s.state, true);
      return this.ha.formatEntityState(s);
    }
    fmt(v, precision = 2) {
      if (number(v) === null) return "Unavailable";
      // The number style of the profile, with the same examples Home Assistant uses.
      const { language, number_format: style } = this.ha.locale || {};
      const like = {
        comma_decimal: "en-US",
        decimal_comma: "de",
        space_comma: "fr",
        quote_decimal: "de-CH",
        none: "en-US",
      };
      const numbers = new Intl.NumberFormat(
        style === "system" ? undefined : like[style] || language,
        {
          maximumFractionDigits: precision,
          useGrouping: style === "none" ? false : undefined,
        },
      );
      // What rounds to zero is zero, with no minus sign.
      const zero = numbers.format(0);
      return numbers.format(Math.abs(v)) === zero ? zero : numbers.format(v);
    }
    time(stamp, day = false) {
      if (!stamp || !Number.isFinite(Date.parse(stamp))) return "Unavailable";
      // Without a clock style in the profile the language decides.
      const { language, time_format: style } = this.ha.locale || {};
      return new Intl.DateTimeFormat(language, {
        timeZone: this.ha.config.time_zone,
        hourCycle:
          style === "system"
            ? new Intl.DateTimeFormat(undefined, {
                hour: "numeric",
              }).resolvedOptions().hourCycle
            : { 12: "h12", 24: "h23" }[style],
        hour: "2-digit",
        minute: "2-digit",
        ...(day ? { weekday: "short", day: "numeric", month: "short" } : {}),
      }).format(new Date(stamp));
    }
    open(key) {
      if (!this.state(key)) return;
      this.dispatchEvent(
        new CustomEvent("hass-more-info", {
          bubbles: true,
          composed: true,
          detail: { entityId: this.ids[key] },
        }),
      );
    }
    onData(fn) {
      this.jobs.push(fn);
    }
    refresh() {
      for (const fn of this.jobs) fn();
    }
    source(key, cls, text) {
      const b = button(cls, text, () => this.open(key));
      this.onData(() => {
        b.disabled = !this.state(key);
        const stamp = this.updated(key);
        b.title = stamp
          ? this.ids[key] + " · Updated " + this.time(stamp, true)
          : "Entity unavailable. Check the integration or regenerate this card.";
      });
      return b;
    }
    total(key, label) {
      if (!this.ids[key]) return null;
      const b = this.source(
        key,
        key === "next_price_change" ? "total time" : "total",
      );
      const v = el("b");
      const name = el("small", "", label);
      name.append(el("span", "chev"));
      b.append(name, v);
      this.onData(() => (v.textContent = this.value(key)));
      return b;
    }
    row(key, label, when = []) {
      if (!this.ids[key]) return null;
      const b = this.source(key, "metric"),
        name = el("span"),
        v = el("span", "value");
      b.append(name, v, el("span", "arrow"));
      this.onData(() => {
        b.hidden = !this.visible(when);
        name.textContent =
          (typeof label === "function" ? label() : label) ||
          {
            grid_charging: "Allow grid charging",
            battery_export: "Allow battery exports",
            protect_peak: "Protect against peak prices",
          }[key] ||
          this.attr(key).friendly_name?.replace(/^HECS /i, "") ||
          this.ids[key];
        v.textContent = this.ids[key].startsWith("button.")
          ? "Review"
          : this.value(key);
        b.classList.toggle(
          "wide",
          v.textContent.length > 19 ||
            name.textContent.length + v.textContent.length > 36,
        );
      });
      return b;
    }
    visible(conditions) {
      return conditions.every((c) => {
        const v = this.ha.states[c.entity]?.state;
        if (c.condition === "numeric_state")
          return number(v) !== null && Number(v) > c.above;
        if (c.condition !== "state") return false;
        const values = c.state ?? c.state_not;
        const matches = Array.isArray(values)
          ? values.includes(v)
          : values === v;
        return c.state != null ? matches : !matches;
      });
    }
    native(configs) {
      const target = div("native");
      if (!configs.length) return null;
      const generation = this.generation;
      const load = async () => {
        try {
          const helpers = await window.loadCardHelpers();
          if (generation !== this.generation) return;
          const cards = configs.map((config) => {
            const { visibility, grid_options, ...card } = config;
            const elem = helpers.createCardElement(
              visibility
                ? { type: "conditional", conditions: visibility, card }
                : card,
            );
            elem.hass = this.ha;
            return elem;
          });
          target.replaceChildren(...cards);
          this.nativeCards.push(...cards);
        } catch {
          target.replaceChildren(
            el("p", "", "Home Assistant could not load this section."),
            button("link", "Try again", load),
          );
        }
      };
      load();
      return target;
    }
    mount() {
      this.mounted = true;
      this.colours();
      this.generation = (this.generation || 0) + 1;
      this.jobs = [];
      this.nativeCards = [];
      const page = this.cfg.page;
      const compact = page === "control";
      const tabs =
        page === "cars" ? ["Charging"] : ["Now", "Costs", "Devices", "Control"];
      if (
        page !== "cars" &&
        !this.hasPhases(this.ha) &&
        !this.cfg.groups.some((g) => this.category(g) === "Devices")
      )
        tabs.splice(2, 1);
      const store = [
        "hecs",
        this.ha.user?.id,
        location.pathname,
        page,
        this.ids.stage,
      ].join(":");
      let current;
      try {
        current = sessionStorage.getItem(store);
      } catch {}
      if (!tabs.includes(current)) current = tabs[0];
      const main = el("main", compact ? "compact" : "");
      const mode = this.ids.stage
        ? this.source("stage", "stage")
        : el("span", "stage");
      const title = el(
        "h1",
        "",
        page === "cars" ? "Car charging" : compact ? "HECS" : "Energy",
      );
      const nav = el("nav");
      nav.setAttribute("aria-label", "Energy sections");
      const body = el("div");
      const buttons = tabs.map((tab) => button("", tab, () => select(tab)));
      nav.append(...buttons);
      const heading = wrap(
        "header",
        "",
        div("", title, mode),
        tabs.length > 1 ? nav : null,
      );
      const fault = div("warn");
      fault.setAttribute("role", "status");
      const message = el("p");
      fault.append(message);
      if (this.ids.health)
        fault.append(this.source("health", "", "Check health"));
      const why = button("", "", () =>
        this.open(
          this.raw("control_test") === "running"
            ? "control_test"
            : this.raw("stepped_aside") === "on"
              ? "stepped_aside"
              : "why",
        ),
      );
      const detail = el("small");
      const critical = div("");
      const lead = div("lead", why, detail, critical);
      const update = () => {
        const state = this.raw("stage");
        const off = this.ha.connected === false;
        const test = this.raw("control_test") === "running";
        const paused = this.raw("stepped_aside") === "on";
        const warning = this.attr("health").problems;
        const problem = Array.isArray(warning) ? warning.join(" ") : "";
        // An entity the owner turned off has no state. It is no fault while
        // another one still reports, and the picture then dates the plan.
        const beat = ["stage", "health", "why"].find((k) => this.state(k));
        const silent = !beat || !this.known(beat);
        const reason = this.state("why");
        // A reason that was lost holds the time of the loss, not of the plan.
        const stamp = this.known("why")
          ? reason.last_reported || reason.last_updated
          : this.updated("plan");
        const remaining = Date.parse(stamp) + 15 * 60000 - Date.now();
        clearTimeout(this.expiry);
        if (this.isConnected && remaining > 0)
          this.expiry = setTimeout(update, Math.min(remaining + 1, 15 * 60000));
        message.textContent = [
          off && "Disconnected. Showing last known readings.",
          remaining <= 0 &&
            "Plan data looks over 15 minutes old. Check HECS and the clock on this device before acting.",
          silent &&
            "HECS is not reporting. Check the integration.",
          problem ||
            (this.raw("problem") === "on" ? "HECS needs your attention." : ""),
        ]
          .filter(Boolean)
          .join(" ");
        fault.hidden = !message.textContent;
        const needs = test
          ? "stop_test"
          : paused
            ? "take_back"
            : this.known("trial_ends")
              ? "end_trial"
              : "";
        const action =
          !off &&
          needs &&
          this.state(needs) &&
          this.raw(needs) !== "unavailable"
            ? needs
            : "";
        if (critical.dataset.key !== action) {
          critical.dataset.key = action;
          const label = {
            stop_test: "Review stop test",
            take_back: "Review control handback",
            end_trial: "Review end trial",
          };
          critical.replaceChildren(
            ...(action
              ? [button("link", label[needs], () => this.open(needs))]
              : []),
          );
        }
        mode.textContent = test
          ? "Battery test running"
          : paused
            ? "Battery control paused"
            : state === "watching"
              ? "Watch only"
              : this.known("stage")
                ? this.value("stage")
                : this.ids.stage
                  ? "Mode unavailable"
                  : "";
        mode.hidden = !mode.textContent;
        why.disabled = !this.state("why") && !test && !paused;
        why.textContent = test
          ? "The test can send battery commands even with Control off."
          : paused
            ? "HECS has stepped aside from battery control."
            : this.known("why")
              ? this.raw("why")
              : !this.ids.why
                ? ""
                : this.state("why") || silent
                  ? "Waiting for a plan"
                  : "Plan and reason unavailable. It may be turned off in Home Assistant.";
        why.hidden = !why.textContent;
        const help = test
          ? this.attr("control_test").pending_trial
            ? "Stop the test to cancel the pending 24-hour trial."
            : "Use Stop test to finish early."
          : paused
            ? "Review the inverter before taking control back."
            : state === "watching"
              ? "Targets and limits are saved for planning. HECS will not operate devices."
              : state === "learning"
                ? "Learning your routine. Automatic control is off."
                : state === "ready"
                  ? "Ready when you are. Automatic control is off."
                  : state === "control"
                    ? "Automatic control is on."
                    : "";
        detail.textContent = [
          help,
          stamp
            ? "Plan updated " +
              this.time(stamp, true) +
              " · " +
              this.ha.config.time_zone.replace(/_/g, " ")
            : "",
        ]
          .filter(Boolean)
          .join(" ");
        lead.hidden =
          (page === "cars" && !test && !paused && state !== "watching") ||
          (why.hidden && !detail.textContent);
      };
      const headerJobs = this.jobs.slice();
      const select = (tab) => {
        clearTimeout(this.phaseExpiry);
        this.generation++;
        this.jobs = headerJobs.slice();
        this.nativeCards = [];
        this.onData(update);
        buttons.forEach((b, n) =>
          b.setAttribute("aria-pressed", String(tabs[n] === tab)),
        );
        try {
          sessionStorage.setItem(store, tab);
        } catch {}
        body.replaceChildren(
          tab === "Now"
            ? this.now()
            : tab === "Charging"
              ? this.charging()
              : this.groupPage(tab),
        );
        body.setAttribute("aria-label", tab);
        body.setAttribute("role", "region");
        this.refresh();
      };
      main.append(heading, fault, lead, body);
      this.shadowRoot.replaceChildren(...styles(this.shadowRoot), main);
      select(current);
    }
    category(group) {
      switch (group.icon) {
        case "mdi:piggy-bank":
        case "mdi:scale-balance":
        case "mdi:cash-check":
        case "mdi:calendar-sync":
          return "Costs";
        case "mdi:car-electric":
        case "mdi:power-plug":
        case "mdi:washing-machine":
        case "mdi:home-thermometer-outline":
          return "Devices";
        case "mdi:tune":
        case "mdi:school":
        case "mdi:shield-check":
          return "Control";
        default:
          return "Now";
      }
    }
    group(icon) {
      return this.cfg.groups.find((g) => g.icon === "mdi:" + icon);
    }
    rows(group, except = []) {
      return (
        group?.items
          .filter((i) => i.key && !except.includes(i.key))
          .map((i) => this.row(i.key, null, i.when)) || []
      );
    }
    bar(key, label, colour) {
      const n = this.source(key, "bar");
      const v = el("span");
      const fill = el("span", "fill");
      fill.style.setProperty("--paint", "var(--" + colour + ")");
      n.append(
        wrap("span", "barlabel", el("span", "", label), v),
        wrap("span", "track", fill),
      );
      return {
        n,
        show: (amount, max, text) => {
          n.hidden = amount === null;
          v.textContent = text;
          fill.style.width =
            (max > 0 ? Math.min(100, Math.max(0, (100 * amount) / max)) : 0) +
            "%";
        },
      };
    }
    // The width of each ribbon represents its share of the displayed power.
    // The adjacent native buttons provide the same readings in text.
    routes(links) {
      const chart = el("div", "distribution");
      const figure = document.createElementNS(
        "http://www.w3.org/2000/svg",
        "svg",
      );
      figure.setAttribute("viewBox", "0 0 128 100");
      figure.setAttribute("preserveAspectRatio", "none");
      figure.setAttribute("aria-hidden", "true");
      const from = div("from");
      const destinations = div("to");
      const levels = links.map(({ key }) => this.source(key, "destination"));
      const sourceNames = {
        solar: "Solar",
        grid: "Grid",
        battery: "Battery",
        house: "Home",
      };
      const tones = { solar: "sun", grid: "grid", battery: "cell" };
      const totals = {};
      for (const { source } of links) {
        if (!totals[source]) {
          totals[source] = el("div", "origin");
          totals[source].style.setProperty(
            "--tone",
            "var(--" + tones[source] + ")",
          );
          from.append(totals[source]);
        }
      }
      destinations.append(...levels);
      chart.append(from, figure, destinations);
      let last = "";
      this.onData(() => {
        const values = links.map(({ key }) => {
          const v = number(this.raw(key));
          const factor = { kW: 1, W: 0.001, MW: 1000 }[
            this.attr(key).unit_of_measurement
          ];
          return v !== null && factor ? v * factor : null;
        });
        const signature = JSON.stringify(values);
        if (last === signature) return;
        last = signature;
        const sum = values.reduce(
          (total, v) => (v > 0.05 ? total + v : total),
          0,
        );
        chart.hidden = !sum;
        const count = values.filter((v) => v > 0.05).length;
        const sources = Object.keys(totals).filter((source) =>
          links.some((l, i) => l.source === source && values[i] > 0.05),
        );
        for (const [s, n] of Object.entries(totals))
          n.hidden = !sources.includes(s);
        const power = (v) => this.fmt(v, 3) + " kW";
        const positions = {};
        let y = 0;
        const scale =
          sum > 0
            ? Math.min(
                54 / sum,
                54 / (Math.max(count, 1) * Math.max(...values)),
              )
            : 0;
        for (const source of sources) {
          const amount = links.reduce(
            (t, l, i) =>
              l.source === source && values[i] > 0.05 ? t + values[i] : t,
            0,
          );
          totals[source].replaceChildren(
            el("small", "", sourceNames[source]),
            el("b", "", power(amount)),
          );
          positions[source] =
            (100 * (y + 0.5)) / sources.length - (amount * scale) / 2;
          y++;
        }
        figure.replaceChildren();
        let row = 0;
        links.forEach(({ source, target }, i) => {
          const v = values[i],
            n = levels[i];
          n.hidden = !(v > 0.05);
          if (n.hidden) return;
          n.setAttribute(
            "aria-label",
            sourceNames[source] + " to " + sourceNames[target] + " " + power(v),
          );
          n.replaceChildren(
            el(
              "small",
              "",
              sources.length > 1
                ? sourceNames[source] + " to " + sourceNames[target]
                : "To " + sourceNames[target].toLowerCase(),
            ),
            el("b", "", power(v)),
          );
          const start = positions[source],
            size = v * scale;
          const end = ((row + 0.5) * 100) / count - size / 2;
          const path = document.createElementNS(figure.namespaceURI, "path");
          path.setAttribute(
            "d",
            "M0 " +
              start +
              " C60 " +
              start +
              " 64 " +
              end +
              " 128 " +
              end +
              " v" +
              size +
              " C64 " +
              (end + size) +
              " 60 " +
              (start + size) +
              " 0 " +
              (start + size) +
              "Z",
          );
          path.setAttribute("fill", "var(--" + tones[source] + ")");
          path.setAttribute("opacity", ".8");
          figure.append(path);
          positions[source] += size;
          row++;
        });
      });
      return chart;
    }
    flows() {
      const keys = Object.keys(flowNames).filter((k) => this.ids[k]);
      if (!keys.length) return null;
      const links = keys.map((key) => ({
        key,
        source: key.split("_")[1],
        target: key.split("_")[2],
      }));
      // A flow this home has but the card lacks was turned off. No total holds it.
      const absent = Object.keys(flowNames).filter(
        (k) =>
          !this.ids[k] &&
          ["solar", "battery"].every((part) => !k.includes(part) || this.cfg[part]),
      );
      const hint = el("small", "hint");
      this.onData(() => {
        const readings = keys.map((k) => {
          const v = number(this.raw(k)),
            factor = { kW: 1, W: 0.001, MW: 1000 }[
              this.attr(k).unit_of_measurement
            ];
          return v !== null && factor ? v * factor : null;
        });
        const unread = readings.includes(null);
        hint.textContent = unread || absent.length
          ? "Partial data." +
            (unread ? " Check all flow readings." : "") +
            (absent.length
              ? " Not counted, perhaps turned off: " +
                absent.map((k) => flowNames[k]).join(", ") +
                "."
              : "")
          : readings.some((v) => v > 0.05)
            ? "Flows above 50 W. Select a destination for its history."
            : "No flow above 50 W.";
      });
      return div(
        "",
        el("h3", "", "Where the power is going"),
        this.routes(links),
        hint,
        fold(
          "All flow readings",
          ...keys.map((k) => this.row(k, flowNames[k])),
        ),
      );
    }
    now() {
      const now = this.group("home-lightning-bolt");
      const left = panel(
        "Power now",
        div(
          "readings",
          this.total("house_power", "Home demand"),
          this.total("level", "Battery level"),
          this.total("flow_solar_grid", "Solar to grid"),
          this.total("cost_today", "Cost today"),
        ),
        this.flows(),
        fold(
          "More readings",
          ...this.rows(now, [
            "price",
            "control",
            "stage",
            "house_power",
            "next_price_change",
            "spare_power",
          ]),
          this.row("spare_power", "Solar for flexible loads"),
          this.ids.spare_power &&
            el(
              "small",
              "hint",
              "This can include power already in use. Check Solar to grid before adding a load.",
            ),
          this.row("sell_price", "Export rate"),
        ),
      );
      const right = panel(
        "",
        div(
          "totals",
          this.total("price", "Buy price now"),
          this.total("next_price_change", "Next price change"),
        ),
        this.plan(),
      );
      // The plan covers 36 hours, or 48 with peak protection.
      const heading = right.querySelector("h2");
      this.onData(() => {
        const rows = this.attr("why").plan;
        const hours = Array.isArray(rows)
          ? Math.floor(
              (Date.parse(rows[rows.length - 1]?.end) - Date.parse(rows[0]?.start)) /
                3600000,
            )
          : 0;
        heading.textContent =
          hours > 1 ? "The next " + hours + " hours" : "The plan ahead";
      });
      return div("columns", left, right);
    }
    intervals() {
      const title = el("strong"),
        status = el("small");
      const range = el("input");
      range.type = "range";
      range.min = "0";
      range.step = "1";
      range.setAttribute("aria-label", "Forecast interval");
      const go = (amount) => {
        range.value = String(Number(range.value) + amount);
        show();
      };
      const back = button("", "−", () => go(-1)),
        next = button("", "+", () => go(1));
      back.setAttribute("aria-label", "Previous interval");
      next.setAttribute("aria-label", "Next interval");
      const selector = div("interval", back, range, next);
      const table = el("table");
      const body = el("tbody");
      const caption = el("caption");
      table.append(caption, body);
      const note = el("small");
      const how = div("readout", title, status);
      const region = fold(
        "Inspect forecast intervals",
        how,
        selector,
        table,
        note,
        this.row("why", "Source and history"),
      );
      how.setAttribute("aria-live", "polite");
      let data = [],
        selected;
      const show = () => {
        const index = Number(range.value);
        const slot = data[index];
        back.disabled = index <= 0;
        next.disabled = index >= data.length - 1;
        selector.hidden = table.hidden = note.hidden = !slot;
        if (!slot) {
          title.textContent = "Waiting for the next forecast.";
          status.textContent = "";
          body.replaceChildren();
          return;
        }
        selected = slot.start;
        const offset = slot.start.match(/[+-]\d\d:\d\d$/)?.[0];
        title.textContent =
          this.time(slot.start, true) +
          (slot.end ? " – " + this.time(slot.end) : " · start");
        range.setAttribute("aria-valuetext", title.textContent);
        status.textContent = index + 1 + " of " + data.length;
        caption.textContent =
          this.ha.config.time_zone +
          (offset ? " · UTC" + offset : "") +
          " · Forecast";
        if (this.cfg.battery) {
          const actions = new Map([
            ["charge", "Charge"],
            ["hold", "Hold"],
            ["export", "Sell"],
            ["self_use", "Self-use"],
            ["auto", "Automatic"],
          ]);
          caption.textContent +=
            " · Battery: " +
            (actions.get(slot.action) || slot.action || "Unavailable");
        }
        const rate =
          this.attr("price").unit_of_measurement ||
          this.ha.config.currency + "/kWh";
        const rows = [
          ["Buy price", slot.price, rate, 4],
          ...(this.cfg.battery
            ? [["Battery at end", slot.battery, "%", 0]]
            : []),
          ...(this.cfg.solar ? [["Solar", slot.solar, "kW"]] : []),
          ["Home", slot.house, "kW"],
          ["Cars and flexible loads", slot.cars_and_loads, "kW"],
          ["Grid import", slot.grid_in, "kW"],
          ["Grid export", slot.grid_out, "kW"],
        ];
        body.replaceChildren(
          ...rows.map(([name, val, unit, precision]) => {
            const th = el("th", "", name);
            th.scope = "row";
            return wrap(
              "tr",
              "",
              th,
              el(
                "td",
                "",
                number(val) === null
                  ? "Unavailable"
                  : this.fmt(val, precision) + " " + unit,
              ),
            );
          }),
        );
        note.textContent =
          "Power is the average for this interval. Home excludes the separately listed cars and flexible loads.";
      };
      range.addEventListener("input", show);
      let previous;
      const read = () => {
        const plan = this.known("why") ? this.attr("why").plan : null;
        if (plan === previous && data.length) return;
        previous = plan;
        data = Array.isArray(plan)
          ? plan.filter(
              (s) =>
                typeof s?.start === "string" &&
                Number.isFinite(Date.parse(s.start)) &&
                (!s.end || Date.parse(s.end) > Date.parse(s.start)),
            )
          : [];
        range.max = String(Math.max(0, data.length - 1));
        range.value = String(
          Math.max(
            0,
            data.findIndex((s) => s.start === selected),
          ),
        );
        show();
      };
      region.addEventListener("toggle", () => {
        if (region.open) read();
      });
      this.onData(() => {
        region.hidden = !this.state("why");
        if (region.open) read();
      });
      return region;
    }
    peakProtection() {
      const charge = el("p");
      const history = el("small", "hint");
      const overnight = el("small", "hint");
      const region = fold("Peak protection", charge, history, overnight);
      const summary = region.querySelector("summary");
      this.onData(() => {
        const advice = this.attr("why").peak_protection;
        const target = advice?.target_soc;
        const projected = advice?.projected_soc;
        region.hidden =
          this.ha.connected === false ||
          !this.known("why") ||
          ![target, projected].every(
            (v) => Number.isFinite(v) && v >= 0 && v <= 100,
          ) ||
          !Number.isFinite(Date.parse(advice.by));
        if (region.hidden) return;
        const gap = Math.round((target - projected) * 10) / 10;
        summary.textContent =
          gap > 0 ? "Peak protection · below target" : "Peak protection";
        charge.textContent =
          `Target ${this.fmt(target, 1)}% by ${this.time(advice.by, true)}. ` +
          `Expected charge ${this.fmt(projected, 1)}%.` +
          (gap > 0
            ? ` Shortfall of ${this.fmt(gap, 1)} percentage ${gap === 1 ? "point" : "points"}.`
            : "");
        const days = advice.sample_days;
        history.textContent =
          Number.isInteger(days) && days > 0
            ? `Based on ${days} previous ${days === 1 ? "day" : "days"}.`
            : "";
        const extra = advice.extra_overnight_kwh;
        const tests = advice.overnight_test_days;
        overnight.hidden = !Number.isInteger(tests) || tests < 1;
        const until = advice.overnight_until;
        overnight.textContent =
          !overnight.hidden && Number.isFinite(extra) && extra >= 0
            ? (extra > 0
                ? `The target includes ${this.fmt(extra)} kWh extra for overnight use` +
                  (Number.isFinite(Date.parse(until))
                    ? ` until ${this.time(until, true)}.`
                    : ".")
                : "No extra overnight charge planned.") +
              ` Tested against ${tests} previous ${tests === 1 ? "night" : "nights"}.`
            : "";
      });
      return region;
    }
    plan() {
      const pic = this.source("plan", "picture");
      const img = el("img");
      pic.append(img);
      this.onData(() => {
        const url = this.attr("plan").entity_picture;
        const why = !!this.state("why");
        img.alt =
          "Open the forecast chart." + (why ? " Exact intervals follow." : "");
        pic.hidden =
          this.ha.connected === false ||
          (why && !this.known("why")) ||
          !this.known("plan") ||
          !url;
        if (!pic.hidden && url !== img.getAttribute("src"))
          img.setAttribute("src", url);
      });
      // Without a reading of the level the planner starts from a guess.
      const guess = el(
        "small",
        "hint",
        "Battery level not known. The battery part of this plan is only a guess until HECS can read the level.",
      );
      this.onData(() => {
        const rows = this.known("why") ? this.attr("why").plan : null;
        guess.hidden =
          !this.cfg.battery ||
          !Array.isArray(rows) ||
          !rows.length ||
          rows.some((s) => number(s?.battery) !== null);
      });
      return div(
        "",
        pic,
        guess,
        this.intervals(),
        this.peakProtection(),
        this.row("battery_goal_status", "Battery goal"),
        // The sensor adds the wear allowance to the money for the grid.
        this.row("plan_cost", () => {
          const wear = number(this.attr("why").wear_cost);
          return (
            "Estimated plan cost" +
            (wear > 0
              ? ", with battery wear"
              : wear === null && this.cfg.battery
                ? ", with any battery wear"
                : "")
          );
        }),
        fold(
          "Plan details and assumptions",
          this.row("why", "Plan source"),
          this.native(this.group("brain")?.items || []),
        ),
      );
    }
    chargeMeter(key, levelKey, targetKey) {
      if (!this.ids[levelKey]) return null;
      const level = this.source(levelKey, "battery-meter");
      const fill = el("span", "fill"),
        marker = el("span", "tick");
      const label = el("span"),
        target = el("span");
      const timeline = wrap("span", "track", fill, marker);
      level.append(wrap("span", "barlabel", label, target), timeline);
      this.onData(() => {
        const current = number(this.raw(levelKey)),
          goal = number(this.raw(targetKey));
        const okay = current !== null && current >= 0 && current <= 100;
        label.textContent =
          (key ? "Car" : "Battery") +
          " · " +
          (okay ? this.value(levelKey) : "Unavailable");
        target.textContent =
          goal === null ? "" : "Target " + this.value(targetKey);
        timeline.hidden = !okay;
        fill.style.width = (okay ? current : 0) + "%";
        marker.hidden = goal === null || goal < 0 || goal > 100;
        marker.style.left = goal + "%";
      });
      return level;
    }
    forecastComparison() {
      const key = "second_opinion";
      if (!this.ids[key]) return null;
      const title = el("h3", "", "AI second opinion");
      const mode = el("small", "stage");
      const balance = el("p");
      const coverage = el("small");
      const allowance = el("p");
      const advice = el("p");
      const details = el("small");
      const progress = el("progress");
      progress.max = 10;
      progress.setAttribute("aria-label", "Paired days towards the ten-day forecast check");
      const errors = [
        ["local_solar_mae_kwh", "Local solar", "sea"],
        ["ai_solar_mae_kwh", "AI solar", "cell"],
        ["local_load_mae_kwh", "Local demand", "sea"],
        ["ai_load_mae_kwh", "AI demand", "cell"],
      ].map(([field, label, colour]) => ({ field, bar: this.bar(key, label, colour) }));
      const solarChange = el("strong");
      const demandChange = el("strong");
      const figure = div(
        "forecast-errors",
        el("small", "", "Mean absolute daily forecast error · shorter is better"),
        solarChange, errors[0].bar.n, errors[1].bar.n,
        demandChange, errors[2].bar.n, errors[3].bar.n,
      );
      const more = fold(
        "Cost model and requests",
        allowance,
        advice,
        details,
        el("small", "", "Both battery schedules use the same metered demand and prices. The test blends forecasts equally, with a 20% change limit. It accounts for stored energy. Actual bills can differ."),
        this.row(key, "Forecast and source readings"),
      );
      this.onData(() => {
        const a = this.attr(key);
        const ready = this.known(key) && a.usage && a.comparison_mode;
        progress.hidden = more.hidden = figure.hidden = !ready;
        if (!ready) {
          mode.textContent = "";
          coverage.textContent = "";
          balance.textContent = "Waiting for comparison data";
          return;
        }
        const amount = (x) => this.fmt(x, 4) + " " + this.ha.config.currency;
        const usage = a.usage;
        mode.textContent = a.comparison_mode;
        const days = Number.isInteger(a.comparison_days) && a.comparison_days > 0
          ? a.comparison_days : 0;
        progress.value = Math.min(days, 10);
        progress.hidden = days >= 10;
        const net = a.estimated_net_saving;
        const gross = a.gross_modelled_saving;
        const value = Number.isFinite(net) ? net : gross;
        balance.textContent = !Number.isFinite(value)
          ? "No complete cost comparison yet"
          : (value === 0 ? "Same modelled cost" : amount(Math.abs(value)) +
            (value > 0 ? " less" : " more") + " in the AI model") +
            (Number.isFinite(net) ? " after estimated fees" : " before fees");
        coverage.textContent = days + (days === 1 ? " paired day" : " paired days") +
          " · " + (a.cost_days ?? 0) + (a.cost_days === 1 ? " cost day" : " cost days") +
          " in the last 30" + (days < 10 ? ". Inconclusive until 10 paired days." : "");
        const max = Math.max(0, ...errors.map(({field}) => number(a[field]) ?? 0));
        figure.hidden = !days;
        const change = (label, pct) => {
          if (!Number.isFinite(pct)) return label + " · percentage unavailable";
          if (Math.abs(pct) < 0.05) return label + " matches local to 0.1%";
          return label + " " + this.fmt(Math.abs(pct), 1) +
            (pct > 0 ? "% lower than local" : "% higher than local");
        };
        solarChange.textContent = change("AI solar error", a.solar_error_change_pct);
        demandChange.textContent = change("AI demand error", a.load_error_change_pct);
        for (const {field, bar} of errors) {
          const v = number(a[field]);
          bar.show(v, max, this.fmt(v, 2) + " kWh");
        }
        allowance.textContent = (Number.isFinite(usage.calls)
          ? usage.calls + " of " + usage.call_limit + " scheduled requests this month. "
          : "The number of requests this month is not known. ") +
          (Number.isFinite(usage.estimated_cost)
            ? "Estimated cost " + amount(usage.estimated_cost) + "."
            : "Provider fees unknown.") +
          (usage.cost_limit > 0 ? " Estimated limit " + amount(usage.cost_limit) + "." : "");
        advice.textContent = [usage.blocked_reason, a.forecast_hold, a.demand_pattern, a.comparison_advice].filter(Boolean).join(" ");
        details.textContent = "Current forecast weight " + this.fmt(a.say_in_the_forecast, 1) +
          "%. " + (Number.isFinite(gross) ? "Modelled difference before fees " + amount(gross) + "." : "");
      });
      return div("forecast-test", wrap("div", "line", title, mode), balance, coverage, progress, figure, more);
    }
    comparison(group) {
      const key = "field_comparison";
      const paid = this.bar(key, "Metered", "grid"),
        model = this.bar(key, "HECS estimate", "sea");
      const copy = this.source(key, "outcome"),
        why = el("small");
      const figure = div("", paid.n, model.n);
      const context = el("p", "comparison-note");
      this.onData(() => {
        const a = this.attr(key);
        const valid =
          number(this.raw(key)) !== null &&
          a.matched_intervals > 0 &&
          Number.isFinite(a.measured_cost) &&
          Number.isFinite(a.modelled_cost) &&
          a.unit_of_measurement;
        const currency = (x) => this.fmt(x, 4) + " " + a.unit_of_measurement;
        const delta = Number(this.raw(key));
        const status =
          this.raw(key) !== "unavailable" && typeof a.status === "string"
            ? a.status.trim()
            : "";
        copy.textContent = !valid
          ? status || "Waiting for matched readings"
          : delta === 0
            ? "Costs match"
            : currency(Math.abs(delta)) +
              (delta > 0 ? " less in the model" : " more in the model");
        why.textContent =
          this.raw(key) === "unavailable"
            ? "Comparison unavailable. Check meter health."
            : (a.matched_intervals ?? "No") +
              (a.matched_intervals === 1
                ? " matched interval · "
                : " matched intervals · ") +
              (a.rejected_intervals ?? "No") +
              " rejected. Fixed charges excluded.";
        const raw = a.raw_modelled_cost;
        const reversed =
          valid &&
          Number.isFinite(raw) &&
          Math.sign(a.measured_cost - raw) !== Math.sign(delta) &&
          Math.abs(a.measured_cost - raw) >= 0.0001;
        context.textContent = [
          valid && status && status.replace(/[.]?$/, "."),
          valid &&
            Number.isFinite(a.hours) &&
            this.fmt(a.hours) +
              (a.hours === 1 ? " matched hour." : " matched hours."),
          valid &&
            a.independent_intervals < a.matched_intervals &&
            "Some intervals lack an independent home meter check.",
          reversed && "Stored energy and wear change which option costs less.",
          "Only the battery plan changes in this estimate. Check a full billing period before switching.",
        ]
          .filter(Boolean)
          .join(" ");
        // Negative costs are credits. Never draw a positive bar for a credit.
        figure.hidden =
          !valid || Math.min(a.measured_cost, a.modelled_cost) < 0;
        if (!figure.hidden) {
          const max = Math.max(a.measured_cost, a.modelled_cost);
          paid.show(a.measured_cost, max, currency(a.measured_cost));
          model.show(a.modelled_cost, max, currency(a.modelled_cost));
        }
      });
      return panel(
        "Metered vs modelled",
        el("small", "", "Past 30 local calendar days · five-minute intervals"),
        copy,
        why,
        figure,
        context,
        fold(
          "Meter checks and calculation",
          this.native(group.items),
          this.row(key, "Source readings"),
        ),
      );
    }
    groupPage(tab) {
      const groups = this.cfg.groups.filter((g) => this.category(g) === tab);
      const contents = groups.map((g) => {
        const items = g.items.filter((i) => i.type);
        if (g.icon === "mdi:scale-balance") return this.comparison(g);
        if (g.icon === "mdi:piggy-bank") {
          // Speak only of what is on this tab.
          const saves = !this.cfg.battery
            ? "Solar"
            : this.cfg.solar
              ? "Solar and battery"
              : "Battery";
          const hint = [
            (this.ids.saved_today || this.ids.saved_month) &&
              saves + " savings compare with buying all home use from the grid.",
            this.ids.field_comparison &&
              "The metered comparison tests HECS decisions separately.",
          ]
            .filter(Boolean)
            .join(" ");
          return panel(
            "Energy costs",
            div(
              "totals",
              this.total("cost_today", "Today"),
              this.total("cost_month", "This month"),
            ),
            this.missingNote(),
            hint && el("small", "hint", hint),
            ...this.rows(g, [
              "cost_today",
              "cost_month",
              "test_run_saving",
              "replay_saving",
            ]),
            // The page has this row only while there are other plans to compare.
            g.items.some((i) => i.key === "cheapest_plan") && this.planNote(),
            items.length &&
              fold(
                "Test run and replay",
                el(
                  "small",
                  "",
                  "Estimates only. A replay assumes perfect forecasts.",
                ),
                this.row("test_run_saving", "Test run"),
                this.row("replay_saving", "Replay"),
                this.native(items),
              ),
          );
        }
        if (g.icon === "mdi:tune") {
          const control = this.group("home-lightning-bolt")?.items.find(
            (i) => i.key === "control",
          );
          return panel(
            g.title,
            control && this.row("control", "Automatic control", control.when),
            this.row(
              "battery_action",
              "Battery command",
              this.ids.stage
                ? [
                    {
                      condition: "state",
                      entity: this.ids.stage,
                      state: ["learning", "ready", "control"],
                    },
                  ]
                : [],
            ),
            ...this.rows(g),
          );
        }
        if (g.icon === "mdi:shield-check")
          return panel(
            g.title,
            this.ids.test_control &&
              el(
                "small",
                "",
                "Tests can send battery commands even with Control off. Open a control to review it first.",
              ),
            ...this.rows(g),
          );
        if (g.icon === "mdi:school")
          return panel(
            "Learning and accuracy",
            this.forecastComparison(),
            fold("Forecast quality and reviews", ...this.rows(g, ["second_opinion"])),
          );
        if (g.icon === "mdi:home-thermometer-outline")
          return panel(
            g.title,
            this.row("room_forecasts", "Room data"),
            this.native(items),
          );
        if (g.icon === "mdi:car-electric") {
          const key = g.items
            .find((i) => i.key?.endsWith("_car_status"))
            ?.key.replace(/_car_status$/, "");
          return panel(
            g.title,
            key && this.chargeMeter(key, key + "_soc", key + "_car_target"),
            ...this.rows(g),
          );
        }
        return panel(g.title, ...this.rows(g), this.native(items));
      });
      if (tab === "Devices" && this.hasPhases(this.ha))
        return div(
          "stack",
          this.phaseMonitor(),
          contents.length && div("columns twins", ...contents),
        );
      if (!contents.length)
        return panel(
          "No devices",
          el("p", "", "Add a car, load or appliance in HECS settings."),
        );
      return div("columns twins", ...contents);
    }
    // The costs leave out the hours without readings.
    missingNote() {
      const note = el("small", "hint");
      this.onData(() => {
        const gaps = [
          ["cost_today", "today"],
          ["cost_month", "this month"],
        ].flatMap(([key, when]) => {
          const hours = number(this.attr(key).hours_missing);
          return hours > 0
            ? `${this.fmt(hours, 1)} ${hours === 1 ? "hour" : "hours"} ${when}`
            : [];
        });
        note.hidden = !gaps.length;
        note.textContent = gaps.length
          ? `No readings for ${gaps.join(" and ")}. Energy used or sold in that time is not counted here.`
          : "";
      });
      return note;
    }
    // What the costs of the plans rest on, or why there are none yet.
    planNote() {
      const note = el("small", "hint");
      this.onData(() => {
        const a = this.attr("cheapest_plan");
        const days = number(a.days_compared);
        const less = number(a.switch_would_save);
        note.textContent = a.waiting_note
          ? a.waiting_note + "."
          : [
              days > 0 &&
                `Plan costs are an estimate from your use over the last ${this.fmt(days)} full ${days === 1 ? "day" : "days"}, not a promise of your next bill.`,
              a.own_plan_note && a.own_plan_note + ".",
              days > 0 &&
                less > 0 &&
                `The cheapest other plan would have cost ${this.fmt(less)} ${this.ha.config.currency} less.`,
              // The sensor names another plan only when it saves enough.
              days > 0 &&
                less > 0 &&
                !a.switch_note &&
                "That is too little to switch for, so HECS still names your own plan.",
              // The sensor gives this one only beside a plan to switch to.
              a.switch_note && a.switch_note + ".",
            ]
              .filter(Boolean)
              .join(" ");
        note.hidden = !note.textContent;
      });
      return note;
    }
    // HECS starts a charge only while Control is on. An unknown mode is not control.
    inControl() {
      if (this.raw("stage") === "watching") return false;
      return this.known("control")
        ? this.raw("control") === "on"
        : this.raw("stage") === "control";
    }
    sessionNote(car, startable) {
      const key = car + "_car_status";
      const note = el("small", "hint");
      this.onData(() => {
        const a = this.attr(key);
        note.hidden = !a.vehicle_location || !this.known(key);
        if (note.hidden) return;
        const where =
          a.vehicle_location === "home"
            ? "At home"
            : a.vehicle_location === "away"
              ? "Away"
              : "Location unknown";
        const plug =
          a.plugged === true
            ? "plugged in"
            : a.plugged === false
              ? "unplugged"
              : "plug unknown";
        const detail =
          a.vehicle_location !== "home"
            ? startable &&
              this.inControl() &&
              this.raw(car + "_car_mode") !== "off"
              ? "Home charging blocked"
              : ""
            : a.readings_valid === false
              ? "Waiting for fresh readings"
              : a.session === "external"
                ? "Started outside HECS"
                : a.session === "managed"
                  ? "Managed by HECS"
                  : "";
        note.textContent = [where, plug, detail].filter(Boolean).join(" · ");
      });
      return note;
    }
    chargingNote(car, scheduled) {
      const copy = el("small", "hint");
      this.onData(() => {
        // Only the mode Ready by a set time uses the deadline, and only at home.
        const deadline =
          this.ids[car + "_ready_by"] && this.raw(car + "_car_mode") === "smart"
            ? "Ready by sets a deadline."
            : "";
        const place = this.attr(car + "_car_status").vehicle_location;
        copy.textContent =
          this.raw("stage") === "watching"
            ? "Watch only. Saved targets guide the plan."
            : !scheduled
              ? ""
              : this.inControl()
                ? deadline && (!place || place === "home")
                  ? deadline + " Charging may start earlier."
                  : ""
                : this.known("control") || this.known("stage")
                  ? ["No automatic start while Control is off.", deadline]
                      .filter(Boolean)
                      .join(" ")
                  : deadline;
        copy.hidden = !copy.textContent;
      });
      return copy;
    }
    hasPhases(ha) {
      const id = this.ids.phase_monitor;
      const sensor = id && ha?.states?.[id];
      return !!sensor && sensor.state !== "Not configured";
    }
    phaseRow(n, reading, scale, limit, busiest) {
      const status = reading?.status;
      const valid = status === "ok";
      const amps = reading?.amps;
      const measured = valid && Number.isFinite(amps) && amps >= 0;
      const peak = measured && busiest === n;
      const over = measured && limit && amps > limit;
      const detail = [];
      // Status describes only the current sensor. Voltage and real power
      // are separately checked by HECS and absent when their readings lapse.
      if (reading) {
        const { volts, power_kw: kw } = reading;
        if (Number.isFinite(volts)) detail.push(this.fmt(volts, 1) + "\u00a0V");
        if (Number.isFinite(kw)) {
          const power = this.fmt(kw, 3);
          detail.push((kw > 0 && power !== this.fmt(0) ? "+" : "") + power + "\u00a0kW");
        }
      }
      const gap = {
        unconfigured: "Current not set up",
        invalid: "Current invalid",
        stale: "Current stale",
        missing: "Current missing",
        ok: "Current unknown",
      }[status] || "Current unavailable";
      const fill = el("span", "fill");
      fill.style.width = (measured && scale ? Math.min(100, 100 * amps / scale) : 0) + "%";
      const track = wrap("div", "track", fill);
      track.setAttribute("aria-hidden", "true");
      const row = div(
        "phase-row",
        div(
          "line",
          el("strong", "", "L" + n + (peak ? " · Busiest" : "")),
          el("small", "", detail.join(" · ")),
          el("span", "phase-value", measured
            ? this.fmt(amps) + "\u00a0A" + (over ? " · Above limit" : "")
            : gap),
        ),
        track,
      );
      row.toggleAttribute("data-gap", !measured);
      row.toggleAttribute("data-peak", peak);
      row.toggleAttribute("data-alert", !!over);
      return row;
    }
    phaseCar(car, index, notes) {
      const name = car.name || "Car " + (index + 1);
      const single = car.phases === 1;
      let mapping = { 2: "Two phases", 3: "Three phases" }[car.phases] || "Phase unknown";
      if (single && [1, 2, 3].includes(car.phase)) {
        mapping = "L" + car.phase + " confirmed";
      } else if (single && [1, 2, 3].includes(car.suggested_phase)) {
        mapping = "L" + car.suggested_phase + " suggested";
        const evidence = Number.isInteger(car.samples) && car.samples > 0
          ? " from " + this.fmt(car.samples) + (car.samples === 1 ? " charging start" : " charging starts")
          : "";
        notes.push(el("small", "", name + " · Phase inferred" + evidence +
          ". Verify the charger phase before confirming it in HECS settings."));
      }
      const reference = [];
      if (Number.isFinite(car.minimum_kw))
        reference.push(this.fmt(car.minimum_kw, 3) + "\u00a0kW minimum");
      if (Number.isFinite(car.typical_kw))
        reference.push(this.fmt(car.typical_kw, 3) + "\u00a0kW typical while charging");
      if (reference.length)
        notes.push(el("small", "", name + " · " + reference.join(" · ")));
      const request = Number.isFinite(car.requested_a)
        ? this.fmt(car.requested_a) + "\u00a0A requested"
        : "No amp request";
      const measured = Number.isFinite(car.home_kw)
        ? this.fmt(car.home_kw, 3) + "\u00a0kW at home"
        : "Home power unknown";
      const reason = [];
      if (car.reason) reason.push(car.reason);
      else if (car.charging === true) reason.push("Charging");
      else if (car.plugged === true) reason.push("Plugged in");
      else if (car.plugged === false) reason.push("Unplugged");
      if (Number.isFinite(car.wait_s) && car.wait_s > 0)
        reason.push("Suggested pause " + this.fmt(car.wait_s, 0) + "\u00a0s");
      return div(
        "phase-car",
        div("line", el("h3", "", name), el("span", "mapping", mapping)),
        el("p", "", request + " · " + measured),
        reason.length && el("small", "", reason.join(" · ")),
      );
    }
    phaseMonitor() {
      if (!this.hasPhases(this.ha)) return null;
      const grid = div("phase-grid");
      const evidence = div("");
      const source = this.source("phase_monitor", "link", "View readings");
      // Keep the focus targets and disclosure in place across meter updates.
      let previous = null;
      const update = () => {
        clearTimeout(this.phaseExpiry);
        const data = this.attr("phase_monitor");
        // A frozen coordinator can leave a connected browser showing old
        // readings. Follow the same two-minute window as the phase sensors.
        const age = Date.now() - Date.parse(data.sample_time);
        const fresh = !data.sample_time || (age >= -5000 && age < 120000);
        const live = this.ha.connected !== false && this.known("phase_monitor");
        const attrs = live && fresh && data;
        if (this.isConnected && attrs && data.sample_time)
          this.phaseExpiry = setTimeout(update, 120000 - age + 1);
        if (previous === attrs) return;
        previous = attrs;
        const phases = Array.isArray(attrs?.phases) ? attrs.phases : [];
        const cars = Array.isArray(attrs?.cars) ? attrs.cars.filter(Boolean) : [];
        grid.classList.toggle("paired", !!cars.length);
        if (!phases.length && !cars.length) {
          grid.replaceChildren(el("p", "muted", "Waiting for fresh phase readings."));
          evidence.replaceChildren();
          return;
        }
        const readings = [1, 2, 3].map(n => phases.find(r => r?.phase === n));
        const limit = Number.isFinite(attrs.limit_a) && attrs.limit_a > 0
          ? attrs.limit_a : null;
        const currents = readings
          .filter(r => r?.status === "ok" && Number.isFinite(r.amps) && r.amps >= 0)
          .map(r => r.amps);
        const scale = limit || Math.max(0, ...currents);
        const legend = limit
          ? this.fmt(limit) + "\u00a0A limit per phase"
          : "Bars scale to the highest measured current";
        const notes = [];
        const ages = readings.map((r, i) => Number.isFinite(r?.age_s) && r.age_s >= 0
          ? "L" + (i + 1) + " " + this.fmt(r.age_s, 0) + "\u00a0s" : null).filter(Boolean);
        if (ages.length)
          notes.push(el("small", "", "Current age at last check · " + ages.join(" · ")));
        const rows = readings.map((r, i) =>
          this.phaseRow(i + 1, r, scale, limit, attrs.busiest));
        const loads = cars.map((car, i) => this.phaseCar(car, i, notes));
        grid.replaceChildren(
          div("", el("p", "phase-note", "Observation only · " + legend),
            div("phase-list", ...rows)),
          ...(loads.length ? [div("phase-cars", ...loads)] : []),
        );
        evidence.replaceChildren(...notes);
      };
      this.onData(update);
      return wrap(
        "section",
        "phases",
        div("line", el("h2", "", "Phase monitor"), source),
        grid,
        fold(
          "How to read this",
          el("p", "", "Bars compare current in amps. Power signs follow your meter. " +
            "This monitor does not change charging or enforce limits."),
          evidence,
        ),
      );
    }
    charging() {
      const groups = this.cfg.groups;
      const guide = groups[groups.length - 1];
      const cars = groups.slice(0, -1).map((g, n) => {
        const k = this.cfg.cars[n];
        const shortcut = this.chargeMeter(k, k + "_soc", k + "_car_target");
        const goal = k + "_car_target";
        const controls = g.items.filter(
          (i) => i.type === "tile" && i.entity !== this.ids[goal],
        );
        const history = g.items.filter((i) => i.type === "history-graph");
        const help = g.items.filter((i) => i.type === "markdown");
        const status = k + "_car_status";
        // The builder puts a note only in the group of a car HECS cannot start.
        // Such a car has a deadline only when HECS can set the car's own timer.
        const startable = !help.length;
        const primary = panel(
          g.title,
          shortcut,
          this.sessionNote(k, startable),
          this.row(status, "Status"),
          this.row(k + "_power", "Charging power"),
          this.chargingNote(k, startable || !!this.ids[k + "_ready_by"]),
          this.native(help),
          this.native(controls),
          this.row(
            goal,
            "Set charge target",
            g.items.find((i) => i.entity === this.ids[goal])?.visibility,
          ),
          ...this.rows(g, [status, goal]),
        );
        return div(
          "columns twins",
          primary,
          history.length
            ? panel("Charging history", this.native(history))
            : null,
        );
      });
      const actions = guide.items.filter((i) => i.type === "button");
      const help = guide.items.filter((i) => i.type === "markdown");
      const groupsPanel = actions.length
        ? panel(
            "Group charging",
            el("small", "", "Applies to all cars with charger control."),
            this.native(actions),
          )
        : null;
      if (groupsPanel)
        this.onData(() => {
          groupsPanel.hidden = !["learning", "ready", "control"].includes(
            this.raw("stage"),
          );
        });
      return div(
        "stack",
        this.phaseMonitor(),
        ...cars,
        !cars.length
          ? panel(
              "No cars yet",
              el(
                "p",
                "",
                "Add a car in HECS settings to see its charging plan.",
              ),
            )
          : null,
        groupsPanel,
        panel(
          "Charging priorities",
          this.native(help.slice(1)),
          fold("How the modes work", this.native(help.slice(0, 1))),
        ),
      );
    }
  }

  customElements.define("hecs-overview", HecsOverview);
}
// Resource modules can execute before the HA scoped registry polyfill, however
// late that is. Register after a while without it, and once more when it has started.
function ready(attempt = 0) {
  const started =
    document.querySelector("home-assistant")?.hass || window.loadCardHelpers;
  if (started || attempt >= 80) install();
  if (!started)
    setTimeout(() => ready(attempt + 1), Math.min(500, 25 * (attempt + 1)));
}
ready();
