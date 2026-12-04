/* Gallery live tests: the page follows the folder and marks new cards.
 *
 * Runs in node (no browser): a small fake DOM, fetch, storage, window and
 * timers stand in for the browser, then the real viewers/gallery/main.js is
 * loaded fresh for every case through a data: URL (a distinct URL per case,
 * so no module state leaks between cases). Each case drives the page the way
 * the contract describes and asserts what the user would see.
 *
 * Run: node --test tests/fixtures/gallery-live.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const MAIN = readFileSync(path.join(ROOT, "viewers/gallery/main.js"), "utf8");

/* ---- fake timers: only the gallery's own 2 s beat is captured ---- */

const realSetInterval = globalThis.setInterval;
const realClearInterval = globalThis.clearInterval;
const intervals = [];
const cleared = [];
globalThis.setInterval = (fn, ms, ...rest) => {
  if (ms === 2000) {
    intervals.push(fn);
    return 1000 + intervals.length;
  }
  return realSetInterval(fn, ms, ...rest);
};
globalThis.clearInterval = (id) => {
  if (typeof id === "number" && id > 1000) {
    cleared.push(id);
    return;
  }
  return realClearInterval(id);
};

/* ---- fake DOM: just what main.js touches ---- */

function fakeEvent() {
  return { prevented: false, stopped: false, preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; } };
}

class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.className = "";
    this.dataset = {};
    this.textContent = "";
    this.hidden = false;
    this.children = [];
    this.parent = null;
    this.listeners = {};
  }

  get classList() {
    const el = this;
    return { contains(name) { return el.className.split(/\s+/).includes(name); } };
  }

  setAttribute(name, value) {
    this[name] = String(value);
  }

  append(...nodes) {
    for (const node of nodes) this.appendChild(node);
  }

  appendChild(node) {
    if (typeof node === "string") {
      this.textContent += node;
      return node;
    }
    node.remove();
    node.parent = this;
    this.children.push(node);
    return node;
  }

  replaceChildren(...nodes) {
    for (const child of [...this.children]) child.remove();
    for (const node of nodes) this.appendChild(node);
  }

  remove() {
    if (!this.parent) return;
    const at = this.parent.children.indexOf(this);
    if (at >= 0) this.parent.children.splice(at, 1);
    this.parent = null;
  }

  replaceWith(node) {
    if (!this.parent) return;
    const at = this.parent.children.indexOf(this);
    this.parent.children[at] = node;
    node.parent = this.parent;
    this.parent = null;
  }

  addEventListener(type, fn) {
    (this.listeners[type] ??= []).push(fn);
  }

  click(event = fakeEvent()) {
    for (const fn of this.listeners.click ?? []) fn(event);
    return event;
  }

  focus() {
    globalThis.document.activeElement = this;
  }
}

function makeDocument() {
  const ids = {};
  for (const id of ["gal-folder", "gal-count", "gal-verified", "gal-new", "grid", "filters", "search", "error"]) {
    ids[id] = new FakeElement("div");
  }
  ids.search.value = "";
  return {
    title: "",
    visibilityState: "visible",
    activeElement: null,
    listeners: {},
    ids,
    createElement(tag) {
      return new FakeElement(tag);
    },
    getElementById(id) {
      return ids[id] ?? null;
    },
    addEventListener(type, fn) {
      (this.listeners[type] ??= []).push(fn);
    },
    fire(type) {
      for (const fn of this.listeners[type] ?? []) fn();
    },
  };
}

function makeStorage(throws) {
  const store = {};
  return {
    store,
    getItem(key) {
      if (throws) throw new Error("storage denied");
      return store[key] ?? null;
    },
    setItem(key, value) {
      if (throws) throw new Error("storage denied");
      store[key] = String(value);
    },
  };
}

function makeFetch(state) {
  const calls = [];
  const fetch = async (url, options) => {
    calls.push({ url, options });
    if (url === "/gallery.sig") return { ok: true, text: async () => state.sig };
    if (url === "/gallery.json") return { ok: true, json: async () => state.gallery };
    if (url.startsWith("/tool/")) return state.tool(url, options);
    throw new Error(`unexpected fetch ${url}`);
  };
  fetch.calls = calls;
  return fetch;
}

/* ---- one fresh page per case ---- */

function card(n, fp, over = {}) {
  return {
    n,
    asset: `a${n}.png`,
    name: `asset ${n}`,
    package: `pkg-${n}`,
    kind: "image",
    capability: `cap ${n}`,
    created: "2026-01-01",
    verified: true,
    bytes: 1000,
    duration_s: null,
    preview_state: "fresh",
    thumb: `/t/${n}.png`,
    open: `/open/${n}`,
    facet: "image",
    fingerprint: fp,
    updated_at: "2026-01-02",
    tools: [],
    ...over,
  };
}

function gallery(cards, over = {}) {
  return { folder: "demo", signature: "sig-1", tool_token: "tok", assets: cards, ...over };
}

async function bootPage({ state, seed = null, storageThrows = false, visible = true }) {
  const doc = makeDocument();
  doc.visibilityState = visible ? "visible" : "hidden";
  const storage = makeStorage(storageThrows);
  if (seed !== null) storage.store["facet-gallery:demo"] = seed;
  const openedUrls = [];
  const saved = {
    fetch: globalThis.fetch,
    document: globalThis.document,
    localStorage: globalThis.localStorage,
    window: globalThis.window,
  };
  globalThis.document = doc;
  globalThis.localStorage = storage;
  globalThis.window = { open: (url, target, features) => { openedUrls.push([url, target, features]); } };
  const fetch = makeFetch(state);
  globalThis.fetch = fetch;
  intervals.length = 0;
  cleared.length = 0;
  const source = `${MAIN}\n//# case=${bootPage.count++}\n`;
  const ns = await import(`data:text/javascript;base64,${Buffer.from(source, "utf8").toString("base64")}`);
  const restore = () => {
    globalThis.fetch = saved.fetch;
    globalThis.document = saved.document;
    globalThis.localStorage = saved.localStorage;
    globalThis.window = saved.window;
  };
  return { ns, doc, storage, fetch, openedUrls, restore };
}

bootPage.count = 0;

async function rendered(doc) {
  for (let i = 0; i < 100; i++) {
    if (doc.ids.grid.children.length > 0) return;
    await new Promise((resolve) => setImmediate(resolve));
  }
  throw new Error("the gallery did not render");
}

function cardsOf(doc) {
  const lines = [];
  for (const section of doc.ids.grid.children) {
    for (const line of section.children) {
      if (line.classList.contains("card")) lines.push(line);
    }
  }
  return lines;
}

function badgeOf(line) {
  for (const child of line.children) {
    if (child.className === "card-name") {
      return child.children.find((node) => node.className === "badge") ?? null;
    }
  }
  return null;
}

function toolButtonOf(line) {
  for (const child of line.children) {
    if (child.className === "tool-tools") return child.children[0] ?? null;
  }
  return null;
}

/* ---- the contract ---- */

test("a changed signature refetches and updates the cards in place", async () => {
  const state = {
    sig: "sig-1",
    gallery: gallery([card(0, "fp1"), card(1, "fp2")]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state });
  try {
    await rendered(page.doc);
    const first = page.ns.byFingerprint.get("fp1");
    assert.ok(first, "fp1 renders");
    assert.equal(first._thumb.src, "/t/0.png?v=fp1", "the thumbnail address carries the fingerprint");
    const sigCalls = () => page.fetch.calls.filter((call) => call.url === "/gallery.sig").length;
    const jsonCalls = () => page.fetch.calls.filter((call) => call.url === "/gallery.json").length;
    assert.equal(sigCalls(), 0, "boot reads the gallery, it does not poll yet");
    assert.equal(jsonCalls(), 1, "boot reads the gallery once");

    state.sig = "sig-2";
    state.gallery = gallery([card(0, "fp1", { thumb: "/t/0b.png" }), card(2, "fp3")], { signature: "sig-2" });
    await page.ns.poll();
    assert.equal(sigCalls(), 1, "a poll reads the signature");
    assert.equal(jsonCalls(), 2, "a changed signature refetches the gallery");
    assert.equal(page.ns.byFingerprint.get("fp1"), first, "an unchanged card keeps its node");
    assert.equal(first._thumb.src, "/t/0b.png?v=fp1", "a changed card refreshes its thumbnail");
    assert.equal(first.parent, page.ns.sections.get("image"), "the card stays under its facet");
    assert.equal(page.ns.byFingerprint.has("fp2"), false, "a removed card leaves");
    assert.ok(page.ns.byFingerprint.get("fp3"), "a new card is inserted");
    assert.deepEqual(
      cardsOf(page.doc).map((line) => line.dataset.fingerprint),
      ["fp1", "fp3"],
      "the lines follow the new order",
    );

    await page.ns.poll();
    assert.equal(jsonCalls(), 2, "an unchanged signature refetches nothing");
  } finally {
    page.restore();
  }
});

test("an update keeps the selected card when its line is rebuilt", async () => {
  const toolCard = card(0, "fp1", { tools: [{ label: "remix", package: "remix-pkg" }] });
  const state = {
    sig: "sig-1",
    gallery: gallery([toolCard]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state });
  try {
    await rendered(page.doc);
    const button = toolButtonOf(page.ns.byFingerprint.get("fp1"));
    button.focus();
    assert.equal(page.ns.focusedKey(), "fp1", "focus inside a card resolves to the card");

    state.sig = "sig-2";
    state.gallery = gallery(
      [card(0, "fp1", { tools: [{ label: "remix", package: "remix-pkg" }], thumb: null })],
      { signature: "sig-2" },
    );
    await page.ns.poll();
    const fresh = page.ns.byFingerprint.get("fp1");
    assert.ok(fresh, "the card is still listed");
    assert.equal(page.doc.activeElement, fresh, "the rebuilt card takes back the selection");
  } finally {
    page.restore();
  }
});

test("only unopened cards are badged and the title counts them", async () => {
  const state = {
    sig: "sig-1",
    gallery: gallery([card(0, "fp1"), card(1, "fp2")]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state, seed: JSON.stringify(["fp1"]) });
  try {
    await rendered(page.doc);
    assert.equal(badgeOf(page.ns.byFingerprint.get("fp1")), null, "an opened card shows no badge");
    const badge = badgeOf(page.ns.byFingerprint.get("fp2"));
    assert.ok(badge, "an unopened card is badged");
    assert.equal(badge.textContent, "new", "the badge reads new");
    assert.equal(page.doc.title, "(1) facet gallery", "the title counts the new cards");
    assert.equal(page.doc.ids["gal-new"].hidden, false, "the header count shows");
    assert.equal(page.doc.ids["gal-new"].textContent, "(1) new", "the header counts the new cards");
  } finally {
    page.restore();
  }
});

test("a first visit marks every card new", async () => {
  const state = {
    sig: "sig-1",
    gallery: gallery([card(0, "fp1"), card(1, "fp2")]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state });
  try {
    await rendered(page.doc);
    assert.ok(badgeOf(page.ns.byFingerprint.get("fp1")), "no stored set marks every card");
    assert.ok(badgeOf(page.ns.byFingerprint.get("fp2")), "no stored set marks every card");
    assert.equal(page.doc.title, "(2) facet gallery", "the title counts every new card");
  } finally {
    page.restore();
  }
});

test("opening a card persists its fingerprint and clears its badge", async () => {
  const state = {
    sig: "sig-1",
    gallery: gallery([card(0, "fp1"), card(1, "fp2")]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state, seed: JSON.stringify(["fp1"]) });
  try {
    await rendered(page.doc);
    page.ns.byFingerprint.get("fp2").click();
    assert.deepEqual(
      JSON.parse(page.storage.store["facet-gallery:demo"]),
      ["fp1", "fp2"],
      "opening a card adds its fingerprint to the set",
    );
    assert.equal(badgeOf(page.ns.byFingerprint.get("fp2")), null, "the badge clears on open");
    assert.equal(page.doc.title, "facet gallery", "the title clears with the last badge");
    assert.equal(page.doc.ids["gal-new"].hidden, true, "the header count hides with the last badge");
  } finally {
    page.restore();
  }
});

test("a tool button posts the token and opens the answer url", async () => {
  const toolCard = card(0, "fp1", { tools: [{ label: "remix", package: "remix-pkg" }] });
  const state = {
    sig: "sig-1",
    gallery: gallery([toolCard]),
    tool: async (url, options) => {
      assert.equal(url, "/tool/0/remix-pkg", "the post names the card and the package");
      assert.equal(options.method, "POST", "the tool call is a post");
      assert.equal(options.headers["X-Facet-Token"], "tok", "the post carries the tool token");
      return { ok: true, json: async () => ({ url: "/open/0" }) };
    },
  };
  const page = await bootPage({ state });
  try {
    await rendered(page.doc);
    const line = page.ns.byFingerprint.get("fp1");
    const button = toolButtonOf(line);
    assert.ok(button, "a card with tools shows a button");
    assert.equal(button.textContent, "remix", "the button carries the tool label");
    button.click();
    await new Promise((resolve) => setImmediate(resolve));
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(page.openedUrls, [["/open/0", "_blank", "noopener"]], "the answer url opens in a new tab");
  } finally {
    page.restore();
  }
});

test("a tool error shows its text on the card", async () => {
  const toolCard = card(0, "fp1", { tools: [{ label: "remix", package: "remix-pkg" }] });
  const state = {
    sig: "sig-1",
    gallery: gallery([toolCard]),
    tool: async () => ({ ok: false, text: async () => "no such package" }),
  };
  const page = await bootPage({ state });
  try {
    await rendered(page.doc);
    const line = page.ns.byFingerprint.get("fp1");
    toolButtonOf(line).click();
    await new Promise((resolve) => setImmediate(resolve));
    await new Promise((resolve) => setImmediate(resolve));
    const error = line.children.find((child) => child.className === "tool-error") ?? null;
    assert.ok(error, "an error answer shows on the card");
    assert.equal(error.textContent, "no such package", "the error text is the answer text");
    assert.equal(page.openedUrls.length, 0, "a failed tool opens nothing");
  } finally {
    page.restore();
  }
});

test("a browser that refuses storage still shows every card, with nothing marked", async () => {
  const state = {
    sig: "sig-1",
    gallery: gallery([card(0, "fp1"), card(1, "fp2")]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state, storageThrows: true });
  try {
    await rendered(page.doc);
    assert.equal(cardsOf(page.doc).length, 2, "every card shows");
    assert.equal(badgeOf(page.ns.byFingerprint.get("fp1")), null, "nothing is marked");
    assert.equal(badgeOf(page.ns.byFingerprint.get("fp2")), null, "nothing is marked");
    assert.equal(page.doc.title, "facet gallery", "the title counts nothing");
    page.ns.byFingerprint.get("fp1").click();
    assert.equal(cardsOf(page.doc).length, 2, "a refused write still shows every card");
  } finally {
    page.restore();
  }
});

test("polling stops while the tab is hidden and resumes when visible", async () => {
  const state = {
    sig: "sig-1",
    gallery: gallery([card(0, "fp1")]),
    tool: () => { throw new Error("no tool call expected"); },
  };
  const page = await bootPage({ state });
  try {
    await rendered(page.doc);
    assert.equal(intervals.length, 1, "boot arms one poll every two seconds");

    page.doc.visibilityState = "hidden";
    const before = page.fetch.calls.length;
    await page.ns.poll();
    assert.equal(page.fetch.calls.length, before, "a hidden tab fetches nothing");

    page.doc.visibilityState = "visible";
    await page.ns.poll();
    assert.equal(page.fetch.calls.length, before + 1, "a visible tab polls once");

    page.doc.visibilityState = "hidden";
    page.doc.fire("visibilitychange");
    assert.ok(cleared.length >= 1, "hiding the tab stops the beat");
    page.doc.visibilityState = "visible";
    page.doc.fire("visibilitychange");
    assert.ok(intervals.length >= 2, "showing the tab polls and arms again");
  } finally {
    page.restore();
  }
});
