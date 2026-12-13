# SPDX-License-Identifier: LGPL-2.1-or-later
"""The dialog card (design 1.5): every command's dialog opens as a floating card over the
top-left of the view, the lists stay visible beside it.

The card is a frame owned by the main window. It hosts the application's one task view (the
widget that owns Enter, Esc and the OK and Cancel buttons), and shows only while a dialog is
open. It is never a child of a 3D view: there the task view would read a field's Enter as
"accept the dialog"."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import forms, util

MARGIN = 10
GRIP = 26
MIN_WIDTH = 260
MAX_WIDTH = 520


def task_view():
    try:
        tv = Gui.Shell.taskView()
        if tv is not None:
            return tv
    except Exception:
        pass
    mw = util.main_window()
    for w in mw.findChildren(QtWidgets.QStackedWidget, "Tasks"):
        return w
    return None


class _Grip(QtWidgets.QWidget):
    """The card's top edge: drag it to move the card, double-click to send it home."""

    def __init__(self, card):
        super().__init__(card)
        self.card = card
        self.setFixedHeight(GRIP)
        self.setCursor(QtCore.Qt.SizeAllCursor)
        self.setToolTip(util.tr("Drag to move. Double-click to put it back."))
        self._press = None
        self.text = ""
        self.error = False

    def set_title(self, text, error):
        if (text, error) != (self.text, self.error):
            self.text, self.error = text, error
            self.update()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        from . import style

        colors = style.colors()
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(colors["line"]))
        cx = self.width() // 2
        painter.drawRoundedRect(QtCore.QRect(cx - 18, 3, 36, 3), 1, 1)
        if self.text:
            font = QtGui.QFont(self.font())
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(colors["error"] if self.error else colors["text"]))
            rect = self.rect().adjusted(10, 5, -8, 0)
            text = painter.fontMetrics().elidedText(self.text, QtCore.Qt.ElideRight, rect.width())
            painter.drawText(rect, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, text)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._press = event.globalPosition().toPoint() - self.card.pos()

    def mouseMoveEvent(self, event):
        if self._press is not None:
            self.card.moved_by_user(event.globalPosition().toPoint() - self._press)

    def mouseReleaseEvent(self, _event):
        self._press = None

    def mouseDoubleClickEvent(self, _event):
        self.card.go_home()


class _Edge(QtWidgets.QWidget):
    """The card's right edge: drag to change its width."""

    def __init__(self, card):
        super().__init__(card)
        self.card = card
        self.setFixedWidth(5)
        self.setCursor(QtCore.Qt.SizeHorCursor)
        self._press = None

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._press = (event.globalPosition().toPoint().x(), self.card.width())

    def mouseMoveEvent(self, event):
        if self._press is not None:
            x0, w0 = self._press
            self.card.set_width(w0 + event.globalPosition().toPoint().x() - x0)

    def mouseReleaseEvent(self, _event):
        self._press = None


class Card(QtWidgets.QFrame):
    def __init__(self, shell):
        super().__init__(shell.view_area)
        self.setObjectName("ShellCard")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.shell = shell
        self.ctx = shell.ctx
        self._offset = None  # where the user dragged it, from the view area's corner
        self._width = max(MIN_WIDTH, min(MAX_WIDTH, util.prefs().GetInt("CardWidth", 310)))
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(1, 1, 0, 1)
        outer.setSpacing(0)
        column = QtWidgets.QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        outer.addLayout(column, 1)
        self.edge = _Edge(self)
        outer.addWidget(self.edge)
        self.grip = _Grip(self)
        column.addWidget(self.grip)
        self.body = QtWidgets.QWidget(self)
        self.body.setObjectName("ShellCardBody")
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(6, 0, 4, 6)
        self.body_layout.setSpacing(0)
        column.addWidget(self.body, 1)
        shadow = QtWidgets.QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 3)
        shadow.setColor(QtGui.QColor(0, 0, 0, 70))
        # A graphics effect on the card would route the task view's painting through a pixmap
        # cache: fine for a form, and it keeps the card readable over a busy model
        self.setGraphicsEffect(shadow)
        self.tv = None
        self.fold = forms.Fold(self)
        self.hide()
        self.update_later = util.Later(self.sync, self, 0)
        self._adopt()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.fit)
        shell.view_area.moved.connect(self.place)
        self.ctx.stateChanged.connect(self.update_later)
        self.ctx.changed.connect(self.update_later)
        self.sync()

    # -- the task view ------------------------------------------------------------------
    def _adopt(self):
        if not hasattr(Gui, "Shell"):
            return False  # without the C++ layer the task view must stay in its dock
        tv = task_view()
        if tv is None or not util.alive(tv):
            return False
        if tv is self.tv and tv.parent() is self.body:
            return True
        self.tv = tv
        tv.setParent(self.body)
        self.body_layout.insertWidget(0, tv, 1)
        tv.setMinimumWidth(0)
        tv.show()
        try:
            # in the same call that opens the dialog: Enter needs the dialog's OK visible
            tv.currentChanged.connect(self._page_changed, QtCore.Qt.UniqueConnection)
        except Exception:
            pass
        return True

    @util.guarded
    def _page_changed(self, _index):
        self.sync()

    def has_dialog(self):
        tv = self.tv
        if tv is None or not util.alive(tv):
            return False
        try:
            return tv.currentIndex() > 0
        except Exception:
            return bool(Gui.Control.activeDialog())

    @util.guarded
    def sync(self):
        if not self._adopt():
            self.hide()
            return
        show = self.has_dialog() and self.shell.workspace_shown()
        self.fold.attach(self.tv.currentWidget() if show else None)
        if show:
            self._tidy()
        if show and not self.isVisible():
            self.place()
            self.show()
            self.raise_()
            self.timer.start()
            self.fit()
        elif not show and self.isVisible():
            self.timer.stop()
            self.hide()
            # the view gets the keys back: with no focus widget no shortcut fires
            try:
                sub = self.shell.mdi.activeSubWindow()
                if sub is not None and sub.widget() is not None:
                    sub.widget().setFocus()
            except Exception:
                pass
        elif show:
            self.fit()

    # -- geometry ------------------------------------------------------------------------
    def _area(self):
        """The view area's rectangle in the card's parent coordinates."""
        return QtCore.QRect(QtCore.QPoint(0, 0), self.shell.view_area.size())

    def _content_height(self):
        try:
            height = int(Gui.Shell.taskHeight())
            if height > 0:
                return height
        except Exception:
            pass
        tv = self.tv
        panel = tv.currentWidget() if tv is not None else None
        if panel is None:
            return 200
        total = 0
        scroll = None
        for area in panel.findChildren(QtWidgets.QScrollArea):
            if area.widget() is not None:
                scroll = area
                break
        if scroll is None:
            return max(120, panel.sizeHint().height())
        inner = scroll.widget()
        want = inner.sizeHint().height()
        lay = inner.layout()
        if lay is not None:
            # the stretch at the bottom of the action panel is not content
            want = max(lay.minimumSize().height(), min(want, lay.sizeHint().height()))
        total = want + 8
        # what the panel shows above the scroll area: the buttons, a banner
        for child in panel.findChildren(QtWidgets.QWidget, options=QtCore.Qt.FindDirectChildrenOnly):
            if child is scroll or not child.isVisibleTo(panel):
                continue
            total += child.sizeHint().height() + 4
        return total

    def _tidy(self):
        """The title on the card's top edge, lists as tall as what they hold."""
        panel = self.tv.currentWidget() if self.tv is not None and util.alive(self.tv) else None
        if panel is None:
            return
        title = forms.tidy(panel)
        error = False
        obj = util.in_edit()
        if obj is not None:
            try:
                error = "Invalid" in obj.State or "Error" in obj.State
                own = obj.isDerivedFrom("Sketcher::SketchObject") or obj.isDerivedFrom("PartDesign::Feature")
                if own or not title:
                    title = obj.Label
            except Exception:
                pass
        self.grip.set_title(title, error)

    @util.guarded
    def fit(self):
        if not self.isVisible():
            return
        self._tidy()
        area = self._area()
        width = self._width
        try:
            # a dialog wider than the card (a row that cannot shrink) must not be cut off
            need = self.tv.minimumSizeHint().width() + 18
            width = max(width, min(need, MAX_WIDTH))
        except Exception:
            pass
        width = min(width, max(MIN_WIDTH, area.width() - 2 * MARGIN))
        height = self._content_height() + GRIP + 10 + self.fold.extra()
        height = max(90, min(height, area.height() - 2 * MARGIN))
        if self.width() != width or self.height() != height:
            self.resize(width, height)
        self.place()

    @util.guarded
    def place(self):
        if not util.alive(self):
            return
        area = self._area()
        if self._offset is None:
            pos = area.topLeft() + QtCore.QPoint(MARGIN, MARGIN)
        else:
            pos = area.topLeft() + self._offset
        # always inside the view area
        x = max(area.left(), min(pos.x(), area.right() - self.width()))
        y = max(area.top(), min(pos.y(), area.bottom() - 40))
        if self.pos() != QtCore.QPoint(x, y):
            self.move(x, y)
        if self.isVisible():
            self.raise_()

    def moved_by_user(self, pos):
        area = self._area()
        self._offset = pos - area.topLeft()
        self.place()

    def go_home(self):
        self._offset = None
        self.place()

    def set_width(self, width):
        self._width = max(MIN_WIDTH, min(MAX_WIDTH, int(width)))
        util.prefs().SetInt("CardWidth", self._width)
        self.fit()
