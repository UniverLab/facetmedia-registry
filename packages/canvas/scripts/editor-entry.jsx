/** The review editor entry: Excalidraw over a locked background image. */

import React from "react";
import { createRoot } from "react-dom/client";
import { Excalidraw, exportToCanvas } from "@excalidraw/excalidraw";

const BACKGROUND_ID = "canvas-background";

function renamePersonIds(elements) {
  const seen = new Set(elements.map((element) => element.id));
  let changed = false;
  const fixed = elements.map((element) => {
    if (typeof element.id !== "string" || !element.id.startsWith("ag-")) return element;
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

export function mount({ root, imageDataUrl, mimeType, width, height, langCode, theme = "dark" }) {
  const apiRef = { current: null };
  const fileId = "canvas-background-file";
  const background = {
    id: BACKGROUND_ID,
    type: "image",
    x: 0,
    y: 0,
    width,
    height,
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
  };
  const files = {
    [fileId]: { mimeType, id: fileId, dataURL: imageDataUrl, created: Date.now() },
  };
  function onChange(elements) {
    const { fixed, changed } = renamePersonIds(elements);
    if (changed && apiRef.current) apiRef.current.updateScene({ elements: fixed });
  }
  createRoot(root).render(
    React.createElement(Excalidraw, {
      theme,
      initialData: {
        elements: [background],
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
    setElements(elements) {
      if (apiRef.current) apiRef.current.updateScene({ elements });
    },
    async exportPng() {
      if (!apiRef.current) throw new Error("the editor is not ready");
      const elements = apiRef.current.getSceneElements();
      const filesNow = apiRef.current.getFiles();
      const canvas = await exportToCanvas({ elements, files: filesNow });
      return canvas.toDataURL("image/png");
    },
  };
}
