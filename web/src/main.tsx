import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { registerSW } from "virtual:pwa-register";
import App from "./App";
import { updates } from "./update";
import "@fontsource-variable/inter";
import "./index.css";

const updateSW = registerSW({
  immediate: true,
  onNeedRefresh: () => updates.ready(() => { void updateSW(true); }),
  // the installed app can stay open for days: look for a new version whenever it comes back to the screen
  onRegisteredSW: (_url, reg) => {
    if (!reg) return;
    const check = () => { if (document.visibilityState === "visible") reg.update().catch(() => {}); };
    document.addEventListener("visibilitychange", check);
    setInterval(check, 30 * 60 * 1000);
  },
});
createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
