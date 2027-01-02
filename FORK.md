# FreeCAD-CH

FreeCAD-CH is a personal FreeCAD fork for Crawlspace Habitats LLC. It is built on
`upstream PR 31040` (V2 topological naming) and adds carried upstream changes, its own
fixes, and CI for Windows and macOS. It is not a FreeCAD release and is not meant for
general use. `ops#N` refers to the fork's private tracker.

This file lists what the fork adds to its base: every topic merged into `integration`,
and every commit in a carried topic that its upstream source doesn't have.

## Base

`base` (`9bf8437a11`) is:
- the head of `upstream PR 31040` (`fd2b469a32`, merge base with main `1ae6ec1fed`);
- main's build environment (OCCT 8.0.1, Qt 6.11), cherry-picked: `upstream PR 29611`
  (`dd4158418a`), 17 of the 18 commits of `upstream PR 32431` (`d1e6b37214` had nothing
  to change) and two pixi-only commits;
- two fixes to the PR's own code for C++23 and OCCT 8: `61d1ee763c` (MappedName's
  string section fields default to `"0"`) and `9bf8437a11` (OCCT includes in
  `SketchObject.cpp`).

## Topics

Each topic reaches `integration` through an in-fork PR with CI on Windows and macOS,
as a `--no-ff` merge, and its PR adds the topic's row here. "Starts from" is where the
branch was cut; a topic that starts from `integration` builds on the topics merged
before it. A topic's merge commit is the first-parent commit on `integration` that
names it.

| Topic | Type | Issue | Upstream source | Starts from | Merged | Drop when |
|---|---|---|---|---|---|---|
| `infra/ci` | infra | ops#8 | - | `base` | `b69bf98d21` (fork PR 1), 2026-09-28 | never; redo the trim on a new base |
| `infra/known-failures` | infra | ops#22 | - | `integration` `b69bf98d21` (needs `infra/ci`) | `cebac682fc` (fork PR 3), 2026-09-28 | never; each list file leaves with its issue |
| `carry/wirejoiner` | carry | ops#9 | `upstream PR 32943`: `3eeaee52fd`, `055ce2e59c` (cherry-picked unchanged as `6c3437ffb9`, `89a037fde4`) | `base` | `9ee6fe36ff` (fork PR 2), 2026-09-28 | a new base contains `upstream PR 32943` |
| `fix/23-elementmapversion-guards` | fix | ops#23 | - | `integration` `cebac682fc` (needs `infra/known-failures`) | `e1459baf2d` (fork PR 5), 2026-09-28 | a new base's naming tests no longer use `ElementMapVersion` |
| `infra/fork-md` | infra | ops#4 | - | `integration` `e1459baf2d` | `b4e1a97e35` (fork PR 6), 2026-09-28 | never |
| `fix/23-app-gtests` | fix | ops#23 | - | `integration` `e1459baf2d` | `53d927998a` (fork PR 7), 2026-09-28 | a new base fixes `MappedName::compare` and has V2 expectations in the ElementMap gtests |
| `fix/28-extrusion-top-face-name` | fix | ops#28 | - | `integration` `e1459baf2d` | `f34168b953` (fork PR 8), 2026-09-28 | the base's V2 fallback names partners of unmapped inputs |
| `fix/16-retag-decode-cache` | fix | ops#16 | - | `integration` `53d927998a` | `8a62d174c6` (fork PR 10), 2026-09-28 | a new base's `ElementMap::retagElementMap` leaves the decode cache alone and its V2 `setPyObject` tags Python features' new elements |
| `infra/ci-speed` | infra | ops#31 | - | `integration` `8a62d174c6` | `3dfeec5dc6` (fork PR 9), 2026-09-28 | never |
| `fix/17-map-history-algorithm` | fix | ops#17 | - | `fix/16-retag-decode-cache` `d5673ef901` (stacked on fork PR 10) | `ef27cddb23` (fork PR 11), 2026-09-28 | a new base's `Data::ElementMap` holds its history algorithm by value, not a pointer to a shape's field |
| `fix/24-compound-unmapped-children` | fix | ops#24 | - | `integration` `8a62d174c6` | `7c5527237e` (fork PR 12), 2026-09-28 | a new base's V2 `ElementMap::addChildElements` names the elements of children without an element map |
| `infra/ccache-windows-size` | infra | ops#37 | - | `integration` `ef27cddb23` | `17b75bac6a` (fork PR 15), 2026-09-28 | never |
| `fix/32-feature-result-tags` | fix | ops#32 | - | `integration` `ef27cddb23` | `d68d671704` (fork PR 14), 2026-09-28 | a new base's Part and PartDesign features build their results with `makeTopoShape` (own ID in V2, the document's algorithm), and map-less shapes and their sub-shapes carry the document's algorithm |
| `fix/34-retag-copy-on-write` | fix | ops#34 | - | `integration` `d68d671704` | `79900a5d13` (fork PR 13), 2026-09-29 | a new base's V2 `TopoShape::reTagElementMap` retags a copy of a shared element map |
| `fix/38-retag-later-names` | fix | ops#38 | - | `fix/34-retag-copy-on-write` `92d2bc402f` (stacked on fork PR 13) | `50e3c9974a` (fork PR 16), 2026-09-29 | a new base's V2 `ElementMap::retagElementMap` retags every name of an element, not only its first |
| `fix/35-body-maplless-tip` | fix | ops#35 | - | `fix/34-retag-copy-on-write` `92d2bc402f` (stacked on fork PR 13) | `578719b853` (fork PR 17), 2026-09-29 | a new base's `PropertyPartShape::setValue` names another object's map-less shape (V2) and V1's `reTagElementMap` copies before retagging |
| `fix/18-update-all-references` | fix | ops#18 | - | `fix/38-retag-later-names` `3bc926af25` (stacked on fork PR 16) | `0075d4a0db` (fork PR 18), 2026-09-29 | a new base's `PropertyLinkBase::updateAllElementReferences` runs (no inverted null check) |
| `fix/43-applyfillet-float-asserts` | fix | ops#43 | - | `integration` `0075d4a0db` | `63238ba44b` (fork PR 19), 2026-09-29 | a new base's `TestTopologicalNamingProblem` compares bounding boxes within tolerance |
| `fix/23-part-sketcher-gtests` | fix | ops#23 | - | `integration` `0075d4a0db` | `1027f33402` (fork PR 20), 2026-09-29 | a new base has V2 expectations in the Part and Sketcher naming gtests |
| `infra/ccache-macos-size` | infra | ops#48 | - | `integration` `1027f33402` | `6a7697fba9` (fork PR 22), 2026-09-29 | never |
| `fix/46-generated-group-type` | fix | ops#46 | - | `integration` `1027f33402` | `ac1596508c` (fork PR 23), 2026-09-29 | a new base gives each member of a V2 generated group its own type |
| `fix/47-bspline-face-names` | fix | ops#47 | - | `fix/46-generated-group-type` `1da0597359` (stacked on fork PR 23) | `012c1bec8e` (fork PR 24), 2026-09-29 | a new base's `makeElementBSplineFace` names its V2 face as generated from the input edges and passes `keepBezier` through when splitting a closed edge |
| `fix/40-xlink-shadows` | fix | ops#40 | - | `integration` `63238ba44b` | `530de69c35` (fork PR 21), 2026-09-29 | a new base's `PropertyXLink::restoreLink` and `detach` keep the saved shadows |
| `fix/19-name-dump` | fix | ops#19 | - | `integration` `012c1bec8e` | `cc4dae6627` (fork PR 25), 2026-09-29 | never (fork tests and the seed wrapper) |
| `fix/19-naming-order` | fix | ops#19 | - | `fix/19-name-dump` `a2e376f6f9` (stacked on fork PR 25) | `ea53409351` (fork PR 26), 2026-09-29 | a new base writes V2 names in a defined order and sorts their list fields |
| `infra/ccache-windows-2g` | infra | ops#51 | - | `integration` `ea53409351` | `168dddb8a9` (fork PR 27), 2026-09-30 | never |
| `fix/39-copied-input-tags` | fix | ops#39 | - | `integration` `ea53409351` | `c4be03798e` (fork PR 28), 2026-09-30 | a new base's PartDesign Boolean, Transformed and Pipe build V2 results with their own ID, and `Part::Mirroring` keeps the names of a placed source |
| `feat/scenarios` | feat | ops#5 | - | `integration` `168dddb8a9` | `11d4740c80` (fork PR 29), 2026-09-30 | never (fork tests); the `NamingMultiMatch` switch when the Phase 4 checkpoint decides the multi-match flags |
| `fix/5-score-lines` | fix | ops#5 | - | `integration` `11d4740c80` | `826ad36e22` (fork PR 30), 2026-09-30 | never (fork tests) |
| `fix/52-masker-tag-collision` | fix | ops#52 | - | `integration` `826ad36e22` | `0e0a3239c1` (fork PR 31), 2026-09-30 | never (fork tests) |
| `fix/21-faceless-vertices` | fix | ops#21 | - | `integration` `826ad36e22` | `003d9452cd` (fork PR 32), 2026-09-30 | a new base's V2 `makeShapeWithElementMap` names a vertex without history and without a named face from its edges |
| `feat/scenarios-2` | feat | ops#5 | - | `fix/52-masker-tag-collision` `c617fd1538` (stacked on fork PR 31) | `397c4dd172` (fork PR 33), 2026-09-30 | never (fork tests) |
| `fix/23-map-counts` | fix | ops#23 | - | `feat/scenarios-2` `27035b42d7` (merged as fork PR 33) | `341696754f` (fork PR 34), 2026-09-30 | a new base's pattern and naming tests check names without counting the map |
| `fix/41-maplless-retag` | fix | ops#41 | - | `integration` `397c4dd172` | `3cff80eb71` (fork PR 35), 2026-09-30 | a new base's V2 `TopoShape::reTagElementMap` names another object's shape without an element map |
| `fix/23-fillet-relink` | fix | ops#23 | - | `fix/23-map-counts` `c63d279c79` (stacked on fork PR 34) | `777be76005` (fork PR 36), 2026-09-30 | never (fork tests); its ops#7 list entries leave when Task 2 relinks to a map-less base |
| `infra/ccache-prune` | infra | ops#57, ops#58, ops#59 | - | `integration` `777be76005` | `b298ed7160` (fork PR 37), 2026-09-30 | never |
| `feat/scenarios-3` | feat | ops#5 | - | `integration` `777be76005` | `fff257dde8` (fork PR 38), 2026-09-30 | never (fork tests) |
| `feat/scenarios-4` | feat | ops#5 | - | `feat/scenarios-3` `469242d629` (stacked on fork PR 38) | `846adf50d0` (fork PR 40), 2026-09-30 | never (fork tests) |
| `fix/12-pd-fillet-tolerance` | fix | ops#12 | - | `integration` `777be76005` | `158154064a` (fork PR 39), 2026-09-30 | upstream stops limiting fillet and chamfer tolerances after `BRepAlgo::IsValid`, and fails a result the repair can't make valid |
| `fix/61-binder-facemaker` | fix | ops#61 | - | `integration` `846adf50d0` | `a36ea876c9` (fork PR 41), 2026-09-30 | a new base whose naming PR restores the `_Version >= 3` face-maker gate in `SubShapeBinder::update` |
| `fix/13-preview-null-crash` | fix | ops#13 | - | `integration` `158154064a` | `33f83dec42` (fork PR 42), 2026-09-30 | a new base whose `ViewProviderPreviewExtension` checks its nodes before `extensionAttach()` |
| `feat/scenarios-5` | feat | ops#5 | - | `integration` `158154064a` | `ac43f08826` (fork PR 43), 2026-09-30 | never (fork tests) |
| `carry/polyline-fillet` | carry | ops#10 | `upstream PR 32430`: `f705304460` (cherry-picked unchanged as `03629c6744`) | `integration` `a36ea876c9` | `6a6d9ed29b` (fork PR 44), 2026-09-30 | a new base contains `upstream PR 32430` |
| `carry/constraint-names` | carry | ops#11 | `upstream PR 32947`: `15ce0c8d3f` (main: `9f17ec6861`; cherry-picked unchanged as `6d1ce2205d`) | `integration` `33f83dec42` | `c81649b0bc` (fork PR 45), 2026-09-30 | a new base contains `upstream PR 32947` (main `9f17ec6861`) |
| `feat/scenarios-5b` | feat | ops#5 | - | `integration` `ac43f08826` | `322d30842f` (fork PR 46), 2026-09-30 | never (fork tests) |
| `fix/14-windows-test-path` | fix | ops#14 | - | `integration` `322d30842f` | `d067e0ed44` (fork PR 47), 2026-09-30 | a new base builds the Windows test PATH without a configure-time glob of `build/Mod/*` |
| `feat/naming-id` | feat | ops#6 | - | `integration` `322d30842f` | `2e1653d882` (fork PR 49), 2026-09-30 | never (fork feature) |
| `feat/solver-evidence` | feat | ops#7 | - | `integration` `2e1653d882` | `29ee051d75` (fork PR 50), 2026-10-01 | never (fork feature) |
| `fix/82-dressup-insert` | fix | ops#82 | - | `integration` `29ee051d75` | `e66195d824` (fork PR 55), 2026-10-01 | a new base's `DressUp::onChanged` moves `BaseFeature` only when `Base` is linked to another object |
| `feat/solver-headers` | feat | ops#7 | - | `feat/solver-evidence` `e681348502` (fork PR 50) | `da9a48830c` (fork PR 51), 2026-10-01 | never (fork feature) |
| `fix/83-windows-near-macro` | fix | ops#83 | - | `integration` `29ee051d75` | `fe2cabbdf1` (fork PR 52), 2026-10-01 | a new base has no lambda named `near` in these tests |
| `fix/84-dressup-panel-accept` | fix | ops#84 | - | `fix/82-dressup-insert` `6e3ad93d91` (stacked on fork PR 55) | `b3034b9aa5` (fork PR 56), 2026-10-01 | a new base's dress-up task panel keeps `Base`, its list and `BaseFeature` on the same shape after an insert |
| `fix/79-strict-vertex-match` | fix | ops#79, ops#20 | - | `integration` `29ee051d75` | `66a2d6ff47` (fork PR 53), 2026-10-01 | a new base's V2 `doNamesMatch` stops accepting a vertex on one shared ID when several candidates do, and warns on guessed references |
| `infra/identity` | infra | ops#15 | - | `fix/83-windows-near-macro` `caa75a92e2` (stacked on fork PR 52) | `79a0abfb78` (fork PR 48), 2026-10-01 | never (fork identity) |
| `fix/60-consumers-getfaces` | fix | ops#60, ops#65 | - | `integration` `66a2d6ff47` | `1de0634ad8` (fork PR 58), 2026-10-01 | a new base's `DressUp::getFaces` fails on a missing face and pairs each sub-name with its own shadow |
| `feat/solver-core` | feat | ops#7 | - | `feat/solver-headers` `96418bd25c` (fork PR 51) | `3249276a50` (fork PR 54), 2026-10-01 | never (fork feature) |
| `feat/solver-geometry` | feat | ops#7 | - | `feat/solver-core` `503a9b2ba2` (fork PR 54) | `15d80f6f76` (fork PR 57), 2026-10-01 | never (fork feature) |
| `feat/solver-consumers` | feat | ops#7, ops#66, ops#68 | - | `feat/solver-geometry` `f674615613` (fork PR 57) | `3d6266c1c8` (fork PR 59), 2026-10-01 | never (fork feature) |
| `feat/solver-relink` | feat | ops#7 | - | `feat/solver-consumers` `e140c865e1` (fork PR 59) | `0cb280a74d` (fork PR 60), 2026-10-01 | never (fork feature) |
| `fix/69-consumers-loud` | fix | ops#69, ops#70, ops#71 | - | `integration` `0cb280a74d` | `fa4ec55a11` (fork PR 61), 2026-10-01 | a new base's SubShapeBinder, `ProfileBased::getProfileShape`, Loft and Pipe fail on a missing sub-element and name it |
| `fix/72-sketch-external-loud` | fix | ops#72, ops#75 | - | `integration` `0cb280a74d` | `004b400470` (fork PR 62), 2026-10-01 | a new base's sketch fails on a missing external geometry reference and keeps the link, its frozen geometry and constraints (also on opening it) |
| `fix/55-duplicate-count` | fix | ops#55 | - | `integration` `004b400470` | `6b0289adb6` (fork PR 64), 2026-10-01 | tests: V2 duplicate counts and pattern instance names (gtests); two patterns of one original whose references move between them (scenarios, listed as known failures for Task 1) |
| `fix/86-sketcher-partdesign-guard` | fix | ops#86 | - | `integration` `004b400470` | `806324817d` (fork PR 65), 2026-10-01 | tests: the Sketcher tests' PartDesign guard (`BUILD_PART_DESIGN`), and V2/ops#72 expectations for the three of them that then failed |
| `feat/solver-splits` | feat | ops#7 | - | `integration` `0cb280a74d` | `3218449813` (fork PR 63), 2026-10-01 | never (fork feature) |
| `feat/solver-splits-arcs` | feat | ops#7 | - | `feat/solver-splits` `0ce71ded00` (fork PR 63) | `ae3c586008` (fork PR 66), 2026-10-01 | never (fork feature) |
| `fix/27-v2-element-history` | fix | ops#27 | - | `integration` `806324817d` | `5054da5c2b` (fork PR 67), 2026-10-01 | the base's `getElementHistory` reads V2 names' sections |
| `feat/solver-gate` | feat | ops#7, ops#87 | - | `feat/solver-splits-arcs` `0ce556ea66` (fork PR 66) | `2af4d842d2` (fork PR 68), 2026-10-01 | never (fork feature) |
| `fix/62-element-map-version` | fix | ops#62 | - | `integration` `2af4d842d2` | `4782d97247` (fork PR 69), 2026-10-01 | a new base's `Document::onChanged` refreshes the element map version when `HistoryAlgorithm` changes |
| `feat/naming-table` | feat | ops#6, ops#63 | - | `integration` `4782d97247` | `c3e4da5153` (fork PR 71), 2026-10-02 | never (fork feature) |
| `feat/naming-trf` | feat | ops#6, ops#55 | - | `integration` `2af4d842d2` | `f356d6f416` (fork PR 70), 2026-10-02 | never (fork feature) |
| `feat/naming-map` | feat | ops#6, ops#64 | - | `feat/naming-table` `6c2085c074` (fork PR 71) | `4207e545d0` (fork PR 72), 2026-10-02 | a new base's `MappedName::hash` hashes data followed by postfix (ops#64); otherwise never (fork feature) |
| `feat/solver-fingerprint-cache` | feat | ops#90 | - | `integration` `4207e545d0` | `5987bb8041` (fork PR 74), 2026-10-02 | never (fork feature) |
| `feat/naming-intern-switch` | feat | ops#6 | - | `integration` `4207e545d0` | `0bade44a24` (fork PR 73), 2026-10-02 | never (fork feature) |
| `feat/naming-intern-readers` | feat | ops#6 | - | `integration` `0bade44a24` | `8951693731` (fork PR 76), 2026-10-02 | never (fork feature) |
| `feat/naming-intern-save` | feat | ops#6 | - | `integration` `8951693731` (branched at `4401e35c01`, fork PR 76's head) | `1df3c779aa` (fork PR 77), 2026-10-02 | never (fork feature) |
| `feat/naming-trf-steps` | feat | ops#6 | - | `integration` `8951693731` | `fae92bde64` (fork PR 75), 2026-10-02 | never (fork feature) |
| `fix/92-scenario-lists` | fix | ops#92, ops#94, ops#89 | - | `feat/naming-trf-steps` `4cba1ebdea` (stacked on fork PR 75) | `37c04b26f1` (fork PR 78), 2026-10-02 | never (fork tests) |
| `fix/91-trf-followups` | fix | ops#91, ops#95 | - | `integration` `37c04b26f1` | `c0d01ea729` (fork PR 79), 2026-10-02 | never (fork naming) |
| `fix/96-interning-review` | fix | ops#96, ops#97 | - | `integration` `37c04b26f1` | `527461eabb` (fork PR 81), 2026-10-02 | never (fork naming) |
| `fix/98-macos-about` | fix | ops#98 | - | `integration` `37c04b26f1` | `4cb1cf4671` (fork PR 83), 2026-10-02 | never (fork identity) |
| `infra/85-release-redraft` | infra | ops#85 | - | `integration` `37c04b26f1` | `0e56d912a2` (fork PR 82), 2026-10-02 | never |
| `feat/naming-intern-load` | feat | ops#6 | - | `integration` `1df3c779aa` | `488aab941e` (fork PR 80), 2026-10-02 | never (fork feature) |
| `fix/25-fallback-second-pass` | fix | ops#25 | - | `integration` `0e56d912a2` | `73031cb7fd` (fork PR 86), 2026-10-02 | a new base's V2 fallback names a face whose edges it names in the same pass |
| `fix/97-interning-load-notes` | fix | ops#97 | - | `integration` `488aab941e` | `c5b3dae032` (fork PR 85), 2026-10-02 | never (fork naming) |
| `fix/45-49-naming-bundle-b` | fix | ops#45, ops#49 | - | `integration` `73031cb7fd` | `2d10bfb7bc` (fork PR 87), 2026-10-02 | a new base names offsets independently of OCCT's face order and checks compound child ranges |
| `fix/26-33-maps-upstream-features` | fix | ops#26, ops#29, ops#33 | - | `integration` `0e56d912a2` | `27b82b9bbc` (fork PR 84), 2026-10-02 | a new base builds Helix, ShapeBinder and Part::Face with element maps |
| `feat/7-solver-default` | feat | ops#7 | - | `integration` `27b82b9bbc` | `26e3ca1638` (fork PR 88), 2026-10-03 | never (fork feature) |
| `fix/73-77-74-feature-bundle` | fix | ops#73, ops#77, ops#74 | - | `integration` `26e3ca1638` | `8686684521` (fork PR 89), 2026-10-03 | a two-sided up-to side that lands behind its face errors; the dead BaseFeature reorder removed; Part::Fillet/Chamfer erase UB removed |
| `feat/101-v2i-insert-speed` | feat | ops#101, ops#6 | - | `integration` `26e3ca1638` | `44592fd8cf` (fork PR 90), 2026-10-03 | never (fork naming) |
| `fix/42-53-variant-links` | fix | ops#42, ops#53 | - | `integration` `26e3ca1638` | `583b7a429b` (fork PR 91), 2026-10-03 | references through a Link follow its new target (joints on variant or retargeted links reopen); a variant link's sync recomputes its new copies |
| `fix/67-80-gui-minors` | fix | ops#67, ops#80 | - | `integration` `583b7a429b` | `f4bdbfaa11` (fork PR 92), 2026-10-03 | the base's Mass Properties panel removes a row whose subname contains a vertical bar (keep `TestMeasureGui`); its `TestConstraintPreselectionGui` counts axis hits |
| `fix/108-bbox-triangulation` | fix | ops#108 | - | `integration` `583b7a429b` | `a4068e7b60` (fork PR 93), 2026-10-03 | never (fork test harness) |
| `fix/44-v1-sketch-postfix` | fix | ops#44 | - | `integration` `a4068e7b60` | `6034a05826` (fork PR 94), 2026-10-03 | a new base builds V1 sketch edges, points and `makeElementWires`' wires without the document's hasher (upstream's `g1;SKT` names) |
| `fix/101-v2-open-walk` | fix | ops#101 | - | `integration` `a4068e7b60` | `6c82663a0f` (fork PR 95), 2026-10-03 | never (fork naming) |
| `fix/93-pattern-spacings2` | fix | ops#93 | - | `integration` `6c82663a0f` | `f152316458` (fork PR 96), 2026-10-03 | upstream's `LinearPatternExtension` gives `Spacings2` a default without the `0.0` entry |
| `fix/106-variant-topology` | fix | ops#106 | - | `integration` `6c82663a0f` | `3757a5ec6a` (fork PR 97), 2026-10-03 | never (fork code: the ops#42 retarget is the fork's) |
| `fix/88-solver-multimatch-reopen` | fix | ops#88 | - | `integration` `3757a5ec6a` | `5d00624adf` (fork PR 98), 2026-10-03 | never (fork test harness) |
| `feat/105-tier0-geometry-check` | feat | ops#105 | - | `integration` `5d00624adf` | `c518c48fc4` (fork PR 100), 2026-10-04 | never (fork naming: the reference solver is the fork's) |
| `feat/naming-index-format` | feat | ops#6 | - | `integration` `5d00624adf` | `cafab56b0c` (fork PR 99), 2026-10-04 | never (fork feature) |
| `fix/73-two-sided-inside-error` | fix | ops#73 | - | `integration` `c518c48fc4` | `c07df17bd7` (fork PR 101), 2026-10-04 | a two-sided up-to side whose face lies inside the other side errors on the one-prism path too |
| `fix/109-guard-check-saved` | fix | ops#109 | - | `integration` `cafab56b0c` | `70ab701491` (fork PR 103), 2026-10-04 | never (fork code: the ops#42 retarget and ops#106's guard are the fork's) |
| `fix/6-t2-review-followups` | fix | ops#6 | - | `integration` `cafab56b0c` | `31a5177dae` (fork PR 102), 2026-10-04 | never (fork feature) |
| `feat/6-q6-intern-default` | feat | ops#6 | - | `integration` `31a5177dae` | `475faba478` (fork PR 105), 2026-10-04 | never (fork feature) |
| `fix/56-cross-doc-marker` | fix | ops#56 | - | `integration` `475faba478` | `fd44457837` (fork PR 104), 2026-10-04 | never (fork naming code) |
| `fix/112-binder-support-index` | fix | ops#112 | - | `integration` `fd44457837` | `46b23b4235` (fork PR 106), 2026-10-04 | never (fork naming code) |
| `fix/113-114-gui-tests` | fix | ops#113, ops#114 | - | `integration` `46b23b4235` | `eb0131f1fa` (fork PR 107), 2026-10-04 | never (fork tests) |
| `fix/103-naming-revision-gate` | fix | ops#103 | - | `integration` `eb0131f1fa` | `4c8a6d7101` (fork PR 108), 2026-10-04 | never (fork naming code) |
| `fix/116-consumer-pass` | fix | ops#116 | - | `integration` `4c8a6d7101` | `45e27a79cc` (fork PR 109), 2026-10-05 | never (fork naming code) |
| `fix/97-save-side-limits` | fix | ops#97 | - | `integration` `45e27a79cc` | `1807cbb5ff` (fork PR 111), 2026-10-05 | never (fork naming code) |
| `fix/119-link-unregister` | fix | ops#119, ops#120 | - | `integration` `1807cbb5ff` | `e2372ffd85` (fork PR 110), 2026-10-05 | never (fork naming code) |
| `fix/123-missing-sub-reverse` | fix | ops#123 | - | `integration` `1807cbb5ff` | `ee0c358393` (fork PR 112), 2026-10-05 | never (fork naming code) |
| `fix/125-profile-link-dialog` | fix | ops#125 | - | `integration` `ee0c358393` | `b8175da50d` (fork PR 113), 2026-10-05 | when upstream's link dialog keeps stale sub-elements apart from new picks |
| `feat/127-failure-passthrough` | feat | ops#126, ops#127 | - | `integration` `b8175da50d` | `5b1e893ccd` (fork PR 114), 2026-10-05 | never (fork feature) |
| `feat/127-solver-warnings` | feat | ops#127, ops#107 | - | `integration` `5b1e893ccd` | `97d8ac7f33` (fork PR 115), 2026-10-06 | never (fork naming: the reference solver is the fork's) |
| `feat/127-body-reorder` | feat | ops#127, ops#94 | - | `integration` `97d8ac7f33` | `4c9c124aeb` (fork PR 116), 2026-10-06 | never (fork feature) |
| `feat/127-solver-guesses` | feat | ops#127, ops#107 | - | `integration` | `161447e4a0` (fork PR 117), 2026-10-06 | never (fork feature) |
| `feat/127-picker` | feat | ops#127, ops#125 | - | `feat/127-solver-guesses` `438e976e35` | `2eb8b6ec7a` (fork PR 118), 2026-10-06 | never (fork feature) |
| `fix/130-picker-followups` | fix | ops#130, ops#127 | - | `integration` `2eb8b6ec7a` | `1a1f9d51a9` (fork PR 120), 2026-10-06 | never (fork feature) |
| `feat/127-tree-bar` | feat | ops#127 | - | `integration` `4c9c124aeb` | `1cad8bead0` (fork PR 119), 2026-10-06 | never (fork feature) |
| `feat/127-edit-rollback` | feat | ops#127 | - | `integration` `1cad8bead0` | `b838560813` (fork PR 121), 2026-10-06 | never (fork feature) |
| `fix/139-edit-lock-commands` | fix | ops#139 | - | `feat/127-edit-rollback` `f9f5468453` (stacked on fork PR 121) | `e5d256f9ff` (fork PR 123), 2026-10-06 | never (fork feature) |
| `fix/135-mixed-drag` | fix | ops#135 | - | `fix/139-edit-lock-commands` `ee97064747` (stacked on fork PR 123) | `e7caa6e13c` (fork PR 124), 2026-10-06 | never (fork feature) |
| `fix/128-stale-subelement` | fix | ops#128 | - | `integration` `e7caa6e13c` | `c0892b56a8` (fork PR 125), 2026-10-06 | upstream's `SketchObject::checkSubName` (or `IndexedName::set`) rejects a name whose type isn't the whole text before its index |
| `fix/154-alias-recompute` | fix | ops#154 | - | `integration` `c0892b56a8` | `a419d6b97e` (fork PR 127), 2026-10-06 | upstream's fine-grained recompute follows a Spreadsheet alias edge (`Document::recompute` matching the property an edge's name resolves to, and alias edges kept by name); upstream main `93f831f895` has the bug |
| `fix/155-panel-field-refresh` | fix | ops#155 | - | `fix/154-alias-recompute` `d047f6c90e` (stacked on fork PR 127) | `3bebd8f1a4` (fork PR 128), 2026-10-06 | upstream's `ExpressionSpinBox` (or `ExpressionBinding`) refreshes a bound field when its property changes; upstream main `93f831f895` has the bug |
| `feat/127-guess-policy` | feat | ops#127, ops#133, ops#107 | - | `integration` `2eb8b6ec7a` | `872ffe8fc1` (fork PR 122), 2026-10-06 | never (fork feature) |
| `feat/131-park-projections` | feat | ops#131 | - | `feat/127-guess-policy` `5dde1ed1e0` (stacked on fork PR 122) | `e1823b66e8` (fork PR 126), 2026-10-06 | never (fork feature) |
| `feat/131-parked-marking` | feat | ops#131 | - | `feat/131-park-projections` `464c20fa17` (stacked on fork PR 126) | `8361a07aaf` (fork PR 133), 2026-10-06 | never (fork feature) |
| `fix/143-dressup-delete-key` | fix | ops#143 | - | `integration` `872ffe8fc1` | `1304cce8d0` (fork PR 129), 2026-10-06 | upstream's Std_Delete keeps the object in edit and the groups holding it |
| `fix/160-delete-guard-followups` | fix | ops#160 | - | `fix/143-dressup-delete-key` `262a5d8e9b` (stacked on fork PR 129) | `9759c05714` (fork PR 131), 2026-10-06 | upstream's Std_Delete deletes the rest of a mixed in-edit selection and keeps the object an edit was entered through |
| `carry/144-upstream-gui-fixes` | carry | ops#144 | `upstream PR 32611`: `69b04222cc` (main `6c90c20d38`; cherry-picked unchanged as `0b85071ed6`; its `[[nodiscard]]` commit `2cc82e4449` left out), `upstream PR 32478`: main `07b2d9973d` (as `6c5db7d14d`), `upstream PR 32813`: main `d36eff15a0` (as `7134d0d3be`); fork-only `47abc0c028`, `2d12a4fac7` | `integration` `872ffe8fc1` | `5cf6c77dc9` (fork PR 130), 2026-10-06 | a new base contains main `6c90c20d38`, `07b2d9973d` and `d36eff15a0` |
| `fix/159-expression-field-followups` | fix | ops#159, ops#157, ops#156 | - | `integration` `872ffe8fc1` | `076ad63187` (fork PR 132), 2026-10-06 | upstream's quantity fields show a unitless expression result in their unit and Std_Edit opens an edit transaction; the ops#155 refresh's own follow-ups leave with ops#155 |
| `fix/164-delete-guard-second-view` | fix | ops#164 | - | `integration` `9759c05714` | `d902dc50ae` (fork PR 134), 2026-10-06 | upstream's Std_Delete finds an edit shown in another view and deletes the rest of a mixed in-edit selection |
| `fix/161-broken-external-flag-nits` | fix | ops#161 | - | `integration` `5cf6c77dc9` | `0883f369ce` (fork PR 137), 2026-10-06 | the sketch's broken-link tooltip: one walk of the links per hover, and the elements named as old names |
| `fix/158-parked-target-id` | fix | ops#158 | - | `integration` `8361a07aaf` | `640c4fba6b` (fork PR 135), 2026-10-07 | never (fork feature) |
| `fix/166-parked-marking-nits` | fix | ops#166 | - | `integration` `0883f369ce` | `699c57a8cc` (fork PR 136), 2026-10-07 | never (fork feature) |
| `fix/165-rt-target-id` | fix | ops#165 | - | fork PR 135 `5c70af9d49` | `5071d55b23` (fork PR 138), 2026-10-07 | never (fork feature) |
| `feat/145-dimension-in-place` | feat | ops#145 | - | `integration` `640c4fba6b` | `4bcf3a3e1d` (fork PR 139), 2026-10-07 | never (fork feature). Changes upstream behaviour: opening a sketch no longer turns or fits the view by default (`OrientViewOnEdit`), a new dimension's value is typed at its label and Esc keeps the measured value (`DimensionValueInPlace`), the Dimension tool asks in placement order. Outside Sketcher: `Part/Gui/ViewProviderGridExtension.cpp` (grid guards). Upstream edits to `EditDatumDialog::exec` and `ViewProviderSketch::setEditViewer` will conflict |
| `feat/150-w1-reference-field` | feat | ops#150 | - | `integration` `640c4fba6b` | `ab57bc30de` (fork PR 140), 2026-10-07 | never (fork feature) |
| `fix/167-tier1-same-maker` | fix | ops#167 | - | `integration` `d902dc50ae` | `24a1199c52` (fork PR 141), 2026-10-07 | never (fork feature) |
| `feat/150-w2-single-entry-fields` | feat | ops#150 | - | `feat/150-w1-reference-field` `d0f23f9c6a` (stacked on fork PR 140) | `8020ec49c8` (fork PR 142), 2026-10-07 | never (fork feature) |
| `fix/168-own-twin-lift` | fix | ops#168 | - | `fix/167-tier1-same-maker` `50025eb6e9` (fork PR 141) | `3a47b52e13` (fork PR 143), 2026-10-07 | never (fork feature) |
| `feat/150-w3-profile-regions` | feat | ops#150 | - | `feat/150-w2-single-entry-fields` `10e7208c6e` (stacked on fork PR 142) | `99f0d46e4a` (fork PR 144), 2026-10-07 | never (fork feature) |
| `feat/152-hashname` | feat | ops#152 | - | `integration` `4bcf3a3e1d` | `1f6ccc6636` (fork PR 146), 2026-10-07 | never (fork feature). Upstream edits to `ExpressionParser::parse` (`src/App/Expression.cpp`) or to `AppSpreadsheet.cpp`'s init will conflict |
| `feat/152-display-app` | feat | ops#152 | - | `feat/152-hashname` `8977dcfb18` (fork PR 146) | `414b85b5c4` (fork PR 147), 2026-10-07 | never (fork feature). Upstream edits to `VariableExpression::_toString` (`src/App/Expression.cpp`) will conflict |
| `carry/152-fuzzy-autocomplete` | carry | ops#152 | `upstream PR 30531`: main `2b815ef77d` (cherry-picked unchanged as `10710a6ebc`) | `integration` `4bcf3a3e1d` | `0620397821` (fork PR 145), 2026-10-07 | a new base contains main `2b815ef77d` |
| `fix/170-pipe-hole-helix-panels` | fix | ops#170 | - | `integration` `ab57bc30de` | `dbd0b40f6f` (fork PR 151), 2026-10-07 | upstream fixes all seven (W6-W9 keep the behaviour, ops#150) |
| `fix/152-uses-undo` | fix | ops#152, ops#177, ops#179 | - | `integration` (after fork PRs 146, 147) | `437e9ba684` (fork PR 148), 2026-10-07 | when upstream fixes `PropertySheet::renameObjectIdentifiers` for undo copies and the `_ExprContainers` iteration in `PropertyExpressionEngine.cpp` (drop those parts); the uses helper stays (fork feature) |
| `feat/150-w4-pattern-originals` | feat | ops#150 | - | `integration` `dbd0b40f6f` | `d68294375b` (fork PR 154), 2026-10-07 | never (fork feature) |
| `fix/163-undo-dynamic-props` | fix | ops#163 | upstream issue 32285 (upstream commit f4665aa7b5) | `integration` `ab57bc30de` | `92fbbe9288` (fork PR 150), 2026-10-07 | a new base fixes upstream issue 32285 |
| `feat/152-completion` | feat | ops#152 | - | `integration` (after fork PRs 145, 146) | `74cabd709a` (fork PR 152), 2026-10-07 | never (fork feature); refit when upstream changes `ExpressionCompleter`'s fuzzy model |
| `fix/173-multi-circle-tier1` | fix | ops#173, ops#174 | - | `integration` (`fix/168-own-twin-lift` `f911f50fc3`) | `e31de021cc` (fork PR 149), 2026-10-07 | never (fork feature) |
| `feat/152-panel` | feat | ops#152 | - | `fix/152-uses-undo` `07b3b5894e` (stacked on fork PR 148) | `7b0de5eea3` (fork PR 155), 2026-10-07 | never (fork feature); refit when upstream changes `DockWindowManager`, `MainWindow::setupDockWindows`, `StdWorkbench::setupDockWindows` or `DlgAddProperty` |
| `feat/152-display-gui` | feat | ops#152 | - | `integration` `dbd0b40f6f` | `d4965681c6` (fork PR 153), 2026-10-07 | never (fork feature); refit when upstream changes the display sites (`PropertyItem.cpp`, `SheetModel.cpp`, `SheetTableView.cpp`, `InputField.cpp`, `ViewProviderSketch.cpp`; section 8.3) |
| `feat/150-w5-opacity` | feat | ops#150, ops#186 | - | `integration` `d68294375b` | `50485c0283` (fork PR 156), 2026-10-07 | never (fork feature) |
| `fix/185-variables-followups` | fix | ops#185, ops#188 | - | `integration` `d4965681c6` | `df1c89c675` (fork PR 158), 2026-10-07 | never (fork feature); goes with `feat/152-display-gui` and `feat/152-panel` |
| `fix/168-fix-keeps-names` | fix | ops#168 | - | `integration` `dbd0b40f6f` | `c10f794a1c` (fork PR 157), 2026-10-07 | never (fork feature) |
| `feat/150-w6-revolution-helix` | feat | ops#150 | - | `integration` `50485c0283` | `5540399399` (fork PR 159), 2026-10-07 | never (fork feature) |
| `fix/183-t1prime-followups` | fix | ops#183 | - | `integration` (`fix/173-multi-circle-tier1` `2c829d6ff0`) | `ec7262a329` (fork PR 161), 2026-10-07 | never (fork feature) |
| `fix/169-known-failure-lists` | fix | ops#169 | - | `integration` `df1c89c675` | `0d70bced95` (fork PR 162), 2026-10-07 | never (fork feature) |
| `feat/150-w7-loft-pipe-sections` | feat | ops#150 | - | `feat/150-w6-revolution-helix` `d5423e62b9` (stacked on fork PR 159) | `a949fff4df` (fork PR 163), 2026-10-07 | never (fork feature) |
| `fix/190-fixkeepingnames-followups` | fix | ops#190, ops#195 | - | `integration` `0d70bced95` | `57bb8bfe3c` (fork PR 164), 2026-10-07 | never (fork feature) |
| `fix/148-stale-previews` | fix | ops#148 | upstream issues 32414, 24326 | `integration` `ec7262a329` | `7e373c0303` (fork PR 165), 2026-10-07 | a new base fixes upstream issues 32414 and 24326 |
| `fix/146-esc-and-selection-filters` | fix | ops#146, ops#147 | upstream issues 23518, 30992, 28305, 26645 | `integration` `50485c0283` | `9dd9ca6159` (fork PR 160), 2026-10-07 | a new base fixes upstream issues 23518, 30992, 28305 and 26645, and the fork-only choices go with it or are dropped: Clarify Selection on `` ` ``, the filter off in sketch edit and only on element picks, its status-bar button, "No Selection Filters" never clearing a task's gate |
| `feat/150-w8-pipe-paths` | feat | ops#150 | - | `feat/150-w7-loft-pipe-sections` `d3a273613c` (stacked on fork PR 163) | `9c31a0250c` (fork PR 166), 2026-10-07 | never (fork feature) |
| `fix/196-197-followups` | fix | ops#196, ops#197 | - | `integration` `9dd9ca6159` | `bc94aa3404` (fork PR 167), 2026-10-07 | when upstream takes the ops#148 and ops#146 fixes (drop with them) |
| `feat/153-quick-measure` | feat | ops#153 | - | `integration` `9dd9ca6159` | `8e39a53440` (fork PR 168), 2026-10-07 | never (fork feature); refit when upstream changes `QuickMeasure::printResult` or `Measure::Measurement` |
| `feat/150-w9-hole-fields` | feat | ops#150 | - | `feat/150-w8-pipe-paths` `23a6d79be7` (stacked on fork PR 166) | `d162236575` (fork PR 169), 2026-10-07 | never (fork feature) |
| `fix/149-tree-edit-highlight` | fix | ops#149 | upstream issues 20599, 30499 | `integration` `9dd9ca6159` | `5e76a4a186` (fork PR 171), 2026-10-07 | a new base styles the item in edit beyond its background |
| `fix/150-w2-w3-tests` | fix | ops#150 | - | `feat/150-w9-hole-fields` `b66289dc18` (stacked on fork PR 169) | `5da114a060` (fork PR 172), 2026-10-07 | never (fork feature) |
| `fix/198-lcs-plane-placement` | fix | ops#198 | - | `fix/150-w2-w3-tests` `77cae0dfe6` (stacked on fork PR 172) | `84aefc7dba` (fork PR 175), 2026-10-07 | when upstream places a coordinate system's plane in it (`makePlnFromPlane`, `getLCS`) |
| `fix/200-datum-placement` | fix | ops#200 | - | `fix/198-lcs-plane-placement` `e9c7eebc28` (stacked on fork PR 175) | `71897501bf` (fork PR 177), 2026-10-07 | when upstream places a coordinate system's datum elements in it (Attacher, ShapeBinder) |
| `feat/194-keymap-a` | feat | ops#194 | - | `integration` `9dd9ca6159` (fork PR 160's head `531d325e43`) | `d9f9627dd4` (fork PR 170), 2026-10-07 | never (fork feature); refit when upstream changes `ShortcutManager`, `CommandManager::addCommand`, `Command::initAction` or the mapped commands' names |
| `fix/199-sketcher-autoconstraints` | fix | ops#199, ops#172, ops#175 | upstream issues 21334, 30707 | `integration` `5e76a4a186` | `4c741b93b4` (fork PR 176), 2026-10-07 | a new base's `filterRedundantAutoConstraints` keeps the auto constraints that add no redundancy, and `EditDatumDialog::accepted` re-reads the constraint |
| `fix/203-inplace-formula` | fix | ops#203 | none (fork code, ops#145) | `fix/199-sketcher-autoconstraints` `87b6c11675` (stacked on fork PR 176) | `392692de73` (fork PR 179), 2026-10-08 | never (fork code): the in-place field's `=` runs the formula editor and opens the field again |
| `fix/151-error-text` | fix | ops#151 | upstream issues 24567, 21334, 30707 | `integration` `9c31a0250c` | `e66ef51e79` (fork PR 173), 2026-10-08 | never (fork feature); the message changes go when a new base rewords them |
| `feat/149-next-problem` | feat | ops#149 | - | `fix/149-tree-edit-highlight` `db45d6e97c` (stacked on fork PR 171) | `b4a8adad3f` (fork PR 174), 2026-10-08 | never (fork feature) |
| `fix/208-hidden-ancestors` | fix | ops#208 | - | `feat/149-next-problem` `f2e204cb53` (stacked on fork PR 174) | `d99b067e11` (fork PR 180), 2026-10-08 | never (fork fix) |
| `fix/202-banner-followups` | fix | ops#202 | - | `fix/151-error-text` `a5c3ecd5d1` (stacked on fork PR 173) | `e0a7d17b4f` (fork PR 182), 2026-10-08 | never (fork fix) |
| `fix/206-lcs-dependents` | fix | ops#206, ops#207 | - | `integration` `4c741b93b4` | `621669a6ab` (fork PR 181), 2026-10-08 | when upstream recomputes a coordinate system's bare-linked dependants on its move and places its elements in paths through it |
| `fix/209-multirow-problems` | fix | ops#209 | - | `fix/208-hidden-ancestors` `9269739a90` (stacked on fork PR 180) | `5f617f718e` (fork PR 183), 2026-10-08 | never (fork fix) |
| `fix/211-inplace-formula-followups` | fix | ops#211 | none (fork code, ops#145) | `integration` `392692de73` | `06ab4c32e5` (fork PR 186), 2026-10-08 | never (fork code) |
| `feat/194-keymap-d` | feat | ops#194 | - | fork PR 170's head `f5186e0a21` (stacked) | `45ca797def` (fork PR 178), 2026-10-08 | never (fork feature); refit when upstream changes the sketch handlers' key handling (`registerPressedKey`), the tool widgets' labels or the mapped commands' names |
| `fix/184-originals-3d-pick` | fix | ops#184 | - | `integration` `b4a8adad3f` | `e8ad709d94` (fork PR 187), 2026-10-08 | never (fork feature: the Originals field is the fork's) |
| `feat/194-keymap-b` | feat | ops#194 | - | fork PR 178's head `0a839ecc4b` (stacked) | `2d2c878f05` (fork PR 185), 2026-10-08 | never (fork feature); refit when upstream adds commands with these names or keys, or changes the mapped commands' names |
| `feat/194-keymap-c` | feat | ops#194 | - | fork PR 185's head (stacked) | `dd587e77db` (fork PR 189), 2026-10-08 | never (fork feature); refit when upstream changes `Std_ClarifySelection`'s picking or adds a command on the backtick |
| `fix/182-187-189-pattern-minors` | fix | ops#182, ops#187, ops#189, ops#212 | - | `integration` `06ab4c32e5` | `57d4f3dd20` (fork PR 184), 2026-10-08 | when upstream keeps the shown feature by a weak pointer and computes an empty pattern in its edit (ops#182 is fork code: the roll-back bar) |
| `fix/205-datum-type-change` | fix | ops#205 | - | `integration` `45ca797def` | `b8c02a82e5` (fork PR 190), 2026-10-08 | a new base's `EditDatumDialog::accepted` changes the Radius/Diameter type through the property |
| `fix/162-reference-test-gaps` | fix | ops#162 | none (fork code, ops#150) | `integration` `45ca797def` | `35bfb296f7` (fork PR 191), 2026-10-08 | never (fork code) |
| `fix/216-unseen-key-release` | fix | ops#216 | - | `integration` `e8ad709d94` | `918b8fbf22` (fork PR 192), 2026-10-08 | never (fork fix) |
| `fix/215-reference-test-flakes` | fix | ops#215 | none (fork code, ops#150) | `integration` `e8ad709d94` | `a2e660570b` (fork PR 194), 2026-10-08 | never (fork code) |
| `fix/213-next-problem-start` | fix | ops#213 | - | `integration` `45ca797def` | `f66704e59b` (fork PR 188), 2026-10-08 | never (fork fix) |
| `fix/218-edit-end-shown-feature` | fix | ops#218 | - | `fix/182-187-189-pattern-minors` `588f42cef2` (stacked on fork PR 184) | `715d1d5e96` (fork PR 193), 2026-10-08 | never (fork fix) |
| `fix/217-select-other-polish` | fix | ops#217 | - | `fix/216-unseen-key-release` `5d86d00f6e` + `integration` `dd587e77db` (stacked on fork PR 192) | `498ff50527` (fork PR 197), 2026-10-08 | never (fork code) |
| `feat/194-keymap-b2` | feat | ops#194 | - | `integration` `dd587e77db` | `101952b663` (fork PR 195), 2026-10-08 | never (fork feature); refit when upstream changes `View3DInventorViewer::processSoEvent` or the arrow handling in `SoQTQuarterAdaptor` |
| `fix/214-originals-pick-history` | fix | ops#214 | - | `integration` `a2e660570b` | `0ad9fc0b74` (fork PR 196), 2026-10-08 | never (fork feature: the Originals field is the fork's) |
| `fix/193-revolution-update-view-off` | fix | ops#193 | - | `integration` `f66704e59b` | `d5e044c6a4` (fork PR 199), 2026-10-08 | when upstream's `updateUI` no longer returns on `blockUpdate` (the early return is upstream's, in `base`) |
| `fix/221-axis-combo-test-isolation` | fix | ops#221 | none (fork tests) | `integration` `d5e044c6a4` | `6aac1f53ee` (fork PR 200), 2026-10-08 | never (fork tests) |
| `fix/220-esc-autorepeat` | fix | ops#220 | - | `integration` `d5e044c6a4` | `2794a38da5` (fork PR 201), 2026-10-08 | never (fork fix) |
| `fix/204-autoconstraint-followups` | fix | ops#204 | - | `integration` `d5e044c6a4` | `819fdb26db` (fork PR 203), 2026-10-08 | when upstream's auto-constraint filter keeps the automatic constraints that bring no new redundancy |
| `feat/194-keymap-e` | feat | ops#194 | - | fork PR 197's head `df78c6e22b` (stacked) | `53033e161c` (fork PR 198), 2026-10-08 | never (fork feature); refit when upstream changes the sketch's edit-mode preselection (`EditModeCoinManager::detectPreselection`, `ViewProviderSketch::detectAndShowPreselection`) or `Std_ClarifySelection`'s picking |
| `fix/222-esc-record-followups` | fix | ops#222 | - | `fix/220-esc-autorepeat` `55d57d873e` + `integration` `d5e044c6a4` (stacked on fork PR 201) | `b3ae78d04e` (fork PR 205), 2026-10-08 | never (fork fix) |
| `fix/180-pipe-panel-followups` | fix | ops#180 | - | `integration` `d5e044c6a4` | `ea0d025ff5` (fork PR 204), 2026-10-08 | never (fork fix) |
| `fix/223-autoconstraint-review-followups` | fix | ops#223 | - | `integration` `819fdb26db` | `fb2a4a9229` (fork PR 206), 2026-10-08 | when upstream's auto-constraint filter keeps the automatic constraints that bring no new redundancy |
| `fix/219-originals-pick-geometry` | fix | ops#219 | none (fork code, ops#150) | `integration` `d5e044c6a4` | `144785fdd0` (fork PR 202), 2026-10-08 | never (fork code) |
| `fix/192-variables-text-hint` | fix | ops#192 | - | `integration` `fb2a4a9229` | `59652b168e` (fork PR 207), 2026-10-08 | never (fork feature: the Variables panel) |
| `fix/210-lcs-element-global-placement` | fix | ops#210 | - | `integration` `ea0d025ff5` | `3e711888ba` (fork PR 208), 2026-10-08 | when upstream's `getGlobalPlacement` places a coordinate system's elements in it |
| `fix/227-fem-axis-direction` | fix | ops#227 | - | `fix/210-lcs-element-global-placement` `dbfbb898d1` (stacked on fork PR 208) | `c5fd5fbf35` (fork PR 209), 2026-10-08 | when upstream's FEM `Constraint::getDirection` takes an App::Line's direction along its base direction |
| `fix/178-181-rename-move-transactions` | fix | ops#178, ops#181 | - | `integration` `fb2a4a9229` | `800c03ab49` (fork PR 210), 2026-10-08 | Rename part: when upstream's `PropertyEditor` Rename joins a booked transaction and guards its commit; `openPendingTransaction`: never (fork code, fork PR 148) |
| `fix/229-rename-value-rollback` | fix | ops#229 | - | `fix/178-181-rename-move-transactions` `5d982c82f5` (fork PR 210) | `79b75b8f45` (fork PR 212), 2026-10-08 | when upstream's `TransactionObject` keeps a rename and a value change of one property apart (one entry per property ID) |
| `fix/225-pipe-copy-followups` | fix | ops#225 | - | `integration` `144785fdd0` | `307ab9804d` (fork PR 211), 2026-10-08 | never (fork fix) |
| `fix/191-revolution-upto-face-first-solid` | fix | ops#191 | - | `integration` `307ab9804d` | `5b08371dd1` (fork PR 217), 2026-10-08 | when upstream's `Revolved::tryToRevolveToFace` revolves up to a face without a base solid |
| `fix/233-makecopy-external-constraints` | fix | ops#233 | - | `integration` `800c03ab49` | `5169738cd5` (fork PR 215), 2026-10-08 | never (fork fix) |
| `fix/140-sketcher-external-types` | fix | ops#140 | - | `integration` `800c03ab49` | `363bb33ea0` (fork PR 214), 2026-10-08 | when upstream keeps `ExternalTypes` parallel to `ExternalGeometry` and `breakLink` keeps shadows |
| `fix/237-pr214-followups` | fix | ops#237 | - | `fix/140-sketcher-external-types` `1218ee0079` | `1d0e0a37c1` (fork PR 218), 2026-10-08 | with `fix/140-sketcher-external-types` |
| `fix/231-property-editor-transactions` | fix | ops#231 | - | `integration` `800c03ab49` | `db8ad21ceb` (fork PR 213), 2026-10-08 | when upstream's `PropertyEditor` Add/Delete/Move Property and `DlgAddProperty` join a booked transaction and close only their own; `DocumentObject::renameDynamicProperty` completes a rename a handler threw after |
| `fix/235-transaction-rename-order` | fix | ops#235 | - | `integration` `79b75b8f45` (stacked on fork PR 213) | `ecb2ada10a` (fork PR 216), 2026-10-08 | when upstream's `TransactionObject::applyChn` applies entries in a defined order with per-entry error handling |
| `fix/239-revolution-first-solid-followups` | fix | ops#239 | - | `integration` `5169738cd5` | `6089fc009f` (fork PR 220), 2026-10-08 | with the ops#191 row: when upstream's `Revolved::tryToRevolveToFace` revolves up to a face without a base solid |
| `fix/242-revolution-small-base-trim` | fix | ops#242 | - | `fix/239-revolution-first-solid-followups` `f52c8a07bb` (fork PR 220) | `278b805640` (fork PR 221), 2026-10-08 | when upstream's `Revolved::tryToRevolveToFace` gives BRepFeat a base large enough for its up-to face trim |
| `fix/234-pipe-copy-step-followups` | fix | ops#234 | - | `fix/225-pipe-copy-followups` `97d11994a2` | `5206f693a5` (fork PR 219), 2026-10-08 | never (fork fix) |
| `fix/238-transaction-move-del-gaps` | fix | ops#238 | - | `integration` `ecb2ada10a` | `d93605a352` (fork PR 222), 2026-10-08 | when upstream's `Transaction` takes back moves into and out of objects created in the transaction and `moveDynamicProperty` completes a move a handler threw from |
| `fix/230-makecopy-recompute` | fix | ops#230 | - | `integration` `5169738cd5` | `7801f7c453` (fork PR 223), 2026-10-08 | never (fork fix) |
| `fix/236-makecopy-independent-copy` | fix | ops#236, ops#241 | - | `fix/230-makecopy-recompute` `88885d827d` (fork PR 223) | `2bc636bdc4` (fork PR 224), 2026-10-10 | never (fork fix) |
| `fix/243-pipe-recompute-failure` | fix | ops#243 | - | `integration` `2bc636bdc4` | `d360d8c798` (fork PR 226), 2026-10-10 | never (fork fix) |
| `fix/238-transaction-leftovers` | fix | ops#238 | - | `integration` `7801f7c453` | `618939feb7` (fork PR 225), 2026-10-10 | when upstream's `moveDynamicProperty` checks its target's document and keeps the first error, and `Transaction` orders moves back from another document after renames |
| `fix/246-sketcher-3d-edge-geoid` | fix | ops#246 | - | `integration` `2bc636bdc4` | `e84b56e208` (fork PR 228), 2026-10-10 | never (fork fix) |
| `fix/247-sketcher-copy-remap-elements` | fix | ops#247 | - | `integration` `2bc636bdc4` | `f2efbec84c` (fork PR 229), 2026-10-10 | never (fork fix) |
| `fix/250-projection-on-surface-subs` | fix | ops#250 | - | `integration` `d360d8c798` | `63c502ff6b` (fork PR 230), 2026-10-10 | never (fork fix) |
| `fix/244-independent-copy-picks` | fix | ops#244, ops#245 | - | `integration` `2bc636bdc4` | `161adb82e9` (fork PR 227), 2026-10-10 | never (fork fix) |
| `fix/249-part-fillet-stale-edges` | fix | ops#249 | - | `integration` `63c502ff6b` | `83a7885ab1` (fork PR 231), 2026-10-10 | never (fork fix) |
| `fix/260-external-both-ids` | fix | ops#260 | - | `integration` `161adb82e9` | `7532fd2eec` (fork PR 234), 2026-10-10 | never (fork fix) |
| `fix/251-shapebinder-silent-whole` | fix | ops#251 | - | `integration` `618939feb7` | `e2c6bc263d` (fork PR 232), 2026-10-10 | never (fork fix) |
| `fix/248-merge-external-pairing` | fix | ops#248 | - | `integration` `63c502ff6b` | `cf1c5b7b81` (fork PR 233), 2026-10-10 | never (fork fix) |
| `fix/257-part-fillet-edge-links` | fix | ops#257, ops#258 | - | `integration` `83a7885ab1` | `37e8bda261` (fork PR 236), 2026-10-10 | never (fork fix) |
| `fix/261-merge-external-flags` | fix | ops#261 | - | `fix/248-merge-external-pairing` `0dcb49ef80` (stacked on fork PR 233) | `42d9b6e641` (fork PR 238), 2026-10-10 | never (fork fix) |
| `fix/261-merge-expressions` | fix | ops#261 | - | `integration` `161adb82e9` | `e672115cd6` (fork PR 237), 2026-10-10 | never (fork fix) |
| `fix/240-upto-revolution-naming` | fix | ops#240 | - | `integration` `d360d8c798` | `0d49331cf0` (fork PR 235), 2026-10-11 | never (fork fix) |
| `fix/265-fillet-replace-object` | fix | ops#265 | - | `fix/257-part-fillet-edge-links` `614b36a033` (stacked on fork PR 236) | `8b3b308c48` (fork PR 240), 2026-10-11 | never (fork fix) |
| `fix/264-external-ids-per-kind` | fix | ops#264 | - | `integration` `cf1c5b7b81` | `911e04b577` (fork PR 241), 2026-10-11 | never (fork fix) |
| `fix/262-fillet-dialog-followups` | fix | ops#262 | - | `fix/265-fillet-replace-object` `ea656ad7b2` (stacked on fork PR 240) | `957d5e6bc0` (fork PR 242), 2026-10-11 | never (fork fix) |
| `fix/254-symmetric-upto-sector` | fix | ops#254 | - | `fix/240-upto-revolution-naming` `d6547787b9` (fork PR 235) | `23a45e0cf8` (fork PR 239), 2026-10-11 | never (fork fix) |
| `fix/244-binder-global-position` | fix | ops#244 | - | `integration` `e672115cd6` | `1e53a9110f` (fork PR 244), 2026-10-11 | never (fork fix) |
| `fix/244-copy-followups` | fix | ops#244 | - | `fix/244-binder-global-position` `09ebf571d3` (stacked on fork PR 244) | `c95e01f4a5` (fork PR 246), 2026-10-11 | never (fork fix) |
| `fix/268-replace-followups` | fix | ops#268 | - | `integration` `23a45e0cf8` | `ecd1e20a39` (fork PR 247), 2026-10-11 | never (fork fix) |
| `fix/part-minors-256-275` | fix | ops#268 ops#275 ops#256 | - | `fix/268-replace-followups` `75fb4ef8e1` (stacked on fork PR 247) | `7ed101a873` (fork PR 248), 2026-10-11 | never (fork fix) |
| `fix/pd-gui-minors-253-266` | fix | ops#253, ops#266, ops#252, ops#259 | - | `integration` `42d9b6e641` | `d47bd4ee85` (fork PR 245), 2026-10-11 | never (fork fix) |
| `fix/267-merge-copy-followups` | fix | ops#267 | - | `integration` `957d5e6bc0` | `766a1c0f7b` (fork PR 250), 2026-10-11 | never (fork fix) |
| `fix/269-external-kind-followups` | fix | ops#269 | - | `fix/267-merge-copy-followups` `d06f986efa` (stacked on fork PR 250) | `5bf91f795b` (fork PR 251), 2026-10-11 | never (fork fix) |
| `fix/273-part-binder-relink` | fix | ops#273 | - | `integration` `d47bd4ee85` | `80920dae5a` (fork PR 252), 2026-10-11 | never (fork fix) |
| `fix/naming-minors-124-138-176` | fix | ops#176 ops#138 ops#124 ops#268 | - | `integration` `7ed101a873` | `df6a4acece` (fork PR 249), 2026-10-11 | never (fork fix) |
| `fix/sketcher-minors-237-277-278-280` | fix | ops#280, ops#278, ops#277, ops#237, ops#281 | - | `integration` `5bf91f795b` | `24850925c7` (fork PR 253), 2026-10-11 | never (fork fix) |
| `fix/283-carbon-copy-local-mirror` | fix | ops#283 | - | `fix/sketcher-minors-237-277-278-280` `7baf19f5f7` (stacked on fork PR 253) | `000f6639bd` (fork PR 254), 2026-10-11 | never (fork fix) |
| `fix/276-partdesign-gui-minors` | fix | ops#276, ops#252, ops#253 | - | `integration` `000f6639bd` | `0f634bd007` (fork PR 255), 2026-10-11 | never (fork fix) |
| `fix/255-pad-twosided-names` | fix | ops#255 | - | `fix/254-symmetric-upto-sector` `ea7b468173` (stacked on fork PR 239) | `d9a3826388` (fork PR 243), 2026-10-11 | never (fork fix) |
| `fix/134-random-reorder-edits` | fix | ops#134, ops#286 | - | `integration` `000f6639bd` | `e5d14c301b` (fork PR 256), 2026-10-11 | never (fork tests) |
| `fix/284-continuation-collinear` | fix | ops#284 | - | `integration` `000f6639bd` | `7408058275` (fork PR 257), 2026-10-11 | never (fork fix) |
| `fix/284-followups` | fix | ops#284 | - | `fix/284-continuation-collinear` `1e91d07eef` (stacked on fork PR 257) | `551ce8b8a7` (fork PR 258), 2026-10-11 | never (fork fix) |
| `fix/263-multiface-upto-revolve` | fix | ops#263 | - | `integration` `d9a3826388` | `7205d63e11` (fork PR 259), 2026-10-11 | never (fork fix) |
| `fix/283-carbon-copy-followups` | fix | ops#283 | - | `integration` `0f634bd007` | `5a16b71918` (fork PR 260), 2026-10-11 | never (fork fix) |
| `fix/279-collide-one-distinct-ids` | fix | ops#279 | - | `integration` `551ce8b8a7` | `b14000077f` (fork PR 263), 2026-10-11 | never (fork fix) |
| `fix/237-externals-followups` | fix | ops#237 | - | `fix/283-carbon-copy-followups` `af6dd58324` (stacked on fork PR 260) | `0ee3ee9a56` (fork PR 262), 2026-10-11 | never (fork fix) |
| `fix/244-independent-primitive-copy` | fix | ops#244, ops#282 | - | `integration` `0f634bd007` | `e9571e3de2` (fork PR 261), 2026-10-11 | never (fork fix) |
| `fix/166-parked-deleted-mark` | fix | ops#166 | - | `integration` `551ce8b8a7` | `8a87fd8596` (fork PR 265), 2026-10-11 | never (fork fix) |
| `fix/171-parked-paste-source-doc` | fix | ops#171 | - | `fix/166-parked-deleted-mark` `cd1606625c` (fork PR 265) | `04564f6846` (fork PR 266), 2026-10-11 | never (fork fix) |
| `fix/255-followups` | fix | ops#255 | - | `integration` `d9a3826388` | `e4c9812861` (fork PR 264), 2026-10-11 | never (fork fix) |
| `fix/134-round2-nits` | fix | ops#134 | - | `integration` `e4c9812861` | `ce536037cf` (fork PR 271), 2026-10-11 | never (fork fix) |
| `fix/near-macro-release` | fix | ops#294 | - | `551ce8b8a7` | `0d04aa4856` (fork PR 272), 2026-10-11 | never (fork fix) |
| `fix/224-originals-pick-followups` | fix | ops#224 | none (fork code, ops#150; App `getOutList` flag: upstream code) | `integration` `551ce8b8a7` | `4ab57a8148` (fork PR 267), 2026-10-11 | never (fork code) |
| `fix/272-symmetric-across-plane` | fix | ops#272 | - | `integration` `e4c9812861` | `119afa60c2` (fork PR 268), 2026-10-11 | never (fork fix) |
| `fix/285-reorder-cycle-base` | fix | ops#285 | - | `integration` `0ee3ee9a56` | `9e69e1564f` (fork PR 270), 2026-10-11 | never (fork fix) |
| `fix/252-sketcher-minors` | fix | ops#252 | - | `integration` `0ee3ee9a56` | `7e1d79cd66` (fork PR 269), 2026-10-11 | never (fork fix) |
| `fix/276-migrate-element-links` | fix | ops#276 | - | `integration` `e4c9812861` | `1271eefb7b` (fork PR 274), 2026-10-11 | never (fork fix) |
| `fix/171-paste-uncopied-expression` | fix | ops#171 | - | `integration` `e4c9812861` | `918f8ba271` (fork PR 275), 2026-10-11 | never (fork fix) |
| `fix/292-refined-merged-side` | fix | ops#292 | - | `integration` `9e69e1564f` | `5c7276ebd4` (fork PR 276), 2026-10-11 | never (fork fix) |
| `feat/300-fillet-fallback` | feat | ops#300 | - | `integration` `7e1d79cd66` | `6f8eb7477e` (fork PR 278), 2026-10-12 | never (fork feature) |
| `infra/302-ci-timeout-near-guard` | infra | ops#302, ops#294 | - | `integration` `5c7276ebd4` | `e52e7f0bcd` (fork PR 280), 2026-10-12 | never |
| `fix/287-undecided-type-settled` | fix | ops#287 | - | `integration` `7e1d79cd66` | `e7f3b31c22` (fork PR 277), 2026-10-12 | never (fork fix) |
| `fix/297-fillet-validity` | fix | ops#297 | - | `feat/300-fillet-fallback` `07536f4ec8` (fork PR 278) | `32d41c43f1` (fork PR 281), 2026-10-12 | never (fork fix) |
| `feat/300-fillet-corners` | feat | ops#300 | - | `integration` `32d41c43f1` | `61925c451a` (fork PR 283), 2026-10-12 | never (fork feature) |
| `fix/291-reorder-missing-base` | fix | ops#291 | - | `integration` `e52e7f0bcd` | `5414cccbfd` (fork PR 282), 2026-10-12 | never (fork fix) |
| `fix/292-stale-role-links` | fix | ops#292 | - | `integration` `32d41c43f1` | `e1b79b6d9e` (fork PR 284), 2026-10-12 | never (fork fix) |
| `feat/300-fillet-corners-unequal` | feat | ops#300 | - | `integration` `61925c451a` | `e76ce293b2` (fork PR 285), 2026-10-12 | never (fork feature) |
| `feat/300-fillet-s2` | feat | ops#300 | - | `feat/300-fillet-corners-unequal` `9694566e98` (fork PR 285) | `a6ad24584a` (fork PR 286), 2026-10-12 | never (fork feature) |
| `feat/300-fillet-s3` | feat | ops#300 | - | `feat/300-fillet-s2` `e905ac5b46` (fork PR 286) | `4cd9e71421` (fork PR 288), 2026-10-12 | never (fork feature) |
| `fix/292-originals-birth` | fix | ops#292 | - | `fix/292-stale-role-links` (fork PR 284) | `4a00e641fc` (fork PR 287), 2026-10-12 | never (fork fix) |
| `fix/316-refine-locations` | fix | ops#316 | - | `integration` `4a00e641fc` | `09569c55bf` (fork PR 290), 2026-10-12 | never (fork fix) |
| `fix/310-partdesign-location-chains` | fix | ops#310 | - | `fix/316-refine-locations` (fork PR 290) | `746cbb6f2b` (fork PR 291), 2026-10-12 | never (fork fix) |
| `fix/308-cross-body-traps` | fix | ops#308 | - | `integration` `e76ce293b2` | `d624c532ae` (fork PR 289), 2026-10-12 | never (fork fix) |
| `infra/323-fork-release` | infra | ops#323 | - | `integration` `746cbb6f2b` | `75ae590158` (fork PR 293), 2026-10-12 | never |
| `infra/323-compat-gate` | infra | ops#323 | - | `infra/323-fork-release` (fork PR 293) `5a4244c019` | `9351e7c1c6` (fork PR 295), 2026-10-12 | never |
| `fix/319-expression-units` | fix | ops#319, ops#320 | - | `integration` `d624c532ae` | `318a1f8a91` (fork PR 292), 2026-10-12 | never (fork fix) |
| `fix/336-gate-binder-offset` | fix | ops#336 | - | `integration` `318a1f8a91` | `f602eac8ed` (fork PR 298), 2026-10-14 | never |
| `fix/318-attach-frames` | fix | ops#318 | - | `integration` `318a1f8a91` | `d85a820fc9` (fork PR 296), 2026-10-14 | never (fork fix) |
| `fix/318-expression-containers` | fix | ops#318 | - | `fix/318-attach-frames` `79dd9e9831` (stacked on fork PR 296) | `97d4942d03` (fork PR 297), 2026-10-14 | never (fork fix) |
| `fix/289-upto-face-through-profile` | fix | ops#289 | - | `integration` `97d4942d03` | `f9d26cf27a` (fork PR 273), 2026-10-14 | never (fork fix) |
| `fix/293-upto-face-crossed-twice` | fix | ops#293, ops#296 | - | `fix/289-upto-face-through-profile` `6e560b613d` (stacked on fork PR 273) | `647778546a` (fork PR 279), 2026-10-14 | never (fork fix) |
| `fix/338-revolution-followups` | fix | ops#338 | - | `integration` `647778546a` | `b8a85593d7` (fork PR 299), 2026-10-14 | never (fork fix) |
| `feat/305-studio-gates` | feat | ops#325 | - | `integration` `9351e7c1c6` | `6a842fd644` (fork PR 294), 2026-10-14 | never (fork feature) |
| `feat/325-placement-follow` | feat | ops#325, ops#331, ops#324 | - | `feat/305-studio-gates` `e2c718b08a` (stacked on fork PR 294) | `d2f792a682` (fork PR 300), 2026-10-14 | never (fork feature) |
| `feat/325-1b2` | feat | ops#325, ops#314 | - | `integration` `d2f792a682` | `35fbb72308` (fork PR 301), 2026-10-14 | never (fork feature) |
| `feat/325-2a` | feat | ops#325, ops#311 | - | `feat/325-1b2` `5e4ebf2999` (fork PR 301, merged) | `a31fd26aee` (fork PR 302), 2026-10-16 | never (fork feature) |
| `feat/325-2b` | feat | ops#325 | - | `feat/325-2a` `a44ed1dddf` (fork PR 302, merged) | `bf94ac043f` (fork PR 303), 2026-10-17 | never (fork feature) |
| `feat/325-3a` | feat | ops#325 | - | `feat/325-2b` `dca26b0787` (fork PR 303) | `0c1a444ea5` (fork PR 304), 2026-10-17 | never (fork feature) |
| `feat/325-3b` | feat | ops#325 | - | `feat/325-3a` `0be7f310ec` (fork PR 304) | `ae33af5c9c` (fork PR 305), 2026-10-17 | never (fork feature) |
| `fix/342-container-moves` | fix | ops#342 | - | `feat/325-3b` `add23ca198` (fork PR 305) | `9439811c0a` (fork PR 306), 2026-10-17 | never (fork feature) |
| `feat/325-4-split` | feat | ops#325 | - | `integration` `ae33af5c9c` | `f16dbf43bc` (fork PR 308), 2026-10-17 | never (fork feature) |
| `fix/293-q4-tolbase` | fix | ops#293 | - | `integration` `35fbb72308` | `fc14bb9328` (fork PR 307), 2026-10-17 | never (fork fix) |
| `feat/317-describe` | feat | ops#317 | - | `integration` `9439811c0a` | `7e427b347f` (fork PR 310), 2026-10-17 | never (fork feature) |
| `feat/317-onshape-translate` | feat | ops#317 | - | `integration` `9439811c0a` | `d2d57cc48f` (fork PR 309), 2026-10-17 | never (fork feature) |
| `fix/296-upto-face` | fix | ops#304, ops#299 | - | `integration` `d2d57cc48f` | `242c9698d0` (fork PR 311), 2026-10-17 | never (fork fix) |
| `infra/323-compat-b2` | infra | ops#323 | - | `integration` `d2d57cc48f` | `aa54e80f1e` (fork PR 312), 2026-10-17 | never |
| `feat/317-panel-types` | feat | ops#317 | - | `integration` `7e427b347f` | `3dee143ed4` (fork PR 313), 2026-10-17 | never (fork feature) |
| `fix/303-fillet-limits` | fix | ops#303, ops#315 | - | `integration` `aa54e80f1e` | `035baf1bc5` (fork PR 314), 2026-10-17 | never (fork fix) |
| `infra/343-compat-record` | infra | ops#343 | - | `integration` `aa54e80f1e` | `e9c2084ad6` (fork PR 316), 2026-10-17 | never |
| `feat/317-copy-import` | feat | ops#317 | - | `integration` `aa54e80f1e` | `fe5cda1980` (fork PR 315), 2026-10-17 | never (fork feature) |
| `fix/345-dressup-base-tolerances` | fix | ops#345 | - | `integration` `e9c2084ad6` | `8f31aaece8` (fork PR 318), 2026-10-17 | never (fork fix) |
| `feat/317-import-gui` | feat | ops#317 | - | `feat/317-copy-import` `afd57d50cc` (stacked on fork PR 315) + `integration` `e9c2084ad6` | `b363563e2f` (fork PR 317), 2026-10-17 | never (fork feature) |
| `fix/crash-triage` | fix | ops#333, ops#329 | - | `integration` `e9c2084ad6` | `33628cc4d3` (fork PR 319), 2026-10-17 | never (fork fix) |
| `feat/317-oracle-test` | feat | ops#317 | - | `integration` `8f31aaece8` | `33bae7bd4e` (fork PR 320), 2026-10-17 | never (fork feature) |
| `fix/337-attach-poll` | fix | ops#337, ops#332 | - | `integration` `8f31aaece8` | `855d0c0932` (fork PR 323), 2026-10-17 | never (fork fix) |
| `fix/347-upto-tolerances` | fix | ops#347 | - | `integration` `33628cc4d3` | `1b1161843c` (fork PR 321), 2026-10-17 | never (fork fix) |
| `fix/322-basefeature-follows` | fix | ops#322 | - | `integration` `33bae7bd4e` | `a47e001660` (fork PR 322), 2026-10-17 | never (fork fix) |
| `fix/348-varsetcopy-add-property` | fix | ops#348 | - | `integration` `a47e001660` | `b2b1911afc` (fork PR 325), 2026-10-17 | never (fork fix) |
| `fix/353-empty-prism` | fix | ops#353 | fork PR 321 | `fix/347-upto-tolerances` `04ac2ed1bc` | `96ca14805a` (fork PR 324), 2026-10-17 | never (fork fix) |
| `fix/356-upto-overhang` | fix | ops#356 | fork PR 324 | `fix/353-empty-prism` `f1bbcf8b83` | `23165bc6b0` (fork PR 326), 2026-10-17 | never (fork fix) |
| `feat/335-derived-survivors` | feat | ops#335 | - | `integration` `23165bc6b0` | `8d6875f298` (fork PR 327), 2026-10-18 | never (fork feature) |
| `fix/354-refine-in-place` | fix | ops#354 | - | `integration` `23165bc6b0` | `27364d2839` (fork PR 328), 2026-10-18 | never (fork fix) |
| `fix/357-upto-split-followups` | fix | ops#357 | - | `fix/354-refine-in-place` `eaffb0a7cd` (stacked on fork PR 328) | `37ace26da0` (fork PR 331), 2026-10-18 | never (fork fix) |
| `fix/327-cross-body-gui` | fix | ops#327, ops#321, ops#301 | - | `integration` `27364d2839` | `c0ae7379e3` (fork PR 329), 2026-10-18 | never (fork fix) |
| `fix/330-newer-file-lows` | fix | ops#330 | - | `integration` `8d6875f298` | `62575f717f` (fork PR 332), 2026-10-18 | never (fork fix) |
| `fix/362-multifuse-refined-edges` | fix | ops#362 | - | `integration` `62575f717f` | `8d7db92190` (fork PR 333), 2026-10-18 | never (fork fix) |
| `fix/349-cycles-and-poll` | fix | ops#349, ops#352 | - | `integration` `23165bc6b0` | `2c10a1584e` (fork PR 330), 2026-10-18 | never (fork fix) |
| `test/359-derived-survivor-tests` | test | ops#359 | - | `integration` `2c10a1584e` | `4575e65657` (fork PR 334), 2026-10-18 | never (fork tests) |
| `fix/368-startup-newer-file` | fix | ops#368 | - | `integration` `8d7db92190` | `ffd6b0b0a8` (fork PR 335), 2026-10-18 | never (fork fix) |
| `fix/358-offset-gen-evidence` | fix | ops#358 | - | `integration` `4575e65657` | `16c2e39572` (fork PR 336), 2026-10-18 | never (fork fix) |
| `fix/367-migrate-warnings` | fix | ops#367 | - | `integration` `ffd6b0b0a8` | `ee101f5f1e` (fork PR 338), 2026-10-18 | never (fork fix) |
| `feat/351-pipe-end-names` | feat | ops#351 | - | `integration` `4575e65657` | `2e2bb138ba` (fork PR 337), 2026-10-19 | never (fork feature) |
| `fix/244-copy-picks` | fix | ops#244 | - | `integration` `2e2bb138ba` | `23b0fe87d3` (fork PR 343), 2026-10-19 | never (fork fix) |
| `fix/303-dropped-base-parts` | fix | ops#303 | - | `integration` `2e2bb138ba` | `b810473540` (fork PR 341), 2026-10-19 | never (fork fix) |
| `infra/388-release-env` | infra | ops#388 | upstream PR 30068, `fed6d0db9b`, `19eb9fe7d3`, `2354b07b52`, `ec6852e6ca` | `integration` `2e2bb138ba` | `953f76e711` (fork PR 342), 2026-10-19 | upstream commits: at a base that has them; the release check: never |
| `fix/365-main-thread-hooks` | fix | ops#365 | - | `integration` `2e2bb138ba` | `41762ed4ec` (fork PR 347), 2026-10-19 | never (fork fix) |
| `carry/389-upstream-fixes-a` | carry | ops#389 | `upstream PR 32301`: main `5986d3145c` and `a69f2974c2` (as `f26be439d5`, `e5ae44eee1`), main `32c8c3bf0e` (as `0677366c92`), `upstream PR 32850`: main `7ff88754d3` (as `86720dbdf2`, test list adapted, linkage from `994ec17340`), `upstream PR 32794` head `c3b93063b5` (ported as `33f762c097`, warning made visible; `f8c1a8d88d` checks only after a merge), `upstream PR 32879` head `520011f9c5` (ported as `32cb410ab8`); fork-only `b1d7df9f1e` (ops#372), tests `a605ad7fc2`, review round 1 `6375f04287`, round 2 `0f09a496bb`, `60471ebf2e`, `e6161fe9fb`, round 3 `fe5f2d5c34`, `4e4d104eda` | `integration` `2e2bb138ba` | `19b2300169` (fork PR 345), 2026-10-20 | a new base contains main `5986d3145c`, `a69f2974c2`, `32c8c3bf0e`, `7ff88754d3` and upstream PRs 32794 and 32879 (or their replacements) |
| `carry/390-upstream-fixes-b` | carry | ops#390 | main `c1c0b50621` (`upstream PR 33177`, as `48a080990e`), `84ae7a7c8e` (`upstream PR 33054`, as `53f6cbc354`, with its gtest), `33d332e273` (`upstream PR 33055`, ported as `783fb930b3`), `0b6ffa245a` (`upstream PR 33045`, as `806d29a36a`), `dc53a2036d` (`upstream PR 32989`, as `bf45940f9b`), `55c36e8c03` (`upstream PR 32457`, as `23dd6ca004`), `fab8e1af6a`, `5f05c77ea9`, `0ecfd89f62`, `3d899008bf`, `100bd750ce` (`upstream PR 33046`, as `414f9254b7`, `67ff785b7e`, `76bbef8d25`, ported `f06d776720`, `3926e51091`), `upstream PR 33716` head `cd588f4212` (open, approved; as `af569107fd`), `upstream PR 33209` head `0c1d1eaee0` (as `6244affe0b`), `e9b474306f` (`upstream PR 33402`, as `67b19c059f`), `084379651a` (`upstream PR 32459`, as `4c29d5c456`), `44a68a0046` (`upstream PR 32737`, ported as `17ede50493`); tests `ffd69ae7e0`, `985f77cff5` | `integration` `953f76e711` | `b0b066502e` (fork PR 349), 2026-10-20 | a new base contains these commits (upstream PRs 33716 and 33209 or their replacements) |
| `fix/393-dressup-pocket` | fix | ops#393 | - | `integration` `2e2bb138ba` (needs `fix/303-dropped-base-parts`, fork PR 341) | `4f191bb942` (fork PR 346), 2026-10-20 | never (fork fix) |
| `fix/121-notification-reentry` | fix | ops#121 | - | `integration` `41762ed4ec` | `ca745351d9` (fork PR 350), 2026-10-20 | never (fork fix) |
| `feat/391-warning-load` | feat | ops#391 | - | `integration` `41762ed4ec` | `6c8d6ea5b6` (fork PR 348), 2026-10-20 | never (fork feature) |
| `fix/424-propertyeditor-focus-macos` | fix | ops#424 | main `15883e6f4c` (as `2f06336e66`) | `integration` `6c8d6ea5b6` | `4dab87cac2` (fork PR 353), 2026-10-21 | a new base contains `15883e6f4c` |
| `fix/382-vtk-output-window` | fix | ops#382 | - | `integration` `19b2300169` | `01a7681c2f` (fork PR 351), 2026-10-21 | never (fork fix) |
| `fix/360-upto-cap-names` | fix | ops#360 | - | `integration` `2e2bb138ba` | `c4b4011a87` (fork PR 340), 2026-10-21 | never (fork fix) |
| `fix/375-sweep-end-names` | fix | ops#375 | - | `integration` `c4b4011a87` | `2b1690e050` (fork PR 352), 2026-10-21 | never (fork fix) |
| `fix/414-mass-properties` | fix | ops#414 | - | `integration` `6c8d6ea5b6` | `72e19a4705` (fork PR 354), 2026-10-21 | never (fork fix) |
| `feat/293-d2-first-contact` | feat | ops#293 | - | `integration` `4f191bb942` | `df872a5f80` (fork PR 357), 2026-10-22 | never (fork feature) |
| `fix/378-geometric-index` | fix | ops#378 | - | `integration` `72e19a4705` | `e8ababd393` (fork PR 355), 2026-10-22 | never (fork fix) |
| `fix/361-elementary-upto` | fix | ops#361 | - | `integration` `df872a5f80` | `2d2ac2ac5b` (fork PR 359), 2026-10-22 | never (fork fix) |
| `polish/pd-followups` | polish | ops#395, ops#405, ops#410 | - | `integration` `df872a5f80` | `7fe252a1b5` (fork PR 360), 2026-10-23 | never (fork feature) |
| `fix/446-merged-neighbours` | fix | ops#446 | - | `integration` `7fe252a1b5` | `13bc96d0ad` (fork PR 361), 2026-10-23 | never (fork fix) |
| `fix/447-makehelix-accuracy` | fix | ops#447 | - | `integration` `2d2ac2ac5b` | `eb39b884e5` (fork PR 364), 2026-10-23 | never (fork fix) |
| `infra/418-gen0-script` | infra | ops#418 | none | `integration` `7fe252a1b5` | `30dabfe2f2` (fork PR 365), 2026-10-23 | never |
| `fix/450-upto-followups` | fix | ops#450 | - | `integration` `2d2ac2ac5b` | `0cb0a470c0` (fork PR 362), 2026-10-23 | never (fork fix) |
| `fix/453-refine-element-map` | fix | ops#453 | - | `integration` `2d2ac2ac5b` | `31c71a7276` (fork PR 363), 2026-10-23 | never (fork fix) |
| `fix/421-sweep-corner` | fix | ops#421 | - | `integration` `31c71a7276` | `f6b19b43f5` (fork PR 358), 2026-10-23 | never (fork fix) |
| `fix/454-missing-generator` | fix | ops#454 | - | `integration` `30dabfe2f2` | `1764323b4f` (fork PR 368), 2026-10-23 | never (fork fix) |
| `fix/457-hole-polish` | fix | ops#457, ops#404 | - | `integration` `31c71a7276` | `a024b9ae8f` (fork PR 372), 2026-10-23 | never (fork fix) |
| `perf/310-b-boolean-locations` | fix | ops#310 | - | `integration` `31c71a7276` | `e82321a38b` (fork PR 367), 2026-10-24 | never (fork fix) |
| `fix/428-massprops-callers` | fix | ops#428, ops#426 | - | `integration` `e82321a38b` | `7385573b2f` (fork PR 371), 2026-10-24 | never (fork fix) |
| `infra/460-release-gen0` | infra | ops#460 | none | `integration` `7385573b2f` | `47d7c1233d` (fork PR 374), 2026-10-24 | never |
| `perf/310-c1-base-check` | fix | ops#310 | - | `integration` `7385573b2f` | `9cec95bc89` (fork PR 370), 2026-10-24 | never (fork fix) |
| `perf/474-refine-voids-vouch` | fix | ops#474 | - | `integration` `9cec95bc89` | `b42c494538` (fork PR 375), 2026-10-24 | never (fork fix) |
| `fix/448-sweep-planar-degree` | fix | ops#448 | - | `integration` `9cec95bc89` | `e5b90e2b34` (fork PR 373), 2026-10-24 | a new base sets MakePipeShell's max degree 14 and segments 1000 in Part sweeps and PartDesign Pipe, and Part::Sweep and PartDesign Pipe warn (Wire.makePipeShell and Part.makeSweepSurface log) above 0.1 mm tolerance |
| `feat/370-pipe-corners` | feat | ops#370, ops#381 | - | `integration` `e5b90e2b34` | `a977c44242` (fork PR 344), 2026-10-25 | never (fork feature) |
| `feat/379-pipe-end-names` | feat | ops#379 | - | `feat/370-pipe-corners` `3544e12841` (stacked on fork PR 344) | `4cd3f452d4` (fork PR 356), 2026-10-25 | never (fork feature) |
| `feat/415-pipe-leg-names` | feat | ops#415, ops#455 | - | `feat/379-pipe-end-names` `76627462b0` (stacked on fork PR 356) | `9a89cbf946` (fork PR 369), 2026-10-25 | never (fork feature) |
| `fix/472-lost-void-check` | fix | ops#472 | - | `integration` `b42c494538` | `770da0fde7` (fork PR 376), 2026-10-25 | never (fork fix) |
| `fix/487-failed-feature-base` | fix | ops#487 | - | `integration` `770da0fde7` | `677837eddc` (fork PR 378), 2026-10-25 | never (fork fix) |
| `fix/465-sweep-frenet-followups` | fix | ops#465, ops#439 | - | `integration` `770da0fde7` | `f6e81feebb` (fork PR 377), 2026-10-25 | SweepFrenet looks at samples without a frame, with two more in each straight knot span: a turn-over, jump or unsteady frame of OCCT's Frenet on a straight or nearly straight stretch inside an edge leaves Frenet as a turn-over does (on planar spines, for the plane's normal as binormal); corrected Frenet is no longer refused for loose tolerances |
| `feat/corpus-foundation` | feature | ops#506 | - | `integration` `677837eddc` | `12baa6cda7` (fork PR 381), 2026-10-26 | never (fork tests) |
| `infra/398-release-followups` | infra | ops#398 | - | `integration` `f6e81feebb` | `95538c7728` (fork PR 382), 2026-10-26 | never (fork infra) |
| `corpus/ports-a-d` | feature | ops#506 | - | `integration` `12baa6cda7` | `69d24e907a` (fork PR 385), 2026-10-26 | never (fork tests) |
| `corpus/ports-b-e` | feature | ops#501, ops#504 | - | `integration` `69d24e907a` | `9ede5b31d9` (fork PR 387), 2026-10-27 | never (fork tests) |
| `infra/macos-cli-timeout` | infra | ops#302 | - | `integration` `69d24e907a` | `66e820e0a8` (fork PR 389), 2026-10-27 | never |
| `infra/ledger-no-run-header` | infra | ops#519 | - | `integration` `69d24e907a` | `79fc35ff14` (fork PR 388), 2026-10-27 | never (fork tests) |
| `fix/386-far-edge-pieces` | fix | ops#386 | - | `integration` `79fc35ff14` | `d1ba818039` (fork PR 366), 2026-10-28 | never (fork fix) |
| `fix/504-e2-link-records` | fix | ops#504 | - | `integration` @ `79fc35ff14` | `0ee24f4ed8` (fork PR 386), 2026-10-28 | never (fork fix) |
| `fix/406-binormal-fold` | fix | ops#406, ops#458 | - | `integration` `0ee24f4ed8` | `1afc652c4a` (fork PR 380), 2026-10-28 | never (fork fix) |
| `fix/468-harness-twin-counter` | fix | ops#468 | - | `integration` `1afc652c4a` | `86812406ca` (fork PR 391), 2026-10-28 | never (fork tests) |
| `fix/523-link-copy-names` | fix | ops#523 | - | `integration` `0ee24f4ed8` | `e088a46a99` (fork PR 392), 2026-10-28 | never (fork naming) |
| `infra/533-macos-workflow` | infra | ops#533 | - | `integration` `e088a46a99` | `381cbaf445` (fork PR 393), 2026-10-29 | never |
| `infra/537-old-file-tests` | infra | ops#537 | - | `integration` `e088a46a99` | `56b13d5b20` (fork PR 394), 2026-10-29 | never (fork tests) |
| `infra/537-solver-on-ci` | infra | ops#537 | - | `integration` `e088a46a99` | `c40c6023dd` (fork PR 395), 2026-10-29 | never (fork tests) |
| `fix/264-sketch-face-links` | fix | ops#264 | - | `integration` `56b13d5b20` | `72514ac84c` (fork PR 384), 2026-10-29 | never (fork fix) |
| `infra/538-macos-generation` | infra | ops#538 | - | `integration` `381cbaf445` | `6aa7153a62` (fork PR 396), 2026-10-29 | never |
| `infra/469-stopped-target` | infra | ops#469 | - | `integration` `6aa7153a62` | `5422b1a35d` (fork PR 397), 2026-10-29 | never (fork tests) |
| `fix/394-exact-place` | fix | ops#394, ops#467, ops#503 | - | `integration` @ `72514ac84c` | `23e8c4ae5b` (fork PR 379), 2026-10-29 | never (fork fix) |
| `infra/522-ellipse-plate` | infra | ops#522 | - | `integration` `5422b1a35d` | `a54ea8c2c7` (fork PR 400), 2026-10-29 | never (fork tests) |
| `infra/469-oracle-pcv-mask` | infra | ops#551, ops#469 | - | `integration` `a54ea8c2c7` | `d80cbc73f9` (fork PR 401), 2026-10-31 | never (fork tests) |
| `fix/522-made-whole-same-face` | fix | ops#522 | - | `integration` `a54ea8c2c7` | `4f8f40d9bc` (fork PR 398), 2026-10-31 | never (fork fix) |
| `infra/523-masker-all-docs` | infra | ops#523, ops#264 | - | `integration` `d80cbc73f9` | `2f06170041` (fork PR 402), 2026-10-31 | never (fork tests) |
| `infra/526-accept-220` | infra | ops#526 | - | `integration` `2f06170041` | `49082b8f4c` (fork PR 406), 2026-11-02 | never (fork tests) |
| `fix/516-sketch-attach-twin` | fix | ops#516 | - | `integration` `2f06170041` | `26e73821ca` (fork PR 407), 2026-11-02 | never (fork naming) |
| `fix/469-closed-spine-names` | fix | ops#469, ops#435, ops#479 | - | `integration` `a54ea8c2c7` (with fork PR 401, merged as d80cbc73f9) | `434a64bda7` (fork PR 383), 2026-11-02 | never (fork fix) |
| `fix/526-vacated-place` | fix | ops#526 | - | `integration` `434a64bda7` | `6fd04a6c64` (fork PR 408), 2026-11-02 | never (fork fix) |
| `infra/564-accept-229` | corpus | ops#564 | - | `fix/526-vacated-place` `74d6586162` (fork PR 408) | `97f6bae32c` (fork PR 409), 2026-11-02 | never (fork corpus) |
| `fix/549-pass-through-veto` | fix | ops#549 | - | fork PR 408 (D2), then `integration` | `69d13a2c51` (fork PR 410), 2026-11-02 | never (fork fix) |
| `fix/396-macos-pipe` | fix | ops#396 | - | `integration` `69d13a2c51` | `4b7856c4bc` (fork PR 404), 2026-11-02 | a multisection Pipe's section within 1e-8 mm of perpendicular to the one before (as that one was turned) is turned 1e-9 mm towards it (in the sections' order along the spine), so OCCT's vertex pairing ties no more and turns it with the spine on every system; right angles out of one plane stop the pipe (decision 228) |
| `fix/524-departed-moved` | fix | ops#524 | - | `integration` `69d13a2c51` | `c734dca553` (fork PR 403), 2026-11-03 | never (fork fix) |
| `fix/475-migration-place` | fix | ops#475, ops#544 | - | `integration` `c734dca553` | `4e02f72cfd` (fork PR 405), 2026-11-03 | never (fork fix) |
| `fix/564-refresh-gating` | fix | ops#564 | - | `integration` `4e02f72cfd` | `647c95d8ec` (fork PR 411), 2026-11-03 | never (fork fix) |
| `fix/557-frame-place` | fix | ops#557 | - | `integration` `4e02f72cfd` (stacked on fork PR 411) | `25fdd9b427` (fork PR 412), 2026-11-03 | never (fork fix) |
| `fix/546-rigid-spine` | fix | ops#546 | - | `integration` `25fdd9b427` | `29a4a97b72` (fork PR 413), 2026-11-03 | never (fork fix) |
| `fix/468-twin-order` | fix | ops#468, ops#431 | - | `integration` `25fdd9b427` | `e2f5215902` (fork PR 390), 2026-11-03 | never (fork fix) |
| `infra/gen0-2026-11-03` | infra | ops#323, ops#580, ops#400 | - | `integration` `e2f5215902` | `781a96fc40` (fork PR 414), 2026-11-03 | never |
| `infra/323-gen1` | infra | ops#323, ops#482 | - | `integration` `781a96fc40` | `af1daa45c6` (fork PR 415), 2026-11-04 | never |
| `fix/579-judging` | corpus | ops#579 | - | `integration` `af1daa45c6` | `a2f1f04ae7` (fork PR 416), 2026-11-04 | never (fork fix) |
| `fix/579-failed-input` | fix | ops#579, ops#585 | - | `integration` `af1daa45c6` (stacked on fork PR 416, `fix/579-judging`) | `51775afc1e` (fork PR 417), 2026-11-04 | never (fork fix) |
| `fix/590-transform-base` | fix | ops#590 | - | `integration` `51775afc1e` | `8047bdb58b` (fork PR 418), 2026-11-04 | never (fork fix) |
| `infra/605-onshape-pack` | infra | ops#605 | - | `integration` `8047bdb58b` | `ba8bd2c925` (fork PR 419), 2026-11-04 | never (fork feature); refit when upstream renames a toolbar or command named in the pack, or changes the overlay or preference-pack parameters |
| `fix/597-reorder-crash` | fix | ops#597 | - | `integration` `8047bdb58b` | `79cb14308a` (fork PR 420), 2026-11-04 | never (fork fix) |
| `feat/599-variables-recompute` | feat | ops#599 | - | `integration` `8047bdb58b` | `f93f763f99` (fork PR 421), 2026-11-04 | never (fork feature: the Variables panel) |
| `fix/603-fillet-checks` | fix | ops#603, ops#601, ops#604 | - | `integration` `8047bdb58b` | `bf35dee66b` (fork PR 422), 2026-11-05 | never (fork fix) |
| `fix/502-c2-mln` | fix | ops#502 | - | `integration` `51775afc1e` | `60b1a145f2` (fork PR 399), 2026-11-05 | never (fork naming) |
| `feat/602-features-dock` | feat | ops#602 | - | `integration` `79cb14308a` | `aab7c6ec6d` (fork PR 424), 2026-11-05 | never (fork feature). Upstream edits to the Combo view's layout (`src/Gui/ComboView.cpp`) or to `DockWindowManager::findRegisteredDockWindow` will conflict |
| `feat/600-hide-seams` | feat | ops#600 | - | `integration` `f93f763f99` | `071e855676` (fork PR 423), 2026-11-05 | never (fork feature) |
| `corpus/596-accept-r4-take` | feature | ops#596 | - | `integration` `f93f763f99` | `3576ea7ca5` (fork PR 425), 2026-11-05 | never (fork tests) |
| `fix/607-gui-units` | fix | ops#607 | - | `integration` `79cb14308a` | `a0499e4155` (fork PR 426), 2026-11-05 | never (fork fix) |
| `fix/596-park-skip` | fix | ops#596 | - | `integration` `3576ea7ca5` | `9ebe600eca` (fork PR 427), 2026-11-05 | never (fork fix) |
| `feat/605-toolbars-words` | feat | ops#605 | - | `integration` `3576ea7ca5` | `8a5743e8ad` (fork PR 428), 2026-11-05 | never (fork feature: Onshape toolbars and words) |
| `fix/625-test-expectations` | fix | ops#625 | - | `integration` `9ebe600eca` | `8b10fb8ccf` (fork PR 429), 2026-11-05 | never (fork fix) |
| `feat/605-tier1-taskbox` | feat | ops#605 | - | `integration` `8a5743e8ad` | `e5aebe7c8f` (fork PR 430), 2026-11-05 | never (fork feature); refit when upstream changes the task box's buttons or `TaskView::keyPressEvent`, `Std_New`, the start-up order in `Application::runApplication`, or the origin's temporary visibility |
| `fix/633-point-names` | fix | ops#633 | - | `integration` `e5aebe7c8f` | `14d68c7433` (fork PR 431), 2026-11-05 | never (fork fix) |
| `fix/630-newpart-visibility` | fix | ops#630 | - | `integration` `e5aebe7c8f` | `dab7fc90bc` (fork PR 432), 2026-11-05 | never (fork fix) |
| `fix/631-open-wires` | fix | ops#631 | - | `integration` `e5aebe7c8f` | `b582e2b663` (fork PR 435), 2026-11-05 | never (fork fix) |
| `feat/632-features-reorder` | feat | ops#632 | - | `integration` `14d68c7433` | `89a3998065` (fork PR 433), 2026-11-05 | never (fork feature); refit when upstream changes `Body::addObject`, `Body::reorderObject`, or the Features list (fork) |
| `feat/635-part-lifetime` | feat | ops#635 | - | `integration` `14d68c7433` | `16365e3172` (fork PR 434), 2026-11-05 | never (fork feature) |
| `feat/635-delete-part` | feat | ops#635 | - | `integration` `16365e3172` | `76a3cc24b7` (fork PR 436), 2026-11-06 | never (fork feature) |
| `infra/628-superseded-tag` | infra | ops#628 | - | `integration` `76a3cc24b7` | `0c4c64265d` (fork PR 437), 2026-11-06 | never |
| `infra/628-gen2` | infra | ops#628 | - | `integration` `0c4c64265d` | `43f1c1ba26` (fork PR 438), 2026-11-06 | never |
| `fix/629-merge-sketches-mln` | fix | ops#629 | - | `integration` `43f1c1ba26` | `a476b0725c` (fork PR 439), 2026-11-07 | never (fork fix) |
| `feat/634-sketch-picks` | feat | ops#634 | - | `integration` `43f1c1ba26` | `1afe3b9190` (fork PR 440), 2026-11-07 | never (fork feature) |
| `fix/i863-release-baseline` | fix | ops#863, ops#874 | - | `fix/lx12-candidate` `91f12f266e` (fork-1.0.0; the lx12 line, supersedes fork PRs 465 and 458) | `c72e39d8bd` (fork PR 466), 2026-11-16 | never (the first release's line) |
| `fix/i882-toolbar-dups` | fix | ops#882 | - | `integration` `c72e39d8bd` | `077853ffb1` (fork PR 467), 2026-11-16 | never (fork fix): one-time reset of PartDesign toolbars left visible by earlier fork builds (ForkSettingsVersion 1) |
| `feat/i883-loft-normal` | feat | ops#883 | - | `fix/i863-release-baseline` `28580024c9` (fork PR 466) | `1f1d3dd89e` (fork PR 468), 2026-11-16 | never (fork feature) |
| `fix/i855-ladder-step` | fix | ops#855 | - | `fork-1.0.0` `91f12f266e` | `fec8c88582` (fork PR 469), 2026-11-16 | never (fork fix) |
| `fix/i855-loft-tangent-rule` | fix | ops#855 | - | `fix/i855-gen5-forkrelease` (fork PR 470) | `59134551a2` (fork PR 471), 2026-11-17 | never (fork fix) |
| `fix/i855-macos-flakes` | fix | ops#855 | - | `integration` `fec8c88582` | `96579d3cf2` (fork PR 472), 2026-11-17 | never (fork fix): kernel budget's abandoned-workers test made deterministic with a deaf trial |
| `fix/i888-a2-arc-end` | fix | ops#888 | - | `integration` `96579d3cf2` | `155c405a7a` (fork PR 473), 2026-11-17 | never (fork fix): an arc's dress-up ends on an end plane that misses its axis, run on and trimmed (A2) |
| `fix/i888-a2b-ring-not-occt` | fix | ops#888 | - | `fix/i888-a2-arc-end` (fork PR 473) | `f14f204eac` (fork PR 474), 2026-11-17 | never (fork fix): an arc's dress-up closing into a ring past its end plane or two walls is built, never OCCT's (A2b) |
| `fix/i888-a1-runoff-both` | fix | ops#888 | - | `fix/i888-a2b-ring-not-occt` (fork PR 474) | `9ed1aa5aac` (fork PR 476), 2026-11-17 | never (fork fix): a chamfer or round past both faces of a rail, trimmed by the wall it runs into (Onshape DU1, DU4) |
| `fix/i855-compat-loft-onshape-rule` | fix | ops#855 | - | `integration` `155c405a7a` | `aa0f95f2a0` (fork PR 478), 2026-11-17 | never (fork test): compat model of a Normal-to-profile loft saved with Onshape's tangent rule |
| `fix/i889-thicken` | fix | ops#889 | - | `integration` `96579d3cf2` | `ac14419632` (fork PR 475), 2026-11-17 | never (fork feature) |
| `fix/i888-a3-line-arc-corner` | fix | ops#888 | - | `fix/i888-a1-runoff-both` (fork PR 476, on fork PR 474) | `8363efb6e0` (fork PR 477), 2026-11-17 | never (fork fix): a concave arc-and-line chamfer on walls lower than it is clipped by the face beyond, as Onshape's (A3) |
| `infra/i763-order-dependent-ones` | infra | ops#763 | - | `integration` `ac14419632` | `25712437c0` (fork PR 479), 2026-11-17 | when ops#763 is fixed: two order-dependent collision tests listed on every platform |
| `fix/i888-a3b-boss-corner` | fix | ops#888 | - | `fix/i888-a3-line-arc-corner` (fork PR 477, on fork PRs 476 and 474) | `4fb02afd5d` (fork PR 480), 2026-11-17 | never (fork fix): concave line-and-arc fills at a corner reflex in the material meet along their intersection, as Onshape's (A3b) |
| `fix/i888-seam-ring` | fix | ops#888 | - | `fix/i888-a3b-boss-corner` (fork PR 480, merged) | `2a21885577` (fork PR 481), 2026-11-17 | never (fork fix): a circle split by a seam that closes into a ring is one ring across its arcs, as a single arc's |
| `fix/i870-boolean-speed` | fix | ops#870 | - | `integration` | `e7b2397644` (fork PR 483), 2026-11-17 | never (fork fix): a Union's and the studio's touch tests stop at the first contact pair, with the old whole distance as the fallback (speed, ops#870) |
| `fix/i898-concave-overflow` | fix | ops#898 | - | `integration` | via `carry/fork-1.0.3-set` | never (fork fix): a concave fill wider than its face is kept over the face, as Onshape's (cause A) |
| `fix/i898-arc-nonplane` | fix | ops#898 | - | `integration` (stacked on PR 484) | via `carry/fork-1.0.3-set` | never (fork fix): a concave round's arc ending at a cusp of its floor on the rim is the fill kept over the floor, as Onshape's (cause B) |
| `fix/i883-runout-arc` | fix | ops#899, ops#883 | - | `integration` (stacked on PR 484 and the cause B PR) | via `carry/fork-1.0.3-set` | never (fork fix): a fillet's arc with tangent propagation off runs on along its torus past an unpicked tangent line, as Onshape's |
| `fix/i898-strips-past-faces` | fix | ops#898 | - | `integration` `e7b2397644` | via `carry/fork-1.0.3-set` | never (fork fix): a chamfer past both faces whose far side stays on one is built as the plain cut (C) |
| `fix/i901-polar-retry` | fix | ops#901 | - | `integration` `e7b2397644` | via `carry/fork-1.0.3-set` | never (fork fix, or when OCCT finds near-tangent B-spline crossings itself): a pattern cut OCCT leaves open is made again with the missed face/face crossings recovered |
| `carry/fork-1.0.3-set` | carry | ops#898, ops#899, ops#901 | - | `integration` `e7b2397644` | `874ed9be94` (fork PR 489), 2026-11-19 | never: the fork-1.0.3 set, fork PRs 484, 486, 487, 485 and 488 merged as one |
| `fix/i910-import-remap` | fix | ops#910 | - | `integration` `874ed9be94` | `28f1c8ec85` (fork PR 490), 2026-11-19 | never (fork fix): a copied feature whose Placement moves at its first recompute keeps its references, and a Boolean keeps tools that sit in a Body or an App::Part |
| `fix/i910-part-move` | fix | ops#910 | - | `integration` `28f1c8ec85` (needs `fix/i910-import-remap`) | `3c882341fa` (fork PR 491), 2026-11-19 | never (fork fix): an object entering or leaving an App::Part or Body keeps references to objects outside the moved set |
| `fix/i883-fillet-c-h` | fix | ops#883 | - | `integration` `874ed9be94` | `89f63756b3` (fork PR 492), 2026-11-19 | never (fork fix): a fill kept over its face runs on through a hole in it (H); a concave line/arc reflex corner beside a notched wall builds, the fills meeting along their intersection (C) |
| `fix/i920-piece-witness-copy` | fix | ops#920 | - | `integration` `3c882341fa` | via `carry/fork-1.0.4-set` | never (fork fix): a split part's pieces keep their solids when their studio is copied, pasted or merged into a document |
| `infra/fork-release-103` | infra | ops#883 | - | `integration` `89f63756b3` | via `carry/fork-1.0.4-set` | never (fork release stamp): ForkRelease 14, the release after fork-1.0.3 |
| `carry/fork-1.0.4-set` | carry | ops#920, ops#883 | - | `integration` `89f63756b3` | `12d910fe18` (fork PR 495), 2026-11-19 | never: the fork-1.0.4 set, fork PRs 494 and 493 merged as one |
| `fix/i924-no-implicit-studio` | fix | ops#924 | - | `integration` `12d910fe18` | `9e1199bc2f` (fork PR 497), 2026-11-21 | never (fork fix): a document whose tabs have no Part Studio shows no empty implicit Part Studio 1 |
| `fix/i912-sketch-point-joint` | fix | ops#912 | - | `integration` `12d910fe18` | `20a9ad07f1` (fork PR 496), 2026-11-21 | never (fork fix): an Assembly joint can name a construction point of a sketch (Onshape mate connectors on construction points) |
| `fix/i932-rim-bridged-recess` | fix | ops#931, ops#925, ops#932 | - | `integration` `12d910fe18` | `97432aef2d` (fork PR 498), 2026-11-21 | never (fork feature) |
| `fix/i927-drawing-holder` | fix | ops#927 | - | `integration` `20a9ad07f1` | `def5449612` (fork PR 500), 2026-11-21 | never (fork feature) |
| `fix/i939-sweep-loft-fork-fixes` | fix | ops#939, ops#933, ops#729 | - | `integration` `20a9ad07f1` | `78d51e9d12` (fork PR 499), 2026-11-21 | never (fork fix): a Pipe sweeps every face of a multi-face profile; a two-polygon elbow loft pairs untwisted; a connected loft matches vertices that only split a straight line |
| `fix/i935-dressup-fork-fixes` | fix | ops#935 | - | `integration` `97432aef2d` | `7fbb316bb4` (fork PR 502), 2026-11-21 | never (fork fix): dress-ups on a base of several solids, and concave rounds where a cone stands on a plane |
| `fix/i900-fullround-torus` | fix | ops#900 | - | integration | `d01198675b` (fork PR 501), 2026-11-22 | never (fork fix): a full round is one face per run and per corner, answering to each round's name (ops#900) |
| `fix/i941-fillet-mitre` | fix | ops#941, ops#925 | - | `integration` `d01198675b` | `a737a8565d` (fork PR 504), 2026-11-22 | never (fork feature) |
| `fix/i930-sweep-spine-import` | fix | ops#930 | - | `integration` `a737a8565d` | `0f8c201e7f` (fork PR 507), 2026-11-22 | never (fork fix): an imported sketch on a face keeps the references into it (ops#930) |
| `fix/i956-brep-notation` | fix | ops#956 | - | integration | `189bbf271e` (fork PR 511), 2026-11-22 | never (fork fix): text BRep in a document save is written in the default notation, so unbounded parameter ranges read back (ops#956) |
| `fix/i936-chamfer-curved-end` | fix | ops#936 | - | `integration` `a737a8565d` | `78fbf437c4` (fork PR 505), 2026-11-22 | never (fork fix): a chamfer whose edge ends on curved faces, the plain wedge run on through the part; a wall's round on a floor split at its foot |
| `fix/i919-uptoface-split` | fix | ops#919 | - | `integration` `d01198675b` | `e810f519d9` (fork PR 506), 2026-11-22 | never (fork feature) |
| `fix/i951-fullround-name-order` | fix | ops#951 | - | integration | `bcf7ad1195` (fork PR 503), 2026-11-22 | never (fork fix): a merged full round is named by the feature list's order, then the segment drawn first (ops#951, on ops#900) |
| `fix/i958-worker-net-953-guard` | fix | ops#958, ops#953 | - | `integration` `bcf7ad1195` | `bacc01cf8b` (fork PR 510), 2026-11-22 | never (fork feature) |
| `fix/i940-solver-order` | fix | ops#940 | - | integration | `f47f9d6683` (fork PR 514), 2026-11-22 | when upstream's planegcs orders its unknowns by the caller's list (then drop changes 1-3; 4 too if `h` is initialized there): the sketch solver solves the same sketch to the same bits in every process (ops#940) |
| `fix/i963-reapply-own-upto` | fix | ops#963 | - | `integration` `bcf7ad1195` | `eca70a549b` (fork PR 515), 2026-11-22 | never (fork fix): Reapply reads an up-to face another original made as the instance's own |
| `fix/i952-fillet-mixed-coverage` | fix | ops#952 | - | `integration` `f47f9d6683` | `2c0e13cf0e` (fork PR 508), 2026-11-22 | never (fork fix): a fillet whose picks mix what OCCT fails on with what the construction doesn't cover builds as the covered group, then the rest |
| `fix/i974-oblique-foot` | fix | ops#974 | - | `integration` `eca70a549b` | `15903869d3` (fork PR 518), 2026-11-22 | never (fork fix): a sweep's profile lies where the path crosses its plane |
| `corpus/i895-helix-whole-faces` | feature | ops#895 | - | `integration` `f47f9d6683` | `62b7d9f1d7` (fork PR 517), 2026-11-22 | never (fork tests) |
| `fix/i895-helix-faces` | fix | ops#895 | - | `corpus/i895-helix-whole-faces` (fork PR 517) on `integration` `f47f9d6683` | `7290ced366` (fork PR 519), 2026-11-22 | never (fork fix): a helix has one face per profile edge, as Onshape's (ops#895) |
| `fix/i968-corner-arc-bridged-recess` | fix | ops#968 | - | integration | `32b8bf81e8` (fork PR 516), 2026-11-22 | never (fork fix): a rim fillet over a convex corner arc smaller than its radius builds again, OCCT's B-spline there not read as a bridged hole, and a bridge elsewhere on that rim still refused (ops#968) |
| `fix/i991-delete-part-sketches` | fix | ops#991 | - | `integration` `15903869d3` | `53aba2277b` (fork PR 522), 2026-11-22 | never (fork fix): a deleted part's sketches stay readable, judged at their own place |
| `fix/i963-loft-flat-side` | fix | ops#963 | - | `integration` `7290ced366` | `279e29e2b5` (fork PR 513), 2026-11-23 | never (fork fix): a conditioned loft's flat side is a plane, so refine merges it |
| `fix/i992-made-together-outside` | fix | ops#992 | - | `integration` `7290ced366` | `4f01351fbb` (fork PR 523), 2026-11-23 | never (fork fix): a Reapply up-to face made together with an earlier feature is outside, as 1.0.4 |
| `fix/roundonspline-delta-install` | fix | ops#962 | - | integration | `160bc445b0` (fork PR 527), 2026-11-23 | never (fork fix): the gen5 RoundOnSpline delta files are installed with the compat corpus |
| `fix/i962-notch-end-fillet` | fix | ops#962 | - | integration | `c052eb4918` (fork PR 512), 2026-11-23 | never (fork fix): a concave round that ends at a channel cut lower than its radius, trimmed by the groove and the channel's flat side as Onshape's (ops#962) |
| `fix/i950-rim-straight-bspline-wall` | fix | ops#950 | - | PR 512 `450b4bca38` (integration `279e29e2b5`) | `724b944f81` (fork PR 520), 2026-11-23 | never (fork fix): a rim wall's straight B-spline edge keeps the loop in the direct rim builder |
| `fix/i989-990-fillet-construction-retries` | fix | ops#989, ops#990 | - | `integration` `2c0e13cf0e` | `099549b9ef` (fork PR 521), 2026-11-23 | never (fork fix): a fillet's construction is asked with its wider scope after OCCT's invalid result, and after the feature's lost-material check refused OCCT's valid one |
| `fix/i1002-merge-ids` | fix | ops#1002 | - | `integration` `160bc445b0` | `2197d025e9` (fork PR 529), 2026-11-23 | never (fork fix): imported objects' new IDs stay above the file's own |
| `fix/i987-chamfer-ruled-edge` | fix | ops#987 | - | `integration` `2c0e13cf0e` | `2eb5c34b36` (fork PR 526), 2026-11-23 | never (fork fix): the exact construction builds a chamfer of a straight edge between a plane and a cylinder along it |
| `fix/i918-fillet-mitre-runon` | fix | ops#918 | - | `integration` `2eb5c34b36` | `02f036db52` (fork PR 525), 2026-11-23 | never (fork fix): a round whose line runs into the mitre of two earlier rounds runs on to their plane with a torus at its foot |
| `fix/i942-chamfer-varying-angle` | fix | ops#942 | - | `integration` `02f036db52` | `7f18318617` (fork PR 509), 2026-11-23 | never (fork fix): equal-distance chamfers along closed edges of varying angle as one rolling ball, as Onshape's (WidthAt, WidthPoints) |
| `fix/i999-end-on-tangent-wall` | fix | ops#999 | - | `integration` `4f01351fbb` | `ead68e0530` (fork PR 528), 2026-11-23 | never (fork fix): a round's construction tries again with elementary end and wall sheets' seams opposite their faces; OCCT's other errors from a dress-up maker ask the construction |
| `fix/i993-rim-countersink` | fix | ops#993 | - | integration | `18abf496bc` (fork PR 524), 2026-11-23 | never (fork fix): a round whose band crosses an opening in its face (countersink, hole, slot) is the plain round cut by the opening, built by the exact construction where OCCT's result bridges it or can't be made exact (ops#993) |
| `fix/i1009-chamfer-curved-end` | fix | ops#1009 | - | integration | `3b63554c5f` (fork PR 531), 2026-11-23 | never (fork fix): a straight chamfer between two planes that ends on a non-plane end face is built with the round's end form in a second pass after the ops#936 wedge, kept only where the run-on wedge past each end holds nothing of the part (ops#1009) |
| `fix/i978-literal-twin-count` | fix | ops#978 | - | integration | `e73fd31783` (fork PR 532), 2026-11-23 | never (fork fix): a twin place's duplicate count `<k>of<n>~<m>` stays literal when a file's names are read (ops#978) |
| `infra/superseded-106-107` | infra | ops#978 | - | integration | `57eba05e3e` (fork PR 533), 2026-11-24 | never (fork infra): the release check treats fork-1.0.6 and fork-1.0.7 as superseded (no build of 1.0.6 exists to save its generation) |
| `fix/i1005-mixed-smooth-edges` | fix | ops#1005 | - | integration | `fb899b363b` (fork PR 536), 2026-11-25 | never (fork fix): a fillet or chamfer drops a smooth (tangent) pick and refuses smooth-only selections as Onshape does; a chamfer holding a bent edge between two planes within 0.1 degree, together with other edges, fails (ops#1005) |
| `fix/i898-trimbywall-runon` | fix | ops#898, ops#1022 | - | integration | `3971b66962` (fork PR 534), 2026-11-25 | never (fork fix): a round past a narrow strip is cut by the wall's own continuation below the foot; with tangent propagation off a straight edge's run-out ends at a tangent end face instead of running on along the walls (ops#898, ops#1022) |
| `fix/i1020-mitre-angle` | fix | ops#1020 | - | `integration` `3971b66962` | `900f25cdd4` (fork PR 535), 2026-11-25 | never (fork fix): the mitre run-on corner at wall angles of 90 to 135 degrees, asked before OCCT, as Onshape's (RB8) |
| `fix/i1025-mitre-sphere` | fix | ops#1025, ops#1024 | - | `fix/i1020-mitre-angle` `7b882791ed` (stacked on fork PR 535) | `091421dbef` (fork PR 537), 2026-11-25 | never (fork fix): the mitre run-on corner from r = q, a sphere at r = q, as Onshape's (RB27) |
| `fix/i1028-concave-outline-runout` | fix | ops#1028 | - | open | `d7af7bcf81` (fork PR 539), 2026-11-25 | drop when upstream refuses a run-out into a concave outline corner |
| `infra/gen6-1125` | infra | ops#883 | - | `integration` `d7af7bcf81` | `8388e5e747` (fork PR 543), 2026-11-25 | never (fork corpus) |
| `fix/i1040-vertex-fillets` | fix | ops#1040 | - | `integration` `091421dbef` | `be7163b688` (fork PR 542), 2026-11-26 | never (fork fix): fillets and chamfers ending at a vertex of 4 edges behind a face (folds), fills run past their face over a face beyond ruled along its normal, decided exactly |
| `fix/i1027-overflow-tight-arc` | fix | ops#1027 | - | open | `959829cc91` (fork PR 538), 2026-11-26 | drop when upstream fails the overflow past a tight arc |
| `infra/i1049-forkrelease-15` | infra | ops#1049 | - | `integration` `d7af7bcf81` | `fd104faf25` (fork PR 544), 2026-11-26 | never (fork stamp) |
| `fix/i1039-upto-curved-face` | fix | ops#1039 | - | `integration` `fd104faf25` | `f5648d1e7f` (fork PR 540), 2026-11-26 | never (fork fix): up to a picked cylinder, cone or sphere face by the split against its full turn, each point to its first crossing; BRepFeat's own-base retry must reach the face |
| `fix/i1026-two-walls` | fix | ops#1026 | - | open | `24f9ac5566` (fork PR 541), 2026-11-26 | drop when upstream builds a dress-up past a strip under two walls |
| `fix/i1060-fix-twin-order` | fix | ops#1060 | - | open | `51fa2be4ed` (fork PR 547), 2026-11-26 | drop when `BRepTools_History` gives a split source's pieces in a repeatable order |
| `fix/i1051-fill-on-bspline-round` | fix | ops#1051 | - | open | `fb9f29e63a` (fork PR 546), 2026-11-26 | drop when upstream builds a lone round on its cylinder as one cylinder face |
| `fix/i1065-part-ends` | fix | ops#1065 | - | `integration` `8388e5e747` | `126ae57d81` (fork PR 548), 2026-11-26 | never (fork fix): a removing feature that takes its whole part ends it (PartEnded, shared with Delete part), confirmed by point classification; a feature that loses its part unconfirmed fails with the kernel's error |
| `fix/i1046-loft-tangent-runs` | fix | ops#1046 | - | open | `58861baeba` (fork PR 549), 2026-11-26 | never (fork fix): connected lofts with tangent joints match and merge as Onshape's |
| `fix/i1053-scoop-rim` | fix | ops#1053 | - | open | `0096eaa7c0` (fork PR 550), 2026-11-26 | drop when upstream's round under an overhang builds a free-form rim near a tangent line without fuzzy Booleans |
| `fix/i1079-pattern-after-end` | fix | ops#1079 | - | open | `8398037544` (fork PR 555), 2026-11-26 | dropped if upstream gains cross-Body patterns after a part end |
| `fix/i1071-loft-pairing` | fix | ops#1071 | - | open | `99059a9fc5` (fork PR 556), 2026-11-26 | never (fork fix): unconnected lofts with unequal vertex counts pair from Onshape's start pair |
| `fix/i1045-prism-preference` | fix | ops#1045 | - | open | `4ec0a989c8` (fork PR 554), 2026-11-26 | carries `fix/i1045-extruded-wall-coverage` (fork PR 553, closed): rounds of a straight edge on a wall extruded along it by the exact construction, then preferred to OCCT's; drop when upstream rounds a straight edge on an extruded wall as an exact cylinder |
| `fix/i1044-refine-cb` | fix | ops#1044 | - | open | `397c1b3e3b` (fork PR 552), 2026-11-26 | drop if upstream's refine merges reversed B-spline walls and updates every merged pair after sewing |
| `fix/i1073-solid-forward` | fix | ops#1073 | - | open | `955702c064` (fork PR 557), 2026-11-26 | never (fork fix): loft and pipe solids are Forward |
| `fix/i1040-vertex-k2` | fix | ops#1040, ops#898 | - | `integration` `955702c064` | `cfb4d152c4` (fork PR 551), 2026-11-26 | never (fork fix): fillets and chamfers at a vertex of 4 or 6 edges where the wall's face runs on below the floor straight down (C), a merged face rises behind the floor only past the tool's reach (D), or a groove's two cusp faces are pieces of the wall's plane (A); a straight edge's round whose end runs into material past its end face (L); a concave arc's cusp end against a plane end face (P) |
| `fix/i898-t` | fix | ops#898 | - | `integration` `cfb4d152c4` | `b1fc93d6b7` (fork PR 558), 2026-11-26 | never (fork fix): a round past its floor into two tangent-neighbour walls is cut by each wall's own continuation along its own foot; a face OCCT integrates thinner than its edges' tolerance is measured on a mesh |
| `fix/i1106-bspline-guard` | fix | ops#1106 | - | open | `e38329f918` (fork PR 559), 2026-11-26 | drop if upstream's refine checks its merged B-spline faces |
| `fix/i1103-pair-box` | fix | ops#1103 | - | open | `4a26dfa267` (fork PR 560), 2026-11-26 | never (fork fix): the shape check's pair parts use a box as outer wire |
| `fix/i1041-pattern-gap-close` | fix | ops#1041 | - | open | `4dafc72ea9` (fork PR 561), 2026-11-27 | never (fork fix): with Reapply on, a pattern's adding copy within 0.008375 of the part has the gap closed as Onshape does, or the pattern stops when it can't be closed exactly |
| `fix/i1114-corner-split` | fix | ops#1114 | - | open | `a41174e94e` (fork PR 562), 2026-11-27 | never (fork fix): an inside floor corner on a concave arc wall runs on when its section is in the material at the vertex (A); a fillet refused at a reflex corner with a circle splits into the corner's loops and the rest (B), as Onshape's DU6 |
| `fix/i1085-tangent-tip` | fix | ops#1085 | - | open | `6c0e0ca721` (fork PR 564), 2026-11-28 | never (fork fix): a round on a tangent tip ending in two pocket walls builds as Onshape's |
| `fix/i1086-pad-retry` | fix | ops#1086, ops#1101 | - | open | `96e64e083e` (fork PR 563), 2026-11-28 | dropped if upstream's OCCT fuses a column through an elbow's torus right |
| `fix/i1122-atrium-faces` | fix | ops#1122 | - | open | `bf2cbbb763` (fork PR 566), 2026-11-28 | drop if upstream's refine merges Forward pieces of one torus or sphere |
| `fix/i1120-seam-periodic` | fix | ops#1120 | - | open | `3f437693d7` (fork PR 565), 2026-11-28 | drop if upstream's refine builds a clamped closed B-spline group on a periodic surface |
| `fix/i1040-fold-reach` | fix | ops#1040 | - | open | `1e32c8b62f` (fork PR 567), 2026-11-28 | never (fork fix): a corner fold over a merged face behind the floor bounds it by the tool's own reach |
| `fix/i1144-plane-holes` | fix | ops#1144 | - | open | `a9c874a7a1` (fork PR 572), 2026-11-28 | drop if upstream's refine fixes a merged plane with many holes without the wire self-intersection search |
| `fix/i1106-point-faces` | fix | ops#1106 | - | open | `2a271184c4` (fork PR 571), 2026-11-28 | never (fork fix): a construction drops a face smaller than its one vertex's tolerance |
| `fix/i1043-thicken-skin` | fix | ops#1043 | - | open | `2cc9377ab4` (fork PR 573), 2026-11-28 | never (fork fix): a thickened bend's skin is one face, as Onshape's |
| `fix/i1051-refine-torus-sphere` | fix | ops#1051 | - | open | `8c29df13e0` (fork PR 569), 2026-11-28 | drop if upstream's refine merges torus and sphere pieces on the group's side |
| `fix/i1149-corpus-judging` | fix | ops#1149 | - | `integration` `8c29df13e0` | `7bc63f5f14` (fork PR 574), 2026-11-28 | never (fork tests) |
| `fix/i1038-runon-count` | fix | ops#1038 | - | open | `2a271184c4` (fork PR 568, merged through fork PR 571), 2026-11-29 | never (fork fix): the mitre run-ons count a corner's faces by images, and their reason reaches the user |
| `fix/i1040-nose-rim` | fix | ops#1040 | - | open | `2a271184c4` (fork PR 570, merged through fork PR 571), 2026-11-29 | never (fork fix): a fillet's foot arc touching its floor's rim builds as Onshape's, or refuses |
| `fix/i1139-runoff-points` | fix | ops#1139 | - | open | `d79ab0d1da` (fork PR 575), 2026-11-29 | never (fork fix): a concave dress-up whose strip overruns its face by microns onto a tangent round builds, as Onshape's |
| `fix/i1149-profile-join` | fix | ops#1149 | - | open | `b9ea381403` (fork PR 576), 2026-11-29 | drop if upstream joins a profile's edges on one curve before the prism |
| `fix/i1152-revolve-profile-join` | fix | ops#1152 | - | open | `0290bef5e9` (fork PR 578), 2026-11-29 | drop if upstream joins a profile's edges on one curve before the revolution |
| `fix/i1116-gap-bound` | fix | ops#1116 | - | open | `62b56986d6` (fork PR 577), 2026-11-29 | never (fork fix): the gap close of ops#1041 closes honest gaps beside slanted neighbours and on concave faces, and stops where the slab would chop a flare or refill a cut |
| `fix/i1160-open-sheet-split` | fix | ops#1160 | - | open | `612e033188` (fork PR 580), 2026-11-29 | drop if upstream splits a part by an open sheet and keeps each body's piece |
| `fix/i1091-loft-reseam` | fix | ops#1091 | - | open | `9a9eec90b2` (fork PR 581), 2026-11-29 | never (fork fix): a loft between two circles is one side face wherever their seams start, as Onshape's |
| `fix/i1145-topo-cache-copies` | fix | ops#1145 | - | open | `4de1f16530` (fork PR 582), 2026-11-29 | never (fork speed-up): copying a TopoShape and fetching a sub-shape build no throwaway caches; results unchanged |
| `fix/i1146-lost-tool-classifier` | fix | ops#1146 | - | open | `b4398c4e84` (fork PR 583), 2026-11-29 | never (fork speed-up): the ops#472 lost-tool check keeps one classifier per solid; answers unchanged |
| `fix/i1146-upto-box` | fix | ops#1146 | - | open | `0b98589a87` (fork PR 586), 2026-11-29 | never (fork speed-up): up to a face, the touch check skips the distance search when the boxes are apart; answers unchanged |
| `fix/i1167-uptonext-rule` | fix | ops#1167, ops#1168 | - | open | `8337aa4be8` (fork PR 584), 2026-11-29 | drop if upstream's up to next builds per region by what closes it, and a dropped cylinder cut is retried or refused |
| `fix/i1146-upto-reached` | fix | ops#1146 | - | open | `f1d09d26b2` (fork PR 588), 2026-11-29 | never (fork speed-up): the up-to-face equivalence probe uses the same box test before the distance search; answers unchanged |
| `fix/i1190-foot-arc-forms` | fix | ops#1190 | - | open | `1ef6ff4a82` (fork PR 587), 2026-11-29 | never (fork fix): a foot arc ending at its floor's rim is cause P's cusp end, not ops#1040 B's touch: built again as Onshape's |
| `fix/i1144-direct-planes` | fix | ops#1144 | - | open | `6fc27ad3df` (fork PR 579), 2026-11-29 | drop if upstream's refine builds merged planes without ShapeFix and whole-shell sewing |
| `fix/i1195-studio-common` | fix | ops#1195 | - | open | `c4a2457117` (fork PR 589), 2026-11-29 | fork-only (the studio-owner route) |
| `fix/i1195-join-check` | fix | ops#1195 | - | open | `a514119593` (fork PR 590), 2026-11-29 | fork-only (the studio-owner route) |
| `fix/i1157-insert-mini-fillet` | fix | ops#1157 | - | open | `fa38f2eb69` (fork PR 585), 2026-12-01 | drop if upstream's fillet ends a concave round on a wall opening's outline |
| `fix/i1040-notch-flare` | fix | ops#1040 | - | open | `adad8cbd6e` (fork PR 591), 2026-12-01 | drop if upstream's fillet ends a concave round on a flared groove's opening |
| `fix/i1202-notch-mouth` | fix | ops#1202 | - | open | `1fbe12d51d` (fork PR 594), 2026-12-01 | drop if upstream's fillet builds a rolling ball on spline walls |
| `fix/i1202-notch-mouth-a` | fix | ops#1202 | - | open | `863f306816` (fork PR 595), 2026-12-01 | drop if upstream's fillet builds a notch mouth's meeting rounds |
| `fix/i1045-notch-end-foot-ellipse` | fix | ops#1045 | - | open | `ba9ff5142c` (fork PR 597), 2026-12-01 | drop if upstream's fillet builds a round along an ellipse's foot and a notch end past a trimmed groove |
| `fix/i1208-pattern-sector-retry` | fix | ops#1208 | - | open | `8cf3a59840` (fork PR 598), 2026-12-01 | dropped if upstream's OCCT fuses a column through an elbow's torus right (with `fix/i1086-pad-retry`) |
| `fix/i1193-upto-sector-rung` | fix | ops#1193 | - | open | `fd8295de5a` (fork PR 599), 2026-12-01 | dropped if upstream's OCCT classifier places points beside a revolved face right (with `fix/i1167-uptonext-rule`) |
| `fix/i1220-f-reseat` | fix | ops#1220 | - | open | `94fadb3b99` (fork PR 600), 2026-12-01 | dropped if upstream's fillet merges a face past a wall's bounds into the wall |
| `fix/i1223-grade2` | fix | ops#1223 | - | `fix/i1220-f-reseat` `d4a43d5c5f` (fork PR 600) | `ecf942f9ab` (fork PR 601), 2026-12-01 | never (fork feature) |
| `fix/i898-c-notch-ends` | fix | ops#898 | - | open | `53649a8cc2` (fork PR 602), 2026-12-01 | drop if upstream's fillet builds a round ending at a swept groove's notch and at a flare that runs onto a corner round |
| `fix/i1051-c-chamfer-round` | fix | ops#1051 | - | open | `8aadfe96a7` (fork PR 603), 2026-12-01 | drop if upstream's chamfer keeps Onshape's two constant ranges along a rim over a round |
| `fix/i1223-refine-t` | fix | ops#1223 | - | `fix/i1223-grade2` `41fbff1477` (fork PR 601) | `e8a55b63ea` (fork PR 604), 2026-12-01 | never (fork feature) |
| `fix/i898-d-runon` | fix | ops#898 | - | open | `cc90f8bbc8` (fork PR 605), 2026-12-01 | drop if upstream's fillet runs a round on past its end face along a face that runs on |
| `fix/i898-e-mouth-end` | fix | ops#898 | - | open | `6d25318d53` (fork PR 606), 2026-12-01 | drop if upstream's fillet builds a V-notch mouth whose sides end under an overhanging face (E) |
| `fix/i1242-macos-known` | fix | ops#1242 | - | `integration` `94fadb3b99` | `bc1da649b0` (fork PR 610), 2026-12-01 | never (test list only) |
| `fix/i1259-ci-green` | fix | ops#1259 | - | `integration` `bc1da649b0` | `9ba7d771b7` (fork PR 629), 2026-12-01 | never (tests, test lists and CI only) |
| `fix/i1223-e1` | fix | ops#1223 | - | `fix/i1223-refine-t` `ba3629d1ae` (fork PR 604) | (fork PR 640, train 3) | never (fork feature) |
| `fix/i1223-otw-ridge` | fix | ops#1223 | - | `fix/i1223-e1` `18388b6192` (E1 PR) | (fork PR 640, train 3) | never (fork feature) |
| `fix/i1221-fillet-null-read` | fix | ops#1221 | - | open | (fork PR 640, train 3) | dropped if OCCT's ChFi3d stops reading a null pcurve in `PerformSetOfKGen` |
| `fix/i1245-overhang-copy` | fix | ops#1245 | - | `integration` via PR 610 `10a069a068` | (fork PR 640, train 3) | when ops#1053's route changes |
| `fix/i1244-thicken-tight` | fix | ops#1244 | - | `integration` via PR 610 `10a069a068` | (fork PR 640, train 3) | when Thicken's bend union changes |
| `fix/i1223-refine-m` | fix | ops#1223 | - | `fix/i1223-refine-t` `ba3629d1ae` (fork PR 604) | (fork PR 640, train 3) | never (fork feature) |
| `fix/i1239-pinch-fillet` | fix | ops#1239 | - | `fix/i1223-e1` `18388b6192` (fork PR 609) | (fork PR 640, train 3) | never (fork feature) |
| `fix/i1216-guard` | fix | ops#1216 | - | `integration` `bc1da649b0` | (fork PR 640, train 3) | when the chamfer's WidthAt guard changes |
| `fix/i1223-rblend` | fix | ops#1223 | - | `integration` `bc1da649b0` | (fork PR 640, train 4) | when OCCT's fillet stops cutting a walked blend at a wall's seam |
| `fix/i1223-refine-r` | fix | ops#1223 | - | `fix/i1223-refine-m` `b474bd253e` (fork PR 620) | (fork PR 640, train 4) | never (fork feature) |
| `fix/i1247-runon-contours` | fix | ops#1247 | - | `integration` `bc1da649b0` | (fork PR 640, train 4) | when ops#883's run-on construction changes |
| `fix/i1216-freeform` | fix | ops#1216 | PR 617 | `fix/i1216-guard` `bf55fdd81c` | (fork PR 640, train 4) | when a chamfer's rim on a free-form face changes |
| `fix/i1216-pieces` | fix | ops#1216 | PR 623 | `fix/i1216-freeform` `f36ae09150` | (fork PR 640, train 4) | when a chamfer's rim in pieces changes |
| `fix/i1246-chamfer-arc-runpast` | fix | ops#1246 | - | `integration` `bc1da649b0` | (fork PR 640, train 4) | when the fillet fallback stops consuming a face for a minor arc dressed wider than its sagitta |
| `ci/train-1204` | infra | ops#1217 | - | `integration` `9ba7d771b7` | `276033af12` (fork PR 640), 2026-12-02 | never (a train's merge branch; the topics' own rows say when each goes) |
| `infra/i1235-ci-pacing` | infra | ops#1235 | - | `integration` `94fadb3b99` | `029d0124ae` (fork PR 607), 2026-12-02 | never (fork CI) |
| `infra/merge-fork-2.0.0` | infra | ops#1338 | - | `integration` `029d0124ae` | `8e1f82d945` (fork PR 659), 2026-12-04 | never (release merge of fork-2.0.0, tag e2a1ddf23f) |
| `infra/gen7-fork-2.0.0` | infra | ops#1338 | - | `infra/merge-fork-2.0.0` `e89f527d1d` (fork PR 659) | `bec6f90267` (fork PR 660), 2026-12-05 | never (fork-2.0.0's compat generation) |
| `infra/417-moving-case` | infra | ops#417 | - | `infra/gen7-fork-2.0.0` `16adec177f` (fork PR 660) | `ba29d660ff` (fork PR 662), 2026-12-05 | with `infra/323-upgrade-check` (fork PR 661): a corpus case expectation |
| `infra/1340-mac-quarantine-note` | infra | ops#1340 | - | `integration` `bec6f90267` | `81b6242bc1` (fork PR 664), 2026-12-05 | when the macOS release builds are notarized (no quarantine verify at the first launch) |
| `fix/i1082-t2-volume` | fix | ops#1082 | - | `integration` `bec6f90267` | `9fb4ae5032` (fork PR 656), 2026-12-05 | when the sliver merge (ops#1082) leaves no open pcurve wires, so its merged faces integrate exactly |
| `fix/i1348-feature-panel-eye` | fix | ops#1348 | - | `integration` `bec6f90267` | `70f44793c6` (fork PR 663), 2026-12-05 | never (the fork's feature panel) |
| `fix/i1345-stored-index-candidate` | fix | ops#1345 | - | `integration` `bec6f90267` | `2448efc84b` (fork PR 665), 2026-12-05 | when the solver's break lists carry the hint of shape (a) |
| `fix/i1232-chamfer-cone-point` | fix | ops#1232 | - | `integration` `bec6f90267` | `56efa9f929` (fork PR 666), 2026-12-05 | when a class C chamfer's cone changes its semi-angle after its hole is redrawn (listed in the break, never picked) |
| `infra/323-upgrade-check` | infra | ops#323, ops#417 | - | integration (after fork PR 659) | `8ae107a558` (fork PR 661), 2026-12-05 | when `openDocuments`' end, `Document::restore`'s touch sites, or `CompatRecord`'s record change |
| `infra/323-e2-gui` | infra | ops#323 | - | `infra/323-upgrade-check` (fork PR 661) | `19f03c0d54` (fork PR 667), 2026-12-05 | when `Document::save`/`restore`, `Gui::Document::save`/`saveAll`, or `CompatCheck`'s reports change |
| `infra/train-c909-1-ledgers` | infra | ops#1217 | - | `cand/train-c909-1` `9b1c23e9d9` (train c909-1) | `de1d7929a0` (fork PR 670), 2026-12-06 | never (train c909-1's corpus ledgers) |
| `infra/1346-lint-harfbuzz` | infra | ops#1346 | - | `integration` `19f03c0d54` | `693170af8d` (fork PR 678), 2026-12-06 | when the Lint job's apt package list or SetupFreeType's dependencies change |
| `fix/i1349-save-time` | fix | ops#1349 | - | `integration` `bec6f90267` | `b5f60831b6` (fork PR 668), 2026-12-06 | binary shape entries by default; the recovery timer skips unmodified documents |
| `fix/i1334-tier1-same-source` | fix | ops#1334 | - | `integration` `19f03c0d54` | `67e6abb8af` (fork PR 681), 2026-12-06 | when tier 1's evidence check tells an identity code from the old element's itself |
| `infra/1369-cli-timeout` | infra | ops#1369 | - | `integration` `693170af8d` | `34d0fca6ce` (fork PR 685), 2026-12-06 | when the CLI test suite's run time or the job's cold-build time changes |
| `infra/1367-corpus-models` | infra | ops#1367 | - | `integration` `34d0fca6ce` | `44728f854f` (fork PR 684), 2026-12-06 | when a declared result change needs a new corpus model |
| `infra/1367-compat-timeout` | infra | ops#1367 | - | `integration` `34d0fca6ce` | `6facc69833` (fork PR 691), 2026-12-06 | when the compat gate's run time on CI or the desktop changes |
| `infra/1377-compat-names-type` | infra | ops#1377 | - | `integration` `44728f854f` | `35e20a071f` (fork PR 692), 2026-12-06 | when the compat record's fields or the delta file format change |
| `fix/i1098-kink-corner` | fix | ops#1098 | - | `integration` `bec6f90267` | `bf7fd8ba93` (fork PR 635), 2026-12-07 | never (fork feature) |
| `fix/i1136-vertex-mitre` | fix | ops#1136 | - | open | `f3c16e154e` (fork PR 646), 2026-12-07 | drop if upstream's fillet builds Onshape's crease at a vertex where two picked edges meet |
| `infra/1367-gen9` | infra | ops#1367, ops#1377 | - | `infra/1367-corpus-models` `d7634501e5` (fork PR 684) | `091d4d0600` (fork PR 688), 2026-12-07 | when a refusal's recorded before-state or the compat delta file format changes |
| `fix/i1334-ref-compat` | fix | ops#1334 | - | `integration` `67e6abb8af` | `5948dfd862` (fork PR 690), 2026-12-07 | drop if upstream's naming keeps unchanged elements' names when twins are added or removed |
| `fix/i1334-ref-classifier` | fix | ops#1334 | - | `integration` `67e6abb8af` (stacked on PR 690) | `a86363d826` (fork PR 693), 2026-12-07 | drop if upstream's naming stops giving a refine's remnant the merged element's name |
| `fix/i1334-solveroff-guess` | fix | ops#1334 | - | `integration` | `55ece6abf3` (fork PR 687), 2026-12-07 | drop if upstream's solver-off name guess gives each entry its own piece of a split element |
| `infra/1367-gen9b` | infra | ops#1367 | - | `infra/1367-gen9` `9d410a4924` (fork PR 688), with `integration` `f3c16e154e` | (fork PR 696) | when train B2's declared result changes need new or refreshed rows |
| `fix/i1334-remnant-multi` | fix | ops#1334 | - | `fix/i1334-ref-classifier` `60f1004b94` (fork PR 693) | (fork PR 695) | when B2's remnant check tells a split's pieces from a remnant's slivers itself |
| `cand/train-fgc-b2r2` | infra | ops#1217 | - | `integration` `55ece6abf3` | `c461eee86f` (fork PR 700), 2026-12-07 | never (train B2: 682, 671, 686, 673, 669, 683, 695, 696, 697) |
| `fix/i1303-framesquaredisk-corpus` | corpus | ops#1303, ops#1387 | - | `integration` `c461eee86f` | `e3840f668c` (fork PR 703), 2026-12-08 | never (fork corpus) |
| `fix/i1334-refine-lane` | fix | ops#1334, ops#1223, ops#1343, ops#1344 | - | `integration` | `c461eee86f` (fork PR 682 in fork PR 700), 2026-12-07 | never (fork feature) |
| `fix/i1303-refine-u` | fix | ops#1303 | - | `fix/i1334-refine-lane` (fork PR 682) | `c461eee86f` (fork PR 671 in fork PR 700), 2026-12-07 | never (fork feature) |
| `fix/i1303-refine-bspline-guard` | fix | ops#1303 | - | `fix/i1303-refine-u` `9be2aaae0b` (fork PR 671) | `c461eee86f` (fork PR 686 in fork PR 700), 2026-12-07 | never (fork feature) |
| `fix/i1303-site-l` | fix | ops#1303 | - | `fix/i1334-refine-lane` (fork PR 682) | `c461eee86f` (fork PR 673 in fork PR 700), 2026-12-07 | never (fork feature) |
| `fix/i1275-recut-l2` | fix | ops#1275 | - | `fix/i1334-refine-lane` `e37df123a8` (fork PR 622's restack) | `c461eee86f` (fork PR 669 in fork PR 700), 2026-12-07 | never (fork feature) |
| `fix/i1303-refine-split-pieces` | fix | ops#1303 | - | `fix/i1303-refine-u` `9be2aaae0b` (fork PR 671) | `c461eee86f` (fork PR 683 in fork PR 700), 2026-12-07 | never (fork feature) |
| `fix/i1378-merged-rederive` | fix | ops#1378 | - | `integration` `a86363d826` | `c461eee86f` (fork PR 697 in fork PR 700), 2026-12-07 | drop if upstream's naming keeps a merged element's references by itself |
| `cand/train-fgc-c` | infra | ops#1217 | - | `integration` `e3840f668c` | `fa8091ee98` (fork PR 705), 2026-12-10 | never (train C: 648, 674, 698, 701, 702, mark2) |
| `fix/i1392-gui-b0` | fix | ops#1392 | - | `integration` `fa8091ee98` | `1cb493f408` (fork PR 708), 2026-12-11 | never (fork GUI, notes/gui-overhaul-design.md) |
| `feat/i1397-gui-v3v4` | feat | ops#1397 | - | `integration` `fa8091ee98` | `ce10b684dc` (fork PR 709), 2026-12-11 | never (fork GUI, notes/gui-overhaul-design.md) |
| `feat/i1396-gui-v1` | feat | ops#1396 | - | `integration` `fa8091ee98` | `67735b0bae` (fork PR 707), 2026-12-11 | never (fork GUI, notes/gui-overhaul-design.md) |
| `feat/i1398-gui-v2` | feat | ops#1398 | - | `feat/i1396-gui-v1` `46e936a194` (fork PR 707) | `be82d65591` (fork PR 711), 2026-12-11 | never (fork GUI, notes/gui-overhaul-design.md) |
| `fix/i1406-mac-preselect` | fix | ops#1406 | - | `integration` `be82d65591` | `bb17bce25f` (fork PR 713), 2026-12-11 | never (fork test) |
| `feat/i1404-gui-gizmo` | feat | ops#1404 | - | `integration` `be82d65591` | `ad73dd18f4` (fork PR 712), 2026-12-13 | never (fork GUI, notes/gui-overhaul-design.md) |
| `feat/i1402-gui-v5` | feat | ops#1402 | - | `integration` `be82d65591` | `b4de7608f3` (fork PR 714), 2026-12-13 | never (fork GUI, notes/gui-overhaul-design.md) |
| `feat/i1411-gui-c4` | feat | ops#1411 | - | `integration` `b4de7608f3` | `eeef52e297` (fork PR 718), 2026-12-13 | never (fork GUI, notes/gui-overhaul-design.md) |
| `infra/forkrelease-17` | infra | ops#1400 | - | `integration` `bb17bce25f` | `25ee0af33d` (fork PR 716), 2026-12-14 | never (fork stamp) |
| `fix/i1409-getaxis-null` | fix | ops#1409 | - | `integration` `eeef52e297` | `7e69fc5f20` (fork PR 717), 2026-12-14 | never (fork fix) |
| `fix/i1418-extend-uaf` | fix | ops#1418 | - | `integration` `eeef52e297` | `bf0630223d` (fork PR 720), 2026-12-14 | never (fork GUI fix) |
| `fix/i1425-fillet-purge` | fix | ops#1425 | - | `integration` `eeef52e297` | `7e269fd591` (fork PR 721), 2026-12-14 | never (fork GUI fix) |
| `fix/i1215-logo-129` | fix | ops#1215 | - | `integration` `7e69fc5f20` | `154207baf7` (fork PR 723), 2026-12-14 | never (fork feature; the sliver merge's rule 5 for tilted walls, gated off by default) |
| `fix/i1428-refine-cocircular` | fix | ops#1428 | - | `integration` `eeef52e297` | `27d472534a` (fork PR 722), 2026-12-14 | never (fork feature) |
| `fix/i1432-refine-ring-tolerance` | fix | ops#1432 | - | `integration` `fc0a5f70b3` (PR 722's head, merged in 27d472534a) | `ee831bf973` (fork PR 724), 2026-12-14 | never (fork fix; the B-spline merge's tolerance check) |
| `fix/i-upgrade-check-speed` | fix | ops#1449 | - | `integration` `154207baf7` | `f7c7f72f61` (fork PR 726), 2026-12-14 | never (fork fix) |
| `fix/i1136-gypsum-24` | fix | ops#1431, ops#1136 | - | `integration` `f7c7f72f61` | `77a20034f0` (fork PR 727), 2026-12-15 | drop if upstream's fillet builds Onshape's creases around a ring of lofts that fan out; Corner2Part is on by default, `FREECAD_CH_C2P=off` turns it off |
| `feat/gui-oneshot` | feat | ops#1419 | - | `integration` `eeef52e297` | `ca75a1607d` (fork PR 725), 2026-12-15 | never (fork GUI, notes/gui-oneshot-design.md) |
| `fix/i1303-split-face-outline` | fix | ops#1303 | - | `integration` `77a20034f0` | `2df586f8c5` (fork PR 728), 2026-12-15 | never (fork feature) |
| `fix/i1419-release-18` | fix | ops#1419 | - | `integration` `2df586f8c5` | `faf22785b9` (fork PR 729), 2026-12-15 | never (fork stamp) |
| `fix/i1303-thicken-split-walls` | fix | ops#1303 | - | `integration` `2df586f8c5` | `9e4ec61016` (fork PR 730), 2026-12-16 | never (fork feature) |
| `fix/i1385-expression-edit` | fix | ops#1385 | - | `integration` `9e4ec61016` | `0eadf8059a` (fork PR 731), 2026-12-16 | never (fork feature) |
| `fix/i1464-arc-to-circle` | fix | ops#1464 | - | `integration` `0eadf8059a` | `8498462ea1` (fork PR 732), 2026-12-17 | never (fork feature) |
| `feat/i1303-fillet-contract-report` | feat | ops#1303 | - | `integration` `0eadf8059a` | `1ba3a52e55` (fork PR 734), 2026-12-17 | never (fork feature) |
| `fix/i1463-boolean-speed` | fix | ops#1463 | - | `integration` `1ba3a52e55` | `c589410c4a` (fork PR 733), 2026-12-18 | never (fork fix; the refine's spoiled check by `checkValid`, the result check skips input faces checked valid; `FREECAD_CH_VALID_INPUT_FACES=off\|verify`) |
| `fix/i1463-c2` | fix | ops#1463 | - | `integration` `c589410c4a` | `ea729343c8` (fork PR 735), 2026-12-18 | never (fork fix; kernel-9's by-parts check batches the holes clear of a planar face's outer wire in rectangles; counter `check.interiorHoles`) |
| `fix/i1464-rim-names` | fix | ops#1464 | - | `integration` `c589410c4a` | `afe7b78b46` (fork PR 736), 2026-12-19 | never (fork fix; an ordered twin group joined back into one edge is the old element joined again, and a closed edge's twin at the saved place is the old split's piece) |
| `fix/i1468-restore-rebound` | fix | ops#1468 | - | `integration` `ea729343c8` | `bffec4921d` (fork PR 737), 2026-12-19 | never (fork fix; a guessed reference keeps the elements it held before re-picks and an undo returns it there) |
| `fix/i1468-held-followups` | fix | ops#1468 | fork PR 737 | `integration` `ea729343c8` | `dfb44a96f4` (fork PR 738), 2026-12-19 | never (fork fix; split, retargeted and parked guesses keep what they held) |
| `fix/i1470-piece-witness` | fix | ops#1470 | - | `integration` `ea729343c8` | `81346e7567` (fork PR 739), 2026-12-19 | never (fork fix; a split keeps a piece whose witnesses an edit renamed) |
| `fix/i1453-tangent-held-point` | fix | ops#1453 | - | `integration` `afe7b78b46` | `423efa8e2c` (fork PR 742), 2026-12-19 | never (fork fix; an edge tangency at a held shared point goes to the solver as angle-via-point) |
| `fix/i1473-gui-suites` | fix | ops#1473 | - | `integration` `dfb44a96f4` | `89e4ab6a7b` (fork PR 751), 2026-12-20 | never (fork GUI fix; the face pattern dialog's OK or Cancel right after a change no longer hangs; an elided preview warning goes with its dialog; stale GUI tests updated) |
| `fix/i1477-transformed-reject-timer` | fix | ops#1477 | - | `fix/i1473-gui-suites` `95f4676603` | `afeb6bf405` (fork PR 754), 2026-12-20 | never (fork GUI fix; Cancel right after a change in a pattern dialog drops its pending update first) |
| `fix/i1434-dialog-open-speed` | fix | ops#1434 | - | `integration` `afe7b78b46` | `9ec35e8caf` (fork PR 744), 2026-12-20 | never (fork GUI speed-up: a dialog's open and Cancel move only the bar's row in the Features list; the card tidies with one walk) |
| `fix/i1464-rim-order` | fix | ops#1464 | fork PR 736 | `fix/i1464-rim-names` `091278bb6f` | `6d84277068` (fork PR 740), 2026-12-21 | never (fork tests: the ribbed-rim cases break loud until ops#1472) |
| `fix/i1472-pick-neighbours` | fix | ops#1472 | fork PR 740 | `fix/i1464-rim-order` `66e869bcac` | `273358b016` (fork PR 745), 2026-12-21 | never (fork tests: the ribbed-rim cases resolve warned) |
| `fix/i1385-keep-name` | fix | ops#1385 | - | `integration` `ea729343c8` | `5c141f641f` (fork PR 743), 2026-12-21 | never (fork fix; a migration's pass-through refusal keeps the reference's saved name) |
| `fix/i1303-dressup-postcondition` | fix | ops#1303 | - | `integration` `81346e7567` | `0fe809be4f` (fork PR 748), 2026-12-21 | never (fork fix; the dress-up contract judges PD Fillet's late routes, report-only) |
| `fix/i1463-scoped-ref-update` | fix | ops#1463 | - | `integration` `bffec4921d` | `6213028cf8` (fork PR 747), 2026-12-21 | never (fork fix; the end-of-open reference update takes only the opened documents' references, and a reference whose Link path broke waits for the next attach) |
| `fix/i1471-fillet-touch` | fix | ops#1471 | - | `integration` `ea729343c8` | `90c639ee21` (fork PR 741), 2026-12-21 | never (fork fix; a dress-up's touch always has its vertex) |
| `fix/i1471-canonical-names` | fix | ops#1471 | - | `fix/i1471-fillet-touch` `a78698ad28` | `080e59d652` (fork PR 749), 2026-12-21 | never (fork fix; one set of names across a fillet's touch) |
| `cand/train5-2485066d` | infra | ops#1303 | - | `integration` `5c141f641f` | `85a88f09c7` (fork PR 761), 2026-12-21 | never (train 5: 746, 752, 753, 760 after 745, 743, 748, 747, 741, 749) |
| `infra/train5-ledgers` | infra | ops#1303 | - | `cand/train5-2485066d` `258aa80f67` (train 5) | `1a730cccfb` (fork PR 765), 2026-12-21 | never (train 5's corpus ledgers) |
| `cand/train6-98ef2d1a` | infra | ops#1303 | - | `integration` `1a730cccfb` | `c0087a663d` (fork PR 768), 2026-12-21 | never (train 6: 759, 767 after train 5) |
| `test/i1455-edit-sweep` | test | ops#1455 | - | `integration` `423efa8e2c` | `85a88f09c7` (fork PR 746, via fork PR 761), 2026-12-21 | never (fork tests: designed sketches swept through edits) |
| `fix/i1455-reflection-term` | fix | ops#1455 | - | `integration` `70bb57f7cb` | `85a88f09c7` (fork PR 752, via fork PR 761), 2026-12-21 | never (fork fix; a moved source decides the side of a signed constraint on its external) |
| `fix/i1455-lineage-in-file` | fix | ops#1455 | - | `fix/i1455-reflection-term` `6b1573a474` | `85a88f09c7` (fork PR 753, via fork PR 761), 2026-12-21 | never (fork fix; each trusted external link's lineage is saved in the file) |
| `fix/i1479-line-shape-cache` | fix | ops#1479 | - | `integration` `9ec35e8caf` | `85a88f09c7` (fork PR 760, via fork PR 761), 2026-12-21 | never (fork fix of a pre-existing defect: one cached edge for every App::Line made the first line read in a session give its direction to every other) |
| `fix/i1303-gap-close-speed` | fix | ops#1303 | - | `integration` `9ec35e8caf` | `c0087a663d` (fork PR 759, via fork PR 768), 2026-12-21 | never (fork-only code: ops#1041's gap closing leaves a buried copy face before the classifier and builds its cuts without the validity check; same results, 2.6x faster on a part of 14,900 faces) |
| `fix/i1471-delta-8b` | fix | ops#1471 | - | `fix/i1471-canonical-names` `38a9f1f850` (fork PR 749) | `c0087a663d` (fork PR 767, via fork PR 768), 2026-12-21 | never (a compat record line for fork PR 749) |
| `infra/fork-rows-train56` | infra | ops#1303 | - | `integration` `c0087a663d` | `a5e77c5d68` (fork PR 771), 2026-12-21 | never (FORK.md rows only) |
| `fix/i1303-boolean-040-speed` | fix | ops#1303 | - | `integration` `6d84277068` | `d51b901c51` (fork PR 770), 2026-12-21 | never (fork fix; kernel-9's by-parts check shares parts between crossing hole pairs, keeps the face's hole order in a batch and remembers a face checked valid by its state; `FREECAD_CH_CHECK_GROUPING=old|verify`, `FREECAD_CH_CHECKED_FACES=off`; step `scope.countedCpu`) |
| `fix/i1303-pipe-mitre-join` | fix | ops#1303 | - | `integration` `9ec35e8caf` | `c1ac11480f` (fork PR 763), 2026-12-21 | never (fork fix; a throw in the exact mitre attempt takes the retry) |
| `fix/i1471-band` | fix | ops#1471 | - | `integration` `c0087a663d` | `e803ce2fed` (fork PR 769), 2026-12-21 | never (fork fix; the touch limit: a dress-up band tangent to a hole within tolerance builds; a picked edge the sketcher splits keeps both pieces) |
| `fix/i1455-4a` | fix | ops#1455 | - | `integration` `c0087a663d` | `cd9ca585a0` (fork PR 775), 2026-12-21 | never (fork fix; Trim keeps a dimension on a cut-away end on that end's surviving partner, re-ties a joint, reports what it releases) |
| `fix/i1471-seq-round` | fix | ops#1471 | - | `integration` `cd9ca585a0` | `8b5630f2c8` (fork PR 781), 2026-12-22 | never (fork fix; a fillet on a generated edge split into pieces told apart by their ends takes the pieces; a round runs over an earlier round that falls away past its tangent edge) |
| `fix/i1303-040-speed2` | fix | ops#1303 | - | `integration` `cd9ca585a0` | `8b8b4ffb02` (fork PR 778), 2026-12-22 | never (fork fix; kernel-9's by-parts check of a planar face reads a private copy whose edges carry their curve on the plane, projected once; the face itself is only read; `FREECAD_CH_CHECK_PCURVES=off|verify`) |
| `fix/i1455-diagnosis-in-context` | fix | ops#1455 | - | `fix/i1455-lineage-in-file` `72011f81e2` | `3dc92e10fa` (fork PR 755), 2026-12-22 | never (fork fix; a repeated constraint that holds stays quiet, and the constraints that block a solve are shown in context in the list and the view) |
| `fix/i1455-saddle-start` | fix | ops#1455 | - | `fix/i1455-diagnosis-in-context` `0ea319c624` | `8829dfc995` (fork PR 782), 2026-12-22 | never (fork fix; a Parallel or Perpendicular drawn at the other right angle is solved from a turned start, not left out as a conflict) |
| `fix/i1381-face-local-edge` | fix | ops#1381 | - | `integration` `d51b901c51` | `bf4cf79c17` (fork PR 750), 2026-12-22 | never (fork fix; an Assembly Face + Edge pick names the part's edge, so it survives a renumbering; a joint saved before keeps its face-local index and converts at its first recompute) |
| `fix/i1303-turned-mitre` | fix | ops#1303 | - | `integration` (via PRs 763, 772) | `d018394c34` (fork PR 776), 2026-12-23 | never (fork fix; a slid profile's turned end section is mitred, as Onshape) |
| `fix/i1303-slid-profile` | fix | ops#1303 | - | `integration` `c1ac11480f` | `d018394c34` (fork PR 772, merged with fork PR 776), 2026-12-23 | never (fork fix; a profile slid behind an arc's start is carried rigidly, as Onshape) |
| `infra/fork-row-772` | infra | ops#1303 | - | `integration` `d018394c34` | `05c18e205f` (fork PR 789), 2026-12-23 | never (FORK.md rows only) |
| `fix/i1355-g2-sibling-picks` | fix | ops#1355 | - | `integration` `cd9ca585a0` | `68347978e4` (fork PR 672), 2026-12-23 | a deleted sketch entity's element is never re-bound to a sibling that was there before (Onshape RB307); a fillet's or chamfer's face still follows it |
| `fix/i1395-sketch-edit-modified` | fix | ops#1395 | - | `integration` `bffec4921d` | `b2071fab04` (fork PR 783), 2026-12-23 | never (fork fix; entering and leaving a sketch with no edit, or OK on an unchanged Boolean, leaves a saved document unmodified and untouched) |
| `fix/i1385-mitre-witness` | fix | ops#1385 | - | `integration` `cd9ca585a0` | `34c7ed26f0` (fork PR 774), 2026-12-23 | never (fork fix; on a forced naming migration a fillet's mitre-tied votes give way when a witness rebuild matches the saved fillet) |
| `fix/i1303-testpipe-expectations` | fix | ops#1303 | - | `integration` `79c7246510` | `4a32756a77` (fork PR 764), 2026-12-23 | never (fork test fix; TestPipe's kink sweeps expect Onshape's face counts) |
| `fix/i1303-fillet-common-skip` | fix | ops#1303 | - | `integration` `3dc92e10fa` | `5165f22ca9` (fork PR 788), 2026-12-24 | never (fork fix; the construction's overlap tests skip the Boolean with the base for a common part of two tools that has no face, and the coverage split reads the edges of each result once when it matches edges by their points; counters `fillet.overlapCommonSkipped`, `fillet.split.edgeByPoints`) |
| `fix/i1303-gapprobe-planecurves` | fix | ops#1303 | - | `fix/i1303-fillet-common-skip` (fork PR 788) | `eb4aed67e4` (fork PR 790), 2026-12-24 | never (fork fix; the pattern's gap probe casts its rays at a private copy of each plane face whose curves on the plane are stored once, PR 778's copy now exported as `Part::KernelBudget::withPlaneCurves`; `FREECAD_CH_GAP_PCURVES=off\|verify`; counters `gap.planeCurvesCopies`, `gap.planeCurvesStored`, `gap.planeCurvesKept`, `gap.planeCurvesVerified`) |
| `fix/copy-missing-ref-1489` | fix | ops#1489 | - | `integration` `d018394c34` | `54dcdbf09c` (fork PR 791), 2026-12-24 | never (fork fix; a reference that is missing when its objects are copied into another document keeps its mapped name, with the copies' IDs, so the copy recovers as its source does once the element is back) |
| `infra/forkrelease-19` | infra | ops#1303 | - | `integration` `05c18e205f` | `be16d04cb4` (fork PR 792), 2026-12-24 | never (fork stamp; fork-2.4.0's registry entries) |
| `perf/i1303-toposhapecache-vector` | perf | ops#1303 | - | `integration` `b2071fab04` | `750f2eab58` (fork PR 795), 2026-12-24 | never (fork perf; TopoShapeCache drops its unread topoShapes vector) |
| `fix/i1471-f081` | fix | ops#1471 | - | `integration` `cd9ca585a0` | `f0197e54a5` (fork PR 786), 2026-12-24 | never (fork fix; a hollow arc nudged off its tangent runs on) |
| `fix/i1493-f138-classifier-speed` | fix | ops#1493 | - | `integration` | `322d25ccf9` (fork PR 803), 2026-12-24 | never (fork fix; gap closing's rule 3 line b asks an edge's samples of `state`'s line first, then the reach, and the solid classifier for the samples left open only where the reach would exclude; `FREECAD_CH_GAP_LINEB=old`; counters `gap.seatedSkipped`, `gap.seatedAsked`) |
| `fix/i1485-touch-refusal` | fix | ops#1485 | - | `integration` `cd9ca585a0` | `efb5886ff2` (fork PR 784), 2026-12-24 | never (fork fix; where only PR 749's touch cut makes OCCT's fillet or chamfer valid, the invalid route's refusal checks run, and an untaken result is kept with a warning only in the outermost dress-up) |
| `fix/i1493-limit-not-checked` | fix | ops#1493 | - | `integration` `4a32756a77` | `9fc8b05d48` (fork PR 799), 2026-12-24 | never (fork fix; the check at an open reports a time-limit stop as not checked, with no legacy copy) |
| `fix/i1303-delete-lock-lookups` | fix | ops#1303 | - | `integration` | `c53f5132df` (fork PR 802), 2026-12-24 | never (fork fix; the delete-lock check answers each Body lookup once per question in a scope, finds a feature's Body through its in-list, skips a stale preview's repeat ask, and reads each history row's key once) |
| `fix/sketch-false-conflict-1455` | fix | ops#1455 | - | `integration` `54dcdbf09c` | `ced13dd207` (fork PR 801), 2026-12-24 | never (fork fix; a partly dependent constraint is not left out whole in the diagnosis trial, so a solvable sketch is not called conflicting) |
| `fix/i1497-lone-crossing-sides` | fix | ops#1497 | - | `integration` `f0197e54a5` | `29c95f85fa` (fork PR 805), 2026-12-26 | never (fork fix; a moved lone crossing keeps its name, warned, when its edge directions are the saved ones) |
| `fix/i1496-fillet-tolerance` | fix | ops#1496 | - | `integration` `771aa5cb4c` | `518c927d77` (fork PR 806), 2026-12-27 | never (fork fix; the round under an overhang is the fork's own construction: it refuses a result with a blown-up edge or vertex tolerance, and the constructions read the run's cancel; the contract's verdict, also the fork's own, reuses the feature's check) |
| `fix/i1455-b2-redundancy-by-equation` | fix | ops#1455 | - | `integration` `29c95f85fa` | `fc5c2235bb` (fork PR 807), 2026-12-27 | never (fork fix; a solution that misses the repeats' bar is diagnosed again by equation and solved again) |
| `fix/i1491-retry-after-recompute` | fix | ops#1491 | - | `integration` `29c95f85fa` | `1894a03482` (fork PR 812), 2026-12-27 | never (fork fix; goes if a dress-up's result stops depending on the last digits of a base read from the file) |
| `fix/i1455-external-saddle-guard` | fix | ops#1455 | - | `fix/i1455-b2-redundancy-by-equation` `bdb2cda50f` | `41b32109ab` (fork PR 811), 2026-12-27 | never (fork fix; a line held to an external edge at the exact other right angle is solved around with the warning, as in 2.4.0, not turned) |
| `cand/fillet9` | fix | ops#1254 | - | `integration` `29c95f85fa` | (fork PR 810, via fork PR 822; holds PRs 785 and 787) | never (fork fix; a round under an overhang leaves out the cut's solids that hold the round and cuts again with a fuzzy value; the overhang route is the fork's own) |
| `fix/i1471-f047` | fix | ops#1471 | - | `integration` `e135d88ed3` | (fork PR 779, via fork PR 822) | never (fork fix; a curved end face's surface trims the tools of the tangent edges it runs on into; the notch mouth template's shape tests don't replace the construction's reason) |
| `fix/i1471-f047-onward` | fix | ops#1471 | - | `fix/i1471-f047` `4c3028de93` | (fork PR 780, via fork PR 822) | never (fork fix; an end face's bounded surface ending inside the next tangent tool's cusp passes under the volume tolerance) |
| `fix/i1471-f081-lens` | fix | ops#1471 | - | `integration` `f0197e54a5` | (fork PR 808, via fork PR 822) | never (fork fix; a round whose end reaches a wall it only grazes, below sin 1e-2 at the chain end, ends on the other plane there, through OCCT's round or the ball's own round under the overhang) |
| `fix/i1455-twin-corner-retry` | fix | ops#1455 | - | `fix/i1455-b2-redundancy-by-equation` `bdb2cda50f` | (fork PR 814, via fork PR 822) | never (fork fix; an edit keeps a profile corner closed when its mirrored twin is tied) |
| `fix/i1455-retry-after-failed-solve` | fix | ops#1455 | - | `fix/i1455-twin-corner-retry` `0675dd95d7` | (fork PR 818, via fork PR 822) | never (fork fix; the retry by equation also runs after a first solve that failed) |
| `fix/i1455-saddle-direction` | fix | ops#1455, ops#1486 | - | `fix/i1455-external-saddle-guard` `95ea4f5ae6` | (fork PR 817, via fork PR 822) | never (fork fix; a line drawn at the exact wrong right angle turns to Onshape's side, and follows a Pad's or Pocket's edge) |
| `fix/i1303-open-reference-update` | fix | ops#1303 | - | `integration` `29c95f85fa` | (fork PR 816, via fork PR 822) | never (fork speed fix; one twin index, box and record parse per reference solve) |
| `cand/train8` | infra | ops#1303 | - | `integration` `41b32109ab` | `8165f145a7` (fork PR 822), 2026-12-27 | never (train 8: 810, 779, 780, 808, 814, 816, 818, 817) |
| `infra/1455-kept-piece-cases` | test | ops#1455 | - | `integration` `41b32109ab` | `6018184de6` (fork PR 821), 2026-12-27 | never (fork tests: six cases expect the whole edge for a kept piece once the edge is one again) |
| `fix/i1515-repeats-link` | fix | ops#1515 | - | `cand/train8` `a3b7141994` | (fork PR 831, via fork PR 830) | never (fork fix; the repeated-constraints link in the Onshape-style card) |
| `fix/i1455-repeats-messages` | fix | ops#1455 | - | `fix/i1515-repeats-link` `4a4ad5529d` | (fork PR 832, via fork PR 830) | never (fork fix; messages about repeated and conflicting constraints are right and appear once; a double-click ends a chain of lines) |
| `fix/i1517-stopped-check` | fix | ops#1517 | - | `fix/i1455-repeats-messages` `377f1caae7` | (fork PR 833, via fork PR 830) | never (fork fix; a stopped upgrade check is not "same", and a save keeps the older file first) |
| `fix/i1518-recompute-key` | fix | ops#1518 | - | `fix/i1517-stopped-check` `c343f61e85` | (fork PR 834, via fork PR 830) | never (fork fix; Ctrl+Shift+R works in the FreeCAD-CH window) |
| `feat/i1455-slice1` | feat | ops#1455 | - | `fix/i1518-recompute-key` `67797d0d55` | (fork PR 835, via fork PR 830) | never (fork feature; hovering and editing a large sketch recomputes and shades it once per change) |
| `fix/i1520-check-survives` | fix | ops#1520, ops#1521 | - | `feat/i1455-slice1` `e9dc276a94` | (fork PR 836, via fork PR 830) | never (fork fix; the upgrade check survives an object it can't read; a drawing's line formats and cosmetics are not freed twice) |
| `fix/i1455-trim-orphan-point` | fix | ops#1455 | - | `integration` `29c95f85fa` | (fork PR 809, via fork PR 830) | never (fork fix; what sat on an end that Trim cuts away stays, on a point of the trimmed curve's line or arc) |
| `fix/i1455-fillet-corner-point` | fix | ops#1455 | - | `fix/i1455-trim-orphan-point` `53ec99ed43` | (fork PR 815, via fork PR 830) | never (fork fix; what sat on a corner that a sketch fillet cuts away stays, on a point of both curves) |
| `fix/i1455-l3-cut-rejoin` | fix | ops#1455 | - | `integration` `41b32109ab` | (fork PR 820, via fork PR 830; holds PR 821) | never (fork fix; a reference to a piece of a cut edge takes the whole edge when the pieces join again) |
| `fix/i1456-dressup-preview` | fix | ops#1456 | - | `integration` `41b32109ab` | (fork PR 824, via fork PR 830) | never (fork fix: studio features are the fork's) |
| `cand/train9` | infra | ops#1455 | - | `cand/train8` `6cd3db9fee` (fork PR 822) | `dc5862e7d1` (fork PR 830), 2026-12-27 | never (train 9: 831, 832, 833, 834, 835, 836, 809, 815, 820, 821, 824) |
| `fix/i1303-save-on-workers` | fix | ops#1303 | - | `integration` `41b32109ab`, on `fix/i1303-open-reference-update` | (fork PR 826) | never (fork speed fix; shapes saved on worker threads) |
| `fix/i1303-members-on-workers` | fix | ops#1303 | - | `fix/i1303-save-on-workers` `4c23139ff8` | (fork PR 827) | never (fork speed fix; shapes opened on worker threads) |
| `fix/i1525-withheld-constraints` | fix | ops#1525 | - | `fix/i1455-trim-edit-zero-length` `a333d467ec` | (fork PR 839) | when upstream no longer writes a flagged list back |
| `fix/i1457-shown-after-delete` | fix | ops#1457 | - | `integration` `41b32109ab` | (fork PR 823) | never (fork fix: studio features are the fork's) |
| `fix/i1454-nearest-origin-plane` | fix | ops#1454 | - | `integration` `41b32109ab` | (fork PR 825) | when the origin planes are no longer picked on top |
| `feat/i1455-newcomer-lines` | feat | ops#1455 | - | `feat/i1455-slice1` `e9dc276a94` | (fork PR 829) | never (fork feature; a constraint added by hand to lines moves the line Onshape moves) |
| `feat/i1455-newcomer-circles` | feat | ops#1455 | - | `feat/i1455-newcomer-lines` `b7d96121e6` | (fork PR 837) | never (fork feature; a constraint added by hand to circles and points moves the one Onshape moves) |
| `feat/i1455-newcomer-angle` | feat | ops#1455 | - | `feat/i1455-newcomer-circles` `709040a326` | (fork PR 838) | never (fork feature; the first value of a new angle turns the later line about the crossing) |
| `fix/i1303-contract-measure-speed` | fix | ops#1303 | - | `cand/train9` `a333d467ec` | (fork PR 841) | never (fork speed fix; the contract's measure is the fork's own) |
| `fix/i1455-quiet-picks` | fix | ops#1455 | - | `cand/train9` `a333d467ec` | (fork PR 842) | never (fork fix; a wrong or repeated pick, and a cut, say nothing loud) |
| `fix/i1523-edge-through-zero` | fix | ops#1523 | - | `cand/train9` `a333d467ec` | (fork PR 843) | never (fork fix; a line with an Angle keeps its length when a changed dimension would turn it round) |
| `cand/train10` | infra | ops#1303 | - | `cand/train9` `a333d467ec` (fork PR 830) | `40268b0b53` (fork PR 844), 2026-12-27 | never (train 10: 823, 825, 826, 827, 829, 837, 838, 839, 841, 842, 843) |
| `infra/i1535-ci-by-hand` | infra | ops#1535 | - | `integration` `40268b0b53` | `6d2bcaa705` (fork PR 856), 2026-12-27 | never (fork CI) |
| `fix/i1527-check-in-place` | fix | ops#1527 | - | `cand/train10` `6968c97033` | `90cc460493` (fork PR 849), 2026-12-27 | never (fork fix; the upgrade check compares a shape first drawn while its file opens, and never says "same" of one it could not compare) |
| `fix/i1471-overhang-cut-surplus` | fix | ops#1471 | - | `cand/train10` `6968c97033` | (fork PR 848) | never (fork fix; the fallback's trims are the fork's own: a lip's round beside a corner, a false "fills a recess", the last rounds under an overhang) |
| `fix/i1455-region-grown-pick` | fix | ops#1455 | - | `cand/train10` `6968c97033` | (fork PR 828) | never (fork fix; an edge on a pad's cap keeps its reference when the sketch region gains an edge) |
| `fix/i1455-piece-border` | fix | ops#1455 | - | fork PR 828 | (fork PR 847) | never (fork fix; a sketch keeps its piece of a cut edge when the border to the next piece moves into it) |
| `fix/i1512-moved-reference` | fix | ops#1512 | - | `cand/train10` `6968c97033` | (fork PR 846) | never (taken out again, ops#1512: Onshape takes the place nearest the drawing) |
| `fix/i1455-first-order-check` | fix | ops#1455 | - | `cand/train10` `6968c97033` | (fork PR 848) | never (fork fix; a changed dimension skips the trial solve of dimensions that plainly contradict each other) |
| `fix/i1460-orphan-alias` | fix | ops#1506 | - | `cand/train10` `6968c97033` | (fork PR 848) | never (taken out again, ops#1506: after two edits in a row a reference could go to a neighbouring face without a warning; its return is ops#1545) |
| `fix/i1471-kink-on-1460` | fix | ops#1471 | - | `cand/train10` `6968c97033` | (fork PR 848) | never (fork fix; the exact construction over a slight corner is the fork's own: asked again with the wider scope when the plain request refuses) |
| `infra/1512-quiet-flip-cases` | test | ops#1510, ops#1512 | - | `cand/train10` `6968c97033` | (fork PR 845) | never (fork tests: ten cases of figures that may flip quietly) |
| `cand/train11` | infra | ops#1455 | - | `cand/train10` `6968c97033` (fork PR 844) | (fork PR 848) | never (train 11: 828, 845, 846, 847, and the parts without a PR of their own: ops#1471, ops#1455) |
| `fix/i1455-dependent-together` | fix | ops#1455 | - | `cand/train11` `553238fb2b` (fork PR 848) | - | never (fork fix; equations that are dependent only as drawn are solved together before the sketch is called a conflict) |
| `fix/i1303-restore-one-setup` | fix | ops#1303 | - | `cand/train11` `553238fb2b` | (fork PR 853) | never (fork fix; an open sets a sketch's solver up once) |
| `fix/i1471-tangent-at-held-point` | fix | ops#1471 | - | `cand/train11` `553238fb2b` | (fork PR 857) | never (fork fix; a tangency held at an outside point is solved at that point) |
| `fix/i1524-pivot-search` | fix | ops#1524 | - | `cand/train11` `553238fb2b` | (fork PR 840) | never (fork fix; the solver's pivot search without a branch in its inner loop, the same numbers) |
| `fix/i1529-viewprovider-object-null` | fix | ops#1529 | - | `cand/train11` `553238fb2b` | (fork PR 851) | never (fork fix; `vp.Object` and a link's `DraggingPlacement` with nothing behind them no longer crash) |
| `fix/i1528-frozen-objects` | fix | ops#1528 | - | `cand/train11` `553238fb2b` | (fork PR 857) | never (fork fix; the upgrade check names a frozen object as not recomputed) |
| `fix/i1526-shapedigests-stack` | fix | ops#1526 | - | `cand/train11` `553238fb2b` | (fork PR 850) | never (fork fix; `shapeDigests` and `shapeMeasures` on threads with a worker's stack) |
| `fix/i1455-trim-retry-state` | fix | ops#1455 | - | `cand/train11` `553238fb2b` | (fork PR 852) | never (fork fix; a refused solve leaves no values behind) |
| `cand/train12` | infra | ops#1303 | - | `cand/train11` `553238fb2b` (fork PR 848) | (fork PR 857) | never (train 12: 840, 850, 851, 852, 853, and the parts without a PR of their own: ops#1455, ops#1471, ops#1528) |
| `fix/i1509-carried-start` | fix | ops#1509 | - | `cand/train12` `61ec279c1d` | (fork PR 819) | never (fork fix; a sketch whose references all turn by 60 degrees or more turns with them, except one with a figure at a distance straight from a reference's point) |
| `fix/i1471-held-arc-half-turn` | fix | ops#1471 | - | `cand/train12` `647601635e` | - | never (fork fix; an arc held at a point may grow past a half turn) |
| `cand/train13` | infra | ops#1303 | - | `cand/train12` `647601635e` (fork PR 857) | `50bb5783a4` (fork PR 863), 2026-12-28 | never (train 13: 819, and the parts without a PR of their own: ops#1471; the steps of ops#1512 and ops#1506 taken out) |
| `infra/i1560-older-file-records` | test | ops#1560 | - | `integration` `50bb5783a4` | `d1cde94a33` (fork PR 870), 2026-12-28 | never (fork tests: an older file is made from version 13 records too) |
| `fix/i1447-gui-gaps` | fix | ops#1447 | - | `integration` `b2071fab04` | (fork PR 796) | never (fork fix; one-shot GUI port gaps: a skip dot's click selects nothing under it, a popup's focus-back keeps the field its choice armed, the GIL in PythonGroupCommand, the card opens a folded first box) |
| `feat/i1442-gui-g2` | feat | ops#1442 | - | `integration` `4a32756a77` | (fork PR 797) | never (fork GUI; card forms: Extrude, Fillet and Chamfer in Onshape's row order with a Direction gate) |
| `fix/i1492-sketcher-cutoffs` | fix | ops#1492 | - | `integration` `4a32756a77` | (fork PR 798) | never (fork test fix; the Sketcher card forms' width checks skip when Qt has no fonts, and Validate Sketch's gets its own test) |
| `fix/i1303-gui-open-mesh-defer` | fix | ops#1303 | - | `integration` `750f2eab58` | (fork PR 804) | never (fork fix; a Boolean meshes its tools display only when it can be seen; a Link forces a claimed child to mesh only once the child is shown or a non-child snapshot needs it, so a through-all length made at an open follows the exact shape's box as in the console; `PartGui.coinGeometryBuildCount()`) |
| `fix/i1557-held-as-saved` | fix | ops#1557, ops#1555 | - | `cand/train13` `000dd0e034` | - | never (fork fix; a sketch saved with constraints left out stays as saved until something it depends on changes, and an aborted step leaves a sketch as an undo does) |
| `fix/i1303-contract-misreads-2` | fix | ops#1303, ops#1471 | - | `cand/train11` `553238fb2b` | (fork PR 859) | never (fork fix; the dress-up contract's misread classes fixed and its verdict measured against the copy a result was built on, refusing no round train 11 keeps; replaces fork PRs 756 and 800) |
| `fix/i1523-turned-edge` | fix | ops#1523 | - | `cand/train13` `1323d193e8` | - | never (fork fix; a line whose ends an edited dimension takes past each other turns round) |
| `feat/i1530-quiet-upgrade-check` | feat | ops#1530, ops#1543 | - | `cand/train12` `647601635e` | - | never (fork feature; the upgrade check is silent about shapes only divided or stored differently, and reports one that moved with equal values) |
| `fix/i1497-quiet-lone-crossing` | fix | ops#1497 | - | `cand/train11` `553238fb2b` | (fork PR 858) | never (fork fix; a moved crossing is kept without a warning where geometry allows only one) |
| `feat/i1455-lone-corner` | feat | ops#1455 | - | `fix/i1497-quiet-lone-crossing` `4ca2bbb30c` (fork PR 858) | - | never (fork feature; a crossing that slides along a round wall is kept by its three named edges) |
| `fix/i1303-gltf-missing-mesh` | fix | ops#1303 | - | `cand/train11` `553238fb2b` | (fork PR 855) | never (fork fix; the glTF export meshes what has no display mesh) |
| `fix/i1546-edge-made-face` | fix | ops#1546 | - | `cand/train13` `1323d193e8` | - | never (fork fix; a face named by its edges keeps its name through two edits in a row) |
| `fix/i1547-long-arc-edge-on` | fix | ops#1547 | - | `cand/train14` `77e4dd9858` | - | never (fork fix; the used line of an arc over half a turn, seen edge-on, spans the arc) |
| `fix/i1531-turn-past-90` | fix | ops#1531, ops#1534 | - | `cand/train14` `b2be0acd67` | - | never (fork fix; a constraint keeps its side of a projected line that its own dimensions turn past 90 degrees, by the saved names of the line's ends) |
| `cand/train14` | infra | ops#1303 | - | `cand/train13` `1323d193e8` | - | never (train 14: 796, 797, 798, 804, 855, 858, 859, and the parts without a PR of their own: ops#1455, ops#1523, ops#1530, ops#1543, ops#1546, ops#1547) |
| `cand/train15` | infra | ops#1303 | - | `cand/train14` `2f6ca86f0e` (fork PR 860) | (fork PR 868) | never (train 15: 864, 866, 867, and the parts without a PR of their own: ops#1486, ops#1519, ops#1530, ops#1531, ops#1549, ops#1552, ops#1555, ops#1556, ops#1557, ops#1575; the quiet messages of ops#1455 and fork PR 865 taken out) |
| `feat/i1455-i1570-train16` | feat | ops#1455, ops#1486, ops#1570 | - | `b0d2f0cc81` | - | never (fork feature; fewer sketch messages, a constraint whose line turned to a side that is to be checked stays marked until it is seen to, and a source that turns over after an undo takes the figure along) |
| `fix/i1560-closed-rim-ends` | fix | ops#1560 | - | `b2be0acd67` | - | never (fork fix; a closed edge's piece that is its faces' only edge keeps its name) |
| `fix/i1455-ends-pass` | fix | ops#1455 | - | `b2be0acd67` | - | never (fork fix; a line whose side only a distance fixes turns round when an edit takes its ends past each other) |
| `fix/i1557-touching-place` | fix | ops#1557, ops#1561 | - | `3eaaac462f` | - | never (fork fix; ends held where two curves only touch are put on the touching point) |
| `fix/i1551-value-back` | fix | ops#1551 | - | `b0d2f0cc81` | - | never (fork fix; a value typed back gives the sketch the figure it had) |
| `fix/i1557-opened-file-undo-step` | fix | ops#1557, ops#1575 | - | `b58fc5b496` | - | never (fork fix; the first recompute of an opened file leaves no undo step, and the upgrade check compares volumes and refined types more exactly) |
| `cand/train16` | infra | ops#1303 | - | `cand/train15` | `0f2e66015a` (fork PR 869), 2026-12-28 | never (train 16: the parts without a PR of their own: ops#1455, ops#1486, ops#1551, ops#1557, ops#1560, ops#1561, ops#1570, ops#1575) |
| `infra/i1545-corpus-train17b` | test | ops#1545 | - | `cand/train16` `78d2afabfb` (fork PR 869) | `2f92fac7fb` (fork PR 871), 2026-12-28 | never (fork tests: a face found by its source's name is kept; an older file is made from version 11 records too) |
| `fix/i1545-after-1568` | fix | ops#1545, ops#1568 | - | `cand/train15` `665a9ff8b5` | - | never (fork fix; the piece left of a split face keeps its own references, and a flat face is found again by the name of the face it came from) |
| `fix/i1563-flush-pocket-corner` | fix | ops#1563 | - | `fix/i1545-after-1568` `22c8acd5da` | - | never (fork fix; a pocket's far corners and edges keep their references when it goes deeper than the part; its own commits picked, four more on `fix/i1563-quiet-when-lost`) |
| `fix/i1576-joined-halves` | fix | ops#1576 | - | `fix/i1545-after-1568` `22c8acd5da` | - | never (fork fix; the halves of a cut edge come back after a join, and a sketch on both keeps its lines; its own two commits picked, one more on `fix/i1576-tests`) |
| `fix/i1574-resized-source` | fix | ops#1574 | - | `e688a232cc` | - | never (fork fix; a figure held to a part's edge keeps its side when the part is resized and turned over) |
| `fix/i1455-drag` | fix | ops#1455 | - | `909d2ca6b7` | - | never (fork fix; a drag moves only what the drawing leaves free) |
| `fix/i1522-steady-hover` | fix | ops#1522 | - | `cand/train16` `047c4bcd4f` | - | never (fork fix; one steady hover beside an origin plane, and the click takes what is highlighted) |
| `feat/i1556-large-documents-as-saved` | feat | ops#1556 | - | `cand/train16` `04df6a67a3` | - | never (fork feature; a large document of an older release opens as saved and is compared in the background) |
| `fix/i1560-merged-faces` | fix | ops#1560 | - | `16d5f5d58f` | - | never (fork fix; a cut circle's edge keeps its reference where later steps merged one of its faces) |
| `fix/i1551-one-read` | fix | ops#1551 | - | `cand/train16` `04df6a67a3` | - | never (fork fix; a sketch solve reads the sketch's state once instead of three times) |
| `fix/i1565-fuse-without-tolerance` | fix | ops#1565 | - | `cand/train16` `a15d319db3` | - | never (fork fix; a revolution whose fuse fails at the automatic tolerance is fused once more without one) |
| `fix/i1455-idle-drag` | fix | ops#1455, ops#1551, ops#1574 | - | `7a4afe0dc5` | - | never (fork fix; a drag that moved nothing keeps what the sketch remembers; its one commit picked) |
| `fix/i1455-turn-entry` | fix | ops#1455 | - | `cand/train17` `2fb167fe3c` | - | never (fork fix; a line turns by its side beside a touching end too) |
| `cand/train17` | infra | ops#1303 | - | `cand/train16` `04df6a67a3` (fork PR 869) | `142dbc9390` (fork PR 872), 2026-12-28 | never (train 17: the parts without a PR of their own: ops#1455, ops#1522, ops#1545, ops#1551, ops#1556, ops#1560, ops#1563, ops#1565, ops#1568, ops#1574, ops#1576) |
| `fix/i1583-one-message` | fix | ops#1583 | - | `2fb167fe3c` | - | never (fork fix; a solver's rejected attempt goes to the log, not to the report view) |
| `fix/i1455-loose-point` | fix | ops#1455 | - | `9248622b87` | - | never (fork fix; a point where Split cut a line slides along it when an edit takes a corner past it) |
| `fix/i1586-split-outline` | fix | ops#1586 | - | `fix/i1455-loose-point` `3d1dca9354` | - | never (fork fix; an arc in pieces doesn't lie over itself, and a line's end keeps its crossing of a circle, after an edit) |
| `fix/i1584-pick-merge-back` | fix | ops#1584 | - | `cand/train16` `04df6a67a3` | - | never (fork fix; a pick on an edge that another feature made longer comes back with its edge) |
| `fix/i1590-side-turns` | fix | ops#1590 | - | `fix/i1586-split-outline` `5117bca34d` | - | never (fork fix; a level or upright side with a fixed length no longer turns round in an edit) |
| `fix/i1540-orphan-edge` | fix | ops#1540 | - | `cand/train17` `3930821fbb` | - | never (fork fix; an edge keeps its reference when a cut renames one of its two faces; its one commit picked) |
| `fix/i1588-pieces` | fix | ops#1588 | - | `fix/i1576-tests` `e883368086` | - | never (fork fix; two sketch lines on one piece of a cut edge stay apart when the sketch is reordered or a guess is accepted) |
| `fix/i1597-piece-where-it-was` | fix | ops#1597 | - | `cand/train17` `e9f0ad34ad` | - | never (fork fix; a piece of an edge that joined and parted is guessed where it was) |
| `fix/i1580-small-sketcher` | fix | ops#1580 | - | `cand/train18` `c354514b40` | - | never (fork fix; a sketch in a view taller than wide picks what is under the cursor; a sketch point read through Python keeps its id and construction flag, ops#1591) |
| `fix/i1434-small` | fix | ops#1434 | - | `cand/train18` `42679b4d38` | - | never (fork fix; fewer and clearer messages: ops#1581, ops#1592, ops#1593, ops#1599; a joint saved without a window stays valid, ops#1579; which parts a tool touches is told without the exact distance, ops#1594) |
| `cand/train18` | infra | ops#1303 | - | `cand/train17` `e9f0ad34ad` | `d046f91867` (fork PR 874), 2026-12-29 | never (train 18: the parts without a PR of their own: ops#1455, ops#1540, ops#1583, ops#1584, ops#1586, ops#1588, ops#1590, ops#1597) |
| `fix/i1601-following-constraint` | fix | ops#1601, ops#1603 | - | `cand/train18` `e2f6d115a3` | - | never (fork fix; an edit or a drag takes a constraint that follows from the others along; a dimension with no figure is refused sooner) |
| `fix/i1606-split-again` | fix | ops#1606 | - | `cand/train18` `e2f6d115a3` | - | never (fork fix; a reference to a piece of a split face finds its piece when the face is split again) |
| `feat/i870-undo-readers` | feat | ops#870 | - | `cand/train18` `9ca352ade0` | - | never (fork feature; undo and redo run only what reads the change) |
| `cand/train19` | infra | ops#1303 | - | `cand/train18` `e2f6d115a3` | `7daa89f7f9` (fork PR 875), 2026-12-29 | never (train 19: the parts without a PR of their own: ops#870, ops#1599, ops#1601, ops#1603, ops#1606) |
| `fix/i1605-own-name` | fix | ops#1605 | - | `fix/i1606-split-again` `b32157a6f3` | - | never (fork fix; a reference to an edge or a face merged with another feature's keeps its own feature's name) |
| `fix/i1602-after-refusal` | fix | ops#1602 | - | `fix/i1601-following-constraint` `72f731c8a4` | - | never (fork fix; a large dimension change right after a refused one is reached) |
| `fix/i1604-edit-jumps` | fix | ops#1604 | - | `fix/i1601-following-constraint` `72f731c8a4` | - | never (fork fix; an edit leaves a part it need not move where it is, not at its mirror image) |
| `fix/i1554-on-train20` | fix | ops#1554 | - | `cand/train19` `ed7cc6eb45` | - | never (fork fix; a large dimension change is reached, and a line keeps its side of a circle, as the first edit after opening the file too) |
| `cand/train20` | infra | ops#1303 | - | `cand/train19` `ed7cc6eb45` | (fork PR 876) | never (train 20: the parts without a PR of their own: ops#1554, ops#1602, ops#1604, ops#1605) |
| `fix/i1595-full-round` | fix | ops#1595 | - | `cand/train18` `e2f6d115a3` | - | never (fork fix; a fillet whose two rounds meet along one line redoes a cut that lost a tool) |
| `fix/i1553-loose-edges` | fix | ops#1553 | - | picked onto `cand/train22` | - | never (fork fix; a round under an overhang leaves no loose edge in its face) |
| `fix/i1580-pick-tests` | test | ops#1580 | - | picked onto `cand/train22` | - | never (fork test; a model edge is clicked beside its middle, from above) |
| `cand/train22` | infra | ops#1303 | - | `integration` `baece9cf74` | - | never (train 22: the parts without a PR of their own: ops#1553, ops#1580, ops#1595) |
| `fix/i1601-on-train20` | fix | ops#1601 | - | `integration` `baece9cf74` | - | never (fork fix; an edited dimension may take a line's end past points on the line) |
| `fix/i1612-on-train20` | fix | ops#1612 | - | `fix/i1601-on-train20` `865e310db1` | - | never (fork fix; a dimension left out is taken when it is set again) |
| `fix/i1617-after-refusal` | fix | ops#1617 | - | `fix/i1612-on-train20` `f9ee4a62a7` | - | never (fork fix; the edit after a refused value gives the figure it gives without the refusal) |
| `fix/i1580-filter-pick-test` | test | ops#1580 | - | `cand/train22-1595` `0265322a25` | - | never (fork test; the filter's pick is seen from above the plate) |
| `cand/train23` | infra | ops#1303 | - | `cand/train22-1595` `0265322a25` | - | never (train 23: the parts without a PR of their own: ops#1580, ops#1601, ops#1612, ops#1617) |
| `fix/i1616-outside-geometry` | fix | ops#1616 | - | `fix/i1617-after-refusal` `e4d6bff7a8` | - | never (fork fix; the first edit after opening is taken when outside geometry moves with it) |
| `fix/i1585-last-solve-fails` | fix | ops#1585 | - | `fix/i1617-after-refusal` `e4d6bff7a8` | - | never (fork fix; a last solve that fails is an error, not a solved sketch) |
| `fix/i1617-refused-angle` | test | ops#1617 | - | `fix/i1617-after-refusal` `e4d6bff7a8` | - | never (fork test; another angle after a refused one) |
| `fix/i1603-refusal-time` | fix | ops#1603 | - | `fix/i1617-after-refusal` `e4d6bff7a8` | - | never (fork fix; a dimension that can't be met is refused sooner) |
| `fix/i1555-left-out-then-freed` | fix | ops#1555 | - | `cand/train24-sketch` `fc119c6ac8` | - | never (fork fix; a dimension left out is solved as typed once its way is free) |
| `fix/i1610-extend-at-end` | fix | ops#1610 | - | `integration` `baece9cf74` | - | never (fork fix; Extend takes a click on or near a line's or arc's own end) |
| `fix/i1557-passed-on` | fix | ops#1557 | - | `integration` `baece9cf74` | - | never (fork fix; a feature that lost a region says which corner of its sketch is open) |
| `fix/i1556-mark-after-undo` | fix | ops#1556 | - | `integration` `baece9cf74` | - | never (fork fix; the mark of older results is right after an undo, a Revert and a comparison) |
| `infra/i1542-unregistered-tests` | test | ops#1542 | - | `integration` `baece9cf74` | - | never (fork test; five test classes that no suite ran are registered) |
| `fix/i1578-check-face-edge` | fix | ops#1578 | - | `integration` `baece9cf74` | - | never (fork fix; the upgrade check reads a joint's older edge pick within its face) |
| `fix/i1473-gui-tests-wait` | test | ops#1473 | - | `integration` `baece9cf74` | - | never (fork test; three GUI tests wait for the view and for the tab, not for a fixed time) |
| `fix/i1500-boolean-tools-drawn` | fix | ops#1500 | - | `integration` `baece9cf74` | - | never (fork fix; Display = Tools on a Boolean draws the tools) |
| `fix/i1613-joint-view` | fix | ops#1613 | - | `integration` `baece9cf74` | - | never (fork fix; a joint of a file saved without a window gets its icon and double-click) |
| `cand/train24` | infra | ops#1303 | - | `cand/train23` `24eaff1e76` | - | never (train 24: the parts without a PR of their own: ops#1473, ops#1500, ops#1542, ops#1555, ops#1556, ops#1557, ops#1578, ops#1585, ops#1603, ops#1610, ops#1613, ops#1616, ops#1617) |

## Fork-only commits in carried topics

| Commit | Topic | What | Drop or revisit when |
|---|---|---|---|
| `9e1049b3b7` | `carry/wirejoiner` | Tests: adapt `WireJoinerTest.setOpenWiresOnly` to V2 naming: the compared wires get the same tag (V2 split pieces carry the result's tag). It also limited the "has a mapped name" check to edges (V2 left the result's vertices unnamed); `fix/21-faceless-vertices` restored the vertex check (ops#21). | Dropped with the topic. |
| `5e89db8043` | `carry/polyline-fillet` | Test: `TestPolylineFilletGui` (in `TestSketcherGui`; the upstream PR has none) draws a polyline with the tool's fillet option and checks it keeps every clicked point (ops#10). | When the topic is dropped, keep the test (it moves to its own topic) unless upstream adds one. |
| `17f67653f2` | `carry/constraint-names` | Test: `TestAutoScaleNamesGui` (in `TestSketcherGui`; the upstream PR has none) sets a sketch's only dimension through the datum dialog and checks that the auto-scale keeps every constraint's name (ops#11). | When the topic is dropped, keep the test (it moves to its own topic) unless upstream adds one. |
| `47abc0c028` | `carry/144-upstream-gui-fixes` | The tree flag of upstream PR 32478 also follows broken external links (`?Edge2`) and names them in the tooltip: here a sketch with a missing external element fails before its external geometry is rebuilt (ops#72), so nothing is flagged `Missing` (ops#144). Also covers upstream issue 32102. | When the topic is dropped, keep the commit (it moves to its own topic) unless upstream's flag covers broken links by then. |
| `2d12a4fac7` | `carry/144-upstream-gui-fixes` | Tests: `TestSketchBrokenExternalTreeGui` (the tree flag; upstream issue 32102) and `TestSketchEditCameraGui` (upstream PR 32611's bounding box in edit), in `TestSketcherGui`; the upstream PRs have none (ops#144). | When the topic is dropped, keep the tests (they move with the fork-only commit) unless upstream adds them. |
