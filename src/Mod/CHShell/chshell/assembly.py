# SPDX-License-Identifier: LGPL-2.1-or-later
"""An Assembly tab's list: Instances and Mates (design 1.3)."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import features, style, util

NAME = QtCore.Qt.UserRole
ROLE = QtCore.Qt.UserRole + 1  # "instance", "mate", "group", "header"
GROUND = QtCore.Qt.UserRole + 2  # the grounding joint's name


def is_instance(obj):
    if obj.isDerivedFrom("App::DocumentObjectGroup") or obj.isDerivedFrom("App::LocalCoordinateSystem") or obj.isDerivedFrom("App::DatumElement"):
        return False
    if obj.isDerivedFrom("App::GeoFeature"):
        return True
    try:
        return obj.hasExtension("App::LinkBaseExtension")
    except Exception:
        return False


def status_of(obj):
    try:
        state = obj.State
    except Exception:
        return ""
    if "Invalid" in state:
        return "error"
    if "Warning" in state:
        return "warning"
    return ""


def read(assembly):
    """(instances, rigid groups [(joint, members)], mates, {instance name: ground joint})."""
    instances, joint_group = [], None
    for obj in assembly.Group:
        if obj is None:
            continue
        if obj.TypeId == "Assembly::JointGroup":
            joint_group = joint_group or obj
        elif is_instance(obj):
            instances.append(obj)
    mates, rigid, fixed, grouped = [], [], {}, set()
    for joint in joint_group.Group if joint_group is not None else []:
        if joint is None:
            continue
        props = joint.PropertiesList
        if "ObjectToGround" in props:
            if joint.ObjectToGround is not None:
                fixed[joint.ObjectToGround.Name] = joint
            continue
        if "ObjectsToRigidGroup" in props:
            members = [m for m in joint.ObjectsToRigidGroup if m is not None]
            grouped.update(m.Name for m in members)
            rigid.append((joint, members))
            continue
        mates.append(joint)
    instances = [i for i in instances if i.Name not in grouped]
    return instances, rigid, mates, fixed


class AssemblyView(QtWidgets.QWidget):
    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self.doc_name = ""
        self.assembly_name = ""
        self._keys = None
        self._syncing = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.filter = QtWidgets.QLineEdit(self)
        self.filter.setProperty("class", "ShellFilter")
        self.filter.setPlaceholderText(util.tr("Filter by name"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        lay.addSpacing(6)
        lay.addWidget(self.filter)
        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setObjectName("assemblyList")
        self.tree.setProperty("class", "ShellList")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 26)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self.tree.itemSelectionChanged.connect(self._push_selection)
        lay.addWidget(self.tree, 1)
        self.rebuild = util.Later(self._rebuild, self, 30)

    def set_assembly(self, doc_name, assembly_name):
        if (doc_name, assembly_name) != (self.doc_name, self.assembly_name):
            self.doc_name, self.assembly_name = doc_name, assembly_name
            self._keys = None
        self.rebuild()

    def doc(self):
        return util.doc_of(self.doc_name)

    def _rebuild(self):
        if not self.isVisible():
            self._keys = None
            return
        assembly = util.obj_of(self.doc_name, self.assembly_name)
        if assembly is None or not hasattr(assembly, "Group"):
            self.tree.clear()
            self._keys = None
            return
        try:
            instances, rigid, mates, fixed = read(assembly)
        except Exception as err:
            App.Console.PrintWarning("chshell: assembly list: %s\n" % err)
            return

        def key(obj, depth):
            return (depth, obj.Name, obj.Label, status_of(obj), bool(getattr(obj, "Suppressed", False)), obj.Name in fixed)

        keys = [key(o, 1) for o in instances]
        for joint, members in rigid:
            keys.append(key(joint, 1))
            keys.extend(key(m, 2) for m in members)
        keys.append("|")
        keys.extend(key(m, 1) for m in mates)
        if keys == self._keys:
            return
        self._keys = keys
        selected = {i.data(0, NAME) for i in self.tree.selectedItems()}
        colors = style.colors()
        self._syncing = True
        try:
            self.tree.clear()

            def header(text):
                item = QtWidgets.QTreeWidgetItem(self.tree, [text])
                item.setFlags(QtCore.Qt.ItemIsEnabled)
                item.setData(0, ROLE, "header")
                font = self.tree.font()
                font.setBold(True)
                item.setFont(0, font)
                return item

            def row(parent, obj, role):
                item = QtWidgets.QTreeWidgetItem(parent, [obj.Label])
                item.setData(0, NAME, obj.Name)
                item.setData(0, ROLE, role)
                try:
                    item.setIcon(0, obj.ViewObject.Icon)
                except Exception:
                    pass
                suppressed = bool(getattr(obj, "Suppressed", False))
                font = self.tree.font()
                font.setStrikeOut(suppressed)
                item.setFont(0, font)
                status = status_of(obj)
                tip = obj.Label
                if suppressed:
                    item.setForeground(0, QtGui.QColor(colors["muted"]))
                elif status:
                    item.setForeground(0, QtGui.QColor(colors[status]))
                    try:
                        tip += "\n" + obj.getStatusString()
                    except Exception:
                        pass
                item.setToolTip(0, tip)
                ground = fixed.get(obj.Name)
                if ground is not None:
                    item.setText(1, "\U0001f4cc")
                    item.setToolTip(1, util.tr("Fixed"))
                    item.setData(0, GROUND, ground.Name)
                if obj.Name in selected:
                    item.setSelected(True)
                return item

            count = len(instances) + sum(len(m) for _j, m in rigid)
            top = header(util.tr("Instances (%d)") % count)
            for obj in instances:
                row(top, obj, "instance")
            for joint, members in rigid:
                group = row(top, joint, "group")
                for m in members:
                    row(group, m, "instance")
            mates_item = header(util.tr("Mates (%d)") % len(mates))
            for m in mates:
                row(mates_item, m, "mate")
            self.tree.expandAll()
        finally:
            self._syncing = False
        self._apply_filter()

    def _apply_filter(self, *_a):
        text = self.filter.text().strip().lower()
        it = QtWidgets.QTreeWidgetItemIterator(self.tree)
        while it.value():
            item = it.value()
            if item.data(0, ROLE) != "header":
                item.setHidden(bool(text) and text not in item.text(0).lower())
            it += 1

    def selected(self):
        doc = self.doc()
        out = []
        for item in self.tree.selectedItems():
            obj = doc.getObject(item.data(0, NAME)) if doc is not None and item.data(0, NAME) else None
            if obj is not None:
                out.append((obj, item.data(0, ROLE), item.data(0, GROUND)))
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
            for obj, _role, _g in self.selected():
                features.select_object(obj)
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
                name = item.data(0, NAME)
                if name:
                    want = name in names
                    if item.isSelected() != want:
                        item.setSelected(want)
                it += 1
        finally:
            self._syncing = False

    @util.guarded
    def _double_clicked(self, item, _column):
        if item.data(0, ROLE) in ("mate", "group"):
            obj = util.obj_of(self.doc_name, item.data(0, NAME))
            if obj is not None:
                features.edit_object(obj)

    def _select_and_run(self, objs, command):
        doc = self.doc()
        Gui.Selection.clearSelection(doc.Name)
        for o in objs:
            features.select_object(o)
        util.run_command(command)
        self._keys = None
        self.rebuild()

    @util.guarded
    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        doc = self.doc()
        if item is None or doc is None or item.data(0, ROLE) == "header":
            return
        if not item.isSelected():
            self.tree.clearSelection()
            item.setSelected(True)
        picked = self.selected()
        if not picked:
            return
        role = item.data(0, ROLE)
        names = [o.Name for o, _r, _g in picked]
        grounded = bool(item.data(0, GROUND))
        suppressed = bool(getattr(picked[0][0], "Suppressed", False))
        visible = True
        try:
            visible = bool(picked[0][0].ViewObject.isVisible())
        except Exception:
            pass
        menu = QtWidgets.QMenu(self)
        actions = {}

        def add(text, key, enabled=True):
            a = menu.addAction(text)
            a.setEnabled(enabled)
            actions[a] = key

        if role in ("mate", "group"):
            add(util.tr("Edit..."), "edit")
            add(util.tr("Rename"), "rename")
            add(util.tr("Unsuppress") if suppressed else util.tr("Suppress"), "suppress")
        else:
            add(util.tr("Rename"), "rename")
            add(util.tr("Hide") if visible else util.tr("Show"), "toggle")
            add(util.tr("Isolate"), "isolate", util.command_exists("Std_Isolate"))
            add(util.tr("Unfix") if grounded else util.tr("Fix"), "fix", util.command_exists("Assembly_ToggleGrounded"))
        add(util.tr("Zoom to selection"), "zoom")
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
        if key == "edit":
            features.edit_object(objs[0])
        elif key == "rename":
            text, ok = QtWidgets.QInputDialog.getText(self, util.tr("Rename"), util.tr("Name"), text=objs[0].Label)
            if ok and text.strip():
                util.transaction(doc, "Rename", lambda: setattr(objs[0], "Label", text.strip()))
        elif key == "suppress":

            def run():
                for o in objs:
                    if "Suppressed" in o.PropertiesList:
                        o.Suppressed = not suppressed
                doc.recompute()

            ok, message = util.transaction(doc, "Unsuppress" if suppressed else "Suppress", run)
            if not ok:
                util.status(message, 6000)
        elif key == "toggle":
            for o in objs:
                o.ViewObject.Visibility = not visible
        elif key == "isolate":
            self._select_and_run(objs, "Std_Isolate")
        elif key == "fix":
            self._select_and_run(objs, "Assembly_ToggleGrounded")
        elif key == "zoom":
            self._select_and_run(objs, "Std_ViewFitSelection")
        elif key == "props":
            util.show_properties(objs, self)
        elif key == "delete":
            self._select_and_run(objs, "Std_Delete")
        self._keys = None
        self.rebuild()
