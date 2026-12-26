// The whole page draws: a name used before it is defined (a blank screen in the browser) fails here.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { App } from "./App";

describe("the whole page", () => {
  it("draws the first time", () => {
    expect(renderToStaticMarkup(<App />)).not.toBe("");
  });
});
