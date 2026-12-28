# SPDX-License-Identifier: LGPL-2.1-or-later

"""The solver's diagnosis in context (ops#1455 PR 4; notes/sketcher-diagnosis-in-context-1455.md).

Under the Onshape keymap a repeated constraint that holds is added silently, as Onshape adds it
(PL1d): nothing turns red and the status line says the DoF state, with a quiet link to the
repeats. A conflict's link selects its constraints, the constraint list shows the first of them
as its current row, and the view is fitted to the conflict's geometry when it is off screen. The
list marks the conflicting rows and the ones the solver left out. The FreeCAD keymap keeps
FreeCAD's marks. Designed sketches only; the expected marks follow from the geometry."""

import math
import os
import tempfile

import FreeCAD
import Part
import Sketcher
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

V = FreeCAD.Vector

KEYMAP_PARAMS = "User parameter:BaseApp/Preferences/General"
SKETCHER_GENERAL = "User parameter:BaseApp/Preferences/Mod/Sketcher/General"
SKETCHER_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher"
RED = (0.87, 0.12, 0.12)  # the Onshape keymap's over-defined geometry


class TestSketchDiagnosisGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.saved_params = []
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.doc = FreeCAD.newDocument("TestSketchDiagnosisGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        FreeCADGui.getMainWindow().show()
        self.view = FreeCADGui.ActiveDocument.ActiveView

    def tearDown(self):
        FreeCADGui.Selection.clearSelection()
        try:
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

    # Sketches ------------------------------------------------------------------------------------

    def repeated_line(self, at=V(0, 0, 0)):
        """A line with Horizontal and Angle 0: the Angle repeats the Horizontal and agrees with it"""
        line = self.sketch.addGeometry(Part.LineSegment(at, at + V(10, 0, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        self.sketch.addConstraint(Sketcher.Constraint("Angle", line, 0.0))
        return line

    def rectangle(self):
        """A 40 x 20 rectangle (four lines, four corners, two Horizontal, two Vertical) and a
        Vertical on its bottom line, which conflicts with the bottom's Horizontal. Returns the
        Vertical's index"""
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        lines = [
            self.sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
            for i in range(4)
        ]
        for i in range(4):
            self.sketch.addConstraint(Sketcher.Constraint("Coincident", lines[i], 2, lines[(i + 1) % 4], 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", lines[0]))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", lines[2]))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[1]))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[3]))
        return self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[0]))

    # Reading the editor --------------------------------------------------------------------------

    def enter(self):
        self.doc.recompute()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(100)
        self.fix_view_height(self.view)
        self.view.viewTop()
        self.flush_gui(50)
        self.view.fitAll()
        self.flush_gui(150)

    def widget(self, cls, name):
        found = [w for w in FreeCADGui.getMainWindow().findChildren(cls, name)]
        self.assertTrue(found, "no widget " + name)
        return found[-1]

    def red_curves(self):
        """The normal curves (layer 0) drawn in the over-defined red, by their place in the layer:
        the sketch's lines in GeoId order"""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName(coin.SbName("CurvesMaterials0"))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.apply(self.view.getSceneGraph())
        self.assertIsNotNone(search.getPath(), "no CurvesMaterials0")
        material = search.getPath().getTail()
        colors = material.diffuseColor
        red = set()
        for i in range(colors.getNum()):
            color = colors[i].getValue()
            if all(abs(c - r) < 1e-3 for c, r in zip(color, RED)):
                red.add(i)
        return red

    def geometry_of(self, constraint_numbers):
        """The GeoIds (>= 0) the 1-based constraint numbers name"""
        geo = set()
        for number in constraint_numbers:
            c = self.sketch.Constraints[number - 1]
            geo |= {g for g in (c.First, c.Second, c.Third) if g >= 0}
        return geo

    def click_link(self, label):
        self.assertTrue(label.isVisible(), label.objectName() + " is hidden")
        QtCore.QCoreApplication.processEvents()
        QtTest.QTest.mouseClick(label, QtCore.Qt.LeftButton)
        self.flush_gui(150)

    def open_constraint_list(self):
        action = self.widget(QtGui.QAction, "sketchConstraintsAction")
        action.trigger()
        self.flush_gui(150)
        return self.widget(QtWidgets.QListWidget, "listWidgetConstraints")

    def selected_constraints(self):
        selection = FreeCADGui.Selection.getSelectionEx(self.doc.Name)
        names = selection[0].SubElementNames if selection else []
        return sorted(int(n[len("Constraint"):]) for n in names if n.startswith("Constraint"))

    def inside_view(self, points):
        width, height = self.view.getSize()
        for point in points:
            x, y = self.view.getPointOnViewport(self.sketch.getGlobalPlacement().multVec(point))
            if not (0 <= x < width and 0 <= y < height):
                return False
        return True

    # Tests ---------------------------------------------------------------------------------------

    def testRepeatThatHoldsIsQuiet(self):
        """C1: Horizontal + Angle 0 on one line: a repeat, accepted; nothing red, the status is the
        DoF state with a quiet link that selects the repeat"""
        self.repeated_line()
        self.enter()
        self.assertEqual(list(self.sketch.RedundantConstraints), [2])
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])
        self.assertEqual(self.red_curves(), set())
        status = self.widget(QtWidgets.QLabel, "labelStatusLink")
        self.assertIn("3 degrees of freedom", status.text())
        repeated = self.widget(QtWidgets.QLabel, "repeatedConstraintsLink")
        self.assertTrue(repeated.isVisible())
        self.assertEqual(repeated.text(), "1 repeated constraint")
        self.click_link(repeated)
        self.assertEqual(self.selected_constraints(), [2])

    def testConflictLinkSelectsAndListsIt(self):
        """C2: the rectangle's bottom made Vertical too: the conflict's geometry red, the link
        selects exactly the conflicting constraints, the list's current row is the first of them
        and its rows say so; the rows left out say "not applied\""""
        self.rectangle()
        self.enter()
        conflicting = sorted(self.sketch.ConflictingConstraints)
        self.assertTrue(conflicting, "the Vertical on a horizontal line is no conflict")
        self.assertEqual(self.red_curves(), self.geometry_of(conflicting))
        rows = self.open_constraint_list()
        self.click_link(self.widget(QtWidgets.QLabel, "labelStatusLink"))
        self.assertEqual(self.selected_constraints(), conflicting)
        self.assertEqual(rows.currentRow(), conflicting[0] - 1)
        for number in conflicting:
            item = rows.item(number - 1)
            self.assertIn("(conflict", item.text())
            self.assertEqual(item.foreground().color().name().lower(), "#cd0000")
        plain = [i for i in range(rows.count()) if i + 1 not in conflicting]
        for i in plain:
            self.assertNotIn("(conflict", rows.item(i).text())
        self.assertTrue(any("not applied" in rows.item(n - 1).text() for n in conflicting),
                        [rows.item(i).text() for i in range(rows.count())])

    def status_link(self):
        return self.widget(QtWidgets.QLabel, "labelStatusLink").text()

    def testConflictLinkNamesWhatWasLeftOutFirst(self):
        """The link says which constraint was not applied, then how many more are in the conflict;
        what it names is what the list marks "not applied". The rectangle is 40
        wide and its top is then dimensioned 44: that one is left out. (Not a rule: see the next
        test.)"""
        self.sketch.delConstraint(self.rectangle())
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 40.0))
        top = self.sketch.addConstraint(Sketcher.Constraint("Distance", 2, 44.0)) + 1
        self.enter()
        others = len(set(self.sketch.ConflictingConstraints) - {top})
        self.assertGreater(others, 1)
        self.assertEqual(self.status_link(), f"({top} not applied; {others} more in conflict)")
        rows = self.open_constraint_list()
        marked = [i + 1 for i in range(rows.count()) if "not applied" in rows.item(i).text()]
        self.assertEqual(marked, [top])
        self.click_link(self.widget(QtWidgets.QLabel, "labelStatusLink"))
        self.assertEqual(self.selected_constraints(), sorted(self.sketch.ConflictingConstraints))

    def testAnEditCanLeaveOutTheOlderConstraintToo(self):
        """A line 10 long with a second, contradicting Distance 12: the 12 is left out. The older
        one edited to 11: now neither holds as drawn, both are left out, and the link names both"""
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        older = self.sketch.addConstraint(Sketcher.Constraint("Distance", line, 10.0))
        newer = self.sketch.addConstraint(Sketcher.Constraint("Distance", line, 12.0))
        self.enter()
        self.assertEqual(self.status_link(), f"({newer + 1} not applied; 1 more in conflict)")
        self.sketch.setDatum(older, FreeCAD.Units.Quantity("11 mm"))
        self.sketch.solve()
        self.flush_gui(150)
        self.assertAlmostEqual(self.sketch.Geometry[line].length(), 10.0, places=6)
        self.assertEqual(self.status_link(), f"({older + 1}, {newer + 1} not applied)")

    # One event, one message (ops#1455) -----------------------------------------------------------

    def report(self):
        QtWidgets.QApplication.processEvents()
        for edit in FreeCADGui.getMainWindow().findChildren(QtWidgets.QTextEdit):
            if edit.metaObject().className() == "Gui::DockWnd::ReportOutput":
                return edit.toPlainText()
        self.fail("no Report view")

    def said(self, action, *words):
        """How often each of `words` comes into the Report view during `action`"""
        self.flush_gui(100)
        before = self.report()
        action()
        self.flush_gui(300)
        new = self.report()[len(before):]
        return [new.count(word) for word in words]

    def touch(self):
        self.sketch.touch()
        self.doc.recompute()

    def testAConflictIsReportedOnce(self):
        self.rectangle()
        text = "could not be solved"
        self.assertEqual(self.said(self.doc.recompute, text), [1])
        self.assertEqual(self.said(self.touch, text), [0], "said again with nothing new")
        # the feature's own warning stays, whatever the Report view says
        self.assertIn("Warning", self.sketch.State)
        self.assertIn(text, self.sketch.getStatusString())
        # another conflict is news
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 1))
        self.assertEqual(self.said(self.doc.recompute, text), [1])

    def testTheConflictsMessageListsItOnOneLine(self):
        self.sketch.delConstraint(self.rectangle())
        for line, length in ((0, 40.0), (2, 44.0)):
            self.sketch.addConstraint(Sketcher.Constraint("Distance", line, length))
        self.doc.recompute()
        numbers = sorted(self.sketch.ConflictingConstraints)
        self.assertGreater(len(numbers), 1)
        self.assertIn("constraints: " + ", ".join(map(str, numbers)) + "\n",
                      self.sketch.getStatusString() + "\n")

    def testOneDegreeOfFreedomIsSingular(self):
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", line, 1, -1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        self.enter()
        self.assertEqual(self.sketch.DoF, 1)
        self.assertEqual(self.status_link(), "1 degree of freedom")

    def testADimensionThatRepeatsASlantedSketchIsNoConflictWhilePlaced(self):
        """A fully defined rectangle turned by 17.3 degrees, the Dimension tool on two opposite
        corners: the distance repeats the rest. Rounded to eight digits it missed the solution by
        more than a repeat may, and the panel said "could not be solved" until it was placed"""
        turn = math.radians(17.3)
        for width, height in ((20.0, 10.0), (2000.0, 90.0)):
            with self.subTest(width=width):
                self.sketch.deleteAllGeometry()
                corners = [
                    V(x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn), 0)
                    for x, y in ((0, 0), (width, 0), (width, height), (0, height))
                ]
                for i in range(4):
                    self.sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
                C = Sketcher.Constraint
                self.sketch.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
                self.sketch.addConstraint([C("Perpendicular", i, i + 1) for i in range(3)])
                self.sketch.addConstraint([C("Coincident", 0, 1, -1, 1), C("Angle", 0, turn)])
                self.sketch.addConstraint([C("Distance", 0, width), C("Distance", 1, height)])
                self.enter()
                count = self.sketch.ConstraintCount
                self.assertEqual((self.sketch.solve(), self.sketch.DoF), (0, 0))
                try:
                    for vertex in ("Vertex1", "Vertex5"):  # the first line's start, the third's
                        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, vertex)
                    FreeCADGui.runCommand("Sketcher_Dimension")
                    self.flush_gui(150)
                    self.assertEqual(self.sketch.ConstraintCount, count + 1, "no preview")
                    self.assertEqual(list(self.sketch.ConflictingConstraints), [])
                    self.assertIn("Fully defined",
                                  self.widget(QtWidgets.QLabel, "labelStatus").text()
                                  + self.status_link())
                finally:
                    FreeCADGui.Selection.clearSelection()
                    FreeCADGui.ActiveDocument.resetEdit()
                    self.flush_gui(100)

    def testAnAgreeingRepeatIsNotReported(self):
        self.repeated_line()
        self.assertEqual(self.said(self.doc.recompute, "redundant"), [0])
        self.assertEqual(list(self.sketch.RedundantConstraints), [2])

    def testAnOpenProfileUnderAPadIsReportedOnce(self):
        """The rectangle's top deleted under a Pad: the Pad's error is reported, the Body's, which
        only says that its Tip has one, is not; both are marked, and both clear"""
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.addObject(self.sketch)
        self.sketch.delConstraint(self.rectangle())
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = self.sketch
        pad.Length = 5
        self.doc.recompute()
        self.assertTrue(pad.isValid() and body.isValid())
        self.sketch.delGeometry(2)
        pads, bodies = self.said(self.doc.recompute, "Pad: ", "Body: ")
        self.assertEqual(pads, 1)
        self.assertFalse(body.isValid(), "the Body no longer follows its Tip's error")
        self.assertFalse(pad.isValid())
        self.assertEqual(bodies, 0, "the Body's message repeats the Pad's")

    def testAPadOnASketchThatFailedBeforeTheOpenIsReported(self):
        """A file saved with a failed sketch (attached flat to a vertex) and opened again: the
        sketch's error isn't said again, so a new Pad's, which only names the sketch, is"""
        box = self.doc.addObject("Part::Box", "Box")
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        self.assertEqual(line, 0)
        self.sketch.AttachmentSupport = [(box, "Vertex1")]
        self.sketch.MapMode = "FlatFace"
        self.doc.recompute()
        self.assertFalse(self.sketch.isValid(), "the fixture's sketch no longer fails")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "FailedSketch.FCStd")
            name = self.sketch.Name
            self.doc.saveAs(path)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.openDocument(path)
            self.sketch = self.doc.getObject(name)
            self.assertFalse(self.sketch.isValid(), "the file no longer keeps the failure")
            pad = self.doc.addObject("PartDesign::Body", "Body").newObject("PartDesign::Pad", "Pad")
            pad.Profile = self.sketch
            said = self.said(lambda: self.doc.recompute([pad]), "Pad: ")
            self.assertFalse(pad.isValid())
            self.assertIn("which has an error", pad.getStatusString())
            self.assertEqual(said, [1], "a new failure said nowhere but in the tree")
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument()

    def testConflictLinkBringsTheConflictIntoView(self):
        """C2 off screen: with the camera moved away, the link fits the view to the conflict's
        geometry; with it on screen, the camera stays"""
        self.rectangle()
        self.enter()
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        self.assertTrue(self.inside_view(corners))
        camera = self.view.getCameraNode()
        before = camera.position.getValue().getValue()
        self.click_link(self.widget(QtWidgets.QLabel, "labelStatusLink"))
        self.assertEqual(camera.position.getValue().getValue(), before, "the camera moved for an on-screen conflict")
        x, y, z = before
        camera.position.setValue(x + 5000, y + 5000, z)
        self.flush_gui(100)
        self.assertFalse(self.inside_view(corners[:2]))
        FreeCADGui.Selection.clearSelection()
        self.click_link(self.widget(QtWidgets.QLabel, "labelStatusLink"))
        geo = self.geometry_of(self.sketch.ConflictingConstraints)
        points = []
        for g in geo:
            points += [self.sketch.Geometry[g].StartPoint, self.sketch.Geometry[g].EndPoint]
        self.assertTrue(self.inside_view(points), "the conflict is still off screen")

    def testRepeatThatDoesNotHoldStaysRed(self):
        """C3: two Distances on one line drawn 10 long, 10 and 10 + 5e-7: the newer is redundant
        (within planegcs's 1e-5) but misses the App's 1e-7 bar, so it is left out: the line red,
        its row "conflict, not applied"; the marks survive a set-up without a solve"""
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", line, 1, -1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        self.sketch.addConstraint(Sketcher.Constraint("Distance", line, 10.0))
        second = self.sketch.addConstraint(Sketcher.Constraint("Distance", line, 10.0 + 5e-7))
        self.enter()
        self.assertEqual(list(self.sketch.RedundantConstraints), [second + 1])
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])
        self.assertEqual(self.red_curves(), {line})
        rows = self.open_constraint_list()
        self.assertIn("(conflict, not applied)", rows.item(second).text())
        self.assertNotIn("conflict", rows.item(second - 1).text())
        self.assertNotIn("not applied", rows.item(second - 1).text())
        # an unmanaged change sets the sketch up again without a solve (the solver's skip set is
        # cleared): the App's record keeps the marks
        self.sketch.Constraints = self.sketch.Constraints
        self.flush_gui(150)
        self.assertEqual(list(self.sketch.RedundantConstraints), [second + 1])
        rows.viewport().update()
        self.flush_gui(50)
        self.assertIn("(conflict, not applied)", rows.item(second).text())

    def testConflictBesideAQuietRepeat(self):
        """C4: the rectangle's conflict and, apart from it, C1's line: the rectangle's conflict red,
        the repeated line not"""
        self.rectangle()
        line = self.repeated_line(V(0, 50, 0))
        self.enter()
        conflicting = sorted(self.sketch.ConflictingConstraints)
        self.assertTrue(conflicting)
        red = self.red_curves()
        self.assertNotIn(line, red)
        self.assertEqual(red, self.geometry_of(conflicting))

    def testMalformedRowIsNoConflict(self):
        """C5 as today: a malformed constraint (a Midpoint on a lone point) fails the solve; its row
        is listed as it is today, with no "(conflict)" and no red"""
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        point = self.sketch.addGeometry(Part.Point(V(3, 3, 0)), False)
        malformed = self.sketch.addConstraint(Sketcher.Constraint("Midpoint", point, 1, line))
        self.enter()
        self.assertEqual(list(self.sketch.MalformedConstraints), [malformed + 1])
        rows = self.open_constraint_list()
        item = rows.item(malformed)
        self.assertNotIn("(conflict", item.text())
        self.assertNotIn("not applied", item.text())
        self.assertNotEqual(item.foreground().color().name().lower(), "#cd0000")

    def testRepeatOfAFailedSolveIsNoConflict(self):
        """A solve that fails and is not solved around (a malformed constraint beside C1's line):
        the repeat stays red as today, but its row is no conflict and was not left out"""
        line = self.repeated_line()
        point = self.sketch.addGeometry(Part.Point(V(3, 30, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Midpoint", point, 1, line))
        self.enter()
        self.assertTrue(self.sketch.MalformedConstraints)
        self.assertEqual(list(self.sketch.RedundantConstraints), [2])
        self.assertIn(line, self.red_curves())
        rows = self.open_constraint_list()
        for i in range(2):
            self.assertNotIn("(conflict", rows.item(i).text())
            self.assertNotIn("not applied", rows.item(i).text())
            self.assertNotEqual(rows.item(i).foreground().color().name().lower(), "#cd0000")

    def testRepeatAddedWithoutASolveStopsBeingQuiet(self):
        """keepSolveVerdictHonest: a line solved and accepted at 10 long, then an unmanaged change
        adds a Distance 10 + 5e-7 with no solve. The new Distance is a repeat that misses the
        1e-7 bar at the line as drawn, so the last solve's verdict no longer stands: the line is
        red, no quiet link; the row is no conflict (the solver has not left it out)"""
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", line, 1, -1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        self.sketch.addConstraint(Sketcher.Constraint("Distance", line, 10.0))
        self.enter()
        self.assertEqual(self.red_curves(), set())
        self.sketch.Constraints = list(self.sketch.Constraints) + [
            Sketcher.Constraint("Distance", line, 10.0 + 5e-7)
        ]
        self.flush_gui(150)
        # An unmanaged change sets the sketch up again but draws nothing; a parameter the editor
        # observes redraws it without a solve (ShowExpressions: no expressions here, so only the
        # redraw). tearDown restores it
        shown = FreeCAD.ParamGet(SKETCHER_GENERAL).GetBool("ShowExpressions", False)
        self.set_param(SKETCHER_GENERAL, "Bool", "ShowExpressions", not shown)
        self.flush_gui(150)
        self.assertEqual(list(self.sketch.RedundantConstraints), [4])
        self.assertAlmostEqual(self.sketch.Geometry[line].length(), 10.0, places=9)
        self.assertEqual(self.red_curves(), {line})
        links = FreeCADGui.getMainWindow().findChildren(QtWidgets.QLabel, "repeatedConstraintsLink")
        self.assertFalse(any(link.isVisible() for link in links))
        rows = self.open_constraint_list()
        # The list is built on a solver update, which the unmanaged change does not emit: rebuild
        # it with the list's own "Hide internal alignment" setting, toggled twice (no internal
        # alignment here; the parameter ends as it was, and tearDown restores it anyway)
        hidden = FreeCAD.ParamGet(SKETCHER_PARAMS).GetBool("HideInternalAlignment", False)
        self.set_param(SKETCHER_PARAMS, "Bool", "HideInternalAlignment", hidden)
        hide = [
            a
            for a in FreeCADGui.getMainWindow().findChildren(QtGui.QAction)
            if a.text().startswith("Hide internal alignment")
        ]
        self.assertEqual(len(hide), 1)
        hide[0].trigger()
        hide[0].trigger()
        self.flush_gui(150)
        self.assertEqual(rows.count(), 4)
        self.assertNotIn("(conflict", rows.item(3).text())

    def partly_repeated(self):
        """T2 of TestSketchFalseConflict: line A tangent to B at their shared end, C from the same
        point, A's start at a signed distance from C, added in the open sketch: a solve that starts
        from the solved place calls the whole Coincident a repeat. One row of the Coincident repeats what the
        rest says; every constraint holds"""
        at, along = V(40, 25, 0), V(-math.sqrt(0.5), -math.sqrt(0.5), 0)
        across = V(1, 0, 0)
        for start, end in ((at - along * 6, at), (at, at + along * 25), (at, at + across * 4)):
            self.sketch.addGeometry(Part.LineSegment(start, end), False)
        self.sketch.addConstraint(
            [
                Sketcher.Constraint("Coincident", 2, 1, 1, 1),
                Sketcher.Constraint("Tangent", 0, 1),
                Sketcher.Constraint("Coincident", 0, 2, 1, 1),
                Sketcher.Constraint("Distance", 0, 1, 2, 6 * math.sqrt(0.5) * 1.05),
            ]
        )
        self.assertEqual(self.sketch.solve(), 0)
        self.flush_gui(150)

    def testAPartialRepeatThatHoldsIsQuiet(self):
        """ops#1455: under Onshape's keymap the panel says the DoF state"""
        self.enter()
        self.partly_repeated()
        self.assertEqual(list(self.sketch.PartiallyRedundantConstraints), [3])
        status = self.widget(QtWidgets.QLabel, "labelStatusLink")
        self.assertIn("degrees of freedom", status.text())

    def testAPartialRepeatUnderTheFreeCADKeymap(self):
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "FreeCAD")
        self.enter()
        self.partly_repeated()
        self.assertEqual(list(self.sketch.PartiallyRedundantConstraints), [3])
        status = self.widget(QtWidgets.QLabel, "labelStatus")
        self.assertIn("Partially redundant", status.text())

    def testFreeCADKeymapKeepsItsMarks(self):
        """The FreeCAD keymap: C1's repeat shows FreeCAD's redundant state, no quiet link"""
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "FreeCAD")
        self.repeated_line()
        self.enter()
        self.assertEqual(list(self.sketch.RedundantConstraints), [2])
        status = self.widget(QtWidgets.QLabel, "labelStatus")
        self.assertIn("Redundant", status.text())
        links = FreeCADGui.getMainWindow().findChildren(QtWidgets.QLabel, "repeatedConstraintsLink")
        self.assertFalse(any(link.isVisible() for link in links))
        # This keymap puts the constraint list straight into the task panel (no
        # sketchConstraintsAction, which only the Onshape keymap's panel has)
        rows = self.widget(QtWidgets.QListWidget, "listWidgetConstraints")
        self.assertTrue(rows.count() > 0)
        for i in range(rows.count()):
            self.assertNotIn("(conflict", rows.item(i).text())
            self.assertNotIn("not applied", rows.item(i).text())
            self.assertNotEqual(rows.item(i).foreground().color().name().lower(), "#cd0000")
