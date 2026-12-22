// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
// Provision once through Home Assistant's authenticated dashboard APIs. Never
// take over a generated Overview or rewrite an existing card, view or resource.
(() => {
  const tab = "hecs-cards",
    separate = "hecs-home",
    title = "HECS";
  const view = {
    title,
    path: tab,
    type: "panel",
    cards: [{ type: "custom:hecs-home" }],
  };
  const exists = (v) =>
    v?.path === tab &&
    !v.subview &&
    (v.visible === undefined || v.visible === true) &&
    !v.visibility &&
    !v.cards?.[0]?.visibility &&
    v.cards?.length === 1 &&
    v.cards[0].type === "custom:hecs-home";
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  function standalone(board) {
    return (
      board.mode === "storage" &&
      !board.require_admin &&
      board.id &&
      board.url_path !== separate &&
      /^hecs(?:-|$)/i.test(board.url_path) &&
      /^hecs(?: v?\d+(?:\.\d+){0,2}| energy| dashboard| comparison)?$/i.test(
        board.title,
      )
    );
  }
  // Be conservative. A mixed dashboard may contain an owner's controls.
  function generated(config, classic = []) {
    if (!config?.views?.length || config.strategy) return false;
    return config.views.every((v) => {
      if (
        !["energy-cars", "energy-plan", "power-now"].includes(v.path) ||
        v.subview ||
        v.visible !== undefined ||
        v.visibility ||
        v.badges?.length ||
        v.header
      )
        return false;
      if (classic.some((old) => same(old, v))) return true;
      if (
        v.sections?.some(
          (s) => s.visibility || s.heading || s.visible !== undefined,
        )
      )
        return false;
      const cards = [
        ...(v.cards || []),
        ...(v.sections || []).flatMap((s) => s.cards || []),
      ];
      const c = cards[0];
      if (
        cards.length !== 1 ||
        !c ||
        c.visibility ||
        c.tap_action ||
        c.hold_action ||
        c.double_tap_action
      )
        return false;
      return ["custom:hecs-overview", "custom:hecs-power-flow"].includes(
        c.type,
      );
    });
  }
  async function provision(hass) {
    const ws = (msg) => hass.callWS(msg);
    const nav = (action, hidden = 0) =>
      ws({ type: "hecs/navigation", action, hidden });
    const result = await nav("claim");
    if (result.state !== "install") return;
    const list = () => ws({ type: "lovelace/dashboards/list" });
    const load = async (path) => {
      try {
        return await ws({ type: "lovelace/config", url_path: path });
      } catch (err) {
        if (err.code === "config_not_found") return null;
        throw err;
      }
    };
    const update = (d, visible) =>
      ws({
        type: "lovelace/dashboards/update",
        dashboard_id: d.id,
        show_in_sidebar: visible,
      });
    const put = async (path, before, next) => {
      if (!same(before, await load(path))) throw Error("Dashboard changed");
      await ws({ type: "lovelace/config/save", url_path: path, config: next });
      if (!same(next, await load(path)))
        throw Error("Dashboard save could not be verified");
    };
    try {
      const boards = await list();
      const ov = boards.find((d) => d.url_path === "lovelace");
      const cfg = await load(null);
      const editable =
        ov?.mode === "storage" &&
        !ov?.require_admin &&
        Array.isArray(cfg?.views) &&
        !cfg.strategy &&
        cfg.views.length > 0;
      let where = "overview",
        path = null;
      if (
        editable &&
        !cfg.views.some((v) => v.path === tab || v.title === title)
      ) {
        await put(null, cfg, { ...cfg, views: [...cfg.views, view] });
      } else if (!editable || !cfg.views.some(exists)) {
        // A built-in, YAML or conflicting Overview stays entirely untouched.
        where = "standalone";
        path = separate;
        let saved = boards.find((d) => d.url_path === path);
        if (!saved) {
          saved = await ws({
            type: "lovelace/dashboards/create",
            url_path: path,
            title,
            icon: "mdi:home-lightning-bolt-outline",
            require_admin: false,
            show_in_sidebar: false,
            mode: "storage",
          });
          await put(path, null, { views: [view] });
        } else {
          if (
            saved.mode !== "storage" ||
            saved.require_admin ||
            saved.title !== title
          )
            throw Error("Reserved URL is in use");
          const prior = await load(path);
          if (
            prior === null &&
            !saved.show_in_sidebar &&
            saved.icon === "mdi:home-lightning-bolt-outline"
          ) {
            await put(path, null, { views: [view] });
          } else if (!prior?.views?.some(exists))
            throw Error("Reserved URL is in use");
        }
        if (!saved.show_in_sidebar) await update(saved, true);
        if (
          !(await list()).some((d) => d.url_path === path && d.show_in_sidebar)
        )
          throw Error("Shortcut unavailable");
      }
      if (!(await load(path))?.views?.some(exists))
        throw Error("Tab unavailable");
      let hidden = 0;
      for (const board of boards.filter(
        (d) => d.show_in_sidebar && standalone(d),
      )) {
        const old = await load(board.url_path);
        if (!generated(old, result.classic)) continue;
        const current = (await list()).find((d) => d.id === board.id);
        if (!same(board, current) || !same(old, await load(board.url_path)))
          continue;
        await update(board, false);
        hidden++;
      }
      await nav(where, hidden);
    } catch (error) {
      await nav("retry");
      console.warn(
        "HECS could not finish dashboard setup. Existing views have been kept.",
      );
    }
  }
  // Wait for the administrator's frontend and the registered card modules.
  async function ready(i = 0) {
    const hass = document.querySelector("home-assistant")?.hass;
    if (hass?.user && !hass.user.is_admin) return;
    if (
      hass?.connected &&
      hass.user?.is_admin &&
      hass.services?.hecs &&
      ["hecs-overview", "hecs-power-flow", "hecs-home"].every((key) =>
        customElements.get(key),
      )
    ) {
      try {
        await provision(hass);
        return;
      } catch {
        /* Integration may still be starting. */
      }
    }
    if (i < 90) setTimeout(() => ready(i + 1), Math.min(3000, 250 * (i + 1)));
  }
  ready();
})();
