// Talking to the server. Errors become friendly sentences here, the server's error text is never shown.
import { STRINGS } from "./strings.js";

// The CSRF token of the session. The server sends it with GET /api/auth/me and with a sign in. Every request that
// changes something sends it back in a header, so another site cannot make the browser do it.
let csrf = "";
export const setCsrf = (token) => { csrf = token || ""; };

// fetch for the account routes: same origin, JSON, the CSRF header on anything but GET.
export function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.json !== undefined) { headers["Content-Type"] = "application/json"; }
  if (csrf) headers["X-CSRF-Token"] = csrf;
  return fetch(url, {
    method: options.method || (options.json !== undefined ? "POST" : "GET"),
    headers, cache: "no-store", credentials: "same-origin",
    body: options.json !== undefined ? JSON.stringify(options.json) : options.body,
  });
}

// The same email rule as the server (app/auth.py): name@domain.tld, letters or numbers first, a domain, and a last
// part of at least 2 letters after a dot.
const EMAIL = /^[A-Za-z0-9][A-Za-z0-9._%+-]*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$/;
export const validEmail = (value) => value.length <= 254 && value.split("@")[0].length <= 64 && EMAIL.test(value.trim());

// Asks who is signed in. Returns the user or null, or undefined if the server cannot be reached.
export async function loadSession() {
  try {
    const resp = await apiFetch("/api/auth/me");
    const data = await resp.json();
    setCsrf(data.csrf);
    return data.user || null;
  } catch (e) {
    return undefined;
  }
}

// Returns {ok: true, data} or {ok: false, retry, message}. retry = the photo is worth keeping and sending later.
export async function predict(entry) {
  const form = new FormData();
  form.append("image", entry.blob, "photo.jpg");
  if (entry.gps_approved && entry.lat !== null && entry.lon !== null) {
    form.append("gps_approved", "true");
    form.append("lat", String(entry.lat));
    form.append("lon", String(entry.lon));
  }
  let resp;
  try {
    resp = await fetch("/api/predict", { method: "POST", body: form, headers: csrf ? { "X-CSRF-Token": csrf } : {} });
  } catch (e) {
    return { ok: false, retry: true, message: STRINGS.errors.server };
  }
  let data = null;
  try { data = await resp.json(); } catch (e) { /* not JSON */ }
  if (resp.ok && data) return { ok: true, data };
  if (resp.status >= 500) return { ok: false, retry: true, message: STRINGS.errors.server };
  if (resp.status === 413) return { ok: false, retry: false, message: STRINGS.errors.tooLarge };
  if (resp.status === 400) return { ok: false, retry: false, message: STRINGS.errors.photo };
  return { ok: false, retry: false, message: STRINGS.errors.other };
}
