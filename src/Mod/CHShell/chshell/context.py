# SPDX-License-Identifier: LGPL-2.1-or-later
"""The one object that says where the user is.

The context is derived from the active document, its active tab and the object in edit.
Selection is never an input. Every other piece of the shell listens to `changed` (the
context's name changed) and `stateChanged` (anything shown in the strips changed: the
documents, their modified flags, the tabs, the active tab)."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore

from . import util

DOCUMENTS = "Documents"
PART_STUDIO = "PartStudio"
SKETCH = "Sketch"
ASSEMBLY = "Assembly"
DRAWING = "Drawing"
VARIABLE_STUDIO = "VariableStudio"

KIND_LABEL = {
    PART_STUDIO: "Part Studio",
    ASSEMBLY: "Assembly",
    DRAWING: "Drawing",
    VARIABLE_STUDIO: "Variable Studio",
}


def tabs_of(doc):
    """[(name, kind, label)] of a document, in the bar's order."""
    try:
        return [(str(n), str(k), str(l)) for n, k, l in App.DocumentTabs.tabs(doc)]
    except Exception:
        return []


def active_tab(doc):
    try:
        return str(Gui.DocumentTabs.activeTab(doc))
    except Exception:
        return ""


def user_documents():
    """Open documents the user knows about, in opening order."""
    docs = []
    for name, doc in App.listDocuments().items():
        try:
            if getattr(doc, "Temporary", False):
                continue
            gdoc = Gui.getDocument(name)
            if gdoc is None:
                continue
        except Exception:
            continue
        docs.append(doc)
    return docs


class _AppObserver:
    def __init__(self, ctx):
        self.ctx = ctx

    def slotCreatedDocument(self, _doc):
        self.ctx.home = False  # a new or opened document is what the user asked to see
        self.ctx.poke()

    def slotDeletedDocument(self, _doc):
        self.ctx.poke()

    def slotCreatedObject(self, obj):
        try:
            self.ctx.created.emit(obj.Document.Name)
        except Exception:
            pass

    def slotActivateDocument(self, _doc):
        self.ctx.poke()

    def slotRelabelDocument(self, _doc):
        self.ctx.poke()

    def slotFinishSaveDocument(self, doc, _name):
        self.ctx.saved.emit(doc.Name)
        self.ctx.poke()


class _GuiObserver:
    def __init__(self, ctx):
        self.ctx = ctx

    def slotInEdit(self, _vp):
        self.ctx.poke()

    def slotResetEdit(self, _vp):
        # the edit is still set while this runs
        self.ctx.poke()

    def slotActivateDocument(self, _doc):
        self.ctx.poke()

    def slotDeletedDocument(self, _doc):
        self.ctx.poke()


class Context(QtCore.QObject):
    changed = QtCore.Signal(str)  # context name
    stateChanged = QtCore.Signal()  # strips must repaint
    dirty = QtCore.Signal(str)  # document name: its lists must be rebuilt
    saved = QtCore.Signal(str)
    created = QtCore.Signal(str)  # document name: an object was added to it

    def __init__(self, parent=None):
        super().__init__(parent)
        self.name = DOCUMENTS
        self.doc = ""  # active document's name
        self.tab = ""  # active tab's name
        self.kind = ""  # active tab's kind
        self.edit = ""  # name of the object in edit
        self.home = False  # the Documents page is shown over open documents
        self._signature = None
        self.poke = util.Later(self.refresh, self)
        self._app_observer = _AppObserver(self)
        self._gui_observer = _GuiObserver(self)
        App.addDocumentObserver(self._app_observer)
        Gui.addDocumentObserver(self._gui_observer)
        mw = util.main_window()
        mw.workbenchActivated.connect(self.poke)
        # C++ watches the documents (objects, the properties the lists show, undo, redo,
        # recomputes, edits) and calls back once per event-loop turn and document
        try:
            Gui.Shell.setDirtyCallback(self._on_dirty)
        except Exception:
            pass
        # anything missed by the signals is caught within half a second
        self._net = QtCore.QTimer(self)
        self._net.setInterval(500)
        self._net.timeout.connect(self.poke)
        self._net.start()

    @util.guarded
    def _on_dirty(self, doc_name):
        self.dirty.emit(str(doc_name))
        self.poke()

    def shutdown(self):
        try:
            Gui.Shell.setDirtyCallback(None)
        except Exception:
            pass
        try:
            App.removeDocumentObserver(self._app_observer)
            Gui.removeDocumentObserver(self._gui_observer)
        except Exception:
            pass
        self._net.stop()

    # -- state ---------------------------------------------------------------
    def document(self):
        return util.doc_of(self.doc)

    def tab_object(self):
        """The active tab's object, or None for the implicit studio and no tab."""
        if not self.tab or self.tab == "*":
            return None
        return util.obj_of(self.doc, self.tab)

    def set_home(self, on):
        if self.home != bool(on):
            self.home = bool(on)
            self.refresh()

    def refresh(self):
        doc = App.ActiveDocument
        docs = user_documents()
        if doc is not None and doc not in docs:
            doc = docs[0] if docs else None
        doc_name = doc.Name if doc is not None else ""
        tab = kind = edit = ""
        tabs = []
        if doc is not None:
            tabs = tabs_of(doc)
            tab = active_tab(doc)
            for name, k, _label in tabs:
                if name == tab:
                    kind = k
                    break
            obj = util.in_edit()
            if obj is not None:
                edit = obj.Name
        if doc is None or self.home:
            name = DOCUMENTS
        elif edit and self._is_sketch(util.obj_of(doc_name, edit)):
            name = SKETCH
        elif kind in (ASSEMBLY, DRAWING, VARIABLE_STUDIO):
            name = kind
        else:
            name = PART_STUDIO
        modified = []
        for d in docs:
            try:
                modified.append((d.Name, d.Label, bool(Gui.getDocument(d.Name).Modified)))
            except Exception:
                modified.append((d.Name, d.Label, False))
        signature = (name, doc_name, tab, kind, edit, tuple(tabs), tuple(modified), self.home)
        if signature == self._signature:
            return
        old = self.name
        old_key = (self.doc, self.tab)
        self._signature = signature
        self.name, self.doc, self.tab, self.kind, self.edit = name, doc_name, tab, kind, edit
        self.stateChanged.emit()
        if old != name or old_key != (doc_name, tab):
            self.changed.emit(name)

    @staticmethod
    def _is_sketch(obj):
        try:
            return obj is not None and obj.isDerivedFrom("Sketcher::SketchObject")
        except Exception:
            return False
