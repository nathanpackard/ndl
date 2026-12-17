// The Markdown an answer is written in, as page elements. Small on purpose (no package): headings, paragraphs, lists,
// tables, code, bold, italic and links. It builds elements and never HTML, so nothing in an answer can run.
import { type ReactNode } from "react";

type Open = ((path: string) => void) | undefined;

const INLINE = /(`[^`\n]+`)|\*\*(?=\S)([\s\S]+?\S)\*\*|(?<![\w*])\*(?=[^\s*])([^*\n]*[^\s*])\*(?![\w*])|\[([^\]\n]+)\]\(([^)\s]+)\)/g;

function inline(text: string, open: Open): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    out.push(text.slice(at, m.index));
    at = m.index! + m[0].length;
    const [all, code, bold, italic, label, href] = m;
    const key = m.index;
    if (code) out.push(<code key={key}>{code.slice(1, -1)}</code>);
    else if (bold) out.push(<strong key={key}>{inline(bold, open)}</strong>);
    else if (italic) out.push(<em key={key}>{inline(italic, open)}</em>);
    else if (/^https?:\/\//.test(href)) out.push(<a key={key} href={href} target="_blank" rel="noopener noreferrer">{label}</a>);
    else if (open && /^[\w./-]+\.md$/.test(href)) out.push(<a key={key} href="#" onClick={(e) => { e.preventDefault(); open(href); }}>{label}</a>);
    else out.push(all);
  }
  out.push(text.slice(at));
  return out;
}

const HEADING = /^\s{0,3}(#{1,6})\s+(.*)$/, BULLET = /^(\s*)(?:[-*+]|(\d+)[.)])\s+(.*)$/, FENCE = /^\s*(```|~~~)/;
const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
const isRule = (line: string | undefined) => !!line && /^\s*\|?[\s:|-]*-{3,}[\s:|-]*$/.test(line) && line.includes("|");
const startsBlock = (line: string, next: string | undefined) => HEADING.test(line) || BULLET.test(line) || FENCE.test(line) || (line.includes("|") && isRule(next));

export function Markdown({ text, onDocument }: { text: string; onDocument?: (path: string) => void }) {
  const lines = text.split("\n"), out: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i], key = i;
    const heading = line.match(HEADING), bullet = line.match(BULLET);
    if (!line.trim()) i++;
    else if (FENCE.test(line)) {
      const body: string[] = [];
      for (i++; i < lines.length && !FENCE.test(lines[i]); i++) body.push(lines[i]);
      i++;
      out.push(<pre key={key} className="ai-code">{body.join("\n")}</pre>);
    } else if (heading) {
      const Tag = `h${Math.min(6, heading[1].length + 2)}` as "h3";
      out.push(<Tag key={key}>{inline(heading[2], onDocument)}</Tag>);
      i++;
    } else if (line.includes("|") && isRule(lines[i + 1])) {
      const head = cells(line), rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) rows.push(cells(lines[i]));
      out.push(
        <table key={key}>
          <thead><tr>{head.map((c, n) => <th key={n}>{inline(c, onDocument)}</th>)}</tr></thead>
          <tbody>{rows.map((r, n) => <tr key={n}>{r.map((c, m) => <td key={m}>{inline(c, onDocument)}</td>)}</tr>)}</tbody>
        </table>,
      );
    } else if (bullet) {
      // (a deeper item is shown indented rather than as a list inside a list)
      const ordered = !!bullet[2], items: { indent: number; text: string }[] = [];
      for (; i < lines.length; i++) {
        const item = lines[i].match(BULLET);
        if (item && !!item[2] !== ordered && item[1].length <= bullet[1].length) break;
        if (item) items.push({ indent: item[1].length - bullet[1].length, text: item[3] });
        else if (lines[i].trim() && /^\s/.test(lines[i])) items[items.length - 1].text += " " + lines[i].trim();
        else break;
      }
      const list = items.map((it, n) => <li key={n} className={it.indent > 1 ? "ai-deeper" : undefined}>{inline(it.text, onDocument)}</li>);
      out.push(ordered ? <ol key={key} start={Number(bullet[2])}>{list}</ol> : <ul key={key}>{list}</ul>);
    } else {
      const para = [line];
      for (i++; i < lines.length && lines[i].trim() && !startsBlock(lines[i], lines[i + 1]); i++) para.push(lines[i]);
      out.push(<p key={key}>{inline(para.join("\n"), onDocument)}</p>);
    }
  }
  return <div className="ai-text">{out}</div>;
}
