import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@toolkits": fileURLToPath(new URL("./src/toolkits", import.meta.url)) } },
});
