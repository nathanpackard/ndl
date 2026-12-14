import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { AppShell, Home } from "./index";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("app-shell", () => {
  it("shows the brand at home, and the way back inside something", () => {
    const { rerender } = render(<AppShell brand="Recipe Box">page</AppShell>);
    expect(screen.getByText("Recipe Box")).toBeTruthy();
    rerender(
      <AppShell brand="Recipe Box" back={{ href: "#/", label: "My recipes" }} title="Soup">
        page
      </AppShell>,
    );
    expect(screen.getByRole("link", { name: /My recipes/ }).getAttribute("href")).toBe("#/");
    expect(screen.getByRole("heading", { name: "Soup" })).toBeTruthy();
  });

  it("opens one side panel at a time", () => {
    render(
      <AppShell brand="x" panes={[{ id: "a", label: "Assistant", icon: "A", content: <p>talk</p> }, { id: "j", label: "Jobs", icon: "J", badge: 2, content: <p>work</p> }]}>
        page
      </AppShell>,
    );
    expect(screen.queryByText("talk")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Assistant" }));
    expect(screen.getByText("talk")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Jobs" }));
    expect(screen.getByRole("region", { name: "Jobs panel" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Assistant panel" })).toBeNull();
  });

  it("lists what there is and finds it by name", () => {
    render(<Home title="My films" items={[{ id: "1", title: "The kite", href: "#/1", image: null }, { id: "2", title: "The boat", href: "#/2" }]} />);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "boat" } });
    expect(screen.queryByText("The kite")).toBeNull();
    expect(screen.getByText("The boat")).toBeTruthy();
  });
});
