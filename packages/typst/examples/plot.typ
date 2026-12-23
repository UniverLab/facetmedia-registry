#set page(width: 140mm, height: 85mm, margin: 8mm, fill: rgb("#f4f0ea"))
#set text(size: 9pt, fill: rgb("#1d1510"))

#text(weight: "bold", size: 11pt)[Signal Response Curve]
#v(4pt)
#box(width: 100%, height: 55mm, stroke: 0.8pt + rgb("#6b5a43"), inset: 6pt)[
  #place(top + left, dx: 6pt, dy: 44mm)[
    #line(length: 108mm, stroke: 0.8pt + rgb("#1d1510"))
  ]
  #place(top + left, dx: 6pt, dy: 4mm)[
    #line(angle: 90deg, length: 40mm, stroke: 0.8pt + rgb("#1d1510"))
  ]
  #place(top + left, dx: 6pt, dy: 4mm)[
    #curve(
      stroke: 2pt + rgb("#87222c"),
      curve.move((0mm, 36mm)),
      curve.line((25mm, 24mm)),
      curve.line((52mm, 14mm)),
      curve.line((80mm, 18mm)),
      curve.line((106mm, 5mm)),
    )
  ]
]
