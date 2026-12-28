# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *   Copyright (c) 2026 FreeCAD-CH contributors                            *
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# ***************************************************************************

"""Selection hygiene when a feature dialog opens (FreeCAD-CH ops#1420, GUI X7).

Under the Onshape keymap a preselection is taken only where the dialog's first field accepts its
kind; the rest is left out of the selection, named in the status bar, never a modal that refuses
the whole selection (Onshape's fields filter what they don't take, onshape-facts "Field filters").
Under the FreeCAD keymap the commands are unchanged.

Designed geometry: the Enclosure, a 40 x 40 x 10 pad at the origin (ResultBoxGuiCase.enclosure),
volume 16000. A fillet of radius r on one straight convex edge of length 40 between two
perpendicular faces removes (1 - pi/4) r^2 40.
Off screen: QT_QPA_PLATFORM=offscreen, a fresh FREECAD_USER_HOME (notes/build.md)."""

import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import Part

from PartDesignTests.TestCrossBodyGui import ResultBoxGuiCase, siblingEraPath
from PartDesignTests.TestExpressionFieldsGui import pump, waitFor
from PartDesignTests.TestStudio import edgeAt, faceAt

ENCLOSURE = 16000.0
KEYMAP = "User parameter:BaseApp/Preferences/General"  # the preference Keymap (ForkKeymap)


def vertexAt(feature, point):
    """The vertex of feature's shape at point."""
    for i, vertex in enumerate(feature.Shape.Vertexes, 1):
        if vertex.Point.distanceToPoint(point) < 1e-6:
            return f"Vertex{i}"
    return None


class TestSelectionHygieneGui(ResultBoxGuiCase):
    def setUp(self):
        super().setUp()
        self.enclosure()
        self.modals = []
        # A modal refusal would block the test: each one is closed and recorded
        self.guard = QtCore.QTimer()
        self.guard.setInterval(100)
        self.guard.timeout.connect(self.closeModal)
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def closeModal(self):
        modal = QtWidgets.QApplication.activeModalWidget()
        if isinstance(modal, QtWidgets.QMessageBox):
            self.modals.append(modal.text())
            modal.reject()

    def keymap(self, name):
        group = App.ParamGet(KEYMAP)
        had = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        group.SetString("Keymap", name)

        def restore():
            if had is None:
                group.RemString("Keymap")
            else:
                group.SetString("Keymap", had)
            pump(0.1)

        self.addCleanup(restore)
        pump(0.1)

    def select(self, *picks):
        """picks: (object, sub) or (object, sub, point); selected in order, with the body active."""
        Gui.getDocument(self.doc.Name).ActiveView.setActiveObject("pdbody", self.body)
        Gui.Selection.clearSelection()
        for pick in picks:
            obj, sub = pick[0], pick[1]
            if len(pick) > 2:
                p = pick[2]
                Gui.Selection.addSelection(self.doc.Name, obj.Name, sub, p.x, p.y, p.z)
            else:
                Gui.Selection.addSelection(self.doc.Name, obj.Name, sub)
        pump(0.1)

    def made(self, typeId, before):
        return [o for o in self.doc.Objects if o.TypeId == typeId and o.Name not in before]

    def status(self):
        """The status bar's text: MainWindow::showMessage writes to a label in it."""
        bar = Gui.getMainWindow().statusBar()
        labels = [label.text() for label in bar.findChildren(QtWidgets.QLabel)]
        return " ".join([bar.currentMessage()] + labels)

    def xyPlane(self):
        return self.body.Origin.OriginFeatures[3]

    def topBackEdge(self):
        """The top edge at y 40, from (0, 40, 10) to (40, 40, 10)."""
        return edgeAt(self.base, App.Vector(0, 40, 10), App.Vector(40, 40, 10))

    def openWith(self, command, *picks):
        """The command on picks; the new feature of that command's type, its dialog open."""
        before = {o.Name for o in self.doc.Objects}
        # an earlier test's note may still show (10 s): cleared, so only this command's counts
        for label in Gui.getMainWindow().statusBar().findChildren(QtWidgets.QLabel):
            if "eft out of the selection" in label.text():
                label.setText("")
        self.select(*picks)
        Gui.runCommand(command)
        self.waitForPanel()
        pump(0.2)
        return before

    def testFilletKeepsTheEdgeAndLeavesOutAVertexAndAPlane(self):
        """An edge, a vertex selected without a pick point and the origin's XY plane: the Fillet
        opens on the edge alone, with no modal, and the status bar names the two left out. OK:
        one rounded edge."""
        edge = self.topBackEdge()
        vertex = vertexAt(self.base, App.Vector(0, 0, 0))
        self.assertIsNotNone(edge)
        self.assertIsNotNone(vertex)
        before = self.openWith(
            "PartDesign_Fillet", (self.base, edge), (self.base, vertex), (self.xyPlane(), "")
        )
        self.assertEqual(self.modals, [])
        [fillet] = self.made("PartDesign::Fillet", before)
        self.assertIs(fillet.Base[0], self.base)
        self.assertEqual(list(fillet.Base[1]), [edge])
        status = self.status()
        self.assertIn("left out of the selection", status)
        self.assertIn(vertex, status)
        self.assertIn(self.xyPlane().Label, status)
        self.assertEqual(Gui.Selection.getSelectionEx(self.doc.Name), [])
        r = fillet.Radius.Value
        self.close(ok=True)
        self.assertAlmostEqual(
            self.body.Shape.Volume, ENCLOSURE - (1 - math.pi / 4) * r * r * 40, places=3
        )

    def testFilletTakesAPickedVertexAsItsNearestEdge(self):
        """The vertex (40, 40, 10) picked at (38, 40, 10), on the top back edge: the Fillet takes
        that edge, as its field's vertex click does (selection parity P6b)."""
        edge = self.topBackEdge()
        vertex = vertexAt(self.base, App.Vector(40, 40, 10))
        before = self.openWith("PartDesign_Fillet", (self.base, vertex, App.Vector(38, 40, 10)))
        self.assertEqual(self.modals, [])
        [fillet] = self.made("PartDesign::Fillet", before)
        self.assertEqual(list(fillet.Base[1]), [edge])
        self.close(ok=False)
        self.assertAlmostEqual(self.body.Shape.Volume, ENCLOSURE, places=3)

    def testFilletWithNothingItTakesOpensEmpty(self):
        """Only the XY plane: the Fillet opens empty, waiting for its first pick, with no modal;
        the plane is named. Cancel: the Enclosure unchanged."""
        before = self.openWith("PartDesign_Fillet", (self.xyPlane(), ""))
        self.assertEqual(self.modals, [])
        [fillet] = self.made("PartDesign::Fillet", before)
        self.assertEqual(list(fillet.Base[1]) if fillet.Base else [], [])
        self.assertIn(self.xyPlane().Label, self.status())
        self.close(ok=False)
        self.assertAlmostEqual(self.body.Shape.Volume, ENCLOSURE, places=3)

    def testExtrudeKeepsTheFaceAndLeavesOutAnEdge(self):
        """The top face and a top edge of the Enclosure: the Extrude's profile is the face alone
        (it refused both before), and the status bar names the edge. Cancel: unchanged."""
        top = faceAt(self.base, 10)
        edge = self.topBackEdge()
        before = self.openWith("PartDesign_Pad", (self.base, top), (self.base, edge))
        self.assertEqual(self.modals, [])
        [extrude] = self.made("PartDesign::Pad", before)
        self.assertIs(extrude.Profile[0], self.base)
        self.assertEqual(list(extrude.Profile[1]), [top])
        self.assertIn(edge, self.status())
        self.close(ok=False)
        self.assertAlmostEqual(self.body.Shape.Volume, ENCLOSURE, places=3)

    @siblingEraPath
    def testInBodyExtrudeKeepsTheFaceAndLeavesOutAnEdge(self):
        """The same on the in-Body path (no studio list on first use): the Pad in the Enclosure
        takes the top face alone; the edge is named. Cancel: unchanged."""
        top = faceAt(self.base, 10)
        edge = self.topBackEdge()
        before = self.openWith("PartDesign_Pad", (self.base, top), (self.base, edge))
        self.assertEqual(self.modals, [])
        [pad] = self.made("PartDesign::Pad", before)
        self.assertIs(pad.getParentGeoFeatureGroup(), self.body)
        self.assertIs(pad.Profile[0], self.base)
        self.assertEqual(list(pad.Profile[1]), [top])
        self.assertIn(edge, self.status())
        self.close(ok=False)
        self.assertAlmostEqual(self.body.Shape.Volume, ENCLOSURE, places=3)

    def testExtrudeKeepsTheEdgesOfAWire(self):
        """A closed square wire 10 x 10 at x 100..110 outside every part, its four edges
        selected: no solid, so its edges are the profile the field takes (review x7-r1 T2), none
        left out."""
        wire = self.doc.addObject("Part::Feature", "Wire")
        corners = [App.Vector(100, 0, 0), App.Vector(110, 0, 0), App.Vector(110, 10, 0),
                   App.Vector(100, 10, 0), App.Vector(100, 0, 0)]
        wire.Shape = Part.makePolygon(corners)
        self.doc.recompute()
        edges = ["Edge%d" % i for i in range(1, 5)]
        before = self.openWith("PartDesign_Pad", *[(wire, e) for e in edges])
        self.assertEqual(self.modals, [])
        [extrude] = self.made("PartDesign::Pad", before)
        self.assertIs(extrude.Profile[0], wire)
        self.assertEqual(sorted(extrude.Profile[1]), edges)
        self.assertNotIn("Left out of the selection", self.status())
        self.close(ok=False)

    def testAWrongPickIsALineInTheStatusBar(self):
        """ops#1455: "Set tip" with nothing selected: Onshape's keymap says it in the status bar,
        with nothing to click away; FreeCAD's keymap, or a hidden line, opens the window."""
        text = "Select exactly one Part Design feature or a body"
        bar = Gui.getMainWindow().statusBar()
        self.keymap("Onshape")
        self.select()
        line = bar.findChild(QtWidgets.QLabel, "actionLabel")
        # the second time with the button's tip up, which Qt shows in the line's place
        for tip in ("", "Moves the tip of the body"):
            line.clear()
            bar.showMessage(tip) if tip else bar.clearMessage()
            Gui.runCommand("PartDesign_MoveTip")
            pump(0.3)
            self.assertEqual(self.modals, [])
            self.assertIn(text, line.text())
            self.assertTrue(line.isVisibleTo(bar), "the line is covered")
        # hidden alone, by the status bar's menu
        chosen = App.ParamGet("User parameter:BaseApp/Preferences/StatusBar")
        self.addCleanup(chosen.SetBool, "actionLabel", chosen.GetBool("actionLabel", True))
        chosen.SetBool("actionLabel", False)
        Gui.runCommand("PartDesign_MoveTip")
        self.assertTrue(waitFor(lambda: self.modals), "said nowhere")
        self.assertIn(text, self.modals[0])
        chosen.SetBool("actionLabel", True)
        self.modals.clear()
        self.keymap("FreeCAD")
        Gui.runCommand("PartDesign_MoveTip")
        self.assertTrue(waitFor(lambda: self.modals), "no window")
        self.assertIn(text, self.modals[0])

    def testFreeCADKeymapKeepsTheRefusal(self):
        """Under the FreeCAD keymap an edge and the XY plane are refused whole, as before: the
        modal, and no Fillet."""
        self.keymap("FreeCAD")
        before = {o.Name for o in self.doc.Objects}
        self.select((self.base, self.topBackEdge()), (self.xyPlane(), ""))
        Gui.runCommand("PartDesign_Fillet")
        self.assertTrue(waitFor(lambda: self.modals), "no refusal")
        pump(0.2)
        self.assertEqual(self.made("PartDesign::Fillet", before), [])
        self.assertIn("works only on parts", self.modals[0])
