# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Parts list of a Part Studio (design 1.11). Which parts exist and what they are called
come from `PartDesignGui.partRows`; this file is the list, the eye and the menu."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import features, util

NAME = QtCore.Qt.UserRole
PIECE = QtCore.Qt.UserRole + 1


class PartsView(QtWidgets.QWidget):
    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self.doc_name = ""
        self.studio_name = ""
        self._keys = None
        self._syncing = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.title = QtWidgets.QLabel(util.tr("Parts"), self)
        self.title.setProperty("class", "ShellHeader")
        lay.addWidget(self.title)
        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setObjectName("partList")
        self.tree.setProperty("class", "ShellList")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        # Rename starts on the view's own keys (eventFilter, util.is_rename_key)
        self.tree.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 26)
        self.tree.setIconSize(QtCore.QSize(16, 16))
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemSelectionChanged.connect(self._push_selection)
        self.tree.itemChanged.connect(self._renamed)
        self.tree.installEventFilter(self)
        lay.addWidget(self.tree, 1)
        self.rebuild = util.Later(self._rebuild, self, 30)

    def set_studio(self, doc_name, studio_name):
        if (doc_name, studio_name) != (self.doc_name, self.studio_name):
            self.doc_name, self.studio_name = doc_name, studio_name
            self._keys = None
        self.rebuild()

    def doc(self):
        return util.doc_of(self.doc_name)

    def _rebuild(self):
        if not self.isVisible():
            self._keys = None
            return
        if self.tree.state() == QtWidgets.QAbstractItemView.EditingState:
            self.rebuild()
            return
        api = features.rows_api()
        doc = self.doc()
        rows = None
        if api is not None and doc is not None:
            try:
                rows = api.partRows(doc, features.studio_arg(doc, self.studio_name))
            except Exception as err:
                App.Console.PrintWarning("chshell: partRows: %s\n" % err)
        if rows is None:
            self.tree.clear()
            self._keys = None
            self.title.setText(util.tr("Parts"))
            return
        self.title.setText(util.tr("Parts (%d)") % len(rows))
        keys = [repr(sorted((k, str(v)) for k, v in r.items())) for r in rows]
        if keys == self._keys:
            return
        self._keys = keys
        selected = {(i.data(0, NAME), i.data(0, PIECE)) for i in self.tree.selectedItems()}
        self._syncing = True
        try:
            self.tree.clear()
            shown = util.icon("TreeItemVisible")
            hidden = util.icon("TreeItemInvisible")
            for r in rows:
                item = QtWidgets.QTreeWidgetItem(self.tree)
                item.setText(0, r.get("label", r["name"]))
                item.setData(0, NAME, r["name"])
                item.setData(0, PIECE, int(r.get("piece", 0)))
                item.setToolTip(0, r.get("tip", ""))
                flags = QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
                if not r.get("piece"):
                    flags |= QtCore.Qt.ItemIsEditable
                item.setFlags(flags)
                obj = doc.getObject(r["name"])
                try:
                    item.setIcon(0, obj.ViewObject.Icon)
                except Exception:
                    pass
                status = r.get("status", "")
                if status:
                    from . import style

                    item.setForeground(0, QtGui.QColor(style.colors()["error" if status == "error" else "warning"]))
                if r.get("eye"):
                    item.setIcon(1, shown if r["eye"] == 1 else hidden)
                    item.setToolTip(1, util.tr("Show or hide"))
                if (r["name"], int(r.get("piece", 0))) in selected:
                    item.setSelected(True)
        finally:
            self._syncing = False

    def export_all(self):
        """File > Export parts: the dialog for every part of the studio shown."""
        doc = self.doc()
        api = features.rows_api()
        if doc is None or api is None:
            return
        rows = api.partRows(doc, features.studio_arg(doc, self.studio_name))
        names = [o.Name for o in self.selected_objects()] or [r["name"] for r in rows]
        export_parts(doc, names)

    def rename_current(self):
        current = self.tree.currentItem()
        if current is not None and self.tree.state() != QtWidgets.QAbstractItemView.EditingState:
            self.tree.editItem(current, 0)

    def eventFilter(self, obj, event):
        if obj is self.tree and event.type() in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress):
            editing = self.tree.state() == QtWidgets.QAbstractItemView.EditingState
            if util.is_rename_key(event) and not editing and self.tree.currentItem() is not None:
                event.accept()  # the row's F2 is the list's, not a command's window shortcut
                if event.type() == QtCore.QEvent.KeyPress:
                    self.rename_current()
                return True
        return super().eventFilter(obj, event)

    def selected_objects(self):
        doc = self.doc()
        out = []
        for item in self.tree.selectedItems():
            obj = doc.getObject(item.data(0, NAME)) if doc is not None else None
            if obj is not None and obj not in out:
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
        """Highlight the parts whose names are in `names` (a pick on a face selects its part row)."""
        if self._syncing:
            return
        self._syncing = True
        try:
            for i in range(self.tree.topLevelItemCount()):
                item = self.tree.topLevelItem(i)
                want = item.data(0, NAME) in names and not item.data(0, PIECE)
                if item.isSelected() != want:
                    item.setSelected(want)
        finally:
            self._syncing = False

    @util.guarded
    def _clicked(self, item, column):
        if column != 1:
            return
        obj = util.obj_of(self.doc_name, item.data(0, NAME))
        if obj is None:
            return
        try:
            obj.ViewObject.Visibility = not obj.ViewObject.isVisible()
        except Exception as err:
            util.status(str(err))
        self._keys = None
        self.rebuild()

    @util.guarded
    def _renamed(self, item, column):
        if self._syncing or column != 0:
            return
        doc = self.doc()
        obj = doc.getObject(item.data(0, NAME)) if doc is not None else None
        text = item.text(0).strip()
        if obj is not None and text and text != obj.Label:
            util.transaction(doc, "Rename", lambda: setattr(obj, "Label", text))
        self._keys = None
        self.rebuild()

    def _select_and_run(self, objs, command):
        doc = self.doc()
        Gui.Selection.clearSelection(doc.Name)
        for o in objs:
            Gui.Selection.addSelection(doc.Name, o.Name)
        util.run_command(command)
        self._keys = None
        self.rebuild()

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
        first = doc.getObject(item.data(0, NAME))
        if first is None:
            return
        label = item.text(0)
        visible = False
        try:
            visible = bool(first.ViewObject.isVisible())
        except Exception:
            pass
        menu = QtWidgets.QMenu(self)
        actions = {}

        def add(text, key, enabled=True):
            a = menu.addAction(text)
            a.setEnabled(enabled)
            actions[a] = key

        add(util.tr("Rename"), "rename", not item.data(0, PIECE))
        add(util.tr("Assign material..."), "material", util.command_exists("Std_SetMaterial"))
        add(util.tr("Edit appearance..."), "appearance", util.command_exists("Std_SetAppearance"))
        menu.addSeparator()
        add(util.tr("Hide") if visible else util.tr("Show"), "toggle")
        add(util.tr("Hide other parts"), "hide_others")
        add(util.tr("Hide all parts"), "hide_all")
        add(util.tr("Show all parts"), "show_all")
        add(util.tr("Isolate"), "isolate", util.command_exists("Std_Isolate"))
        add(util.tr("Make transparent"), "transparent", util.command_exists("Std_ToggleTransparency"))
        add(util.tr("Zoom to selection"), "zoom")
        menu.addSeparator()
        add(util.tr("Create drawing of %s...") % label, "drawing", util.command_exists("TechDraw_CreateDrawing"))
        add(util.tr("Export..."), "export")
        add(util.tr("Properties..."), "props")
        menu.addSeparator()
        add(util.tr("Delete part"), "delete")
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()
        key = actions.get(chosen)
        objs = [doc.getObject(n) for n in names]
        objs = [o for o in objs if o is not None]
        if key is None or not objs:
            return
        if key == "rename":
            self.rename_current()
        elif key == "props":
            util.show_properties(objs, self)
        elif key == "material":
            self._select_and_run(objs, "Std_SetMaterial")
        elif key == "appearance":
            self._select_and_run(objs, "Std_SetAppearance")
        elif key == "toggle":
            for o in objs:
                o.ViewObject.Visibility = not visible
        elif key in ("hide_others", "hide_all", "show_all"):
            api = features.rows_api()
            rows = api.partRows(doc, features.studio_arg(doc, self.studio_name)) if api is not None else []
            for r in rows:
                o = doc.getObject(r["name"])
                if o is None:
                    continue
                if key == "show_all":
                    o.ViewObject.Visibility = True
                elif key == "hide_all" or o.Name not in names:
                    o.ViewObject.Visibility = False
        elif key == "isolate":
            self._select_and_run(objs, "Std_Isolate")
        elif key == "transparent":
            self._select_and_run(objs, "Std_ToggleTransparency")
        elif key == "zoom":
            self._select_and_run(objs, "Std_ViewFitSelection")
        elif key == "drawing":
            self._select_and_run(objs[:1], "TechDraw_CreateDrawing")
        elif key == "export":
            export_parts(doc, names)
        elif key == "delete":
            self._select_and_run(objs, "Std_Delete")
        self._keys = None
        self.rebuild()


def export_parts(doc, names):
    try:
        from PartDesign import ExportPartsGui

        ExportPartsGui.showDialog(doc.Name, list(names))
    except Exception as err:
        util.status(str(err), 6000)
