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

"""The CI reopen gate (FreeCAD-CH ops#323, notes/beta-compatibility.md 3.3, 3.4).

Every committed generation (`gen<k>/`, saved by `make_generation.py`) is reopened by this build
and compared with the records saved with it (`<model>.oracle.json`, Part's `CompatRecord`). A
generation has two halves, `gen<k>/` saved on Windows and `gen<k>-macos/` saved on macOS (PLAN
decision 181, ops#538: files are shared between the two systems), and each half is a generation of
its own in every pass below, so a file saved on either system is reopened on both:

1. **open:** at the open, no recompute: properties, references by geometry, shapes, names;
2. **recompute:** after touching every object and recomputing: the full record, sketches'
   degrees of freedom included, and which objects are still Touched (only those the saving build
   left so: features held below the reorder bar, which a model's roll-forward step then
   recomputes and compares, `models.ROLL_FORWARD`);
3. **round trip:** saved (in a temporary copy) and reopened: the file has this build's
   `ForkRelease`, and the record matches again;
4. (upgrades: once an upgrade registry exists, beta-compatibility.md 2.4.)

Each pass also fails on a console line that says a reference or link was lost.

**A generation made by an older naming revision** (its MANIFEST's `namingRevision` is below this
build's; regenerated once per merge batch, not in every naming PR: ops#418) is read the way a
user's older file is: the open runs the naming migration, which re-derives every element reference
from its geometry. For such a generation the passes still compare every property, every
reference's geometry key and target, every shape and sketch geometry, `dof` and the Touched state
after the recompute, and still fail on a console line that says a reference was lost; and
`testOlderGenerationMigration` fails when the migration breaks a reference (a "broken" in its
console line) or runs on no reference at all. They no longer compare: element names (as before for
any generation of another revision), which objects are Touched at the open (the migration touches
what it migrates), and the guess records beyond "a stored guess record is still there for the same
reference and original" (the migration adds "index" records for names that moved, and may change a
record's kind and alternatives). A regression that moves a reference to another element, changes a
shape, or loses a reference still fails; a change of element names, and a reference that is kept
by its place instead of by its name, no longer do until the next regeneration. The **rehearsal**
runs passes 1-2 again in a FreeCADCmd with FREECAD_TEST_NAMING_REVISION_OFFSET=1, so every file
looks older and takes the full naming migration: it must move nothing back and break nothing, and
every reference and shape must stay the same (names aren't compared there). It skips a generation
that is already older than the build (a `COMPAT-REHEARSAL` line says so): the gate pass migrates
that one for real, and a name that moved there is what a real naming change produces, which the
rehearsal, with no real change, would fail; with only older generations nothing is rehearsed.
Then (every committed generation older than the build) a **fresh generation** stands in for one
at the build's own revision (ops#633): every model saved by this build in a temporary folder
(`make_generation`, which refuses a model whose reopened file differs from the saved document),
and the gate's passes run over it with names compared.

The passes run in two child FreeCADCmd processes (the gate and the rehearsal, in parallel), so
their console lines can be read: the child marks each step on stderr (`@@COMPAT <label>`), where
the console writes too. A model of several documents (a part and an assembly) is opened both
ways: its documents in order, and its last document alone.

Locally: `FreeCADCmd -t PartDesignTests.Compat.TestCompatCorpus`. FREECAD_COMPAT_CORPUS points
the gate at another corpus folder (holding `gen<k>/` folders); FREECAD_COMPAT_REPORT receives
the records of a failing pass (by default the child's temporary folder, named in the message).
Each pass prints a `COMPAT-DRIFT` line with the largest float difference it saw, from which the
tolerances (`CompatRecord.TOLERANCE`) are calibrated on both CI platforms. From gen5 on, a half
saved on the other platform is compared after a recompute at `CROSS_PLATFORM_TOLERANCE` (ops#855).
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
import zipfile

import FreeCAD as App

import CompatCheck
import CompatRecord

# Size budget of the committed corpus (3.1): raising it is the coordinator's call.
GENERATION_BUDGET = 5 * 1024 * 1024  # 3 MB until gen5 (48 models, 3.8 MB; ops#855), 4 MB until gen6 (54 models, 4.4 MB; ops#883)
CORPUS_BUDGET = 52 * 1024 * 1024  # 10 MB until gen2, 16 MB until gen4, 24 MB until gen5, 32 MB until gen6, 40 MB until gen7 (decision 292, ops#628; ops#640; ops#855; ops#883; ops#1338)

# Console lines that say a reference or a link was lost.
BAD_LINES = (
    "missing element reference",
    "Lost link",
    "not found in document",
    "Link broken",
    "Traceback",
)

MARKER = "@@COMPAT "
MIGRATION = re.compile(
    r"Document '([^']*)': (\d+) element references re-derived from their geometry after a "
    r"naming change: (\d+) moved back to their element, (\d+) broken"
)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# One deadline for both children (they run in parallel): well inside CI's test step limits. 1800 s, not
# 600 (ops#1367): on a loaded 6-core Windows machine the gate child passed in more than 600 s, since the
# compatibility check at open costs about 25 s per ChamferVaryingAngle generation file
CHILD_TIMEOUT = 1800

# A generation's two halves (make_generation.HALVES, ops#538): gen<k> saved on Windows,
# gen<k>-macos on macOS, each its own generation in every pass.
HALVES = {"": "win32", "-macos": "darwin"}
# Reading the other platform's half (ops#855): the open pass reads the same BRep and stays at the
# open tolerance, but a recompute here computes this platform's geometry, which differs from the
# saving platform's for free-form shapes (gen5: up to 4.0e-9 relative in RoundUnderLeaningWall's
# volume and centre, and the optimal box's 1e-7 face-tolerance gap of ops#785). From gen5 on, the
# recompute, round trip, rehearsal and roll-forward passes over that half compare at this
# tolerance; the open pass, the platform's own half, and gen1 to gen4 (whose other halves never
# drifted past 3.6e-12) keep CompatRecord.TOLERANCE, except the open of a platform-local model's
# other half (models.PLATFORM_LOCAL, ops#1367: macOS reads gen8's Windows FilletLoftRing with a
# box 3.1e-11 off) or of an open-only marked model (models.OPEN_CROSS_TOLERANCE, ops#1374), which
# compares at this tolerance too. The absolute floor is 1e-5 mm since gen6
# (ops#883, coordinator c813, D2): a varying-angle chamfer's approximated surfaces leave a centre
# residue near 0 that differs by platform (gen6 ChamferVaryingAngle: 1.3e-6 mm on a 40 mm body),
# which no relative bound can pass; 1e-5 mm is far below any modelling meaning.
CROSS_PLATFORM_TOLERANCE = CompatRecord.CROSS_PLATFORM_TOLERANCE
CROSS_PLATFORM_FROM = 5
GENERATION_FOLDER = re.compile(r"gen(\d+)(-macos)?")


def corpusFolder():
    return os.environ.get("FREECAD_COMPAT_CORPUS") or os.path.dirname(os.path.abspath(__file__))


def generations():
    """{"gen<k>": folder} of the corpus's generations: every gen<k> and gen<k>-macos folder (the
    halves saved on Windows and on macOS), so one that lost its MANIFEST fails instead of dropping
    out."""
    found = {}
    folder = corpusFolder()
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if GENERATION_FOLDER.fullmatch(name) and os.path.isdir(path):
            found[name] = path
    return found


def manifest(folder):
    with open(os.path.join(folder, "MANIFEST"), encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------------------------
# The child: opens, recomputes and saves the corpus's files
# ---------------------------------------------------------------------------------------------


def _mark(label):
    sys.stdout.flush()
    os.write(2, f"\n{MARKER}{label}\n".encode("utf-8"))


def _closeAll():
    for name in list(App.listDocuments()):
        App.closeDocument(name)


def _stem(doc):
    return os.path.splitext(os.path.basename(doc.FileName))[0]


def _documentAttribute(path, name):
    with zipfile.ZipFile(path) as z:
        xml = z.read("Document.xml").decode("utf-8", errors="replace")
    found = re.search(r"<Document [^>]*\b" + name + r'="([^"]*)"', xml)
    return found.group(1) if found else None


def buildNamingRevision(folder):
    """The naming revision this build saves (every save writes it), from a scratch file."""
    doc = App.newDocument("CompatRevisionProbe")
    try:
        path = os.path.join(folder, "revision-probe.FCStd")
        doc.saveAs(path)
        return int(_documentAttribute(path, "NamingRevision"))
    finally:
        App.closeDocument(doc.Name)


class _Step:
    """One model opened one way: its documents in a fresh copy, opened, recomputed, saved."""

    def __init__(self, label, genFolder, model, stems, order, work, report, older=False,
                 forced=False):
        self.label = label
        self.older = older
        saved = manifest(genFolder).get("platform", sys.platform)
        folder = GENERATION_FOLDER.fullmatch(os.path.basename(os.path.normpath(genFolder)))
        late = folder is not None and int(folder.group(1)) >= CROSS_PLATFORM_FROM
        self.crossPlatform = CROSS_PLATFORM_TOLERANCE if saved != sys.platform and late else None
        self.toOpen = stems if order == "ordered" else stems[-1:]
        self.folder = os.path.join(work, label.replace("/", "-"))
        self.report = report
        os.makedirs(self.folder)
        for stem in stems:
            shutil.copy2(os.path.join(genFolder, stem + ".FCStd"), self.folder)
        with open(os.path.join(genFolder, model + ".oracle.json"), encoding="utf-8") as fh:
            oracle = json.load(fh)
        # as saved (a recompute must give it) and as the saving build reopened it (an open must)
        self.saved = oracle["records"]
        # the generation's intended changes (a compat-change or compat-neutral PR's delta file)
        # (the rehearsal's forced migration: its own section, ops#1374)
        self.intended = CompatRecord.loadDeltas(genFolder, model, forced=forced)
        deltas = oracle.get("openedDelta", {})
        self.opened = {
            stem: CompatRecord.applyDelta(record, deltas.get(stem))
            for stem, record in self.saved.items()
        }
        # After a touch-all recompute, with what the saving build left Touched: as saved, and as
        # reopened after a save (the file keeps an object's Touched state).
        self.recomputed = json.loads(json.dumps(self.saved))
        self.roundTripped = json.loads(json.dumps(self.opened))
        for stem, names in oracle.get("stillTouched", {}).items():
            for name in names:
                self.recomputed[stem]["objects"][name]["touched"] = True
                self.roundTripped[stem]["objects"][name]["touched"] = True
        self.result = {}
        from PartDesignTests.Compat import models

        self.rollForward = models.ROLL_FORWARD.get(model)
        # a platform-local model's other-platform half (notes/compat-platform-local.md): its shapes
        # and names are left out of every pass after the open, and its shapes must be valid; its
        # open (and pass 5's record as read) compares at the cross-platform tolerance (ops#1367)
        self.platformLocal = (
            models.PLATFORM_LOCAL.get(model) if self.crossPlatform is not None else None
        )
        if self.platformLocal:
            self.result["platformLocal"] = self.platformLocal
        # an open-only mark (notes/compat-platform-local.md, "Open-only mark", ops#1374): the
        # other-platform half's open and pass 5's record as read compare at the cross-platform
        # tolerance; every other pass is unchanged
        self.openCross = (
            models.OPEN_CROSS_TOLERANCE.get(model) if self.crossPlatform is not None else None
        )
        if self.openCross:
            self.result["openCrossTolerance"] = self.openCross
        # the tolerance of the open and of pass 5's record as read (None: the tight open one)
        self.openTolerance = (
            self.crossPlatform if self.platformLocal or self.openCross else None
        )
        # an order mark (notes/compat-platform-order.md, ops#1367): a reference's delta rows serve
        # it at whatever index this build gives the element (every half); the other-platform
        # half's passes after the open compare no names line and no face, edge or vertex count
        rules, reason = models.PLATFORM_LOCAL_ORDER.get(model, ((), None))
        self.orderRefs = "references" in rules
        self.orderCounts = "counts" in rules and self.crossPlatform is not None
        if self.orderRefs or self.orderCounts:
            self.result["platformOrder"] = {
                "references": self.orderRefs, "counts": self.orderCounts, "reason": reason
            }

    def open(self):
        """Opens the documents in order; {stem: document} of the ones opened by name."""
        docs = {}
        for stem in self.toOpen:
            path = os.path.join(self.folder, stem + ".FCStd")
            doc = App.openDocument(path)
            docs[stem] = doc
        return docs

    def compare(self, passName, docs, expected, stage, names, touched=True):
        t0 = time.perf_counter()
        lines, drifts = [], []
        local = self.platformLocal and passName != "open"
        # the rehearsal holds its own delta entries (CompatRecord.deltasFor) and dumps its
        # records apart from the gate's, which run beside it into the same report (ops#1216)
        rehearsal = stage == "rehearsal"
        for stem, doc in docs.items():
            actual = CompatRecord.record(doc, names=names)
            compared = (expected[stem], actual)
            if self.older:
                compared = olderForm(*compared, atOpen=passName == "open")
            unbuilt = []
            deltas = None if local else CompatRecord.deltasFor(self.intended.get(stem), passName, rehearsal)
            counted = not (self.orderCounts and passName != "open")
            if local:
                # a refusal the PR turned into a result is reduced as that result
                # (notes/compat-refusal-before-state.md)
                built, unbuilt = CompatRecord.recordWithBuilt(
                    compared[0], CompatRecord.deltasFor(self.intended.get(stem), passName, rehearsal)
                )
                compared = tuple(platformLocalForm(r) for r in (built, compared[1]))
            elif not counted:
                # an order mark's other-platform half (rule 2); a `built` entry is applied by
                # `compare`, its counts reduced with the records'
                compared = tuple(CompatRecord.orderLocalForm(r) for r in compared)
                deltas = CompatRecord.orderLocalDeltas(deltas)
            found, drift = CompatRecord.compare(
                compared[0],
                compared[1],
                stage,
                # a platform-local or open-only marked half's open too: its BRep reads 3.1e-11
                # apart (ops#1367), or 6e-11 (ops#1374)
                tolerance=self.crossPlatform if passName != "open" else self.openTolerance,
                names=names and not local and counted,
                touched=touched,
                deltas=deltas,
                anySub=self.orderRefs,
            )
            found = list(found) + unbuilt
            if local:
                # a reopened BRep of a round-off-dependent result may itself be invalid (ops#1370:
                # Windows' corner blends of FilletLoftRing): validity is checked where it's computed
                if passName != "roundtrip":
                    found += invalidShapes(doc)
                # a refusal turned into a result is one clean solid in every pass (review gen9a-r1 T2)
                found += notOneCleanSolid(
                    doc, CompatRecord.builtObjects(CompatRecord.deltasFor(self.intended.get(stem), passName))
                )
            else:
                # a refusal turned into a result must be a valid solid (R3), its BRep checked here
                found += invalidShapes(
                    doc, CompatRecord.builtObjects(CompatRecord.deltasFor(self.intended.get(stem), passName))
                )
            lines += [f"{stem}: {line}" for line in found]
            drifts.append(drift)
            if found:
                name = f"{self.label.replace('/', '-')}.{passName}.{stem}"
                if rehearsal:
                    name = "rehearsal-" + name
                base = os.path.join(self.report, name)
                CompatRecord.dump(expected[stem], base + ".expected.json")
                CompatRecord.dump(actual, base + ".actual.json")
        worst = max(drifts, key=lambda d: d["abs"]) if drifts else None
        self.result[passName] = {
            "differences": lines,
            "drift": worst,
            "compareSeconds": time.perf_counter() - t0,
        }

    def run(self, stage, names, roundTrip):
        t0 = time.perf_counter()
        _mark(self.label + "/open")
        docs = self.open()
        openSeconds = time.perf_counter() - t0
        # a naming migration, forced or of an older generation, touches what it migrates at the open
        self.compare(
            "open", docs, self.opened, stage, names, touched=stage != "rehearsal" and not self.older
        )
        # pass 5 (PR E1): the difference check's own record of the file as read
        checkBefore = (
            {stem: CompatCheck._record(doc) for stem, doc in docs.items()} if roundTrip else None
        )
        _mark(self.label + "/recompute")
        t1 = time.perf_counter()
        everything = list(App.listDocuments().values())
        for doc in everything:
            for obj in doc.Objects:
                obj.touch()
        # documents loaded through a link first, then the opened ones in their order
        opened = {d.Name for d in docs.values()}
        for doc in [d for d in everything if d.Name not in opened] + list(docs.values()):
            doc.recompute()
        recomputed = time.perf_counter()
        recomputeStage = "recompute" if stage == "open" else stage
        self.compare("recompute", docs, self.recomputed, recomputeStage, names)
        if checkBefore is not None:
            self.checkPass5(docs, checkBefore)
        self.result["seconds"] = {"open": openSeconds, "recompute": recomputed - t1}
        if roundTrip:
            _mark(self.label + "/roundtrip")
            releases = {}
            for stem, doc in docs.items():
                doc.save()
                releases[stem] = _documentAttribute(doc.FileName, "ForkRelease")
            _closeAll()
            docs = self.open()
            self.compare("roundtrip", docs, self.roundTripped, "recompute", names)
            self.result["roundtrip"]["releases"] = releases
            if self.rollForward:
                self.rollForwardPass(docs, names)
        _mark(self.label + "/end")
        _closeAll()

    def checkPass5(self, docs, checkBefore):
        """Pass 5 (3.3, PR E1): the difference check's comparison of the file as read with this
        recompute (CompatCheck.compareRecords, at its tolerance, its objects left out) finds
        exactly the objects whose delta entries change a value between the open and the
        recompute pass by more than that tolerance; and its record of the file as read equals the
        generation's at-open record."""
        lines = []
        for stem, doc in docs.items():
            before = checkBefore[stem]
            opened = CompatCheck._reduced(json.loads(json.dumps(self.opened[stem])))
            found, _ = CompatRecord.compare(
                opened,
                before,
                "open",
                tolerance=self.openTolerance,
                names=False,
                touched=False,
                deltas=CompatRecord.deltasFor(self.intended.get(stem), "open"),
                allDeltas=False,
            )
            lines += [f"{stem}: as read: {line}" for line in found]
            if self.platformLocal:
                continue  # the check's own comparison is a cross-platform recompute's
            notCompared = CompatCheck.notComparedOf(doc)
            notCompared.update(CompatCheck.stillTouched(doc, notCompared))
            after = CompatCheck._record(doc)
            if self.orderCounts:
                # an order mark's other-platform half (rule 2): the check's comparison is a
                # cross-platform recompute's in its face, edge and vertex counts only
                before, after = (CompatRecord.orderLocalForm(r) for r in (before, after))
            differing = CompatCheck.compareRecords(before, after, notCompared)
            expected = expectedCheckObjects(self.intended.get(stem))
            for name in sorted(set(differing) - expected):
                lines += [f"{stem}: check found {name}: {line}" for line in differing[name][:5]]
            built = CompatRecord.builtObjects(CompatRecord.deltasFor(self.intended.get(stem), "recompute"))
            savedTouched = savedTouchedObjects(os.path.join(self.folder, stem + ".FCStd"))
            for name in sorted(expected - set(differing)):
                # A refusal saved Touched is held by the check ("not compared") and never compared,
                # so the check reports it by that line, not as a difference (c909, ops#673
                # 7500060696): all three of its conditions, else the miss stands
                why = heldAsNotCompared(name, savedTouched, notCompared, built)
                if why is None:
                    line = f"{stem}: {name} reported as not compared (saved Touched, refused -> built)"
                    self.result.setdefault("checkHeld", []).append(line)
                    print(f"COMPAT CHECK HELD {line}")
                    continue
                lines.append(
                    f"{stem}: check missed {name} (its delta changes it at the recompute; "
                    f"held as not compared: {why})"
                )
        self.result["check"] = {"differences": lines, "drift": None}

    def rollForwardPass(self, docs, names):
        """Features the recompute pass can't reach (held below the reorder bar) recomputed by
        the model's step (`models.ROLL_FORWARD`), and compared with the saved record: their
        shapes as computed before the bar was rolled back. `touched` is left out (they were
        held when saved)."""
        _mark(self.label + "/rollforward")
        held = self.rollForward(docs)
        lines, drifts = [], []
        for stem, doc in docs.items():

            def only(record, touched=None):
                objects = {}
                for name in held:
                    entry = dict(record["objects"][name])
                    if touched is not None:
                        entry["touched"] = touched
                    objects[name] = entry
                return {"objects": objects}

            # recomputed by the step: no longer Touched (a step that recomputes nothing is red)
            actual = only(CompatRecord.record(doc, names=names))
            compared = (only(self.saved[stem], touched=False), actual)
            if self.older:
                compared = olderForm(*compared)
            unbuilt = []
            deltas = (
                None
                if self.platformLocal
                else CompatRecord.deltasFor(self.intended.get(stem), "recompute")
            )
            if self.platformLocal:
                built, unbuilt = CompatRecord.recordWithBuilt(
                    compared[0], CompatRecord.deltasFor(self.intended.get(stem), "recompute")
                )
                compared = tuple(platformLocalForm(r) for r in (built, compared[1]))
            elif self.orderCounts:
                # an order mark's other-platform half (notes/compat-platform-order.md, rule 2)
                compared = tuple(CompatRecord.orderLocalForm(r) for r in compared)
                deltas = CompatRecord.orderLocalDeltas(deltas)
            found, drift = CompatRecord.compare(
                compared[0],
                compared[1],
                "recompute",
                tolerance=self.crossPlatform,
                names=names and not self.platformLocal and not self.orderCounts,
                deltas=deltas,
                allDeltas=False,
                anySub=self.orderRefs,
            )
            found = list(found) + unbuilt
            if self.platformLocal:
                found += invalidShapes(doc)
                found += notOneCleanSolid(
                    doc, CompatRecord.builtObjects(CompatRecord.deltasFor(self.intended.get(stem), "recompute"))
                )
            else:
                found += invalidShapes(
                    doc, CompatRecord.builtObjects(CompatRecord.deltasFor(self.intended.get(stem), "recompute"))
                )
            lines += [f"{stem}: {line}" for line in found]
            drifts.append(drift)
        self.result["rollforward"] = {
            "differences": lines,
            "drift": max(drifts, key=lambda d: d["abs"]) if drifts else None,
            "objects": held,
        }


def platformLocalForm(record):
    """A record as a platform-local model's other-platform half is compared after the open
    (notes/compat-platform-local.md, ops#1370): each shape by its type and solid count only (a
    null shape stays null); objects, types, properties, references, Touched states and the rest in
    full."""
    record = json.loads(json.dumps(record))
    for entry in record.get("objects", {}).values():
        shape = entry.get("shape")
        if isinstance(shape, dict):
            solids = (shape.get("counts") or [None])[0]
            entry["shape"] = {"type": shape.get("type"), "solids": solids}
    return record


def invalidShapes(doc, only=None):
    """Difference lines for the objects of `doc` (or only those named in `only`) whose non-null
    shape is not valid: a platform-local model's, or a refusal a delta turned into a result
    (notes/compat-refusal-before-state.md)."""
    lines = []
    for obj in doc.Objects:
        if only is not None and obj.Name not in only:
            continue
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            continue
        if not shape.isValid():
            why = "platform-local model" if only is None else "a refusal its delta turned into a result"
            lines.append(f"{obj.Name}: shape is not valid ({why})")
    if only is not None:
        lines += notOneCleanSolid(doc, only)
    return lines


def notOneCleanSolid(doc, only):
    """Difference lines for the objects of `doc` named in `only` (refusals a delta turned into
    a result) whose non-null shape isn't one clean solid (`oneCleanSolid`)."""
    lines = []
    for obj in doc.Objects:
        shape = getattr(obj, "Shape", None) if obj.Name in only else None
        if shape is not None and not shape.isNull() and not oneCleanSolid(shape):
            lines.append(
                f"{obj.Name}: a refusal its delta turned into a result is not one solid with every "
                f"face and edge its own ({len(shape.Solids)} solids, {len(shape.Faces)} faces)"
            )
    return lines


def oneCleanSolid(shape):
    """Whether `shape` is one solid, with no face, edge or vertex outside it (review gen9a-r1 T2)."""
    if len(shape.Solids) != 1:
        return False
    solid = shape.Solids[0]
    return (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)) == (
        len(solid.Faces), len(solid.Edges), len(solid.Vertexes))


def heldAsNotCompared(name, savedTouched, notCompared, built):
    """None when pass 5 counts object `name`, which the check did not find, as reported: it was saved
    Touched (`savedTouched`, from the saved file's own Document.xml), the check's not-compared set
    names it, and its recompute delta is `built` (c909, ops#673 7500060696). Otherwise each
    condition, yes or no, for the miss's message."""
    held = {
        "saved Touched": name in savedTouched,
        "named not compared": name in notCompared,
        "built row": name in built,
    }
    if all(held.values()):
        return None
    return ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in held.items())


def savedTouchedObjects(path):
    """The objects the file at `path` was saved with Touched="1" (its Document.xml's Objects list)."""
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("Document.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return set()
    objects = re.search(r"<Objects[\s>].*?</Objects>", xml, re.S)
    names = set()
    for tag in re.findall(r"<Object\s[^>]*>", objects.group(0) if objects else ""):
        name = re.search(r'\sname="([^"]*)"', tag)
        if name and re.search(r'\sTouched="1"', tag):
            names.add(name.group(1))
    return names


def expectedCheckObjects(deltas):
    """The objects the difference check must find in a generation file (pass 5): those with a
    field whose value at the open (the delta's open-pass entry, else the saved value) and after
    the recompute (its recompute-pass entry, else the saved value) differ by more than the
    check's tolerance."""
    openDeltas = CompatRecord.deltasFor(deltas, "open") or {}
    recomputeDeltas = CompatRecord.deltasFor(deltas, "recompute") or {}
    rel, floor = CompatRecord.CROSS_PLATFORM_TOLERANCE
    found = set()
    for where in set(openDeltas) | set(recomputeDeltas):
        if where.endswith(".names") or CompatRecord.GUESSES_KEY.fullmatch(where):
            # FreeCAD-CH (ops#1377, ops#1374): the check compares no names or guess records
            # (CompatCheck._reduced drops them), so such an entry alone doesn't make it find an object
            continue
        o, r = openDeltas.get(where), recomputeDeltas.get(where)
        if "built" in (r or {}):
            # a refusal the recompute turns into a result (notes/compat-refusal-before-state.md):
            # the check reads the refusal and recomputes the result (`built` never holds at the open)
            found.add(re.split(r"[.:\s\[]", where, maxsplit=1)[0])
            continue
        if o is not None and r is not None:
            a, b = o.get("new", CompatRecord.ABSENT), r.get("new", CompatRecord.ABSENT)
        else:
            entry = o or r
            old = entry.get("old", CompatRecord.ABSENT)
            new = entry.get("new", CompatRecord.ABSENT)
            a, b = (new, old) if o is not None else (old, new)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
            if abs(a - b) <= max(floor, rel * max(abs(a), abs(b))):
                continue
        elif CompatRecord.sameValue(a, b):
            continue
        found.add(re.split(r"[.:\s\[]", where, maxsplit=1)[0])
    return found


def _guessKey(guess):
    return (guess.get("property") or "", guess.get("index", -1), guess.get("original") or "")


def olderForm(expected, actual, atOpen=False):
    """The two records of an object set as an older generation is compared (module docstring): a
    guess record the saved file holds must still be there for the same reference and original; the
    records the migration adds, and a changed kind or alternatives, are left out of both. `atOpen`
    (before any recompute): a reference the open reports broken, because its name now gives an
    element that moved, is left out too; the recompute migration re-derives it, and the recompute
    pass compares it."""
    exp, act = dict(expected), dict(actual)
    exp["objects"], act["objects"] = dict(expected["objects"]), dict(actual["objects"])
    for name, e in expected["objects"].items():
        a = actual["objects"].get(name)
        if a is None:
            continue
        if atOpen:
            pending = [
                ref
                for ref, entry in a.get("refs", {}).items()
                if entry.get("key") == {"broken": True}
                and e.get("refs", {}).get(ref, {}).get("key") != {"broken": True}
            ]
            if pending:
                e, a = dict(e), dict(a)
                for side in (e, a):
                    side["refs"] = {
                        r: v for r, v in side.get("refs", {}).items() if r not in pending
                    }
                exp["objects"][name], act["objects"][name] = e, a
        wanted = sorted({_guessKey(g) for g in e.get("guesses", [])})
        present = {_guessKey(g) for g in a.get("guesses", [])}
        e2, a2 = dict(e), dict(a)
        for entry, keys in ((e2, wanted), (a2, [k for k in wanted if k in present])):
            if keys:
                entry["guesses"] = [list(k) for k in keys]
            else:
                entry.pop("guesses", None)
        # FreeCAD-CH (ops#1374): a guesses entry checks nothing on this reduced form
        e2[CompatRecord.OLDER_GUESSES] = True
        exp["objects"][name], act["objects"][name] = e2, a2
    return exp, act


def childMain(outPath):
    """Runs every generation's models through the passes and writes the results as JSON.

    FREECAD_COMPAT_CHILD=gate runs the open, recompute and round-trip passes; =rehearsal runs
    open and recompute with the naming migration forced (the parent sets the test aid)."""
    kind = os.environ.get("FREECAD_COMPAT_CHILD", "gate")
    work = os.path.realpath(
        tempfile.mkdtemp(prefix=f"{kind}-", dir=os.environ.get("FREECAD_COMPAT_WORK"))
    )
    report = os.environ.get("FREECAD_COMPAT_REPORT") or work
    os.makedirs(report, exist_ok=True)
    result = {
        "kind": kind,
        "work": work,
        "report": report,
        "forkRelease": App.getForkRelease(),
        "namingRevision": buildNamingRevision(work),
        "namesSkipped": [],
        "older": [],
        "skipped": {},
        "steps": {},
    }
    # The revision the gate pass compares with: the rehearsal's own forced bump is one above it.
    gateRevision = result["namingRevision"] - (1 if kind == "rehearsal" else 0)
    for gen, genFolder in generations().items():
        try:
            info = manifest(genFolder)
        except Exception as e:
            result["steps"][gen] = {"error": f"{gen}: no readable MANIFEST ({e})"}
            continue
        if (
            kind == "rehearsal"
            and isinstance(info.get("namingRevision"), int)
            and info["namingRevision"] < gateRevision
        ):
            # the gate pass migrates an older generation for real, and a name that moved is
            # then the normal outcome; the rehearsal, which has no real change, expects none
            result["skipped"][
                gen
            ] = f"naming revision {info['namingRevision']}, this build's {gateRevision}"
            continue
        names = kind == "gate" and info.get("namingRevision") == result["namingRevision"]
        older = (
            kind == "gate"
            and isinstance(info.get("namingRevision"), int)
            and info["namingRevision"] < result["namingRevision"]
        )
        if older:
            result["older"].append(gen)
        if kind == "gate" and not names:
            result["namesSkipped"].append(
                f"{gen} (naming revision {info.get('namingRevision')}, this build's "
                f"{result['namingRevision']})"
            )
        stage = "open" if kind == "gate" else "rehearsal"
        for model, stems in info["models"].items():
            orders = ["ordered"]
            if kind == "gate" and len(stems) > 1:
                orders.append("alone")
            for order in orders:
                label = f"{gen}/{model}/{order}"
                step = None
                try:
                    step = _Step(label, genFolder, model, stems, order, work, report, older,
                                 forced=kind == "rehearsal")
                    step.run(stage, names, roundTrip=kind == "gate")
                    step.result["names"] = names
                    result["steps"][label] = step.result
                    passes = [v for v in step.result.values() if isinstance(v, dict)]
                    if not any(p.get("differences") for p in passes):
                        shutil.rmtree(step.folder, ignore_errors=True)
                except Exception:
                    _mark(label + "/end")
                    partial = step.result if step else {}
                    partial["error"] = traceback.format_exc()
                    result["steps"][label] = partial
                    try:
                        _closeAll()
                    except Exception:
                        pass
    with open(outPath, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1, sort_keys=True)


CHILD_SCRIPT = """\
import os, traceback
try:
    import FreeCAD
    FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Document").SetBool(
        "MigrateNamingOnOpen", False)
    from PartDesignTests.Compat import TestCompatCorpus
    TestCompatCorpus.childMain(os.environ["FREECAD_COMPAT_CHILD_OUT"])
except Exception:
    with open(os.environ["FREECAD_COMPAT_CHILD_OUT"] + ".error", "w") as fh:
        fh.write(traceback.format_exc())
os._exit(0)
"""

# Saves every model into FREECAD_COMPAT_FRESH, a fresh generation (TestCompatCorpus.testFresh...)
FRESH_SCRIPT = """\
import os, traceback
try:
    from PartDesignTests.Compat import make_generation
    make_generation.generate(os.environ["FREECAD_COMPAT_FRESH"])
except Exception:
    with open(os.environ["FREECAD_COMPAT_FRESH"] + ".error", "w") as fh:
        fh.write(traceback.format_exc())
os._exit(0)
"""


# ---------------------------------------------------------------------------------------------
# The parent: starts the children, reads their results and logs
# ---------------------------------------------------------------------------------------------


def _freecadCmd():
    from PartDesignTests.TestNamingDump import _freecadCmd

    return _freecadCmd()


def segments(log):
    """{label: [console lines]} of the child's log, split at its markers."""
    out = {}
    current = None
    for line in ANSI.sub("", log).splitlines():
        if line.startswith(MARKER):
            label = line[len(MARKER) :].strip()
            current = None if label.endswith("/end") else label
            if current:
                out.setdefault(current, [])
            continue
        if current is not None and line.strip():
            out[current].append(line)
    return out


_children = None


def children():
    """{"gate": result, "rehearsal": result}, each with its log's segments under "console".
    Runs the two children once per process, in parallel."""
    global _children, _work
    if _children is not None:
        return _children
    _work = work = os.path.realpath(tempfile.mkdtemp(prefix="compat-gate-"))
    _children = runChildren(corpusFolder(), ("gate", "rehearsal"), work)
    return _children


def runChildren(corpus, kinds, work, offset=0):
    """{kind: result} of the children (`kinds`: "gate", "rehearsal") run in parallel over the
    generations in `corpus`, each with its log's segments under "console". `offset` raises the
    gate's naming revision by the test aid (and the rehearsal's, which is one above the gate's), so
    every generation in the corpus is an older one."""
    script = os.path.join(work, "child.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(CHILD_SCRIPT)
    runs = {}
    for kind in kinds:
        env = dict(os.environ)
        env.pop("FREECAD_TEST_NAMING_REVISION_OFFSET", None)
        env["FREECAD_COMPAT_CORPUS"] = corpus
        env["FREECAD_COMPAT_WORK"] = work
        env["FREECAD_COMPAT_CHILD"] = kind
        # passes 1-4 read the file as it was saved: no check and no naming migration at the open
        # (3.3; CHILD_SCRIPT turns MigrateNamingOnOpen off); pass 5 runs the check's comparison
        env["FREECAD_COMPAT_CHECK"] = "0"
        if kind == "rehearsal":
            env["FREECAD_TEST_NAMING_REVISION_OFFSET"] = str(offset + 1)
        elif offset:
            env["FREECAD_TEST_NAMING_REVISION_OFFSET"] = str(offset)
        out = os.path.join(work, kind + ".json")
        env["FREECAD_COMPAT_CHILD_OUT"] = out
        logPath = os.path.join(work, kind + ".log")
        log = open(logPath, "w")
        proc = subprocess.Popen(
            [_freecadCmd(), script], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=work
        )
        runs[kind] = (proc, out, log, logPath)
    found = {}
    deadline = time.monotonic() + CHILD_TIMEOUT
    for kind, (proc, out, log, logPath) in runs.items():
        timedOut = False
        try:
            proc.wait(timeout=max(1.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            timedOut = True
        log.close()
        with open(logPath, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if os.path.isfile(out):
            with open(out, encoding="utf-8") as fh:
                result = json.load(fh)
        else:
            error = out + ".error"
            if os.path.isfile(error):
                reason = open(error).read()
            else:
                markers = [l for l in text.splitlines() if l.startswith(MARKER)]
                last = markers[-1][len(MARKER) :] if markers else "before the first model"
                how = f"timed out after {CHILD_TIMEOUT} s" if timedOut else "crashed"
                reason = f"{how} (exit {proc.returncode}) in step {last} (log {logPath})"
            result = {"ERROR": reason}
        result["console"] = segments(text)
        result["log"] = logPath
        result["fullLog"] = text
        found[kind] = result
    return found


def freshCorpus(work):
    """(corpus folder, None) of a fresh generation of every model saved by this build in `work`
    (FRESH_SCRIPT, in a child FreeCADCmd), or (None, why) if it saved none."""
    script = os.path.join(work, "fresh.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(FRESH_SCRIPT)
    # not named gen<k> while it is saved: make_generation would check the platform of its half
    folder = os.path.join(work, "fresh")
    env = dict(os.environ)
    env.pop("FREECAD_TEST_NAMING_REVISION_OFFSET", None)
    env["FREECAD_COMPAT_FRESH"] = folder
    logPath = os.path.join(work, "fresh.log")
    with open(logPath, "w") as log:
        proc = subprocess.Popen(
            [_freecadCmd(), script], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=work
        )
        try:
            proc.wait(timeout=CHILD_TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            return None, f"timed out after {CHILD_TIMEOUT} s (log {logPath})"
    if os.path.isfile(folder + ".error"):
        with open(folder + ".error", encoding="utf-8", errors="replace") as fh:
            return None, fh.read()
    if not os.path.isfile(os.path.join(folder, "MANIFEST")):
        return None, f"crashed (exit {proc.returncode}): no MANIFEST (log {logPath})"
    corpus = os.path.join(work, "corpus")
    os.makedirs(corpus)
    os.rename(folder, os.path.join(corpus, "gen0"))
    return corpus, None


_work = None


def _badLines(lines):
    return [line for line in lines if any(bad in line for bad in BAD_LINES)]


def _allClean():
    """Whether both children ran and every step passed (then the temporary folder goes)."""
    for result in (_children or {}).values():
        if "ERROR" in result:
            return False
        for label, step in result["steps"].items():
            if "error" in step:
                return False
            for passName, found in step.items():
                if isinstance(found, dict) and found.get("differences"):
                    return False
                if _badLines(result["console"].get(f"{label}/{passName}", [])):
                    return False
    return True


def tearDownModule():
    if _work and _allClean() and not os.environ.get("FREECAD_COMPAT_KEEP"):
        shutil.rmtree(_work, ignore_errors=True)


def recordedBroken(label, rehearsal=False):
    """How many references the generation's delta files record as going broken in the segment
    `label` ("gen5/Model/ordered/recompute"): exact entries `<ref>.broken` with new true that hold
    in the segment's pass (ops#1223 E2, coordinator c882: an intended change under R3); with
    `rehearsal`, in the rehearsal's pass (keys "@rehearsal-<pass>": ops#1216, c909)."""
    gen, model, _, passName = label.split("/")[:4]
    folder = generations().get(gen)
    if not folder:
        return 0
    count = 0
    for entries in CompatRecord.loadDeltas(folder, model).values():
        for where, entry in (CompatRecord.deltasFor(entries, passName, rehearsal) or {}).items():
            if where.endswith(").broken") and entry.get("exact") is True and entry.get("new") is True:
                count += 1
    return count


def migrationProblems(console, gens, recorded=None):
    """(problems, totals) of the naming migration's console lines in the segments of the
    generations `gens`: a line with broken references is a problem, and so is no migrated
    reference at all (the older path didn't run). totals: (migrated, moved back to their element).
    `recorded(label)`, if given, is how many broken references the segment's delta files record
    (`recordedBroken`): exactly that many is no problem.
    """
    problems = []
    migrated = moved = 0
    for label, lines in sorted(console.items()):
        if label.split("/")[0] not in gens:
            continue
        brokenLines, brokenInSegment = [], 0
        for line in lines:
            found = MIGRATION.search(line)
            if not found:
                continue
            total, back, broken = (int(found.group(i)) for i in (2, 3, 4))
            migrated += total
            moved += back
            if broken:
                brokenLines.append(f"{label}: {broken} of {total} references broken: {line}")
                brokenInSegment += broken
        # the segment's documents together (each prints its own line) against its delta files
        if brokenLines and not (recorded and brokenInSegment == recorded(label)):
            problems += brokenLines
    if not migrated:
        problems.append(f"the migration ran on no reference of {sorted(gens)}")
    return problems, (migrated, moved)


def _sameEntry(a, b):
    """Two delta entries for one field hold the same change: exactly for an exact or a names entry,
    a float's old and new within the entries' tolerance. A built entry (`<Object>.built`, an object
    that refused and now builds) holds its result fields: the same fields exactly, with the names
    set aside, since the rehearsal compares no names (FreeCAD-CH, ops#1431: gen9 FilletHipWedge's
    Fillet, the first built entry in a rehearsed generation)."""
    if any(isinstance(e.get("built"), dict) for e in (a, b)):
        try:
            x, y = ({k: v for k, v in e["built"].items() if k != "names"} for e in (a, b))
        except (KeyError, AttributeError):
            return False
        return CompatRecord.sameValue(x, y)
    if any(e.get("exact") is True or "lines" in e for e in (a, b)):
        return all(
            CompatRecord.sameValue(a.get(k, CompatRecord.ABSENT), b.get(k, CompatRecord.ABSENT))
            for k in ("exact", "old", "new", "lines")
        )
    try:
        rel = max(a.get("rel", CompatRecord.DELTA_TOLERANCE[0]), b.get("rel", CompatRecord.DELTA_TOLERANCE[0]))
        floor = max(a.get("abs", CompatRecord.DELTA_TOLERANCE[1]), b.get("abs", CompatRecord.DELTA_TOLERANCE[1]))
        return all(
            abs(a[k] - b[k]) <= max(floor, rel * max(abs(a[k]), abs(b[k]))) for k in ("old", "new")
        )
    except (KeyError, TypeError):
        return False


def rehearsalEntryProblems(entries):
    """FreeCAD-CH (ops#1216, the skeptic's F1 and F4): a stem's rehearsal entries ("<where>
    @rehearsal-<pass>") against its gate entries, as lines. The rehearsal shows the gate's change
    plus what its forced migration breaks, so in each rehearsed pass (open, recompute) every
    rehearsal entry is the gate's entry for the same field and pass, and every gate entry has its
    rehearsal one, except:
    - a reference the rehearsal records as broken (an exact `<ref>.broken`, new true): that
      reference's own fields, and its owner's `invalid`, on the rehearsal's side; every entry of
      the owner (the datum that failed keeps its old place) on the gate's side;
    - a names entry (the rehearsal compares no names).
    The rehearsal has no round trip: a "@rehearsal-roundtrip" key is a problem. A stem with no
    rehearsal key isn't checked (its generation isn't rehearsed, or its rehearsal goes red at
    run time)."""
    problems = []
    keys = [CompatRecord.PASS_KEY.fullmatch(k) for k in entries]
    if not any(m and m["rehearsal"] for m in keys):
        return problems
    for m in keys:
        if m and m["rehearsal"] and m["pass"] == "roundtrip":
            problems.append(f"{m.string}: the rehearsal has no round trip")
    for passName in ("open", "recompute"):
        gate = CompatRecord.deltasFor(entries, passName) or {}
        rehearsal = CompatRecord.deltasFor(entries, passName, rehearsal=True) or {}
        refs, owners = [], set()
        for where, entry in rehearsal.items():
            if where.endswith(").broken") and entry.get("exact") is True and entry.get("new") is True:
                refs.append(where[: -len(".broken")] + ".")
                owners.add(where.split(".", 1)[0])
        for where, entry in sorted(rehearsal.items()):
            if any(where.startswith(r) for r in refs) or where in {o + ".invalid" for o in owners}:
                continue
            known = gate.get(where)
            if known is None:
                problems.append(f"{where} @rehearsal-{passName}: not in the gate's {passName} pass")
            elif not _sameEntry(known, entry):
                problems.append(f"{where} @rehearsal-{passName}: differs from the gate's {passName} entry")
        for where in sorted(gate):
            if where.endswith(".names") or where.split(".", 1)[0] in owners:
                continue
            if where not in rehearsal:
                problems.append(f"{where}: the gate's {passName} entry has no rehearsal one")
    return problems


# a rehearsal entry's key, "<where> @rehearsal-<pass>" (ops#1216; CompatRecord.PASS_KEY's rehearsal form)
REHEARSAL_KEY = re.compile(r"^(?P<where>.+) @rehearsal-(?P<pass>open|recompute|roundtrip)$", re.S)


def rehearsalRecorded(label):
    """FreeCAD-CH (ops#1374 gate rule (a) with ops#1216's rehearsal entries; c909's ruling (x),
    ops#673 7502122220; notes/compat-rehearsal-counts.md): ({document: (moved, broken)}, clashes)
    for the rehearsal's segment `label` ("gen7/Model/ordered/recompute"). Per document (a delta
    stem): the counts the model's forcedMigration section pins (`CompatRecord.forcedCounts`), plus,
    to broken, the references its rehearsal entries record as broken in the segment's pass (exact
    `<ref>.broken @rehearsal-<pass>`, new true). The rehearsal's forced migration must give exactly
    that. `clashes` are lines for a reference recorded in both forms (a forcedMigration entry on it
    and a rehearsal `.broken` entry): it would count twice, so the gate fails on it."""
    parts = label.split("/")
    folder = generations().get(parts[0]) if len(parts) > 3 else None
    if not folder:
        return {}, []
    model, passName = parts[1], parts[3]
    counts = dict(CompatRecord.forcedCounts(folder, model))
    forced = (
        CompatRecord.loadDeltas(folder, model, forced=True)
        if CompatRecord.hasForced(folder, model)
        else {}
    )
    clashes = []
    for stem, entries in CompatRecord.loadDeltas(folder, model).items():
        refs = []
        for key, entry in entries.items():
            found = REHEARSAL_KEY.fullmatch(key)
            if not (found and found["pass"] == passName):
                continue
            where = found["where"]
            if where.endswith(").broken") and entry.get("exact") is True and entry.get("new") is True:
                refs.append(where[: -len("broken")])
        if not refs:
            continue
        moved, broken = counts.get(stem, (0, 0))
        counts[stem] = (moved, broken + len(refs))
        forcedKeys = [
            (CompatRecord.PASS_KEY.fullmatch(k) or {"where": k})["where"] for k in forced.get(stem, {})
        ]
        for ref in refs:
            if any(k.startswith(ref) for k in forcedKeys):
                clashes.append(
                    f"{label}: {stem}: {ref}broken is recorded both in the forcedMigration section "
                    f"and as a rehearsal entry: it would count twice"
                )
    return counts, clashes


def rehearsalProblems(console, recorded=None):
    """(problems, migrated) of the rehearsal's migration lines. Without `recorded`, a reference
    moved back to its element is a problem, and so is a broken one. With it, `recorded(label)` is
    `rehearsalRecorded`'s ({document: (moved, broken)}, clashes): each document's line must give
    exactly its recorded counts ((0, 0) for one not recorded), and each clash is a problem
    (ops#1374 rule (a) with ops#1216's rehearsal entries, c909 (x): a result change that moves a
    referenced element breaks the reference under a forced migration; the gate's pass, which keeps
    it by name, still allows none)."""
    problems, migrated = [], 0
    for label, lines in sorted(console.items()):
        counts, clashes = recorded(label) if recorded else ({}, [])
        problems += clashes
        for line in lines:
            found = MIGRATION.search(line)
            if not found:
                continue
            total, moved, broken = (int(found.group(i)) for i in (2, 3, 4))
            migrated += total
            if recorded is None:
                if moved:
                    problems.append(f"{label}: {moved} of {total} references moved back: {line}")
                if broken:
                    problems.append(f"{label}: {broken} of {total} references broken: {line}")
                continue
            pinned = counts.get(found.group(1), (0, 0))
            if (moved, broken) != pinned:
                problems.append(
                    f"{label}: {moved} moved back and {broken} broken of {total} references, but "
                    f"the delta records {pinned} (forcedMigration counts plus rehearsal entries): {line}"
                )
    return problems, migrated


def rewriteDocument(path, edit):
    """Replaces the Document.xml of the FCStd `path` by edit(xml); the other members stay."""
    with zipfile.ZipFile(path) as z:
        members = [(info, z.read(info.filename)) for info in z.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in members:
            if info.filename == "Document.xml":
                data = edit(data.decode("utf-8")).encode("utf-8")
            z.writestr(info.filename, data)


_SUB = re.compile(r'<Sub value="([^"]*)" shadow="([^"]*)" fp="([^"]*)"')


def rewriteSub(xml, owner, prop, value, donor, parts):
    """The stored reference of `owner.prop` to the element `value` rewritten with what the one to
    `donor` stores: `parts` is "shadow" (its mapped name; the index name after the last dot
    stays), "fp" (its fingerprint) or both. The rest of the entry is kept."""
    start = xml.index(f'<Object name="{owner}"')
    start = xml.index(f'<Property name="{prop}"', start)
    end = xml.index("</Property>", start)
    subs = {m.group(1): m for m in _SUB.finditer(xml, start, end)}
    mine, other = subs[value], subs[donor]
    shadow = other.group(2).rsplit(".", 1)[0] + "." + mine.group(2).rsplit(".", 1)[1]
    replacement = (
        f'<Sub value="{value}" shadow="{shadow if "shadow" in parts else mine.group(2)}" '
        f'fp="{other.group(3) if "fp" in parts else mine.group(3)}"'
    )
    return xml[: mine.start()] + replacement + xml[mine.end() :]


def subsetCorpus(work, models, tamper=None, files=None):
    """A corpus folder in `work` holding the first generation's `models`; `tamper`
    {model: function(oracle)} edits an oracle first, `files` {stem: function(path)} a saved file
    (before the MANIFEST hashes it). Returns the folder, a corpus for FREECAD_COMPAT_CORPUS."""
    source = next(iter(generations().values()))
    info = manifest(source)
    target = os.path.join(work, "corpus", os.path.basename(source))
    os.makedirs(target)
    kept = {model: info["models"][model] for model in models}
    for model, stems in kept.items():
        for stem in stems:
            shutil.copy2(os.path.join(source, stem + ".FCStd"), target)
            if files and stem in files:
                files[stem](os.path.join(target, stem + ".FCStd"))
        oracle = CompatRecord.load(os.path.join(source, model + ".oracle.json"))
        if tamper and model in tamper:
            tamper[model](oracle)
        CompatRecord.dump(oracle, os.path.join(target, model + ".oracle.json"), compact=True)
    files = {}
    for fileName in os.listdir(target):
        with open(os.path.join(target, fileName), "rb") as fh:
            files[fileName] = hashlib.sha256(fh.read()).hexdigest()
    with open(os.path.join(target, "MANIFEST"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(
            {
                "format": info["format"],
                "generation": info.get("generation"),
                "models": kept,
                "namingRevision": info["namingRevision"],
                "files": files,
            },
            fh,
            indent=1,
            sort_keys=True,
        )
    # the models' delta files, beside the MANIFEST as in the generation
    for model in kept:
        delta = os.path.join(source, model + ".delta.json")
        if os.path.isfile(delta):
            shutil.copy2(delta, target)
    return os.path.join(work, "corpus")


def _printDrift(kind, passName, steps):
    worst = None
    for label, step in steps.items():
        drift = (step.get(passName) or {}).get("drift")
        if drift and (worst is None or drift["abs"] > worst[1]["abs"]):
            worst = (label, drift)
    if worst:
        label, drift = worst
        print(
            f"COMPAT-DRIFT {sys.platform} {kind} {passName}: abs={drift['abs']:.3e} "
            f"rel={drift['rel']:.3e} at {label} {drift['where']}"
        )


class TestCompatCorpus(unittest.TestCase):
    """The CI reopen gate: every committed generation reopens unchanged (module docstring)."""

    def child(self, kind):
        result = children()[kind]
        self.assertNotIn("ERROR", result, f"{kind} child: {result.get('ERROR')}")
        # the rehearsal runs nothing when every generation is already older than the build
        self.assertTrue(
            result["steps"] or result.get("skipped"), f"{kind} child ran no model ({result['log']})"
        )
        return result

    def saySkipped(self, result):
        for gen, why in sorted(result.get("skipped", {}).items()):
            print(
                f"COMPAT-REHEARSAL {gen} not rehearsed ({why}): the gate pass migrates it for real"
            )

    def checkPass(self, kind, passName, optional=False):
        """Fails for each step whose pass differs or logged a lost reference. `optional`: only
        the steps that ran the pass (returns how many did)."""
        result = self.child(kind)
        _printDrift(kind, passName, result["steps"])
        ran = 0
        for label, step in result["steps"].items():
            if optional and "error" not in step and passName not in step:
                continue
            ran += 1
            if step.get("platformLocal") and passName != "open":
                print(f"COMPAT-PLATFORM-LOCAL {label} {passName}: {step['platformLocal']}")
            if step.get("openCrossTolerance") and passName in ("open", "check"):
                print(f"COMPAT-OPEN-CROSS {label} {passName}: {step['openCrossTolerance']}")
            order = step.get("platformOrder") or {}
            rules = [rule for rule in ("references", "counts")
                     if order.get(rule) and (rule == "references" or passName != "open")]
            if rules:
                # never silent (notes/compat-platform-order.md)
                print(f"COMPAT-PLATFORM-ORDER {label} {passName} ({', '.join(rules)}): {order['reason']}")
            with self.subTest(model=label, passName=passName):
                self.assertNotIn("error", step, f"{label}: {step.get('error')}")
                found = step.get(passName)
                self.assertIsNotNone(found, f"{label}: no {passName} pass")
                problems = list(found["differences"])
                problems += [
                    f"console: {line}"
                    for line in _badLines(result["console"].get(f"{label}/{passName}", []))
                ]
                if problems:
                    self.fail(
                        f"{label}, {passName}: {len(problems)} differences (records in "
                        f"{result['report']}, log {result['log']}):\n" + "\n".join(problems)
                    )
        return ran

    def testDesignedChangesAreRegistered(self):
        """Every designed record (`designed/<name>.delta.json`) of a `compat-change` with a text for
        the upgrade check has a `CompatCheck.RESULT_CHANGES` entry that names it in "records", with
        its issue; every name there is such a record. Fork-2.4.1 left without nine PRs' entries, so
        its upgrade check called their changes "not explained by a listed change" (ops#1303)."""
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "designed")
        records = {}
        for fileName in sorted(os.listdir(folder)):
            if fileName.endswith(".delta.json"):
                with open(os.path.join(folder, fileName), encoding="utf-8") as fh:
                    delta = json.load(fh)
                registry = delta.get("registry") or {}
                if delta["label"] == "compat-change" and registry.get("text"):
                    records[fileName[: -len(".delta.json")]] = registry["issue"]
        self.assertTrue(records, f"no designed record in {folder}")
        named = {}
        for change in CompatCheck.RESULT_CHANGES:
            for name in change.get("records", ()):
                named.setdefault(name, []).append(change["issue"])
        for name in sorted(set(records) | set(named)):
            with self.subTest(record=name):
                self.assertIn(name, records, "RESULT_CHANGES names a record that isn't there")
                self.assertIn(
                    name,
                    named,
                    "add its entry to RESULT_CHANGES in src/Mod/Part/CompatCheck.py, with "
                    f'"records": ("{name}",)',
                )
                self.assertEqual(named[name], [records[name]])

    def testGenerationsAreIntact(self):
        """Every gen<k> folder has a MANIFEST; its files are exactly the ones of its models, byte
        for byte (3.5): a committed file or record is never edited, and no model drops out. Each
        generation has both halves, each saved on its own platform, with the same models and fork
        release (ops#538)."""
        gens = generations()
        self.assertTrue(gens, f"no generation in {corpusFolder()}")
        for gen, folder in gens.items():
            self.assertTrue(os.path.isfile(os.path.join(folder, "MANIFEST")), f"{gen}: no MANIFEST")
            info = manifest(folder)
            self.assertTrue(info["models"], f"{gen}: no model in its MANIFEST")
            listed = set(info["files"]) | {"MANIFEST"}
            # a delta file sits beside the generation, outside its MANIFEST (3.5: the generation
            # itself is never edited); it belongs to one of its models and reads
            deltas = {f for f in os.listdir(folder) if f.endswith(".delta.json")}
            present = {f for f in os.listdir(folder) if not f.startswith(".")} - deltas
            self.assertEqual(present, listed, f"{gen}: files not in its MANIFEST, or missing")
            for fileName in sorted(deltas):
                model = fileName[: -len(".delta.json")]
                self.assertIn(model, info["models"], f"{gen}: {fileName} has no model")
                changes = CompatRecord.loadDeltas(folder, model)
                self.assertTrue(
                    set(changes) <= set(info["models"][model]), f"{gen}: {fileName}'s files"
                )
                # FreeCAD-CH (ops#1223 E2): pass keys well formed (two entries for one field in
                # one pass raise here, not late in a pass)
                for stem, entries in changes.items():
                    for passName in ("open", "recompute", "roundtrip"):
                        CompatRecord.deltasFor(entries, passName)
                        CompatRecord.deltasFor(entries, passName, rehearsal=True)
                    # ops#1216: the rehearsal's entries are the gate's plus its recorded breaks
                    problems = rehearsalEntryProblems(entries)
                    self.assertEqual(problems, [], f"{gen}/{fileName} {stem}:\n" + "\n".join(problems))
            for fileName, digest in info["files"].items():
                with open(os.path.join(folder, fileName), "rb") as fh:
                    actual = hashlib.sha256(fh.read()).hexdigest()
                self.assertEqual(actual, digest, f"{gen}/{fileName} changed since it was saved")
            ofModels = set()
            for model, stems in info["models"].items():
                ofModels |= {s + ".FCStd" for s in stems} | {model + ".oracle.json"}
            self.assertEqual(
                set(info["files"]), ofModels, f"{gen}: listed files and its models' files differ"
            )
            k, suffix = GENERATION_FOLDER.fullmatch(gen).groups()
            # one folder per half: gen00 would pair with gen0-macos as a second Windows half
            self.assertEqual(gen, f"gen{int(k)}{suffix or ''}", f"{gen}: not a generation's name")
            self.assertEqual(
                info.get("platform"), HALVES[suffix or ""], f"{gen}: saved on the wrong platform"
            )
            self.assertEqual(info.get("generation"), int(k), f"{gen}: its MANIFEST's generation")
        # Both halves of each generation, saved from the same models by the same fork release: a
        # half that is missing (its CMake list dropped, so the build or the install lacks it) would
        # leave files of one system untested on the other. Their naming revisions may differ for a
        # while (a batch that regenerated one half): each half is then read by its own revision,
        # and check_release_gen0.py refuses a release until both are current.
        byNumber = {}
        for gen in gens:
            k, suffix = GENERATION_FOLDER.fullmatch(gen).groups()
            byNumber.setdefault(int(k), {})[suffix or ""] = gen
        for k, halves in sorted(byNumber.items()):
            self.assertEqual(
                sorted(halves), sorted(HALVES), f"gen{k}: halves {sorted(halves.values())}"
            )
            windows, macos = (manifest(gens[halves[s]]) for s in ("", "-macos"))
            for field in ("models", "forkRelease", "format"):
                self.assertEqual(
                    windows.get(field),
                    macos.get(field),
                    f"gen{k} and gen{k}-macos differ in {field}: regenerate both halves together",
                )
            if windows.get("namingRevision") != macos.get("namingRevision"):
                print(
                    f"COMPAT-HALVES gen{k} at naming revision {windows.get('namingRevision')}, "
                    f"gen{k}-macos at {macos.get('namingRevision')}: regenerate the older half"
                )
        # A model not yet in any generation is pinned by the next one (a release's partial
        # generation, 3.5), so it isn't a failure: said, so a model dropped from every
        # generation shows (PR C's merge guard refuses that).
        from PartDesignTests.Compat import models

        pinned = set()
        for folder in gens.values():
            if os.path.isfile(os.path.join(folder, "MANIFEST")):
                pinned |= set(manifest(folder)["models"])
        for model in sorted(set(models.MODELS) - pinned):
            print(f"COMPAT-UNPINNED {model}: in models.py, in no generation yet")

    def testConsoleSegments(self):
        """The child's log is split at its markers, and a lost reference's line is found in its
        step's segment (the console checks of every pass rely on it)."""
        log = (
            "start\n"
            f"\n{MARKER}gen0/A/ordered/open\n"
            "\x1b[1;33m<PropertyLinks> PropertyLinks.cpp(1131): A#Fillet.Base missing element "
            "reference A#Pad ;Edge2\x1b[0m\n"
            f"\n{MARKER}gen0/A/ordered/recompute\n"
            f"\n{MARKER}gen0/A/ordered/end\n"
            "between steps\n"
        )
        found = segments(log)
        self.assertEqual(sorted(found), ["gen0/A/ordered/open", "gen0/A/ordered/recompute"])
        self.assertEqual(len(_badLines(found["gen0/A/ordered/open"])), 1)
        self.assertEqual(found["gen0/A/ordered/recompute"], [])

    def testSizeBudget(self):
        """A generation stays under 5 MB, the corpus under 52 MB (3.1, decision 292; gen4, gen5, gen6, gen7)."""
        total = 0
        for gen, folder in generations().items():
            size = sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder))
            total += size
            self.assertLess(size, GENERATION_BUDGET, f"{gen} is {size} bytes")
        self.assertLess(total, CORPUS_BUDGET, f"the corpus is {total} bytes")

    def testPlatformLocalMarks(self):
        """Every platform-local mark (notes/compat-platform-local.md) names a model builder, a
        model some generation holds, and cites its issue."""
        from PartDesignTests.Compat import models

        held = set()
        for folder in generations().values():
            held.update(manifest(folder).get("models", {}))
        for name, reason in models.PLATFORM_LOCAL.items():
            self.assertIn(name, models.MODELS, f"{name}: no such model")
            self.assertEqual(models.MODELS[name].__name__, name, f"{name}: not its builder's name")
            self.assertIn(name, held, f"{name}: in no generation")
            self.assertRegex(reason, r"ops#\d+", f"{name}: the mark cites no issue")
        for name, reason in models.OPEN_CROSS_TOLERANCE.items():
            self.assertIn(name, models.MODELS, f"{name}: no such model")
            self.assertEqual(models.MODELS[name].__name__, name, f"{name}: not its builder's name")
            self.assertIn(name, held, f"{name}: in no generation")
            self.assertRegex(reason, r"ops#\d+", f"{name}: the open-only mark cites no issue")
            self.assertNotIn(name, models.PLATFORM_LOCAL, f"{name}: marked both ways")
        for name, mark in models.PLATFORM_LOCAL_ORDER.items():
            # the order mark (notes/compat-platform-order.md): its rules, its reason with the issue
            self.assertIn(name, models.MODELS, f"{name}: no such model")
            self.assertEqual(models.MODELS[name].__name__, name, f"{name}: not its builder's name")
            self.assertIn(name, held, f"{name}: in no generation")
            self.assertEqual(len(mark), 2, f"{name}: not (rules, reason)")
            rules, reason = mark
            self.assertTrue(rules and set(rules) <= set(models.ORDER_RULES)
                            and len(set(rules)) == len(rules), f"{name}: rules {rules!r}")
            self.assertRegex(reason, r"ops#\d+", f"{name}: the order mark cites no issue")
            self.assertNotIn(name, models.PLATFORM_LOCAL, f"{name}: marked both ways")
            self.assertNotIn(name, models.OPEN_CROSS_TOLERANCE, f"{name}: marked both ways")

    def testRefusalsAreRecorded(self):
        """Every object a generation saved Invalid is a recorded refusal
        (notes/compat-refusal-before-state.md): no shape, and in its oracle's `refusals`, with
        what depends on it. Every `built` delta entry sits on such a refusal."""
        for gen, folder in generations().items():
            for model, stems in manifest(folder).get("models", {}).items():
                with open(os.path.join(folder, model + ".oracle.json"), encoding="utf-8") as fh:
                    oracle = json.load(fh)
                refusals = oracle.get("refusals", {})
                for stem, record in oracle["records"].items():
                    for name, entry in record["objects"].items():
                        if entry.get("invalid") is not True:
                            continue
                        where = f"{gen}/{model}/{stem}#{name}"
                        self.assertIsNone(entry.get("shape"), f"{where}: Invalid with a shape")
                        self.assertIn(name, refusals.get(stem, {}), f"{where}: not in refusals")
                for stem, entries in CompatRecord.loadDeltas(folder, model).items():
                    objects = oracle["records"][stem]["objects"]
                    for key in entries:
                        where = key.split(" @")[0]
                        if where.endswith(".built"):
                            name = where[: -len(".built")]
                            self.assertTrue(
                                name in objects and CompatRecord.isRefusal(objects[name]),
                                f"{gen}/{model}.delta.json: {key} on no recorded refusal",
                            )
                            continue
                        # a refusal's result changes only through `built` (review gen9a-r1 T1)
                        refused = {n for n, o in objects.items() if CompatRecord.isRefusal(o)}
                        self.assertFalse(
                            CompatRecord._onRefusalResult(where, refused),
                            f"{gen}/{model}.delta.json: {key} changes a refusal's result",
                        )
                        # nor a result list a built entry holds (ops#1367, s2314)
                        for other, e in entries.items():
                            if other.split(" @")[0].endswith(".built") and isinstance(e.get("built"), dict):
                                name = other.split(" @")[0][: -len(".built")]
                                self.assertFalse(
                                    CompatRecord._coveredBy(where, name, e["built"].get("props") or {}),
                                    f"{gen}/{model}.delta.json: {key} is part of {other}",
                                )

    def testPlatformLocalOpenAtCrossPlatformTolerance(self):
        """The open of a platform-local model's other-platform half, and pass 5's record of it as
        read, compare at the cross-platform tolerance (ops#1367: gen8's Windows FilletLoftRing
        opened on macOS gives a bounding box 3.1e-11 off). A box 10 mm long, its record's x max
        moved by 3.1e-11 (past the open tolerance's 1e-11 floor, far under the cross-platform
        1e-5): the marked model's other half passes; the same model unmarked still differs at the
        open, and a move of 1.5e-5 (past the cross-platform floor) still differs when marked."""
        import Part  # noqa: F401  (Part::Box)
        from PartDesignTests.Compat import models

        other = "win32" if sys.platform != "win32" else "darwin"
        work = os.path.realpath(tempfile.mkdtemp(prefix="compat-local-open-"))
        try:
            self.checkLocalOpen(models, work, other)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def checkLocalOpen(self, models, work, other):
        genFolder = self.localOpenGeneration(work, other)

        def differences(marked, moved):
            """The open's and pass 5's "as read" difference lines with x max moved by `moved`."""
            saved = models.PLATFORM_LOCAL.copy()
            if marked:
                models.PLATFORM_LOCAL["LocalOpenBox"] = "designed test (ops#1367)"
            label = f"gen9/LocalOpenBox-{marked}-{moved}"
            docs = {}
            try:
                step = _Step(
                    label,
                    genFolder,
                    "LocalOpenBox",
                    ["LocalOpenBox"],
                    "ordered",
                    work,
                    os.path.join(work, "report"),
                )
                self.assertIsNotNone(step.crossPlatform, "the half is not the other platform's")
                self.assertEqual(bool(step.platformLocal), marked)
                step.opened["LocalOpenBox"]["objects"]["Box"]["shape"]["box"][3] += moved
                docs = step.open()
                checkBefore = {s: CompatCheck._record(d) for s, d in docs.items()}
                step.compare("open", docs, step.opened, "open", True)
                step.checkPass5(docs, checkBefore)
                return step.result["open"]["differences"], step.result["check"]["differences"]
            finally:
                models.PLATFORM_LOCAL.clear()
                models.PLATFORM_LOCAL.update(saved)
                for d in docs.values():
                    App.closeDocument(d.Name)

        self.assertEqual(differences(marked=False, moved=0.0), ([], []))
        self.assertEqual(differences(marked=True, moved=3.1e-11), ([], []))
        atOpen, asRead = differences(marked=False, moved=3.1e-11)
        self.assertTrue(atOpen and asRead, "an unmarked half's open is no longer exact")
        self.assertTrue(all("box[3]" in line for line in atOpen + asRead), atOpen + asRead)
        atOpen, asRead = differences(marked=True, moved=1.5e-5)
        self.assertTrue(atOpen and asRead, "a marked half's open passes beyond the tolerance")
        self.assertTrue(all("box[3]" in line for line in atOpen + asRead), atOpen + asRead)

    def localOpenGeneration(self, work, other):
        """A generation folder `gen9` saved on `other` (so its half is the other platform's)
        holding one model, LocalOpenBox: a Part Box 10 x 10 x 10."""
        genFolder = os.path.join(work, "gen9")
        os.makedirs(genFolder)
        os.makedirs(os.path.join(work, "report"))
        doc = App.newDocument("CompatLocalOpen")
        try:
            doc.addObject("Part::Box", "Box")  # 10 x 10 x 10
            doc.recompute()
            doc.saveAs(os.path.join(genFolder, "LocalOpenBox.FCStd"))
            record = CompatRecord.record(doc, names=True)
        finally:
            App.closeDocument(doc.Name)
        with open(os.path.join(genFolder, "LocalOpenBox.oracle.json"), "w", encoding="utf-8") as fh:
            json.dump({"records": {"LocalOpenBox": record}}, fh)
        with open(os.path.join(genFolder, "MANIFEST"), "w", encoding="utf-8") as fh:
            json.dump({"platform": other, "models": {"LocalOpenBox": ["LocalOpenBox"]}}, fh)
        return genFolder

    def testOpenCrossToleranceIsOpenOnly(self):
        """An open-only mark (models.OPEN_CROSS_TOLERANCE, notes/compat-platform-local.md,
        ops#1374) loosens the other-platform half's open and pass 5's record as read to the
        cross-platform tolerance, and nothing else. With the designed box of
        testPlatformLocalOpenAtCrossPlatformTolerance: x max moved by 6e-11 at the open differs
        unmarked and passes marked, and 1.5e-5 differs marked; at the recompute, a marked half
        still fails on a changed name and on a shape number moved 1.5e-5, which a platform-local
        mark lets through (the contrast shows the recompute compares names and numbers)."""
        import Part  # noqa: F401  (Part::Box)
        from PartDesignTests.Compat import models

        other = "win32" if sys.platform != "win32" else "darwin"
        work = os.path.realpath(tempfile.mkdtemp(prefix="compat-open-cross-"))
        try:
            self.checkOpenOnly(models, work, other)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def checkOpenOnly(self, models, work, other):
        genFolder = self.localOpenGeneration(work, other)
        count = [0]

        def run(mark, atOpen=0.0, rename=False, atRecompute=0.0):
            """{pass: difference lines} of the open, pass 5 "as read" and the recompute, with
            `mark` one of None, "open" (OPEN_CROSS_TOLERANCE) or "local" (PLATFORM_LOCAL)."""
            saved = models.OPEN_CROSS_TOLERANCE.copy(), models.PLATFORM_LOCAL.copy()
            if mark == "open":
                models.OPEN_CROSS_TOLERANCE["LocalOpenBox"] = "designed test (ops#1374)"
            elif mark == "local":
                models.PLATFORM_LOCAL["LocalOpenBox"] = "designed test (ops#1367)"
            count[0] += 1
            docs = {}
            try:
                step = _Step(
                    f"gen9/LocalOpenBox-only-{count[0]}",
                    genFolder,
                    "LocalOpenBox",
                    ["LocalOpenBox"],
                    "ordered",
                    work,
                    os.path.join(work, "report"),
                )
                self.assertIsNotNone(step.crossPlatform, "the half is not the other platform's")
                self.assertEqual(bool(step.openCross), mark == "open")
                self.assertEqual(bool(step.platformLocal), mark == "local")
                step.opened["LocalOpenBox"]["objects"]["Box"]["shape"]["box"][3] += atOpen
                box = step.recomputed["LocalOpenBox"]["objects"]["Box"]
                box["shape"]["box"][3] += atRecompute
                if rename:
                    names = box["names"]
                    self.assertTrue(names, "the box's record has no names")
                    names[0] += ";:H7"
                    self.assertNotIn(names[0], step.saved["LocalOpenBox"]["objects"]["Box"]["names"])
                docs = step.open()
                checkBefore = {s: CompatCheck._record(d) for s, d in docs.items()}
                step.compare("open", docs, step.opened, "open", True)
                step.checkPass5(docs, checkBefore)
                for doc in docs.values():
                    for obj in doc.Objects:
                        obj.touch()
                    doc.recompute()
                step.compare("recompute", docs, step.recomputed, "recompute", True)
                return {
                    "open": step.result["open"]["differences"],
                    "asRead": [l for l in step.result["check"]["differences"] if " as read: " in l],
                    "recompute": step.result["recompute"]["differences"],
                }
            finally:
                models.OPEN_CROSS_TOLERANCE.clear()
                models.OPEN_CROSS_TOLERANCE.update(saved[0])
                models.PLATFORM_LOCAL.clear()
                models.PLATFORM_LOCAL.update(saved[1])
                for d in docs.values():
                    App.closeDocument(d.Name)

        clean = {"open": [], "asRead": [], "recompute": []}
        self.assertEqual(run(None), clean)
        self.assertEqual(run("open"), clean)
        # the open: tight unmarked, cross-platform marked
        found = run(None, atOpen=6e-11)
        self.assertTrue(found["open"] and found["asRead"], f"unmarked open no longer tight: {found}")
        self.assertEqual(run("open", atOpen=6e-11), clean)
        found = run("open", atOpen=1.5e-5)
        self.assertTrue(found["open"] and found["asRead"], f"marked open past the tolerance: {found}")
        self.assertFalse(found["recompute"], found)
        # the recompute: names and numbers still compared when marked open-only
        found = run("open", rename=True)
        self.assertEqual(found["open"], [], found)
        self.assertTrue(
            any("Box.names" in line for line in found["recompute"]),
            f"a marked half passed a changed name: {found}",
        )
        self.assertEqual(run("local", rename=True)["recompute"], [])
        found = run("open", atRecompute=1.5e-5)
        self.assertTrue(
            any("box[3]" in line for line in found["recompute"]),
            f"a marked half passed a moved number at the recompute: {found}",
        )
        self.assertEqual(run("local", atRecompute=1.5e-5)["recompute"], [])

    def testOpen(self):
        """Pass 1: at the open, before any recompute, every record matches."""
        self.checkPass("gate", "open")
        for skipped in self.child("gate").get("namesSkipped", []):
            print(f"COMPAT-NAMES not compared in {skipped}")

    def testRollForward(self):
        """Features held below the reorder bar (the recompute pass leaves them Touched), rolled
        forward and recomputed, match their saved record."""
        ran = self.checkPass("gate", "rollforward", optional=True)
        self.assertGreater(ran, 0, "no model rolled forward (models.ROLL_FORWARD)")

    def testRecompute(self):
        """Pass 2: after touching every object and recomputing, every record matches."""
        self.checkPass("gate", "recompute")

    def testDifferenceCheck(self):
        """Pass 5 (PR E1): the check at an open finds, in every generation file, exactly the
        changes its delta entries make at the recompute (TestCompatCorpus._Step.checkPass5)."""
        self.checkPass("gate", "check")

    def testDifferenceCheckHold(self):
        """Pass 5's hold (c909, ops#673 7500060696): an object the check did not find counts as
        reported only when it was saved Touched (Document.xml's own Objects list), the check names
        it not compared, and it has a recompute `built` row; each other case keeps the miss."""
        self.assertIsNone(heldAsNotCompared("Fillet", {"Fillet"}, {"Fillet"}, {"Fillet"}))
        for touched, held, built, no in (
            (set(), {"Fillet"}, {"Fillet"}, "saved Touched no"),
            ({"Fillet"}, set(), {"Fillet"}, "named not compared no"),
            ({"Fillet"}, {"Fillet"}, set(), "built row no"),
            ({"Fillet"}, {"Fillet"}, {"Fillet001"}, "built row no"),
        ):
            why = heldAsNotCompared("Fillet", touched, held, built)
            self.assertIsNotNone(why)
            self.assertIn(no, why)
        self.assertEqual(
            CompatRecord.builtObjects({"Fillet.built": {}, "Fillet001.invalid": {"built": {}}}),
            {"Fillet"},
        )
        xml = (
            '<Document><Objects Count="3">'
            '<Object type="Part::Fillet" name="Fillet" id="1" Touched="1" Invalid="1" '
            'Error="a &quot;Touched=&quot;1&quot;&quot; &gt; text"/>'
            '<Object type="Part::Fillet" name="Fillet001" id="2" Invalid="1" '
            'Error="Touched=&quot;1&quot;"/>'
            '<Object type="Part::Box" name="Box" id="3" Touched="0"/>'
            '</Objects><ObjectData Count="3"><Object name="Box" Touched="1">'
            "</Object></ObjectData></Document>"
        )
        folder = tempfile.mkdtemp(prefix="compat-hold-")
        try:
            path = os.path.join(folder, "m.FCStd")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Document.xml", xml)
            # only the Objects list counts, not ObjectData's tags
            self.assertEqual(savedTouchedObjects(path), {"Fillet"})
            self.assertEqual(savedTouchedObjects(os.path.join(folder, "missing.FCStd")), set())
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testRoundTrip(self):
        """Pass 3: saved by this build and reopened, the file has this build's release and its
        record matches."""
        self.checkPass("gate", "roundtrip")
        result = self.child("gate")
        for label, step in result["steps"].items():
            releases = (step.get("roundtrip") or {}).get("releases", {})
            for stem, release in releases.items():
                self.assertEqual(
                    release, str(result["forkRelease"]), f"{label}: {stem} saved ForkRelease"
                )

    def testRehearsalOpen(self):
        """Rehearsal, pass 1: with the naming revision raised, every file opens as before."""
        self.checkPass("rehearsal", "open")
        self.saySkipped(self.child("rehearsal"))

    def testRehearsalRecompute(self):
        """Rehearsal, pass 2: the forced naming migration moves back and breaks exactly what the
        model's delta records (`rehearsalRecorded`: its forcedMigration section's counts plus its
        rehearsal entries' broken references; `rehearsalProblems`), and every reference and shape
        stays the same. Older generations are not rehearsed (the
        gate pass migrates them for real), so a corpus of only those migrates nothing here."""
        self.checkPass("rehearsal", "recompute")
        result = self.child("rehearsal")
        self.saySkipped(result)
        self.assertIn(
            "FREECAD_TEST_NAMING_REVISION_OFFSET=1", result["fullLog"], "the test aid wasn't on"
        )
        problems, migrated = rehearsalProblems(result["console"], rehearsalRecorded)
        self.assertEqual(problems, [], "\n".join(problems))
        # a generation the rehearsal skips holds no rehearsal entry: none would be compared (after
        # a naming revision bump its breaks are the gate's, `recordedBroken`; the skeptic's F4)
        for gen in sorted(result.get("skipped", {})):
            folder = generations().get(gen)
            for fileName in sorted(os.listdir(folder)) if folder else []:
                if not fileName.endswith(".delta.json"):
                    continue
                for stem, entries in CompatRecord.loadDeltas(folder, fileName[: -len(".delta.json")]).items():
                    dead = [k for k in entries if (CompatRecord.PASS_KEY.fullmatch(k) or {"rehearsal": None})["rehearsal"]]
                    self.assertEqual(dead, [], f"{gen}/{fileName} {stem}: rehearsal entries in a generation not rehearsed")
        if set(result.get("skipped", {})) == set(generations()):
            print("COMPAT-REHEARSAL every generation is older than this build: nothing rehearsed")
        else:
            self.assertGreater(migrated, 0, "the rehearsal migrated no reference")

    def testOlderGenerationMigration(self):
        """A generation made by an older naming revision is migrated at the open without breaking
        a reference (the passes compare the rest: module docstring)."""
        result = self.child("gate")
        older = result.get("older", [])
        if not older:
            print("COMPAT-OLDER no generation is older than this build's naming revision")
            return
        problems, (migrated, moved) = migrationProblems(result["console"], older, recordedBroken)
        print(f"COMPAT-OLDER {older}: {migrated} references migrated, {moved} moved back")
        self.assertEqual(problems, [], "\n".join(problems))

    def testMigrationProblems(self):
        """The migration lines of the older generations' segments only: broken references and a
        migration that ran on nothing are problems; moved ones are counted."""
        line = (
            "Document 'A': {total} element references re-derived from their geometry after a "
            "naming change: {moved} moved back to their element, {broken} broken (their "
            "features name them)"
        )
        console = {
            "gen0/A/ordered/open": [line.format(total=5, moved=2, broken=0)],
            "gen0/B/ordered/open": [line.format(total=3, moved=0, broken=0)],
            "gen1/C/ordered/open": [line.format(total=4, moved=0, broken=4)],
        }
        self.assertEqual(migrationProblems(console, ["gen0"]), ([], (8, 2)))
        problems, _ = migrationProblems(console, ["gen0", "gen1"])
        self.assertEqual(len(problems), 1)
        self.assertIn("gen1/C/ordered/open: 4 of 4 references broken", problems[0])
        problems, totals = migrationProblems({"gen0/A/ordered/open": []}, ["gen0"])
        self.assertEqual((len(problems), totals), (1, (0, 0)))
        # broken references a delta records (ops#1223 E2): exactly that many are no problem
        self.assertEqual(migrationProblems(console, ["gen1"], lambda label: 4)[0], [])
        self.assertEqual(len(migrationProblems(console, ["gen1"], lambda label: 3)[0]), 1)
        self.assertEqual(len(migrationProblems(console, ["gen1"], lambda label: 0)[0]), 1)
        # counted over the segment, not per line: two documents' lines of 2 against 2 recorded
        two = {"gen1/C/ordered/recompute": [line.format(total=4, moved=0, broken=2)] * 2}
        self.assertEqual(len(migrationProblems(two, ["gen1"], lambda label: 2)[0]), 2)
        self.assertEqual(migrationProblems(two, ["gen1"], lambda label: 4)[0], [])

    def testRehearsalProblems(self):
        """The rehearsal's migration lines: a reference moved back is a problem; a broken one is,
        unless the segment's rehearsal delta entries record exactly that many (ops#1216)."""
        line = (
            "Document 'A': {total} element references re-derived from their geometry after a "
            "naming change: {moved} moved back to their element, {broken} broken (their "
            "features name them)"
        )
        console = {
            "gen7/A/ordered/recompute": [line.format(total=11, moved=0, broken=3)],
            "gen7/B/ordered/recompute": [line.format(total=4, moved=0, broken=0)],
        }
        self.assertEqual(len(rehearsalProblems(console)[0]), 1)

        def recorded(counts, clashes=()):
            return lambda label: (counts if "/A/" in label else {}, list(clashes) if "/A/" in label else [])

        self.assertEqual(rehearsalProblems(console, recorded({"A": (0, 3)})), ([], 15))
        self.assertEqual(len(rehearsalProblems(console, recorded({"A": (0, 2)}))[0]), 1)
        moved = {"gen7/A/ordered/recompute": [line.format(total=11, moved=1, broken=3)]}
        self.assertEqual(len(rehearsalProblems(moved, recorded({"A": (0, 3)}))[0]), 1)
        self.assertEqual(rehearsalProblems(moved, recorded({"A": (1, 3)})), ([], 11))
        self.assertEqual(rehearsalProblems(console, recorded({"A": (0, 3)}, ["clash"]))[0], ["clash"])

    def testRehearsalRecordedCombinesBothForms(self):
        """Gate rule (a) with rehearsal entries (ops#1374, ops#1216; c909's ruling (x), ops#673
        7502122220; notes/compat-rehearsal-counts.md): a document's forced migration must give
        exactly its forcedMigration counts plus its rehearsal entries' broken references; a
        reference recorded in both forms fails. Designed delta files in a corpus of their own."""
        line = (
            "Document '{doc}': {total} element references re-derived from their geometry after a "
            "naming change: {moved} moved back to their element, {broken} broken (their "
            "features name them)"
        )
        ref = "P{i}.AttachmentSupport[0] (Face{i} -> ?Face{i})"
        broken = {"exact": True, "old": None, "new": True}

        def rehearsalOnly(n, start=0):
            return {ref.format(i=i) + ".broken @rehearsal-recompute": broken for i in range(start, start + n)}

        def forcedSection(moved, brokenCount, changes):
            return {"why": "w", "counts": {"M": {"moved": moved, "broken": brokenCount}}, "changes": {"M": changes}}

        files = {
            "Rehearsal": {"M": rehearsalOnly(3)},  # @rehearsal- entries only
            "Forced": ({}, forcedSection(1, 2, {ref.format(i=7) + ".broken": broken})),  # section only
            "Both": ({"M": rehearsalOnly(2)}, forcedSection(1, 4, {ref.format(i=7) + ".broken": broken})),
            "Same": ({"M": rehearsalOnly(1)}, forcedSection(0, 1, {ref.format(i=0) + ".broken": broken})),
            # the section's key with a pass suffix is the same reference (the skeptic's point 3)
            "SamePass": ({"M": rehearsalOnly(1)},
                         forcedSection(0, 1, {ref.format(i=0) + ".broken @recompute": broken})),
        }
        corpus = os.path.realpath(tempfile.mkdtemp(prefix="compat-rehearsal-counts-"))
        saved = os.environ.get("FREECAD_COMPAT_CORPUS")
        try:
            os.makedirs(os.path.join(corpus, "gen7"))
            for model, spec in files.items():
                changes, forced = spec if isinstance(spec, tuple) else (spec, None)
                body = {"format": 1, "issue": "ops#1374", "label": "compat-change", "approved": "a",
                        "why": "w", "changes": changes}
                if forced:
                    body["forcedMigration"] = forced
                with open(os.path.join(corpus, "gen7", model + ".delta.json"), "w", encoding="utf-8") as fh:
                    json.dump(body, fh)
            os.environ["FREECAD_COMPAT_CORPUS"] = corpus

            def problems(model, moved, brokenCount, doc="M"):
                label = f"gen7/{model}/ordered/recompute"
                console = {label: [line.format(doc=doc, total=11, moved=moved, broken=brokenCount)]}
                return rehearsalProblems(console, rehearsalRecorded)[0]

            self.assertEqual(rehearsalRecorded("gen7/Rehearsal/ordered/recompute"), ({"M": (0, 3)}, []))
            self.assertEqual(rehearsalRecorded("gen7/Rehearsal/ordered/open"), ({}, []))
            self.assertEqual(rehearsalRecorded("gen7/Forced/ordered/recompute"), ({"M": (1, 2)}, []))
            self.assertEqual(rehearsalRecorded("gen7/Both/ordered/recompute"), ({"M": (1, 6)}, []))
            # @rehearsal- entries only, and a forcedMigration section only, pass
            self.assertEqual(problems("Rehearsal", 0, 3), [])
            self.assertEqual(problems("Forced", 1, 2), [])
            # "Both" passes the count only: a real rehearsal compares the records with the section
            # alone (loadDeltas(forced=True)), so a break recorded only as a rehearsal entry beside a
            # section shows there as a difference (notes/compat-rehearsal-counts.md)
            self.assertEqual(problems("Both", 1, 6), [])
            # an unrecorded break fails: a model with no delta, another document of a recorded one
            self.assertEqual(len(problems("Unrecorded", 0, 1)), 1)
            self.assertEqual(len(problems("Rehearsal", 0, 3, doc="Other")), 1)
            # a count off by one fails, either way and on either form
            for model, moved, brokenCount in (("Rehearsal", 0, 2), ("Rehearsal", 0, 4), ("Rehearsal", 1, 3),
                                              ("Forced", 1, 3), ("Forced", 0, 2), ("Both", 1, 5)):
                self.assertEqual(len(problems(model, moved, brokenCount)), 1, (model, moved, brokenCount))
            # the same reference in both forms fails, whatever the line says
            counts, clashes = rehearsalRecorded("gen7/Same/ordered/recompute")
            self.assertEqual(len(clashes), 1, clashes)
            self.assertIn("P0.AttachmentSupport[0] (Face0 -> ?Face0).broken", clashes[0])
            self.assertEqual(problems("Same", *counts["M"]), clashes)
            counts, clashes = rehearsalRecorded("gen7/SamePass/ordered/recompute")
            self.assertEqual(len(clashes), 1, clashes)
            self.assertEqual(problems("SamePass", *counts["M"]), clashes)
        finally:
            if saved is None:
                os.environ.pop("FREECAD_COMPAT_CORPUS", None)
            else:
                os.environ["FREECAD_COMPAT_CORPUS"] = saved
            shutil.rmtree(corpus, ignore_errors=True)

    def testRehearsalEntryProblems(self):
        """A stem's rehearsal entries are its gate entries plus the references the rehearsal
        records as broken, their fields and their owner (ops#1216, the skeptic's F1, F4)."""
        ref = "P.Support[0] (Face4 -> ?Face4)"
        volume = {"old": 10.0, "new": 9.5, "rel": 1e-9}
        gate = {
            "C.shape.volume": dict(volume, passes=["recompute", "roundtrip"]),
            "C.names": {"lines": [["Face c=(0.0000,0.0000,0.0000) m=1.0000 : n",
                                   "Face c=(0.0000,0.0000,0.1000) m=1.0000 : n"]],
                        "passes": ["recompute", "roundtrip"]},
            "P.Placement.base[2]": {"old": 1.0, "new": 1.1, "rel": 1e-13, "abs": 1e-12,
                                    "passes": ["recompute", "roundtrip"]},
        }
        rehearsal = {
            "C.shape.volume @rehearsal-recompute": dict(volume),
            ref + ".broken @rehearsal-recompute": {"exact": True, "new": True},
            ref + ".area @rehearsal-recompute": {"exact": True, "old": 26.3},
            "P.invalid @rehearsal-recompute": {"exact": True, "old": False, "new": True},
        }
        self.assertEqual(rehearsalEntryProblems(gate), [])
        self.assertEqual(rehearsalEntryProblems(dict(gate, **rehearsal)), [])
        # a downstream change the rehearsal alone shows, or one value off the gate's, is red
        other = dict(rehearsal)
        other["D.shape.volume @rehearsal-recompute"] = dict(volume)
        self.assertEqual(len(rehearsalEntryProblems(dict(gate, **other))), 1)
        other = dict(rehearsal)
        other["C.shape.volume @rehearsal-recompute"] = dict(volume, new=9.6)
        self.assertEqual(len(rehearsalEntryProblems(dict(gate, **other))), 1)
        # a gate change the rehearsal doesn't show is red; its broken datum's own isn't
        other = dict(rehearsal)
        del other["C.shape.volume @rehearsal-recompute"]
        self.assertEqual(len(rehearsalEntryProblems(dict(gate, **other))), 1)
        # an invalid flag of an object with no recorded broken reference is red
        other = dict(rehearsal)
        other["Q.invalid @rehearsal-recompute"] = {"exact": True, "old": False, "new": True}
        self.assertEqual(len(rehearsalEntryProblems(dict(gate, **other))), 1)
        other = dict(rehearsal)
        other["C.shape.area @rehearsal-roundtrip"] = dict(volume)
        self.assertTrue(any("no round trip" in p for p in rehearsalEntryProblems(dict(gate, **other))))
        # a built entry (a refusal that now builds): the same result fields, the gate's names set
        # aside (ops#1431); a field off the gate's, or a float entry against it, is red
        shape = {"type": "Solid", "counts": [1, 50, 124, 76], "volume": 9.5}
        built = {"B.built": {"built": {"invalid": False, "names": ["Face c=(0.0000,0.0000,0.0000) m=1.0000 : n"],
                                       "shape": shape, "touched": False},
                             "passes": ["recompute", "roundtrip"]}}
        same = {"B.built @rehearsal-recompute": {"built": {"invalid": False, "shape": shape, "touched": False}}}
        self.assertEqual(rehearsalEntryProblems(dict(built, **same)), [])
        off = {"B.built @rehearsal-recompute": {"built": {"invalid": False, "shape": dict(shape, volume=9.6),
                                                          "touched": False}}}
        self.assertEqual(len(rehearsalEntryProblems(dict(built, **off))), 1)
        off = {"B.built @rehearsal-recompute": dict(volume)}
        self.assertEqual(len(rehearsalEntryProblems(dict(built, **off))), 1)

    def testOlderForm(self):
        """For an older generation a stored guess record must still be there for the same
        reference and original; added records and a changed kind or alternatives don't count."""

        def guess(index, kind, original, alternatives):
            return {
                "property": "Base",
                "index": index,
                "kind": kind,
                "original": original,
                "alternatives": alternatives,
            }

        def guessed(*guesses):
            return {"objects": {"F": {"type": "X", "guesses": list(guesses)}}}

        def referring(key):
            return {
                "objects": {"F": {"type": "X", "refs": {"Base[0]": {"key": key, "target": "P"}}}}
            }

        def differences(expected, actual):
            both = olderForm(expected, actual)
            return CompatRecord.compare(both[0], both[1], "open", names=False)[0]

        stored = guess(0, "geometric", "Edge2", ["Edge1"])
        # kept with another kind and alternatives, and a new record beside it: the same
        kept = [guess(0, "index", "Edge2", []), guess(1, "index", "Edge5", [])]
        self.assertEqual(differences(guessed(stored), guessed(*kept)), [])
        # the stored record lost, or standing for another original: a difference
        self.assertTrue(differences(guessed(stored), guessed()))
        self.assertTrue(differences(guessed(stored), guessed(guess(0, "geometric", "Edge9", []))))
        # records only the migration adds, on an object that held none: not compared
        self.assertEqual(differences(guessed(), guessed(guess(0, "index", "Edge2", []))), [])
        # a reference moved to another element is still a difference
        self.assertEqual(differences(referring(2.0), referring(2.0)), [])
        self.assertTrue(differences(referring(2.0), referring(3.0)))
        # a reference the open reports broken (its name gives an element that moved) is left to
        # the recompute pass, which compares it; but only at the open, and only if it was whole
        broken = referring({"broken": True})

        def atOpen(expected, actual):
            both = olderForm(expected, actual, atOpen=True)
            return CompatRecord.compare(both[0], both[1], "open", names=False)[0]

        self.assertEqual(atOpen(referring(2.0), broken), [])
        self.assertTrue(differences(referring(2.0), broken))
        self.assertTrue(atOpen(referring(2.0), referring(3.0)))
        self.assertEqual(atOpen(broken, broken), [])

    AGED_MODELS = ("PadPocket", "LoftPipe", "GuessRecord", "SketchCarbonCopy")

    def agedRun(self, tamper=None, files=None, models=AGED_MODELS, rehearsal=False):
        """The gate child over a few models of the corpus, with the test aid raising its naming
        revision by one: the generation is then an older one, and the open migrates its files
        as a user's older file would be (the element map's revision token is older than the
        build's). `rehearsal`: the rehearsal child runs too, and must skip the older generation
        (it would fail a name that moved) without an error."""
        work = os.path.realpath(tempfile.mkdtemp(prefix="compat-aged-"))
        self.addCleanup(shutil.rmtree, work, True)
        corpus = subsetCorpus(work, models, tamper, files)
        # the subset keeps the first generation's folder name (gen0 before the beta, gen1 since)
        aged = [os.path.basename(next(iter(generations().values())))]
        kinds = ("gate", "rehearsal") if rehearsal else ("gate",)
        results = runChildren(corpus, kinds, work, offset=1)
        result = results["gate"]
        self.assertNotIn("ERROR", result, result.get("ERROR"))
        self.assertIn("FREECAD_TEST_NAMING_REVISION_OFFSET=1", result["fullLog"])
        self.assertEqual(result["older"], aged)
        if rehearsal:
            again = results["rehearsal"]
            self.assertNotIn("ERROR", again, again.get("ERROR"))
            self.assertIn("FREECAD_TEST_NAMING_REVISION_OFFSET=2", again["fullLog"])
            self.assertEqual(sorted(again["skipped"]), aged)
            self.assertEqual(again["steps"], {})
        return result

    def agedProblems(self, result):
        """{label, pass: [differences and lost-reference console lines]} of the gate child's steps
        that have any."""
        found = {}
        for label, step in result["steps"].items():
            self.assertNotIn("error", step, f"{label}: {step.get('error')}")
            for passName, pas in step.items():
                # Pass 5 compares the file as read with its recompute. A rewritten file whose stored
                # name gives another element than the one it was saved with (no build writes that:
                # a file's names and element maps come from one save) reads as a reference that
                # moves at the recompute, which the check rightly reports; the oracle passes judge it
                if passName == "check":
                    continue
                if isinstance(pas, dict) and "differences" in pas:
                    problems = list(pas["differences"]) + [
                        f"console: {line}"
                        for line in _badLines(result["console"].get(f"{label}/{passName}", []))
                    ]
                    if problems:
                        found[f"{label}, {passName}"] = problems
        return found

    def testAgedGenerationPasses(self):
        """The older-generation rules end to end: a generation one revision older opens,
        migrates, recomputes, round-trips and matches its oracles, and the migration breaks
        nothing. The rehearsal skips it."""
        result = self.agedRun(rehearsal=True)
        self.assertEqual(self.agedProblems(result), {})
        problems, (migrated, _) = migrationProblems(result["console"], result["older"])
        self.assertEqual(problems, [], "\n".join(problems))
        self.assertGreater(migrated, 0)

    FILLET_MODEL = ("FilletChamfer",)

    def rewriteFillet(self, parts):
        """FilletChamfer's file with the stored reference of Fillet.Base to Edge18 given what the
        one to Edge17 stores in `parts` ("shadow": the mapped name, "fp": the fingerprint)."""

        def edit(path):
            rewriteDocument(
                path, lambda xml: rewriteSub(xml, "Fillet", "Base", "Edge18", "Edge17", parts)
            )

        return {"FilletChamfer": edit}

    def testAgedGenerationMovedName(self):
        """A stored mapped name rewritten in an older generation's file, its fingerprint kept (what
        a naming change leaves: the name now gives another element): the migration moves the
        reference back to the element at the saved place, counts it, and every pass matches the
        oracle. The rehearsal skips this generation (it would fail the moved name)."""
        result = self.agedRun(
            files=self.rewriteFillet(("shadow",)), models=self.FILLET_MODEL, rehearsal=True
        )
        self.assertEqual(self.agedProblems(result), {})
        problems, (migrated, moved) = migrationProblems(result["console"], result["older"])
        self.assertEqual(problems, [], "\n".join(problems))
        self.assertEqual(moved, 1, "the rewritten name is the only one that moved back")

    def testAgedGenerationWrongPlaceFailsOnKey(self):
        """The twin: the fingerprint of the stored reference to Edge18 is the one of Edge17, the
        element at another place, so the migration takes Edge17 for it (moved, not broken) and the
        reference's geometry key no longer matches the oracle's Edge18."""
        result = self.agedRun(files=self.rewriteFillet(("fp",)), models=self.FILLET_MODEL)
        found = self.agedProblems(result)
        self.assertTrue(found, "a reference kept at another element's place passed")
        lines = [line for problems in found.values() for line in problems]
        self.assertTrue(
            any(
                "Fillet.Base[0] (Edge18 -> Edge17).centre[0]: expected 15.0, got 25.0" in line
                for line in lines
            ),
            lines,
        )
        problems, (_, moved) = migrationProblems(result["console"], result["older"])
        self.assertEqual((problems, moved), ([], 1))

    def testAgedGenerationStillCatchesRegressions(self):
        """On an older generation a moved reference (the oracle's geometry key changed) and a lost
        guess record still fail, and an untouched model beside them still passes."""

        def moveReference(oracle):
            for record in oracle["records"].values():
                key = record["objects"]["HoleSketch"]["refs"]["AttachmentSupport[0]"]["key"]
                key["area"] = key["area"] * 2

        def loseGuess(oracle):
            for record in oracle["records"].values():
                record["objects"]["Fillet"]["guesses"][0]["original"] = "Edge9"

        result = self.agedRun({"PadPocket": moveReference, "GuessRecord": loseGuess})
        failing = {
            label.split("/")[1]
            for label, step in result["steps"].items()
            if any(isinstance(found, dict) and found.get("differences") for found in step.values())
        }
        self.assertEqual(failing, {"PadPocket", "GuessRecord"}, sorted(result["steps"]))
        # and for the planted reasons
        found = self.agedProblems(result)

        def linesOf(model):
            return [
                line
                for key, problems in found.items()
                if key.split("/")[1] == model
                for line in problems
            ]

        self.assertTrue(
            any("HoleSketch.AttachmentSupport[0]" in l for l in linesOf("PadPocket")), found
        )
        self.assertTrue(any("Fillet.guesses" in l for l in linesOf("GuessRecord")), found)

    def testFreshGeneration(self):
        """With every committed generation older than this build, nothing else saves and reopens
        a file at this build's own naming revision (the rehearsal skips them, and the gate
        compares no names for them): a restore defect of this revision went unseen until a
        release saved its generation (ops#633). So every model is saved by this build into a
        fresh generation, which refuses a model whose reopened file differs from the saved
        document, and the gate's passes run over it with names compared."""
        work = os.path.realpath(tempfile.mkdtemp(prefix="compat-fresh-"))
        own = buildNamingRevision(work)
        current = sorted(
            gen
            for gen, folder in generations().items()
            if manifest(folder).get("namingRevision") == own
        )
        if current:
            shutil.rmtree(work, ignore_errors=True)
            print(f"COMPAT-FRESH {current} at this build's naming revision: no fresh generation")
            return
        corpus, why = freshCorpus(work)
        self.assertIsNone(why, f"the fresh generation (in {work}): {why}")
        result = runChildren(corpus, ("gate",), work)["gate"]
        self.assertNotIn("ERROR", result, result.get("ERROR"))
        self.assertEqual(result["namesSkipped"], [])
        self.assertTrue(result["steps"], f"the gate ran no model of the fresh generation ({work})")
        found = self.agedProblems(result)
        self.assertEqual(found, {}, f"the fresh generation's passes (in {work}): {found}")
        print(f"COMPAT-FRESH every generation is older: {len(result['steps'])} fresh steps pass")
        shutil.rmtree(work, ignore_errors=True)

    def testTimings(self):
        """Not a check: prints the passes' times (3.7) as COMPAT-TIME lines."""
        for kind in ("gate", "rehearsal"):
            result = self.child(kind)
            opened = sum(s.get("seconds", {}).get("open", 0) for s in result["steps"].values())
            recomputed = sum(
                s.get("seconds", {}).get("recompute", 0) for s in result["steps"].values()
            )
            print(
                f"COMPAT-TIME {sys.platform} {kind}: {len(result['steps'])} steps, open "
                f"{opened:.2f} s, recompute {recomputed:.2f} s"
            )
