// app-shell toolkit: tabs for plain pages (Bugalug's own). window.appTabs(box, { label, tabs: [{ id, label, title }], selected, controls, badgeId, onSelect }) makes the same
// markup and keyboard rules as the React <Tabs>: role=tablist/tab, aria-selected, the active tab .on, roving tabindex, Arrow/Home/End, hover titles, an optional badge.
// Text only, never HTML. Returns { select(id), badge(id, short, { needs, full }), buttons }.
(() => {
  window.appTabs = (box, opts) => {
    box.classList.add("app-tabs"); box.setAttribute("role", "tablist"); if (opts.label) box.setAttribute("aria-label", opts.label);
    const btns = {}, badges = {}, ids = opts.tabs.map((t) => t.id);
    let current = null;
    const select = (id, focus) => {
      if (!btns[id]) return;
      current = id;
      ids.forEach((i) => { const on = i === id; btns[i].classList.toggle("on", on); btns[i].setAttribute("aria-selected", String(on)); btns[i].tabIndex = on ? 0 : -1; });
      if (focus) btns[id].focus();
    };
    opts.tabs.forEach((t) => {
      const b = document.createElement("button"); b.type = "button"; b.className = "app-tab"; b.setAttribute("role", "tab"); b.dataset.tab = t.id;
      if (t.title) b.title = t.title;
      if (opts.controls) b.setAttribute("aria-controls", opts.controls(t.id));
      b.appendChild(document.createTextNode(t.label));
      const badge = document.createElement("span"); badge.className = "app-tab-badge"; badge.hidden = true;
      if (opts.badgeId) badge.id = opts.badgeId(t.id);
      b.appendChild(badge); badges[t.id] = badge;
      b.addEventListener("click", () => { select(t.id); if (opts.onSelect) opts.onSelect(t.id); });
      btns[t.id] = b; box.appendChild(b);
    });
    box.addEventListener("keydown", (ev) => {
      const at = ids.indexOf(current); let to = -1;
      if (ev.key === "ArrowRight" || ev.key === "ArrowDown") to = (at + 1) % ids.length; else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") to = (at + ids.length - 1) % ids.length;
      else if (ev.key === "Home") to = 0; else if (ev.key === "End") to = ids.length - 1;
      if (to < 0) return;
      ev.preventDefault(); select(ids[to], true); if (opts.onSelect) opts.onSelect(ids[to]);
    });
    const badge = (id, text, o) => {
      const b = badges[id]; if (!b) return;
      b.textContent = ""; b.hidden = !text; b.classList.toggle("needs-you", !!(o && o.needs));
      if (!text) return;
      b.appendChild(document.createTextNode(text));
      const full = o && o.full && o.full !== text ? o.full : ""; b.title = full || text;
      if (full) { const sr = document.createElement("span"); sr.className = "app-tab-sr"; sr.textContent = " (" + full + ")"; b.appendChild(sr); }
    };
    select(opts.selected || ids[0]);
    return { select, badge, buttons: btns };
  };
})();
