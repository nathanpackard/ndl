// The home page: everything the person is working on, as cards, with search and the ways to start something new.
import { type ReactNode, useState } from "react";
import "./theme.css";

export interface HomeItem {
  id: string;
  title: string;
  href: string;
  subtitle?: string;
  status?: string;
  /** a picture's address; null shows a placeholder, leaving it out shows none */
  image?: string | null;
}

export interface HomeProps {
  /** "My films", "My books" */
  title: string;
  items: HomeItem[];
  /** buttons beside the heading (New…, Open…) */
  actions?: ReactNode;
  /** what to say when there's nothing yet */
  empty?: string;
  noPicture?: string;
  /** shown above the cards (a form that just opened, work in progress) */
  children?: ReactNode;
}

export function Home({ title, items, actions, empty = "Nothing here yet.", noPicture = "No picture yet", children }: HomeProps) {
  const [search, setSearch] = useState("");
  const wanted = search.trim().toLowerCase();
  const shown = items.filter((i) => `${i.title} ${i.subtitle ?? ""}`.toLowerCase().includes(wanted));
  return (
    <>
      <div className="shell-home-head">
        <h1>{title}</h1>
        {actions}
      </div>
      {items.length > 0 && (
        <input className="shell-home-search" type="search" placeholder={`Search ${title.toLowerCase()}`} aria-label={`Search ${title.toLowerCase()}`} value={search} onChange={(e) => setSearch(e.target.value)} />
      )}
      {children}
      {items.length === 0 && <p className="muted">{empty}</p>}
      {items.length > 0 && shown.length === 0 && <p className="muted">Nothing matches.</p>}
      <div className="shell-cards">
        {shown.map((i) => (
          <a className="card shell-card" key={i.id} href={i.href}>
            {i.image ? <img src={i.image} alt="" /> : i.image === null ? <div className="shell-nopicture">{noPicture}</div> : null}
            <h2>{i.title}</h2>
            {i.subtitle && <p className="muted">{i.subtitle}</p>}
            {i.status && <p>{i.status}</p>}
          </a>
        ))}
      </div>
    </>
  );
}
