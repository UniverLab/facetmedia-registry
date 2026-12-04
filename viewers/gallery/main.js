/* Gallery viewer: one folder of assets as a filterable list, one line per
   asset grouped under its facet, in the manual's order. The page reads
   facet's `/gallery.json` and polls `/gallery.sig` to learn when the folder
   changed; a line's `thumb` and `open` are the only URLs it follows, and a
   tool button posts to `/tool/<n>/<package>` and opens the answer's URL in a
   new tab. A poll inserts, moves and drops lines without touching the scroll
   position or the selected card. */

const FACETS = ["voice", "audio", "image", "video", "cad", "text", "presentation", "publish"];
const OTHER = "other";
const GLYPHS = {
  audio: "♪",
  cad: "◇",
  image: "▣",
  presentation: "▤",
  publish: "✦",
  text: "¶",
  video: "▶",
  voice: "◉",
};
const FALLBACK_GLYPH = "•";
const MUTED = "muted mono";
const POLL_MS = 2000;

let folder = "";
let toolToken = "";
let signature = null;
let timer = null;
let opened = new Set();
let storageRefused = false;
const byFingerprint = new Map();
const sections = new Map();
const filterButtons = new Map();
const shown = new Set();

function storageKey() {
  return `facet-gallery:${folder}`;
}

function loadOpened() {
  try {
    const raw = localStorage.getItem(storageKey());
    if (!raw) return new Set();
    const list = JSON.parse(raw);
    return new Set(Array.isArray(list) ? list : []);
  } catch {
    storageRefused = true;
    return new Set();
  }
}

function saveOpened() {
  if (storageRefused) return;
  try {
    localStorage.setItem(storageKey(), JSON.stringify([...opened]));
  } catch {
    /* a browser that refuses storage still shows every card, unmarked */
    storageRefused = true;
  }
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function loadGallery() {
  const response = await fetch("/gallery.json");
  if (!response.ok) throw new Error(`/gallery.json answered ${response.status}`);
  return response.json();
}

function fmtBytes(bytes) {
  if (typeof bytes !== "number" || !Number.isFinite(bytes)) return "—";
  const units = ["B", "kB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const digits = unit === 0 || value >= 100 ? 0 : 1;
  return `${value.toFixed(digits)} ${units[unit]}`;
}

function fmtDuration(seconds) {
  return `${Number(seconds).toFixed(1)} s`;
}

function fmtDate(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? String(iso) : date.toISOString().slice(0, 10);
}

function thumbnailOf(card) {
  const box = element("div", "thumb");
  box._image = null;
  box._src = null;
  if (card.thumb) {
    const raw = card.fingerprint ? `${card.thumb}?v=${card.fingerprint}` : card.thumb;
    const image = element("img");
    image.src = raw;
    image.alt = "";
    image.loading = "lazy";
    box._image = image;
    /* `img.src` reads back absolute in a real browser, so keep the assigned
       string for the unchanged-thumbnail comparison in refreshLine. */
    box._src = raw;
    box.append(image);
  } else {
    box.append(element("span", "kind-icon", card.kind));
  }
  return box;
}

function factsOf(card) {
  const facts = [fmtBytes(card.bytes)];
  if (card.duration_s !== null && card.duration_s !== undefined) {
    facts.push(fmtDuration(card.duration_s));
  }
  return element("span", "facts mono", facts.join(" · "));
}

function fixOf(card) {
  const hint = element("p", "fix");
  const command = typeof card.package === "string"
    ? `facet pull --package ${card.package}`
    : "no preview: the record names no package";
  hint.append(element("code", null, command));
  return hint;
}

function keyOf(card) {
  return card.fingerprint ?? `n:${card.n}`;
}

async function runTool(card, tool, line) {
  if (line._error) {
    line._error.remove();
    line._error = null;
  }
  let response;
  try {
    response = await fetch(`/tool/${card.n}/${encodeURIComponent(tool.package)}`, {
      method: "POST",
      headers: { "X-Facet-Token": toolToken },
    });
  } catch (error) {
    const note = element("p", "tool-error", error && error.message ? error.message : String(error));
    line._error = note;
    line.append(note);
    return;
  }
  if (!response.ok) {
    const note = element("p", "tool-error", await response.text());
    line._error = note;
    line.append(note);
    return;
  }
  const answer = await response.json();
  window.open(answer.url, "_blank", "noopener");
}

function markOpened(card, line) {
  const fp = card.fingerprint ?? "";
  if (!fp || opened.has(fp)) return;
  opened.add(fp);
  saveOpened();
  if (line._badge) {
    line._badge.remove();
    line._badge = null;
  }
  paintNew();
}

function lineFor(card) {
  const line = document.createElement(card.open ? "a" : "article");
  line.className = "card";
  line.dataset.n = String(card.n);
  line.dataset.kind = card.kind;
  line.dataset.name = card.name;
  line.dataset.capability = card.capability;
  line.dataset.fingerprint = card.fingerprint ?? "";
  if (card.open) line.href = card.open;
  const thumb = thumbnailOf(card);
  line._key = keyOf(card);
  line._thumb = thumb._image;
  line._src = thumb._src;
  line._badge = null;
  line._error = null;
  const name = element("span", "card-name", card.name);
  line.append(
    thumb,
    name,
    element("span", `capability ${MUTED}`, card.capability),
    factsOf(card),
    element("span", `created ${MUTED}`, fmtDate(card.created)),
    element(
      "span",
      card.verified ? "pill passed" : "pill failed",
      card.verified ? "✓" : "✗ failed",
    ),
  );
  const fp = card.fingerprint ?? "";
  if (fp && !storageRefused && !opened.has(fp)) {
    const badge = element("span", "badge", "new");
    name.append(badge);
    line._badge = badge;
  }
  const tools = Array.isArray(card.tools) ? card.tools : [];
  if (tools.length > 0) {
    const bar = element("span", "tool-tools");
    for (const tool of tools) {
      const button = element("button", "filter", tool.label);
      button.type = "button";
      button.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        runTool(card, tool, line);
      });
      bar.append(button);
    }
    line.append(bar);
  }
  if (!card.open) line.append(fixOf(card));
  line.addEventListener("click", () => markOpened(card, line));
  byFingerprint.set(keyOf(card), line);
  return line;
}

function groupsOf(assets) {
  const buckets = new Map(FACETS.map((facet) => [facet, []]));
  const other = [];
  for (const card of assets) {
    if (FACETS.includes(card.facet)) buckets.get(card.facet).push(card);
    else other.push(card);
  }
  const groups = FACETS
    .map((facet) => ({ facet, cards: buckets.get(facet) }))
    .filter((group) => group.cards.length > 0);
  if (other.length > 0) groups.push({ facet: OTHER, cards: other });
  return groups;
}

function groupFor(group) {
  const section = element("section", "group");
  section.dataset.facet = group.facet;
  section.append(element("h2", null, group.facet), ...group.cards.map(lineFor));
  sections.set(group.facet, section);
  return section;
}

function applyFilters(query) {
  const needle = query.trim().toLowerCase();
  const grid = document.getElementById("grid");
  for (const group of grid.children) {
    let visible = 0;
    for (const line of group.children) {
      if (!line.classList.contains("card")) continue;
      const name = (line.dataset.name ?? "").toLowerCase();
      const capability = (line.dataset.capability ?? "").toLowerCase();
      const matches = needle === "" || name.includes(needle) || capability.includes(needle);
      line.hidden = !(matches && shown.has(line.dataset.kind));
      if (!line.hidden) visible += 1;
    }
    group.hidden = visible === 0;
  }
}

function makeToggle(kind) {
  const button = element("button", "filter");
  button.type = "button";
  button.dataset.kind = kind;
  button.setAttribute("aria-pressed", "true");
  button.append(
    element("span", "glyph", GLYPHS[kind] ?? FALLBACK_GLYPH),
    element("span", null, kind),
  );
  const search = document.getElementById("search");
  button.addEventListener("click", () => {
    if (shown.has(kind)) shown.delete(kind);
    else shown.add(kind);
    button.setAttribute("aria-pressed", String(shown.has(kind)));
    applyFilters(search.value);
  });
  return button;
}

function renderFilters(assets) {
  const container = document.getElementById("filters");
  const search = document.getElementById("search");
  filterButtons.clear();
  const toggles = [...new Set(assets.map((card) => card.kind))].map((kind) => {
    const toggle = makeToggle(kind);
    filterButtons.set(kind, toggle);
    return toggle;
  });
  container.replaceChildren(search, ...toggles);
  search.addEventListener("input", () => applyFilters(search.value));
}

function syncFilters(assets) {
  const container = document.getElementById("filters");
  for (const kind of new Set(assets.map((card) => card.kind))) {
    if (filterButtons.has(kind)) continue;
    shown.add(kind);
    const toggle = makeToggle(kind);
    filterButtons.set(kind, toggle);
    container.append(toggle);
  }
}

function paintHeader(gallery) {
  const assets = gallery.assets ?? [];
  document.getElementById("gal-folder").textContent = gallery.folder ?? "";
  document.getElementById("gal-count").textContent =
    `${assets.length} ${assets.length === 1 ? "asset" : "assets"}`;
  const verified = assets.filter((card) => card.verified).length;
  document.getElementById("gal-verified").textContent = `${verified} verified`;
}

function paintNew() {
  let count = 0;
  for (const line of byFingerprint.values()) {
    if (line._badge) count += 1;
  }
  document.title = count > 0 ? `(${count}) facet gallery` : "facet gallery";
  const flag = document.getElementById("gal-new");
  flag.hidden = count === 0;
  flag.textContent = `(${count}) new`;
}

function renderGallery(gallery) {
  paintHeader(gallery);
  folder = gallery.folder ?? "";
  toolToken = gallery.tool_token ?? "";
  signature = gallery.signature ?? null;
  opened = loadOpened();
  const assets = gallery.assets ?? [];
  shown.clear();
  for (const kind of new Set(assets.map((card) => card.kind))) shown.add(kind);
  byFingerprint.clear();
  sections.clear();
  const grid = document.getElementById("grid");
  grid.replaceChildren(...groupsOf(assets).map(groupFor));
  if (assets.length === 0) grid.append(element("p", "muted", "This folder holds no assets."));
  renderFilters(assets);
  applyFilters(document.getElementById("search").value);
  paintNew();
  arm();
}

function refreshLine(section, card, key) {
  let line = byFingerprint.get(key);
  if (line && (line._thumb === null) !== !card.thumb) {
    const fresh = lineFor(card);
    line.replaceWith(fresh);
    line = fresh;
  }
  if (!line) {
    section.append(lineFor(card));
    return;
  }
  if (card.thumb && line._thumb) {
    const fresh = card.fingerprint ? `${card.thumb}?v=${card.fingerprint}` : card.thumb;
    if (line._src !== fresh) {
      line._thumb.src = fresh;
      line._src = fresh;
    }
  }
  section.append(line);
}

function focusedKey() {
  let node = document.activeElement;
  while (node) {
    if (node.classList && node.classList.contains && node.classList.contains("card")) {
      if (node._key !== undefined && node._key !== null) return node._key;
      if (node.dataset && node.dataset.fingerprint) return node.dataset.fingerprint;
      return null;
    }
    node = node.parent ?? node.parentNode ?? node.parentElement ?? null;
  }
  return null;
}

function updateGallery(gallery) {
  paintHeader(gallery);
  if (gallery.tool_token !== undefined) toolToken = gallery.tool_token;
  if (gallery.signature !== undefined) signature = gallery.signature;
  const focused = focusedKey();
  const assets = gallery.assets ?? [];
  const grid = document.getElementById("grid");
  const seen = new Set();
  const live = new Set();
  for (const group of groupsOf(assets)) {
    let section = sections.get(group.facet);
    if (!section) {
      section = element("section", "group");
      section.dataset.facet = group.facet;
      section.append(element("h2", null, group.facet));
      sections.set(group.facet, section);
      grid.append(section);
    }
    live.add(group.facet);
    for (const card of group.cards) {
      const key = keyOf(card);
      seen.add(key);
      refreshLine(section, card, key);
    }
    grid.append(section);
  }
  for (const [key, line] of byFingerprint) {
    if (!seen.has(key)) {
      line.remove();
      byFingerprint.delete(key);
    }
  }
  for (const [facet, section] of sections) {
    if (!live.has(facet)) {
      section.remove();
      sections.delete(facet);
    }
  }
  syncFilters(assets);
  applyFilters(document.getElementById("search").value);
  paintNew();
  if (focused) {
    const again = byFingerprint.get(focused);
    if (again && typeof again.focus === "function") again.focus();
  }
}

async function poll() {
  if (document.visibilityState === "hidden") return;
  let sig;
  try {
    sig = (await (await fetch("/gallery.sig")).text()).trim();
  } catch {
    return;
  }
  if (signature && sig !== signature) {
    try {
      const gallery = await loadGallery();
      updateGallery(gallery);
      signature = gallery.signature ?? sig;
      if (gallery.tool_token !== undefined) toolToken = gallery.tool_token;
    } catch {
      /* keep showing what is on screen */
    }
  } else {
    signature = sig;
  }
}

function arm() {
  if (timer !== null) {
    clearInterval(timer);
    timer = null;
  }
  if (document.visibilityState === "hidden") return;
  timer = setInterval(poll, POLL_MS);
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") {
    if (timer !== null) {
      clearInterval(timer);
      timer = null;
    }
  } else {
    poll();
    arm();
  }
});

loadGallery().then(renderGallery, (error) => {
  const box = document.getElementById("error");
  box.hidden = false;
  box.textContent = `${error.message}\n\nRun \`facet preview <folder>\` to rebuild the gallery.`;
});

export {
  applyFilters,
  arm,
  byFingerprint,
  filterButtons,
  focusedKey,
  lineFor,
  loadGallery,
  loadOpened,
  paintHeader,
  paintNew,
  poll,
  renderGallery,
  refreshLine,
  runTool,
  saveOpened,
  sections,
  shown,
  updateGallery,
};
