# SPDX-License-Identifier: LGPL-2.1-or-later
"""Command search: the box at the top right (Alt+C). Type a tool's name, Enter runs it."""

import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import tools, util

MAX_ROWS = 12


def _score(needle, name, extra):
    """Lower is better; None is no match."""
    n = name.lower()
    if not needle:
        return 50
    if n == needle:
        return 0
    if n.startswith(needle):
        return 1
    words = n.replace("-", " ").split()
    if any(w.startswith(needle) for w in words):
        return 2
    if needle in n:
        return 3
    e = extra.lower()
    if needle in e:
        return 5
    # subsequence
    i = 0
    for ch in n:
        if i < len(needle) and ch == needle[i]:
            i += 1
    if i == len(needle) and len(needle) >= 3:
        return 8
    return None


class _Row(QtWidgets.QStyledItemDelegate):
    def paint(self, painter, option, index):
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        shortcut = index.data(QtCore.Qt.UserRole + 2) or ""
        style = opt.widget.style() if opt.widget else QtWidgets.QApplication.style()
        style.drawControl(QtWidgets.QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        if shortcut:
            painter.save()
            painter.setPen(opt.palette.color(QtGui.QPalette.Disabled, QtGui.QPalette.Text))
            rect = opt.rect.adjusted(0, 0, -10, 0)
            painter.drawText(rect, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, shortcut)
            painter.restore()


class CommandSearch(QtCore.QObject):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self.edit = QtWidgets.QLineEdit()
        self.edit.setObjectName("ShellSearch")
        self.edit.setPlaceholderText(util.tr("Search tools...  (Alt+C)"))
        self.edit.setClearButtonEnabled(True)
        self.edit.installEventFilter(self)
        self.edit.textEdited.connect(self._update)
        self._blur = QtCore.QTimer(self)  # closes the list a moment after the box loses focus
        self._blur.setSingleShot(True)
        self._blur.setInterval(150)
        self._blur.timeout.connect(self.close)
        self.popup = QtWidgets.QFrame(util.main_window(), QtCore.Qt.ToolTip | QtCore.Qt.FramelessWindowHint)
        self.popup.setObjectName("ShellPalette")
        self.popup.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        lay = QtWidgets.QVBoxLayout(self.popup)
        lay.setContentsMargins(1, 1, 1, 1)
        self.list = QtWidgets.QListWidget(self.popup)
        self.list.setObjectName("ShellPaletteList")
        self.list.setIconSize(QtCore.QSize(20, 20))
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(QtCore.Qt.NoFocus)
        self.list.setItemDelegate(_Row(self.list))
        self.list.itemClicked.connect(self._run_item)
        lay.addWidget(self.list)
        self._cache = None
        self._shortcuts_only = False
        util.main_window().workbenchActivated.connect(self._forget)

    def _forget(self, *_a):
        self._cache = None

    def _commands(self):
        if self._cache is None:
            rows = []
            try:
                names = Gui.Command.listAll()
            except Exception:
                names = []
            for cmd in names:
                if tools.hidden(cmd):
                    continue
                info = util.command_info(cmd)
                if not info:
                    continue
                name = tools.name_of(cmd, info)
                if not name or name == cmd and not info.get("menuText"):
                    continue
                own = (info.get("menuText") or "").replace("&", "")
                rows.append((cmd, name, own + " " + cmd + " " + (info.get("toolTip") or ""), info.get("shortcut") or "", info.get("pixmap") or ""))
            self._cache = rows
        return self._cache

    @util.guarded
    def open(self, shortcuts=False):
        self._blur.stop()
        self._shortcuts_only = bool(shortcuts)
        self.edit.setFocus(QtCore.Qt.ShortcutFocusReason)
        self.edit.selectAll()
        self._update(self.edit.text())

    def close(self):
        self.popup.hide()
        self._shortcuts_only = False
        if self.edit.text():
            self.edit.clear()

    @util.guarded
    def _update(self, text):
        needle = text.strip().lower()
        bar = set(tools.bar_commands(self.shell.ctx.name))
        found = []
        for cmd, name, extra, shortcut, pixmap in self._commands():
            if self._shortcuts_only and not shortcut:
                continue
            s = _score(needle, name, extra)
            if s is None:
                continue
            if cmd in bar:
                s -= 0.5  # the context's own tools first
            found.append((s, name.lower(), cmd, name, shortcut, pixmap))
        found.sort()
        limit = 400 if self._shortcuts_only else MAX_ROWS
        self.list.clear()
        for _s, _l, cmd, name, shortcut, pixmap in found[:limit]:
            item = QtWidgets.QListWidgetItem(name)
            act = util.command_action(cmd)
            if act is not None and not act.icon().isNull():
                item.setIcon(act.icon())
            elif pixmap:
                item.setIcon(util.icon(pixmap))
            item.setData(QtCore.Qt.UserRole, cmd)
            item.setData(QtCore.Qt.UserRole + 2, shortcut)
            try:
                active = bool(Gui.Command.get(cmd).isActive())
            except Exception:
                active = False
            if not active:
                item.setForeground(QtWidgets.QApplication.palette().color(QtGui.QPalette.Disabled, QtGui.QPalette.Text))
                item.setData(QtCore.Qt.UserRole + 1, False)
            item.setToolTip(cmd)
            self.list.addItem(item)
        if not self.list.count():
            self.popup.hide()
            return
        self.list.setCurrentRow(0)
        rows = min(self.list.count(), 16)
        height = self.list.sizeHintForRow(0) * rows + 6
        width = max(self.edit.width(), 360)
        pos = self.edit.mapToGlobal(QtCore.QPoint(self.edit.width() - width, self.edit.height() + 2))
        self.popup.setGeometry(pos.x(), pos.y(), width, height)
        self.popup.show()
        self.popup.raise_()

    @util.guarded
    def _run_item(self, item):
        cmd = item.data(QtCore.Qt.UserRole)
        usable = item.data(QtCore.Qt.UserRole + 1) is not False
        self.close()
        self.edit.clear()
        self._return_focus()
        if cmd and usable:
            QtCore.QTimer.singleShot(0, lambda: util.run_command(cmd))
        elif cmd:
            util.status(util.tr("%s is not available here") % item.text())

    def _return_focus(self):
        mw = util.main_window()
        # on the Documents page the keyboard is the page's (the window itself would take
        # Ctrl+Z for the document that is out of sight)
        try:
            from . import get

            page = getattr(get(), "documents", None)
            if page is not None and util.alive(page) and page.active:
                page.take_keyboard()
                return
        except Exception:
            pass
        try:
            view = mw.getActiveWindow()
            if view is not None:
                view.setFocus()
                return
        except Exception:
            pass
        mw.setFocus()

    def eventFilter(self, obj, event):
        if obj is self.edit:
            t = event.type()
            if t == QtCore.QEvent.KeyPress:
                key = event.key()
                if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up) and self.popup.isVisible():
                    row = self.list.currentRow() + (1 if key == QtCore.Qt.Key_Down else -1)
                    self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                    return True
                if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
                    item = self.list.currentItem() if self.popup.isVisible() else None
                    if item is not None:
                        self._run_item(item)
                    return True
                if key == QtCore.Qt.Key_Escape:
                    self.close()
                    self.edit.clear()
                    self._return_focus()
                    return True
            elif t == QtCore.QEvent.FocusOut:
                if event.reason() != QtCore.Qt.PopupFocusReason:  # its own right-click menu
                    self._blur.start()
            elif t == QtCore.QEvent.FocusIn:
                self._blur.stop()
                QtCore.QTimer.singleShot(0, lambda: self._update(self.edit.text()))
        return super().eventFilter(obj, event)
