#!/usr/bin/env node
/** Build the vendored canvas editor: exact pins, local assets only.
 *
 * Run from the repository root with the registry's pinned node (22.21.0):
 *
 *   node packages/canvas/scripts/build-canvas-editor.mjs
 *
 * It installs the exact pinned dependencies into a throwaway directory,
 * bundles the review entry (react, react-dom and the prebuilt
 * @excalidraw/excalidraw) with the exact pinned esbuild, keeps only the
 * en and es locale chunks plus the lazy image/worker chunks, points the
 * CDN fallback at loopback so a missing asset fails closed instead of
 * reaching another host, and writes vendor/BUILD.json with every pinned
 * version. The committed vendor/ stays at most 6 MB.
 */
import { execFileSync } from "node:child_process";
import {
  cpSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const PINS = {
  node: "22.21.0",
  esbuild: "0.28.2",
  react: "18.3.1",
  "react-dom": "18.3.1",
  "@excalidraw/excalidraw": "0.18.1",
};
const VENDOR_MB = 6;
const FALLBACK_FROM = "https://esm.sh/";
const FALLBACK_TO = "http://127.0.0.1:9/";

const here = dirname(fileURLToPath(import.meta.url));
const pkg = resolve(here, "..");
const vendor = join(pkg, "vendor");

function sh(cmd, args, options = {}) {
  execFileSync(cmd, args, { stdio: "inherit", ...options });
}

function dirBytes(dir) {
  let total = 0;
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    const info = statSync(path);
    total += info.isDirectory() ? dirBytes(path) : info.size;
  }
  return total;
}

async function main() {
  if (!process.version.startsWith("v22.")) {
    console.warn(`warn: pinned node is ${PINS.node}, running ${process.version}`);
  }
  const work = mkdtempSync(join(tmpdir(), "canvas-editor-"));
  try {
    writeFileSync(join(work, "package.json"), JSON.stringify({ type: "module" }));
    const specs = Object.entries(PINS)
      .filter(([name]) => name !== "node")
      .map(([name, version]) => `${name}@${version}`);
    sh("npm", ["install", "--no-audit", "--no-fund", "--no-save", ...specs], { cwd: work });
    const nm = join(work, "node_modules");
    const { build } = await import(pathToFileURL(join(nm, "esbuild", "lib", "main.js")).href);
    const installed = JSON.parse(
      execFileSync("npm", ["ls", "--json", "--omit", "dev"], { cwd: work }).toString(),
    );
    for (const [name, version] of Object.entries(PINS)) {
      if (name === "node") continue;
      const found = installed.dependencies?.[name]?.version;
      if (found !== version) throw new Error(`${name} installed ${found}, pinned ${version}`);
    }
    rmSync(vendor, { recursive: true, force: true });
    mkdirSync(join(vendor, "assets", "fonts"), { recursive: true });

    await build({
      entryPoints: [join(pkg, "scripts", "editor-entry.jsx")],
      bundle: true,
      minify: true,
      splitting: true,
      format: "esm",
      outdir: vendor,
      nodePaths: [nm],
      entryNames: "editor",
      external: ["@excalidraw/mermaid-to-excalidraw"],
      plugins: [
        {
          name: "locales-only",
          setup(build) {
            build.onResolve({ filter: /locales\/[^/]+\.js$/ }, (args) => {
              const base = args.path.split("/").pop();
              if (/^(en|es|percentages)-[^/]*\.js$/.test(base)) return null;
              return { path: args.path, external: true };
            });
          },
        },
      ],
    });

    const excal = join(nm, "@excalidraw", "excalidraw");
    const css = readFileSync(join(excal, "dist", "prod", "index.css"), "utf8");
    const rewritten = css.split("./fonts/").join("/vendor/assets/fonts/");
    if (rewritten === css) throw new Error("the editor CSS names no ./fonts/ to repoint");
    writeFileSync(join(vendor, "editor.css"), rewritten);

    const fonts = join(excal, "dist", "prod", "fonts");
    for (const family of readdirSync(fonts)) {
      if (family === "Xiaolai") continue;
      cpSync(join(fonts, family), join(vendor, "assets", "fonts", family), { recursive: true });
    }
    const licenses = [
      "OFL-Assistant.txt", "OFL-Cascadia.txt", "OFL-Excalifont.txt",
      "OFL-Liberation.txt", "OFL-Lilita.txt", "OFL-Nunito.txt", "OFL-Virgil.txt",
      "MIT-ComicShanns.txt", "MIT-Excalidraw.txt", "MIT-React.txt",
    ];
    for (const name of licenses) {
      cpSync(join(pkg, "scripts", "licenses", name), join(vendor, "assets", "fonts", name));
    }

    let patched = 0;
    for (const name of readdirSync(vendor)) {
      if (!name.endsWith(".js")) continue;
      const path = join(vendor, name);
      const text = readFileSync(path, "utf8");
      if (!text.includes(FALLBACK_FROM)) continue;
      patched += text.split(FALLBACK_FROM).length - 1;
      writeFileSync(path, text.split(FALLBACK_FROM).join(FALLBACK_TO));
    }
    if (patched < 1) throw new Error("the CDN fallback was not found to patch");
    console.log(`patched ${patched} CDN fallback reference(s) to loopback`);

    writeFileSync(join(vendor, "BUILD.json"), JSON.stringify({
      node: PINS.node,
      esbuild: installed.dependencies.esbuild.version,
      react: installed.dependencies.react.version,
      "react-dom": installed.dependencies["react-dom"].version,
      "@excalidraw/excalidraw": installed.dependencies["@excalidraw/excalidraw"].version,
    }, null, 2) + "\n");

    const bytes = dirBytes(vendor);
    console.log(`vendor/: ${(bytes / 1048576).toFixed(2)} MB`);
    if (bytes > VENDOR_MB * 1048576) throw new Error(`vendor/ over the ${VENDOR_MB} MB limit`);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

await main();
