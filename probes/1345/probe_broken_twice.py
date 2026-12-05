# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1345 probe: a reference that a naming migration broke loudly (verdict `broken`, the
solver's candidates hold the expected element) loses the expected candidate at the next touch-all
recompute (`broken-`).

Designed geometry only: review557o_r2h.py's `Migrated` model (a 20 x 10 rectangle padded 10, a
holder's links to the Pad's front wall and its vertical edge at (10, -5); the stamps aged one
naming revision; the part turned onto itself by the sketch's AttachmentOffset, 180 about Z, and
saved touched). Expected after the turn: the wall at y = +5, the edge at (-10, 5); the migration
breaks the references loudly, and the expected element must stay among the candidates.

Steps per case (each judged by the scenario harness, V2s):
- migrate: save, age, (rename / swap), open (touches every object), recompute.
- touchAll: touch every object, recompute (what B4 plus the harness's openDocument do).
- touchAll2: the same again (does it settle?).
The `Plain` variants put a recompute with nothing touched between, and the `Holder` variants touch
only the holder, then only the Pad, to split which touched object drops the candidate.

Run (macOS; FREECAD_USER_HOME absolute and existing):
  FREECAD_USER_HOME=<abs folder> <checkout>/build/release/bin/FreeCADCmd probes/1345/probe_broken_twice.py
Prints one PROBE line per case, reference and step, and the solver's raw report rows (ROWS)."""

import importlib.util
import json
import os
import sys

import FreeCAD as App

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.normpath(os.path.join(HERE, "..", ".."))
CASES = os.path.join(
    SOURCE, "src", "Mod", "PartDesign", "PartDesignTests", "Scenarios", "cases", "review557o_r2h.py"
)

spec = importlib.util.spec_from_file_location("review557o_r2h_probe", CASES)
r2h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r2h)

from PartDesignTests.Scenarios import harness  # noqa: E402

ROWS = os.environ.get("PROBE_ROWS", "1") == "1"


def touchAll(doc):
    for obj in doc.Objects:
        obj.touch()


class Twice:
    """Mixin: the migration, then touch-all recomputes; every step's raw report rows printed."""

    steps = ("migrate", "touchAll", "touchAll2")

    def touchAll(self, doc):
        touchAll(doc)

    def touchAll2(self, doc):
        touchAll(doc)

    def plain(self, doc):
        pass  # run() recomputes after the step: a recompute with nothing touched

    def touchHolder(self, doc):
        doc.getObject("Holder").touch()

    def touchPad(self, doc):
        doc.getObject("Pad").touch()

    def judge(self, ref, step):
        result = super().judge(ref, step)
        rec = result.record
        line = {
            "case": type(self).__name__,
            "ref": ref.name,
            "step": step,
            "verdict": result.verdict,
            "stored": rec.get("stored"),
            "subs": rec.get("subs"),
            "expected_subs": rec.get("expected_subs"),
            "tier": rec.get("tier"),
            "candidates": rec.get("candidates"),
            "roles": rec.get("candidate_roles"),
            "evidence": rec.get("evidence"),
        }
        os.write(1, ("PROBE " + json.dumps(line, sort_keys=True) + "\n").encode("utf-8"))
        if ROWS and hasattr(App, "getReferenceReport"):
            owner = self.doc.getObject(ref.owner)
            rows = [e for e in App.getReferenceReport(owner) if e["property"] == ref.prop]
            os.write(1, ("ROWS %s %s %s %s\n" % (type(self).__name__, ref.name, step,
                                                 json.dumps(rows, sort_keys=True, default=str))).encode("utf-8"))
        return result


def variant(base, name, steps):
    return type(name, (Twice, base), {"steps": steps, "abstract": False})


STEPS = {
    "Twice": ("migrate", "touchAll", "touchAll2"),
    "PlainThenTouch": ("migrate", "plain", "touchAll"),
    "HolderThenPad": ("migrate", "touchHolder", "touchPad", "touchAll"),
}

BASES = [r2h.RhMigratedTurnSaved, r2h.RhMigratedRenamedTurnSaved, r2h.RhMigratedSwappedTurnSaved]

only = os.environ.get("PROBE_ONLY")  # e.g. "RhMigratedTurnSaved:Twice"
for base in BASES:
    for suffix, steps in STEPS.items():
        name = base.__name__ + suffix
        if only and only not in (base.__name__, name, base.__name__ + ":" + suffix):
            continue
        cls = variant(base, name, steps)
        try:
            cls("V2s").run()
        except Exception as e:  # report, keep going
            os.write(1, ("PROBE-ERROR %s %r\n" % (name, e)).encode("utf-8"))
os.write(1, b"PROBE-DONE\n")
