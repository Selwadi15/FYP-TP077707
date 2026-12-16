// The Scan screen: camera or gallery, the location card, Identify and the waiting list for photos taken offline.
// A photo is shrunk before upload. Location is off after every photo. When offline or on a 5xx, the photo and the
// location choice wait in IndexedDB and are sent later. A photo the server refuses (4xx) is not kept.
import { predict } from "./api.js";
import { icon, logo } from "./icons.js";
import { queueAdd, queueAll, queueDelete } from "./queue.js";
import { recordHistory } from "./history.js";
import { showResult } from "./result.js";
import { STRINGS } from "./strings.js";
import { announce, clear, el, fill, prefersReducedMotion, toast } from "./ui.js";

const MAX_SIDE = 1280;          // photos are shrunk before upload to save bandwidth (the model resizes to 256 anyway)
const TIP_MS = 3200;

// Shrink the photo before upload. Falls back to the original file if the browser cannot do it.
async function shrink(blob) {
  try {
    const bmp = await createImageBitmap(blob, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    if (bmp.close) bmp.close();
    const out = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.88));
    return out || blob;
  } catch (e) {
    return blob;
  }
}

export function initScan(root) {
  const S = STRINGS.scan;
  let currentBlob = null;       // the photo chosen for the next scan
  let coords = null;            // {lat, lon} while the location switch is on
  let locating = false;
  let busy = false;
  let stream = null;
  let previewUrl = null;
  let flushing = false;
  let tipTimer = null;
  let queueUrls = [];

  // build the screen
  const heading = el("h2", "screen-title", S.heading, { tabindex: "-1" });
  const intro = el("p", "screen-intro", S.intro);

  // "2 scans waiting to send": near the top, so it is seen without scrolling, and it goes when the list is empty
  const queueLine = el("p", "queue-line", "", { role: "status", hidden: "" });

  const banner = el("div", "banner", null, { role: "status" });
  banner.appendChild(icon("offline", 22, "icon banner-icon"));
  banner.appendChild(el("p", null, S.offline.banner));

  // stage: idle (big camera button), live camera, or the chosen photo
  const stage = el("div", "stage card");
  const idle = el("div", "stage-idle");
  const mark = logo(72, "logo stage-logo");
  mark.setAttribute("aria-hidden", "true");
  mark.removeAttribute("role");
  idle.appendChild(mark);
  idle.appendChild(el("p", "photo-tip", S.photoTip));
  const cameraBtn = el("button", "shutter", null, { type: "button" });
  cameraBtn.appendChild(icon("camera", 34, "icon shutter-icon"));
  cameraBtn.appendChild(el("span", "shutter-label", S.takePhoto));
  idle.appendChild(cameraBtn);

  const live = el("div", "stage-live", null, { hidden: "" });
  const video = el("video", "live-video", null, { playsinline: "", muted: "", "aria-label": S.cameraLive });
  video.muted = true;
  const liveRow = el("div", "live-row");
  const snapBtn = el("button", "btn btn-primary", S.capture, { type: "button" });
  snapBtn.prepend(icon("camera", 20, "icon btn-icon"));
  const closeCamBtn = el("button", "btn btn-secondary", S.closeCamera, { type: "button" });
  liveRow.appendChild(snapBtn);
  liveRow.appendChild(closeCamBtn);
  live.appendChild(video);
  live.appendChild(liveRow);

  const preview = el("div", "stage-preview", null, { hidden: "" });
  const previewImg = el("img", "preview-img", null, { alt: S.photoAlt });
  const scanLine = el("div", "scan-overlay", null, { "aria-hidden": "true" });
  scanLine.appendChild(el("div", "scan-line"));
  const busyBox = el("div", "busy-box", null, { "aria-hidden": "true" });
  const busyRow = el("div", "busy-row");
  const busyTitle = el("p", "busy-title", S.identifying);
  busyRow.appendChild(el("span", "spinner", null, { "aria-hidden": "true" }));
  busyRow.appendChild(busyTitle);
  const busyTip = el("p", "busy-tip");
  busyBox.appendChild(busyRow);
  busyBox.appendChild(busyTip);
  const changeBtn = el("button", "btn btn-ghost btn-small preview-change", S.changePhoto, { type: "button" });
  preview.appendChild(previewImg);
  preview.appendChild(scanLine);
  preview.appendChild(busyBox);
  preview.appendChild(changeBtn);

  stage.appendChild(idle);
  stage.appendChild(live);
  stage.appendChild(preview);

  const galleryBtn = el("button", "btn btn-secondary btn-block", S.gallery, { type: "button" });
  galleryBtn.prepend(icon("gallery", 20, "icon btn-icon"));

  // location card
  const loc = el("div", "card loc-card");
  const locTop = el("div", "loc-top");
  locTop.appendChild(icon("pin", 26, "icon loc-icon"));
  const locText = el("div", "loc-text");
  const locLabel = el("label", "loc-title", S.location.title, { for: "share-location" });
  locText.appendChild(locLabel);
  locText.appendChild(el("span", "loc-sub", S.location.sub));
  const switchWrap = el("span", "switch");
  const share = el("input", "switch-input", null, { type: "checkbox", id: "share-location", role: "switch" });
  switchWrap.appendChild(share);
  switchWrap.appendChild(el("span", "switch-track", null, { "aria-hidden": "true" }));
  locTop.appendChild(locText);
  locTop.appendChild(switchWrap);
  const whyBtn = el("button", "link-toggle", S.location.why, { type: "button", "aria-expanded": "false", "aria-controls": "why-text" });
  const explain = el("p", "loc-explain", S.location.explain);
  const whyText = el("p", "loc-why", S.location.whyText, { id: "why-text", hidden: "" });
  const locStatus = el("p", "loc-status", "", { role: "status" });
  loc.appendChild(locTop);
  loc.appendChild(explain);
  loc.appendChild(whyBtn);
  loc.appendChild(whyText);
  loc.appendChild(locStatus);

  const identifyBtn = el("button", "btn btn-primary btn-block btn-lg", S.identify, { type: "button" });
  identifyBtn.disabled = true;
  const message = el("p", "message", "", { role: "status" });

  // the waiting list
  const queueCard = el("div", "card queue-card", null, { hidden: "" });
  const queueHead = el("div", "queue-head");
  const queueTitle = el("h3", "queue-title");
  const sendNowBtn = el("button", "btn btn-secondary btn-small", S.offline.sendNow, { type: "button" });
  queueHead.appendChild(queueTitle);
  queueHead.appendChild(sendNowBtn);
  const queueThumbs = el("div", "queue-thumbs");
  queueCard.appendChild(queueHead);
  queueCard.appendChild(queueThumbs);

  const fileInput = el("input", null, null, { type: "file", accept: "image/jpeg,image/png,image/webp", hidden: "" });
  const captureInput = el("input", null, null, { type: "file", accept: "image/*", capture: "environment", hidden: "" });

  [heading, intro, queueLine, banner, stage, galleryBtn, loc, identifyBtn, message, queueCard, fileInput, captureInput]
    .forEach((n) => root.appendChild(n));

  // small helpers
  function setMessage(text, isError) {
    message.textContent = text || "";
    message.className = "message" + (isError ? " message-error" : "");
  }

  function updateButtons() {
    identifyBtn.disabled = !currentBlob || locating || busy;
    galleryBtn.disabled = busy;
    cameraBtn.disabled = busy;
    changeBtn.disabled = busy;
    share.disabled = busy;
  }

  function showStage(which) {
    idle.hidden = which !== "idle";
    live.hidden = which !== "live";
    preview.hidden = which !== "preview";
  }

  function updateOnline() {
    banner.hidden = navigator.onLine;
    root.classList.toggle("is-offline", !navigator.onLine);
  }

  // photo input
  function setBlob(blob) {
    currentBlob = blob;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(blob);
    previewImg.src = previewUrl;
    showStage("preview");
    setMessage("");
    updateButtons();
  }

  function clearPhoto() {
    currentBlob = null;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    previewImg.removeAttribute("src");
    showStage("idle");
    updateButtons();
  }

  function pickFile(input) {
    const file = input.files && input.files[0];
    input.value = "";
    if (file) setBlob(file);
  }

  async function openCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      captureInput.click();                          // no live camera API (needs HTTPS): use the phone camera app
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      video.srcObject = stream;
      await video.play();
      showStage("live");
      snapBtn.focus();
    } catch (e) {
      closeCamera();
      captureInput.click();                          // permission denied or no camera: fall back
    }
  }

  function closeCamera() {
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
    video.srcObject = null;
    if (!live.hidden) showStage(currentBlob ? "preview" : "idle");
  }

  function snap() {
    const w = video.videoWidth, h = video.videoHeight;
    if (!w || !h) return;
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    canvas.getContext("2d").drawImage(video, 0, 0, w, h);
    canvas.toBlob((blob) => {
      closeCamera();
      if (blob) setBlob(blob);
    }, "image/jpeg", 0.92);
  }

  // location (per photo, off by default)
  function resetLocation() {
    share.checked = false;
    coords = null;
    locStatus.textContent = "";
  }

  function onShareChange() {
    if (!share.checked) {
      coords = null;
      locStatus.textContent = "";
      return;
    }
    if (!navigator.geolocation) {
      resetLocation();
      locStatus.textContent = S.location.unsupported;
      return;
    }
    locating = true;
    updateButtons();
    locStatus.textContent = S.location.asking;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        locating = false;
        coords = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        locStatus.textContent = S.location.ready;
        updateButtons();
      },
      () => {
        locating = false;
        resetLocation();
        locStatus.textContent = S.location.denied;
        updateButtons();
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  }

  function toggleWhy() {
    const open = whyText.hidden;
    whyText.hidden = !open;
    whyBtn.setAttribute("aria-expanded", String(open));
  }

  // loading state
  function setBusy(on) {
    busy = on;
    root.setAttribute("aria-busy", String(on));
    preview.classList.toggle("is-busy", on);
    identifyBtn.classList.toggle("is-loading", on);
    identifyBtn.textContent = on ? S.identifying : S.identify;
    if (on) identifyBtn.prepend(el("span", "spinner spinner-small", null, { "aria-hidden": "true" }));
    window.clearInterval(tipTimer);
    if (on) {
      let i = Math.floor(Math.random() * S.tips.length);
      busyTip.textContent = S.tipLabel + ": " + S.tips[i];
      tipTimer = window.setInterval(() => {
        i = (i + 1) % S.tips.length;
        busyTip.textContent = S.tipLabel + ": " + S.tips[i];
      }, TIP_MS);
      announce(S.identifying);
    }
    updateButtons();
  }

  // the waiting list
  async function renderQueue() {
    queueUrls.forEach((u) => URL.revokeObjectURL(u));
    queueUrls = [];
    let items = [];
    try { items = await queueAll(); } catch (e) { items = []; }
    queueCard.hidden = items.length === 0;
    queueLine.hidden = items.length === 0;
    queueLine.textContent = items.length === 1 ? S.offline.waitingOne : fill(S.offline.waitingMany, { n: items.length });
    clear(queueThumbs);
    if (!items.length) return;
    queueTitle.textContent = S.offline.queueTitle;
    items.forEach((item) => {
      const url = URL.createObjectURL(item.blob);
      queueUrls.push(url);
      const img = el("img", "queue-thumb", null, { alt: S.offline.queuedAlt });
      img.src = url;
      queueThumbs.appendChild(img);
    });
    sendNowBtn.disabled = !navigator.onLine;
  }

  async function keep(entry, why) {
    try {
      await queueAdd(entry);
      setMessage((why ? why + " " : "") + S.saved);
      clearPhoto();
    } catch (e) {
      setMessage((why ? why + " " : "") + S.saveFailed, true);
    }
    await renderQueue();
  }

  async function flushQueue() {
    if (flushing || !navigator.onLine) return;
    flushing = true;
    try {
      const items = await queueAll();
      let sent = 0, last = null;
      for (const item of items) {
        const r = await predict(item);
        if (r.ok) {
          await queueDelete(item.id);
          sent += 1;
          last = { data: r.data, blob: item.blob };
          recordHistory(r.data, item.blob);
        } else if (!r.retry) {
          await queueDelete(item.id);                // the server refused this photo for good
          setMessage(S.offline.rejected, true);
        } else {
          break;                                     // still no connection: try again later
        }
      }
      if (sent > 0) {
        toast(sent === 1 ? S.offline.sentOne : fill(S.offline.sentMany, { n: sent }));
        present(last.data, last.blob);
      }
    } catch (e) {
      /* IndexedDB unavailable: nothing to send */
    }
    flushing = false;
    await renderQueue();
  }

  // identify
  function present(data, blob) {
    const url = blob ? URL.createObjectURL(blob) : null;
    showResult(data, {
      photoUrl: url,
      onFinish: (action) => {
        if (url) URL.revokeObjectURL(url);
        if (action === "again" || action === "retake" || action === "gallery") clearPhoto();
        if (action === "retake") openCamera();
        else if (action === "gallery") fileInput.click();
        else if (action === "again") cameraBtn.focus();
        else identifyBtn.focus();
      },
    });
  }

  async function onIdentify() {
    if (!currentBlob || busy) return;
    setBusy(true);
    setMessage("");
    try {
      const entry = {
        blob: await shrink(currentBlob),
        gps_approved: share.checked && coords !== null,
        lat: coords ? coords.lat : null,
        lon: coords ? coords.lon : null,
        created: Date.now(),
      };
      resetLocation();                               // approval is for this photo only

      if (!navigator.onLine) {
        await keep(entry, "");
      } else {
        const r = await predict(entry);
        if (r.ok) { present(r.data, entry.blob); recordHistory(r.data, entry.blob); }
        else if (r.retry) await keep(entry, r.message);
        else setMessage(r.message, true);
      }
    } catch (e) {
      setMessage(STRINGS.errors.other, true);
    } finally {
      setBusy(false);                                // the switch and the buttons are never left locked
    }
  }

  // ------------------------------------------------------------------ wiring
  cameraBtn.addEventListener("click", openCamera);
  snapBtn.addEventListener("click", snap);
  closeCamBtn.addEventListener("click", closeCamera);
  galleryBtn.addEventListener("click", () => fileInput.click());
  changeBtn.addEventListener("click", () => { clearPhoto(); cameraBtn.focus(); });
  fileInput.addEventListener("change", () => pickFile(fileInput));
  captureInput.addEventListener("change", () => pickFile(captureInput));
  share.addEventListener("change", onShareChange);
  whyBtn.addEventListener("click", toggleWhy);
  identifyBtn.addEventListener("click", onIdentify);
  sendNowBtn.addEventListener("click", flushQueue);
  window.addEventListener("online", () => { updateOnline(); renderQueue(); flushQueue(); });
  window.addEventListener("offline", () => { updateOnline(); renderQueue(); });
  window.addEventListener("pagehide", closeCamera);
  window.addEventListener("pageshow", resetLocation);   // a page restored from the back button must not keep the switch on

  resetLocation();                                     // some browsers restore a checked box after a reload
  showStage("idle");
  updateButtons();
  updateOnline();
  renderQueue().then(flushQueue);

  return { heading, onLeave: closeCamera };
}
