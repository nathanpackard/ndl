import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Nav, SideColumn } from "./index";

const places = [{ name: "Home", href: "/" }, { name: "Settings", href: "/settings", admin: true }, { name: "Account", href: "/me" }];

function phone(on: boolean) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({ matches: on && q.includes("700px"), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
}

afterEach(() => { cleanup(); localStorage.clear(); delete (window as { matchMedia?: unknown }).matchMedia; });

describe("Nav", () => {
  it("marks the page you are on and hides admin-only places from anyone else", () => {
    const { rerender } = render(<Nav places={places} current="/me" />);
    expect(screen.getByRole("link", { name: "Account" }).getAttribute("aria-current")).toBe("page");
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    rerender(<Nav places={places} current="/me" admin />);
    expect(screen.getByRole("link", { name: "Settings" })).toBeTruthy();
  });
});

describe("SideColumn", () => {
  it("has a Menu tab and an assistant tab, and arrow keys move between them", () => {
    phone(false);
    render(<SideColumn places={places} storageKey="k" assistant={{ label: "Guide", children: <p>ask me</p> }} />);
    expect(screen.getByRole("tab", { name: "Menu" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("ask me").closest("[hidden]")).not.toBeNull();
    fireEvent.keyDown(screen.getByRole("tablist"), { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Guide" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("ask me").closest("[hidden]")).toBeNull();
  });

  it("collapses and expands, remembered under the caller's key", () => {
    phone(false);
    const { unmount } = render(<SideColumn places={places} storageKey="mine" />);
    fireEvent.click(screen.getByRole("button", { name: /Hide/ }));
    expect(localStorage.getItem("mine")).toBe("closed");
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    unmount();
    render(<SideColumn places={places} storageKey="mine" />);
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Menu" }));
    expect(screen.getByRole("link", { name: "Home" })).toBeTruthy();
    expect(localStorage.getItem("mine")).toBe("open");
  });

  it("on a phone is a bottom bar that opens a sheet, and Escape closes it", () => {
    phone(true);
    render(<SideColumn places={places} storageKey="k" assistant={{ label: "Guide", children: <p>ask me</p> }} />);
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull();
    const bar = screen.getByRole("toolbar");
    fireEvent.click(bar.querySelectorAll("button")[1]);
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText("ask me").closest("[hidden]")).toBeNull();
    act(() => { fireEvent.keyDown(document, { key: "Escape" }); });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
