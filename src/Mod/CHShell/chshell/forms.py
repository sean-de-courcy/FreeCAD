# SPDX-License-Identifier: LGPL-2.1-or-later
"""Folding a feature dialog's seldom-used options under "More" (design 1.5).

The dialogs are FreeCAD's own forms, which lay every option out at once. The card shows the
few lines a feature usually needs; the rows named in FOLDS are hidden until the user opens
"More", and the choice is remembered per dialog in the user's settings.

A form shows and hides its own rows as its modes change. The fold never touches that: a folded
row keeps the visibility its form gave it and is squeezed to no height instead (and taken out of
the Tab order), so every show and hide of the form still lands, and opening the fold shows
exactly what the form wants shown."""

from PySide6 import QtCore, QtWidgets

from . import util

# the form's top widget name -> the rows that fold away. "@name": the whole box of that form
PREVIEW = "@PartDesignGui__TaskPreviewParameters"
FOLDS = {
    "PartDesignGui__TaskPadPocketParameters": ["line", "groupBox", PREVIEW],
    "PartDesignGui__TaskRevolutionParameters": ["line", "checkBoxUpdateView", PREVIEW],
    "TaskHoleParameters": ["ThreadGroupBox", PREVIEW],
    "PartDesignGui__TaskHelixParameters": [
        "labelConeAngle",
        "coneAngle",
        "labelGrowth",
        "growth",
        "checkBoxOutside",
        "line",
        "checkBoxUpdateView",
        PREVIEW,
    ],
    "PartDesignGui__TaskLoftParameters": ["groupConnections", "line", "checkBoxUpdateView", PREVIEW],
    "PartDesignGui__TaskPipeParameters": [PREVIEW],
    "PartDesignGui__TaskFilletParameters": [PREVIEW],
    "PartDesignGui__TaskChamferParameters": [PREVIEW],
}


def _box_of(panel, form):
    """The task box (the direct child of the panel's column of boxes) a form sits in."""
    w = form
    while w is not None and w is not panel:
        parent = w.parentWidget()
        if parent is not None and parent.parentWidget() is not None and parent.parentWidget().objectName() == "qt_scrollarea_viewport":
            return w
        w = parent
    return None


def _headers(panel):
    """The header frames of the dialog's boxes that show a title, top to bottom."""
    out = []
    direct = QtCore.Qt.FindDirectChildrenOnly
    for area in panel.findChildren(QtWidgets.QScrollArea):
        column = area.widget()
        if column is None:
            continue
        for box in column.findChildren(QtWidgets.QWidget, options=direct):
            for frame in box.findChildren(QtWidgets.QFrame, options=direct):
                buttons = frame.findChildren(QtWidgets.QToolButton, options=direct)
                if buttons and buttons[0].text():
                    out.append((box.y(), frame, buttons[0].text()))
        break
    out.sort(key=lambda t: t[0])
    return out


def tidy(panel):
    """Called while a dialog shows. Returns the dialog's title: the first box's header, which
    the card shows on its own top edge instead. Pick lists get the height of what they hold."""
    title = ""
    for _y, frame, text in _headers(panel):
        title = text.replace("&", "")
        if not frame.isHidden():
            frame.hide()
        break
    for lw in panel.findChildren(QtWidgets.QListWidget, "entries"):
        rows = max(1, min(lw.count(), 6))
        row = lw.sizeHintForRow(0) if lw.count() else lw.fontMetrics().height() + 6
        height = rows * max(row, 18) + 2 * lw.frameWidth() + 4
        if lw.maximumHeight() != height:
            lw.setMinimumHeight(height)
            lw.setMaximumHeight(height)
    return title




class Fold(QtCore.QObject):
    """The "More" button of the card and the rows it folds, for the dialog now shown."""

    def __init__(self, card):
        super().__init__(card)
        self.card = card
        self.panel = None
        self.key = ""
        self.rows = []
        self._squeezed = {}  # row -> (minimum height, maximum height, [(widget, focus policy)])
        self.button = QtWidgets.QToolButton(card.body)
        self.button.setObjectName("ShellCardMore")
        self.button.setProperty("class", "ShellFlat")
        self.button.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        self.button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.button.clicked.connect(util.guarded(lambda _c=False: self.toggle()))
        self.button.hide()
        card.body_layout.addWidget(self.button)

    def folded(self):
        return bool(self.key) and not util.prefs("CardMore").GetBool(self.key, False)

    def extra(self):
        """The height the button adds to the card."""
        return self.button.sizeHint().height() if not self.button.isHidden() else 0

    def detach(self):
        for row in list(self._squeezed):
            self._release(row)
        self._squeezed = {}
        self.panel, self.key, self.rows = None, "", []
        self.button.hide()

    def _squeeze(self, row):
        if row in self._squeezed or not util.alive(row):
            return
        focus = []
        for w in [row] + row.findChildren(QtWidgets.QWidget):
            if w.focusPolicy() != QtCore.Qt.NoFocus:
                focus.append((w, w.focusPolicy()))
                w.setFocusPolicy(QtCore.Qt.NoFocus)
        self._squeezed[row] = (row.minimumHeight(), row.maximumHeight(), focus)
        row.setMinimumHeight(0)
        row.setMaximumHeight(0)

    def _release(self, row):
        state = self._squeezed.pop(row, None)
        if state is None or not util.alive(row):
            return
        low, high, focus = state
        row.setMaximumHeight(high)
        row.setMinimumHeight(low)
        for w, policy in focus:
            if util.alive(w):
                w.setFocusPolicy(policy)

    def attach(self, panel):
        """Take the dialog page now shown (None: no dialog)."""
        if panel is not None and panel is self.panel and util.alive(panel) and all(util.alive(r) for r in self.rows):
            return
        self.detach()
        if panel is None or not util.alive(panel):
            return
        for key, names in FOLDS.items():
            form = panel.findChild(QtWidgets.QWidget, key)
            if form is None:
                continue
            rows = []
            for name in names:  # under the form only: other boxes of the dialog reuse names
                if name.startswith("@"):
                    other = panel.findChild(QtWidgets.QWidget, name[1:])
                    box = _box_of(panel, other) if other is not None else None
                    if box is not None:
                        if not box.objectName():
                            box.setObjectName("box_" + name[1:])
                        rows.append(box)
                    continue
                rows.extend(form.findChildren(QtWidgets.QWidget, name))
            if not rows:
                continue
            self.panel, self.key, self.rows = panel, key, rows
            self.button.show()
            self.apply()
            return

    @util.guarded
    def apply(self):
        folded = self.folded()
        for row in self.rows:
            if not util.alive(row):
                continue
            if folded:
                self._squeeze(row)
            else:
                self._release(row)
        self.button.setText(("▸ " + util.tr("More")) if folded else ("▾ " + util.tr("Less")))
        self.button.setToolTip(
            util.tr("Show the options used less often") if folded else util.tr("Fold the options used less often")
        )

    def toggle(self):
        if not self.key:
            return
        p = util.prefs("CardMore")
        p.SetBool(self.key, not p.GetBool(self.key, False))
        self.apply()
        self.card.fit()
        QtCore.QTimer.singleShot(0, util.guarded(self.card.fit))  # once the layout has the new heights
