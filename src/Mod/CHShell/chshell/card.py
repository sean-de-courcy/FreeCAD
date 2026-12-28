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
GRIP = 30
MIN_WIDTH = 260
MAX_WIDTH = 520


def task_view():
    return Gui.Shell.taskView()


class _HeaderButton(QtWidgets.QToolButton):
    """One of the dialog's own buttons (OK, Cancel, Close...) shown on the card's top edge. The
    dialog's button stays the control: a click clicks it, and this one follows its icon, its
    text and whether it is enabled and shown."""

    def __init__(self, grip, source, name):
        super().__init__(grip)
        self.source = source
        self.setObjectName("card" + name)
        self.setProperty("class", "CardHeaderButton")
        self.setProperty("role", name)
        self.setCursor(QtCore.Qt.ArrowCursor)
        # takes the focus when pressed, as the dialog's own button does: a value typed into a
        # field and not committed yet is committed by the field's focus-out before the click
        self.setFocusPolicy(QtCore.Qt.ClickFocus)
        self.setAutoRaise(True)
        self.clicked.connect(util.guarded(lambda _c=False: self._click()))
        source.installEventFilter(self)
        self.sync()

    def _click(self):
        if util.alive(self.source) and self.source.isEnabled():
            if QtWidgets.QApplication.focusWidget() is not self:
                self.setFocus(QtCore.Qt.MouseFocusReason)
            self.source.click()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self._click()
            return
        super().keyPressEvent(event)

    def sync(self):
        s = self.source
        if not util.alive(s):
            return
        icon = s.icon()
        if icon.isNull():
            self.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
            self.setText(s.text().replace("&", ""))
        else:
            self.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
            self.setIcon(icon)
        self.setToolTip(s.toolTip() or s.text().replace("&", ""))
        self.setEnabled(s.isEnabled())
        self.setVisible(not s.isHidden())

    def eventFilter(self, obj, event):
        if event.type() in (
            QtCore.QEvent.EnabledChange,
            QtCore.QEvent.ShowToParent,
            QtCore.QEvent.HideToParent,
            QtCore.QEvent.LanguageChange,
        ):
            self.sync()
        return False


class _Grip(QtWidgets.QWidget):
    """The card's top edge: the dialog's title and its buttons. Drag it to move the card,
    double-click to send it home."""

    def __init__(self, card):
        super().__init__(card)
        self.card = card
        self.setFixedHeight(GRIP)
        self.setCursor(QtCore.Qt.SizeAllCursor)
        self.setToolTip(util.tr("Drag to move. Double-click to put it back."))
        self._press = None
        self.text = ""
        self.error = False
        self.box = None  # the open dialog's button box
        self.buttons = []
        self.lay = QtWidgets.QHBoxLayout(self)
        self.lay.setContentsMargins(0, 2, 4, 0)
        self.lay.setSpacing(2)
        self.lay.addStretch(1)

    def set_box(self, box):
        """Show the buttons of the dialog's button box here; the box itself takes no room."""
        if box is not None and not (util.alive(box) and box.inherits("QDialogButtonBox")):
            box = None
        current = [b.source for b in self.buttons]
        wanted = list(box.buttons()) if box is not None else []
        # accept first, as Onshape's check and cross
        order = {QtWidgets.QDialogButtonBox.AcceptRole: 0, QtWidgets.QDialogButtonBox.ApplyRole: 1}
        if box is not None:
            wanted.sort(key=lambda b: order.get(box.buttonRole(b), 2))
        if box is self.box and current == wanted:
            return
        for b in self.buttons:
            b.setParent(None)
            b.deleteLater()
        self.buttons = []
        self.box = box
        if box is None:
            return
        for source in wanted:
            # Tab never lands on a button that takes no room
            source.setFocusPolicy(QtCore.Qt.NoFocus)
            name = getattr(box.standardButton(source), "name", "") or "Button"
            b = _HeaderButton(self, source, "Button" if name == "NoButton" else name)
            self.lay.addWidget(b)
            self.buttons.append(b)
        holder = box.parentWidget()
        if holder is not None and holder.maximumHeight() != 0:
            holder.setMinimumHeight(0)
            holder.setMaximumHeight(0)
        self.update()

    def _buttons_width(self):
        return sum(b.sizeHint().width() + 2 for b in self.buttons if not b.isHidden()) + 4

    def set_title(self, text, error):
        if (text, error) != (self.text, self.error):
            self.text, self.error = text, error
            # as the dialogs' own title buttons say it (their tests and the style sheets read it)
            self.setProperty("featureInError", bool(error))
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
            rect = self.rect().adjusted(10, 5, -8 - self._buttons_width(), 0)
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
        self.form = None  # the open dialog laid out by its spec (forms.Form), if it has one
        self.fit_later = util.Later(self.fit, self, 0)
        forms._fit = self.fit_later
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(forms.release_all)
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
            tv.widgetRemoved.connect(self._page_changed, QtCore.Qt.UniqueConnection)
        except Exception as err:
            # the forms rely on these to give a dialog its widgets back before it is destroyed
            App.Console.PrintError("chshell.card: the task view's page signals: %s\n" % err)
        return True

    @util.guarded
    def _page_changed(self, _index):
        # a dialog that left gets its widgets back now, before it is destroyed
        forms.release_gone(self.tv)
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
        forms.release_gone(self.tv)
        self.form = forms.attach(self.tv.currentWidget()) if show else None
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
            self.grip.set_box(None)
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
        for area in util.descendants(panel, QtWidgets.QScrollArea):
            if area.widget() is not None:
                scroll = area
                break
        if scroll is None:
            return max(120, panel.sizeHint().height())
        inner = scroll.widget()
        want = inner.sizeHint().height()
        lay = inner.layout()
        if isinstance(lay, QtWidgets.QLayout):  # see fit()
            # the stretch at the bottom of the action panel is not content
            want = max(lay.minimumSize().height(), min(want, lay.sizeHint().height()))
        total = want + 8
        # what the panel shows above the scroll area: the buttons, a banner
        for child in util.descendants(panel, QtWidgets.QWidget, direct=True):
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
        box = None
        # the panel's own buttons sit in a child of the panel: two short walks, not one through
        # the whole dialog (this runs four times a second while the card shows)
        holders = util.descendants(panel, QtWidgets.QWidget, direct=True)
        for holder in holders:
            for candidate in util.descendants(holder, QtWidgets.QDialogButtonBox, direct=True):
                # by its C++ class: a wrapper kept for a deleted button box can come back standing
                # for the widget that took its address (seen with the Assembly dialogs; its
                # buttons() then crashes)
                if candidate.inherits("QDialogButtonBox"):
                    box = candidate
                    break
            if box is not None:
                break
        self.grip.set_box(box)
        error = False
        obj = util.in_edit()
        if obj is not None:
            try:
                error = "Invalid" in obj.State or "Error" in obj.State
                # a sketch solved around conflicting constraints is a warning to the document,
                # but its title reads red, as the Features list's row does
                error = error or bool(getattr(obj, "ConflictingConstraints", None))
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
        if self.form is not None and self.form.alive():
            self.form.poll()
        area = self._area()
        width = self._width
        try:
            # a dialog wider than the card (a row that cannot shrink) must not be cut off
            need = self.tv.minimumSizeHint().width() + 18
            # the page scrolls inside the task view, which therefore does not report what the
            # page needs: the page's own least width, plus what the card has around the page (a
            # scroll bar that shows, the margins)
            panel = self.tv.currentWidget()
            for scroll in util.descendants(panel, QtWidgets.QScrollArea) if panel is not None else ():
                inner = scroll.widget()
                # by its Python type too: a wrapper left at a freed address can come back for the
                # layout made there, as a widget's, and minimumSize() through it reads freed memory
                lay = inner.layout() if inner is not None else None
                if not isinstance(lay, QtWidgets.QLayout):
                    continue
                around = self.width() - scroll.viewport().width()
                if 0 <= around < 80:
                    need = max(need, lay.minimumSize().width() + around)
                break
            # a dialog's card only grows (a scroll bar that comes and goes must not make the
            # card breathe); the next dialog starts from the user's width again
            if getattr(self, "_grown_for", None) is not panel:
                self._grown_for, self._grown = panel, 0
            need = self._grown = max(self._grown, need)
            width = max(width, min(need, MAX_WIDTH))
        except Exception:
            pass
        width = min(width, max(MIN_WIDTH, area.width() - 2 * MARGIN))
        height = self._content_height() + GRIP + 10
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
