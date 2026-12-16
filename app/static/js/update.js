// Registers the service worker and offers an update. A new version of the app waits until the person taps Reload, so a
// screen never changes under their hands. The first install shows nothing: there is nothing older to replace.
import { STRINGS } from "./strings.js";
import { el } from "./ui.js";

let wantReload = false;

function showBanner(worker) {
  if (document.getElementById("update-banner")) return;
  const bar = el("div", "update-banner", null, { id: "update-banner", role: "status" });
  bar.appendChild(el("span", "update-text", STRINGS.update.ready));
  const btn = el("button", "btn btn-small update-btn", STRINGS.update.reload, { type: "button" });
  btn.addEventListener("click", () => {
    wantReload = true;
    btn.disabled = true;
    worker.postMessage({ type: "SKIP_WAITING" });
    window.setTimeout(() => window.location.reload(), 3000);       // if the browser never reports the change
  });
  bar.appendChild(btn);
  const tabbar = document.getElementById("tabbar");
  tabbar.parentNode.insertBefore(bar, tabbar);
}

export function registerWorker() {
  if (!("serviceWorker" in navigator)) return;
  let reloaded = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (wantReload && !reloaded) { reloaded = true; window.location.reload(); }
  });
  navigator.serviceWorker.register("/sw.js").then((reg) => {
    const offer = () => { if (reg.waiting && navigator.serviceWorker.controller) showBanner(reg.waiting); };
    offer();
    reg.addEventListener("updatefound", () => {
      const worker = reg.installing;
      if (worker) worker.addEventListener("statechange", () => { if (worker.state === "installed") offer(); });
    });
    document.addEventListener("visibilitychange", () => { if (!document.hidden) reg.update().catch(() => {}); });
  }).catch(() => { /* the app works without it */ });
}
