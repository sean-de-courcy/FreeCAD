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

"""What the user sees of the upgrade check at the open (ops#323 PR E2; ops repo
`notes/upgrade-check-e2.md` 4, `notes/beta-compatibility.md` 2.6).

`Gui::Application::checkForRecomputes()` calls `afterOpen()` after every open in the GUI. It reads
`CompatCheck.reports` and, once per report:
- "differ": one dialog for the open's documents (what changed per feature, why, where the copy of
  the file as it was went; Select / Reopen as saved / OK) and a notification entry each; only the
  entry for a document edited since its check (a macro's open; the dialog comes at the next GUI
  open, the entry at once: `tellSoon()`, ops#1599);
- "differ, warned before": a notification entry;
- "legacy" (a legacy copy, or reopened as saved): a notification entry;
- a quiet report (the shapes are only divided differently, ops#1530): nothing;
- a check not carried through (stopped, failed, or the time limit; ops#1517): a notification entry;
- "not compared" (a large document shown as saved, ops#1556): a second process compares its older
  file. A note in the status bar says so until it ends, whichever document is in front (Sean,
  2026-12-28); one that is not compared by itself has a notification entry that says why. A difference
  is told in the same dialog, which then doesn't block the window, a comparison that failed in an
  entry; the same results in none.
FreeCADCmd shows CompatCheck's report lines only."""

import atexit
import os
import types

import FreeCAD as App
import FreeCADGui as Gui

import CompatCheck
import CompatLater
from PySide import QtCore

COLUMNS = ("Feature", "What changed")


def _translate(text):
    try:
        return App.Qt.translate("CompatCheck", text)
    except Exception:
        return text


def _notify(doc, text):
    try:
        App.Console.PrintNotification(doc.Label, text + "\n")
    except Exception:
        App.Console.PrintWarning(f"{doc.Label}: {text}\n")


def _pointed(text):
    """The headline of a report with more lines, and where they are (ops#1599)"""
    return text.rstrip(".") + ". " + _translate("Every line of the check is in the report view.")


def _takeProblems(doc):
    """What got worse in the check's recompute, (text, whether something failed): Document::recompute()
    left it to the check's message"""
    failed = App.getCompatFlag(doc, "CheckErrors")
    text = failed or App.getCompatFlag(doc, "CheckWarnings")
    for name in ("CheckErrors", "CheckWarnings"):
        App.setCompatFlag(doc, name, "")
    return text, bool(failed)


def _modalAllowed():
    """No modal dialog where tests open old files (the recompute prompt's switch too)."""
    try:
        return not App.ConfigGet("SuppressRecomputeRequiredDialog")
    except Exception:
        return True


def _current(name, report):
    """The open document the report is about, or None: gone, or another file under its name."""
    doc = App.listDocuments().get(name)
    if doc is None:
        return None
    path = report.get("path")
    if path and doc.FileName and CompatCheck._canonical(doc.FileName) != path:
        return None
    return doc


def _late(doc, report):
    """Whether the document was edited after its check (the dialog would come late: a macro's
    open shown at the next File > Open): then only the notification, and no Reopen as saved,
    which would drop the edits. Any difference from the state the check left counts: a property
    edit, an object deleted or added, a GUI command (CompatCheck.documentState)."""
    before = report.get("edits")
    if not isinstance(before, dict):
        return True  # no record of the state at the check: never offer to drop the document
    now = CompatCheck.documentState(doc)
    return (
        bool(set(now["edits"]) - set(before.get("edits") or []))
        or now["names"] != before.get("names")
        or now["undo"] != before.get("undo")
    )


def tellSoon():
    """After a check: what no GUI open tells, as a macro's `App.openDocument()` has none, is told
    once the program is idle: the entries only. After a GUI open nothing is left to tell. When the
    next file is being checked by then, its own open tells it (_underWay)."""
    QtCore.QTimer.singleShot(0, lambda: _tellReports(entriesOnly=True))


def afterOpen():
    """Shows each open document's new report once (see the module's docstring): one dialog for
    all the documents of this open that compute differently."""
    differ, asSaved = _tellReports()
    if differ and _modalAllowed():
        dialog = UpgradeDialog(differ)
        dialog.exec()
        if dialog.reopen:
            _reopen(dialog.reopen)
    try:
        named = compareLater()
    except Exception as e:
        named = set()
        App.Console.PrintError(f"The comparison with older results did not start: {e}\n")
    for name, report in asSaved:  # neither in the note nor told why: tried or compared before
        doc = _current(name, report)
        if doc is not None and name not in named and not report.get("told"):
            report["told"] = True
            lines = report.get("lines") or []
            _notify(doc, lines[0] if lines else _translate("shown as saved, not compared with this build"))


def _underWay(name, entriesOnly):
    """Whether the document's check hasn't ended: the timer of an earlier open can fire while the
    check handles events, and the report has no result yet (ops#1599)"""
    return entriesOnly and name in CompatCheck._state


def _tellReports(entriesOnly=False):
    """One notification entry for each document with something new to tell. Returns the documents
    for the dialog and those shown as saved, [(document, report)] and [(name, report)]. With
    `entriesOnly` the reports stay for the next GUI open, which has no second entry for them."""
    problems = {}  # {name: (text, whether something failed)}, each told once, in one message with
    for doc in App.listDocuments().values():  # the check's own where it has one (ops#1599)
        if _underWay(doc.Name, entriesOnly):
            continue
        text, failed = _takeProblems(doc)
        if text:
            problems[doc.Name] = (text, failed)

    try:
        return _tellEach(problems, entriesOnly)
    finally:  # what no report's entry told, also if a report could not be shown
        for name, (text, failed) in problems.items():
            say = App.Console.PrintUserError if failed else App.Console.PrintUserWarning
            say(App.getDocument(name).Label, text + "\n")


def _tellEach(problems, entriesOnly):
    """The entries of _tellReports(); takes out of `problems` what they tell"""
    differ = []
    asSaved = []

    def tell(doc, text):
        report = CompatCheck.reports[doc.Name]
        if report.get("noted"):
            return
        report["noted"] = True
        worse = problems.pop(doc.Name, None)
        _notify(doc, f"{text} {worse[0].rstrip('.')}." if worse else text)

    for name, report in list(CompatCheck.reports.items()):
        if report.get("shown") or _underWay(name, entriesOnly):
            continue
        doc = _current(name, report)
        if doc is None:
            CompatCheck.reports.pop(name, None)  # of a document closed, or of another file
            continue
        if not entriesOnly:
            report["shown"] = True
        verdict = report.get("verdict")
        lines = report.get("lines") or []
        if report.get("quiet"):
            continue
        if verdict == "differ" and not report.get("objects"):
            # Only divided differently, but some objects could not be read or checked
            tell(doc, lines[-1] if lines else _translate("not checked against this build"))
        elif verdict == "differ":
            tell(
                doc,
                _pointed(_headline(report) or _translate("computes differently in this build")),
            )
            if not _late(doc, report):
                differ.append((doc, report))
        elif verdict == "differ, warned before":
            tell(doc, lines[0] if lines else _translate("computes differently in this build"))
        elif verdict == "legacy":
            message = App.getCompatFlag(doc, "LegacyCopy") or (lines[0] if lines else "")
            tell(doc, message)
        elif verdict == "not compared":
            asSaved.append((name, report))
        elif verdict in ("not checked", CompatCheck.SAME_IN_PART) and (
            lines or CompatCheck.notCarriedThrough(doc.FileName)
        ):
            tell(
                doc,
                lines[-1]
                if lines
                else _translate(
                    "not checked against this build. Closed without saving, it is checked again at "
                    "its next open; a save keeps the file as it was first"
                ),
            )
    return differ, asSaved


# The comparison beside the program (ops#1556): the one running, the timer that asks for its end,
# and the dialog on what it found, which has no parent call to hold it
_comparison = None
_comparing = {}  # {name: the older file} of the documents it is for
_timer = None
_note = None  # the note's label while it is in the status bar
_found = None
_dialogs = []
POLL_MS = 2000
NOTE = "CompatCheckComparing"
LINKED = "leads to the file itself"  # CompatChild.NotTheCopies


def _showNote():
    """The note (_setNote()), whose failure must not end the comparison it tells of"""
    try:
        return _setNote()
    except Exception as e:
        App.Console.PrintLog(f"Upgrade check: no note in the status bar ({type(e).__name__}: {e})\n")
        return set()


def _setNote():
    """Says in the status bar what is being compared and what waits for it, while that is so: the
    documents still open, by their labels. Taken out, not hidden, at the end: the status bar shows
    every item again when another one is added. Returns the names of the documents that the user can
    see there"""
    global _note
    from PySide import QtWidgets

    window = Gui.getMainWindow()
    documents = App.listDocuments()
    names, others = [], []
    if _comparison is not None:
        names = [n for n, f in _comparing.items() if n in documents and _holds(documents[n], f)]
        others = CompatCheck.waitingToCompare()
    if not names and not others:
        if _note is not None:
            note, _note = _note, None
            window.removeStatusBarItem(NOTE)
            note.deleteLater()
        return set()
    now = [documents[n].Label for n in names]
    waiting = [documents[n].Label for n in others]
    short = lambda names: names[0] + (f" (+{len(names) - 1})" if len(names) > 1 else "")
    parts, full = [], []
    if now:
        text = _translate("Still comparing with older results") + ": "
        parts.append(text + short(now))
        full.append(text + ", ".join(now))
    if waiting:
        text = _translate("Waiting to be compared") + ": "
        parts.append(text + short(waiting))
        full.append(text + ", ".join(waiting))
    full.append(_translate("You can go on working. A difference is told at the end."))
    if _note is None:
        _note = QtWidgets.QLabel()
        _note.setTextFormat(QtCore.Qt.PlainText)
        window.addStatusBarItem(
            _note, id=NOTE, title=_translate("Comparison with older results"), persistentVisibility=False
        )
    _note.setText("; ".join(parts))
    _note.setToolTip("\n".join(full))
    return {*names, *others} if window.statusBar().isVisible() else set()


def _holds(doc, file):
    """Whether `doc` is still the one opened from the older `file`: another one can have its name"""
    return file is not None and any(held == file for _release, held in CompatCheck._heldResults(doc))


def compareLater(asked=False):
    """Starts it for the documents that need it (CompatCheck.compareLater); one at a time, the next
    after its end. `asked`: by the command, whatever the memory. Returns the names of the documents
    that the user was told of, by the note or in an entry"""
    global _comparison, _comparing, _timer
    if _comparison is not None:
        if asked:
            _notify(App.ActiveDocument, _translate("another comparison is still running"))
        return _showNote()
    active = App.ActiveDocument
    names = [active.Name] if asked and active else CompatCheck.waitingToCompare()
    try:
        _comparison, answers = CompatCheck.compareLater(asked)
    except Exception as e:  # none of them stays without a word
        App.Console.PrintError(f"The comparison with older results did not start: {e}\n")
        answers = dict.fromkeys(names, str(e) or type(e).__name__)
    if _comparison is not None:  # first of all: whatever fails below, its end is seen
        if _timer is None:
            _timer = QtCore.QTimer()
            _timer.timeout.connect(_look)
            atexit.register(stopComparing)
        _timer.start(POLL_MS)
    documents = App.listDocuments()
    answers = {name: why for name, why in answers.items() if name in documents}
    _comparing = {n: CompatCheck.heldFile(documents[n]) for n, why in answers.items() if why is None}
    seen = _showNote()
    for name, why in answers.items():
        doc = documents[name]
        if name in CompatCheck.reports:
            CompatCheck.reports[name]["told"] = True
        if why is not None:
            _notifyNotCompared(doc, why)
            continue
        text = _translate("compared with this build in the background")
        if App.getOlderResults(doc):
            text = _translate("shown as saved; compared with this build in the background")
        if name in seen:  # the note says it: nothing that pops up
            App.Console.PrintMessage(f"{doc.Label}: {text}\n")
        else:
            _notify(doc, text)
    return set(answers)


def _notifyNotCompared(doc, why):
    if not App.getOlderResults(doc):  # a recompute of everything replaced them meanwhile
        _notify(
            doc,
            _translate("recomputed in this build; not compared with the results it was saved with")
            + f" ({why})",
        )
        return
    if CompatCheck.PARTLY in why:  # another time ends the same
        _notify(doc, _translate("shown as saved") + f": {why}")
        return
    text = _translate("shown as saved, not compared with this build") + f" ({why})"
    if not (LINKED in why and _readsNamed(doc, why)):  # nor does it help there
        text += ". " + _translate("Tools > Compare with Older Results does it")
    _notify(doc, text)


def _readsNamed(doc, why):
    """Whether `doc` reads the file that `why` names: the reason is told to every document of the
    comparison, and those that don't read it can be compared alone"""
    others = [other for other in CompatLater.readBy(doc) if other.Name != doc.Name]
    return any(f"'{os.path.basename(other.FileName)}'" in why for other in others if other.FileName)


def _busy():
    """An open or a recompute under way that lets the timer in: its documents are not to be looked at"""
    return any(doc.Restoring or doc.Recomputing for doc in App.listDocuments().values())


def stopComparing():
    """Ends the second process. Its documents are compared at the next open of a file that still
    says that it holds older results"""
    global _comparison
    if _timer is not None:
        _timer.stop()
    ended, _comparison = _comparison, None
    if ended is None:
        return
    try:
        ended.stop()
    except Exception as e:
        App.Console.PrintLog(f"Upgrade check: the second process: {type(e).__name__}: {e}\n")
    _showNote()


def _look():
    """Whether the comparison came to its end, and what it found"""
    global _found, _dialogs
    if _busy():
        return
    why = None
    try:
        documents = _comparison.poll() if _comparison is not None else []
    except Exception as e:
        documents, why = [], str(e) or type(e).__name__
    if documents is None:
        _showNote()  # one closed, opened or renamed meanwhile
        return
    stopComparing()
    items = []
    try:
        differ, missed = CompatCheck.adopt(documents)
    except Exception as e:
        differ, missed, why = [], {}, f"{type(e).__name__}: {e}"
    for name, file in _comparing.items():  # none ends without a word but the same results
        doc = App.listDocuments().get(name)
        if doc is not None and name not in differ and name not in missed and _holds(doc, file):
            missed[name] = why or _translate("no result")
    _tellClosed(documents)
    for name, reason in missed.items():
        doc = App.listDocuments().get(name)
        if doc is not None:
            _notifyNotCompared(doc, reason)
    for name in differ:
        doc = App.getDocument(name)
        report = CompatCheck.reports[name]
        report["shown"] = True
        _notify(doc, _pointed(_headline(report) or _translate("computes differently in this build")))
        items.append((doc, report))
    if items and _modalAllowed():
        _found = UpgradeDialog(items)
        _dialogs = [d for d in _dialogs if d.dialog.isVisible()] + [_found]
        _found.dialog.show()
    compareLater()  # a document opened meanwhile
    Gui.Command.update()  # the menu entry: a mark that ends tells nobody


def _tellClosed(documents):
    """A difference of a document closed or read again since: an entry. Its file can hold this
    build's results by now, and then no later open would tell it"""
    found = {entry.get("sha256"): entry for entry in documents}
    for name, file in _comparing.items():
        entry = found.get((file or "").split(":")[0])
        # by the file: another document can have the name, and the document another name
        if entry is None or any(_holds(doc, file) for doc in App.listDocuments().values()):
            continue
        report = entry.get("report") or {}
        if report.get("verdict") != "differ" or report.get("quiet"):
            continue
        closed = types.SimpleNamespace(Label=os.path.basename(entry.get("place") or name))
        text = _headline(report) or _translate("computes differently in this build")
        _notify(closed, text + " " + _translate("(found after it was closed or read again)"))


def _reopen(name):
    try:
        CompatCheck.reopenAsSaved(name)
    except Exception as e:
        App.Console.PrintError(f"Reopen as saved failed: {e}\n")
        return
    afterOpen()  # the reopened document's own notification


def _headline(report):
    """What a document that computes differently is told first: not a line about what was left
    out, which may come before it (ops#1520)."""
    lines = report.get("lines") or []
    return report.get("headline") or (lines[0] if lines else "")


def _summaryText(doc, report):
    """The dialog's text above the table: the headline, the explanations, the copy."""
    parts = [_headline(report) or f"'{doc.Label}' computes differently in this build."]
    explained = report.get("explained") or []
    if explained:
        parts.append(_translate("Why:") + "\n" + "\n".join(f"- {t}" for t in explained))
    else:
        parts.append(_translate("Not explained by a listed change: please report it."))
    if report.get("recomputed"):
        parts.append(
            _translate(
                "Compared in the background: the document was recomputed meanwhile and shows this "
                "build's results."
            )
        )
    elif report.get("later"):
        parts.append(
            _translate(
                "Compared in the background: the document still shows the results it was saved with. "
                "The features you edit, and those after them, get the new ones."
            )
        )
    if report.get("copy"):
        parts.append(_translate("The file as it was is kept as:") + "\n" + report["copy"])
    else:
        noCopy = App.getCompatFlag(doc, "NoLegacyCopy")
        parts.append(
            _translate("No copy of the file as it was could be made")
            + (f" ({noCopy})" if noCopy else "")
            + ". "
            + _translate("Saving it in place replaces the file as it was.")
        )
    return "\n\n".join(parts)


def _rows(doc, report):
    """[(label, what changed)] of the changed features, by label."""
    rows = []
    for objName, what in (report.get("objects") or {}).items():
        obj = doc.getObject(objName)
        rows.append((obj.Label if obj is not None else objName, what))
    return sorted(rows)


def _foldedText(doc, report):
    """(the line on the objects that are only divided differently, their labels), or ("", "")"""
    names = report.get("folded") or []
    if not names:
        return "", ""
    objects = [doc.getObject(n) for n in names]
    labels = sorted(o.Label if o is not None else n for n, o in zip(names, objects))
    line = _translate("%n more are the same shape, only divided or stored differently")
    return line.replace("%n", str(len(names))), "\n".join(labels)


def _notComparedText(doc, report):
    notCompared = report.get("notCompared") or {}
    if not notCompared:
        return ""
    items = []
    for objName, why in sorted(notCompared.items()):
        obj = doc.getObject(objName)
        items.append(f"{obj.Label if obj is not None else objName}: {why}")
    return _translate("Not compared:") + "\n" + "\n".join(items)


class UpgradeDialog:
    """The dialog for the documents of one open that compute differently, `items` [(doc,
    report)]: built by the constructor, shown by exec() (a test builds it without showing it).
    With more than one document a list on top picks the one shown. `reopen` is the name of the
    document to reopen as saved after the dialog, or None."""

    def __init__(self, items, parent=None):
        from PySide import QtCore, QtWidgets

        self.items = list(items)
        self.reopen = None
        self.dialog = QtWidgets.QDialog(parent or Gui.getMainWindow())
        layout = QtWidgets.QVBoxLayout(self.dialog)

        self.documents = QtWidgets.QComboBox()
        self.documents.addItems([doc.Label for doc, _ in self.items])
        self.documents.setVisible(len(self.items) > 1)
        layout.addWidget(self.documents)

        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(self.text.textInteractionFlags() | _selectable())
        layout.addWidget(self.text)

        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([_translate(c) for c in COLUMNS])
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

        # What doesn't matter, folded away: a click opens the names (ops#1530)
        self.folded = QtWidgets.QToolButton()
        self.folded.setCheckable(True)
        self.folded.setAutoRaise(True)
        self.folded.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.folded.toggled.connect(self._unfold)
        layout.addWidget(self.folded)
        self.foldedNames = QtWidgets.QPlainTextEdit()
        self.foldedNames.setReadOnly(True)
        self.foldedNames.setMaximumHeight(120)
        layout.addWidget(self.foldedNames)

        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QtWidgets.QDialogButtonBox()
        self.selectButton = buttons.addButton(_translate("Select"), QtWidgets.QDialogButtonBox.ActionRole)
        self.reopenButton = buttons.addButton(
            _translate("Reopen as Saved"), QtWidgets.QDialogButtonBox.DestructiveRole
        )
        self.reopenButton.setToolTip(
            _translate(
                "Close this document and open its file again as it was saved: not checked, "
                "not saved in place (a legacy copy)"
            )
        )
        self.okButton = buttons.addButton(QtWidgets.QDialogButtonBox.Ok)
        self.selectButton.clicked.connect(self.select)
        self.reopenButton.clicked.connect(self._reopenClicked)
        self.okButton.clicked.connect(self.dialog.accept)
        layout.addWidget(buttons)
        self.documents.currentIndexChanged.connect(self._show)
        self._show(0)
        self.dialog.resize(720, 420)

    def _show(self, index):
        """Fills the dialog with the document `index` of `items`."""
        from PySide import QtWidgets

        self.doc, self.report = self.items[index]
        if self.report.get("later") and self.doc not in App.listDocuments().values():
            self.objects = []
            self.text.setText(_translate("This document was closed."))
            self.table.setRowCount(0)
            for widget in (self.folded, self.foldedNames, self.note, self.reopenButton):
                widget.setVisible(False)
            return
        self.reopenButton.setVisible(not self.report.get("later"))  # it is shown as saved
        self.objects = list((self.report.get("objects") or {}).keys())
        self.dialog.setWindowTitle(_translate("Computes Differently: ") + self.doc.Label)
        self.text.setText(_summaryText(self.doc, self.report))
        rows = _rows(self.doc, self.report)
        self.table.setRowCount(len(rows))
        for row, (label, what) in enumerate(rows):
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(label))
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(what))
        self.table.resizeColumnToContents(0)
        line, names = _foldedText(self.doc, self.report)
        self.folded.setText(line)
        self.folded.setVisible(bool(line))
        self.foldedNames.setPlainText(names)
        self.folded.setChecked(False)
        self._unfold(False)
        notCompared = _notComparedText(self.doc, self.report)
        self.note.setText(notCompared)
        self.note.setVisible(bool(notCompared))

    def _unfold(self, unfolded):
        from PySide import QtCore

        self.folded.setArrowType(QtCore.Qt.DownArrow if unfolded else QtCore.Qt.RightArrow)
        self.foldedNames.setVisible(unfolded)

    def select(self):
        """Selects the shown document's changed features in the tree (the dialog stays open)."""
        if self.report.get("later") and self.doc not in App.listDocuments().values():
            return  # closed since: this dialog doesn't hold up the window
        Gui.Selection.clearSelection()
        for objName in self.objects:
            if self.doc.getObject(objName) is not None:
                Gui.Selection.addSelection(self.doc.Name, objName)

    def _reopenClicked(self):
        self.reopen = self.doc.Name
        self.dialog.accept()

    def exec(self):
        return self.dialog.exec()


def _selectable():
    from PySide import QtCore

    return QtCore.Qt.TextSelectableByMouse
