#set page(paper: "a4", margin: 22mm, fill: rgb("#f4f0ea"))
#set text(size: 11pt, fill: rgb("#1d1510"))
#set heading(numbering: "1.1")

= Deterministic Technical Report

This report is compiled in milliseconds by Typst without any headless browser.

== Energy Balance

For an adiabatic control volume in steady flow, the rate equation reads:

$ dot(Q) - dot(W) = sum dot(m)_e h_e - sum dot(m)_i h_i $

== Summary Metrics

#table(
  columns: (auto, 1fr, auto),
  stroke: 0.6pt + rgb("#6b5a43"),
  [*Metric*], [*Description*], [*Value*],
  [Compile], [Single static Rust binary], [Deterministic],
  [Output], [Paginated PDF + PNG previews], [144 PPI],
)
