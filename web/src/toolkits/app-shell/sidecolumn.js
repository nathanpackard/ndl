// app-shell toolkit: the left column for plain pages (Bugalug's own); the same classes, ARIA and keys as the React <SideColumn> / <Nav>. Needs tabs.js first (window.appTabs).
//   window.appNav(box, places, { current, admin, label })  fills a box with the places (text only, never HTML); places = [[name, href, adminOnly]]
//   window.appSide({ key, label, places, current, admin, assistant: { id, label, title, paneId }, toggleBefore, id }) builds the column on document.body and returns
//   { side, panes: { menu, [assistant.id] }, setAdmin(bool), open(bool) }. Open/closed is remembered under `key`; on a phone a bottom bar opens it as a sheet and Escape closes it.
//   It sends a document event "appside:tab" (detail: the tab id) when a tab is shown, so a panel can focus itself.
(() => {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  const store = { get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private window: just not remembered */ } } };

  window.appNav = (box, places, o) => {
    o = o || {}; box.textContent = ""; box.classList.add("app-nav");
    places.filter((p) => !p[2] || o.admin).forEach(([name, href]) => {
      const a = document.createElement("a"); a.href = href; a.textContent = name;
      if (href === o.current) a.setAttribute("aria-current", "page");
      box.appendChild(a);
    });
  };

  window.appSide = (opts) => {
    const label = opts.label || "Menu", asst = opts.assistant || null, ids = ["menu"].concat(asst ? [asst.id] : []);
    const both = asst ? label + " and " + asst.label : label;
    const phone = window.matchMedia ? window.matchMedia("(max-width: 700px)") : { matches: false, addEventListener() {} };
    let deskOpen = store.get(opts.key) !== "closed", sheetOpen = false, tab = "menu", admin = !!opts.admin;

    const side = el("aside", "app-side"); if (opts.id) side.id = opts.id; side.setAttribute("aria-label", both);
    const head = el("div", "app-side-head"), tabsBox = el("div");
    const pane = {};
    ids.forEach((id) => { const p = el("div", "app-side-pane"); p.id = "appSidePane-" + id; p.setAttribute("role", "tabpanel"); p.setAttribute("aria-labelledby", "appSideTab-" + id); pane[id] = p; });
    const tabs = window.appTabs(tabsBox, { label: both, controls: (id) => "appSidePane-" + id, onSelect: (id) => show(id),
      tabs: [{ id: "menu", label, title: "The places" }].concat(asst ? [{ id: asst.id, label: asst.label, title: asst.title }] : []) });
    ids.forEach((id) => { tabs.buttons[id].id = "appSideTab-" + id; });
    const hide = el("button", "btn app-side-hide", "Hide"); hide.type = "button"; hide.setAttribute("aria-label", "Hide the " + label.toLowerCase());
    head.append(tabsBox, hide);
    const menu = el("nav", "app-nav"); menu.setAttribute("aria-label", "Places"); pane.menu.appendChild(menu);
    if (asst && asst.paneId) pane[asst.id].id = asst.paneId;
    side.append(head, ...ids.map((id) => pane[id]));

    const toggle = el("button", "btn app-side-toggle", label); toggle.type = "button"; toggle.setAttribute("aria-controls", side.id || "appSide");
    if (!side.id) side.id = "appSide";
    const bar = el("div", "app-side-bar"); bar.setAttribute("role", "toolbar"); bar.setAttribute("aria-label", both);
    const barBtn = {};
    [["menu", label]].concat(asst ? [[asst.id, asst.label]] : []).forEach(([id, text]) => {
      const b = el("button", "btn", text); b.type = "button"; b.setAttribute("aria-controls", side.id);
      b.addEventListener("click", () => { if (sheetOpen && tab === id) open(false); else { tab = id; open(true); } });
      barBtn[id] = b; bar.appendChild(b);
    });
    if (opts.toggleBefore && opts.toggleBefore.parentNode) opts.toggleBefore.parentNode.insertBefore(toggle, opts.toggleBefore);
    document.body.append(side, bar);

    const apply = () => {
      const isPhone = phone.matches, shown = isPhone ? sheetOpen : deskOpen;
      side.hidden = !shown; side.setAttribute("role", isPhone ? "dialog" : "complementary");
      toggle.setAttribute("aria-expanded", String(shown));
      tabs.select(tab);
      ids.forEach((id) => { pane[id].hidden = tab !== id; barBtn[id].setAttribute("aria-expanded", String(shown && tab === id)); });
      document.body.classList.add("app-side-col");
      document.body.classList.toggle("app-side-docked", shown && !isPhone);
    };
    function show(id) { tab = id; apply(); document.dispatchEvent(new CustomEvent("appside:tab", { detail: id })); }
    function open(on) {
      if (phone.matches) sheetOpen = on; else { deskOpen = on; store.set(opts.key, on ? "open" : "closed"); }
      apply();
      if (on) document.dispatchEvent(new CustomEvent("appside:tab", { detail: tab })); else (phone.matches ? barBtn[tab] : toggle).focus();
    }
    toggle.addEventListener("click", () => open(side.hidden));
    hide.addEventListener("click", () => open(false));
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && phone.matches && sheetOpen) open(false); });
    if (phone.addEventListener) phone.addEventListener("change", apply);
    const paint = () => window.appNav(menu, opts.places || [], { current: opts.current, admin });
    paint(); apply();
    return { side, panes: pane, toggle, setAdmin: (a) => { admin = !!a; paint(); }, open };
  };
})();
