import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Text uses the phone's own font (nothing to download). One condensed face ships with
// the app for scores, so numbers look the same everywhere, offline too.
import "@fontsource/barlow-condensed/latin-700.css";
import { App } from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// The service worker keeps the app and the last scorecard working offline.
if ("serviceWorker" in navigator && import.meta.env.PROD) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}
