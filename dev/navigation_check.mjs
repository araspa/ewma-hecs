// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
// node dev/navigation_check.mjs — execute the shipped module against an in-memory HA.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../custom_components/hecs/navigation.js", import.meta.url), "utf8");
const tab = { title: "HECS", path: "hecs-cards", type: "panel", cards: [{ type: "custom:hecs-home" }] };
const card = { type: "custom:hecs-overview", page: "energy", entities: { why: "sensor.hecs_why" } };
const custom = { title: "Energy", path: "energy-plan", type: "panel", cards: [card] };
const personal = { title: "Lights", path: "lights", cards: [{ type: "light", entity: "light.test" }] };
const restricted = { ...personal, path: "private", visible: [{ user: "resident" }] };
const overview = { title: "Home", views: [personal, restricted] };
const classic = {
  path: "energy-plan", type: "sections", title: "Energy",
  sections: [{ type: "grid", cards: ["why", "plan", "price"].map(
    (key) => ({ type: "tile", entity: "sensor.hecs_" + key }),
  ) }],
};

function demo(initial = overview, options = {}) {
  const boards = new Map(), configs = new Map(), writes = [], calls = [], unexpected = [];
  const copy = structuredClone;
  function board(url_path, config, extra = {}) {
    const entry = { id: url_path, url_path, title: "HECS", mode: "storage",
      show_in_sidebar: true, require_admin: false, ...extra };
    boards.set(url_path, copy(entry));
    if (config) configs.set(url_path === "lovelace" ? null : url_path, copy(config));
    return copy(entry);
  }
  board("lovelace", initial, { title: "Overview", ...options });
  const claim = { state: "install", classic: [classic] };
  const events = [];
  const hass = {
    user: { is_admin: true, is_owner: false }, connected: true, services: { hecs: {} },
    async callWS(message) {
      const msg = copy(message);
      calls.push(msg);
      const { type, url_path, dashboard_id } = msg;
      switch (type) {
        case "hecs/navigation":
          events.push([msg.action, msg.hidden]);
          return msg.action === "claim" ? copy(claim) : {};
        case "lovelace/dashboards/list":
          return copy([...boards.values()]);
        case "lovelace/config":
          if (!configs.has(url_path)) throw { code: "config_not_found" };
          return copy(configs.get(url_path));
        case "lovelace/config/save":
          writes.push(msg);
          configs.set(url_path, copy(msg.config));
          return null;
        case "lovelace/dashboards/create": {
          writes.push(msg);
          const { type: _, ...fields } = msg;
          return board(url_path, null, fields);
        }
        case "lovelace/dashboards/update":
          writes.push(msg);
          if (Object.keys(msg).sort().join() !== "dashboard_id,show_in_sidebar,type")
            unexpected.push(msg);
          boards.get(dashboard_id).show_in_sidebar = msg.show_in_sidebar;
          return copy(boards.get(dashboard_id));
        default:
          unexpected.push(msg);
          throw Error(type);
      }
    },
  };
  async function run() {
    const before = copy(hass.user);
    runInNewContext(source, {
      document: { querySelector: () => ({ hass }) },
      customElements: { get: () => true },
      console: { warn() {} },
      setTimeout: () => unexpected.push("unexpected startup retry"),
      localStorage: new Proxy({}, {
        get: (_, key) => unexpected.push(key), set: (_, key) => unexpected.push(key),
      }),
    });
    // All synthetic WS promises resolve in this turn, before the next macrotask.
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(unexpected, []);
    assert.deepEqual(hass.user, before);
  }
  return { run, board, boards, configs, claim, hass, calls, writes, events };
}

test("the page survives the `layout` that Home Assistant writes on a card", () => {
  const home = readFileSync(new URL("../custom_components/hecs/home.js", import.meta.url), "utf8");
  let Home;
  class HTMLElement {
    toggleAttribute() {}
  }
  runInNewContext(home, {
    HTMLElement,
    customElements: { get: () => undefined, define: (_, type) => { Home = type; }, whenDefined: () => new Promise(() => {}) },
    document: { querySelector: () => ({ hass: {} }) },
    window: {},
  });
  // Only what an update needs, before the first answer of HECS has come.
  const page = Object.create(Home.prototype);
  Object.assign(page, { layout: "panel", support: { hidden: true }, cards: [], status() {}, load() {} });
  const update = { connected: true, user: { id: "a", is_admin: false }, states: {} };
  page.hass = update;
  page.hass = update;
});

test("append once, retaining every existing view, card and user restriction", async () => {
  const d = demo();
  await d.run();
  assert.deepEqual(d.configs.get(null), { ...overview, views: [...overview.views, tab] });
  assert.deepEqual(d.events.at(-1), ["overview", 0]);
  await d.run();
  assert.equal(d.writes.length, 1);
  assert.equal(d.boards.size, 1);
});

test("only verified HECS boards leave the sidebar, never delete their content", async () => {
  const d = demo();
  d.board("hecs-energy", { views: [custom] });
  d.board("hecs-classic", { views: [classic] });
  d.board("hecs-admin", { views: [custom] }, { require_admin: true });
  d.board("hecs-yaml", { views: [custom] }, { mode: "yaml" });
  d.board("hecs-mixed", { views: [custom, personal] });
  d.board("hecs-private", { views: [{ ...custom, visible: restricted.visible }] });
  d.board("hecs-actions", { views: [{ ...custom, cards: [{ ...card, tap_action: { action: "toggle" } }] }] });
  d.board("hecs-owner", { views: [custom] }, { title: "HECS Vacation" });
  d.board("family", { views: [custom] });
  const manual = structuredClone(classic);
  manual.sections[0].cards.push({ type: "heading", heading: "Owner settings" });
  d.board("hecs-manual", { views: [manual] });
  const mixed = structuredClone(classic);
  mixed.sections[0].cards.push(...personal.cards);
  d.board("hecs-old", { views: [mixed] });
  const original = structuredClone(d.configs);
  await d.run();
  const hidden = [...d.boards.values()].filter((b) => !b.show_in_sidebar);
  assert.deepEqual(hidden.map((b) => b.id).sort(), ["hecs-classic", "hecs-energy"]);
  for (const [id, cfg] of original) if (id) assert.deepEqual(d.configs.get(id), cfg);
  assert.deepEqual(d.events.at(-1), ["overview", 2]);
});

test("without a classic reference, entity prefixes prove nothing", async () => {
  const d = demo();
  delete d.claim.classic;
  d.board("hecs-classic", { views: [classic] });
  await d.run();
  assert.equal(d.boards.get("hecs-classic").show_in_sidebar, true);
});

for (const [name, config, options] of [
  ["generated", null], ["strategy", { strategy: { type: "original-states" } }],
  ["empty", { views: [] }], ["YAML", overview, { mode: "yaml" }],
  ["stale unlisted", overview, null],
  ["restricted", overview, { require_admin: true }],
  ["occupied path", { views: [{ ...personal, path: tab.path }] }],
  ["private tab", { views: [{ ...tab, visible: restricted.visible }] }],
  ["hidden tab", { views: [{ ...tab, visible: false }] }],
  ["hidden card", { views: [{ ...tab, cards: [{ ...tab.cards[0], visibility: [{ condition: "user", users: ["resident"] }] }] }] }],
]) test(name + " Overview is preserved with one verified fallback", async () => {
  const d = demo(config, options);
  if (options === null) d.boards.delete("lovelace"); // Config still answers but the route is gone.
  await d.run();
  await d.run();
  assert.deepEqual(d.configs.get(null), config ?? undefined);
  assert.deepEqual(d.configs.get("hecs-home"), { views: [tab] });
  assert.equal(d.boards.get("hecs-home").show_in_sidebar, true);
  assert.equal(d.writes.length, 3);
  assert.deepEqual(d.events.at(-1), ["standalone", 0]);
});

test("a changed Overview aborts before saving or hiding anything", async () => {
  const d = demo();
  d.board("hecs-energy", { views: [custom] });
  const ws = d.hass.callWS;
  let reads = 0;
  d.hass.callWS = (m) => {
    if (m.type === "lovelace/config" && m.url_path === null && ++reads === 2)
      d.configs.get(null).title = "Concurrent edit";
    return ws(m);
  };
  await d.run();
  assert.deepEqual(d.writes, []);
  assert.equal(d.configs.get(null).title, "Concurrent edit");
  assert.deepEqual(d.events.at(-1), ["retry", 0]);
});

test("a manual fallback URL is never overwritten", async () => {
  const d = demo(null);
  d.board("hecs-home", overview);
  await d.run();
  assert.deepEqual(d.writes, []);
  assert.deepEqual(d.events.at(-1), ["retry", 0]);
});

test("resume an interrupted HECS fallback without creating a second board", async () => {
  const d = demo(null);
  d.board("hecs-home", null, {
    show_in_sidebar: false, icon: "mdi:home-lightning-bolt-outline",
  });
  await d.run();
  assert.deepEqual(d.configs.get("hecs-home"), { views: [tab] });
  assert.equal(d.boards.get("hecs-home").show_in_sidebar, true);
  assert.equal(d.writes.length, 2);
});

test("non-admins do not claim and completed setup makes no changes", async () => {
  const d = demo();
  d.hass.user.is_admin = false;
  await d.run();
  assert.deepEqual(d.calls, []);
  d.hass.user.is_admin = true;
  d.claim.state = "installed";
  await d.run();
  assert.deepEqual(d.events, [["claim", 0]]);
  assert.equal(d.calls.length, 1);
});
