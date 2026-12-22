"use strict";
// Another tile server needs the same change in browser/server.py (TILE_HOST).
const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const CREDIT = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const POLL_CHECKING = 2000, POLL_IDLE = 15000, RELOAD_AT_MOST = 10000;
const PANEL_STEP = 200;   // photos added to the panel at a time

const $ = id => document.getElementById(id);
const number = n => n.toLocaleString("en");

function element(tag, className, text) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

async function request(url, body) {
  const options = { signal: AbortSignal.timeout(20000) };
  if (body !== undefined) Object.assign(options, { method: "POST", body: JSON.stringify(body) });
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  return response.status === 204 ? null : response.json();
}

// --- previews ---

// The browser allows six connections. Slow previews must leave some for the rest of the page.
const previews = {
  most: 3, queue: [], active: new Set(),
  observer: null,

  add(img, url) {
    img.dataset.url = url;
    this.observer.observe(img);
  },
  next() {
    while (this.active.size < this.most && this.queue.length) {
      const img = this.queue.shift();
      this.observer.unobserve(img);
      this.active.add(img);
      const done = () => { this.active.delete(img); this.next(); };
      img.addEventListener("load", done, { once: true });
      img.addEventListener("error", done, { once: true });
      img.src = img.dataset.url;
    }
  },
  clear() {
    this.observer.disconnect();
    this.queue = [];
    for (const img of this.active) img.removeAttribute("src");   // ends the request
    this.active.clear();
  }
};
previews.observer = new IntersectionObserver(entries => {
  for (const { target, isIntersecting } of entries) {
    previews.queue = previews.queue.filter(img => img !== target);
    if (isIntersecting) previews.queue.push(target);
  }
  previews.next();
}, { root: $("panel-body"), rootMargin: "300px" });

// --- map ---

const map = L.map("map", { worldCopyJump: true, minZoom: 2 }).setView([30, 10], 3);
L.tileLayer(TILE_URL, { maxZoom: 19, attribution: CREDIT }).addTo(map);

function dot(count, near) {
  const size = count === 1 ? 16 : Math.round(26 + 7 * Math.log10(count) * 1.4);
  return L.divIcon({ html: "", className: "dot" + (near ? " near" : ""), iconSize: [size, size] });
}

const ClusterIcon = L.DivIcon.extend({
  createIcon(old) {
    const e = L.DivIcon.prototype.createIcon.call(this, old);
    e.textContent = this.options.label;
    return e;
  }
});

const circles = L.markerClusterGroup({
  zoomToBoundsOnClick: false, spiderfyOnMaxZoom: false, showCoverageOnHover: false,
  chunkedLoading: true, maxClusterRadius: 60,
  iconCreateFunction(cluster) {
    const near = cluster.getAllChildMarkers().every(m => m.options.near);
    const icon = dot(cluster.getChildCount(), near);
    return new ClusterIcon({ ...icon.options, label: number(cluster.getChildCount()) });
  }
}).addTo(map);
circles.on("clusterclick", e => select(e.layer, e.layer.getAllChildMarkers()));
circles.on("click", e => select(e.layer, [e.layer]));

let userMoved = false, saveTimer = 0;
for (const name of ["wheel", "mousedown", "keydown", "touchstart"])
  $("map").addEventListener(name, () => { userMoved = true; }, { capture: true, passive: true });
map.on("moveend", () => {
  if (!userMoved) return;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    const { lat, lng } = map.getCenter();
    request("/api/view", { folder: loadedFolder, lat, lon: lng, zoom: map.getZoom() }).catch(() => {});
  }, 1000);
});

let shownVersion = null, shownFolder = null, loadedAt = -Infinity, keepView = false;
// The server refuses details and the map position of another folder than the circles are of.
let loadedFolder = null;

async function loadPhotos() {
  const answer = await request("/api/photos");
  const single = [dot(1, false), dot(1, true)];
  circles.clearLayers();
  circles.addLayers(answer.photos.map(([id, lat, lon, near]) =>
    L.marker([lat, lon], { icon: single[near], id, near: !!near })));
  shownVersion = answer.version;
  loadedFolder = answer.folder;
  loadedAt = performance.now();
  if (!keepView && !userMoved && answer.photos.length)
    map.fitBounds(answer.photos.map(p => [p[1], p[2]]), { padding: [50, 50], maxZoom: 14, animate: false });
}

// --- status ---

let wake = () => {};

function showStatus(s) {
  let counts = `${number(s.located + s.borrowed)} on the map`;
  if (s.borrowed) counts += ` (${number(s.borrowed)} approximate)`;
  counts += ` \u00b7 ${number(s.unlocated)} without a location`;
  if (s.online) counts += ` \u00b7 ${number(s.online)} only online, not read`;
  if (s.failed_folders) counts += ` \u00b7 ${number(s.failed_folders)} folders cannot be opened`;
  if (s.damaged) counts += ` \u00b7 ${number(s.damaged)} unreadable`;
  $("counts").textContent = counts;
  $("state").textContent = {
    checking: s.total ? `Reading photos: ${number(s.done)} of ${number(s.total)}` : "Checking for changes...",
    idle: "Up to date",
    offline: "The photo folder cannot be reached. Showing the saved map.",
    failed: `The check failed, see ${s.log}`
  }[s.state];
  $("check").disabled = ended || s.state === "checking";
  $("folder").title = s.folder;
  document.title = "PhotoMap - " + s.folder;
}

// A tab that the browser puts to sleep asks nothing, but keeps this connection.
// Without it the program would end, thinking that the page is closed.
let line = null;
function keepLine() {
  if (!ended && (!line || line.readyState > WebSocket.OPEN)) line = new WebSocket(`ws://${location.host}/api/page`);
}

async function poll() {
  const status = await request("/api/status");
  keepLine();
  if (status.folder !== shownFolder) {
    shownFolder = status.folder;
    shownVersion = null;
    loadedAt = -Infinity;
    userMoved = false;
    keepView = !!status.view;
    closePanel();
    if (status.view) map.setView([status.view.lat, status.view.lon], status.view.zoom, { animate: false });
  }
  showStatus(status);
  const checking = status.state === "checking";
  if (status.version !== shownVersion && (!checking || performance.now() - loadedAt > RELOAD_AT_MOST))
    await loadPhotos();
  return checking;
}

let ended = false;   // Quit was clicked

async function run() {
  while (!ended) {
    let delay = POLL_CHECKING;
    try {
      if (!await poll()) delay = POLL_IDLE;
      if (!ended) $("dead").hidden = true;
    } catch (error) {
      if (ended) break;
      $("dead").textContent = error.name === "TimeoutError"
        ? "PhotoMap is not answering at the moment." : "PhotoMap is not running. Start it again.";
      $("dead").hidden = false;
    }
    await new Promise(resolve => { wake = resolve; setTimeout(resolve, delay); });
  }
}

const act = url => request(url, {}).catch(() => {}).then(() => wake());
$("check").onclick = () => act("/api/check");
$("folder").onclick = () => {
  act("/api/pick-folder");
  // the answer comes from a dialog of the program, so look more often for a while
  for (let i = 1; i <= 30; i++) setTimeout(() => wake(), i * 2000);
};
$("quit").onclick = async () => {
  ended = true;
  for (const id of ["check", "folder", "quit"]) $(id).disabled = true;
  const answer = await request("/api/quit", {}).catch(() => null);
  if (line) line.close();
  $("dead").textContent = answer?.choosing
    ? "PhotoMap ends as soon as its folder window is closed. Then you can close this tab."
    : "PhotoMap has ended. You can close this tab.";
  $("dead").className = "ended";
  $("dead").hidden = false;
  if (!answer?.choosing) window.close();   // works only in some browsers
};
document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });

// --- panel ---

let photos = [], shown = 0, selected = null, selection = 0;

// The selected circle (a marker or a cluster). Leaflet draws it with a new element when it
// comes back into view after the map was moved away from it, so the mark is set again then.
const paint = () => selected?.getElement()?.classList.add("selected");

function mark(layer) {
  if (selected) {
    selected.off("add", paint);
    selected.getElement()?.classList.remove("selected");
  }
  selected = layer || null;
  if (selected) {
    selected.on("add", paint);
    paint();
  }
}

async function select(layer, markers) {
  if (layer === selected) {   // the selected circle again: deselect it
    closePanel();
    return;
  }
  const ticket = ++selection;
  mark(layer);
  let answer;
  try {
    answer = await request("/api/details", { folder: loadedFolder, ids: markers.map(m => m.options.id) });
  } catch (error) {
    wake();
    return;
  }
  if (ticket !== selection) return;   // another circle was clicked meanwhile
  photos = answer;
  shown = 0;
  previews.clear();
  $("panel-title").textContent = photos.length === 1 ? "1 photo here" : `${number(photos.length)} photos here`;
  $("panel-body").replaceChildren();
  $("panel-body").scrollTop = 0;
  if ($("panel").hidden) {
    $("panel").hidden = false;
    map.invalidateSize({ pan: false });
    map.panInside(layer.getLatLng(), { padding: [60, 60] });    // the panel may have covered it
  }
  showMore();
}

function closePanel() {
  selection++;
  mark(null);
  if ($("panel").hidden) return;
  $("panel").hidden = true;
  previews.clear();
  $("panel-body").replaceChildren();
  map.invalidateSize({ pan: false });
}
$("panel-close").onclick = closePanel;

const folderSizes = () => photos.reduce((m, p) => m.set(p.folder, (m.get(p.folder) || 0) + 1), new Map());

function tile(photo, index) {
  const button = element("button", "photo");
  button.type = "button";
  button.title = photo.name;
  button.onclick = () => openViewer(index);
  const img = element("img");
  img.alt = "";     // the button has the name
  img.onerror = () => img.replaceWith(element("div", "name", photo.name));
  previews.add(img, `/preview/${photo.id}?v=${photo.v}`);
  button.append(img);
  if (photo.approximate) button.append(element("span", "label", "approximate"));
  return button;
}

function showMore() {
  const body = $("panel-body"), sizes = folderSizes();
  const end = Math.min(photos.length, shown + PANEL_STEP);
  for (; shown < end; shown++) {
    const photo = photos[shown];
    if (shown === 0 || photos[shown - 1].folder !== photo.folder) {
      const title = element("h2", "", photo.folder || "(main folder)");
      title.append(element("span", "quiet", ` \u00b7 ${number(sizes.get(photo.folder))}`));
      body.append(title, element("div", "grid"));
    }
    body.lastElementChild.append(tile(photo, shown));
  }
}
$("panel-body").addEventListener("scroll", () => {
  const body = $("panel-body");
  if (shown < photos.length && body.scrollTop + body.clientHeight > body.scrollHeight - 1500) showMore();
}, { passive: true });

// --- large view ---

let current = 0, loader = new Image();

function show(index) {
  if (index < 0 || index >= photos.length) return;
  current = index;
  const photo = photos[index], img = $("large");
  const full = `/photo/${photo.id}?v=${photo.v}`;
  img.hidden = false;
  $("large-error").hidden = true;
  img.src = `/preview/${photo.id}?v=${photo.v}`;    // at once, until the photo arrives
  loader.onload = loader.onerror = null;
  loader.removeAttribute("src");    // ends the request for the photo before
  loader = new Image();
  loader.onload = () => { if (current === index && $("viewer").open) img.src = full; };
  loader.onerror = () => {
    if (current !== index) return;
    img.hidden = true;
    $("large-error").hidden = false;
  };
  loader.src = full;
  const parts = [photo.folder, photo.name];
  if (photo.taken) parts.push(photo.taken.replace("T", " ").slice(0, 16));
  if (photo.approximate) parts.push("approximate location");
  $("caption").textContent = parts.filter(Boolean).join("  \u00b7  ");
  $("previous").disabled = index === 0;
  $("next").disabled = index === photos.length - 1;
}

function openViewer(index) {
  $("viewer").showModal();
  show(index);
}
$("previous").onclick = () => show(current - 1);
$("next").onclick = () => show(current + 1);
$("viewer-close").onclick = () => $("viewer").close();
document.addEventListener("keydown", e => {     // a disabled button would lose the focus and the keys
  if (!$("viewer").open) return;
  if (e.key === "ArrowLeft") show(current - 1);
  if (e.key === "ArrowRight") show(current + 1);
});

run();
