import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import table from "./amount-table.json";
import { amount, KeepsCard, Meter, SettingsPage, SettingsSection, WhoBadge, sizeWords } from "./index";

afterEach(cleanup);

describe("settings pieces", () => {
  it("says who may change a section, and that it is not you", () => {
    render(<WhoBadge who="creator" you={false} />);
    expect(screen.getByText("Only the app's creator")).toBeTruthy();
    expect(screen.getByText("(not you)")).toBeTruthy();
  });

  it("leaves controls off, with the reason, when the person may not change them", () => {
    render(
      <SettingsPage>
        <SettingsSection title="Who can open this" who="creator" canChange={false} why="Ask the creator.">
          <button>Make public</button>
        </SettingsSection>
      </SettingsPage>,
    );
    expect(screen.getByRole("button", { name: "Make public" }).matches(":disabled")).toBe(true);
    expect(screen.getByText("Ask the creator.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Settings" })).toBeTruthy();
  });

  it("is not a main landmark of its own (the shell has one; main inside main is invalid)", () => {
    const { container } = render(<SettingsPage><p>x</p></SettingsPage>);
    expect(container.querySelector("main")).toBeNull();
    expect(container.querySelector(".set-page")).toBeTruthy();
  });

  it("leaves controls on for someone who may, and shows the status", () => {
    render(<SettingsSection title="Name" who="owner" status="Saved."><button>Rename</button></SettingsSection>);
    expect(screen.getByRole("button", { name: "Rename" }).matches(":disabled")).toBe(false);
    expect(screen.getByRole("status").textContent).toBe("Saved.");
  });

  it("shows what is left of an allowance in words, and a missing limit as such", () => {
    const { rerender } = render(<Meter label="AI" used={30} limit={120} period="this month" resetsAt={1769904000} reset="resets 1 February" />);
    expect(screen.getByText("90 of 120 left this month, resets 1 February.")).toBeTruthy();
    rerender(<Meter label="AI" used={30} limit={null} period="this month" resetsAt={1769904000} reset="resets 1 February" />);
    expect(screen.getByText("No limit set. 30 used this month, resets 1 February.")).toBeTruthy();
  });

  it("says when it resets, or that it never does: a level has no reset", () => {
    const { rerender } = render(<Meter label="Saved" used={5} limit={10} period="kept" noReset />);
    expect(screen.getByText("5 of 10 left. No reset: it's how much you keep.")).toBeTruthy();
    rerender(<Meter label="AI" used={1} limit={10} period="today" resetsAt={null} />);
    expect(screen.getByText("9 of 10 left today, resets with your next use.")).toBeTruthy();
  });

  it("a keeps card says it has no reset", () => {
    render(<KeepsCard rows={[{ label: "Books", bytes: 10 }]} />);
    expect(screen.getByText("No reset: it's how much you keep.")).toBeTruthy();
  });

  it("a meter must say its period and reset, or that it has none (a type error otherwise)", () => {
    // @ts-expect-error neither a reset nor an explicit no-reset
    const bad = <Meter label="x" used={1} limit={2} period="today" />;
    expect(bad).toBeTruthy();
  });

  it("sizes in plain words and never guesses", () => {
    expect(sizeWords(0)).toBe("0 bytes");
    expect(sizeWords(5 * 1024 * 1024)).toBe("5 MB");
    expect(sizeWords(null)).toBe("unknown");
    expect(sizeWords(2048, false)).toBe("at least 2 KB");
  });

  it("says amounts in a person's own units, the same as Python (one table)", () => {
    for (const [n, unit, words] of table as [number, string, string][]) expect(amount(n, unit)).toBe(words);
  });

  it("shows a meter in its unit", () => {
    render(<Meter label="AI" used={0} limit={2400} unit="credits" period="this month" resetsAt={1769904000} reset="resets 1 February" />);
    expect(screen.getByText("$24.00 of $24.00 left this month, resets 1 February.")).toBeTruthy();
  });

  it("lists what the app keeps", () => {
    render(<KeepsCard rows={[{ label: "Pictures", bytes: 1536 }, { label: "Cache", bytes: null }]} />);
    expect(screen.getByText("1.5 KB")).toBeTruthy();
    expect(screen.getByText("unknown")).toBeTruthy();
  });
});
