# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The Sketcher's dialogs in the card (chshell/formspecs/sketcher.py): the sketch dialog and
Validate Sketch. Each form is whole in every state of its dialog, its rows come in the order
written out here, each control still does to the sketch what it did, and the form writes
nothing by itself.

Designed geometry, the sketch dialog: a part with a sketch on its XY plane ("Top"), a 40 x 20
rectangle as the rectangle tool makes it: lines 0 to 3 from (0, 0) counter-clockwise, four
Coincident corners (constraints 0 to 3), Horizontal on lines 0 and 2 (4, 5), Vertical on lines 1
and 3 (6, 7), and the width as a dimension, DistanceX 40 on line 0 (8). A rectangle has four
freedoms (where its corner is, its width, its height); the width is set, so three are left.
Line i's start is the sketch's Vertex 2i+1, its end Vertex 2i+2.

Designed geometry, Validate Sketch: the same four lines with no constraint at all, the last one
ending at (0, 0.005) instead of (0, 0), and a construction line from (40, 20) to (60, 20). Three
corners are closed and unconstrained, the fourth is open by 0.005; the corner at (40, 20) holds a
third endpoint, the construction line's. One test adds a line 5e-8 long at (70, 0)."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from chshell import formcheck as fc
from chshell import forms

V = App.Vector

GENERAL = "User parameter:BaseApp/Preferences/General"  # Keymap: "Onshape" (default) or "FreeCAD"
SKETCHER = "User parameter:BaseApp/Preferences/Mod/Sketcher"
SKETCHER_GENERAL = SKETCHER + "/General"
PARTDESIGN = "User parameter:BaseApp/Preferences/Mod/PartDesign"
CARD_MORE = "User parameter:BaseApp/Preferences/Shell/CardMore"

CHECKS = ("disableImprinting", "showConstraints", "showExpressions", "showErrors")


class Prefs:
    """The preferences a test sets, put back as they were after it."""

    def __init__(self):
        self.saved = []

    def set(self, path, kind, name, value):
        """`value` None removes the preference: the default holds."""
        group = App.ParamGet(path)
        had = name in getattr(group, "Get%ss" % kind)()
        self.saved.append((path, kind, name, had, getattr(group, "Get" + kind)(name) if had else None))
        if value is None:
            getattr(group, "Rem" + kind)(name)
        else:
            getattr(group, "Set" + kind)(name, value)

    def restore(self):
        for path, kind, name, had, value in reversed(self.saved):
            group = App.ParamGet(path)
            if had:
                getattr(group, "Set" + kind)(name, value)
            else:
                getattr(group, "Rem" + kind)(name)
        self.saved = []


def originPlane(body, role):
    return next(f for f in body.Origin.OriginFeatures if f.Role == role)


def onPlane(sketch, plane):
    sketch.AttachmentSupport = [(plane, "")]
    sketch.MapMode = "FlatFace"
    return sketch


def rows():
    """The form's rows, without what is left of a box placed whole that has no name (the status
    box, empty once its rows are out)."""
    return [r for r in fc.rows() if r != ("",)]


def top(name):
    """Where the widget sits in the card's page, from its top."""
    w = fc.widget(name)
    return w.mapTo(fc.panel(), QtCore.QPoint(0, 0)).y()


def cut(*names):
    """Those of the named widgets that the card shows only in part (cut off at an edge)."""
    out = []
    for name in names:
        w = fc.widget(name)
        if w is not None and w.isVisible():
            fc.reveal(w)
            if w.visibleRegion().boundingRect() != w.rect():
                out.append(name)
    return out


def shownLists(name):
    """The shown lists of that name anywhere in the application (a floating panel's too)."""
    return [w for w in Gui.getMainWindow().findChildren(QtWidgets.QListWidget, name) if w.isVisible()]


def closeModals(seen, answer=None):
    """Answers (or rejects) every modal dialog shown and records its title: a modal dialog
    would block the test."""
    for w in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(w, QtWidgets.QDialog) and w.isVisible() and w.isModal():
            seen.append(w.windowTitle())
            button = w.button(answer) if answer is not None and isinstance(w, QtWidgets.QMessageBox) else None
            if button is not None:
                button.click()
            else:
                w.reject()


class CardFormCase(unittest.TestCase):
    """A part in a shown main window, Onshape's keymap, the preferences put back afterwards."""

    @classmethod
    def setUpClass(cls):
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")  # registers the Sketch plane box, New Sketch
        fc.pump()

    def setUp(self):
        self.prefs = Prefs()
        self.prefs.set(GENERAL, "String", "Keymap", "Onshape")
        self.prefs.set(PARTDESIGN, "Bool", "NewSketchUseAttachmentDialog", False)
        for name in ("ShowConstraints", "ShowExpressions", "ShowErrors"):
            self.prefs.set(SKETCHER_GENERAL, "Bool", name, None)
        for key in ("disableImprinting", "SketcherGui__TaskSketcherValidation"):
            self.prefs.set(CARD_MORE, "Bool", key, None)
        self.doc = App.newDocument(type(self).__name__)
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.xy = originPlane(self.body, "XY_Plane")
        self.xz = originPlane(self.body, "XZ_Plane")
        App.setActiveDocument(self.doc.Name)
        Gui.setActiveDocument(self.doc.Name)
        Gui.activateView("Gui::View3DInventor", True)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.body)
        Gui.Selection.clearSelection()

    def tearDown(self):
        try:
            if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
                Gui.ActiveDocument.resetEdit()
                fc.pump(0.3)
            if fc.panel() is not None or Gui.Control.activeDialog():
                Gui.Control.closeDialog()
                fc.pump(0.3)
            Gui.Selection.clearSelection()
            if self.doc.Name in App.listDocuments():
                App.closeDocument(self.doc.Name)
            fc.pump()
        finally:
            self.prefs.restore()

    def needFonts(self):
        """A check of widths needs the platform's fonts. Off screen without QT_QPA_FONTDIR, Qt
        has none and lays the text out about three times wider (the sketch dialog's conflict
        line 336 pixels instead of 104), and the forms end past the card at its widest (ops#1492)."""
        if not self.hasFonts():
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")

    def hasFonts(self):
        """needFonts() for a test whose other checks need no fonts: only its width check waits on this."""
        return bool(QtGui.QFontDatabase.families())

    def pick(self, plane):
        """A pick of one of the part's planes in the 3D view, as the view makes it."""
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, self.body.Origin.Name + "." + plane.Name + ".")
        fc.pump(0.5)

    def support(self, sketch):
        """The names of what the sketch lies on (New Sketch writes a selected plane as the
        origin's sub-object, a pick in the field as the plane itself)"""
        names = []
        for obj, subs in sketch.AttachmentSupport:
            subs = [s for s in subs if s]
            names.extend(obj.getSubObject(s, retType=1).Name for s in subs)
            if not subs:
                names.append(obj.Name)
        return names


class TestCardFormSketchGui(CardFormCase):
    """The sketch dialog: the plane, the status line, the four check boxes; the tool's options
    and FreeCAD's keymap's lists below, as the dialog made them."""

    KEY = "disableImprinting"
    STATUS = (
        "labelStatus",
        "labelStatusLink",
        "repeatedConstraintsLink",
        "manualUpdate",
        "settingsButton",
        "sketchMoreButton",
    )
    ORDER = [
        ("sketchPlaneBox",),
        STATUS,
        ("disableImprinting",),
        ("showConstraints",),
        ("showExpressions",),
        ("showErrors",),
    ]

    def setUp(self):
        super().setUp()
        self.sketch = onPlane(self.body.newObject("Sketcher::SketchObject", "Sketch"), self.xy)
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        for i in range(4):
            self.sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        for i in range(4):
            self.sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 2))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 1))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 3))
        self.width = self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 40.0))
        self.doc.recompute()
        fc.pump()

    def open(self, sketch=None):
        form = fc.edit(sketch or self.sketch)
        self.assertIsNotNone(Gui.ActiveDocument.getInEdit(), "the sketch isn't in edit")
        self.assertIsNotNone(form, "the sketch dialog has no form")
        self.assertEqual(form.key, self.KEY)
        return form

    def pinCorner(self):
        """Line 0's start on the origin: the height is the one freedom left"""
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
        self.doc.recompute()
        fc.pump(0.4)

    def defineFully(self):
        self.pinCorner()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", 1, 1, 1, 2, 20.0))
        self.doc.recompute()
        fc.pump(0.4)

    def status(self):
        """What the status line reads: the solver's message, then its link"""
        texts = [fc.widget(n).text().strip() for n in ("labelStatus", "labelStatusLink") if fc.shown(n)]
        return " ".join(t for t in texts if t)

    def drawn(self):
        """Whether each constraint is drawn: its switch in the sketch's switchboard (the node
        "ConstraintGroup", one switch per constraint), which is what the check boxes drive."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName("ConstraintGroup")
        search.setSearchingAll(True)
        search.apply(Gui.ActiveDocument.ActiveView.getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, "no constraint switchboard: the sketch isn't in edit")
        return [bool(v) for v in path.getTail().getField("enable").getValues()]

    def dimensionTexts(self):
        """The texts of the dimensions drawn in the sketch (its datum labels), as one string"""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName("SoDatumLabel"))
        search.setSearchingAll(True)
        search.setInterest(coin.SoSearchAction.ALL)
        search.apply(Gui.ActiveDocument.ActiveView.getSceneGraph())
        paths = search.getPaths()
        texts = []
        for i in range(paths.getLength()):
            text = paths[i].getTail().getField("string").get()
            texts.append(text.getString() if hasattr(text, "getString") else str(text))
        return " | ".join(texts)

    # -- the layout -------------------------------------------------------------------------------

    def testTheRowsComeInOrder(self):
        """Top to bottom: the sketch's plane, the status line, Onshape's four check boxes in
        Onshape's order; nothing folded (no "More"), and the title is the sketch's name"""
        form = self.open()
        self.assertEqual(rows(), self.ORDER)
        self.assertIsNone(form.more_group, 'the sketch dialog has a "More" fold')
        places = [top(n) for n in ("fieldAttachmentSupport", "labelStatusLink") + CHECKS]
        self.assertEqual(places, sorted(set(places)), "the rows are not one under the other in that order")
        for name in ("fieldAttachmentSupport", "labelStatusLink", "sketchMoreButton") + CHECKS:
            self.assertTrue(fc.shown(name), name)
        self.assertEqual(fc.card().grip.text, self.sketch.Label)
        self.assertTrue(fc.accept())

    def testTheFormIsWholeInEveryState(self):
        """Freedoms left, fully defined, a conflict, a redundant dimension: nothing is lost,
        unplaced or hidden behind the card's edge"""
        self.open()
        self.assertEqual(fc.problems(), [])
        self.defineFully()
        self.assertEqual(fc.problems(), [], "fully defined")
        extra = self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 2, 2, 2, 1, 40.0))
        self.doc.recompute()
        fc.pump(0.4)
        self.assertEqual(fc.problems(), [], "a redundant dimension")
        self.assertEqual(rows(), self.ORDER)
        self.sketch.delConstraint(extra)
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        fc.pump(0.4)
        self.assertEqual(fc.problems(), [], "a conflict")
        self.assertEqual(rows(), self.ORDER)

    def testTheStatusLineFollowsTheSolver(self):
        """Three freedoms: the link alone. Fully defined: the message alone. A Vertical on the
        horizontal line 0 conflicts: the message, the link, and the card's title in red"""
        self.open()
        self.assertEqual(self.status(), "3 degrees of freedom")
        self.assertFalse(fc.shown("labelStatus"), "an empty message takes room on the status line")
        self.assertTrue(fc.shown("labelStatusLink"))
        self.assertFalse(fc.card().grip.error)
        self.defineFully()
        self.assertTrue(fc.wait_for(lambda: self.status() == "Fully defined", 10), self.status())
        self.assertFalse(fc.shown("labelStatusLink"), "an empty link takes room on the status line")
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        self.assertTrue(fc.wait_for(lambda: fc.shown("labelStatus") and fc.shown("labelStatusLink"), 10))
        self.assertTrue(fc.wait_for(lambda: fc.card().grip.error, 10), "a conflict doesn't turn the title red")
        self.assertTrue(fc.shown("sketchMoreButton"))

    def testTheRepeatsLinkIsInTheStatusRow(self):
        """ops#1515: a repeat that holds (Angle 0 on line 0, which is Horizontal) shows a link in the
        card beside the freedoms, whether it is there when the sketch opens or added after, uncut;
        a click selects the repeat, and the link goes with it"""
        name = "repeatedConstraintsLink"
        self.open()  # the card has the dialog before there is a repeat
        self.assertFalse(fc.shown(name), "a link with no repeats")
        for when in ("added in the open sketch", "there when the sketch opens"):
            with self.subTest(repeat=when):
                repeat = self.sketch.addConstraint(Sketcher.Constraint("Angle", 0, 0.0))
                self.doc.recompute()
                if when.startswith("there"):
                    self.open()
                self.assertEqual(list(self.sketch.RedundantConstraints), [repeat + 1])
                self.assertTrue(fc.wait_for(lambda: fc.shown(name), 10), "no link to the repeat in the card")
                fc.pump(0.5)  # the card grows to its row after the link shows
                link = fc.widget(name)
                self.assertEqual(link.text(), "1 repeated constraint")
                self.assertEqual(self.status(), "3 degrees of freedom")
                self.assertEqual(top(name), top("labelStatusLink"), "not on the status line")
                if self.hasFonts():
                    self.assertEqual(cut("labelStatusLink", name, "sketchMoreButton"), [])
                self.assertEqual(rows(), self.ORDER)
                self.assertEqual(fc.problems(), [])
                Gui.Selection.clearSelection()
                QtTest.QTest.mouseClick(link, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, QtCore.QPoint(10, link.height() // 2))
                fc.pump(0.5)
                picked = [n for sel in Gui.Selection.getSelectionEx() for n in sel.SubElementNames]
                self.assertEqual(picked, ["Constraint%d" % (repeat + 1)])
                Gui.Selection.clearSelection()
                self.sketch.delConstraint(repeat)
                self.doc.recompute()
                self.assertTrue(fc.wait_for(lambda: not fc.shown(name), 10), "the link outlives its repeat")
                Gui.ActiveDocument.resetEdit()
                fc.pump(0.3)

    def testNothingIsCutOffAtTheCardsEdge(self):
        """The status line ends inside the card with its "..." button, also with the longest
        message (a conflict: message, link and button). Needs the engine to take the minimum
        width off what it squeezes: the status line's own holder asks for 320 pixels, empty."""
        self.needFonts()
        self.open()
        names = ("labelStatus", "labelStatusLink", "sketchMoreButton", "fieldAttachmentSupport") + CHECKS
        self.assertEqual(cut(*names), [])
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        self.assertTrue(fc.wait_for(lambda: fc.shown("labelStatus"), 10))
        fc.pump(0.5)
        self.assertEqual(cut(*names), [], "with a conflict")

    # -- each control -----------------------------------------------------------------------------

    def testDisableImprintingDrivesTheSketch(self):
        """The check box is the sketch's property DisableImprinting, one undo step"""
        self.open()
        self.assertFalse(fc.get("disableImprinting"))
        fc.put("disableImprinting", True)
        self.assertTrue(self.sketch.DisableImprinting)
        self.assertEqual(self.doc.UndoNames[0], "Disable imprinting")
        fc.put("disableImprinting", False)
        self.assertFalse(self.sketch.DisableImprinting)
        self.assertTrue(fc.accept())
        self.assertFalse(self.sketch.DisableImprinting)

    def testShowConstraintsDrawsThem(self):
        """Off, only the dimension (constraint 8) is drawn; on, all nine; off again, the one"""
        self.open()
        only = [i == self.width for i in range(9)]
        self.assertEqual(self.drawn(), only)
        fc.put("showConstraints", True)
        self.assertEqual(self.drawn(), [True] * 9)
        self.assertTrue(App.ParamGet(SKETCHER_GENERAL).GetBool("ShowConstraints", False))
        fc.put("showConstraints", False)
        self.assertEqual(self.drawn(), only)

    def testShowExpressionsShowsTheExpression(self):
        """The width set by the expression "8 mm * 5": its dimension reads 40 until the box is
        ticked, then the expression over the value"""
        self.sketch.setExpression("Constraints[%d]" % self.width, "8 mm * 5")
        self.doc.recompute()
        self.open()
        self.assertIn("40", self.dimensionTexts())
        self.assertNotIn("*", self.dimensionTexts())
        fc.put("showExpressions", True)
        self.assertIn("* 5", self.dimensionTexts())
        self.assertIn("40", self.dimensionTexts())
        fc.put("showExpressions", False)
        self.assertNotIn("*", self.dimensionTexts())

    def testShowErrorsDrawsTheConflict(self):
        """A Vertical on the horizontal line 0 (constraint 9 against constraint 4): neither is
        drawn until Show errors is ticked, then what the solver names as conflicting is"""
        vertical = self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        conflicting = [n - 1 for n in self.sketch.ConflictingConstraints]
        self.assertTrue({4, vertical} & set(conflicting), conflicting)
        self.open()
        only = [i == self.width for i in range(10)]
        self.assertEqual(self.drawn(), only)
        fc.put("showErrors", True)
        self.assertEqual(self.drawn(), [d or i in conflicting for i, d in enumerate(only)])
        fc.put("showErrors", False)
        self.assertEqual(self.drawn(), only)

    def armThePlaneField(self):
        """A click in the Sketch plane field, as the user's"""
        field = fc.widget("fieldAttachmentSupport")
        self.assertTrue(fc.shown("fieldAttachmentSupport"))
        entries = field.findChild(QtWidgets.QListWidget, "entries")
        self.assertFalse(field.property("armed"))
        point = QtCore.QPoint(entries.viewport().width() - 8, 6)
        QtTest.QTest.mouseClick(entries.viewport(), QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, point)
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed")), 5), "a click doesn't arm the field")
        return field, entries

    def testThePlaneFieldTakesAPick(self):
        """The field lists Top (the XY plane); clicked and given the XZ plane ("Front"), the
        sketch lies there: its corner (40, 20) is at (40, 0, 20) in the model, and the rectangle
        is as it was in the sketch"""
        self.open()
        field, entries = self.armThePlaneField()
        self.assertEqual([entries.item(i).text() for i in range(entries.count())], ["Top"])
        self.pick(self.xz)
        self.assertEqual(self.support(self.sketch), [self.xz.Name])
        self.assertFalse(field.property("armed"), "the field stayed armed after the pick")
        self.assertEqual([entries.item(i).text() for i in range(entries.count())], ["Front"])
        corner = self.sketch.getGlobalPlacement().multVec(V(40, 20, 0))
        self.assertAlmostEqual((corner - V(40, 0, 20)).Length, 0.0, places=9)
        self.assertAlmostEqual((self.sketch.Geometry[1].EndPoint - V(40, 20, 0)).Length, 0.0, places=9)
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.accept())
        self.assertEqual(self.support(self.sketch), [self.xz.Name])

    def testAttachSketchArmsThePlaneField(self):
        """Attach Sketch in the sketch editor arms the Sketch plane field (it looks for the field
        inside its box, so the form places the box whole) and opens no list"""
        self.open()
        seen = []
        QtCore.QTimer.singleShot(1500, lambda: closeModals(seen))
        Gui.runCommand("Sketcher_MapSketch")
        fc.pump(0.6)
        self.assertEqual(seen, [], "Attach Sketch opened a list")
        self.assertTrue(fc.widget("fieldAttachmentSupport").property("armed"))
        self.pick(self.xz)
        self.assertEqual(self.support(self.sketch), [self.xz.Name])

    def testTheStatusLinkSelectsWhatIsFree(self):
        """With line 0's start on the origin and the width set, only the height is free: the
        link reads one freedom and selects the four endpoints that move with it, the ends of the
        top line (line 2: Vertex5, Vertex6) and the upper ends of the two sides (line 1's end,
        Vertex4; line 3's start, Vertex7). Fully defined, the line has no link."""
        self.pinCorner()
        self.open()
        self.assertIn(self.status(), ("1 degree of freedom", "1 degrees of freedom"))
        link = fc.widget("labelStatusLink")
        self.assertTrue(fc.shown("labelStatusLink"))
        Gui.Selection.clearSelection()
        QtTest.QTest.mouseClick(link, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, QtCore.QPoint(10, link.height() // 2))
        fc.pump(0.5)
        picked = {name for sel in Gui.Selection.getSelectionEx() for name in sel.SubElementNames}
        self.assertEqual(picked, {"Vertex4", "Vertex5", "Vertex6", "Vertex7"})
        Gui.Selection.clearSelection()

    def testTheMoreButtonOpensTheLists(self):
        """"..." > Constraints lists the nine constraints, > Elements the four lines, each in a
        window of its own; leaving the sketch takes the windows along"""
        self.open()
        self.assertTrue(fc.shown("sketchMoreButton"))
        actions = {a.objectName(): a for a in fc.widget("sketchMoreButton").menu().actions()}
        for name in ("sketchConstraintsAction", "sketchElementsAction", "sketchUpdateAction"):
            self.assertIn(name, actions)
        actions["sketchConstraintsAction"].trigger()
        fc.pump(0.4)
        constraints = shownLists("listWidgetConstraints")
        self.assertEqual([w.count() for w in constraints], [9])
        self.assertFalse(fc.panel().isAncestorOf(constraints[0]), "the list is in the card")
        actions["sketchElementsAction"].trigger()
        fc.pump(0.4)
        self.assertEqual([w.count() for w in shownLists("listWidgetElements")], [4])
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.accept())
        fc.pump(0.4)
        self.assertEqual(shownLists("listWidgetConstraints") + shownLists("listWidgetElements"), [])

    def testAnOpenSettingsMenuLeavesTheFormAlone(self):
        """The settings menu is a window that belongs to the status box: open for longer than
        the form's look for controls added later, it is not taken for one (its grid and snap
        fields would be reported as not placed, and the box moved under a "More")"""
        form = self.open()
        button = fc.widget("sketchMoreButton")
        menu = button.menu()
        settings = next(a.menu() for a in menu.actions() if a.menu() is not None)
        menu.popup(button.mapToGlobal(QtCore.QPoint(0, button.height())))
        settings.popup(button.mapToGlobal(QtCore.QPoint(60, button.height())))
        try:
            fc.pump(2.5)
            self.assertTrue(settings.isVisible())
            self.assertEqual(fc.problems(), [])
            self.assertIsNone(form.more_group)
        finally:
            settings.hide()
            menu.hide()
            fc.pump(0.2)
        self.assertEqual(rows(), self.ORDER)

    def testAToolsOptionsShowUnderTheForm(self):
        """The Rectangle tool has options (its mode, rounded corners, a frame): their box shows
        under the check boxes while the tool runs, as the dialog made it, and goes with the tool.
        Needs the engine to keep a box it can only find by its class: the tool's box has no name
        and is empty when the dialog opens (the spec's `keep("?SketcherGui__TaskSketcherTool")`);
        without that the form folds the box away, then takes its controls for ones added later."""
        form = self.open()
        Gui.runCommand("Sketcher_CreateRectangle")
        try:
            mode = lambda: fc.widget("comboBox1")
            self.assertTrue(fc.wait_for(lambda: mode() is not None and mode().isVisible(), 10), "no tool options")
            fc.pump(2.5)  # past the form's look for controls added later
            self.assertEqual(fc.problems(), [])
            self.assertIsNone(form.more_group, 'the tool\'s options went under a "More"')
            self.assertEqual(rows(), self.ORDER)
            self.assertTrue(fc.shown("comboBox1"))
            self.assertGreater(top("comboBox1"), top("showErrors"))
            self.assertGreater(mode().count(), 1)
        finally:
            viewport = Gui.ActiveDocument.ActiveView.graphicsView().viewport()
            QtTest.QTest.keyClick(viewport, QtCore.Qt.Key_Escape)
            fc.pump(0.5)
        self.assertTrue(fc.wait_for(lambda: mode() is None or not mode().isVisible(), 10), "the options stayed")
        self.assertIsNotNone(Gui.ActiveDocument.getInEdit(), "Esc left the sketch")
        self.assertEqual(rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])

    # -- what the form writes ---------------------------------------------------------------------

    def written(self, boxes=()):
        """What open, (tick and untick the check boxes,) OK writes: the properties that differ"""
        before = fc.snapshot(self.sketch, self.body)
        fc.edit(self.sketch)
        for name in boxes:
            fc.put(name, True)
            fc.put(name, False)
        self.assertTrue(fc.accept())
        fc.pump(0.3)
        self.assertIsNone(Gui.ActiveDocument.getInEdit(), "OK did not leave the sketch")
        return fc.differences(before, fc.snapshot(self.sketch, self.body))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes nothing, with the form as without it; ticking and unticking the four
        check boxes on the way leaves the sketch as it was"""
        with fc.without_forms():
            alone = self.written()
        self.assertEqual(alone, [], "the dialog's own write on OK changed")
        self.assertEqual(self.written(), alone)
        self.assertEqual(self.written(CHECKS), alone)
        self.assertEqual(len(self.sketch.Geometry), 4)
        self.assertEqual(len(self.sketch.Constraints), 9)

    def testCancelRestoresTheSketch(self):
        """Disable imprinting ticked and the sketch moved to the XZ plane through the form, then
        Cancel: every property as before, the sketch back on the XY plane, the form released"""
        before = fc.snapshot(self.sketch, self.body)
        self.open()
        fc.put("disableImprinting", True)
        self.armThePlaneField()
        self.pick(self.xz)
        self.assertEqual(self.support(self.sketch), [self.xz.Name])
        self.assertTrue(self.sketch.DisableImprinting)
        self.assertTrue(fc.cancel())
        fc.pump(0.4)
        self.assertIsNone(Gui.ActiveDocument.getInEdit(), "Cancel did not leave the sketch")
        self.assertEqual(fc.differences(before, fc.snapshot(self.sketch, self.body)), [])
        self.assertEqual(self.support(self.sketch), [self.xy.Name])
        self.assertEqual(len(forms._live), 0)

    def testLeavingTheSketchReleasesTheForm(self):
        """OK on the card, and the sketch left without the card (Finish Sketch resets the edit):
        no live form, the card hidden"""
        self.open()
        self.assertEqual(len(forms._live), 1)
        self.assertTrue(fc.accept())
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())
        self.open()
        Gui.ActiveDocument.resetEdit()
        self.assertTrue(fc.wait_for(lambda: fc.panel() is None, 10))
        fc.pump(0.3)
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())

    # -- a new sketch -----------------------------------------------------------------------------

    def newSketch(self, plane=None):
        """New Sketch by its command, with the plane selected or nothing: the new sketch, in edit"""
        before = {o.Name for o in self.doc.Objects}
        Gui.Selection.clearSelection()
        if plane is not None:
            self.pick(plane)
        seen = []
        QtCore.QTimer.singleShot(3000, lambda: closeModals(seen))
        Gui.runCommand("PartDesign_NewSketch")
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None and fc.form() is not None, 10), "no form")
        fc.pump(0.6)
        self.assertEqual(seen, [], "a modal dialog opened")
        new = [o for o in self.doc.Objects if o.Name not in before and o.isDerivedFrom("Sketcher::SketchObject")]
        self.assertEqual(len(new), 1, [o.Name for o in new])
        self.assertIsNotNone(Gui.ActiveDocument.getInEdit(), "the new sketch isn't in edit")
        self.assertEqual(fc.form().key, self.KEY)
        return new[0]

    def testANewSketchOnASelectedPlaneHasTheForm(self):
        """New Sketch with the XZ plane selected: the same rows, the sketch on that plane and
        the field holding it, the check boxes driving the new sketch; OK keeps it"""
        sketch = self.newSketch(self.xz)
        self.assertEqual(rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(self.support(sketch), [self.xz.Name])
        self.assertTrue(sketch.Placement.isSame(self.xz.Placement, 1e-9), sketch.Placement)
        entries = fc.widget("fieldAttachmentSupport").findChild(QtWidgets.QListWidget, "entries")
        self.assertEqual(entries.count(), 1)
        self.assertFalse(fc.widget("fieldAttachmentSupport").property("armed"))
        self.assertFalse(fc.shown("pickPlaneBanner"))
        self.assertEqual(fc.card().grip.text, sketch.Label)
        fc.put("disableImprinting", True)
        self.assertTrue(sketch.DisableImprinting)
        name = sketch.Name
        self.assertTrue(fc.accept())
        fc.pump(0.4)
        self.assertIsNotNone(self.doc.getObject(name), "OK removed the new sketch")
        self.assertTrue(self.doc.getObject(name).DisableImprinting)
        self.assertEqual(len(forms._live), 0)

    def testANewSketchWaitsForItsPlaneInTheForm(self):
        """New Sketch with nothing selected: the blue banner shows between the plane field and
        the status line, the field is armed; a pick of the XZ plane puts the sketch there and
        the banner goes. Cancel then removes the new sketch, as Onshape's does."""
        sketch = self.newSketch()
        self.assertEqual(self.support(sketch), [])
        self.assertTrue(fc.shown("pickPlaneBanner"))
        self.assertTrue(fc.widget("fieldAttachmentSupport").property("armed"))
        self.assertEqual(rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])
        self.assertLess(top("fieldAttachmentSupport"), top("pickPlaneBanner"))
        self.assertLess(top("pickPlaneBanner"), top("disableImprinting"))
        self.pick(self.xz)
        self.assertEqual(self.support(sketch), [self.xz.Name])
        self.assertTrue(sketch.Placement.isSame(self.xz.Placement, 1e-9), sketch.Placement)
        self.assertTrue(fc.wait_for(lambda: not fc.shown("pickPlaneBanner"), 5), "the banner stayed")
        self.assertEqual(fc.problems(), [])
        name = sketch.Name
        self.assertTrue(fc.cancel())
        fc.pump(0.5)
        self.assertIsNone(self.doc.getObject(name), "the cancelled new sketch stayed")
        self.assertEqual(len(forms._live), 0)
        self.assertEqual(len(self.sketch.Geometry), 4)

    def testALostPlaneShowsItsRedLine(self):
        """A sketch that is attached (Flat face) to nothing: the red line shows under the empty
        plane field; the sketch on its plane has none"""
        self.open()
        self.assertFalse(fc.shown("lostPlane"))
        self.assertFalse(fc.shown("pickPlaneBanner"))
        self.assertTrue(fc.accept())
        lost = self.body.newObject("Sketcher::SketchObject", "Lost")
        lost.addGeometry(Part.Circle(V(3, 4, 0), V(0, 0, 1), 2), False)
        lost.MapMode = "FlatFace"
        self.doc.recompute()
        self.open(lost)
        self.assertTrue(fc.shown("lostPlane"))
        self.assertLess(top("fieldAttachmentSupport"), top("lostPlane"))
        self.assertLess(top("lostPlane"), top("disableImprinting"))
        self.assertEqual(rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])

    # -- FreeCAD's keymap -------------------------------------------------------------------------

    def headers(self):
        """The titles of the box headers the dialog shows"""
        titles = []
        for frame in fc.panel().findChildren(QtWidgets.QFrame):
            if frame.metaObject().className() == "QSint::TaskHeader" and frame.isVisible():
                button = frame.findChild(QtWidgets.QToolButton)
                titles.append(button.text() if button is not None else "")
        return titles

    def testFreeCADsKeymapKeepsItsLists(self):
        """FreeCAD's keymap has no Sketch plane box and no "..." button: the status line carries
        Update and Settings, and the Constraints and Elements boxes stay under the form as the
        dialog made them, with their headers and their lists (nine constraints, four lines)"""
        self.prefs.set(GENERAL, "String", "Keymap", "FreeCAD")
        self.prefs.set(SKETCHER, "Bool", "ShowSolverAdvancedWidget", False)
        for name in ("ExpandedMessagesWidget", "ExpandedConstraintsWidget", "ExpandedElementsWidget"):
            self.prefs.set(SKETCHER, "Bool", name, True)
        form = self.open()
        self.assertEqual(rows(), [self.STATUS[:5]] + self.ORDER[2:])
        self.assertEqual(fc.problems(), [])
        self.assertIsNone(form.more_group)
        self.assertIsNone(fc.widget("sketchMoreButton"))
        self.assertIsNone(fc.widget("fieldAttachmentSupport"))
        self.assertTrue(fc.shown("manualUpdate"))
        self.assertEqual(self.headers(), ["Constraints", "Elements"])
        constraints, elements = fc.widget("listWidgetConstraints"), fc.widget("listWidgetElements")
        self.assertTrue(fc.shown("listWidgetConstraints"))
        self.assertTrue(elements.isVisible())
        self.assertEqual((constraints.count(), elements.count()), (9, 4))
        self.assertLess(top("showErrors"), top("listWidgetConstraints"))
        self.assertLess(top("listWidgetConstraints"), top("listWidgetElements"))
        fc.put("disableImprinting", True)
        self.assertTrue(self.sketch.DisableImprinting)
        fc.put("disableImprinting", False)
        if self.hasFonts():
            self.assertEqual(cut("labelStatus", "labelStatusLink", "manualUpdate"), [])
        self.assertTrue(fc.accept())
        self.assertEqual(len(forms._live), 0)

    def testFreeCADsKeymapKeepsTheAdvancedSolverBox(self):
        """With the advanced solver's box asked for (a Sketcher preference), it stays under the
        form with its header, before the lists"""
        self.prefs.set(GENERAL, "String", "Keymap", "FreeCAD")
        self.prefs.set(SKETCHER, "Bool", "ShowSolverAdvancedWidget", True)
        for name in ("ExpandedSolverAdvancedWidget", "ExpandedConstraintsWidget", "ExpandedElementsWidget"):
            self.prefs.set(SKETCHER, "Bool", name, True)
        self.open()
        self.assertEqual(self.headers(), ["Advanced Solver Controls", "Constraints", "Elements"])
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.shown("comboBoxDefaultSolver"))
        self.assertLess(top("showErrors"), top("comboBoxDefaultSolver"))
        self.assertLess(top("comboBoxDefaultSolver"), top("listWidgetConstraints"))


class TestCardFormSketchValidationGui(CardFormCase):
    """Validate Sketch: each check as one line with its Find and Fix; the rescues under "More"."""

    KEY = "SketcherGui__TaskSketcherValidation"
    ORDER = [
        ("findButton", "fixButton"),
        ("comboBoxTolerance",),
        ("checkBoxIgnoreConstruction",),
        ("findConstraint", "fixConstraint"),
        ("findDegenerated", "fixDegenerated"),
        ("highlightButton",),
    ]
    MORE = [
        ("delConstrExtr",),
        ("findReversed",),
        ("swapReversed",),
        ("orientLockEnable", "orientLockDisable"),
    ]

    def setUp(self):
        super().setUp()
        self.sketch = onPlane(self.body.newObject("Sketcher::SketchObject", "Open"), self.xy)
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0), V(0, 0.005, 0)]
        for i in range(4):
            self.sketch.addGeometry(Part.LineSegment(corners[i], corners[i + 1]), False)
        self.sketch.addGeometry(Part.LineSegment(V(40, 20, 0), V(60, 20, 0)), True)
        self.doc.recompute()
        fc.pump()
        self.seen = []
        self.guard = QtCore.QTimer()
        self.guard.timeout.connect(lambda: closeModals(self.seen))
        self.guard.start(1000)

    def tearDown(self):
        self.guard.stop()
        super().tearDown()

    def open(self):
        """Validate Sketch by its command, on the selected sketch"""
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.sketch.Name)
        Gui.runCommand("Sketcher_ValidateSketch")
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None and fc.form() is not None, 10), "no form")
        fc.pump(0.4)
        self.assertEqual(fc.form().key, self.KEY)
        return fc.form()

    def unfold(self):
        self.assertFalse(fc.form().more_open())
        fc.widget("CardFormMore").click()
        fc.pump(0.3)
        self.assertTrue(fc.form().more_open())

    def coincidents(self):
        return [c.Type for c in self.sketch.Constraints].count("Coincident")

    def marked(self):
        """The points the dialog marks in the 3D view (the last node it added to the sketch's)"""
        from pivy import coin

        root = self.sketch.ViewObject.RootNode
        search = coin.SoSearchAction()
        search.setType(coin.SoCoordinate3.getClassTypeId())
        search.setInterest(coin.SoSearchAction.FIRST)
        search.apply(root.getChild(root.getNumChildren() - 1))
        if search.getPath() is None:
            return []
        points = search.getPath().getTail().point
        return sorted(tuple(round(x, 4) for x in points[i].getValue()) for i in range(points.getNum()))

    def testTheRowsComeInOrder(self):
        """The common troubles first, each with its Find and Fix on one line; the rescues (they
        delete constraints or are for old files) under "More", in this order when unfolded"""
        self.open()
        self.assertEqual(rows(), self.ORDER)
        # each Find and Fix beside what it looks for, the tolerance beside its own word
        self.assertEqual(
            fc.labels(),
            {
                "findButton": "Missing coincidences",
                "comboBoxTolerance": "Tolerance",
                "findConstraint": "Invalid constraints",
                "findDegenerated": "Degenerate geometry",
            },
        )
        self.assertEqual(fc.problems(), [])
        self.assertFalse(fc.shown("delConstrExtr"))
        self.assertRaises(AssertionError, fc.put, "delConstrExtr", True)  # not on the card: refused
        self.unfold()
        self.assertEqual(rows(), self.ORDER + self.MORE)
        self.assertEqual(fc.labels().get("findReversed"), "Reversed external geometry")
        self.assertEqual(fc.labels().get("orientLockEnable"), "Orientation locking")
        self.assertEqual(fc.problems(), [])
        self.assertEqual(fc.card().grip.text, "Sketch Validation")
        self.assertEqual([b.objectName() for b in fc.card().grip.buttons], ["cardClose"])

    def testNothingIsCutOffAtTheCardsEdge(self):
        """Unfolded, the widest rows (Highlight open vertices, Delete constraints to external
        geometry) and each Find and Fix pair end inside the card"""
        self.needFonts()
        self.open()
        self.unfold()
        self.assertEqual(cut("findButton", "fixButton", "comboBoxTolerance", "highlightButton", "delConstrExtr"), [])

    def testFindAndFixCloseTheThreeCorners(self):
        """At the dialog's tolerance (0.0001) the three closed corners miss their coincidences;
        the corner open by 0.005 is no corner. Fix is greyed until Find found some, adds three
        Coincident constraints in one undo step, and greys again"""
        self.open()
        self.assertFalse(fc.widget("fixButton").isEnabled())
        self.assertEqual(self.coincidents(), 0)
        fc.put("findButton", True)
        self.assertTrue(fc.widget("fixButton").isEnabled())
        self.assertEqual(self.marked(), [(0.0, 20.0, 0.0), (40.0, 0.0, 0.0), (40.0, 20.0, 0.0)])
        fc.put("fixButton", True)
        self.assertEqual(self.coincidents(), 3)
        self.assertEqual(len(self.sketch.Constraints), 3)
        self.assertEqual(self.doc.UndoNames[0], "Add coincident constraint")
        self.assertFalse(fc.widget("fixButton").isEnabled())
        self.assertEqual(self.seen, [])
        self.assertTrue(fc.cancel())
        self.assertEqual(self.coincidents(), 3, "Close took the fix back")

    def testTheToleranceWidensTheSearch(self):
        """At 0.01 (the last entry) the corner open by 0.005 counts too: four coincidences"""
        self.open()
        tolerance = fc.widget("comboBoxTolerance")
        self.assertEqual(tolerance.currentText(), tolerance.itemText(5))
        self.assertAlmostEqual(float(tolerance.itemData(5)), 1e-4)
        self.assertAlmostEqual(float(tolerance.itemData(7)), 1e-2)
        fc.put("comboBoxTolerance", 7)
        fc.put("findButton", True)
        self.assertEqual(len(self.marked()), 4)
        fc.put("fixButton", True)
        self.assertEqual(self.coincidents(), 4)

    def testConstructionGeometryCountsWhenAskedFor(self):
        """"Ignore construction geometry" unticked: the construction line's start at (40, 20) is
        a third endpoint on that corner, one more coincidence: four in all"""
        self.open()
        self.assertTrue(fc.get("checkBoxIgnoreConstruction"))
        fc.put("checkBoxIgnoreConstruction", False)
        fc.put("findButton", True)
        self.assertEqual(self.marked().count((40.0, 20.0, 0.0)), 2)
        fc.put("fixButton", True)
        self.assertEqual(self.coincidents(), 4)

    def testDegenerateGeometryIsFoundAndRemoved(self):
        """Find finds nothing in the five lines. With a line 5e-8 long added (shorter than
        1e-7, so degenerate) it finds one, and Fix removes it: five lines are left"""
        self.open()
        fc.put("findDegenerated", True)
        self.assertFalse(fc.widget("fixDegenerated").isEnabled())
        self.assertTrue(fc.cancel())
        self.sketch.addGeometry(Part.LineSegment(V(70, 0, 0), V(70 + 5e-8, 0, 0)), False)
        self.doc.recompute()
        self.assertEqual(len(self.sketch.Geometry), 6)
        self.open()
        self.assertFalse(fc.widget("fixDegenerated").isEnabled())
        fc.put("findDegenerated", True)
        self.assertTrue(fc.widget("fixDegenerated").isEnabled())
        fc.put("fixDegenerated", True)
        self.assertEqual(len(self.sketch.Geometry), 5)
        self.assertEqual(self.doc.UndoNames[0], "Remove degenerated geometry")
        self.assertEqual(self.seen, [])

    def testTheOpenVerticesAreMarked(self):
        """Highlight marks the two ends of the open outline, (0, 0) and (0, 0.005), and changes
        nothing in the sketch; Close takes the marks away"""
        before = fc.snapshot(self.sketch)
        nodes = self.sketch.ViewObject.RootNode.getNumChildren()
        self.open()
        fc.put("highlightButton", True)
        self.assertEqual(self.sketch.ViewObject.RootNode.getNumChildren(), nodes + 1)
        self.assertEqual(self.marked(), [(0.0, 0.0, 0.0), (0.0, 0.005, 0.0)])
        self.assertTrue(fc.cancel())
        fc.pump(0.3)
        self.assertEqual(self.sketch.ViewObject.RootNode.getNumChildren(), nodes)
        self.assertEqual(fc.differences(before, fc.snapshot(self.sketch)), [])

    def testTheChecksThatFindNothingChangeNothing(self):
        """No invalid constraint, no reversed external arc, no constraint to lock: each Find
        leaves its Fix greyed, and the sketch is as it was"""
        before = fc.snapshot(self.sketch)
        self.open()
        fc.put("findConstraint", True)
        self.assertFalse(fc.widget("fixConstraint").isEnabled())
        self.unfold()
        fc.put("findReversed", True)
        self.assertFalse(fc.widget("swapReversed").isEnabled())
        fc.put("orientLockEnable", True)
        fc.put("orientLockDisable", True)
        self.assertEqual(self.seen, [])
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.cancel())
        self.assertEqual(fc.differences(before, fc.snapshot(self.sketch)), [])

    def external(self):
        """A second sketch whose line the first one's start is constrained to lie on: one
        constraint to external geometry (the three corners closed first: four constraints)"""
        other = onPlane(self.body.newObject("Sketcher::SketchObject", "Other"), self.xy)
        other.addGeometry(Part.LineSegment(V(-10, -5, 0), V(50, -5, 0)), False)
        self.doc.recompute()
        for i in range(3):
            self.sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, i + 1, 1))
        self.sketch.addExternal(other.Name, "Edge1")
        self.sketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 1, -3))
        self.doc.recompute()
        fc.pump()
        self.assertEqual(len(self.sketch.Constraints), 4)

    def testDeleteExternalConstraintsAsksFirst(self):
        """Under "More": the button asks; No keeps the four constraints, Yes deletes the one to
        the external line and keeps the three corners. The question is a window that belongs to
        the dialog's box: open for longer than the form's look for controls added later, it is
        not taken for one (the form stays whole, its rows as they were)"""
        self.external()
        self.guard.stop()
        self.open()
        self.unfold()
        asked = []
        QtCore.QTimer.singleShot(2500, lambda: closeModals(asked, QtWidgets.QMessageBox.No))
        fc.put("delConstrExtr", True)
        self.assertEqual(len(asked), 1, asked)
        self.assertEqual(len(self.sketch.Constraints), 4)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(rows(), self.ORDER + self.MORE)
        QtCore.QTimer.singleShot(800, lambda: closeModals(asked, QtWidgets.QMessageBox.Yes))
        fc.put("delConstrExtr", True)
        self.assertEqual(len(asked), 2, asked)
        self.assertEqual([c.Type for c in self.sketch.Constraints], ["Coincident"] * 3)
        self.assertEqual(fc.problems(), [])

    def written(self):
        """What open, Find, Fix (the missing coincidences), Close writes: the differences"""
        before = fc.snapshot(self.sketch)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.sketch.Name)
        Gui.runCommand("Sketcher_ValidateSketch")
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None, 10))
        fc.pump(0.4)
        fc.put("findButton", True)
        fc.put("fixButton", True)
        self.assertTrue(fc.cancel())
        fc.pump(0.3)
        return fc.differences(before, fc.snapshot(self.sketch)), self.coincidents()

    def testTheFormWritesWhatTheDialogWrites(self):
        """Find, Fix, Close writes the same with the form as without it (the three coincidences
        and what follows from them); open and Close writes nothing"""
        before = fc.snapshot(self.sketch)
        self.open()
        self.assertEqual(len(forms._live), 1)
        self.assertTrue(fc.cancel())
        self.assertEqual(fc.differences(before, fc.snapshot(self.sketch)), [])
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())
        with fc.without_forms():
            alone, count = self.written()
        self.assertEqual(count, 3)
        self.assertIn("Open.Constraints", alone)
        self.tearDown()
        self.setUp()
        self.assertEqual(self.written(), (alone, 3))


if __name__ == "__main__":
    unittest.main()
