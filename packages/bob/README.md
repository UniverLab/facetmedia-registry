Retired from the index: the pinned download answers 404. Not installable until a release exists at the pinned URL.

# bob

PBR path-traced stills and light animations from Sculta-Pipe scripts with the
pinned Bob 0.1.0 engine (pure CPU path-tracing, no GPU). The runner feeds the
piece's `.pipe` script to `bob render` on stdin, twice per run: `<name>.png`
(the path-traced still, required) and `<name>.gif` or `<name>.y4m` (the light
animation, required). Every run lints first (`bob lint --json`) and refuses to
ship lint errors or zero solids; `verify` re-runs the geometric `--json`
checks with no Blender import; `preview` shapes the still into the `cad`
preview document.

Bob is experimental and Linux x86_64 only. Every verb refuses to run unless
the piece passes `experimental = true`, and refuses any other platform even
then. Nothing is ever installed on the host beyond `facet pull bob`
(experimental), which fetches the pinned Linux x86_64 binary the manifest's
`[[models]]` entry records with its SHA-256. The runner locates the engine
through `BOB_EXE`, then `PATH` (`bob`), and probes `bob --version` in
`doctor`. `FACET_HOME` is always scratch beside the run's assets, never
`~/.facet`.

License: Bob is MIT, recorded in `package.toml` like every package.
