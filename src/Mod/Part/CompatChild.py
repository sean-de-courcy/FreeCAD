# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""The second process of the upgrade check (FreeCAD-CH, ops#1556 b; CompatLater.Comparison starts it):
FreeCADCmd runs this file. It opens copies of files an older release saved, which checks them in full
(CompatCheck), and writes what was found for the program, which decides what to do with it. Its
settings, its cache and the copies are in the folder of the job, which the program removes."""

import json
import os
import sys

SETTERS = {
    "String": "SetString",
    "Integer": "SetInt",
    "Float": "SetFloat",
    "Boolean": "SetBool",
    "Unsigned Long": "SetUnsigned",
}

# What the program shows of a document's report
REPORTED = (
    "verdict",
    "lines",
    "headline",
    "objects",
    "folded",
    "quiet",
    "notCompared",
    "unread",
    "changedLeftOut",
    "explained",
)


def applySettings(App, settings):
    for path, entries in settings.items():
        group = App.ParamGet(path)
        for kind, name, value in entries:
            if kind in SETTERS:
                getattr(group, SETTERS[kind])(name, value)
    # Checked in full, whatever the program's limit: this is the check nobody waits for
    App.ParamGet("User parameter:BaseApp/Preferences/Mod/Part/General").SetInt(
        "CheckAtOpenSeconds", -1
    )


class NotTheCopies(Exception):
    """A link led out of the copies: that file can hold newer results"""


def compare(job):
    import FreeCAD as App

    applySettings(App, job["settings"])
    import CompatCheck

    CompatCheck.keepCopies = False
    copies = {entry["place"]: entry["copy"] for entry in job["files"]}
    reports = {}  # by path: the next open clears what it opens again, not the others
    for place in job["main"]:
        wanted = CompatCheck._canonical(copies[place])
        if not any(
            doc.FileName and CompatCheck._canonical(doc.FileName) == wanted
            for doc in App.listDocuments().values()
        ):
            App.openDocument(copies[place])
    known = {CompatCheck._canonical(copy) for copy in copies.values()}
    for doc in App.listDocuments().values():
        if doc.FileName and CompatCheck._canonical(doc.FileName) not in known:
            name = os.path.basename(doc.FileName)
            raise NotTheCopies(f"a link to '{name}' is stored as a path that leads to the file itself")
    for doc in App.listDocuments().values():
        if doc.FileName and doc.Name in CompatCheck.reports:
            reports[CompatCheck._canonical(doc.FileName)] = CompatCheck.reports[doc.Name]
    speed = CompatCheck._speed(CompatCheck._loadCache())
    documents = []
    for entry in job["files"]:
        copy = CompatCheck._canonical(entry["copy"])
        report = reports.get(copy, {})
        documents.append(
            {
                "place": entry["place"],
                "sha256": entry["sha256"],
                "entry": CompatCheck._cacheEntry(CompatCheck.fileKey(entry["copy"])),
                "check": speed.get(copy),
                "report": {name: report[name] for name in REPORTED if name in report},
            }
        )
    return documents


def main():
    code = 1
    try:
        with open(os.environ["FREECAD_COMPARE_JOB"], encoding="utf-8") as fh:
            job = json.load(fh)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:
            result = {"documents": compare(job)}
        except NotTheCopies as e:
            result = {"error": str(e)}
        temp = job["report"] + ".tmp"
        with open(temp, "w", encoding="utf-8") as fh:
            json.dump(result, fh, default=str)
        os.replace(temp, job["report"])
        code = 0
    except BaseException:
        import traceback

        traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # no console, and nothing to save


if "FREECAD_COMPARE_JOB" in os.environ:  # not when it is only imported
    main()
