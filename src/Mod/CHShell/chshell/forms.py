# SPDX-License-Identifier: LGPL-2.1-or-later
"""Card forms: the layout of a feature dialog in the shell's card (design 1.5).

FreeCAD's dialogs come as `.ui` forms that lay every option out at once, inside titled boxes.
The card shows a form the way Onshape's does: what a feature always needs as plain rows, an
option behind a check box whose controls appear when it is ticked (a *gate*), and what is seldom
used under "More".

A dialog's layout is a *spec*: a list of rows that name the dialog's own widgets (by object
name). When the dialog opens, `Form` moves those widgets into one column of rows at the top of
the dialog. The widgets stay the dialog's: their signals, their bindings to properties and every
`setVisible`/`setEnabled` the dialog's code does keep working, because the code holds pointers
and not positions. What makes that safe:

- A row is shown exactly when its fields would have been shown in the dialog's own layout: a
  field counts as shown while neither it nor any of the containers it used to sit in is hidden
  (those containers are watched). So a dialog that hides a group box to hide its three fields
  still hides the three rows.
- Nothing is lost: a control of the dialog that no row places is listed in `Form.unplaced`,
  logged, and its box is shown under "More" as the dialog made it.
- A gate never invents a value: unticking writes the "off" value through the field, as typing
  it would, and ticking it again puts back what the field held. A gate opens ticked when the
  field's value is not the off value.

- The dialog gets its widgets back before it goes: `Form.release` returns every moved widget to
  the parent it came from when the page leaves the task view, so the dialog and its widgets are
  destroyed in the order they always were.

Specs are registered with `spec(key, *items)` (the files of `chshell/formspecs`); `key` is the
object name of the dialog's form widget (uic writes a class name as
`PartDesignGui__TaskPadPocketParameters`). A widget name is looked up under the whole dialog
page; `Class/name` looks under the widget named `Class`; a leading `?` marks a widget that only
some variants of the dialog have.
"""

import os

import FreeCAD as App
from PySide6 import QtCore, QtGui, QtWidgets

from . import util

SPECS = {}
# lists as tall as what they hold (up to six rows): a pick field's, a studio fillet's picks, the
# parts a result merges with
FITTED_LISTS = (
    "entries",
    "studioPicks",
    "partsList",
    "studioScopeList",
    "studioMirrorSourceList",
    "mergeList",
    "studioTargetList",
    "studioToolList",
    "listWidgetBodies",
    "listWidgetReferences",
    "featureList",  # the mate dialog's connectors
    "patternSeedsList",  # an instance pattern's instances
)
LABEL_SHARE = 40  # the label column's share of the row width, in percent
ROW_SPACING = 4
INDENT = 14
INPUTS = (
    QtWidgets.QAbstractSpinBox,
    QtWidgets.QComboBox,
    QtWidgets.QAbstractButton,
    QtWidgets.QLineEdit,
    QtWidgets.QAbstractItemView,
    QtWidgets.QAbstractSlider,
    QtWidgets.QPlainTextEdit,
    QtWidgets.QTextEdit,
)


# ----------------------------------------------------------------------------------- the spec
class Item:
    """One entry of a spec."""

    kind = ""


class row(Item):
    """`label` and the fields beside it. `label`: the name of the dialog's own label (its text
    and its retranslation stay the dialog's), a literal text written as `"=Depth"`, or "" for a
    row without a label. `fields`: widget names, laid out left to right; the first one that can
    grow takes the room."""

    kind = "row"

    def __init__(self, label, *fields, tip=""):
        self.label, self.fields, self.tip = label, fields, tip


class block(Item):
    """A widget that takes the whole width: a pick list, a table, a sub-form, a check box."""

    kind = "block"

    def __init__(self, name, label=""):
        self.name, self.label = name, label


class choice(Item):
    """A short enumeration as a strip of buttons, one per entry of the dialog's own combo box
    (Result: New, Add, Remove, Intersect). The combo box stays where it is and stays the
    control: a click sets its index as picking the entry would, and the strip follows its
    index, its entries and which of them are enabled."""

    kind = "choice"

    def __init__(self, label, combo):
        self.label, self.combo = label, combo


class rest(Item):
    """The box of the dialog that holds the named widget, placed here whole, as the dialog made
    it: for a box whose content the dialog builds as it goes (the list of parts a result can
    merge with). What rows above took out of it is gone from it; a `choice` leaves nothing of
    its combo box behind."""

    kind = "rest"

    def __init__(self, name):
        self.name = name


class gate(Item):
    """A check box and the rows that show while it is ticked.

    `check`: the name of the dialog's own check box (the dialog gives it its meaning; the rows
    below simply follow it), or a literal `"=Draft"` for a check box the form adds. An added
    check box needs `field` (the name of the field that carries the option) and `off` (the value
    that means the option is off): see the module text for what ticking and unticking do.
    `also`: names of fields the "off" value overwrites as a side effect (a direction's vector,
    rewritten when the normal is chosen): an untick keeps their values with the field's, and
    the next tick puts them back after it."""

    kind = "gate"

    def __init__(self, check, *items, field="", off=0, name="", also=()):
        self.check, self.items, self.field, self.off, self.name = check, items, field, off, name
        self.also = tuple(also)


class more(Item):
    """The rows folded under "More".

    `unless`: {field name: its value when the option is not in use, or a tuple of such values}. A fold that hides an option
    in use would hide what the feature does: while one of these fields, shown by its dialog,
    holds another value, the fold opens with the dialog, and folded by hand it is marked."""

    kind = "more"

    def __init__(self, *items, unless=None):
        self.items, self.unless = items, dict(unless or {})


class drop(Item):
    """Widgets the card never shows (a rule line, a control the card replaces). They are
    squeezed, not hidden: the dialog's own show and hide of them still land."""

    kind = "drop"

    def __init__(self, *names):
        self.names = names


class keep(Item):
    """Boxes of the dialog left below the form as the dialog made them (named by a widget
    inside them)."""

    kind = "keep"

    def __init__(self, *names):
        self.names = names


FOLDED_SEEN = {}  # form key: the labels its forms folded away (for the audit of the specs)


def spec(key, *items):
    SPECS[key] = list(items)


# ------------------------------------------------------------------------------ value access
def value_of(widget):
    """The value a field holds, for a gate: a number, a bool, an index or a text."""
    if isinstance(widget, QtWidgets.QAbstractButton):
        return bool(widget.isChecked())
    if isinstance(widget, QtWidgets.QComboBox):
        return int(widget.currentIndex())
    raw = widget.property("rawValue")  # Gui::QuantitySpinBox
    if raw is not None:
        return float(raw)
    if _unsigned(widget):
        return int(widget.property("value"))
    if isinstance(widget, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox)):
        return widget.value()
    value = widget.property("value")
    if value is not None:
        return value
    if isinstance(widget, QtWidgets.QLineEdit):
        return widget.text()
    picks = widget if isinstance(widget, QtWidgets.QListWidget) else util.descendant(widget, QtWidgets.QListWidget, "entries")
    if picks is not None:
        return picks.count()  # a pick field: how many it holds
    return None


def set_value(widget, value):
    """Write a value the way the user's own edit would: through the widget, so the dialog's
    handler runs."""
    if isinstance(widget, QtWidgets.QAbstractButton):
        if bool(widget.isChecked()) != bool(value):
            widget.click()
        return
    if isinstance(widget, QtWidgets.QComboBox):
        if not 0 <= int(value) < widget.count():
            return False  # an entry gone since (the list was refilled): nothing is chosen
        if widget.currentIndex() != int(value):
            widget.setCurrentIndex(int(value))
            if widget.currentIndex() != int(value):
                return False  # a handler refused the entry
            widget.activated.emit(int(value))
            widget.textActivated.emit(widget.currentText())
        return
    if widget.property("rawValue") is not None:
        widget.setProperty("rawValue", float(value))
        return
    if _unsigned(widget):
        widget.setProperty("value", int(value))
        return
    if isinstance(widget, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox)):
        widget.setValue(value)
        return
    if isinstance(widget, QtWidgets.QLineEdit):
        widget.setText(str(value))
        widget.editingFinished.emit()
        return
    widget.setProperty("value", value)


def _unsigned(widget):
    """Gui::UIntSpinBox keeps its number shifted inside QSpinBox: only its property is the number."""
    return widget.metaObject().className() == "Gui::UIntSpinBox"


def _name(widget):
    return widget.objectName() or "(a %s without a name)" % widget.metaObject().className()


def _same(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return a == b


# ----------------------------------------------------------------------------------- the rows
class _Strip(QtWidgets.QWidget):
    """The buttons of a `choice`."""

    def __init__(self, combo, parent):
        super().__init__(parent)
        self.combo = combo
        self.setObjectName("strip_" + combo.objectName())
        self.lay = QtWidgets.QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.buttons = []
        self.sync = util.Later(self._sync, self, 0)
        combo.currentIndexChanged.connect(util.guarded(lambda *_a: self._sync()))
        model = combo.model()
        for signal in (model.dataChanged, model.rowsInserted, model.rowsRemoved, model.modelReset):
            signal.connect(util.guarded(lambda *_a: self.sync()))
        combo.installEventFilter(self)
        self._sync()

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.EnabledChange:
            self.sync()
        return False

    def _enabled(self, index):
        model = self.combo.model()
        return bool(model.flags(model.index(index, self.combo.modelColumn())) & QtCore.Qt.ItemIsEnabled)

    def _sync(self):
        combo = self.combo
        if not util.alive(combo):
            return
        # a dialog that fills its box again (clear, then add) keeps the same buttons
        while len(self.buttons) < combo.count():
            b = QtWidgets.QToolButton(self)
            b.setProperty("class", "CardFormChoice")
            b.setCheckable(True)
            b.setAutoExclusive(False)
            b.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            b.clicked.connect(util.guarded(lambda _c=False, n=len(self.buttons): self._pick(n)))
            self.lay.addWidget(b, 1)
            self.buttons.append(b)
        for i, b in enumerate(self.buttons):
            b.setVisible(i < combo.count())
        for i, b in enumerate(self.buttons[: combo.count()]):
            b.setObjectName("%s_%d" % (self.objectName(), i))
            b.setText(combo.itemText(i))
            tip = combo.itemData(i, QtCore.Qt.ToolTipRole)
            b.setToolTip(tip if isinstance(tip, str) else "")
            b.setEnabled(self._enabled(i) and combo.isEnabled())
            b.setChecked(i == combo.currentIndex())
            place = "first" if i == 0 else ("last" if i == combo.count() - 1 else "mid")
            if b.property("place") != place:
                b.setProperty("place", place)
                b.style().unpolish(b)
                b.style().polish(b)

    def _pick(self, index):
        if index != self.combo.currentIndex():
            set_value(self.combo, index)
        self._sync()


class _Flip(QtWidgets.QToolButton):
    """A small arrow button for a check box of the dialog that turns a direction around (a
    field written as `flip:checkBoxReversed`). The check box stays the control: a click clicks
    it, and the button follows its state, its text (as the tip) and whether it is enabled."""

    def __init__(self, check, parent):
        super().__init__(parent)
        self.check = check
        self.setObjectName("flip_" + check.objectName())
        self.setProperty("class", "CardFormFlip")
        self.setCheckable(True)
        self.setText("\u21c4")
        self.setFocusPolicy(QtCore.Qt.TabFocus)
        self.clicked.connect(util.guarded(lambda _c=False: self._click()))
        check.toggled.connect(util.guarded(lambda *_a: self.sync()))
        check.installEventFilter(self)
        self.sync()

    def _click(self):
        if util.alive(self.check):
            self.check.click()
        self.sync()

    def sync(self):
        if util.alive(self.check):
            self.setChecked(self.check.isChecked())
            self.setEnabled(self.check.isEnabled())
            # the check box's words are the arrow's name; its own tip explains them
            name, tip = self.check.text().replace("&", ""), self.check.toolTip()
            self.setToolTip(name + "\n" + tip if tip and tip != name else name)
            self.setAccessibleName(name)

    def eventFilter(self, obj, event):
        if event.type() in (QtCore.QEvent.EnabledChange, QtCore.QEvent.LanguageChange):
            self.sync()
        return False


def _blank(widget):
    """A plain label of the dialog that says nothing now (a status line between messages)."""
    return type(widget) is QtWidgets.QLabel and not widget.text() and widget.pixmap().isNull()


class _Row(QtWidgets.QWidget):
    """One line of the form. Shown while one of its fields is (see the module text)."""

    def __init__(self, form, parent):
        super().__init__(parent)
        self.form = form
        self.fields = []  # the widgets whose visibility decides the row's
        self.label = None  # the label on the row's left (a block's caption above it), if any
        self.cells = []  # (holder, field): a field beside others shows as its dialog shows it
        self.gated = True  # False while a gate above it is unticked
        self.lay = QtWidgets.QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)

    def wanted(self):
        return self.gated and any(self.form.shown(w) for w in self.fields)

    def refresh(self):
        # for PartDesignGui::ReferenceField::coversProperty: the row stands for the containers
        # the field sat in; a fold or an unticked gate above the row is not the dialog's hide
        for cell, field in self.cells:
            want = self.form.shown(field)
            if cell.isHidden() == want:
                cell.setVisible(want)
            able = self.form.able(field)
            if cell.isEnabled() != able:
                cell.setEnabled(able)
        if not self.cells and self.fields:
            # a block, a gate's check box: the row is as live as the container its widget left
            able = all(self.form.able(w) for w in self.fields)
            if self.isEnabled() != able:
                self.setEnabled(able)
        shows = any(self.form.shown(w) for w in self.fields)
        if self.property("cardFormRow") != shows:
            self.setProperty("cardFormRow", shows)
        want = self.gated and shows
        if self.isHidden() == want:
            self.setVisible(want)
            return True
        return False


class _Group(QtWidgets.QWidget):
    """A column of rows: the form itself, a gate's rows, the "More" fold."""

    def __init__(self, parent, indent=0):
        super().__init__(parent)
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(indent, 0, 0, 0)
        self.lay.setSpacing(ROW_SPACING)
        self.rows = []
        self.groups = []
        self.open = True

    def any_wanted(self):
        return any(r.wanted() for r in self.rows) or any(g.open and g.any_wanted() for g in self.groups)


class _Gate:
    def __init__(self, form, item, check, group, field, added):
        self.form, self.item, self.check, self.group = form, item, check, group
        self.field, self.added = field, added
        self.held = None
        self.held_also = []  # (field, value) of the gate's `also` fields at the untick
        self.held_text = None  # a combo's entry text at the untick: the same index may name another entry later
        self.seen = None  # the field's value at the last poll

    def ticked(self):
        # a check box its dialog hides gates nothing: the rows show as their fields do
        if not self.added and not self.form.shown(self.check):
            return True
        return bool(self.check.isChecked())

    def follow(self):
        """An added gate's tick follows a value changed from outside (undo, an expression)."""
        if not self.added or self.field is None or not util.alive(self.field):
            return
        value = value_of(self.field)
        if self.seen is not None and not _same(value, self.seen):
            self.check.setChecked(not _same(value, self.item.off))
            # the user (or an undo) set it since: what an untick kept is no longer theirs
            self.held, self.held_also = None, []
        self.seen = value

    def apply(self):
        on = self.ticked()
        self.group.open = on
        for r in self.form.rows_under(self.group):
            r.gated = on
        # rows under a check box their dialog hides stand as rows of their own
        left = INDENT if (self.added or self.form.shown(self.check)) else 0
        if self.group.lay.contentsMargins().left() != left:
            self.group.lay.setContentsMargins(left, 0, 0, 0)


class _Watcher(QtCore.QObject):
    """Tells the form when a watched widget is shown or hidden by its dialog."""

    def __init__(self, form):
        super().__init__(form.host)
        self.form = form

    def eventFilter(self, obj, event):
        t = event.type()
        if t == QtCore.QEvent.ShowToParent or t == QtCore.QEvent.HideToParent:
            self.form.changed()
        elif t == QtCore.QEvent.EnabledChange and obj in self.form._holders:
            self.form.changed()  # a container the dialog greys: the rows that came from it follow
        elif t == QtCore.QEvent.LayoutRequest and obj in self.form._rest_boxes:
            self.form.fit_rest()
        return False


class Form:
    """A dialog page laid out by its spec. Made by `attach`, dropped with the page."""

    def __init__(self, panel, key, roots, items):
        self.panel, self.key, self.roots, self.items = panel, key, list(roots), items
        self.rows = []
        self.gates = []
        self.unplaced = []
        self.missing = []
        self.faults = []  # what is wrong with the spec itself
        self._strips = []
        self._flips = []
        self._labels = set()  # the labels the folded boxes showed when the form was made
        self.folded_labels = []  # their names: shown by the dialog, placed nowhere, not dropped
        self.more_group = None
        self.more_button = None
        self._unless = {}  # "More": field name -> its value when the option is not in use
        self._holders = set()  # the containers moved widgets came from (and theirs)
        self._in_use = False
        self._chains = {}  # field -> the containers it sat in, innermost first
        self._origin = {}  # moved widget -> the parent it came from
        self._squeezed = {}
        self._placed = set()
        self._dropped = set()
        self._kept = set()
        self._boxes = set()
        self._order = []  # the fields in reading order, for Tab
        self._mirrors = []  # (the form's button, the dialog's check box it stands for)
        self._spacing = None  # the column's own spacing, put back by release
        self._rest = []  # (a box placed whole, its row)
        self._undo = []  # (widget, what puts it back as its dialog made it)
        self._rest_boxes = set()
        self._polls = 0
        self.released = False
        self._ticks = None
        self._blanks = None
        self._busy = False
        self._pending = False
        self.column = self._column()
        self.host = QtWidgets.QWidget(self.column if self.column is not None else panel)
        self.host.setObjectName("CardForm")
        self.host.setProperty("formKey", key)
        self.top = _Group(self.host)
        outer = QtWidgets.QVBoxLayout(self.host)
        outer.setContentsMargins(2, 4, 2, 2)
        outer.setSpacing(ROW_SPACING)
        outer.addWidget(self.top)
        self.watcher = _Watcher(self)
        self._busy = True  # one refresh at the end, not one per moved widget
        # a pick field the dialog armed when it opened is armed after the move too (a widget
        # that changes its parent is hidden for a moment, and a hidden field disarms)
        armed = [w for w in util.descendants(panel, QtWidgets.QWidget) if w.property("armed") is True]
        try:
            self._build(self.items, self.top)
            self._finish()
        except Exception:
            # a spec that fails leaves the dialog as it came
            self._busy = False
            self.release()
            raise
        self._busy = False
        self._pending = False
        if self.more_group is not None and self._unless:
            # an option in use is never folded away when the dialog opens (the user's own fold,
            # kept in the settings, is for the options at rest)
            self._in_use = self.more_in_use()
            if self._in_use and not self.more_group.open:
                self.more_group.open = True
            self._more_text()
        self.refresh()
        for w in armed[:1]:
            if util.alive(w) and w.property("armed") is False and w.isVisible():
                w.setProperty("armed", True)

    # -- finding things ------------------------------------------------------------------
    def _column(self):
        """The column of boxes of the dialog page (the scroll area's widget)."""
        for area in util.descendants(self.panel, QtWidgets.QScrollArea):
            inner = area.widget()
            if inner is not None and inner.layout() is not None:
                return inner
        return None

    def find(self, name):
        """The dialog's widget of that name; `Class/name` looks under the widget `Class`."""
        name = name.lstrip("?")
        scope = self.panel
        if "/" in name:
            head, name = name.split("/", 1)
            scope = util.descendant(self.panel, QtWidgets.QWidget, head)
            if scope is None:
                return None
        found = util.descendants(scope, QtWidgets.QWidget, name)
        if not found:
            # a widget without a name is written as its class, the way uic names one
            # (SketcherGui__TaskSketcherTool)
            found = [
                w
                for w in util.descendants(scope, QtWidgets.QWidget)
                if not w.objectName() and w.metaObject().className().replace("::", "__") == name
            ]
        if not found:
            return None
        # a spec's own dialog first, then the first on the page
        for w in found:
            if any(root.isAncestorOf(w) for root in self.roots):
                return w
        return found[0]

    def _box_of(self, widget):
        """The box of the dialog (a direct child of the column) a widget sits in."""
        w = widget
        while w is not None and w.parentWidget() is not self.column:
            w = w.parentWidget()
        return w

    # -- visibility ----------------------------------------------------------------------
    def shown(self, widget):
        """Would the dialog's own layout show this widget?"""
        if not util.alive(widget) or widget.isHidden():
            return False
        if _blank(widget):
            return False  # a message line with no message takes no room
        for a in self._chains.get(widget, ()):
            if util.alive(a) and a.isHidden():
                return False
        return True

    def able(self, widget):
        """Would the dialog's own layout have this widget live? A dialog greys a group of fields
        through their container (a follower's own fields, an offset group while not attached):
        a field taken out of it is as live as the container is."""
        chain = self._chains.get(widget)
        if chain and util.alive(chain[0]):
            return chain[0].isEnabled()
        return True

    def _watch(self, widget):
        chain = []
        a = widget.parentWidget()
        while a is not None and a is not self.column and a is not self.panel:
            chain.append(a)
            a = a.parentWidget()
        self._chains[widget] = chain
        self._holders.update(chain)
        for w in [widget] + chain:
            w.installEventFilter(self.watcher)

    def changed(self):
        """A watched widget was shown or hidden: the rows follow now, the card's size after."""
        if self._busy:
            self._pending = True
            return
        self.refresh()

    def fit_rest(self):
        """A box placed whole is as tall as what it holds now."""
        changed = False
        for box, _r in self._rest:
            if util.alive(box) and box.layout() is not None:
                lay = box.layout()
                if lay.hasHeightForWidth() and box.width() > 0:
                    want = max(0, lay.heightForWidth(box.width()))
                else:
                    want = max(0, lay.sizeHint().height())
                if box.maximumHeight() != want:
                    box.setMaximumHeight(want)
                    changed = True
        if changed:
            fit_later()

    def poll(self):
        """Called a few times a second while the card shows: a dialog can tick a check box
        with its signals blocked, and add controls to a box long after it opened."""
        for g in self.gates:
            g.follow()
        for mirror in self._strips + self._flips:
            if util.alive(mirror):
                mirror.sync()
        ticks = [g.ticked() for g in self.gates]
        blanks = [_blank(w) for w in self._chains if util.alive(w)]
        if ticks != self._ticks or blanks != self._blanks:
            self._blanks = blanks
            self.refresh()
        if self.more_group is not None and self._unless:
            in_use = self.more_in_use()
            if in_use != self._in_use:
                self._in_use = in_use
                self._more_text()
        self.fit_rest()
        self._polls += 1
        if self._polls % 4 == 0:  # once a second is soon enough for a control added later
            self._late()

    def _late(self):
        """A control the dialog added to a box the form had folded away shows under "More"."""
        if not self.alive():
            return
        self._placed = {w for w in self._placed if util.alive(w)}
        self._dropped = {w for w in self._dropped if util.alive(w)}
        for box in [b for b in self._squeezed if b in self._boxes]:
            if not util.alive(box):
                continue
            late = self._left_in(box) + [n for n in self._notes_in(box) if n not in self._labels]
            if not late:
                continue
            names = sorted({_name(w) for w in late})
            self.unplaced = sorted(set(self.unplaced) | set(names))
            App.Console.PrintWarning("chshell.forms: %s: added later, not placed: %s\n" % (self.key, ", ".join(names)))
            self._unsqueeze(box)
            if self.more_group is None:
                self._build_more(more(), self.top)
            r = self._add_row(self.more_group)
            self._take(box, r, 1)
            r.fields.append(box)
            self.refresh()
            fit_later()

    def _unsqueeze(self, w):
        low, high, focus = self._squeezed.pop(w)
        w.setMaximumHeight(high)
        w.setMinimumHeight(low)
        for c, policy in focus:
            if util.alive(c):
                c.setFocusPolicy(policy)

    def rows_under(self, group):
        out = list(group.rows)
        for g in group.groups:
            out.extend(self.rows_under(g))
        return out

    def refresh(self):
        if not self.alive():
            return
        self._busy = True
        try:
            changed = False
            for g in self.gates:
                g.apply()
            self._ticks = [g.ticked() for g in self.gates]
            self._blanks = [_blank(w) for w in self._chains if util.alive(w)]
            for r in self.rows:
                changed = r.refresh() or changed
            for g in self.gates:
                want = g.ticked() and g.group.any_wanted()
                if g.group.isHidden() == want:
                    g.group.setVisible(want)
                    changed = True
            if self.more_group is not None:
                has = self.more_group.any_wanted()
                if self.more_button.isHidden() == has:
                    self.more_button.setVisible(has)
                    changed = True
                want = has and self.more_group.open
                if self.more_group.isHidden() == want:
                    self.more_group.setVisible(want)
                    changed = True
        finally:
            self._busy = False
        if self._pending:
            self._pending = False
            self.refresh()
            return
        if changed:
            fit_later()

    # -- building ------------------------------------------------------------------------
    def _move(self, widget, layout, stretch=0):
        """Move a dialog's widget into a layout of the form, keeping the visibility its dialog
        gave it (a new parent hides a widget; `isHidden` before the move is what counts)."""
        if widget in self._placed or self.host.isAncestorOf(widget):
            self.faults.append("'%s' is placed twice, or after the block that holds it" % widget.objectName())
            App.Console.PrintWarning("chshell.forms: %s: %s\n" % (self.key, self.faults[-1]))
            return False
        hidden = widget.isHidden()
        self._origin.setdefault(widget, widget.parentWidget())
        self._watch(widget)  # before the move: it notes the containers the dialog holds it in
        layout.addWidget(widget, stretch)
        widget.setVisible(not hidden)
        self._placed.add(widget)
        return True

    def _take(self, widget, row, stretch=0):
        self._move(widget, row.lay, stretch)

    def release(self):
        """Give the dialog its widgets back: each to the parent it came from, though not to
        its place in that parent's layout. For a dialog that is about to be destroyed (or
        whose spec failed before the form showed); a form is never taken off a living dialog."""
        self.released = True
        moved, self._origin = self._origin, {}
        for widget, parent in moved.items():
            if util.alive(widget) and parent is not None and util.alive(parent):
                widget.removeEventFilter(self.watcher)
                hidden = widget.isHidden()
                widget.setParent(parent)
                widget.setVisible(not hidden)
        for w, (low, high, focus) in self._squeezed.items():
            if util.alive(w):
                w.setMaximumHeight(high)
                w.setMinimumHeight(low)
                for c, policy in focus:
                    if util.alive(c):
                        c.setFocusPolicy(policy)
        self._squeezed = {}
        undo, self._undo = self._undo, []
        for w, back in undo:
            if util.alive(w):
                back()
        if self._spacing is not None and self.column is not None and util.alive(self.column):
            if self.column.layout() is not None:
                self.column.layout().setSpacing(self._spacing)
        if util.alive(self.host):
            self.host.hide()
            self.host.deleteLater()

    def _label(self, text, row):
        if not text:
            return None
        if text.startswith("="):
            label = QtWidgets.QLabel(util.tr(text[1:]), row)
        else:
            label = self.find(text)
            if label is None or not isinstance(label, QtWidgets.QLabel) or label in self._placed:
                self._missing(text)
                return None
            self._origin.setdefault(label, label.parentWidget())
            label.setParent(row)
            label.show()
            self._placed.add(label)
        label.setProperty("class", "CardFormLabel")
        if not label.toolTip():
            label.setToolTip(label.text().replace("&", ""))  # some labels elide, none wraps for sure
        label.setWordWrap(True)  # a long label takes a second line, it is never cut
        label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        row.lay.addWidget(label, LABEL_SHARE)
        row.label = label
        return label

    def _missing(self, name):
        if name.startswith("?"):
            return
        self.missing.append(name)
        App.Console.PrintWarning("chshell.forms: %s: no widget '%s'\n" % (self.key, name))

    def _add_row(self, group):
        r = _Row(self, group)
        group.lay.addWidget(r)
        group.rows.append(r)
        self.rows.append(r)
        return r

    def _build(self, items, group):
        for item in items:
            if item.kind == "row":
                r = self._add_row(group)
                label = self._label(item.label, r)
                side = QtWidgets.QHBoxLayout()
                side.setContentsMargins(0, 0, 0, 0)
                side.setSpacing(4)
                first = True
                for name in item.fields:
                    if name.startswith("flip:"):
                        check = self.find(name[5:])
                        if check is None:
                            self._missing(name[5:])
                            continue
                        if not isinstance(check, QtWidgets.QAbstractButton):
                            self._missing(name[5:])
                            continue
                        button = _Flip(check, r)
                        side.addWidget(button, 0)
                        self._watch(check)  # stays in its box, squeezed
                        self._placed.add(check)
                        self._dropped.add(check)
                        self._squeeze(check)
                        self._flips.append(button)
                        r.fields.append(check)  # the row shows while the check box would
                        self._order.append(button)
                        continue
                    w = self.find(name)
                    if w is None:
                        self._missing(name)
                        continue
                    grows = not isinstance(w, (QtWidgets.QAbstractButton, QtWidgets.QLabel))
                    cell = QtWidgets.QWidget(r)
                    inner = QtWidgets.QHBoxLayout(cell)
                    inner.setContentsMargins(0, 0, 0, 0)
                    if not self._move(w, inner, 1):
                        cell.deleteLater()
                        continue
                    if isinstance(w, QtWidgets.QComboBox):
                        # a long entry must not widen the cell past its share of the row
                        policy, length = w.sizeAdjustPolicy(), w.minimumContentsLength()
                        w.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
                        w.setMinimumContentsLength(6)
                        self._undo.append((w, lambda c=w, p=policy, n=length: (c.setSizeAdjustPolicy(p), c.setMinimumContentsLength(n))))
                    side.addWidget(cell, 1 if grows and first else 0)
                    r.cells.append((cell, w))
                    first = first and not grows
                    r.fields.append(w)
                    self._order.append(w)
                    if item.tip:
                        w.setToolTip(util.tr(item.tip))
                    if label is not None and isinstance(label, QtWidgets.QLabel) and label.buddy() is None:
                        label.setBuddy(w)
                r.lay.addLayout(side, 100 - LABEL_SHARE if label is not None else 100)
                # an arrow beside a field of several lines (a pick list under its caption) sits at
                # the field's foot, not across its middle
                inputs = (QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox, QtWidgets.QLineEdit, QtWidgets.QAbstractButton)
                if any(not isinstance(f, inputs) for _c, f in r.cells):
                    for i in range(side.count()):
                        button = side.itemAt(i).widget()
                        if isinstance(button, _Flip):
                            side.setAlignment(button, QtCore.Qt.AlignBottom)
            elif item.kind == "block":
                w = self.find(item.name)
                if w is None:
                    self._missing(item.name)
                    continue
                r = self._add_row(group)
                if item.label:
                    r.lay.setDirection(QtWidgets.QBoxLayout.TopToBottom)
                    r.lay.setSpacing(2)
                    caption = self._label(item.label, r)
                    if caption is not None:
                        r.lay.setStretchFactor(caption, 0)  # a caption line, not 40% of the block
                if self._move(w, r.lay, 1):
                    r.fields.append(w)
                    self._order.append(w)
            elif item.kind == "choice":
                combo = self.find(item.combo)
                if combo is None or not isinstance(combo, QtWidgets.QComboBox):
                    self._missing(item.combo)
                    continue
                r = self._add_row(group)
                label = self._label(item.label, r)
                strip = _Strip(combo, r)
                r.lay.addWidget(strip, 100 - LABEL_SHARE if label is not None else 100)
                self._watch(combo)  # stays in its box; the row follows it
                self._placed.add(combo)
                r.fields.append(combo)
                self._order.append(strip)
                r.strip = strip
                self._strips.append(strip)
                # nothing of the combo box stays behind: its own line if it has one, else itself
                holder = combo.parentWidget()
                others = [
                    c
                    for c in util.descendants(holder, QtWidgets.QWidget, direct=True)
                    if c is not combo and not isinstance(c, QtWidgets.QLabel)
                ]
                gone = combo if others or holder is self._box_of(combo) else holder
                self._dropped.add(gone)
                self._squeeze(gone)
            elif item.kind == "rest":
                w = self.find(item.name)
                box = self._box_of(w) if w is not None else None
                if box is None:
                    self._missing(item.name)
                    continue
                if box in self._kept:
                    self.faults.append("the box of '%s' is placed twice" % item.name)
                    continue
                r = self._add_row(group)
                self._kept.add(box)
                self._origin.setdefault(box, box.parentWidget())
                self._rest.append((box, r))
                r.fields.append(box)
                self._chains[box] = []
            elif item.kind == "gate":
                self._build_gate(item, group)
            elif item.kind == "more":
                self._build_more(item, group)
            elif item.kind == "drop":
                for name in item.names:
                    w = self.find(name)
                    if w is not None:
                        self._dropped.add(w)
                        self._squeeze(w)
            elif item.kind == "keep":
                for name in item.names:
                    w = self.find(name)
                    box = self._box_of(w) if w is not None else None
                    if box is not None:
                        self._kept.add(box)

    def _build_gate(self, item, group):
        added = item.check.startswith("=")
        r = self._add_row(group)
        field = self.find(item.field) if item.field else None
        if added:
            check = QtWidgets.QCheckBox(util.tr(item.check[1:]), r)
            check.setObjectName("gate_" + (item.name or item.field or item.check[1:].replace(" ", "")))
            r.lay.addWidget(check, 1)
            if field is None:
                self._missing(item.field or "(a gate needs its field)")
            # the row of an added gate shows while its field would
            r.fields.append(check)
            self._chains[check] = []
        else:
            check = self.find(item.check)
            if check is None or not isinstance(check, QtWidgets.QAbstractButton) or check in self._placed:
                # no such check box in this dialog: the rows show as their fields do
                self._missing(item.check)
                group.rows.remove(r)
                self.rows.remove(r)
                r.setParent(None)
                r.deleteLater()
                self._build(item.items, group)
                return
            self._take(check, r, 1)
            r.fields.append(check)
        self._order.append(check)
        inner = _Group(group, INDENT)
        group.lay.addWidget(inner)
        group.groups.append(inner)
        g = _Gate(self, item, check, inner, field, added)
        self.gates.append(g)
        self._build(item.items, inner)
        if added and field is not None:
            # the gate's own row follows its field: a mode without the field has no gate
            r.fields = [field]
            check.setChecked(not _same(value_of(field), item.off))
            # (a guarded slot is called without the signal's arguments)
            check.clicked.connect(util.guarded(lambda *_a, gate=g: self._gate_clicked(gate, gate.check.isChecked())))
        else:
            check.toggled.connect(util.guarded(lambda *_a: self.changed()))

    def _gate_clicked(self, g, on):
        if g.field is None or not util.alive(g.field):
            return
        if on:
            same_entry = not isinstance(g.field, QtWidgets.QComboBox) or g.field.itemText(int(g.held or 0)) == g.held_text
            if (
                g.held is not None
                and not _same(g.held, g.item.off)
                and same_entry
                and set_value(g.field, g.held) is not False
            ):
                for w, value in g.held_also:
                    if util.alive(w) and not _same(value_of(w), value):
                        set_value(w, value)
            g.held, g.held_also = None, []  # put back once: a later tick finds what is there then
            g.seen = value_of(g.field)  # the gate's own write, not one from outside
            self.refresh()
            g.field.setFocus()
            try:
                g.field.selectAll()
            except Exception:
                pass
        else:
            g.held = value_of(g.field)
            if isinstance(g.field, QtWidgets.QComboBox):
                g.held_text = g.field.itemText(int(g.held))
            g.held_also = [(w, value_of(w)) for w in (self.find(n) for n in g.item.also) if w is not None]
            if not _same(g.held, g.item.off):
                set_value(g.field, g.item.off)
            g.seen = value_of(g.field)  # the gate's own write, not one from outside
            self.refresh()

    def _build_more(self, item, group):
        self._unless.update(item.unless)
        if self.more_group is not None:
            self._build(item.items, self.more_group)
            return
        button = QtWidgets.QToolButton(self.host)
        button.setObjectName("CardFormMore")
        button.setProperty("class", "ShellFlat")
        button.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        button.setFocusPolicy(QtCore.Qt.NoFocus)
        button.clicked.connect(util.guarded(lambda _c=False: self.toggle_more()))
        group.lay.addWidget(button)
        inner = _Group(group)
        group.lay.addWidget(inner)
        group.groups.append(inner)
        self.more_group, self.more_button = inner, button
        inner.open = util.prefs("CardMore").GetBool(self.key, False)
        inner.setVisible(inner.open)  # (a layout shows what is added to it, a turn later)
        self._build(item.items, inner)
        self._more_text()

    def more_in_use(self):
        """Is an option under "More" set to something else than its `unless` value?"""
        for name, quiet in self._unless.items():
            w = self.find(name)
            if w is None or not self.shown(w):
                continue
            rest = quiet if isinstance(quiet, (tuple, list, set, frozenset)) else (quiet,)
            if not any(_same(value_of(w), q) for q in rest):
                return True
        return False

    def _more_text(self):
        folded = not self.more_group.open
        mark = "  ●" if folded and self._in_use else ""
        self.more_button.setText((("▸ " + util.tr("More")) if folded else ("▾ " + util.tr("Less"))) + mark)
        tip = util.tr("Show the options used less often") if folded else util.tr("Fold the options used less often")
        if mark:
            tip += "\n" + util.tr("An option under here is in use")
        self.more_button.setToolTip(tip)

    def toggle_more(self):
        if self.more_group is None:
            return
        self.more_group.open = not self.more_group.open
        util.prefs("CardMore").SetBool(self.key, self.more_group.open)
        self._more_text()
        self.refresh()
        fit_later()

    def more_open(self):
        return self.more_group is not None and self.more_group.open

    # -- what is left of the dialog's own boxes ----------------------------------------------
    def _squeeze(self, w):
        if w in self._squeezed or not util.alive(w):
            return
        focus = []
        for c in [w] + util.descendants(w, QtWidgets.QWidget):
            if c.focusPolicy() != QtCore.Qt.NoFocus:
                focus.append((c, c.focusPolicy()))
                c.setFocusPolicy(QtCore.Qt.NoFocus)
        self._squeezed[w] = (w.minimumHeight(), w.maximumHeight(), focus)
        w.setMinimumHeight(0)
        w.setMaximumHeight(0)
        wide = w.minimumWidth()
        if wide:  # nothing of it shows: it must not hold the column wider than the card
            w.setMinimumWidth(0)
            self._undo.append((w, lambda c=w, n=wide: c.setMinimumWidth(n)))

    def _notes_in(self, box):
        """The labels with a text that a folded box shows: a note or a warning a dialog shows
        later must not stay folded away."""
        out = []
        for w in util.descendants(box, QtWidgets.QLabel):
            if w in self._placed or w.isHidden() or not w.text().strip():
                continue
            if any(d is w or d.isAncestorOf(w) for d in self._dropped):
                continue
            a, hidden = w.parentWidget(), w.isWindow()
            while a is not None and a is not box:
                # (a window of its own, a menu or a question box, is not in the box)
                if a.isHidden() or isinstance(a, INPUTS) or a.isWindow():
                    hidden = True
                    break
                a = a.parentWidget()
            if not hidden:
                out.append(w)
        return out

    def _left_in(self, box):
        """The controls of a box that no row placed and the dialog shows."""
        out = []
        for w in util.descendants(box, QtWidgets.QWidget):
            if not isinstance(w, INPUTS) or w in self._placed or w.isHidden():
                continue
            if any(d is w or d.isAncestorOf(w) for d in self._dropped):
                continue
            if any(p.isAncestorOf(w) for p in self._placed):
                continue
            if w.objectName().startswith("qt_") or isinstance(w, QtWidgets.QScrollBar):
                continue  # a spin box's line edit, a scroll area's bars
            if w.metaObject().className().startswith("QSint::") or w.objectName().startswith("FreeCAD-CH rename"):
                continue  # the box's own header: its title and the rename controls
            a, internal = w.parentWidget(), w.isWindow()
            while a is not None and a is not box:
                if isinstance(a, INPUTS) or a.isHidden() or a.isWindow():
                    internal = True
                    break
                a = a.parentWidget()
            if not internal:
                out.append(w)
        return out

    def _finish(self):
        column = self.column
        if column is None or column.layout() is None:
            return
        boxes = [
            b
            for b in util.descendants(column, QtWidgets.QWidget, direct=True)
            if b is not self.host
        ]
        column.layout().insertWidget(0, self.host)
        self.host.show()
        # the squeezed boxes must not leave their gaps behind
        self._spacing = column.layout().spacing()
        column.layout().setSpacing(0)
        self._boxes = set(boxes)
        self._rest_boxes = {box for box, _r in self._rest}
        for box, r in self._rest:
            hidden = box.isHidden()
            r.lay.addWidget(box, 1)
            box.setVisible(not hidden)
            self._placed.add(box)
            # the box's frame and header go: its content sits in the form's column like any row
            # (a box asks for 65 pixels at least, whatever it holds)
            frames = util.descendants(box, QtWidgets.QFrame, direct=True)
            low, high = box.minimumHeight(), box.maximumHeight()
            box.setMinimumHeight(0)
            self._undo.append((box, lambda b=box, h=low, m=high: (b.setMinimumHeight(h), b.setMaximumHeight(m))))
            box.installEventFilter(self.watcher)
            for frame in frames:
                titled = util.descendants(frame, QtWidgets.QToolButton, direct=True)
                if titled and not frame.isHidden():
                    frame.hide()
                    self._undo.append((frame, frame.show))
            for holder in [box] + [f for f in frames if f.layout() is not None]:
                if holder.layout() is not None:
                    holder.layout().setContentsMargins(0, 0, 0, 0)
                    holder.layout().setSpacing(min(max(holder.layout().spacing(), 0), ROW_SPACING))
            # the dialog's own form widget inside the box: its margins would push the content
            # in from the column's edges (and past the card's right edge)
            for frame in frames:
                for inner in util.descendants(frame, QtWidgets.QWidget, direct=True):
                    lay = inner.layout()
                    if lay is not None and not isinstance(inner, QtWidgets.QAbstractButton):
                        m = lay.contentsMargins()
                        lay.setContentsMargins(0, 0, 0, 0)
                        self._undo.append((inner, lambda l=lay, m=m: l.setContentsMargins(m)))
        left = []
        touched = set(self._placed) | set(self._dropped) | {p for p in self._origin.values() if util.alive(p)}
        for box in boxes:
            if box in self._kept:
                continue
            if not any(w is box or box.isAncestorOf(w) for w in touched if util.alive(w)):
                # a box the table took nothing from is not the form's to fold: it stays below
                # as its dialog made it (the References box of a feature with lost references)
                self._kept.add(box)
                continue
            rest = self._left_in(box)
            if rest:
                left.append((box, rest))
            else:
                self._squeeze(box)
        away = []
        for box in boxes:
            notes = self._notes_in(box)
            self._labels.update(notes)
            if box in self._squeezed:
                away += notes
        # a label with a text that its dialog shows and the form folds away with its box: the
        # spec places it (a row's label, a block) or drops it by name, or it is reported
        self.folded_labels = sorted({"%s (%s)" % (_name(w), w.text().strip()[:40]) for w in away})
        FOLDED_SEEN.setdefault(self.key, set()).update(self.folded_labels)
        if left:
            names = sorted({_name(w) for _b, rest in left for w in rest})
            self.unplaced = names
            App.Console.PrintWarning("chshell.forms: %s: not placed: %s\n" % (self.key, ", ".join(names)))
            if self.more_group is None:
                self._build_more(more(), self.top)
            for box, _rest in left:
                r = self._add_row(self.more_group)
                self._take(box, r, 1)
                r.fields.append(box)
        self.fit_rest()
        previous = None
        stops = []
        for w in self._order:
            if not util.alive(w):
                continue
            if w.focusPolicy() & QtCore.Qt.TabFocus:
                stops.append(w)
            else:  # a block: the controls inside it, in their own order
                inner = [c for c in util.descendants(w, QtWidgets.QWidget) if c.focusPolicy() & QtCore.Qt.TabFocus]
                stops.extend(c for c in inner if isinstance(c, INPUTS) and not c.objectName().startswith("qt_"))
        for w in stops:
            if w.window() is not self.panel.window():
                continue  # a block's own popup (a combo box's list) is a window of its own
            if previous is not None:
                QtWidgets.QWidget.setTabOrder(previous, w)
            previous = w

    def alive(self):
        return not self.released and util.alive(self.host) and util.alive(self.panel)


_fit = None
# False: dialogs show as they come (a test compares the two; CHSHELL_FORMS=0 starts that way, to
# tell a dialog's own trouble from the form's)
enabled = os.environ.get("CHSHELL_FORMS", "1") != "0"
_live = []  # the forms of dialog pages still in the task view


def release_gone(task_view):
    """Release the forms whose page left the task view (the card calls this when the task
    view's page changes or goes, which is before the dialog is destroyed)."""
    for form in list(_live):
        gone = not form.alive()
        if not gone and task_view is not None:
            gone = task_view.indexOf(form.panel) < 0
        if gone:
            _live.remove(form)
            try:
                form.release()
            except Exception:
                import traceback

                App.Console.PrintError("chshell.forms: release: %s\n" % traceback.format_exc())


def release_all():
    for form in list(_live):
        _live.remove(form)
        try:
            form.release()
        except Exception:
            import traceback

            App.Console.PrintError("chshell.forms: release: %s\n" % traceback.format_exc())


def form_of(panel):
    for form in _live:
        if form.panel is panel and form.alive():
            return form
    return None


def fit_later():
    """Ask the card to take the form's new height (set by the card)."""
    if _fit is not None:
        _fit()


def attach(panel):
    """Lay the dialog page out by its spec. Returns the Form, or None when no spec knows it."""
    if not enabled or panel is None or not util.alive(panel):
        return None
    known = form_of(panel)
    if known is not None:
        return known
    if panel.property("cardFormNone"):
        return None  # looked at before: no spec, or a spec that failed
    if any(util.alive(h) for h in util.descendants(panel, QtWidgets.QWidget, "CardForm")):
        return None  # a form lost track of (its wrappers went): never a second one on top
    _load_specs()
    # a page can hold several dialogs' boxes (a primitive and its attachment): their specs
    # make one form, in the order of the boxes
    found = []
    for w in util.descendants(panel, QtWidgets.QWidget):
        key = w.objectName()
        if key in SPECS and key not in [k for k, _w in found]:
            found.append((key, w))
    if not found:
        panel.setProperty("cardFormNone", True)
        return None
    keys = "+".join(k for k, _w in found)
    # each spec's rows in the order of the boxes; then what the specs fold under "More", then
    # the rows they put after it (the preview): one fold and one tail for the page
    heads, folds, tails = [], [], []
    for k, _w in found:
        items = SPECS[k]
        at = next((i for i, item in enumerate(items) if item.kind == "more"), len(items))
        heads += items[:at]
        folds += [item for item in items[at:] if item.kind == "more"]
        tails += [item for item in items[at:] if item.kind != "more"]
    items = heads + folds + tails
    try:
        form = Form(panel, keys, [w for _k, w in found], items)
    except Exception:
        import traceback

        App.Console.PrintError("chshell.forms: %s: %s\n" % (keys, traceback.format_exc()))
        panel.setProperty("cardFormNone", True)
        return None
    _live.append(form)
    return form


_loaded = False


def _load_specs():
    """Import the spec files once (each registers its dialogs with `spec`)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        from . import formspecs  # noqa: F401
    except Exception:
        import traceback

        App.Console.PrintError("chshell.forms: specs: %s\n" % traceback.format_exc())


# ------------------------------------------------------------------- dialogs without a spec
def _headers(panel):
    """The header frames of the dialog's boxes that show a title, top to bottom."""
    out = []
    direct = QtCore.Qt.FindDirectChildrenOnly
    for area in util.descendants(panel, QtWidgets.QScrollArea):
        column = area.widget()
        if column is None:
            continue
        for box in util.descendants(column, QtWidgets.QWidget, direct=True):
            for frame in util.descendants(box, QtWidgets.QFrame, direct=True):
                buttons = util.descendants(frame, QtWidgets.QToolButton, direct=True)
                if buttons and buttons[0].text():
                    out.append((box.y(), frame, buttons[0].text(), box))
        break
    out.sort(key=lambda t: t[0])
    return out


GENERIC_TITLES = ("Form", "Dialog", "Widget", "MainWindow")  # Designer's defaults: no title


def inner_title(panel):
    """For a dialog no header names (a Python form without a title): the first window title one
    of its first box's widgets carries (the `.ui` the form loaded, "Joint"), Designer's defaults
    skipped; "" for none. Kept on the box: the card asks four times a second."""
    for area in util.descendants(panel, QtWidgets.QScrollArea):
        column = area.widget()
        if column is None:
            return ""
        boxes = util.descendants(column, QtWidgets.QWidget, direct=True)
        if not boxes:
            return ""
        box = min(boxes, key=lambda w: w.y())
        kept = box.property("chshellInnerTitle")
        if kept is not None:
            return kept
        title = ""
        for w in [box] + util.descendants(box, QtWidgets.QWidget):
            text = w.windowTitle().replace("&", "").strip()
            if text and text not in GENERIC_TITLES:
                title = text
                break
        box.setProperty("chshellInnerTitle", title)
        return title
    return ""


def tidy(panel):
    """Called while a dialog shows. Returns the dialog's title: the first box's header, which
    the card shows on its own top edge instead. Pick lists get the height of what they hold."""
    title = ""
    for _y, frame, text, box in _headers(panel):
        title = text.replace("&", "")
        # The header goes with its fold button: a box folded by its dialog (TechDraw's line
        # decoration with no edges named) is opened first, and the header hides only once the box
        # shows (ops#1447). Gui::TaskView::TaskBox::showGroupBox opens it at its layout's height.
        if box.property("groupVisible") is False:
            QtCore.QMetaObject.invokeMethod(box, "showGroupBox")
        if box.property("groupVisible") is not False and not frame.isHidden():
            frame.hide()
        break
    # one walk for all the names (a walk per name cost the card 2 ms each time it tidied)
    lists = [lw for lw in util.descendants(panel, QtWidgets.QListWidget) if lw.objectName() in FITTED_LISTS]
    for lw in lists:
        rows = max(1, min(lw.count(), 6))
        row = lw.sizeHintForRow(0) if lw.count() else lw.fontMetrics().height() + 6
        height = rows * max(row, 18) + 2 * lw.frameWidth() + 4
        if lw.maximumHeight() != height:
            lw.setMinimumHeight(height)
            lw.setMaximumHeight(height)
    return title
