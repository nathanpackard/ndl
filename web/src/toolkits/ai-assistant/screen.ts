// What is on the screen right now, in words, for the assistant: which buttons and fields there are, which are switched off (and the
// reason the page gives, if it gives one), and what the page's status and error lines say. It carries no typed text and no password
// field: only that there is some. Sent with the page's own context, so it is under the same switch ("what the page tells it").

const MAX = 3500;

const clean = (text: string | null | undefined) => (text ?? "").replace(/\s+/g, " ").trim();

function nameOf(el: Element): string {
  const labelled = el.getAttribute("aria-label");
  if (labelled) return clean(labelled);
  const id = el.getAttribute("id");
  const label = id ? el.ownerDocument.querySelector(`label[for="${CSS.escape(id)}"]`) : el.closest("label");
  if (label) {
    const copy = label.cloneNode(true) as Element;       // (a label that wraps its field holds the field's own text: not the name)
    copy.querySelectorAll("input, textarea, select, option").forEach((x) => x.remove());
    return clean(copy.textContent).slice(0, 60);
  }
  const own = /^(input|textarea|select)$/i.test(el.tagName) ? "" : el.textContent;
  return clean(el.getAttribute("placeholder") || own || el.getAttribute("title")).slice(0, 60);
}

function shown(el: Element): boolean {
  const html = el as HTMLElement;
  return !(html.hidden || el.closest("[hidden]") || el.getAttribute("aria-hidden") === "true");
}

export function screenSummary(root: ParentNode = document.body): string {
  const skip = (el: Element) => !!el.closest(".ai-panel, [data-private]") || !shown(el);
  const on: string[] = [], off: string[] = [], fields: string[] = [], said: string[] = [];
  root.querySelectorAll("button, [role=button], a.btn").forEach((el) => {
    if (skip(el)) return;
    const name = nameOf(el);
    if (!name) return;
    const why = clean(el.getAttribute("title"));
    const isOff = (el as HTMLButtonElement).disabled || el.getAttribute("aria-disabled") === "true";
    (isOff ? off : on).push(isOff && why ? `${name} (${why})` : name);
  });
  root.querySelectorAll("input, textarea, select").forEach((el) => {
    const field = el as HTMLInputElement;
    if (skip(el) || ["hidden", "password", "file"].includes(field.type)) return;
    const name = nameOf(el);
    if (!name) return;
    const state = field.disabled ? "switched off" : field.type === "checkbox" ? (field.checked ? "ticked" : "not ticked")
      : field.value ? `has text (${field.value.length} characters)` : "empty";
    fields.push(`${name}: ${state}`);
  });
  root.querySelectorAll("[role=status], [role=alert], .error, .flag, .muted[role]").forEach((el) => {
    if (skip(el)) return;
    const text = clean(el.textContent).slice(0, 300);
    if (text && !said.includes(text)) said.push(text);
  });
  const lines = [
    on.length ? `Buttons you can press: ${on.join("; ")}.` : "",
    off.length ? `Buttons switched off: ${off.join("; ")}.` : "",
    fields.length ? `Fields: ${fields.join("; ")}.` : "",
    said.length ? `The page says: ${said.join(" | ")}` : "",
  ].filter(Boolean);
  return lines.length ? `What is on the screen right now:\n${lines.join("\n")}`.slice(0, MAX) : "";
}
