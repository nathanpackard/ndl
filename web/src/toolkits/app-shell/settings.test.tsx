import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { KeepsCard, Meter, SettingsPage, SettingsSection, WhoBadge, sizeWords } from "./index";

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
    const { rerender } = render(<Meter label="AI" used={30} limit={120} per="this month" />);
    expect(screen.getByText("90 left of 120 this month")).toBeTruthy();
    rerender(<Meter label="AI" used={30} limit={null} />);
    expect(screen.getByText("30 used, no limit set")).toBeTruthy();
  });

  it("sizes in plain words and never guesses", () => {
    expect(sizeWords(0)).toBe("0 bytes");
    expect(sizeWords(5 * 1024 * 1024)).toBe("5 MB");
    expect(sizeWords(null)).toBe("unknown");
    expect(sizeWords(2048, false)).toBe("at least 2 KB");
  });

  it("lists what the app keeps", () => {
    render(<KeepsCard rows={[{ label: "Pictures", bytes: 1536 }, { label: "Cache", bytes: null }]} />);
    expect(screen.getByText("1.5 KB")).toBeTruthy();
    expect(screen.getByText("unknown")).toBeTruthy();
  });
});
