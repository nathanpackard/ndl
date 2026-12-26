# app-shell toolkit: notes for the coding assistant

The app's frame and look. A pinned copy: never edit it; Bugalug upgrades it.

- `main.tsx`: `import "@toolkits/app-shell/theme.css";` before the app's own stylesheet.
- `<AppShell brand=… back=… title=… actions=… panes=…>` around every page. Panels (the assistant, jobs,
  comments) are `panes`; don't build another side bar.
- A page that owns what its panels show (they need its data) uses `<Docked panes=…>` inside the page instead.
- `<Home title="My films" items=… actions=…>` for the list of what the person is working on.
- **To change the look,** set the variables (`--accent`, `--bg`, `--surface`, `--ink`, `--line`, `--serif`…)
  or restyle a class in the app's own stylesheet: it always wins over the toolkit's. Don't copy the theme
  into the app, and don't define again what it already has (`.btn`, `.link`, `.card`, `.row`, `.muted`).
- `<Tabs tabs=[{id,label,title?,badge?,badgeFull?,needsYou?}] value=… onChange=… label=…>` for any row of tabs (the ai-assistant panel's look: flat tabs, accent underline; its own keys and keyboard keys: Arrow/Home/End);
  don't style tabs yourself. (Bugalug's plain pages use `tabs.js`/`tabs.css`, the same classes.)
- Settings screens: build them from `<SettingsPage>` / `<SettingsSection title who canChange why>`; show an allowance with `<Meter>`, what the app keeps with `<KeepsCard>`. They only show what the app's own typed API returned. `canChange={false}` is a courtesy: the server must refuse the change itself, never rely on the component.
- The left column of places: `<SideColumn places=[{name,href,admin?}] admin current storageKey assistant={{label, children}}>` (a Menu tab, an assistant tab, collapse remembered under `storageKey`, a bottom bar and sheet on a phone), or just `<Nav places=… current=… admin=…>`. Don't build a second side menu or phone bar. (Prefer the icon rail below for new work: one menu, not two.) `admin` only hides places; the server must refuse, never the menu.
- The icon rail: `<RailNav items=[{id,label,icon:[svg path d],href? | panel?,controls?,needs?,count?,note?}] role label openId onToggle>` (places are links with `aria-current`, panels are buttons with `aria-expanded`/`aria-controls`; labels on the first visits, on hover and focus and in the phone bottom bar; arrow keys; counts in the accessible name). Bugalug's plain pages use `rail.js`/`rail.css`, the same classes. One rail, never a second menu.
