# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Features list of a Part Studio (design 1.4): default geometry, the features in history
order, the roll-back bar.

What has a row, where the bar is and what a row's status says come from the C++ rules
(`PartDesignGui.featureRows`), the ones the engine's tests know. Rolling, reordering,
suppressing and deleting are `PartDesignGui` calls, each one undo step. This file is the
drawing, the mouse, the menu and the selection."""

import json
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import configurations, style, util

NAME = QtCore.Qt.UserRole  # object name; "" for the bar and the group header
KIND = QtCore.Qt.UserRole + 1  # "default", "feature", "bar", "group"
EYE = QtCore.Qt.UserRole + 2  # 0 none, 1 shown, 2 hidden
HELD = QtCore.Qt.UserRole + 3
STATUS = QtCore.Qt.UserRole + 4  # "", "error", "warning"
SUPPRESSED = QtCore.Qt.UserRole + 5
EDITED = QtCore.Qt.UserRole + 6
MARK = QtCore.Qt.UserRole + 7  # "parent"/"child" while dependencies are shown, "creator"
MARK_COLORS = {"parent": "#ffe9a8", "child": "#cdebd0", "creator": "#bcd7ff"}
FOLDER = QtCore.Qt.UserRole + 8  # 1-based folder number of a folder row and of its members
CLOSED = QtCore.Qt.UserRole + 9  # the row's folder is closed
INDENT = 14

BAR_HEIGHT = 9
ROW_HEIGHT = 24
EYE_WIDTH = 24


# the row fields `_refill` writes alone; any other change makes the row anew
_LIGHT = {"held", "edit", "eye", "tip"}


def _bar_at(keys, entries):
    """Where the bar's row is, if there is one bar and the entries are known."""
    if entries is None or len(entries) != len(keys):
        return None
    at = [i for i, e in enumerate(entries) if e["kind"] == "bar"]
    return at[0] if len(at) == 1 else None


def rows_api():
    try:
        import PartDesignGui

        return PartDesignGui
    except Exception:
        return None


def studio_arg(doc, studio_name):
    return doc.getObject(studio_name) if studio_name else None


class Delegate(QtWidgets.QStyledItemDelegate):
    def sizeHint(self, option, index):
        kind = index.data(KIND)
        size = super().sizeHint(option, index)
        size.setHeight(BAR_HEIGHT if kind == "bar" else ROW_HEIGHT)
        return size

    def paint(self, painter, option, index):
        kind = index.data(KIND)
        colors = style.colors()
        view = option.widget
        if kind == "bar":
            painter.save()
            rect = option.rect.adjusted(2, 2, -2, -2)
            selected = bool(option.state & QtWidgets.QStyle.State_Selected) or getattr(view, "bar_active", False)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(colors["accent"] if selected else colors["bar"]))
            painter.drawRoundedRect(rect, 2, 2)
            painter.restore()
            return
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        held = bool(index.data(HELD))
        status = index.data(STATUS) or ""
        font = QtGui.QFont(opt.font)
        if kind == "group":
            font.setBold(False)
        font.setItalic(held)
        font.setStrikeOut(bool(index.data(SUPPRESSED)))
        font.setBold(bool(index.data(EDITED)))
        opt.font = font
        color = None
        # below the bar nothing is evaluated: grey, an error's red too; suppressed rows grey
        if held or index.data(SUPPRESSED) or kind == "group":
            color = QtGui.QColor(colors["muted"])
            status = ""
        elif status == "error":
            color = QtGui.QColor(colors["error"])
        elif status == "warning":
            color = QtGui.QColor(colors["warning"])
        if color is not None:
            opt.palette.setColor(QtGui.QPalette.Text, color)
            opt.palette.setColor(QtGui.QPalette.HighlightedText, color)
        opt.palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor(colors["select"]))
        if color is None:
            opt.palette.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(colors["text"]))
        mark = index.data(MARK)
        if mark:
            painter.fillRect(option.rect, QtGui.QColor(MARK_COLORS.get(mark, "#cdebd0")))
        if index.data(EDITED):
            painter.fillRect(option.rect, QtGui.QColor(colors["accent_soft"]))
        if held:
            opt.icon = QtGui.QIcon(opt.icon.pixmap(16, 16, QtGui.QIcon.Disabled))
        eye = index.data(EYE) or 0
        indent = INDENT if kind == "feature" and index.data(FOLDER) else 0
        if eye or indent:
            opt.rect = option.rect.adjusted(indent, 0, -EYE_WIDTH if eye else 0, 0)
        widget_style = view.style() if view else QtWidgets.QApplication.style()
        widget_style.drawControl(QtWidgets.QStyle.CE_ItemViewItem, opt, painter, view)
        hovered = bool(option.state & QtWidgets.QStyle.State_MouseOver)
        if eye and (eye == 2 or hovered):
            # hidden rows keep their crossed eye; shown ones show it on hover, as Onshape
            painter.save()
            rect = QtCore.QRect(option.rect.right() - EYE_WIDTH, option.rect.top(), EYE_WIDTH, option.rect.height())
            pix = _eye_pixmap(eye == 1)
            painter.setOpacity(1.0 if eye == 1 else 0.6)
            painter.drawPixmap(rect.center() - QtCore.QPoint(8, 8), pix)
            painter.restore()
        if status and kind != "group":
            painter.save()
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(colors["error"] if status == "error" else colors["warning"]))
            painter.drawEllipse(QtCore.QPoint(option.rect.left() + 5, option.rect.center().y()), 3, 3)
            painter.restore()


_eye_cache = {}


def _eye_pixmap(shown):
    key = (shown, style.is_dark())
    if key not in _eye_cache:
        name = "TreeItemVisible" if shown else "TreeItemInvisible"
        ic = util.icon(name)
        _eye_cache[key] = ic.pixmap(16, 16)
    return _eye_cache[key]


class FeatureList(QtWidgets.QListWidget):
    """The list widget: rows, the bar, and drags done by hand (no QDrag)."""

    barDropped = QtCore.Signal(int)  # the row the bar was dropped before
    rowsDropped = QtCore.Signal(int)  # the row the selection was dropped before
    eyeClicked = QtCore.Signal(str)
    groupClicked = QtCore.Signal()
    folderClicked = QtCore.Signal(int)
    barStepped = QtCore.Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("featureList")
        self.setProperty("class", "ShellList")
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        # Rename starts on the view's own keys (FeaturesView.eventFilter, util.is_rename_key)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setMouseTracking(True)
        self.setUniformItemSizes(False)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setItemDelegate(Delegate(self))
        self.setIconSize(QtCore.QSize(16, 16))
        self.viewport().setAttribute(QtCore.Qt.WA_Hover, True)
        self._press = None
        self._drag = None  # None, "bar", "rows"
        self._drop = -1
        self.bar_active = False

    # -- helpers ---------------------------------------------------------------------
    def kind(self, row):
        item = self.item(row)
        return item.data(KIND) if item else None

    def bar_row(self):
        for i in range(self.count()):
            if self.kind(i) == "bar":
                return i
        return -1

    def _drop_row(self, pos):
        """The row a drop at pos goes before (count = after the last)."""
        item = self.itemAt(pos)
        if item is None:
            return self.count() if pos.y() > 0 else 0
        row = self.row(item)
        rect = self.visualItemRect(item)
        if pos.y() <= rect.center().y():
            return row
        row += 1
        # below a closed folder means below its hidden members
        while row < self.count() and self.item(row).isHidden():
            row += 1
        return row

    def _first_feature_row(self):
        for i in range(self.count()):
            if self.kind(i) in ("feature", "bar"):
                return i
        return self.count()

    # -- mouse -------------------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            item = self.itemAt(event.position().toPoint())
            self._press = event.position().toPoint()
            self._drag = None
            if item is not None:
                kind = item.data(KIND)
                rect = self.visualItemRect(item)
                if kind == "group":
                    self.groupClicked.emit()
                    return
                if kind == "folder":
                    self.folderClicked.emit(int(item.data(FOLDER) or 0))
                    return
                if kind == "bar":
                    self._drag = "bar-armed"
                    self.bar_active = True
                    self.clearSelection()
                    self.setFocus()
                    self.viewport().update()
                    return
                if item.data(EYE) and event.position().toPoint().x() >= rect.right() - EYE_WIDTH:
                    self.eyeClicked.emit(item.data(NAME))
                    return
                self.bar_active = False
                if kind == "feature":
                    self._drag = "rows-armed"
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._drag in ("bar-armed", "rows-armed") and self._press is not None:
            if (pos - self._press).manhattanLength() >= QtWidgets.QApplication.startDragDistance():
                self._drag = "bar" if self._drag == "bar-armed" else "rows"
                self.setCursor(QtCore.Qt.ClosedHandCursor)
        if self._drag in ("bar", "rows"):
            row = max(self._first_feature_row(), self._drop_row(pos))
            if row != self._drop:
                self._drop = row
                self.viewport().update()
            # scroll at the edges
            if pos.y() < 12:
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 1)
            elif pos.y() > self.viewport().height() - 12:
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 1)
            return
        if self._drag == "rows-armed":
            return  # no rubber-band reselection while a drag may start
        super().mouseMoveEvent(event)
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        drag, drop = self._drag, self._drop
        self._drag = None
        self._drop = -1
        self._press = None
        self.unsetCursor()
        self.viewport().update()
        if drag == "bar" and drop >= 0:
            self.barDropped.emit(drop)
            return
        if drag == "rows" and drop >= 0:
            self.rowsDropped.emit(drop)
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.viewport().update()

    def keyPressEvent(self, event):
        if self.bar_active and event.key() in (QtCore.Qt.Key_Up, QtCore.Qt.Key_Down):
            self.barStepped.emit(-1 if event.key() == QtCore.Qt.Key_Up else 1)
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drag in ("bar", "rows") and self._drop >= 0:
            painter = QtGui.QPainter(self.viewport())
            if self._drop < self.count():
                y = self.visualItemRect(self.item(self._drop)).top()
            elif self.count():
                y = self.visualItemRect(self.item(self.count() - 1)).bottom() + 1
            else:
                y = 0
            pen = QtGui.QPen(QtGui.QColor(style.colors()["accent"]))
            pen.setWidth(3 if self._drag == "bar" else 2)
            painter.setPen(pen)
            painter.drawLine(2, y, self.viewport().width() - 2, y)
            painter.end()


class FeaturesView(QtWidgets.QWidget):
    """Header, filter and the list, for one studio of one document."""

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self.ctx = shell.ctx
        self.doc_name = ""
        self.studio_name = ""
        self._keys = None
        self._written = None  # (the keys, the entries the rows were last written from)
        self._syncing = False
        self._covers = {}
        self._marks = {}
        self._marking = False
        self._creator = {}  # rows of the feature a double click in the view went to, and its sketch
        self._creator_selection = None
        self._filtering = False
        self._folder_cache = None
        # the row the bar was last moved after ("" the top; None: derive it). A studio without
        # a list can show the bar at more than one row among sketches and datums
        self._bar_hint = None
        shell.ctx.created.connect(self._object_created)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 6, 0)
        self.title = QtWidgets.QLabel(util.tr("Features"), self)
        self.title.setProperty("class", "ShellHeader")
        head.addWidget(self.title, 1)
        self.errors = QtWidgets.QToolButton(self)
        self.errors.setProperty("class", "ShellFlat")
        self.errors.setCheckable(True)
        self.errors.setText("!")
        self.errors.setStyleSheet("color: %s; font-weight: 700;" % style.colors()["error"])
        self.errors.setVisible(False)
        self.errors.toggled.connect(lambda _on: self.apply_filter())
        head.addWidget(self.errors)
        # the rows with a warning, beside those in error (ops#1455)
        self.warnings = QtWidgets.QToolButton(self)
        self.warnings.setProperty("class", "ShellFlat")
        self.warnings.setCheckable(True)
        self.warnings.setText("!")
        self.warnings.setStyleSheet("color: %s; font-weight: 700;" % style.colors()["warning"])
        self.warnings.setVisible(False)
        self.warnings.toggled.connect(lambda _on: self.apply_filter())
        head.addWidget(self.warnings)
        lay.addLayout(head)
        # Onshape's bar above the Feature list: the active configuration, one control per input
        self.config_bar = configurations.ConfigBar(self)
        lay.addWidget(self.config_bar)
        self.filter = QtWidgets.QLineEdit(self)
        self.filter.setProperty("class", "ShellFilter")
        self.filter.setPlaceholderText(util.tr("Filter by name or type"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(util.guarded(lambda _t: self._filter_changed()))
        lay.addWidget(self.filter)
        self.list = FeatureList(self)
        lay.addWidget(self.list, 1)
        self.list.barDropped.connect(self._bar_dropped)
        self.list.rowsDropped.connect(self._rows_dropped)
        self.list.barStepped.connect(self._bar_stepped)
        self.list.eyeClicked.connect(self._eye)
        self.list.groupClicked.connect(self._toggle_group)
        self.list.folderClicked.connect(self._toggle_folder)
        self.list.itemDoubleClicked.connect(self._double_clicked)
        self.list.itemSelectionChanged.connect(self._push_selection)
        self.list.itemChanged.connect(self._renamed)
        self.list.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.installEventFilter(self)
        self.rebuild = util.Later(self._rebuild, self, 30)

    # -- what is shown -------------------------------------------------------------------
    def set_studio(self, doc_name, studio_name):
        if (doc_name, studio_name) != (self.doc_name, self.studio_name):
            self.doc_name, self.studio_name = doc_name, studio_name
            self._keys = None
            self._marks = {}
            if self._creator:
                self._creator = {}
                api = rows_api()
                if api is not None and hasattr(api, "clearCreator"):
                    api.clearCreator()
            self._folder_cache = None
            self._bar_hint = None
        self.rebuild()

    def _object_created(self, doc_name):
        # a new member goes in at the bar: the bar follows it, not the row it was dragged after
        if doc_name == self.doc_name:
            self._bar_hint = None

    def doc(self):
        return util.doc_of(self.doc_name)

    def studio(self):
        doc = self.doc()
        return studio_arg(doc, self.studio_name) if doc is not None else None

    def _folded(self):
        return util.prefs("FeatureList").GetBool("DefaultGeometryFolded", False)

    # -- folders: a way to look at the list, kept in the user's settings, never in the file ----
    def _folder_key(self):
        doc = self.doc()
        if doc is None:
            return ""
        uid = ""
        try:
            uid = str(doc.Uid)
        except Exception:
            uid = ""
        return "%s.%s" % (uid or doc.Name, self.studio_name or "_")

    def _folders(self):
        """[{"name", "members": [object names], "closed"}] of this studio."""
        if self._folder_cache is None:
            got = []
            key = self._folder_key()
            if key:
                try:
                    got = json.loads(util.prefs("FeatureFolders").GetString(key, "") or "[]")
                except Exception:
                    got = []
            self._folder_cache = [
                {"name": str(f.get("name", "")), "members": [str(m) for m in f.get("members", [])], "closed": bool(f.get("closed"))}
                for f in got
                if isinstance(f, dict)
            ]
        return self._folder_cache

    def _save_folders(self, folders):
        folders = [f for f in folders if f["members"]]
        self._folder_cache = folders
        key = self._folder_key()
        if key:
            p = util.prefs("FeatureFolders")
            if folders:
                p.SetString(key, json.dumps(folders))
            else:
                p.RemString(key)
        self._keys = None
        self.rebuild()

    @util.guarded
    def _toggle_folder(self, number):
        folders = self._folders()
        if 0 < number <= len(folders):
            folders[number - 1]["closed"] = not folders[number - 1]["closed"]
            if folders[number - 1]["closed"]:
                # rows that go out of sight are no longer picked
                members = set(folders[number - 1].get("members") or [])
                for i in range(self.list.count()):
                    item = self.list.item(i)
                    if item.isSelected() and item.data(NAME) in members:
                        item.setSelected(False)
            self._save_folders(folders)

    def add_to_folder(self, names):
        """Put the named rows into a new folder (asked for by name)."""
        names = [n for n in names if n]
        if not names:
            return
        folders = self._folders()
        text, ok = QtWidgets.QInputDialog.getText(
            self, util.tr("Folder"), util.tr("Folder name"), text=util.tr("Folder %d") % (len(folders) + 1)
        )
        text = text.strip()
        if not ok or not text:
            return
        for f in folders:
            f["members"] = [m for m in f["members"] if m not in names]
        folders.append({"name": text, "members": names, "closed": False})
        self._save_folders(folders)

    def remove_from_folder(self, names):
        folders = self._folders()
        for f in folders:
            f["members"] = [m for m in f["members"] if m not in names]
        self._save_folders(folders)

    def _rebuild(self):
        if not self.isVisible():
            self._keys = None
            if self.doc() is None:
                # its document closed: nothing of it shows again with the next one (its rows,
                # the error icon with its count) until that one's list is built
                self.list.clear()
                for button in (self.errors, self.warnings):
                    button.setChecked(False)
                    button.setVisible(False)
            return
        if self.list._drag in ("bar", "rows") or self.list.state() == QtWidgets.QAbstractItemView.EditingState:
            self.rebuild()
            return
        api = rows_api()
        doc = self.doc()
        data = None
        if api is not None and doc is not None:
            try:
                if self._bar_hint is None:
                    data = api.featureRows(doc, self.studio())
                else:
                    data = api.featureRows(doc, self.studio(), True, self._bar_hint)
            except Exception as err:
                App.Console.PrintWarning("chshell: featureRows: %s\n" % err)
        self.config_bar.set_studio(self.doc_name, self.studio_name)
        if data is None:
            self.list.clear()
            self._keys = None
            self.title.setText(util.tr("Features"))
            return
        folded = self._folded()
        rows = data.get("rows", [])
        bar = int(data.get("bar", len(rows)))
        defaults = data.get("defaults", [])
        entries = []
        if defaults:
            entries.append({"kind": "group", "name": "", "label": util.tr("Default geometry"), "folded": folded})
            # folded rows are not made, unless a filter looks for them
            if not folded or self.filter.text().strip():
                for d in defaults:
                    e = dict(d)
                    e["kind"] = "default"
                    entries.append(e)
        folders = self._folders()
        row_names = {r["name"] for r in rows}
        folder_of = {}
        for number, f in enumerate(folders, 1):
            for m in f["members"]:
                if m in row_names and m not in folder_of:
                    folder_of[m] = number
        started = set()
        for i, r in enumerate(rows):
            if i == bar:
                entries.append({"kind": "bar", "name": ""})
            number = folder_of.get(r["name"], 0)
            closed = bool(number and folders[number - 1]["closed"])
            if number and number not in started:
                started.add(number)
                members = [x for j, x in enumerate(rows) if folder_of.get(x["name"]) == number]
                inside = {x.get("status") for x in members if not x.get("held") and not x.get("suppressed")}
                entries.append(
                    {
                        "kind": "folder",
                        "name": "",
                        "folder": number,
                        "closed": closed,
                        "label": "%s (%d)" % (folders[number - 1]["name"], len(members)),
                        # what a closed folder keeps from sight (ops#1455)
                        "status": next((s for s in ("error", "warning") if closed and s in inside), ""),
                    }
                )
            e = dict(r)
            e["kind"] = "feature"
            e["folder"] = number
            e["closed"] = closed
            entries.append(e)
        if rows and bar >= len(rows):
            entries.append({"kind": "bar", "name": ""})
        keys = [repr(sorted((k, str(v)) for k, v in e.items() if k != "covers")) + str(self._mark_of(e.get("name"))) for e in entries]
        self.title.setText(util.tr("Features (%d)") % len(rows))
        errors = sum(1 for i, r in enumerate(rows) if i < bar and r.get("status") == "error")
        self.errors.setVisible(errors > 0)
        self.errors.setToolTip(util.tr("%d feature(s) in error: click to show only them") % errors)
        if errors == 0 and self.errors.isChecked():
            self.errors.setChecked(False)
        warned = sum(
            1 for i, r in enumerate(rows) if i < bar and r.get("status") == "warning" and not r.get("suppressed")
        )
        self.warnings.setVisible(warned > 0)
        self.warnings.setToolTip(util.tr("%d feature(s) with a warning: click to show only them") % warned)
        if warned == 0 and self.warnings.isChecked():
            self.warnings.setChecked(False)
        self._covers = {}
        for r in rows:
            for covered in r.get("covers", []):
                self._covers[covered] = r["name"]
            self._covers[r["name"]] = r["name"]
        for d in defaults:
            self._covers[d["name"]] = d["name"]
        if keys == self._keys:
            return
        old_keys = self._keys
        same_count = old_keys is not None and len(entries) == self.list.count() == len(old_keys)
        # the entries the rows were last written from, while they still stand for `_keys`
        old_entries = self._written[1] if self._written is not None and self._written[0] is old_keys else None
        self._keys = keys
        self._written = (keys, entries)
        self._syncing = True
        try:
            if not same_count:
                selected = set(self.selected_names())
                scroll = self.list.verticalScrollBar().value()
                self.list.clear()
                for e in entries:
                    item = QtWidgets.QListWidgetItem(self.list)
                    self._fill(item, e, doc)
                    if e.get("name") and e["name"] in selected:
                        item.setSelected(True)
                self.list.verticalScrollBar().setValue(scroll)
            else:
                # as many rows as before: only those that changed are written (a dialog's open
                # and close move the bar and change a row or two; making all sixty anew cost
                # as much as the dialog's own form). A row of another kind or name is a new item.
                selected = set(self.selected_names())
                old_keys = list(old_keys)
                old_entries = list(old_entries) if old_entries is not None and len(old_entries) == len(entries) else None
                # the bar moved (a dialog's open and close): its own item moves first, so the rows
                # between keep theirs and are only re-marked as held or not
                was, now = _bar_at(old_keys, old_entries), _bar_at(keys, entries)
                if was is not None and now is not None and was != now and self.list.item(was).data(KIND) == "bar":
                    self.list.insertItem(now, self.list.takeItem(was))
                    old_keys.insert(now, old_keys.pop(was))
                    old_entries.insert(now, old_entries.pop(was))
                for i, e in enumerate(entries):
                    if old_keys[i] == keys[i]:
                        continue
                    item = self.list.item(i)
                    if item.data(KIND) == e["kind"] and item.data(NAME) == e.get("name", ""):
                        old = old_entries[i] if old_entries is not None else None
                        if old is None or not self._refill(item, old, e):
                            self._fill(item, e, doc)
                        continue
                    self.list.takeItem(i)
                    item = QtWidgets.QListWidgetItem()
                    self._fill(item, e, doc)
                    self.list.insertItem(i, item)
                    if e.get("name") and e["name"] in selected:
                        item.setSelected(True)
        finally:
            self._syncing = False
        self.apply_filter()
        self.sync_selection()

    def _refill(self, item, old, e):
        """Write only what changed of a row that changed only in the roles drawn from the
        item's data (held, being edited, the eye, the tooltip). False: the row needs `_fill`."""
        if e["kind"] not in ("feature", "default") or old.get("kind") != e["kind"]:
            return False
        changed = {k for k in set(old) | set(e) if k != "covers" and old.get(k) != e.get(k)}
        if not changed <= _LIGHT:
            return False
        if "held" in changed:
            item.setData(HELD, bool(e.get("held", False)))
        if "edit" in changed:
            item.setData(EDITED, bool(e.get("edit", False)))
        if "eye" in changed:
            item.setData(EYE, int(e.get("eye", 0)))
        if "tip" in changed:
            item.setToolTip(e.get("tip", ""))
        mark = self._mark_of(e.get("name"))
        if item.data(MARK) != mark:
            item.setData(MARK, mark)
        return True

    def _fill(self, item, e, doc):
        kind = e["kind"]
        item.setData(KIND, kind)
        item.setData(NAME, e.get("name", ""))
        if kind == "bar":
            item.setFlags(QtCore.Qt.ItemIsEnabled)
            item.setToolTip(util.tr("Roll-back bar: drag it, or use the arrow keys"))
            item.setSizeHint(QtCore.QSize(10, BAR_HEIGHT))
            return
        item.setSizeHint(QtCore.QSize(10, ROW_HEIGHT))
        if kind == "group":
            item.setText(("▸ " if e.get("folded") else "▾ ") + e["label"])
            item.setFlags(QtCore.Qt.ItemIsEnabled)
            return
        if kind == "folder":
            item.setText(("▸ " if e.get("closed") else "▾ ") + e["label"])
            item.setFlags(QtCore.Qt.ItemIsEnabled)
            item.setData(FOLDER, int(e["folder"]))
            item.setData(CLOSED, bool(e.get("closed")))
            item.setData(STATUS, e.get("status", ""))
            item.setIcon(util.icon("folder"))
            item.setToolTip(util.tr("A folder of this list: click to open or close it"))
            return
        item.setText(e.get("label", e.get("name", "")))
        item.setData(EYE, int(e.get("eye", 0)))
        item.setData(HELD, bool(e.get("held", False)))
        item.setData(STATUS, e.get("status", ""))
        item.setData(SUPPRESSED, bool(e.get("suppressed", False)))
        item.setData(EDITED, bool(e.get("edit", False)))
        item.setData(MARK, self._mark_of(e.get("name")))
        item.setData(FOLDER, int(e.get("folder", 0)))
        item.setData(CLOSED, bool(e.get("closed", False)))
        item.setToolTip(e.get("tip", ""))
        flags = QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
        if kind == "feature":
            flags |= QtCore.Qt.ItemIsEditable
        item.setFlags(flags)
        obj = doc.getObject(e["name"]) if doc is not None else None
        try:
            item.setIcon(obj.ViewObject.Icon if obj is not None else QtGui.QIcon())
        except Exception:
            item.setIcon(QtGui.QIcon())

    def _filter_changed(self):
        filtering = bool(self.filter.text().strip())
        if filtering != self._filtering and self._folded():
            # the folded group's rows come and go with the filter
            self._filtering = filtering
            self._keys = None
            self._rebuild()
        self._filtering = filtering
        self.apply_filter()

    def apply_filter(self):
        text = self.filter.text().strip().lower()
        only_errors = self.errors.isChecked() or text == ":errors"
        only_warnings = self.warnings.isChecked() or text == ":warnings"
        doc = self.doc()
        past_bar = False
        for i in range(self.list.count()):
            item = self.list.item(i)
            kind = item.data(KIND)
            if kind == "bar":
                past_bar = True
                item.setHidden(False)
                continue
            if kind in ("group", "folder"):
                item.setHidden(bool(text) or only_errors or only_warnings)
                continue
            status = item.data(STATUS) or ""
            if only_errors or only_warnings:
                wanted = (["error"] if only_errors else []) + (["warning"] if only_warnings else [])
                hide = status not in wanted or (
                    past_bar and (self.errors.isChecked() or self.warnings.isChecked())
                )
            elif text:
                label = item.text().lower()
                type_name = ""
                obj = doc.getObject(item.data(NAME)) if doc is not None else None
                if obj is not None:
                    type_name = obj.TypeId.lower()
                hide = text not in label and text not in type_name
            else:
                hide = bool(item.data(CLOSED))
            item.setHidden(hide)

    # -- selection ------------------------------------------------------------------------
    def selected_names(self):
        return [i.data(NAME) for i in self.list.selectedItems() if i.data(NAME) and not i.isHidden()]

    def selected_objects(self, kinds=("feature",)):
        doc = self.doc()
        out = []
        if doc is None:
            return out
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.isSelected() and not item.isHidden() and item.data(KIND) in kinds:
                obj = doc.getObject(item.data(NAME))
                if obj is not None:
                    out.append(obj)
        return out

    @util.guarded
    def _push_selection(self):
        if self._syncing:
            return
        if self._marks and not self._marking:
            QtCore.QTimer.singleShot(0, self._clear_marks)
        if self._creator and not self._marking:
            QtCore.QTimer.singleShot(0, self.clear_creator)
        doc = self.doc()
        if doc is None:
            return
        self._syncing = True
        try:
            Gui.Selection.clearSelection(doc.Name)
            for obj in self.selected_objects(("feature", "default")):
                select_object(obj)
        finally:
            self._syncing = False

    @util.guarded
    def sync_selection(self):
        """Rows follow the application's selection."""
        if self._syncing:
            return
        if self._creator and not self._marking and _selection_key() != self._creator_selection:
            self.clear_creator()  # the double click's marks last until the selection changes
            return
        doc = self.doc()
        if doc is None:
            return
        wanted = set()
        try:
            for sel in Gui.Selection.getSelectionEx(doc.Name, 0):
                obj = sel.Object
                names = {obj.Name}
                for sub in sel.SubElementNames or []:
                    try:
                        hit = obj.getSubObject(sub, retType=1)
                        if hit is not None:
                            names.add(hit.Name)
                    except Exception:
                        pass
                    # every object named along the path
                    for part in sub.split(".")[:-1]:
                        names.add(part)
                for n in names:
                    if n in self._covers:
                        wanted.add(self._covers[n])
        except Exception:
            return
        self._syncing = True
        try:
            for i in range(self.list.count()):
                item = self.list.item(i)
                name = item.data(NAME)
                if not name:
                    continue
                want = name in wanted
                if item.isSelected() != want:
                    item.setSelected(want)
        finally:
            self._syncing = False

    # -- operations ----------------------------------------------------------------------
    def _run(self, fn):
        try:
            fn()
        except Exception as err:
            util.status(str(err), 6000)
        self._keys = None
        self.rebuild()

    def _member_above(self, row):
        """The feature of the nearest row above `row` (None: the top)."""
        doc = self.doc()
        for i in range(row - 1, -1, -1):
            if self.list.kind(i) == "feature":
                return doc.getObject(self.list.item(i).data(NAME))
        return None

    @util.guarded
    def _bar_dropped(self, row):
        doc, api = self.doc(), rows_api()
        if doc is None or api is None:
            return
        bar = self.list.bar_row()
        if row == bar or row == bar + 1:
            return
        last_feature = max((i for i in range(self.list.count()) if self.list.kind(i) == "feature"), default=-1)
        to_end = row > last_feature
        member = None if to_end else self._member_above(row)
        self._roll(doc, api, member, to_end)
        self.list.bar_active = True

    def _roll(self, doc, api, member, to_end):
        hint = None if to_end else (member.Name if member is not None else "")

        def run():
            api.rollStudio(doc, self.studio(), member, to_end)
            self._bar_hint = hint

        self._run(run)

    @util.guarded
    def _bar_stepped(self, step):
        bar = self.list.bar_row()
        if bar < 0:
            return
        every = [i for i in range(self.list.count()) if self.list.kind(i) == "feature"]
        hidden = lambda i: self.list.item(i).isHidden()
        above = [i for i in every if i < bar]
        below = [i for i in every if i > bar]
        if step < 0 and above:
            # one row up; a closed folder's hidden rows go as one
            k = len(above) - 1
            while k > 0 and hidden(above[k]) and hidden(above[k - 1]):
                k -= 1
            self._bar_dropped(above[k])
        elif step > 0 and below:
            k = 0
            while k + 1 < len(below) and hidden(below[k]) and hidden(below[k + 1]):
                k += 1
            self._bar_dropped(below[k + 1] if k + 1 < len(below) else self.list.count())

    def roll_to(self, obj, to_end=False):
        doc, api = self.doc(), rows_api()
        if doc is None or api is None:
            return
        self._roll(doc, api, None if to_end else obj, to_end)

    @util.guarded
    def _rows_dropped(self, row):
        doc, api = self.doc(), rows_api()
        if doc is None or api is None or row < 0:
            return
        dragged = [
            i
            for i in range(self.list.count())
            if self.list.item(i).isSelected() and not self.list.item(i).isHidden() and self.list.kind(i) == "feature"
        ]
        if not dragged:
            return
        rows = [doc.getObject(self.list.item(i).data(NAME)) for i in dragged]
        rows = [r for r in rows if r is not None]
        listed = []  # the list as dropped; None for the bar and the top
        drop_at = 0
        bar_at = -1
        for i in range(self.list.count() + 1):
            if i == row:
                drop_at = len(listed)
                listed.extend(rows)
            if i == self.list.count():
                break
            if i in dragged:
                continue
            kind = self.list.kind(i)
            if kind == "bar":
                bar_at = len(listed)
                listed.append(None)
            elif kind == "feature":
                listed.append(doc.getObject(self.list.item(i).data(NAME)))
            else:
                listed.append(None)

        def row_before(end):
            for j in range(end - 1, -1, -1):
                if listed[j] is not None:
                    return listed[j]
            return None

        after = row_before(drop_at)
        bar = row_before(bar_at) if bar_at >= 0 else None
        # rolled back, the bar stays where the list showed it as dropped
        rolled_back = bar_at >= 0 and any(x is not None for x in listed[bar_at + 1 :])
        hint = (bar.Name if bar is not None else "") if rolled_back else self._bar_hint

        def run():
            api.moveRows(doc, self.studio(), rows, after, bar_at >= 0, bar)
            self._bar_hint = hint

        self._run(run)

    @util.guarded
    def _eye(self, name):
        doc = self.doc()
        obj = doc.getObject(name) if doc is not None else None
        api = rows_api()
        if obj is None:
            return
        try:
            if api is not None and hasattr(api, "toggleRowVisibility"):
                api.toggleRowVisibility(obj)
            else:
                obj.ViewObject.Visibility = not obj.ViewObject.Visibility
        except Exception as err:
            util.status(str(err))
        self._keys = None
        self.rebuild()

    @util.guarded
    def _toggle_group(self):
        p = util.prefs("FeatureList")
        p.SetBool("DefaultGeometryFolded", not p.GetBool("DefaultGeometryFolded", False))
        self._keys = None
        self.rebuild()

    @util.guarded
    def _double_clicked(self, item):
        if item.data(KIND) != "feature":
            return
        obj = util.obj_of(self.doc_name, item.data(NAME))
        if obj is None:
            return
        edit_object(obj)

    @util.guarded
    def _renamed(self, item):
        if self._syncing or item.data(KIND) != "feature":
            return
        doc = self.doc()
        obj = doc.getObject(item.data(NAME)) if doc is not None else None
        text = item.text().strip()
        if obj is None or not text or text == obj.Label:
            self._keys = None
            self.rebuild()
            return
        ok, message = util.transaction(doc, "Rename", lambda: setattr(obj, "Label", text))
        if not ok and message:
            util.status(message)
        self._keys = None
        self.rebuild()

    def rename_current(self):
        item = self.list.currentItem()
        if item is not None and item.data(KIND) == "feature":
            self.list.editItem(item)

    def delete_selected(self):
        doc, api = self.doc(), rows_api()
        objs = self.selected_objects()
        if doc is None or not objs:
            return

        def run():
            handled = api.deleteRows(doc, objs) if api is not None else False
            if not handled:
                self._push_selection()
                util.run_command("Std_Delete")

        self._run(run)

    def suppress_selected(self, on):
        doc, api = self.doc(), rows_api()
        objs = self.selected_objects()
        if doc is None or not objs:
            return

        def run():
            handled = api.suppressRows(doc, objs, on) if api is not None else False
            if not handled:
                self._push_selection()
                util.run_command("Std_ToggleSuppress")

        self._run(run)

    def eventFilter(self, obj, event):
        if obj is self.list and event.type() == QtCore.QEvent.ShortcutOverride:
            # the row's Delete, F2 and Shift+N are the list's, not a command's window shortcut
            key = event.key()
            mine = key == QtCore.Qt.Key_Delete or util.is_rename_key(event) or (
                key == QtCore.Qt.Key_Backspace and util.mac_keys()
            ) or (key == QtCore.Qt.Key_N and event.modifiers() == QtCore.Qt.ShiftModifier)
            if mine and self.list.state() != QtWidgets.QAbstractItemView.EditingState and self.selected_names():
                event.accept()
                return True
        if obj is self.list and event.type() == QtCore.QEvent.KeyPress:
            key = event.key()
            delete = key == QtCore.Qt.Key_Delete or (key == QtCore.Qt.Key_Backspace and util.mac_keys())
            if delete and self.list.state() != QtWidgets.QAbstractItemView.EditingState:
                self.delete_selected()
                return True
            rename = util.is_rename_key(event) or (
                key == QtCore.Qt.Key_N and event.modifiers() == QtCore.Qt.ShiftModifier
            )
            if rename and self.list.state() != QtWidgets.QAbstractItemView.EditingState:
                self.rename_current()
                return True
        return super().eventFilter(obj, event)

    # -- menu ---------------------------------------------------------------------------
    @util.guarded
    def _menu(self, pos):
        item = self.list.itemAt(pos)
        doc = self.doc()
        if item is None or doc is None:
            return
        kind = item.data(KIND)
        menu = QtWidgets.QMenu(self)
        if kind == "bar":
            a = menu.addAction(util.tr("Roll to end"))
            a.triggered.connect(util.guarded(lambda _c=False: self.roll_to(None, True)))
            menu.exec(self.list.viewport().mapToGlobal(pos))
            menu.deleteLater()
            return
        if kind == "group":
            return
        if kind == "folder":
            number = int(item.data(FOLDER) or 0)
            folders = self._folders()
            if not 0 < number <= len(folders):
                return
            rename = menu.addAction(util.tr("Rename folder..."))
            unpack = menu.addAction(util.tr("Unpack folder"))
            chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
            menu.deleteLater()
            folders = self._folders()
            if not 0 < number <= len(folders):
                return
            if chosen is rename:
                text, ok = QtWidgets.QInputDialog.getText(
                    self, util.tr("Folder"), util.tr("Folder name"), text=folders[number - 1]["name"]
                )
                if ok and text.strip():
                    folders[number - 1]["name"] = text.strip()
                    self._save_folders(folders)
            elif chosen is unpack:
                del folders[number - 1]
                self._save_folders(folders)
            return
        if not item.isSelected():
            self.list.clearSelection()
            item.setSelected(True)
        obj = doc.getObject(item.data(NAME))
        if obj is None:
            return
        name = obj.Name  # nothing below touches `item` after the menu ran
        api = rows_api()
        actions = {}

        def add(text, key, enabled=True):
            a = menu.addAction(text)
            a.setEnabled(enabled)
            actions[a] = key
            return a

        if kind == "default":
            shown = item.data(EYE) == 1
            add(util.tr("Hide") if shown else util.tr("Show"), "eye")
            if obj.isDerivedFrom("App::Plane"):
                add(util.tr("Sketch on %s") % item.text(), "sketch_on")
            add(util.tr("Hide all planes"), "hide_planes")
            add(util.tr("Show all planes"), "show_planes")
            add(util.tr("Properties..."), "props")
        else:
            sketch = None
            try:
                sketch = api.sketchOf(obj) if api is not None and hasattr(api, "sketchOf") else None
            except Exception:
                sketch = None
            add(util.tr("Edit..."), "edit")
            if sketch is not None:
                add(util.tr("Edit %s...") % sketch.Label, "edit_sketch")
            add(util.tr("Rename"), "rename")
            menu.addSeparator()
            add(util.tr("Roll to here"), "roll")
            add(util.tr("Roll to end"), "roll_end")
            menu.addSeparator()
            if item.data(EYE):
                add(util.tr("Hide") if item.data(EYE) == 1 else util.tr("Show"), "eye")
            add(util.tr("Unsuppress") if item.data(SUPPRESSED) else util.tr("Suppress"), "suppress")
            for label, action, input_id in configurations.menu_items(obj):
                add(label, ("config", action, input_id))
            if obj.isDerivedFrom("Sketcher::SketchObject"):
                add(util.tr("View normal to sketch"), "normal")
                add(util.tr("Export DXF..."), "dxf", util.command_exists("Sketcher_ExportDxf"))
            add(util.tr("Show dependencies"), "deps")
            add(util.tr("Add to folder..."), "folder_add")
            if item.data(FOLDER):
                add(util.tr("Remove from folder"), "folder_remove")
            add(util.tr("Zoom to selection"), "zoom")
            add(util.tr("Properties..."), "props")
            menu.addSeparator()
            add(util.tr("Delete"), "delete")
        suppressed = bool(item.data(SUPPRESSED))
        chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()
        key = actions.get(chosen)
        obj = doc.getObject(name)
        if key is None or obj is None:
            return
        if isinstance(key, tuple):
            configurations.run_menu_item(obj, key[1], key[2])
            return
        if key == "edit":
            edit_object(obj)
        elif key == "edit_sketch":
            sketch = api.sketchOf(obj)
            if sketch is not None:
                edit_object(sketch)
        elif key == "rename":
            self.rename_current()
        elif key == "roll":
            self.roll_to(obj)
        elif key == "roll_end":
            self.roll_to(None, True)
        elif key == "eye":
            self._eye(name)
        elif key == "suppress":
            self.suppress_selected(not suppressed)
        elif key == "normal":
            self._push_selection()
            util.run_command("Sketcher_ViewSketchNormal")
        elif key == "dxf":
            self._push_selection()
            util.run_command("Sketcher_ExportDxf")
        elif key == "deps":
            self.show_dependencies(obj)
        elif key == "folder_add":
            self.add_to_folder([o.Name for o in self.selected_objects()] or [name])
        elif key == "folder_remove":
            self.remove_from_folder([o.Name for o in self.selected_objects()] or [name])
        elif key == "zoom":
            self._push_selection()
            util.run_command("Std_ViewFitSelection")
        elif key == "delete":
            self.delete_selected()
        elif key == "props":
            # the property editor on the row's objects (the selection the row made)
            self._push_selection()
            util.show_properties(None, self)
        elif key == "sketch_on":
            Gui.Selection.clearSelection(doc.Name)
            select_object(obj)
            util.run_command("PartDesign_NewSketch")
        elif key == "hide_planes":
            util.run_command("PartDesign_HideAllPlanes")
            self._keys = None
            self.rebuild()
        elif key == "show_planes":
            util.run_command("PartDesign_ShowAllPlanes")
            self._keys = None
            self.rebuild()

    def show_dependencies(self, obj):
        """Mark the rows obj reads (parents) and the rows that read it (children)."""
        skip = ("BaseFeature", "StudioBases", "StudioOwner", "_Body")
        marks = {}

        def linked(o):
            out = set()
            for prop in o.PropertiesList:
                if prop in skip:
                    continue
                try:
                    if not o.getTypeIdOfProperty(prop).startswith("App::PropertyLink") and "Link" not in o.getTypeIdOfProperty(prop):
                        continue
                    value = getattr(o, prop)
                except Exception:
                    continue
                items = value if isinstance(value, (list, tuple)) else [value]
                for v in items:
                    if isinstance(v, (list, tuple)) and v:
                        v = v[0]
                    if hasattr(v, "Name") and hasattr(v, "Document"):
                        out.add(v.Name)
            return out

        doc = self.doc()
        mine = self._covers.get(obj.Name, obj.Name)
        own = [o for o in doc.Objects if self._covers.get(o.Name) == mine]
        for o in own:
            for n in linked(o):
                row = self._covers.get(n)
                if row and row != mine:
                    marks[row] = "parent"
        for o in doc.Objects:
            row = self._covers.get(o.Name)
            if not row or row == mine or row in marks:
                continue
            if any(self._covers.get(n) == mine for n in linked(o)):
                marks[row] = "child"
        self._marks = marks
        parents = sum(1 for v in marks.values() if v == "parent")
        children = len(marks) - parents
        util.status(util.tr("%s: uses %d (yellow), used by %d (green). Click a row to clear.") % (obj.Label, parents, children), 8000)
        self._keys = None
        self._marking = True  # the rebuild that draws the marks restores the selection
        try:
            self.rebuild()
        finally:
            self._marking = False
        QtCore.QTimer.singleShot(8000, self._clear_marks)

    def _clear_marks(self):
        if util.alive(self) and self._marks:
            self._marks = {}
            self._keys = None
            self.rebuild()

    def _mark_of(self, name):
        return self._marks.get(name) or self._creator.get(name)

    @util.guarded
    def show_creator(self, doc_name, obj_name, sub):
        """Onshape's double click on an element of the 3D view goes to the feature that made
        it: its row and its sketch's are marked and scrolled to, and its faces tinted in the
        view, until the selection changes."""
        self.clear_creator()
        api = rows_api()
        doc = self.doc()
        if api is None or not hasattr(api, "showCreator") or doc is None or doc.Name != doc_name:
            return
        tint = QtGui.QColor(style.colors()["accent"])
        found = api.showCreator(doc_name, obj_name, sub, (tint.redF(), tint.greenF(), tint.blueF()))
        if not found:
            return
        feature = found[0]
        rows = [self._covers.get(o.Name, o.Name) for o in found if o is not None]
        self._creator = {row: "creator" for row in rows}
        self._creator_selection = _selection_key()
        self._keys = None
        self._marking = True  # the rebuild that draws the marks restores the selection
        try:
            self.rebuild()
        finally:
            self._marking = False
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(NAME) == rows[0] and not item.isHidden():
                self.list.scrollToItem(item)
                break
        util.status(util.tr("%s made this (marked in the Features list). Select anything to clear.") % feature.Label, 6000)

    @util.guarded
    def clear_creator(self):
        if not util.alive(self) or not self._creator:
            return
        self._creator = {}
        self._creator_selection = None
        api = rows_api()
        if api is not None and hasattr(api, "clearCreator"):
            api.clearCreator()
        self._keys = None
        self.rebuild()


def _selection_key():
    """What is selected, to tell a change of the selection from a repeat of it."""
    try:
        return sorted(
            (s.DocumentName, s.ObjectName, tuple(s.SubElementNames or ())) for s in Gui.Selection.getSelectionEx("*", 0)
        )
    except Exception:
        return None


def element_double_clicked(doc_name, obj_name, sub):
    """Called by the navigation style under the fork's keymap, after a double click on an
    element of the 3D view has done its own selection (PartDesignGui sets the hook)."""
    import chshell

    shell = chshell.get()
    left = getattr(shell, "left", None)
    view = getattr(left, "features", None)
    if view is not None and util.alive(view) and view.isVisible():
        view.show_creator(doc_name, obj_name, sub)


def select_object(obj):
    """Select obj as a click on its row selects it: through its top parent."""
    doc = obj.Document
    try:
        parents = obj.Parents
    except Exception:
        parents = []
    if parents:
        parent, sub = parents[0]
        Gui.Selection.addSelection(doc.Name, parent.Name, sub)
    else:
        Gui.Selection.addSelection(doc.Name, obj.Name)


def edit_object(obj):
    """The stock double-click path of the object's view provider."""
    try:
        if Gui.Control.activeDialog():
            util.status(util.tr("Finish the open dialog first"))
            return
        vp = obj.ViewObject
        # picked through its parents first: an edit takes its place in the view from the
        # selection's path, and without one a sketch of a moved part is drawn at the origin
        try:
            Gui.Selection.clearSelection()
            select_object(obj)
        except Exception:
            pass
        if vp is None or not vp.doubleClicked():
            Gui.ActiveDocument.setEdit(obj)
    except Exception as err:
        util.status(str(err), 6000)
