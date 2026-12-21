# sculta

Watertight 3D parts from Sculta-Pipe scripts with the pinned Sculta 0.4.7
engine (pure Rust, CPU only). The runner feeds the piece's `.pipe` script to
`sculta eval --strict --scene` on stdin, once per artifact: `<name>.step`
(AP214 analytic B-rep, required), `<name>.glb`, `<name>.stl`, `<name>.obj`
and `<name>.svg` (optional but reported). Every run lints first
(`sculta lint --json`) and refuses to ship lint errors or zero solids;
`preview` renders the quad 4-view PNG and the dimensioned SVG blueprint in
milliseconds.

Nothing is ever installed on the host beyond `facet pull sculta`, which
fetches the pinned per-platform binary the manifest's `[[models]]` entries
record (Linux x86_64/ARM64, macOS ARM64/x86_64, Windows x64, each with its
SHA-256). The runner locates the engine through `SCULTA_EXE`, then `PATH`
(`sculta` / `sculta.exe`), and probes `sculta --version` in `doctor`.
`FACET_HOME` is always scratch beside the run's assets, never `~/.facet`.
The WASM build ships through `npx sculta-3d` for browser-side previews and
needs no pin here.

License: Sculta is GPL-3.0, recorded in `package.toml` like every package.
