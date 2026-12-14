# Preview schemas

One **JSON Schema per asset kind** (draft 2020-12, `additionalProperties: false`
everywhere, no `$ref`), describing the `<asset>.preview.json` file a package's
`preview` verb writes beside its asset. The file is named after the kind:
`schemas/preview/<kind>.schema.json`, where `<kind>` is the kind a capability
declares (`audio`, `cad`, ...) — the same kind names the
[viewer](../../viewers/README.md). Each schema describes one preview file of
that kind; a package whose preview does not match it is a review blocker.
`generic.schema.json` is the fallback for kinds without their own schema,
including `text`. A kind the core previews itself has no schema here at all:
`document` (a paginated PDF plus one PNG per page) is served by its viewer at
`/viewer/`, beside the PDF at `/asset/<name>`; its preview shape — `preview`,
`kind`, `summary`, `page_count`, `pages`, plus `notes` (the `{ page, text }`
tables in page order, `[]` when the piece names none, read by the slides
viewer) — is the core's document fixture, not a schema in this directory.

A field is added only when a viewer or an agent uses it.

The viewer of the same kind draws the file for a person, and an agent reads it
without opening the asset — a misheard sentence in a narration, a misplaced
hole in a CAD part.

`scripts/check-previews.py` validates every example in `examples/` against its
schema (each `*.invalid.json` must fail, and an example with no schema of its
own fails the check). Give it file paths instead and it validates those files
against the schema of the `kind` each one declares — how a package spec checks
the preview its runner wrote:

```bash
uv run scripts/check-previews.py build/laboratorio.wav.preview.json
```

A file that names no kind fails. A kind with no schema of its own — `text`,
for instance — is validated against `generic.schema.json`, the fallback.

## Examples

`examples/<kind>.json` is one valid file per schema; `examples/<kind>.invalid.json`
is the same file with one defect, so the check proves the schema accepts the
first and rejects the second — a waveform of 600 bins instead of 1200, a
negative hole diameter, a `fields` value that is a list. A new kind adds the
pair: `cad.json` is the lab's escuadra with two holes and its two views,
`audio.json` a 9.6 s narration with its word alignment, `video.json` the lab's
two-second fog clip, `post.json` a two-post text-only thread, `generic.json`
a short `text` asset.

## Common fields

- `preview`: format version, always `1`.
- `kind`: asset kind (`audio` / `cad` const; generic matches `^[a-z][a-z0-9-]*$`).
- `summary`: one line for an agent, at most 160 chars.

## Generic fields

- `fields`: object of scalar values (string, number, boolean or null).

## Audio fields

- `duration_s`: audio duration in seconds, > 0.
- `sample_rate_hz`: sample rate in hertz, integer > 0.
- `channels`: channel count, integer > 0.
- `waveform.bins`: peak bin count, always 1200.
- `waveform.min`: per-bin minimum peak, 1200 floats in [-1, 1].
- `waveform.max`: per-bin maximum peak, 1200 floats in [-1, 1].
- `loudness.integrated_lufs`: integrated loudness in LUFS.
- `loudness.peak_dbfs`: true peak in dBFS.
- `loudness.target_lufs`: normalisation target in LUFS, null when not normalised.
- `loudness.momentary.step_s`: momentary step in seconds, always 0.1.
- `loudness.momentary.window_s`: momentary window in seconds, always 0.4.
- `loudness.momentary.lufs`: momentary loudness in LUFS, null for silent windows below -70 LUFS.
- `silences`: stretches longer than 1 s below -50 dBFS.
- `silences[].start_s`: silence start in seconds, >= 0.
- `silences[].end_s`: silence end in seconds, >= 0.
- `clipped_samples`: samples at or above -0.1 dBFS, integer >= 0.
- `cut`: cut times, optional, for a capability that trims (convert).
- `cut.requested`: the cut the piece wrote, `{start_s, end_s}` (either null).
- `cut.applied`: the cut the run wrote, after snapping to words when a transcript was given.
- `speech`: narration speech data, optional, for narration assets.
- `speech.text`: reference narration text.
- `speech.transcript`: recognised transcript of the narration.
- `speech.wer`: word error rate of the transcript, 0 to 1.
- `speech.alignment`: word alignment from the WER computation.
- `speech.alignment[].ref`: reference word, null for insertions.
- `speech.alignment[].hyp`: hypothesis word, null for deletions.
- `speech.alignment[].op`: alignment operation, one of `ok`, `sub`, `del`, `ins`.

## CAD fields

- `solid`: solid data, optional, when the asset has a solid.
- `solid.valid`: whether the solid is valid.
- `solid.volume_mm3`: solid volume in cubic millimetres, >= 0.
- `solid.bbox_mm`: bounding box [x, y, z] in millimetres.
- `solid.faces`: face count, integer >= 0.
- `solid.solids`: solid count, integer >= 0.
- `solid.holes`: cylindrical faces, deduplicated by axis and centre.
- `solid.holes[].center_mm`: hole centre [x, y, z] in millimetres.
- `solid.holes[].diameter_mm`: hole diameter in millimetres, > 0.
- `solid.holes[].axis`: hole axis vector.
- `drawing`: drawing data, optional, when the asset has a drawing.
- `drawing.units`: drawing units.
- `drawing.entities`: entity count, integer >= 0.
- `drawing.layers`: per-layer entity counts.
- `drawing.layers[].name`: layer name.
- `drawing.layers[].entities`: entity count on this layer, integer >= 0.
- `drawing.audit`: drawing audit result.
- `drawing.audit.errors`: audit error count, integer >= 0.
- `drawing.audit.fixes`: audit fix count, integer >= 0.
- `extrude`: extruded model facts, optional, when the asset has an extrude JSON.
- `extrude.name`: asset base name.
- `extrude.units`: model units, always `m`.
- `extrude.total_volume_m3`: total mesh volume in cubic metres, >= 0.
- `extrude.bbox_m`: overall bounding box [dx, dy, dz] in metres, null when empty.
- `extrude.bounds_m`: overall bounds [xmin, ymin, zmin, xmax, ymax, zmax] in metres, null when empty.
- `extrude.layers`: per-layer model facts.
- `extrude.layers[].layer`: layer name.
- `extrude.layers[].polygons`: region polygon count, integer >= 0.
- `extrude.layers[].area_m2`: solid area in square metres, >= 0.
- `extrude.layers[].volume_m3`: mesh volume in cubic metres, >= 0.
- `extrude.layers[].bbox_m`: layer bounding box [dx, dy, dz] in metres.
- `extrude.layers[].bounds_m`: layer bounds [xmin, ymin, zmin, xmax, ymax, zmax] in metres.
- `extrude.warnings`: ignored entities, unmatched polygons and unused openings.
- `views`: rendered views beside the asset, at least one.
- `views[].file`: view file beside the asset (PNG/SVG).
- `views[].label`: view label.

## Image fields

- `name`: asset base name, `[a-z0-9][a-z0-9-]*`.
- `prompt`: the prompt the image was generated from.
- `seed`: sampling seed, integer >= 0.
- `width`: image width in pixels, integer >= 1.
- `height`: image height in pixels, integer >= 1.

## Video fields

- `name`: asset base name, `[a-z0-9][a-z0-9-]*`.
- `prompt`: the prompt describing the movement the clip was generated from.
- `seed`: sampling seed, integer >= 0.
- `width`: clip width in pixels, integer >= 1.
- `height`: clip height in pixels, integer >= 1.
- `length`: frame count at the clip's frame rate, integer >= 1.
- `fps`: frame rate in frames per second, integer >= 1.
- `cut`: trim times, optional, for a capability that trims (transcode).
- `cut.requested`: the trim the piece wrote, `{start_s, end_s}` (either null).
- `cut.applied`: the trim the run wrote, after snapping to words when a transcript was given.

## Post fields

- `network`: the network the posts went to.
- `account`: the account that sent them.
- `state`: the state the network holds the posts in, one of `published`, `draft`,
  `private`, `scheduled`, `processing`, `unknown`.
- `images`: every media file the posts carried, relative to the receipt; empty
  for a text-only post or thread. facet serves exactly these names from the
  receipt's directory, so a path that is absolute or climbs out with `..`
  never reaches the viewer.
- `posts`: the posts, in thread order, at least one.
- `posts[].text`: the post's text, the only place it lives.
- `posts[].url`: the post's public URL.
- `posts[].media`: the media this post carried, in order.
- `posts[].media[].file`: an entry of `images`.
- `posts[].media[].alt`: the alt text the network holds, null when it has none.

The receipt keeps only `{id, url}` per post; this preview is where the text and
its media are read. `scripts/check-previews.py` cannot prove an entry of
`images` exists or that a media `file` is one of them: a test beside the
package's fixture does.

