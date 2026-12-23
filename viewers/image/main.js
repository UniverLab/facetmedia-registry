/* Image viewer: the still itself, fitted by default, at 1:1 pixels on a click
   or Z and pannable by dragging once it is bigger than the stage. A toggle puts
   a checkerboard behind it, for the transparent PNGs a pipeline cuts out. The
   metrics name its pixels and the file's size, from the record's bytes. */

import { renderHeader } from "/kit/header.js";
import { assetUrl, loadAsset } from "/kit/load.js";
import { getToken, loadImageMarks, saveImageMark } from "/kit/review.js";

/*: A pointer that moved less than this is a click, not a pan. */
const DRAG_SLOP = 3;
const UNITS = ["kB", "MB", "GB"];

function main({ name, record, preview }) {
  renderHeader(document.getElementById("header"), record);
  document.getElementById("summary").textContent = preview.summary ?? "";
  const link = document.getElementById("asset-link");
  link.href = assetUrl(name);
  link.textContent = `open ${name}`;
  const stage = document.getElementById("stage");
  const image = document.getElementById("still");
  image.src = assetUrl(name);
  image.alt = preview.name ?? name;
  wireStage(stage);
  document.getElementById("bg").addEventListener("click", () => toggleBackground(stage));
  fillStats(record, preview);
  renderDetails(preview);
  getToken(record);
  wireMarks(stage, image);
}

/** Fit the still to the stage, or show it at 1:1 pixels. Returns the new state. */
function toggleFit(stage) {
  const fitted = stage.classList.toggle("fit");
  stage.scrollTo(0, 0);
  return fitted;
}

/*: Mark mode owns the pointer while it is on: zoom and pan wait for it. */
let markMode = false;

function wireStage(stage) {
  let drag = null;
  stage.addEventListener("pointerdown", (event) => {
    if (markMode) return;
    drag = {
      x: event.clientX,
      y: event.clientY,
      left: stage.scrollLeft,
      top: stage.scrollTop,
      moved: false,
    };
    stage.setPointerCapture?.(event.pointerId);
  });
  stage.addEventListener("pointermove", (event) => {
    if (drag === null) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (Math.abs(dx) > DRAG_SLOP || Math.abs(dy) > DRAG_SLOP) drag.moved = true;
    if (stage.classList.contains("fit")) return;
    stage.scrollLeft = drag.left - dx;
    stage.scrollTop = drag.top - dy;
  });
  stage.addEventListener("pointerup", () => {
    if (drag !== null && !drag.moved) toggleFit(stage);
    drag = null;
  });
  stage.addEventListener("pointercancel", () => {
    drag = null;
  });
  window.addEventListener("keydown", (event) => {
    if (event.key !== "z" && event.key !== "Z") return;
    if (markMode) return;
    event.preventDefault();
    toggleFit(stage);
  });
}

function toggleBackground(stage) {
  const checked = stage.classList.toggle("checker");
  const button = document.getElementById("bg");
  button.setAttribute("aria-pressed", String(checked));
  button.textContent = checked ? "image background" : "checkerboard";
}

/** A byte count for a person: 1105638 -> `1.1 MB`. */
function formatBytes(bytes) {
  if (typeof bytes !== "number") return "—";
  if (bytes < 1000) return `${bytes} B`;
  let value = bytes / 1000;
  let unit = 0;
  while (value >= 1000 && unit < UNITS.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${value.toFixed(1)} ${UNITS[unit]}`;
}

function statRows(record, preview) {
  return [
    ["pixels", `${preview.width ?? "—"} × ${preview.height ?? "—"} px`],
    ["file size", formatBytes(record.bytes)],
  ];
}

function fillStats(record, preview) {
  const body = document.querySelector("#stats tbody");
  for (const [label, value] of statRows(record, preview)) {
    const row = document.createElement("tr");
    const term = document.createElement("th");
    term.scope = "row";
    term.textContent = label;
    const cell = document.createElement("td");
    cell.className = "num";
    cell.textContent = value;
    row.append(term, cell);
    body.append(row);
  }
}

function kvRow(list, term, value) {
  const dt = document.createElement("dt");
  dt.textContent = term;
  const dd = document.createElement("dd");
  dd.textContent = value;
  list.append(dt, dd);
}

function renderDetails(preview) {
  const list = document.getElementById("details");
  kvRow(list, "name", preview.name ?? "—");
  kvRow(list, "prompt", preview.prompt ?? "—");
  kvRow(list, "seed", String(preview.seed ?? "—"));
  kvRow(list, "size", `${preview.width ?? "—"} × ${preview.height ?? "—"} px`);
}

/* ---- the review marks ---- */

/*: The confirmed marks, oldest first; one box each over the still. */
let reviewMarks = [];

/** A screen point in the still's own pixels, or null outside the still. */
export function toImagePixels(image, clientX, clientY) {
  const rect = image.getBoundingClientRect();
  if (!(rect.width > 0) || !(rect.height > 0)) return null;
  const x = Math.round(((clientX - rect.left) * image.naturalWidth) / rect.width);
  const y = Math.round(((clientY - rect.top) * image.naturalHeight) / rect.height);
  if (x < 0 || y < 0 || x >= image.naturalWidth || y >= image.naturalHeight) return null;
  return { x, y };
}

/** Keep the overlay on the still's box, so %-placed boxes ride every zoom. */
function syncOverlay(image) {
  const overlay = document.getElementById("overlay");
  overlay.style.left = `${image.offsetLeft}px`;
  overlay.style.top = `${image.offsetTop}px`;
  overlay.style.width = `${image.offsetWidth}px`;
  overlay.style.height = `${image.offsetHeight}px`;
}

function markLabel(mark) {
  const box = mark.w > 0 || mark.h > 0 ? ` ${mark.w}×${mark.h}` : "";
  return `(${mark.x}, ${mark.y}${box}) — ${mark.text}`;
}

function paintMark(image, mark) {
  const box = document.createElement("div");
  box.className = mark.w === 0 && mark.h === 0 ? "markbox point" : "markbox";
  box.style.left = `${(mark.x / image.naturalWidth) * 100}%`;
  box.style.top = `${(mark.y / image.naturalHeight) * 100}%`;
  box.style.width = `${(mark.w / image.naturalWidth) * 100}%`;
  box.style.height = `${(mark.h / image.naturalHeight) * 100}%`;
  box.title = markLabel(mark);
  return box;
}

/** Show the confirmed marks over the still and in the list below it. */
function renderMarks(image) {
  const overlay = document.getElementById("overlay");
  const draft = document.getElementById("draft");
  if (image.naturalWidth > 0 && image.naturalHeight > 0) {
    overlay.replaceChildren(...reviewMarks.map((mark) => paintMark(image, mark)), draft);
  }
  const list = document.getElementById("mark-list");
  list.replaceChildren(
    ...reviewMarks.map((mark) => {
      const item = document.createElement("li");
      item.textContent = markLabel(mark);
      return item;
    }),
  );
  list.hidden = reviewMarks.length === 0;
  syncOverlay(image);
}

/** The box two image pixels span, clamped to the still. */
function clampBox(image, first, second) {
  const x = Math.min(first.x, second.x);
  const y = Math.min(first.y, second.y);
  const w = Math.min(Math.abs(first.x - second.x), image.naturalWidth - x);
  const h = Math.min(Math.abs(first.y - second.y), image.naturalHeight - y);
  return { x, y, w, h };
}

/** The tap keeps its pixel, the save keeps the words: a failed save says
    why and never adds a mark the server did not confirm. */
function wireMarks(stage, image) {
  const section = document.getElementById("marks");
  const mode = document.getElementById("mark-mode");
  const form = document.getElementById("mark-form");
  const input = document.getElementById("comment");
  const status = document.getElementById("mark-status");
  const draft = document.getElementById("draft");
  let pending = null;
  let gesture = null;
  loadImageMarks().then((result) => {
    if (result.unavailable) {
      section.hidden = true;
      return;
    }
    if (!result.ok) {
      status.textContent = `marks unavailable: ${result.error}`;
      return;
    }
    reviewMarks = result.marks;
    renderMarks(image);
  });
  image.addEventListener("load", () => renderMarks(image));
  new ResizeObserver(() => syncOverlay(image)).observe(image);
  mode.addEventListener("click", () => {
    markMode = !markMode;
    mode.setAttribute("aria-pressed", String(markMode));
    mode.textContent = markMode ? "done marking" : "mark";
    gesture = null;
    draft.hidden = true;
    status.textContent = markMode ? "mark mode: tap for a point, drag for a box." : "";
  });
  const showDraft = (event) => {
    const first = toImagePixels(image, gesture.x, gesture.y);
    const second = toImagePixels(image, event.clientX, event.clientY);
    if (first === null || second === null) {
      draft.hidden = true;
      return;
    }
    const box = clampBox(image, first, second);
    draft.style.left = `${(box.x / image.naturalWidth) * 100}%`;
    draft.style.top = `${(box.y / image.naturalHeight) * 100}%`;
    draft.style.width = `${(box.w / image.naturalWidth) * 100}%`;
    draft.style.height = `${(box.h / image.naturalHeight) * 100}%`;
    draft.hidden = false;
  };
  stage.addEventListener("pointerdown", (event) => {
    if (!markMode) return;
    gesture = { x: event.clientX, y: event.clientY };
    stage.setPointerCapture?.(event.pointerId);
  });
  stage.addEventListener("pointermove", (event) => {
    if (!markMode || gesture === null) return;
    showDraft(event);
  });
  const cancel = () => {
    gesture = null;
    draft.hidden = true;
  };
  stage.addEventListener("pointercancel", cancel);
  stage.addEventListener("pointerup", (event) => {
    if (!markMode || gesture === null) return;
    const start = gesture;
    cancel();
    const moved = Math.hypot(event.clientX - start.x, event.clientY - start.y);
    if (moved < DRAG_SLOP) {
      const point = toImagePixels(image, start.x, start.y);
      if (point === null) {
        status.textContent = "the tap landed outside the image.";
        return;
      }
      pending = { x: point.x, y: point.y, w: 0, h: 0 };
    } else {
      const first = toImagePixels(image, start.x, start.y);
      const second = toImagePixels(image, event.clientX, event.clientY);
      if (first === null || second === null) {
        status.textContent = "the box reaches outside the image.";
        return;
      }
      pending = clampBox(image, first, second);
    }
    form.hidden = false;
    status.textContent = `mark at (${pending.x}, ${pending.y}) — write the correction, then save.`;
    input.focus();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (text === "") {
      status.textContent = "write the correction first.";
      return;
    }
    if (pending === null) {
      status.textContent = "tap the image first.";
      return;
    }
    const box = pending;
    const result = await saveImageMark(box.x, box.y, box.w, box.h, text);
    if (result.unavailable) {
      section.hidden = true;
      return;
    }
    if (!result.ok) {
      status.textContent = `mark not saved: ${result.error}`;
      return;
    }
    const fresh = await loadImageMarks();
    if (fresh.unavailable) {
      section.hidden = true;
      return;
    }
    if (!fresh.ok) {
      status.textContent = `marks unavailable: ${fresh.error}`;
      return;
    }
    reviewMarks = fresh.marks;
    renderMarks(image);
    input.value = "";
    form.hidden = true;
    pending = null;
    status.textContent = `mark saved at (${box.x}, ${box.y}).`;
  });
}

const loaded = await loadAsset();
if (loaded) main(loaded);
