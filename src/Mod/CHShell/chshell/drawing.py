# SPDX-License-Identifier: LGPL-2.1-or-later
"""A Drawing tab's list, "Sheets and views", and the picker for what a new view shows
(design 1.3). TechDraw's own New View reads the tree's selection; here the source is
picked from the document's parts and assemblies."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import context as C
from . import features, util

NAME = QtCore.Qt.UserRole


def sources(doc):
    """[(label, object, group title)]: the parts of every Part Studio, then the assemblies."""
    api = features.rows_api()
    out = []
    for name, kind, label in C.tabs_of(doc):
        if kind == C.PART_STUDIO and api is not None:
            studio = doc.getObject(name) if name != "*" else None
            try:
                rows = api.partRows(doc, studio)
            except Exception:
                rows = []
            seen = set()
            for r in rows:
                if r["name"] in seen:
                    continue
                seen.add(r["name"])
                obj = doc.getObject(r["name"])
                if obj is not None:
                    out.append((r.get("label", obj.Label), obj, label))
        elif kind == C.ASSEMBLY:
            obj = doc.getObject(name)
            if obj is not None:
                out.append((label, obj, util.tr("Assemblies")))
    return out


def insert_view(shell, anchor=None):
    """Ask what the view shows, then run TechDraw's view command on it."""
    ctx = shell.ctx
    doc = ctx.document()
    if doc is None or ctx.name != C.DRAWING:
        util.status(util.tr("Open a Drawing tab first"))
        return
    found = sources(doc)
    if not found:
        util.status(util.tr("This document has no part or assembly to draw yet"), 6000)
        return
    menu = QtWidgets.QMenu(util.main_window())
    menu.setObjectName("ShellInsertViewMenu")
    title = None
    for label, obj, group in found:
        if group != title:
            title = group
            if menu.actions():
                menu.addSeparator()
            head = menu.addAction(group)  # a caption: the style draws no text for a section
            head.setEnabled(False)
        act = menu.addAction(label)
        try:
            act.setIcon(obj.ViewObject.Icon)
        except Exception:
            pass
        act.setData(obj.Name)
    pos = QtGui.QCursor.pos()
    if anchor is not None and util.alive(anchor):
        pos = anchor.mapToGlobal(QtCore.QPoint(0, anchor.height()))
    chosen = menu.exec(pos)
    menu.deleteLater()
    name = chosen.data() if chosen is not None else None
    if name:
        insert_view_of(shell, name)


def insert_view_of(shell, name):
    doc = shell.ctx.document()
    obj = doc.getObject(name) if doc is not None else None
    if obj is None:
        return
    Gui.Selection.clearSelection(doc.Name)
    Gui.Selection.addSelection(doc.Name, obj.Name)
    page = shell.ctx.tab_object()
    if page is not None:
        Gui.Selection.addSelection(doc.Name, page.Name)
    if not util.run_command("TechDraw_View"):
        util.status(util.tr("The view could not be inserted"), 6000)


class _InsertViewCommand:
    def __init__(self, shell):
        self.shell = shell

    def GetResources(self):
        return {
            "Pixmap": "actions/TechDraw_View",
            "MenuText": "Insert view",
            "ToolTip": "Inserts a view of a part or an assembly of this document",
        }

    def IsActive(self):
        return self.shell.ctx.name == C.DRAWING and not Gui.Control.activeDialog()

    def Activated(self):
        insert_view(self.shell)


def register_commands(shell):
    try:
        Gui.addCommand("CHShell_InsertDrawingView", _InsertViewCommand(shell))
    except Exception as err:
        App.Console.PrintWarning("chshell: %s\n" % err)


class DrawingView(QtWidgets.QWidget):
    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self.doc_name = ""
        self.page_name = ""
        self._keys = None
        self._syncing = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 6, 0)
        self.title = QtWidgets.QLabel(util.tr("Sheets and views"), self)
        self.title.setProperty("class", "ShellHeader")
        head.addWidget(self.title, 1)
        self.add = QtWidgets.QToolButton(self)
        self.add.setProperty("class", "ShellFlat")
        self.add.setText(util.tr("Insert view"))
        self.add.setToolTip(util.tr("Insert a view of a part or an assembly"))
        self.add.clicked.connect(util.guarded(lambda _c=False: insert_view(self.shell, self.add)))
        head.addWidget(self.add)
        lay.addLayout(head)
        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setObjectName("drawingList")
        self.tree.setProperty("class", "ShellList")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemSelectionChanged.connect(self._push_selection)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        lay.addWidget(self.tree, 1)
        self.rebuild = util.Later(self._rebuild, self, 30)

    def set_page(self, doc_name, page_name):
        if (doc_name, page_name) != (self.doc_name, self.page_name):
            self.doc_name, self.page_name = doc_name, page_name
            self._keys = None
        self.rebuild()

    def doc(self):
        return util.doc_of(self.doc_name)

    @staticmethod
    def _children(view):
        """Views a view holds: a projection group's members."""
        try:
            if view.isDerivedFrom("TechDraw::DrawViewCollection"):
                return [v for v in view.Views if v is not None]
        except Exception:
            pass
        return []

    def _rebuild(self):
        if not self.isVisible():
            self._keys = None
            return
        page = util.obj_of(self.doc_name, self.page_name)
        if page is None or not hasattr(page, "Views"):
            self.tree.clear()
            self._keys = None
            return
        views = [v for v in page.Views if v is not None]
        nested = set()
        for v in views:
            nested.update(c.Name for c in self._children(v))
        keys = [(page.Name, page.Label)]
        for v in views:
            keys.append((v.Name, v.Label, features_status(v)))
            keys.extend((c.Name, c.Label, features_status(c)) for c in self._children(v))
        if keys == self._keys:
            return
        self._keys = keys
        selected = {i.data(0, NAME) for i in self.tree.selectedItems()}
        self._syncing = True
        try:
            self.tree.clear()

            def row(parent, obj, bold=False):
                item = QtWidgets.QTreeWidgetItem(parent, [obj.Label])
                item.setData(0, NAME, obj.Name)
                try:
                    item.setIcon(0, obj.ViewObject.Icon)
                except Exception:
                    pass
                if bold:
                    font = self.tree.font()
                    font.setBold(True)
                    item.setFont(0, font)
                if features_status(obj) == "error":
                    from . import style

                    item.setForeground(0, QtGui.QColor(style.colors()["error"]))
                    try:
                        item.setToolTip(0, obj.getStatusString())
                    except Exception:
                        pass
                if obj.Name in selected:
                    item.setSelected(True)
                return item

            top = row(self.tree, page, True)
            for v in views:
                if v.Name in nested:
                    continue
                item = row(top, v)
                for c in self._children(v):
                    row(item, c)
            self.tree.expandAll()
        finally:
            self._syncing = False
        self.title.setText(util.tr("Sheets and views (%d)") % len(views))

    def selected_objects(self):
        doc = self.doc()
        out = []
        for item in self.tree.selectedItems():
            obj = doc.getObject(item.data(0, NAME)) if doc is not None else None
            if obj is not None:
                out.append(obj)
        return out

    @util.guarded
    def _push_selection(self):
        if self._syncing:
            return
        doc = self.doc()
        if doc is None:
            return
        self._syncing = True
        try:
            Gui.Selection.clearSelection(doc.Name)
            for obj in self.selected_objects():
                Gui.Selection.addSelection(doc.Name, obj.Name)
        finally:
            self._syncing = False

    def sync_selection(self, names):
        if self._syncing:
            return
        self._syncing = True
        try:
            it = QtWidgets.QTreeWidgetItemIterator(self.tree)
            while it.value():
                item = it.value()
                want = item.data(0, NAME) in names
                if item.isSelected() != want:
                    item.setSelected(want)
                it += 1
        finally:
            self._syncing = False

    @util.guarded
    def _double_clicked(self, item, _column):
        obj = util.obj_of(self.doc_name, item.data(0, NAME))
        if obj is not None and obj.Name != self.page_name:
            features.edit_object(obj)

    @util.guarded
    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        doc = self.doc()
        if item is None or doc is None:
            return
        if not item.isSelected():
            self.tree.clearSelection()
            item.setSelected(True)
        names = [o.Name for o in self.selected_objects()]
        is_page = item.data(0, NAME) == self.page_name
        menu = QtWidgets.QMenu(self)
        actions = {}

        def add(text, key, enabled=True):
            a = menu.addAction(text)
            a.setEnabled(enabled)
            actions[a] = key

        if is_page:
            add(util.tr("Insert view..."), "insert")
            add(util.tr("Rename"), "rename")
            add(util.tr("Export PDF..."), "pdf", util.command_exists("TechDraw_ExportPagePDF"))
            add(util.tr("Properties..."), "props")
        else:
            add(util.tr("Edit..."), "edit")
            add(util.tr("Rename"), "rename")
            add(util.tr("Properties..."), "props")
            menu.addSeparator()
            add(util.tr("Delete"), "delete")
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()
        key = actions.get(chosen)
        objs = [doc.getObject(n) for n in names]
        objs = [o for o in objs if o is not None]
        if key is None or not objs:
            return
        if key == "insert":
            insert_view(self.shell)
        elif key == "edit":
            features.edit_object(objs[0])
        elif key == "rename":
            text, ok = QtWidgets.QInputDialog.getText(self, util.tr("Rename"), util.tr("Name"), text=objs[0].Label)
            if ok and text.strip():
                util.transaction(doc, "Rename", lambda: setattr(objs[0], "Label", text.strip()))
        elif key == "pdf":
            util.run_command("TechDraw_ExportPagePDF")
        elif key == "props":
            util.show_properties(objs, self)
        elif key == "delete":
            Gui.Selection.clearSelection(doc.Name)
            for o in objs:
                Gui.Selection.addSelection(doc.Name, o.Name)
            util.run_command("Std_Delete")
        self._keys = None
        self.rebuild()


def features_status(obj):
    try:
        state = obj.State
    except Exception:
        return ""
    return "error" if "Invalid" in state else ""
