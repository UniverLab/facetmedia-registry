/** The review editor entry: an optional locked background plus an editable scene. */

import React from "react";
import { createRoot } from "react-dom/client";
import { Excalidraw, exportToCanvas } from "@excalidraw/excalidraw";

const BACKGROUND_ID = "canvas-background";

function renamePersonIds(elements, preserved = new Set()) {
  const seen = new Set(elements.map((element) => element.id));
  let changed = false;
  const fixed = elements.map((element) => {
    if (typeof element.id !== "string" || !element.id.startsWith("ag-")) return element;
    if (preserved.has(element.id)) return element;
    let next = `m-${element.id.slice(3)}`;
    if (next === "m-" || next === "ag-") next = "m-renamed";
    let candidate = next;
    let suffix = 2;
    while (seen.has(candidate)) candidate = `${next}-${suffix++}`;
    seen.add(candidate);
    changed = true;
    return { ...element, id: candidate };
  });
  return { fixed, changed };
}

export function mount({ root, image = null, scene = null, langCode, theme = "dark" }) {
  const apiRef = { current: null };
  const preserved = new Set(
    ((scene && scene.elements) || [])
      .map((element) => element.id)
      .filter((id) => typeof id === "string" && id.startsWith("ag-")),
  );
  const elements = [];
  const files = {};
  if (scene) {
    for (const element of scene.elements || []) elements.push({ ...element });
    Object.assign(files, scene.files || {});
  }
  if (image) {
    const fileId = "canvas-background-file";
    elements.unshift({
      id: BACKGROUND_ID,
      type: "image",
      x: 0,
      y: 0,
      width: image.width,
      height: image.height,
      angle: 0,
      strokeColor: "transparent",
      backgroundColor: "transparent",
      fillStyle: "solid",
      strokeWidth: 1,
      strokeStyle: "solid",
      roughness: 0,
      opacity: 100,
      groupIds: [],
      frameId: null,
      roundness: { type: 3 },
      boundElements: [],
      link: null,
      locked: true,
      status: "saved",
      fileId,
      scale: [1, 1],
    });
    files[fileId] = {
      mimeType: image.mimeType,
      id: fileId,
      dataURL: image.dataUrl,
      created: Date.now(),
    };
  }
  function onChange(next) {
    const { fixed, changed } = renamePersonIds(next, preserved);
    if (changed && apiRef.current) apiRef.current.updateScene({ elements: fixed });
  }
  createRoot(root).render(
    React.createElement(Excalidraw, {
      theme,
      initialData: {
        elements,
        files,
        appState: {
          theme,
          scrollToContent: true,
          ...(theme === "light" ? { viewBackgroundColor: "#ffffff" } : {}),
        },
      },
      files,
      langCode,
      onChange,
      excalidrawAPI: (api) => {
        apiRef.current = api;
      },
    }),
  );
  return {
    getElements() {
      return apiRef.current ? apiRef.current.getSceneElements() : [];
    },
    setElements(next) {
      if (apiRef.current) apiRef.current.updateScene({ elements: next });
    },
    async exportPng() {
      if (!apiRef.current) throw new Error("the editor is not ready");
      const current = apiRef.current.getSceneElements();
      const filesNow = apiRef.current.getFiles();
      const canvas = await exportToCanvas({ elements: current, files: filesNow });
      return canvas.toDataURL("image/png");
    },
  };
}
