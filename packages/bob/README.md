# bob

Experimental CPU path-traced stills and animations from Sculta-Pipe scripts
with the pinned Bob 1.3 engine. Bob is experimental: the project is a week
old and publishes several versions a day, so facet pins v1.3 and nothing
else. It runs on Linux x86_64 only and renders on the CPU (no GPU).

`bob.render` takes a `.pipe` script and a `name` and writes two assets: the
path-traced still `<name>.png` (one frame) and the animation `<name>.gif` or
`<name>.y4m`. Every run asks the engine for `bob eval --json`, reads its one
JSON answer, and refuses a part that is not watertight. `verify` re-checks
the engine's geometry, re-renders the still and counts the animation frames;
`preview` shapes the still into the `cad` preview document in millimetres.

## Pieces

- `script`: the `.pipe` file. Its numbers are in the script's own units:
  `units("mm")`, `"cm"`, `"m"` or `"in"`; a script with no `units(...)` line
  is in metres. Other units refuse the run before the engine starts.
- `name`: `^[a-z0-9][a-z0-9-]*$`.
- `frames` (1..240, default 24), `fps` (1..60, default 24), `format` (`gif` or
  `y4m`, default `gif`), `size` (`WxH`, at most 8192x4096, default: the
  script's own `render(size=...)`).

The examples are `examples/plate.pipe` (a steel plate with holes, one still)
and `examples/spin.pipe` with `examples/spin.toml` (the same plate turning
for twelve frames).

## Script language

The language reference is the engine's own: `bob spec` prints the spec
topics of the pinned binary. The topic list belongs to v1.3; this package
does not copy it, so read it from `bob spec` on the binary that `facet pull
bob` installed.

## Pitfalls

- A cutter must pass right through the solid it cuts.
- Parts that touch only along an edge are not watertight: the run refuses and
  names the part.
- Numbers in `parts` and the record are in script units until `preview` and
  `run` convert them to millimetres.
- The runner finds its sibling modules by putting its own folder first on sys.path; a helper beside runner.py needs no config.

## Installation and checks

`facet pull bob` (experimental) downloads the one pinned file, the Linux
x86_64 executable from the v1.3 release, checked by its SHA-256. Nothing else
is downloaded: not Bob's installer, not `bob-gpu`, not `bob-fbx`, not its MCP
server. `doctor` checks the platform, the model and its pin, and at full
depth one smoke render.

License: Bob is MIT, recorded in `package.toml` like every package.
