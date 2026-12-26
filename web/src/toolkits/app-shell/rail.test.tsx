import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RailNav, type RailItem } from "./index";

const items: RailItem[] = [
  { id: "apps", label: "Apps", href: "/", icon: ["M4 4h16"], current: true },
  { id: "computer", label: "Computer", href: "/settings", icon: ["M4 12h16"], needs: "admin" },
  { id: "foryou", label: "For you", panel: true, controls: "pane", icon: ["M4 16h16"], count: 3 },
];

afterEach(() => { cleanup(); localStorage.clear(); });

describe("RailNav", () => {
  it("makes places links with aria-current and panels buttons with aria-expanded and aria-controls, counts in the name", () => {
    render(<RailNav items={items} />);
    expect(screen.getByRole("navigation", { name: "Main" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Apps" }).getAttribute("aria-current")).toBe("page");
    expect(screen.queryByRole("link", { name: "Computer" })).toBeNull();
    const panel = screen.getByRole("button", { name: "For you, 3 waiting" });
    expect(panel.getAttribute("aria-expanded")).toBe("false");
    expect(panel.getAttribute("aria-controls")).toBe("pane");
  });

  it("shows the admin's place to the admin, and toggles a panel", () => {
    const on = vi.fn();
    render(<RailNav items={items} role="admin" onToggle={on} />);
    expect(screen.getByRole("link", { name: "Computer" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "For you, 3 waiting" }));
    expect(on).toHaveBeenCalledWith("foryou", true);
  });

  it("has one tab stop and arrow keys move it", () => {
    render(<RailNav items={items} role="admin" />);
    const links = screen.getAllByRole("link");
    expect(links[0].tabIndex).toBe(0);
    expect(links[1].tabIndex).toBe(-1);
    fireEvent.keyDown(screen.getByRole("navigation"), { key: "ArrowDown" });
    expect(document.activeElement).toBe(links[1]);
    fireEvent.keyDown(screen.getByRole("navigation"), { key: "End" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "For you, 3 waiting" }));
  });

  it("labels the first visits and then stops", () => {
    for (let i = 0; i < 3; i++) { render(<RailNav items={items} />); expect(document.querySelector(".app-rail-labelled")).not.toBeNull(); cleanup(); }
    render(<RailNav items={items} />);
    expect(document.querySelector(".app-rail-labelled")).toBeNull();
  });
});
