# Sources for the cad skill

Every practice in the skill is paraphrased in facet's own words; no passage
is copied. One row per source the new text relies on: URL, maintainer,
licence as the research report states it, and what was taken (a fact or a
paraphrased practice).

| # | URL | Maintainer | Licence | Taken |
|---|---|---|---|---|
| S1 | https://raw.githubusercontent.com/earthtojake/text-to-cad/main/skills/cad/SKILL.md | Thompson Labs LLC (earthtojake) | MIT | Fillet-order conflict evidence; near-tangent booleans pass `is_valid` with the wrong region; `bounding_box()` over-reads on lofted solids; cut vs marking layer separation |
| S2 | https://raw.githubusercontent.com/earthtojake/text-to-cad/main/skills/engineering-drawing/SKILL.md | Thompson Labs LLC (earthtojake) | MIT | Measured-not-retyped dimensions; hidden-tangent and annotation discipline for drawings |
| S3 | https://raw.githubusercontent.com/Nocetic/flowly/main/flowly/skills_library/cadquery/SKILL.md | Nocetic | Apache-2.0 | Silent-selector principle; stable tagging; params-block convention |
| S4 | https://raw.githubusercontent.com/tommasobbianchi/3dprint-pipeline/main/skills/_legacy/cadquery-codegen/SKILL.md | tommasobbianchi | MIT | OCC error catalogue shape; fillets-on-primitives rule; XZ extrude-direction gotcha |
| S5 | https://raw.githubusercontent.com/luminary19/atelier/main/skills/forge-parametric/references/build123d-cadquery.md | luminary19/atelier | none stated | Fact only: STEP round-trip tolerance practice; `.step`-not-`.stp` fact; `show()`-hangs-headless fact; cutter-offset fact |
| S7 | https://raw.githubusercontent.com/nohope88/step2cadquery/main/skills/cadcode/SKILL.md | nohope88 | MIT | Warnings-as-blocking; per-change render review; one-function-per-feature scripts |
| S8 | https://raw.githubusercontent.com/flowful-ai/cad-skill/main/SKILL.md | flowful-ai | PolyForm-Noncommercial-1.0.0 | Facts only: dimension-research habit (datasheets, two sources, source noted at the parameter) |
| S9 | https://raw.githubusercontent.com/Yarnadori/electronic-component-cad/main/SKILL.md | Yarnadori | MIT | Evidence discipline: specified vs estimated dimensions; STEP reimport check |
| S10 | https://github.com/saudalsaeed/agentcad-skills/blob/main/skills/agentcad/SKILL.md | Saud Alsaeed | MIT | Verify-against-a-feature-list pattern; multi-view preview plus measurement |
| S12 | https://raw.githubusercontent.com/jaydenyu0210/archspace/HEAD/docs/research/dxf-r12.md | archspace project | none stated | Facts only: audit-fixes-hide-refusals; alignment-point bug; version/entity-set mismatch analysis |
| S13 | https://ezdxf.mozman.at/docs/howto/document.html | Manfred Moitzi (ezdxf) | MIT | API-is-unitless vs `$INSUNITS`-header split; audit/recover; viewport framing |
| S14 | https://dxf-desk.skillsafe.ai/llms.txt | DXF-Desk | none stated | Facts only: open-contour rejection; cut-layer annotation hazard |
| S15 | https://cadquery.readthedocs.io/en/latest/selectors.html | CadQuery project | Apache-2.0 | Selector semantics: non-planar-face and non-linear-edge surprises |
| S16 | https://arxiv.org/html/2501.19054v3 | Microsoft Research Asia (CADFusion) | arXiv (research) | Sequential plus visual feedback beats either alone (backing for the re-render loop) |
| S18 | https://github.com/rockyshi-glitch/sheet_metal_ai_assistant/blob/main/AGENTS.md | sheet-metal assistant project | none stated | Fact only: CUT/BEND/TEXT layer convention |
| S19 | https://github.com/elvarofficial/teardown | elvarofficial | MIT | Real dimensions first with one constant per value and a hand-checked derived number (32 teeth at module 4 mm give a 128 mm pitch diameter, half of whose circumference is a 201 mm rack stroke), at commit `a91262a`. Paraphrased; no wording copied |
