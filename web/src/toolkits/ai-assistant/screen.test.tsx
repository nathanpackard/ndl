import { expect, test } from "vitest";
import { screenSummary } from "./screen";

function page(html: string) {
  const root = document.createElement("div");
  root.innerHTML = html;
  document.body.append(root);
  return root;
}

test("it says which buttons are on and which are off, with the reason the page gives", () => {
  const root = page(`
    <button>Save story</button><button disabled title="Waiting for the script to finish">Save script</button>
    <button disabled>Approve</button><button hidden>Secret</button>
    <p role="status">⏳ Working: Write the script.</p>`);
  const said = screenSummary(root);
  expect(said).toContain("Buttons you can press: Save story.");
  expect(said).toContain("Buttons switched off: Save script (Waiting for the script to finish); Approve.");
  expect(said).toContain("The page says: ⏳ Working: Write the script.");
  expect(said).not.toContain("Secret");
});

test("a field is described, never quoted, and a password or the assistant's own panel is left out", () => {
  const root = page(`
    <label>Story <textarea>Once upon a time, a very private tale</textarea></label>
    <label>Title <input value=""></label><input type="password" aria-label="Key" value="hunter2">
    <section class="ai-panel"><button>Send</button><input aria-label="Message"></section>`);
  const said = screenSummary(root);
  expect(said).toContain("Story: has text (37 characters)");
  expect(said).toContain("Title: empty");
  expect(said).not.toMatch(/private tale|hunter2|Key|Send|Message/);
});

test("an empty page says nothing", () => {
  expect(screenSummary(page(""))).toBe("");
});
