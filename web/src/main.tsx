import { onAppChange } from "@toolkits/app-server";
import "@toolkits/app-shell/theme.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./app.css";

createRoot(document.getElementById("root")!).render(<App />);
onAppChange();
