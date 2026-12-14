# SPDX-License-Identifier: LGPL-2.1-or-later

"""The sketch panel (ops#1411, GUI row C4).

Under the fork's keymap the sketch dialog is Onshape's panel: a title (the sketch's name, shown on
the top edge of the shell's dialog card, chshell/card.py, ops#1419), the Sketch plane field, one
status line ("4 degrees of freedom" or "Fully defined") and the four checkboxes. The tool's
options are one headerless row, shown only while a tool with options runs.
The Constraints and Elements lists, the update button and the settings drop-down are behind a
"..." button on the status line; a list opens in a floating panel. Esc with no tool running keeps
the sketch open. FreeCAD's keymap keeps FreeCAD's dialog.

Designed model: a Body whose sketch lies on the Body's XY plane, holding a 40 x 20 rectangle as the
rectangle tool builds it (four lines, four coincident corners, two horizontal, two vertical): 4
degrees of freedom (the corner's x and y, the width, the height) and 8 constraints."""

import FreeCAD
import Part
import Sketcher
import SketcherGui
from SketcherTests.GuiTestCase import FreeCADGui, QtCore, QtGui, SketcherGuiTestCase

V = FreeCAD.Vector

KEYMAP_PARAMS = "User parameter:BaseApp/Preferences/General"  # Keymap: "Onshape" (default) or "FreeCAD"
SKETCHER_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher"

ROW_TOLERANCE = 6  # px: widgets whose centres are this close in y share a row


def widgets():
    from PySide import QtWidgets

    return QtWidgets


def class_name(widget):
    """The widget's C++ class name, or None when its C++ object is gone (a wrapper PySide kept)."""
    try:
        return widget.metaObject().className()
    except RuntimeError:
        return None


def shown(widget):
    try:
        return widget.isVisible()
    except RuntimeError:
        return False


class TestSketchPanelGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        try:
            import PartDesignGui  # noqa: F401  (registers the Sketch plane box)
        except ImportError:
            pass
        self.saved_params = []
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.doc = FreeCAD.newDocument("TestSketchPanelGui")
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        self.sketch = self.body.newObject("Sketcher::SketchObject", "Sketch")
        xy = [f for f in self.body.Origin.OriginFeatures if f.Role == "XY_Plane"][0]
        self.sketch.AttachmentSupport = [(xy, "")]
        self.sketch.MapMode = "FlatFace"
        FreeCADGui.getMainWindow().show()
        self.view = FreeCADGui.ActiveDocument.ActiveView

    def tearDown(self):
        FreeCADGui.Selection.clearSelection()
        try:
            if FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.getInEdit():
                FreeCADGui.ActiveDocument.resetEdit()
                self.flush_gui(100)
            super().tearDown()
        finally:
            for path, kind, name, had, value in reversed(self.saved_params):
                group = FreeCAD.ParamGet(path)
                if had:
                    getattr(group, "Set" + kind)(name, value)
                else:
                    getattr(group, "Rem" + kind)(name)

    def set_param(self, path, kind, name, value):
        group = FreeCAD.ParamGet(path)
        had = name in getattr(group, "Get" + kind + "s")()
        old = getattr(group, "Get" + kind)(name) if had else None
        self.saved_params.append((path, kind, name, had, old))
        getattr(group, "Set" + kind)(name, value)

    # The model ----------------------------------------------------------------------------------

    def rectangle(self):
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        lines = [
            self.sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
            for i in range(4)
        ]
        for i in range(4):
            self.sketch.addConstraint(
                Sketcher.Constraint("Coincident", lines[i], 2, lines[(i + 1) % 4], 1)
            )
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", lines[0]))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", lines[2]))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[1]))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[3]))
        return lines

    def enter(self):
        self.doc.recompute()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        self.assertEqual(self.in_edit(), self.sketch.Name)

    def in_edit(self):
        vp = FreeCADGui.ActiveDocument.getInEdit()
        return vp.Object.Name if vp else None

    # The panel ----------------------------------------------------------------------------------

    def visible(self, cls, name):
        found = [w for w in FreeCADGui.getMainWindow().findChildren(cls, name) if shown(w)]
        return found[-1] if found else None

    def task_view(self):
        """The task view holding the sketch dialog (the visible "Show constraints" box's)."""
        QtWidgets = widgets()
        self.wait_until(lambda: self.visible(QtWidgets.QCheckBox, "showConstraints"), 2000)
        box = self.visible(QtWidgets.QCheckBox, "showConstraints")
        self.assertIsNotNone(box, "Expected the sketch dialog's checkboxes")
        widget = box
        while widget is not None and class_name(widget) != "Gui::TaskView::TaskView":
            widget = widget.parentWidget()
        self.assertIsNotNone(widget, "Expected the sketch dialog in a task view")
        return widget

    def inside(self, widget, ancestor_class):
        while widget is not None:
            if class_name(widget) == ancestor_class:
                return True
            widget = widget.parentWidget()
        return False

    def rows(self):
        """The panel's rows, top to bottom: the visible title, labels, fields, check boxes and
        buttons below the check-and-cross row, grouped by their centre's height. Each row is a
        list of short descriptions."""
        QtWidgets = widgets()
        view = self.task_view()
        kinds = (
            QtWidgets.QLabel,
            QtWidgets.QAbstractButton,
            QtWidgets.QLineEdit,
            QtWidgets.QComboBox,
            QtWidgets.QAbstractSpinBox,
            QtWidgets.QAbstractItemView,
        )
        found = []
        for kind in kinds:
            for widget in view.findChildren(kind):
                if not shown(widget) or widget.width() <= 1 or widget.height() <= 1:
                    continue
                if self.inside(widget, "Gui::TaskView::TaskEditControl"):
                    continue
                if any(widget is other or other.isAncestorOf(widget) for other, _, _ in found):
                    continue
                centre = widget.mapTo(view, widget.rect().center()).y()
                text = getattr(widget, "text", lambda: "")()
                found.append((widget, centre, f"{class_name(widget)}:{text}"))
        found.sort(key=lambda f: f[1])
        rows = []
        for _, centre, desc in found:
            if rows and centre - rows[-1][0] <= ROW_TOLERANCE:
                rows[-1][1].append(desc)
            else:
                rows.append((centre, [desc]))
        return [descs for _, descs in rows]

    def title(self):
        """The dialog's title: the shell's card shows it on its top edge, in place of the first
        box's header."""
        import chshell

        card = chshell.get().card
        self.assertTrue(card.isVisible(), "Expected the dialog card shown")
        return card.grip.text

    def headers(self):
        """The visible box headers' titles in the sketch dialog (the card hides the first box's
        and shows its text as the title)."""
        QtWidgets = widgets()
        titles = []
        # From the main window: the task view's own findChildren hands back stale wrappers here
        for frame in FreeCADGui.getMainWindow().findChildren(QtWidgets.QFrame):
            if class_name(frame) == "QSint::TaskHeader" and shown(frame):
                button = frame.findChild(QtWidgets.QToolButton)
                titles.append(button.text() if button is not None else "")
        return titles

    def more_action(self, name):
        QtWidgets = widgets()
        more = self.visible(QtWidgets.QToolButton, "sketchMoreButton")
        self.assertIsNotNone(more, "Expected the status line's ... button")
        menu = more.menu()
        self.assertIsNotNone(menu, "Expected the ... button's menu")
        for action in menu.actions():
            if action.objectName() == name:
                return action
        self.fail(f"Expected {name} in the ... menu")

    def status(self):
        QtWidgets = widgets()
        label = self.visible(QtWidgets.QLabel, "labelStatus")
        link = self.visible(QtWidgets.QLabel, "labelStatusLink")
        texts = [w.text().strip() for w in (label, link) if w is not None]
        return " ".join(t for t in texts if t)

    # Tests --------------------------------------------------------------------------------------

    def test_a_panel_has_at_most_seven_rows(self):
        """Title, Sketch plane, status line, four checkboxes: no list, no other box header."""
        self.rectangle()
        self.enter()
        rows = self.rows()
        self.assertLessEqual(len(rows), 7, f"Expected at most 7 rows, got {rows}")
        self.assertTrue(
            self.wait_until(lambda: self.title() == self.sketch.Label, 1500),
            f"Expected one title: the sketch's name, got {self.title()!r}",
        )
        self.assertEqual(self.headers(), [], "Expected no other box header")
        QtWidgets = widgets()
        for name in ("listWidgetConstraints", "listWidgetElements"):
            listing = self.visible(QtWidgets.QListWidget, name)
            self.assertTrue(
                listing is None or not self.inside(listing, "Gui::TaskView::TaskView"),
                f"Expected {name} out of the panel",
            )
        for name in ("disableImprinting", "showConstraints", "showExpressions", "showErrors"):
            self.assertIsNotNone(self.visible(QtWidgets.QCheckBox, name), f"Expected {name}")
        self.assertIsNone(self.visible(QtWidgets.QToolButton, "manualUpdate"))
        self.assertIsNone(self.visible(QtWidgets.QToolButton, "settingsButton"))

    def test_b_title_follows_the_sketch_name(self):
        self.enter()
        self.sketch.Label = "Floor outline"
        self.flush_gui(50)
        self.wait_until(lambda: self.title() == "Floor outline", 1500)
        self.assertEqual(self.title(), "Floor outline")
        self.assertEqual(self.headers(), [])

    def test_c_status_line(self):
        """4 degrees of freedom, then Fully defined once the corner, width and height are set."""
        lines = self.rectangle()
        self.enter()
        self.assertEqual(self.status(), "4 degrees of freedom")
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", lines[0], 1, -1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", lines[0], 1, lines[0], 2, 40.0))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", lines[1], 1, lines[1], 2, 20.0))
        self.doc.recompute()
        self.flush_gui(100)
        self.wait_until(lambda: self.status() == "Fully defined", 1500)
        self.assertEqual(self.status(), "Fully defined")

    def test_d_more_constraints_lists_the_rectangle(self):
        """... > Constraints opens a floating panel with the rectangle's 8 constraints."""
        self.rectangle()
        self.enter()
        self.more_action("sketchConstraintsAction").trigger()
        self.flush_gui(100)
        QtWidgets = widgets()
        listing = self.visible(QtWidgets.QListWidget, "listWidgetConstraints")
        self.assertIsNotNone(listing, "Expected the constraint list shown")
        self.assertFalse(self.inside(listing, "Gui::TaskView::TaskView"), "Expected it floating")
        self.assertTrue(bool(listing.window().windowFlags() & QtCore.Qt.Tool))
        self.assertEqual(listing.count(), 8, [listing.item(i).text() for i in range(listing.count())])
        texts = " ".join(listing.item(i).text() for i in range(listing.count()))
        for kind in ("Coincident", "Horizontal", "Vertical"):
            self.assertIn(kind, texts)
        self.more_action("sketchElementsAction").trigger()
        self.flush_gui(100)
        elements = self.visible(QtWidgets.QListWidget, "listWidgetElements")
        self.assertIsNotNone(elements, "Expected the element list shown")
        self.assertEqual(elements.count(), 4)
        # The sketch's close takes the floating panels with it
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(150)
        self.assertIsNone(self.visible(QtWidgets.QListWidget, "listWidgetConstraints"))
        self.assertIsNone(self.visible(QtWidgets.QListWidget, "listWidgetElements"))

    def test_e_tool_options_row(self):
        """The tool's options: hidden at rest; a headerless row while a tool with options runs."""
        self.enter()
        before = len(self.rows())
        FreeCADGui.runCommand("Sketcher_CreateRectangle")
        self.flush_gui(150)
        try:
            self.assertEqual(self.headers(), [], "Expected the tool row headerless")
            self.assertEqual(self.title(), self.sketch.Label)
            self.assertGreater(len(self.rows()), before, "Expected the tool's options shown")
        finally:
            self.key_click(self.view.graphicsView().viewport(), QtCore.Qt.Key_Escape)
            self.flush_gui(100)
        self.assertEqual(len(self.rows()), before, "Expected the options hidden after the tool")

    def test_f_escape_keeps_the_sketch_open(self):
        """Esc with no tool running, in the view and in the panel, leaves the sketch open."""
        self.rectangle()
        self.enter()
        self.set_param(SKETCHER_PARAMS, "Bool", "LeaveSketchWithEscape", False)
        viewport = self.view.graphicsView().viewport()
        viewport.setFocus()
        self.key_click(viewport, QtCore.Qt.Key_Escape)
        self.flush_gui(150)
        self.assertEqual(self.in_edit(), self.sketch.Name, "Esc in the view closed the sketch")
        QtWidgets = widgets()
        box = self.visible(QtWidgets.QCheckBox, "showConstraints")
        box.setFocus()
        self.key_click(box, QtCore.Qt.Key_Escape)
        self.flush_gui(150)
        self.assertEqual(self.in_edit(), self.sketch.Name, "Esc in the panel closed the sketch")

    def test_g_freecad_keymap_keeps_its_dialog(self):
        """The control: FreeCAD's keymap shows the lists in the dialog and no ... button."""
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "FreeCAD")
        self.rectangle()
        self.enter()
        QtWidgets = widgets()
        listing = self.visible(QtWidgets.QListWidget, "listWidgetConstraints")
        if listing is not None:  # the list may be folded by the user's preference
            self.assertTrue(self.inside(listing, "Gui::TaskView::TaskView"))
        self.assertIsNone(self.visible(QtWidgets.QToolButton, "sketchMoreButton"))
        # FreeCAD's boxes with their headers: the lists' (the card shows the first box's, "Sketch
        # Edit", as its title: the sketch's name)
        self.wait_until(lambda: "Sketch Edit" not in self.headers(), 1500)
        self.assertEqual(self.headers(), ["Constraints", "Elements"])
        self.assertEqual(self.title(), self.sketch.Label)
