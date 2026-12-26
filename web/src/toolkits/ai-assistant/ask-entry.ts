// The small second entry point: the ask mode alone, as one script for plain pages (no React). `AssistantAsk.mount(element, { transport: "ask", base })`.
import "./ask.css";
import { mountAsk, type AskOptions } from "./ask";

(window as unknown as { AssistantAsk: unknown }).AssistantAsk = { mount: (host: HTMLElement, options: AskOptions) => mountAsk(host, options) };
