// app-shell toolkit: the icon rail for plain pages (Bugalug's own); the same classes, ARIA and keys as the React <RailNav>. One list of items, each a place or a panel.
//   window.appRail({ label, items, role, key, id, fixed, host, onPanel }) builds <nav class="app-rail"> and returns
//   { nav, setItems(items), setRole(role), open(id|null), openId(), setCount(id, n, word), setMark(id, text, cls) }.
//   item = { id, label, title?, icon: [svg path "d" strings], href? (a place: a link, aria-current when it is the page) | panel: true (a button: aria-expanded, aria-controls),
//            controls?: id of the panel's element, pane?: the panel's element (the rail hides and shows it), needs?: "creator" | "admin" (shown to that role; the admin sees all), hidden?, current?, count?, note? }
//   Labels: shown under the icons for the first three visits (remembered under `key`), on hover and on keyboard focus, and always in the phone bottom bar. The accessible name carries the count
//   or note ("For you, 3 waiting"). One tab stop; arrow keys, Home and End move within the rail. Escape closes an open panel that has a pane. A document event "apprail:panel" (detail { id, open }) says which panel is open.
//   Role is a courtesy (the server decides what a person may open). Text only, never HTML.
(() => {
  const NS = "http://www.w3.org/2000/svg", VISITS = 3;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  const store = { get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private window: just not remembered */ } } };
  const svg = (paths) => {
    const s = document.createElementNS(NS, "svg");
    [["width", "22"], ["height", "22"], ["viewBox", "0 0 24 24"], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "1.7"], ["stroke-linecap", "round"], ["stroke-linejoin", "round"], ["aria-hidden", "true"], ["focusable", "false"]].forEach(([k, v]) => s.setAttribute(k, v));
    (paths || []).forEach((d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.appendChild(p); });
    return s;
  };
  const sees = (item, role) => !item.hidden && (!item.needs || role === "admin" || (item.needs === "creator" && role === "creator"));
  const name = (item) => (item.count ? item.label + ", " + item.count + " " + (item.word || "waiting") : item.note ? item.label + ", " + item.note : item.label);

  window.appRail = (opts) => {
    opts = opts || {};
    const key = opts.key || "app.rail";
    let items = opts.items || [], role = opts.role || "member", openId = null, focusId = null;
    const nav = el("nav", "app-rail"); nav.setAttribute("aria-label", opts.label || "Main"); if (opts.id) nav.id = opts.id;
    if (opts.fixed) { nav.classList.add("app-rail-fixed"); document.body.classList.add("app-rail-on"); }
    const visits = parseInt(store.get(key + ".visits") || "0", 10) || 0;
    if (visits < VISITS) nav.classList.add("app-rail-labelled");
    store.set(key + ".visits", String(visits + 1));
    const nodes = {};

    const refresh = (item) => {
      const n = nodes[item.id]; if (!n) return;
      n.setAttribute("aria-label", name(item)); n.title = item.title || item.label;
      n.classList.toggle("has-count", !!item.count); n.classList.toggle("has-update", item.mark === "update"); n.classList.toggle("urgent", item.mark === "urgent");
      const badge = n.querySelector(".app-rail-badge"); if (badge) badge.textContent = item.count ? String(item.count) : "";
    };
    const visible = () => items.filter((i) => sees(i, role));
    const roving = () => { const vis = visible(); const f = vis.find((i) => i.id === focusId) || vis.find((i) => i.current) || vis[0]; vis.forEach((i) => { nodes[i.id].tabIndex = f && i.id === f.id ? 0 : -1; }); focusId = f ? f.id : null; };
    const paintOpen = () => { items.forEach((i) => { if (i.panel && nodes[i.id]) nodes[i.id].setAttribute("aria-expanded", String(openId === i.id)); if (i.pane) i.pane.hidden = openId !== i.id; }); };
    function open(id) {
      const next = id && items.some((i) => i.id === id && i.panel && sees(i, role)) ? id : null;
      if (next === openId) return;
      openId = next; paintOpen();
      document.dispatchEvent(new CustomEvent("apprail:panel", { detail: { id: next, open: !!next } }));
    }
    const build = () => {
      nav.textContent = ""; Object.keys(nodes).forEach((k) => delete nodes[k]);
      visible().forEach((item) => {
        const n = item.href ? el("a", "app-rail-item") : el("button", "app-rail-item");
        if (item.href) { n.href = item.href; if (item.current) n.setAttribute("aria-current", "page"); }
        else { n.type = "button"; n.setAttribute("aria-expanded", "false"); const c = item.controls || (item.pane && item.pane.id); if (c) n.setAttribute("aria-controls", c); }
        n.dataset.id = item.id; n.dataset.pane = item.id;
        const label = el("span", "app-rail-label", item.label); label.setAttribute("aria-hidden", "true");
        const badge = el("span", "app-rail-badge"); badge.setAttribute("aria-hidden", "true");
        n.append(svg(item.icon), label, badge);
        n.addEventListener("focus", () => { focusId = item.id; roving(); });
        if (item.panel) n.addEventListener("click", () => {
          const was = openId === item.id; open(was ? null : item.id);
          if (opts.onPanel) opts.onPanel(item.id, openId === item.id, item);
        });
        nodes[item.id] = n; nav.appendChild(n); refresh(item);
      });
      roving(); paintOpen();
    };
    nav.addEventListener("keydown", (ev) => {
      const vis = visible(); if (!vis.length) return;
      const at = Math.max(0, vis.findIndex((i) => i.id === focusId)); let to = null;
      if (ev.key === "ArrowDown" || ev.key === "ArrowRight") to = (at + 1) % vis.length;
      else if (ev.key === "ArrowUp" || ev.key === "ArrowLeft") to = (at - 1 + vis.length) % vis.length;
      else if (ev.key === "Home") to = 0; else if (ev.key === "End") to = vis.length - 1;
      if (to === null) return;
      ev.preventDefault(); focusId = vis[to].id; roving(); nodes[focusId].focus();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape" || !openId) return;
      const item = items.find((i) => i.id === openId); if (!item || !item.pane) return;
      open(null); if (opts.onPanel) opts.onPanel(item.id, false, item); if (nodes[item.id]) nodes[item.id].focus();
    });
    (opts.host || document.body).appendChild(nav);
    build();
    return {
      nav, open, openId: () => openId,
      setItems: (list) => { items = list || []; if (openId && !items.some((i) => i.id === openId && sees(i, role))) openId = null; build(); },
      setRole: (r) => { role = r || "member"; if (openId && !items.some((i) => i.id === openId && sees(i, role))) openId = null; build(); },
      setCount: (id, n, word) => { const i = items.find((x) => x.id === id); if (i) { i.count = n > 0 ? n : 0; if (word) i.word = word; refresh(i); } },
      setMark: (id, text, mark) => { const i = items.find((x) => x.id === id); if (i) { i.note = text || ""; i.mark = mark || ""; refresh(i); } },
    };
  };
})();
