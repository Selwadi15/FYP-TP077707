// The map: a latitude and longitude grid drawn in SVG, with no tiles and no outside request. It shows the masked
// squares with a count. A contact or the admin can add the exact places of their alerts. If static/map/outline.json
// (Natural Earth) exists, land is drawn under the squares. Server text goes through textContent.
import { apiFetch, loadSession } from "./api.js";
import { loadGuide } from "./guide.js";
import { icon } from "./icons.js";
import { STRINGS } from "./strings.js";
import { announce, clear, el, fill } from "./ui.js";

const M = STRINGS.map;
const W = 320;                                   // drawing size; the SVG scales to the screen
const H = 320;
const PAD = 38;                                  // room for the axis numbers
const NS = "http://www.w3.org/2000/svg";
const MIN_SPAN = 1.5;                            // degrees: one square still shows its surroundings
// A few fixed place names for orientation (name, latitude, longitude). Only those inside the view are drawn.
const CITIES = [["Kuala Lumpur", 3.139, 101.687], ["Singapore", 1.352, 103.82], ["Bangkok", 13.756, 100.502],
  ["Jakarta", -6.209, 106.846], ["Medan", 3.595, 98.672], ["Kuching", 1.553, 110.359], ["Kota Kinabalu", 5.98, 116.073],
  ["Hanoi", 21.028, 105.854], ["Manila", 14.6, 120.984], ["Phnom Penh", 11.562, 104.916]];

const svgEl = (name, attrs, cls) => {
  const n = document.createElementNS(NS, name);
  Object.entries(attrs || {}).forEach(([k, v]) => n.setAttribute(k, String(v)));
  if (cls) n.setAttribute("class", cls);
  return n;
};

let outline;                                     // undefined: not asked yet, null: there is no file, else [{rings, closed}]

async function loadOutline() {
  if (outline !== undefined) return outline;
  outline = null;
  try {
    const resp = await fetch("/static/map/outline.json");
    if (!resp.ok) return outline;
    const data = await resp.json();
    const shapes = [];
    const take = (g) => {
      if (!g) return;
      if (g.type === "LineString") shapes.push({ rings: [g.coordinates], closed: false });
      else if (g.type === "MultiLineString") g.coordinates.forEach((c) => shapes.push({ rings: [c], closed: false }));
      else if (g.type === "Polygon") shapes.push({ rings: g.coordinates, closed: true });
      else if (g.type === "MultiPolygon") g.coordinates.forEach((p) => shapes.push({ rings: p, closed: true }));
      else if (g.type === "GeometryCollection") g.geometries.forEach(take);
      else if (g.type === "Feature") take(g.geometry);
      else if (g.type === "FeatureCollection") g.features.forEach(take);
    };
    take(data);
    outline = shapes.length ? shapes : null;
  } catch (e) { /* the layer is optional */ }
  return outline;
}

// "3.1°N", "101.7°E" (S and W below zero)
const degrees = (v, step, plus, minus) => Math.abs(v).toFixed(step < 1 ? 1 : 0) + "°" + (v < 0 ? minus : plus);

// A step size for the axis lines that gives about 3 to 6 lines.
function niceStep(span) {
  const raw = span / 4;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const f = raw / pow;
  return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * pow;
}

export function initMap(root, { isSignedIn }) {
  const heading = el("h2", "screen-title", STRINGS.titles.map, { tabindex: "-1" });
  const intro = el("p", "screen-intro", M.intro);
  const controls = el("div", "map-controls");
  const speciesRow = el("div", "field");
  speciesRow.appendChild(el("label", "field-label", M.speciesLabel, { for: "map-species" }));
  const species = el("select", "input", null, { id: "map-species" });
  species.appendChild(el("option", null, M.allSpecies, { value: "" }));
  speciesRow.appendChild(species);
  const exactRow = el("label", "map-check");
  const exactBox = el("input", null, null, { type: "checkbox", id: "map-exact" });
  const exactText = el("span", null, M.exactLabel);
  exactRow.append(exactBox, exactText);
  exactRow.hidden = true;
  controls.append(speciesRow, exactRow);

  const holder = el("div", "map-holder");
  const picked = el("p", "map-picked", M.pick, { role: "status" });
  const legend = el("p", "info-small", M.legend);
  const listTitle = el("h3", "about-title", M.listTitle);
  const list = el("ul", "map-list");
  root.append(heading, intro, controls, holder, picked, legend, listTitle, list);

  let role = null;                               // null, "contact" or "admin": who may see exact places
  let guideLoaded = false;
  let busy = 0;

  const cellText = (lat, lon, cell) => {
    const f = (v) => v.toFixed(2);
    return fill(M.place, { lat: f(lat - cell / 2) + " to " + f(lat + cell / 2) + " N", lon: f(lon - cell / 2) + " to " + f(lon + cell / 2) + " E" });
  };

  function draw(data, points) {
    clear(holder);
    clear(list);
    picked.textContent = M.pick;
    const squares = data.squares;
    const cell = data.cell;
    if (!squares.length && !points.length) {
      const box = el("div", "card empty-card");
      box.appendChild(icon("map", 40, "icon soon-icon"));
      box.appendChild(el("h3", "empty-title", M.emptyTitle));
      box.appendChild(el("p", null, M.emptyText));
      holder.appendChild(box);
      listTitle.hidden = true;
      legend.hidden = true;
      announce(M.emptyTitle);
      return;
    }
    listTitle.hidden = false;
    legend.hidden = false;

    // the view: all squares and points, with a margin, never smaller than MIN_SPAN
    let minLat = Infinity, maxLat = -Infinity, minLon = Infinity, maxLon = -Infinity;
    squares.forEach((s) => {
      minLat = Math.min(minLat, s.lat - cell / 2); maxLat = Math.max(maxLat, s.lat + cell / 2);
      minLon = Math.min(minLon, s.lon - cell / 2); maxLon = Math.max(maxLon, s.lon + cell / 2);
    });
    points.forEach((p) => {
      minLat = Math.min(minLat, p.lat); maxLat = Math.max(maxLat, p.lat);
      minLon = Math.min(minLon, p.lon); maxLon = Math.max(maxLon, p.lon);
    });
    const midLat = (minLat + maxLat) / 2;
    const midLon = (minLon + maxLon) / 2;
    const k = Math.cos((midLat * Math.PI) / 180) || 1;          // a degree of longitude is shorter away from the equator
    const padDeg = Math.max(cell * 2, 0.15 * Math.max(maxLat - minLat, (maxLon - minLon) * k));   // some room round the squares
    const spanLat = Math.max(maxLat - minLat + 2 * padDeg, MIN_SPAN);
    const spanLon = Math.max(maxLon - minLon + 2 * padDeg / k, MIN_SPAN / k);
    const scale = Math.min((W - PAD - 6) / (spanLon * k), (H - PAD - 6) / spanLat);   // pixels per degree of latitude
    const x = (lon) => PAD + (W - PAD - 6) / 2 + (lon - midLon) * k * scale;
    const y = (lat) => 6 + (H - PAD - 6) / 2 - (lat - midLat) * scale;

    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": M.mapLabel }, "map-svg");
    const plot = { x: PAD, y: 6, width: W - PAD - 6, height: H - PAD - 6 };
    const clip = svgEl("clipPath", { id: "map-clip" });
    clip.appendChild(svgEl("rect", plot));
    svg.appendChild(clip);
    svg.appendChild(svgEl("rect", plot, "map-sea"));

    // grid lines and their numbers, inside the drawing area
    const lonLo = midLon - (W - PAD - 6) / 2 / (k * scale), lonHi = midLon + (W - PAD - 6) / 2 / (k * scale);
    const latLo = midLat - (H - PAD - 6) / 2 / scale, latHi = midLat + (H - PAD - 6) / 2 / scale;
    const stepLat = niceStep(latHi - latLo), stepLon = niceStep(lonHi - lonLo);
    const gridLines = [];
    for (let v = Math.ceil(latLo / stepLat) * stepLat; v <= latHi; v += stepLat) {
      gridLines.push(svgEl("line", { x1: PAD, x2: W - 6, y1: y(v), y2: y(v) }, "map-grid"));
      const t = svgEl("text", { x: PAD - 3, y: y(v) + 3, "text-anchor": "end" }, "map-axis");
      t.textContent = degrees(v, stepLat, "N", "S");
      svg.appendChild(t);
    }
    for (let v = Math.ceil(lonLo / stepLon) * stepLon; v <= lonHi; v += stepLon) {
      gridLines.push(svgEl("line", { x1: x(v), x2: x(v), y1: 6, y2: H - PAD }, "map-grid"));
      if (x(v) > W - 20) continue;                                   // the label would be cut off at the edge
      const t = svgEl("text", { x: x(v), y: H - PAD + 12, "text-anchor": "middle" }, "map-axis");
      t.textContent = degrees(v, stepLon, "E", "W");
      svg.appendChild(t);
    }

    const under = svgEl("g", { "clip-path": "url(#map-clip)", "aria-hidden": "true" });   // land, then the lines of the grid
    svg.appendChild(under);
    loadOutline().then((shapes) => {                             // optional layer, drawn under the squares
      if (!shapes || !svg.isConnected) return;
      const land = svgEl("g");
      shapes.forEach((sh) => {
        const d = sh.rings.map((ring) => ring.map(([lo, la], i) => (i ? "L" : "M") + x(lo).toFixed(1) + " " + y(la).toFixed(1)).join("") + (sh.closed ? "Z" : "")).join("");
        land.appendChild(svgEl("path", { d, "fill-rule": "evenodd" }, sh.closed ? "map-land" : "map-outline"));
      });
      under.insertBefore(land, under.firstChild);
    });
    under.append(...gridLines);
    const cityTags = svgEl("g", { "clip-path": "url(#map-clip)", "aria-hidden": "true" });
    const placed = [];
    CITIES.forEach(([name, la, lo]) => {
      const cx = x(lo), cy = y(la);
      if (cx < plot.x + 4 || cx > plot.x + plot.width - 4 || cy < plot.y + 4 || cy > plot.y + plot.height - 4) return;
      if (placed.some(([px, py]) => Math.abs(px - cx) < 50 && Math.abs(py - cy) < 12)) return;   // not on top of another name
      placed.push([cx, cy]);
      cityTags.appendChild(svgEl("circle", { cx, cy, r: 2.5 }, "map-city-dot"));
      const t = svgEl("text", { x: cx + 5, y: cy - 4 }, "map-city");
      t.textContent = name;
      cityTags.appendChild(t);
    });
    svg.appendChild(cityTags);

    const max = Math.max(...squares.map((s) => s.count), 1);
    const pickedGroups = [];
    const counts = svgEl("g", { "aria-hidden": "true" });       // the numbers are drawn last, so a dot never hides one
    squares.forEach((s) => {
      const step = s.count <= max / 3 ? 1 : s.count <= (2 * max) / 3 ? 2 : 3;
      const label = fill(s.count === 1 ? M.squareLabelOne : M.squareLabel, { lat: s.lat.toFixed(2), lon: s.lon.toFixed(2), n: s.count });
      const g = svgEl("g", { tabindex: "0", role: "button", "aria-label": label }, "map-square-g map-s" + step);
      const half = (cell / 2) * scale;
      const w = cell * k * scale;
      const hgt = cell * scale;
      g.appendChild(svgEl("rect", { x: x(s.lon) - w / 2, y: y(s.lat) - half, width: w, height: hgt, rx: 2 }, "map-square"));
      if (w >= 18) {
        const t = svgEl("text", { x: x(s.lon), y: y(s.lat) }, "map-count map-s" + step);
        t.textContent = s.count;
        counts.appendChild(t);
      }
      const choose = () => {
        pickedGroups.forEach((o) => o.classList.remove("is-picked"));
        g.classList.add("is-picked");
        picked.textContent = label;
        announce(label);
      };
      g.addEventListener("click", choose);
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(); } });
      pickedGroups.push(g);
      svg.appendChild(g);
    });

    points.forEach((p) => {
      const dot = svgEl("circle", { cx: x(p.lon), cy: y(p.lat), r: 5 }, "map-dot");
      const title = svgEl("title");
      title.textContent = fill(M.exactDot, { lat: p.lat.toFixed(5), lon: p.lon.toFixed(5) });
      dot.appendChild(title);
      svg.appendChild(dot);
    });

    svg.appendChild(counts);
    const card = el("div", "card map-box");
    card.appendChild(svg);
    holder.appendChild(card);
    holder.appendChild(el("p", "info-small map-credit", M.credit));
    if (points.length) {
      holder.appendChild(el("p", "info-small", fill(M.exactCount, { n: points.length }) + " " + M.exactNote));
    }

    squares.forEach((s) => {
      const li = el("li");
      li.appendChild(el("span", null, cellText(s.lat, s.lon, cell)));
      li.appendChild(el("strong", null, String(s.count)));
      list.appendChild(li);
    });
    const total = squares.reduce((n, s) => n + s.count, 0);
    const sq = squares.length === 1 ? M.squaresOne : fill(M.squares, { n: squares.length });
    announce(total === 1 ? fill(M.countOne, { squares: sq }) : fill(M.count, { n: total, squares: sq }));
  }

  async function load() {
    const mine = ++busy;
    clear(holder);
    holder.appendChild(el("div", "skeleton skeleton-row", null, { "aria-hidden": "true" }));
    announce(M.loading);
    const q = species.value ? "?species=" + encodeURIComponent(species.value) : "";
    let data = null;
    let points = [];
    try {
      const resp = await fetch("/api/map" + q, { cache: "no-store" });
      if (!resp.ok) throw new Error("map " + resp.status);
      data = await resp.json();
      if (!data || !Array.isArray(data.squares)) throw new Error("map format");
      if (role && exactBox.checked) {
        const url = (role === "admin" ? "/api/admin/map" : "/api/contact/map") + q;
        const r2 = await apiFetch(url);
        if (r2.ok) points = (await r2.json()).points || [];
      }
    } catch (e) {
      if (mine !== busy) return;
      clear(holder);
      const box = el("div", "card empty-card");
      box.appendChild(icon("offline", 40, "icon soon-icon"));
      box.appendChild(el("p", "message-error", M.error));
      const retry = el("button", "btn btn-primary", M.retry, { type: "button" });
      retry.addEventListener("click", load);
      box.appendChild(retry);
      holder.appendChild(box);
      return;
    }
    if (mine !== busy) return;                                   // a newer request replaced this one
    draw(data, points);
  }

  async function fillSpecies() {
    if (guideLoaded) return;
    try {
      const guide = await loadGuide();
      guide.slice().sort((a, b) => (a.common_name || a.scientific_name).localeCompare(b.common_name || b.scientific_name))
        .forEach((s) => species.appendChild(el("option", null, s.common_name || s.scientific_name, { value: s.scientific_name })));
      guideLoaded = true;
    } catch (e) { /* the map still works for all species */ }
  }

  // who may see exact places: asked each time the tab opens, so a sign out hides the choice at once
  async function checkRole() {
    let next = null;
    if (isSignedIn()) {
      const u = await loadSession();
      if (u && u.role === "admin" && !u.must_change_password) next = "admin";
      else if (u && u.verified && !u.must_change_password) next = "contact";
    }
    if (next !== role) {
      role = next;
      if (!role) exactBox.checked = false;
    }
    exactRow.hidden = !role;
    exactText.textContent = role === "admin" ? M.exactLabelAdmin : M.exactLabel;
  }

  species.addEventListener("change", load);
  exactBox.addEventListener("change", load);

  return {
    heading,
    onShow: async () => { await Promise.all([fillSpecies(), checkRole()]); load(); },
  };
}
