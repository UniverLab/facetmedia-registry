---
name: letria
description: Long LaTeX documents built to a verified PDF with real pagination, footnotes, indexes, bibliography and math through the person-installed letria binary.
---
# letria

Build a long, real document — a report, an article or a thesis — from
LaTeX with the person-installed `letria` binary. One capability,
`letria.document`, writing the `document` kind as `<name>.pdf` plus
one PNG per page.

## When to use

- `letria.document` for a document that needs real pagination: many
  pages, footnotes, an index, a bibliography, cross-references and
  mathematics. Chrome pagination cannot give those.
- Pieces of one visual page — a poster, an infographic, a slide — stay in
  `deck`; letria is for documents that run to pages.
- The machine must have `letria` 0.10.0 or newer on `PATH`. facet never
  installs or bundles it; `doctor` fails with the install line when it is
  missing or older. When only the deprecated `texforge` alias is
  installed, the runner falls back to it.

## Pieces

One document per piece: the main `.tex` file in `main`, resolved
relative to the piece, with its sibling sources beside it; a `name`
matching `[a-z0-9][a-z0-9-]*`; and `author` for the document author.

```toml
[inputs]
main = "tesis/main.tex"
name = "tesis"
author = "Ada Lovelace"
```

The runner copies the main file and its sibling sources into a scratch
build directory and writes the `project.toml` itself (`[document] title =
name, author = author, template = "general"`, `[build] entry` = the main
file's name, plus `bibliography` when a `.bib` sits beside the piece). It
never runs the interactive `letria init`. The real keys and the exact
invocations are in [references/build.md](references/build.md). A runnable
piece is `examples/hello-world.toml`, with `hello-world.tex` beside it. Mermaid,
D2 and Graphviz blocks in the source render inside the document, in pure Rust,
with no browser or external diagram binary.

## Judging the result

Check first in every flow: run `letria check` before compiling — most
build failures (missing inputs, broken refs and cites, unclosed
environments) surface without a compile cycle.

`verify` runs the linter `letria check` — a broken `\ref`, a missing
`\cite` or a missing input is an error and fails the run — then
`letria pdf info` and passes only when the page count is above 0. The
source-to-PDF fidelity check `letria pdf check` is recorded as warnings
only and never gates. `preview` rasterizes the PDF with `letria
preview` into `preview/page-NN.png` and writes the document preview
(`page_count`, `pages`), which the person reads as the PDF in a browser
and an agent reads page by page.

Expect automatic reruns: the engine loops TeX and BibTeX until
cross-references settle, so never add a manual recompile pass and never
parse intermediate files. Keep content separate from style: layout lives
in the template and the preamble, prose in the body — restyling then
swaps one file, not every page.

Acceptance is agent-side: after `verify` passes, extract the PDF text
(`letria pdf text`), confirm `letria pdf check` shows no new
warnings, and confirm `letria pdf info` shows the fonts embedded — a
PDF that opens is not a PDF that reads.
Divergence: public guidance gates on those probes, but facet's `verify`
stays check-plus-page-count so automation never blocks on warnings; the
agent confirms readability itself.

## Pitfalls

- `letria` is person-installed: a pull only creates the environment.
  Never expect facet to install, upgrade or bundle the binary.
- Escape the seven specials (`& % $ # _ { }`) with a backslash, and
  `~ ^ \` outside their commands — `~` is a non-breaking space, not a
  tilde. Left bare they break the build or silently misrender.
- A failed build is a runner failure carrying letria's log tail; fix
  error #1 and rebuild, ignoring everything below it — LaTeX fails at
  the earliest breakage and the tail of the log misleads.
- Do not stage a `project.toml` of your own and do not run `letria
  init`: the runner writes the real `[document]` and `[build]` keys.
  Never commit the interactive path in automation: no wizards, no
  hand-written generated files.

Sources: [references/sources.md](references/sources.md) lists the public
sources the guidance above draws on, with their licences.
