# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

"""Saves a generation of the CI reopen corpus (FreeCAD-CH ops#323, notes/beta-compatibility.md
3.1, 3.5).

Run with the FreeCADCmd of the build that saves the generation (a release build, or before the
beta B1's own build for gen0):

    FREECAD_COMPAT_OUT=<folder>/gen<k> FreeCADCmd make_generation.py

A generation has two halves, one saved on each platform the fork ships (PLAN decision 181, ops#538):
`gen<k>` on Windows and `gen<k>-macos` on macOS, with the same models. The folder's name says which
platform must save it (`HALVES`), and a folder saved on the other one is refused.

Optionally FREECAD_COMPAT_MODELS="A B" for a partial generation (only those models). For each
model it builds the documents (`models.py`), checks them (every object valid, the stated
volumes), records them (`CompatRecord.record`) and saves `<stem>.FCStd` per document and
`<model>.oracle.json`, then `MANIFEST`: JSON with the build, the date, the fork release, the
naming revision, each model's documents in their open order, and each file's SHA-256. A folder
that already has a MANIFEST is refused: generations are immutable.
"""

import datetime
import hashlib
import json
import os
import re
import sys
import zipfile

import FreeCAD as App

import CompatRecord
from PartDesignTests.Compat import models
from PartDesignTests.Scenarios import models as m

FORMAT = 1
# The halves of a generation: the folder's suffix and the platform (`sys.platform`) that saves it.
# TestCompatCorpus, check_release_gen0.py and the ops repo's compat_guard.sh read the same names.
HALVES = {"": "win32", "-macos": "darwin"}
FOLDER = re.compile(r"gen(\d+)(-macos)?")
VOLUME_TOLERANCE = 1e-7  # relative: the stated volumes are exact

# Where the saving build's reopened record may differ from its live one, each with the reason:
# (object type, "props", property) or (object type, field). Anything else refuses the model, so a
# restore defect of the saving build never becomes an expectation.
OPENED_DELTA_ALLOWED = {
    # The restore sizes Spacings2 to the second direction's occurrences ([-1.0]); the live
    # document leaves it empty until that direction is used, and a recompute empties it again.
    ("PartDesign::LinearPattern", "props", "Spacings2"): "sized at the restore",
    # The same extension in the face pattern (FacePatternCentered's Row, ops#640)
    ("PartDesign::FaceLinearPattern", "props", "Spacings2"): "sized at the restore",
}


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def documentAttribute(path, name):
    """An attribute of the saved file's `Document` element, or None."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("Document.xml").decode("utf-8", errors="replace")
    found = re.search(r"<Document [^>]*\b" + name + r'="([^"]*)"', xml)
    return found.group(1) if found else None


def newModelDocument(folder, stem, docs):
    """A new document saved as `<folder>/<stem>.FCStd`, as a beta user's are: V2 naming,
    InternNames and the reference solver on, set explicitly so a preference can't change them."""
    doc = m.newDocument(stem)
    doc.HistoryAlgorithm = "V2"
    doc.InternNames = True
    doc.ReferenceSolver = True
    doc.saveAs(os.path.join(folder, stem + ".FCStd"))
    docs.append(doc)
    return doc


def _stem(doc):
    return os.path.splitext(os.path.basename(doc.FileName))[0]


def _find(docs, key):
    """The object for a volume key: `Name`, or `stem#Name` in a model of several documents."""
    stem, _, name = key.rpartition("#")
    for doc in docs:
        if stem and _stem(doc) != stem:
            continue
        obj = doc.getObject(name)
        if obj is not None:
            return obj
    raise AssertionError(f"no object {key}")


def _key(doc, obj, docs):
    return f"{_stem(doc)}#{obj.Name}" if len(docs) > 1 else obj.Name


def refusalsOf(model, docs, expected, strict):
    """{stem: {object: error text}} of the objects the model declares refused (`"refused"`:
    {key: reason}, keys as in "volumes"; notes/compat-refusal-before-state.md) that are Invalid.
    Raises for a declared object with no shape property, a declared refusal that keeps a shape,
    or a valid object that depends on one. `strict` (a gen<k> folder): every declared object must
    be Invalid, so neither half saves a result where the other saves a refusal; otherwise (the
    gate's fresh generation, built by later builds too) a declared object may build."""
    declared = (expected or {}).get("refused", {})
    for key, reason in declared.items():
        obj = _find(docs, key)
        if not re.search(r"ops#\d+", reason):
            raise AssertionError(f"{model}: the refusal of {key} cites no issue")
        if CompatRecord._shapeOf(obj) is None:
            raise AssertionError(f"{model}: declared refused {key} has no shape property")
        if strict and "Invalid" not in obj.State:
            raise AssertionError(f"{model}: declared refused {key} builds on this build")
    found = {}
    names = {doc.Name for doc in docs}
    for doc in docs:
        for obj in doc.Objects:
            if "Invalid" not in obj.State or _key(doc, obj, docs) not in declared:
                continue
            shape = getattr(obj, "Shape", None)
            if shape is not None and not shape.isNull():
                raise AssertionError(f"{model}: refused {_key(doc, obj, docs)} keeps a shape")
            for dependant in obj.InListRecursive:
                if dependant.Document.Name in names and "Invalid" not in dependant.State:
                    raise AssertionError(
                        f"{model}: {_key(dependant.Document, dependant, docs)} is valid and "
                        f"depends on refused {_key(doc, obj, docs)}"
                    )
            found.setdefault(_stem(doc), {})[obj.Name] = obj.getStatusString()
    return found


def check(model, docs, expected):
    """Raises unless every object is valid or a declared refusal (`refusalsOf`), every
    PartDesign feature is one solid (or none) and every stated volume is met."""
    declared = (expected or {}).get("refused", {})
    for doc in docs:
        for obj in doc.Objects:
            if "Invalid" in obj.State and _key(doc, obj, docs) not in declared:
                raise AssertionError(f"{model}: {_stem(doc)}#{obj.Name} is invalid")
            if obj.isDerivedFrom("PartDesign::Feature") and len(obj.Shape.Solids) > 1:
                raise AssertionError(
                    f"{model}: {_stem(doc)}#{obj.Name} has {len(obj.Shape.Solids)} solids"
                )
    for key, volume in (expected or {}).get("volumes", {}).items():
        actual = _find(docs, key).Shape.Volume
        if abs(actual - volume) > VOLUME_TOLERANCE * max(abs(volume), 1.0):
            raise AssertionError(f"{model}: {key} volume {actual}, expected {volume}")


def unexpectedDeltas(name, stem, record, changes):
    """The reopened record's differences that OPENED_DELTA_ALLOWED doesn't list, as lines."""
    lines = []
    for obj, changed in changes.items():
        if changed is None or "new" in changed:
            lines.append(f"{stem}#{obj}: {'gone' if changed is None else 'new'} at the reopen")
            continue
        kind = record["objects"][obj]["type"]
        for field, value in changed.items():
            if field == "props":
                for prop in value:
                    if (kind, "props", prop) not in OPENED_DELTA_ALLOWED:
                        lines.append(f"{stem}#{obj}.{prop} ({kind}) differs at the reopen")
            elif field == "shape" and optimalBoxGapOnly(record["objects"][obj].get("shape"), value):
                continue
            elif (kind, field) not in OPENED_DELTA_ALLOWED:
                lines.append(f"{stem}#{obj}.{field} ({kind}) differs at the reopen")
    return lines


# OCCT's optimal bounding box (`optimalBoundingBox(False, False)`, CompatRecord's `box`) of a
# curved face is not exact: on a side no edge bounds, it lands up to the shape's tolerance
# (Precision::Confusion, 1e-7 mm) beyond the surface, and which sides do depends on how the same
# shape is held (its location, whether it was read back from the file). ops#785: Windows'
# RevolveFreeFormProfile, whose torus face's box is x [-7.0000001, 7] live and [-7.0000001,
# 7.0000001] reopened, with volume, area, centre and counts equal. So a reopened shape that
# differs from the saved one in its box alone, by no more than this, is the same shape.
OPTIMAL_BOX_GAP = 2e-7  # mm: the 1e-7 of a face's tolerance, with room for rounding


def _sameValue(a, b):
    """Plain record values equal, floats at the tight "open" tolerance (CompatRecord.TOLERANCE)."""
    rel, floor = CompatRecord.TOLERANCE["open"]
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= max(floor, rel * max(abs(a), abs(b)))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_sameValue(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_sameValue(a[k], b[k]) for k in a)
    return a == b


def optimalBoxGapOnly(saved, reopened):
    """Whether a shape entry reopened differs from the saved one only in its box, each coordinate
    within OPTIMAL_BOX_GAP (see there): every other field equal at the "open" tolerance."""
    if not isinstance(saved, dict) or not isinstance(reopened, dict):
        return False
    if saved.keys() != reopened.keys() or "box" not in saved:
        return False
    # (the box's explanation, CompatRecord.BOX_EXPLANATION, is never compared itself: ops#855)
    explained = ("box",) + CompatRecord.BOX_EXPLANATION
    if not all(_sameValue(saved[k], reopened[k]) for k in saved if k not in explained):
        return False
    old, new = saved["box"], reopened["box"]
    return len(old) == len(new) == 6 and all(abs(x - y) <= OPTIMAL_BOX_GAP for x, y in zip(old, new))


def _closeAll(docs):
    for doc in docs:
        if doc.Name in App.listDocuments():
            App.closeDocument(doc.Name)


def reopened(folder, stems):
    """The saved files as this build reopens them, in order: ({stem: record} with no recompute,
    {stem: [objects still Touched after touching every object and recomputing]}). The second is
    what the gate's recompute pass expects: features held below the reorder bar stay Touched."""
    docs = []
    try:
        for stem in stems:
            docs.append(App.openDocument(os.path.join(folder, stem + ".FCStd")))
        records = {_stem(doc): CompatRecord.record(doc) for doc in docs}
        for doc in docs:
            for obj in doc.Objects:
                obj.touch()
        for doc in docs:
            doc.recompute()
        touched = {
            _stem(doc): sorted(o.Name for o in doc.Objects if "Touched" in o.State) for doc in docs
        }
        return records, touched
    finally:
        _closeAll(docs)


def buildModel(name, folder, strict=False):
    """Builds, checks, records and saves one model; returns its documents' stems, in open order.

    The oracle holds two records per document: `records`, the live state just before the save
    (what a recompute must give), and the saved file as this build reopens it (what an open must
    give: a restore can set a property the live document left alone, e.g. a LinearPattern's
    Spacings2), kept as `openedDelta` over `records` (`CompatRecord.delta`; nearly always
    small). `stillTouched`: the objects a touch-all recompute of the reopened file leaves
    Touched (held below the reorder bar). `restoreDifferences` lists where the two records
    differ, for reading."""
    docs = []
    try:
        expected = models.MODELS[name](lambda stem: newModelDocument(folder, stem, docs))
        for doc in docs:
            doc.recompute()
        check(name, docs, expected)
        refusals = refusalsOf(name, docs, expected, strict)
        for stem, objects in refusals.items():
            for obj, text in objects.items():
                App.Console.PrintMessage(f"{name}: {stem}#{obj} saved refused: {text}\n")
        records = {}
        for doc in docs:
            records[_stem(doc)] = CompatRecord.record(doc)
            opaque = CompatRecord.opaqueValues(records[_stem(doc)])
            if opaque:
                raise AssertionError(
                    f"{name}: values with no plain form (CompatRecord.OPAQUE_ALLOWED): {opaque}"
                )
        for doc in docs:
            doc.save()
        stems = [_stem(doc) for doc in docs]
    finally:
        _closeAll(docs)
    for stem in stems:
        for backup in os.listdir(folder):
            if backup.startswith(stem + ".") and backup.endswith(".FCBak"):
                os.remove(os.path.join(folder, backup))
    opened, stillTouched = reopened(folder, stems)
    differences = []
    deltas = {}
    for stem in stems:
        lines, _ = CompatRecord.compare(records[stem], opened[stem], "open")
        differences += [f"{stem}: {line}" for line in lines]
        deltas[stem] = CompatRecord.delta(records[stem], opened[stem])
        unexpected = unexpectedDeltas(name, stem, records[stem], deltas[stem])
        if unexpected:
            raise AssertionError(
                f"{name}: the reopened file differs from the saved document (a restore defect of "
                f"this build, or add it to OPENED_DELTA_ALLOWED with its reason):\n"
                + "\n".join(unexpected)
            )
        rebuilt = CompatRecord.applyDelta(records[stem], deltas[stem])
        if CompatRecord.compare(opened[stem], rebuilt, "open")[0]:
            raise AssertionError(f"{name}: {stem}'s reopened record isn't its delta's")
    CompatRecord.dump(
        {
            "format": FORMAT,
            "model": name,
            "documents": stems,
            "records": records,
            "openedDelta": deltas,
            "stillTouched": stillTouched,
            "restoreDifferences": differences,
            # the build's error text of each refusal, for reading: never compared
            # (notes/compat-refusal-before-state.md)
            **({"refusals": refusals} if refusals else {}),
        },
        os.path.join(folder, name + ".oracle.json"),
        compact=True,
    )
    return stems


def generate(folder, names=None):
    """Saves the models (all, or `names`) into `folder` and writes its MANIFEST."""
    folder = os.path.realpath(folder)
    if os.path.exists(os.path.join(folder, "MANIFEST")):
        raise RuntimeError(f"{folder} already holds a generation")
    generation = FOLDER.fullmatch(os.path.basename(folder))
    if generation and HALVES[generation.group(2) or ""] != sys.platform:
        raise RuntimeError(
            f"{os.path.basename(folder)} is the half saved on {HALVES[generation.group(2) or '']}, "
            f"and this build runs on {sys.platform}"
        )
    os.makedirs(folder, exist_ok=True)
    manifest = {
        "format": FORMAT,
        "generation": int(generation.group(1)) if generation else None,
        "build": " ".join(str(v) for v in App.Version()),
        "platform": sys.platform,
        "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "forkRelease": App.getForkRelease(),
        "models": {},
    }
    for name in names or models.MODELS:
        manifest["models"][name] = buildModel(name, folder, strict=generation is not None)
    first = next(iter(manifest["models"].values()))[0]
    manifest["namingRevision"] = int(
        documentAttribute(os.path.join(folder, first + ".FCStd"), "NamingRevision")
    )
    files = {}
    for model, stems in manifest["models"].items():
        for fileName in [s + ".FCStd" for s in stems] + [model + ".oracle.json"]:
            files[fileName] = sha256(os.path.join(folder, fileName))
    manifest["files"] = files
    with open(os.path.join(folder, "MANIFEST"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=1, sort_keys=True)
        fh.write("\n")
    return manifest


def main():
    folder = os.environ.get("FREECAD_COMPAT_OUT")
    if not folder:
        raise SystemExit("set FREECAD_COMPAT_OUT to the generation's folder (gen<k>)")
    names = os.environ.get("FREECAD_COMPAT_MODELS", "").split() or None
    manifest = generate(folder, names)
    size = sum(os.path.getsize(os.path.join(folder, f)) for f in manifest["files"])
    App.Console.PrintMessage(
        f"Generation {manifest['generation']} in {folder}: {len(manifest['models'])} models, "
        f"{len(manifest['files'])} files, {size / 1024:.0f} KB, fork release "
        f"{manifest['forkRelease']}, naming revision {manifest['namingRevision']}\n"
    )


if __name__ == "__main__":
    main()
