# SPDX-License-Identifier: LGPL-2.1-or-later
"""What the tests of the card forms share (and what a drive script uses to try a spec).

A test of a dialog's form builds a small designed model, opens the dialog and checks three
things: the form is whole (`problems`), every field still drives its property (`put`, then read
the property), and the form writes nothing by itself (`snapshot` before, OK, `snapshot` after)."""

import re
import time

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtWidgets

from . import forms, util

# not part of "nothing changed": what a recompute writes, and values that print differently
# each time they are read (a material)
COMPUTED = (
    "Part::PropertyPartShape",
    "App::PropertyComplexGeoData",
    "Part::PropertyShapeHistory",
    "App::PropertyMaterial",
    "App::PropertyMaterialList",
    "Materials::PropertyMaterial",
)
ADDRESS = re.compile(r" at (0x)?[0-9A-Fa-f]{8,}>")


def pump(seconds=0.2):
    app = QtWidgets.QApplication.instance()
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_for(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        pump(0.05)
    return bool(condition())


def card():
    import chshell

    return chshell.get().card


def panel():
    """The open dialog's page in the task view, or None."""
    view = Gui.Shell.taskView()
    if view is None or view.currentIndex() <= 0:
        return None
    return view.currentWidget()


def form():
    """The open dialog's form, or None (no dialog, or a dialog without a spec)."""
    c = card()
    c.sync()
    return c.form if c.form is not None and c.form.alive() else None


def widget(name):
    """The open dialog's widget of that object name (also one the form made: `strip_<combo>`,
    `flip_<check box>`, `gate_<name>`)."""
    page = panel()
    found = util.descendant(page, QtWidgets.QWidget, name) if page is not None else None
    if found is None and name.startswith("card"):
        found = util.descendant(card().grip, QtWidgets.QWidget, name)  # a header button: cardOk, cardCancel
    return found


def edit(obj):
    """Open the object's dialog as a double-click on its row does. Returns the form."""
    Gui.ActiveDocument.setEdit(obj.Name)
    wait_for(lambda: panel() is not None)
    pump(0.3)
    return form()


def put(name, value, unseen=False):
    """Set a field as the user's own edit would (the dialog's handler runs): a number for a
    quantity or spin box, a bool for a check box, an index or the entry's text for a combo box
    or a strip, a text for a line edit.

    With a form on the card the field must be one the user can reach now: seen on the card, or
    stood for by its arrow button or its strip (which is then what gets the click). A field the
    card does not show raises AssertionError; `unseen=True` is for a test that means to write a
    control behind the user's back."""
    w = widget(name)
    if w is None:
        raise LookupError("no widget '%s' in the open dialog" % name)
    if form() is not None and not unseen:
        flip, strip = widget("flip_" + name), widget("strip_" + name)
        if flip is not None and shown(flip.objectName()):
            if bool(w.isChecked()) != bool(value):
                flip.click()
            pump(0.25)
            return
        if strip is not None and shown(strip.objectName()):
            w = strip
        elif not shown(name):
            raise AssertionError("'%s' is not on the card now: a user could not set it" % name)
    if isinstance(w, QtWidgets.QComboBox) and isinstance(value, str):
        index = w.findText(value)
        if index < 0:
            raise LookupError("'%s' has no entry '%s'" % (name, value))
        value = index
    strip = getattr(w, "combo", None)
    if strip is not None and hasattr(w, "buttons"):
        if isinstance(value, str):
            value = w.combo.findText(value)
        w.buttons[int(value)].click()
    elif forms.set_value(w, value) is False:
        raise AssertionError("'%s' did not take %r: no such entry, or its dialog refused it" % (name, value))
    pump(0.25)


class written_after_restore:
    """While entered, the abort of `obj`'s document writes `values` into `obj` once it has
    restored the properties, as the feature's own update for a property restored last writes
    others restored before it (the Hole's head type its cut diameter and depth). The order of the
    restore differs by platform: on macOS these values stayed after Cancel (the Mac's final pass
    on fork PR 725)."""

    def __init__(self, obj, **values):
        self.obj, self.values = obj, values

    def __enter__(self):
        App.addDocumentObserver(self)
        return self

    def __exit__(self, *exc):
        App.removeDocumentObserver(self)
        return False

    def slotAbortTransaction(self, doc):
        values, self.values = self.values, {}
        if values and doc is self.obj.Document:
            for name, value in values.items():
                setattr(self.obj, name, value)


def get(name):
    w = widget(name)
    return forms.value_of(w) if w is not None else None


def reveal(w):
    """Scroll the card's page so that the widget is inside it (a tall form scrolls)."""
    page = panel()
    if page is None or w is None or not w.isVisible():
        return
    for area in util.descendants(page, QtWidgets.QScrollArea):
        if area.widget() is not None and area.widget().isAncestorOf(w):
            area.ensureWidgetVisible(w, 0, 4)
            QtWidgets.QApplication.processEvents()
            return


def shown(name):
    """Does the card show this widget now (itself, its row and every fold above it)? A row
    scrolled out of a tall form counts as shown."""
    w = widget(name)
    if w is None or not w.isVisible():
        return False
    reveal(w)
    return not w.visibleRegion().isEmpty()


def unfold():
    """Open the form's "More" for this dialog only (the user's own choice, kept in the settings,
    is not touched)."""
    f = form()
    if f is not None and f.more_group is not None and not f.more_group.open:
        f.more_group.open = True
        f._more_text()
        f.refresh()
        pump(0.25)


def rows():
    """The rows the form shows now, each as the tuple of its fields' names."""
    f = form()
    if f is None:
        return []
    return [tuple(w.objectName() for w in r.fields) for r in f.rows if r.isVisible()]


def labels(names=False):
    """What the user reads beside each field: {the row's first field: its label's text}, for the
    rows the form shows now that have a label of the row's own (a pick field carries its own
    inside it, a check box its text). With `names`, the label's object name instead of its text
    (two rows whose labels read the same: which label sits in which row)."""
    f = form()
    if f is None:
        return {}
    out = {}
    for r in f.rows:
        if r.isVisible() and r.fields and r.label is not None and not r.label.isHidden():
            text = r.label.text().replace("&", "").strip()
            if text:  # (a field that continues the line above it has an empty label)
                out[r.fields[0].objectName()] = r.label.objectName() if names else text
    return out


def press(which):
    """Click the card's own button: "Ok", "Cancel", "Close", "Apply"."""
    for b in card().grip.buttons:
        if b.objectName() == "card" + which:
            b.click()
            pump(0.4)
            return True
    return False


def accept():
    ok = press("Ok")
    wait_for(lambda: panel() is None, 3.0)
    return ok


def cancel():
    ok = press("Cancel") or press("Close")
    wait_for(lambda: panel() is None, 3.0)
    return ok


def problems():
    """What is wrong with the open dialog's form, as a list of sentences (empty: whole)."""
    f = form()
    if f is None:
        return ["the open dialog has no form"]
    out = []
    if f.missing:
        out.append("the spec names widgets the dialog does not have: " + ", ".join(f.missing))
    if f.unplaced:
        out.append("controls of the dialog no row places: " + ", ".join(f.unplaced))
    if f.folded_labels:
        out.append("labels the dialog shows and the form folds away: " + ", ".join(f.folded_labels))
    out.extend(f.faults)
    for mirror in f._flips + f._strips:
        source = mirror.check if hasattr(mirror, "check") else mirror.combo
        if f.shown(source) and source.isEnabled() and not mirror.isVisible():
            out.append("the dialog shows '%s', the form does not" % source.objectName())
    page = f.panel
    if page.visibleRegion().isEmpty():
        return out
    folded = list(f._squeezed)
    for w in util.descendants(page, QtWidgets.QWidget):
        if not isinstance(w, forms.INPUTS) or not w.objectName() or w.objectName().startswith("qt_"):
            continue
        if any(s is w or s.isAncestorOf(w) for s in folded):
            continue  # a control the spec drops, or one a strip or an arrow stands for
        if f.host.isAncestorOf(w) and w.isVisible() and w.height() > 0:
            reveal(w)
            if w.visibleRegion().isEmpty():
                out.append("'%s' is shown by the form but cannot be seen" % w.objectName())
    return out


def snapshot(*objects):
    """Every property the user owns of the objects, as text: equal before and after means the
    dialog wrote nothing."""
    out = {}
    for obj in objects:
        for name in obj.PropertiesList:
            if obj.getTypeIdOfProperty(name) in COMPUTED:
                continue
            try:
                value = getattr(obj, name)
            except Exception:
                continue
            if hasattr(value, "Name") and hasattr(value, "Document"):
                value = value.Name
            elif isinstance(value, (list, tuple)):
                value = [getattr(v, "Name", v) if hasattr(v, "Document") else v for v in value]
            text = repr(value)
            if ADDRESS.search(text):
                continue  # an object that prints as its address, not as its value
            out["%s.%s" % (obj.Name, name)] = text
        out[obj.Name + ".expressions"] = repr(sorted(obj.ExpressionEngine))
    return out


def differences(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


class without_forms:
    """`with without_forms():` dialogs open as they come, with no form. A test of "the form
    writes nothing" compares what a dialog writes with and without its form: some dialogs write
    a default of their own on OK."""

    def __enter__(self):
        self.was, forms.enabled = forms.enabled, False

    def __exit__(self, *_exc):
        forms.enabled = self.was
