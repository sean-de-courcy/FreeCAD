# SPDX-License-Identifier: LGPL-2.1-or-later
"""A Part Studio's configurations in the shell (design S7).

Two pieces, both drawn from PartDesign's configuration calls (`PartDesign.config*`):

- `ConfigBar`: Onshape's bar above the Feature list, one control per input of the studio (a List's
  rows, a Checkbox, a Variable's value box). Choosing a value makes it the active configuration.
  Shown only while the studio has an input.
- `ConfigurationsPage`: the rail's Configurations panel. It hosts PartDesign's table panel
  (`ConfigurationsGui.ConfigurationsPanel`: the inputs as tabs, a row per configuration, a column
  per configured field) and keeps it on the studio the shell shows."""

import json

import FreeCAD as App
from PySide6 import QtCore, QtWidgets

from . import util
from . import context as C

REFUSED = "c0392b"  # the colour of a refused value, as the panel's message uses


def _api():
    import PartDesign
    from PartDesign import ConfigurationsGui

    return PartDesign, ConfigurationsGui


def studio_of(doc_name, studio_name):
    doc = util.doc_of(doc_name)
    if doc is None:
        return None
    return doc.getObject(studio_name) if studio_name else doc


def menu_items(obj):
    """Onshape's configured suppression in a feature's menu: [(label, action, input id)]."""
    try:
        PartDesign, _gui = _api()
        return [(label, action, input_id) for label, action, input_id in PartDesign.configMenuItems(obj)]
    except Exception:
        return []


def run_menu_item(obj, action, input_id):
    _pd, gui = _api()
    gui.fieldAction(obj, "", action, input_id)


class ConfigBar(QtWidgets.QWidget):
    """The active configuration, above the Feature list."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("configBar")
        self.doc_name = ""
        self.studio_name = ""
        self._key = None
        self.form = QtWidgets.QFormLayout(self)
        self.form.setContentsMargins(8, 4, 8, 4)
        self.form.setHorizontalSpacing(8)
        self.form.setVerticalSpacing(3)
        self.form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.hide()

    def set_studio(self, doc_name, studio_name):
        if (doc_name, studio_name) != (self.doc_name, self.studio_name):
            self.doc_name, self.studio_name = doc_name, studio_name
            self._key = None
        self.refresh()

    def studio(self):
        return studio_of(self.doc_name, self.studio_name)

    def _config(self):
        studio = self.studio()
        if studio is None:
            return None
        try:
            PartDesign, _gui = _api()
            return PartDesign.configStudio(studio)
        except Exception:
            return None

    @util.guarded
    def refresh(self):
        """Rebuild the controls when the inputs or the active values changed."""
        cfg = self._config()
        inputs = []
        active = {}
        if cfg is not None and cfg.Inputs:
            try:
                inputs = json.loads(cfg.Inputs).get("inputs", [])
                active = dict(cfg.Active)
            except Exception:
                inputs = []
        key = (self.doc_name, self.studio_name, cfg.Inputs if inputs else "", tuple(sorted(active.items())))
        if key == self._key:
            return
        self._key = key
        while self.form.rowCount():
            # out of the bar now (a lookup by name finds the new control), deleted later
            row = self.form.takeRow(0)
            for item in (row.labelItem, row.fieldItem):
                w = item.widget() if item is not None else None
                if w is not None:
                    w.hide()
                    w.setObjectName("")
                    w.deleteLater()
        if not inputs:
            self.hide()
            return
        _pd, gui = _api()
        studio = self.studio()
        for inp in inputs:
            ident = inp.get("id", "")
            name = inp.get("name", ident)
            kind = inp.get("kind")
            current = gui.activeOf(studio, inp)
            if kind == "list":
                combo = QtWidgets.QComboBox(self)
                combo.setObjectName("configInput_" + ident)
                for row in inp.get("rows", []):
                    combo.addItem(row.get("name", ""), row.get("id", ""))
                combo.setCurrentIndex(max(0, combo.findData(current)))
                combo.activated.connect(
                    util.guarded(lambda index, c=combo, i=ident: self.set_active(i, c.itemData(index)))
                )
                self.form.addRow(name, combo)
            elif kind == "checkbox":
                box = QtWidgets.QCheckBox(name, self)
                box.setObjectName("configInput_" + ident)
                box.setChecked(current == "true")
                box.clicked.connect(
                    # (clicked has a default argument: a guarded slot gets it without)
                    util.guarded(lambda *_a, b=box, i=ident: self.set_active(i, "true" if b.isChecked() else "false"))
                )
                self.form.addRow("", box)
            else:
                line = QtWidgets.QLineEdit(self)
                line.setObjectName("configInput_" + ident)
                try:
                    text = gui.valueText(inp, current)
                except Exception:
                    text = str(current)
                line.setText(text)
                line.editingFinished.connect(
                    util.guarded(lambda l=line, i=ident, t=text: l.text() != t and self.set_active(i, l.text()))
                )
                self.form.addRow("#" + name, line)
        self.show()

    def set_active(self, input_id, value):
        studio = self.studio()
        if studio is None:
            return
        PartDesign, _gui = _api()
        try:
            PartDesign.configSetActive(studio, {input_id: value})
        except Exception as err:
            why = str(err)
            line = self.findChild(QtWidgets.QLineEdit, "configInput_" + input_id)
            if line is not None:
                # Onshape (CP2-8): a Variable's value out of range is refused, not clamped; the box
                # keeps the typed text in red, with no message, and the value stays the model's
                line.setStyleSheet("QLineEdit { color: #%s; }" % REFUSED)
                line.setToolTip(why)
                return
            # refused: the bar shows the model's value again
            App.Console.PrintWarning("Configurations: %s\n" % why)
            util.status(why, 5000)
            self._key = None
            QtCore.QTimer.singleShot(0, self.refresh)
            return
        self.refresh()


class ConfigurationsPage(QtWidgets.QWidget):
    """The rail's Configurations panel: PartDesign's table panel on the shown studio."""

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        _pd, gui = _api()
        self.panel = gui.ConfigurationsPanel(self)
        lay.addWidget(self.panel, 1)
        shell.ctx.changed.connect(self._follow)
        shell.ctx.stateChanged.connect(self._follow)

    def studio(self):
        ctx = self.shell.ctx
        if ctx.name not in (C.PART_STUDIO, C.SKETCH):
            return None
        return studio_of(ctx.doc, self.shell.left.features.studio_name if self.shell.left is not None else "")

    @util.guarded
    def _follow(self, *_a):
        if not self.isVisible():
            return
        studio = self.studio()
        if studio is not self.panel.studio:
            self.panel.setStudio(studio)

    def show_studio(self, studio, input_id=None):
        """The table of `studio`, on the tab of `input_id` when given."""
        if studio is not self.panel.studio or self.panel._observer is None:
            self.panel.setStudio(studio)
        if input_id:
            self.panel.refresh()
            tab = self.panel.findChild(QtWidgets.QWidget, "configTab_" + input_id)
            if tab is not None:
                self.panel.tabs.setCurrentWidget(tab)

    def opened(self):
        self.panel.setStudio(self.studio())

    def closed(self):
        self.panel.detach()
