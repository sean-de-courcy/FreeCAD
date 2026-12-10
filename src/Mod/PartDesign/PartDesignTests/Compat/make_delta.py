# SPDX-License-Identifier: LGPL-2.1-or-later
"""Writes a generation's delta files (beta-compatibility 3.5) from a gate run's report: the
intended changes of a `compat-change` or `compat-neutral` PR, one `<gen>/<model>.delta.json` per
model that changed, each float the gate found changed with the record's old value and this
build's new one.

    1. Run the gate on the PR's build with FREECAD_COMPAT_REPORT=<report>: every pass that
       differs dumps `<label>.<pass>.<stem>.expected.json` and `.actual.json` there. Run the
       whole TestCompatCorpus (both children): the rehearsal dumps as `rehearsal-<label>...`, and
       a generation it rehearses needs its own entries, "<where> @rehearsal-<pass>" (ops#1216).
    2. python make_delta.py <report> <corpus> --issue ops#n --label compat-change
           --approved "<who, when>" --why "<the change>" [--rel 1e-9]
       (<corpus> is the folder holding gen<k>/; CompatRecord.py must be importable: run it with
       src/Mod/Part on PYTHONPATH, or from the build's Mod/Part folder.)
    3. Rerun the gate: it must pass. Review every entry: a delta is a result change the user sees.

A count, a flag (an object's `invalid`, a reference's `broken`) or a field present on one side
only is written as an exact entry (CompatRecord.exactEntry; ops#1223 E2, c882), and so are a shape's type
change and an object's names lines that went and came (`<Obj>.names`: {"exact", "gone", "new"}; ops#1377,
notes/compat-names-type-entries.md) where no names entry below holds them. An object's
names lines that kept their name at another centre or measure are written as one names entry,
each old line paired with its new one by the name (CompatRecord.namesEntry; ops#1216, c909). A
refine merge of faces into one face of the same area and centre, and the renames it carries into
the features built on it, are written in the same entry as "merges" and "carried" groups
(CompatRecord.namesEntries; ops#1367, c909, notes/merge-names-entry-1367.md). Any
other change that isn't a float (a type, a string or list changed into another) can't be a delta: it is printed and the script exits 1. An entry found in several passes must agree within its tolerance; the recompute
pass's (against the saved record) is kept. One exception: a float whose open pass (the saved shape read) and built
passes (recompute, roundtrip) give two new values from one old is written twice, "<where> @open" and `where` for the
built passes (ops#1223 E2: a readout change seen on open, a fillet that fails on recompute). Windows and macOS halves: each half's delta takes its
own old values from its own report, so run the gate over both halves (the corpus holds them) and
the new values, one build's, hold on the other platform within --rel (CompatRecord.DELTA_TOLERANCE).
"""

import argparse
import json
import os
import re
import sys

import CompatRecord

REPORT = re.compile(
    r"(?P<rehearsal>rehearsal-)?(?P<gen>gen\d+(?:-macos)?)-(?P<model>.+)-(?P<order>ordered|alone)"
    r"\.(?P<pass>open|recompute|roundtrip)\.(?P<stem>[^.]+)\.expected\.json"
)
PREFERRED = {"recompute": 0, "roundtrip": 1, "open": 2}


def collect(report, rel):
    """{gen: {model: {stem: {where: entry}}}} and the lines that can't be deltas."""
    found, problems = {}, []
    for fileName in sorted(os.listdir(report)):
        m = REPORT.fullmatch(fileName)
        if not m:
            continue
        expected = CompatRecord.load(os.path.join(report, fileName))
        actual = CompatRecord.load(
            os.path.join(report, fileName.replace(".expected.json", ".actual.json"))
        )
        stage = "recompute" if m["pass"] != "open" else "open"
        if m["rehearsal"]:
            stage = "rehearsal"
        elif hasNames(expected) and not hasNames(actual):
            # a gate pass that compared no names: a generation of an older naming revision, which
            # the gate compares in its older form (guess records the migration adds left out;
            # ops#1216, gen6's broken datums gain tier3 guesses at the round trip)
            from PartDesignTests.Compat.TestCompatCorpus import olderForm

            expected, actual = olderForm(expected, actual, atOpen=m["pass"] == "open")
        # The open pass's touched flags aren't compared by the gate for an older generation, whose
        # open migrates it; a real difference there still shows when the gate is rerun (step 3)
        entries, others = CompatRecord.deltaEntries(
            expected, actual, stage, rel, touched=m["pass"] != "open"
        )
        problems += [f"{fileName}: {line}" for line in others]
        if m["rehearsal"]:
            # the rehearsal's own entries (ops#1216): "<where> @rehearsal-<pass>", held in that
            # pass of the rehearsal alone (CompatRecord.deltasFor)
            entries = {f"{where} @rehearsal-{m['pass']}": e for where, e in entries.items()}
        stems = found.setdefault(m["gen"], {}).setdefault(m["model"], {})
        held = stems.setdefault(m["stem"], {})
        if any("built" in e for e in entries.values()) and halfPlatform(m["gen"]) != sys.platform:
            # FreeCAD-CH (ops#1367 gen9): a built entry holds one platform's result with no
            # tolerance of its own, so each half's comes from its own platform's gate report
            problems.append(
                f"{fileName}: a refusal turned into a result in {m['gen']}, the half saved on "
                f"{halfPlatform(m['gen'])}: run make_delta on that platform's own gate report"
            )
            continue
        for where, entry in entries.items():
            entry["pass"] = m["pass"]
            entry["seen"] = {m["pass"]}
            known = held.get(where)
            if known is None:
                held[where] = entry
                continue
            if "built" in entry or "built" in known:
                # FreeCAD-CH (ops#1367 gen9): a refusal turned into a result; every pass that
                # built it must give the same result (at the recompute tolerance)
                problems += builtDisagreement(known, entry, where, fileName)
                entry["seen"] |= known["seen"]
                known["seen"] |= entry["seen"]
                keep, other = (entry, known) if PREFERRED[entry["pass"]] < PREFERRED[known["pass"]] else (known, entry)
                if "names" not in keep.get("built", {}) and "names" in other.get("built", {}):
                    # a pass that recorded no names (the rehearsal's dump, which may overwrite the
                    # gate's in the same report): the names come from the pass that has them
                    keep["built"]["names"] = other["built"]["names"]
                held[where] = keep
                continue
            if not (whole(entry) or whole(known)):
                split = splitOpen(held, where, known, entry, rel, fileName)
                if split is not None:
                    problems += split
                    continue
            entry["seen"] |= known["seen"]
            known["seen"] |= entry["seen"]
            if whole(entry) or whole(known):
                # an exact entry (ops#1223 E2) or a names entry (ops#1216, ops#1367, ops#1377): every pass must see
                # the same change, exactly
                for key in ("exact", "old", "new", "gone", "lines", "merges", "carried"):
                    a = known.get(key, CompatRecord.ABSENT)
                    b = entry.get(key, CompatRecord.ABSENT)
                    if not CompatRecord.sameValue(a, b):
                        problems.append(f"{fileName}: {where}'s {key} {b!r} differs from {known['pass']}'s {a!r}")
                if PREFERRED[entry["pass"]] < PREFERRED[known["pass"]]:
                    held[where] = entry
                continue
            problems += disagreement(known, entry, where, rel, fileName)
            if PREFERRED[entry["pass"]] < PREFERRED[known["pass"]]:
                held[where] = entry
    return found, problems


def halfPlatform(gen):
    """The platform that saves a generation's half (make_generation.HALVES)."""
    return "darwin" if gen.endswith("-macos") else "win32"


def builtDisagreement(known, entry, where, fileName):
    """The lines for two passes' `built` entries of one object that don't give the same result."""
    if "built" not in known or "built" not in entry:
        return [f"{fileName}: {where} is a built entry in one pass and not in {known['pass']}"]
    keys = [sorted(e["built"].get("props") or {}) for e in (known, entry)]
    if keys[0] != keys[1]:
        # `compare` walks the expected side's props only
        return [f"{fileName}: {where} holds the lists {keys[1]}, {known['pass']}'s {keys[0]}"]
    one = {"objects": {"o": known["built"]}}
    two = {"objects": {"o": entry["built"]}}
    names = "names" in known["built"] and "names" in entry["built"]
    lines, _ = CompatRecord.compare(one, two, "recompute", touched=False, names=names)
    return [f"{fileName}: {where} differs from {known['pass']}'s: {line}" for line in lines]


def hasNames(rec):
    return any("names" in obj for obj in rec.get("objects", {}).values())


def whole(entry):
    """Whether an entry holds its change exactly (an exact or a names entry: pairs, merges or
    carried renames, ops#1367), not as a float."""
    return entry.get("exact") is True or any(k in entry for k in ("lines", "merges", "carried"))


def disagreement(known, entry, where, rel, fileName):
    """The lines for a float entry whose old or new differs between two passes beyond `rel`."""
    out = []
    for key in ("old", "new"):
        a, b = known[key], entry[key]
        # FreeCAD-CH (ops#683, c768): an absolute floor beside the relative tolerance, so a
        # quaternion's 0 and 6e-17 agree
        floor = max(entry.get("abs", 0.0), CompatRecord.DELTA_TOLERANCE[1])
        if abs(a - b) > max(floor, rel * max(abs(a), abs(b))):
            out.append(f"{fileName}: {where}'s {key} {b} differs from {known['pass']}'s {a}")
    return out


def splitOpen(held, where, known, entry, rel, fileName):
    """FreeCAD-CH (ops#1223 E2): the open pass reads the saved shape and a recompute builds
    another, so one float field has a new value in the open pass and another in the built passes
    (recompute, roundtrip), both from the same old. Then the open's entry is held as
    "<where> @open" and the built passes' as `where` (CompatRecord.deltasFor), and the result is
    the problem lines (none). Another order's open pass, once split, is checked against the held
    "<where> @open". Any other case is left to the caller (None)."""
    opener = held.get(where + " @open")
    if opener is not None and entry["pass"] == "open":
        # a second order (alone, ordered): its open pass against the open entry already held
        opener["seen"] |= entry["seen"]
        return disagreement(opener, entry, where, rel, fileName)
    lines = disagreement(known, entry, where, rel, fileName)
    if not lines or any(f"{where}'s old " in line for line in lines):
        return None  # the same record holds one old value: a different old is a real problem
    if opener is not None:
        return None
    if known["seen"] == {"open"} and entry["pass"] != "open":
        opened, built = known, entry
    elif entry["pass"] == "open" and "open" not in known["seen"]:
        opened, built = entry, known
    else:
        return None
    held[where + " @open"] = opened
    held[where] = built
    return []


def entryOf(e, where=""):
    """A delta file's entry. A change the open pass didn't see (a recompute changes what the file
    holds, as C2's frames do: ops#683) holds only in the passes that saw it (`deltasFor`); a key
    with its pass ("<where> @<pass>") holds there alone already."""
    out = {k: e[k] for k in ("exact", "old", "new", "gone", "lines", "merges", "carried", "rel", "abs", "built") if k in e}
    if "open" not in e["seen"] and not CompatRecord.PASS_KEY.fullmatch(where):
        out["passes"] = sorted(e["seen"])
    return out


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("report")
    parser.add_argument("corpus")
    parser.add_argument("--issue", required=True)
    parser.add_argument("--label", required=True, choices=("compat-change", "compat-neutral"))
    parser.add_argument("--approved", required=True)
    parser.add_argument("--why", required=True)
    parser.add_argument("--rel", type=float, default=CompatRecord.DELTA_TOLERANCE[0])
    # FreeCAD-CH (ops#1374): a rehearsal child's report, written into the model's existing delta
    # file as its forcedMigration section (the forced naming migration's results only)
    parser.add_argument("--forced", action="store_true")
    # with --forced: each document's console line, "<document>:<moved>:<broken>" (pinned exactly)
    parser.add_argument("--counts", action="append", default=[])
    args = parser.parse_args(argv)
    found, problems = collect(args.report, args.rel)
    for line in problems:
        print("not a delta:", line)
    if problems:
        return 1
    for gen, models in sorted(found.items()):
        for model, stems in sorted(models.items()):
            changes = {
                stem: {where: entryOf(e, where) for where, e in sorted(held.items())}
                for stem, held in sorted(stems.items())
                if held
            }
            if not changes:
                continue
            path = os.path.join(args.corpus, gen, model + ".delta.json")
            if args.forced:
                if not os.path.exists(path):
                    print(f"{path}: no delta file for the forcedMigration section")
                    return 1
                with open(path, encoding="utf-8") as fh:
                    body = json.load(fh)
                if CompatRecord.FORCED in body:
                    print(f"{path} has a {CompatRecord.FORCED} section: merge by hand")
                    return 1
                counts = {}
                for item in args.counts:
                    doc, moved, broken = item.rsplit(":", 2)
                    counts[doc] = {"moved": int(moved), "broken": int(broken)}
                if not counts:
                    print("--forced needs --counts <document>:<moved>:<broken>")
                    return 1
                body[CompatRecord.FORCED] = {"why": args.why, "changes": changes, "counts": counts}
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(body, fh, indent=1, sort_keys=True)
                    fh.write("\n")
                print(path, sum(len(v) for v in changes.values()), "forced entries")
                continue
            if os.path.exists(path):
                print(f"{path} exists: merge by hand")
                return 1
            body = {
                "format": 1,
                "issue": args.issue,
                "label": args.label,
                "approved": args.approved,
                "why": args.why,
                "changes": changes,
            }
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(body, fh, indent=1, sort_keys=True)
                fh.write("\n")
            print(path, sum(len(v) for v in changes.values()), "entries")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
