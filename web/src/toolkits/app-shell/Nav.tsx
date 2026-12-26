// Nav: a list of places (sidecolumn.css's .app-nav; Bugalug's plain pages make the same markup with sidecolumn.js). Props in, links out: no routes, no fetching.
export interface Place {
  name: string;
  href: string;
  /** shown only when `admin` is true (the server decides who is the admin; hiding is a courtesy, never the rule) */
  admin?: boolean;
}

export function Nav({ places, current, admin, label = "Places" }: { places: Place[]; current?: string; admin?: boolean; label?: string }) {
  return (
    <nav className="app-nav" aria-label={label}>
      {places.filter((p) => !p.admin || admin).map((p) => (
        <a key={p.href} href={p.href} aria-current={p.href === current ? "page" : undefined}>{p.name}</a>
      ))}
    </nav>
  );
}
