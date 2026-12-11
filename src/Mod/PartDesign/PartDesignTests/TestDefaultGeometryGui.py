# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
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
# *                                                                         *
# ***************************************************************************

"""Default planes: their look, the axes and the origin dot, one origin drawn per studio
(FreeCAD-CH, ops#1398, GUI V2; ops#1347).

Under the Onshape keymap the three default planes are drawn in one pale neutral colour with their
names (Top, Front, Right) at a corner, an Origin's axes only while a dialog raises them, its point
as a small dot, and a Body's own Origin never while the Body sits at its studio's origin. All of it
is the scene only: no saved property changes. Under FreeCAD's keymap the stock look stays.

Designed model: a studio (App::Part) holding parts A and B at its origin, each a 10 x 10 square
padded 5 on its own XY plane, and a ring revolved about the sketch's V axis in A."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui

from pivy import coin

from PartDesignTests.Scenarios import models
from PartDesignTests.TestOriginRaiseGui import KEYMAP, pump, waitFor

NEUTRAL = (0.80, 0.82, 0.86)  # ViewProviderPlane::applyLook
DARKER = (0.44, 0.45, 0.47)  # its name: NEUTRAL * 0.55


def nodes(root, kind):
    """Every node of the Coin type under root: the switches' hidden children and the node kits'
    parts included."""
    out = []

    def walk(node):
        if node.isOfType(kind.getClassTypeId()):
            out.append(node)
        if node.isOfType(coin.SoGroup.getClassTypeId()):
            for i in range(node.getNumChildren()):
                walk(node.getChild(i))
        elif node.isOfType(coin.SoBaseKit.getClassTypeId()):
            # The datum's graph sits in a SoShapeScale kit
            children = node.getChildren()
            for i in range(children.getLength() if children else 0):
                walk(children[i])

    walk(root)
    return out


def planeColours(vp):
    """The diffuse colours, rounded, of a plane's own materials: its face and outline's (0.85
    transparent) and its label's (opaque), after the datum's shape material."""
    out = []
    for m in nodes(vp.RootNode, coin.SoMaterial)[1:]:
        out.append(tuple(round(c, 2) for c in m.diffuseColor[0].getValue()))
    return out


def planeLabel(vp):
    """(the label's text, whether its switch shows it)."""
    text = nodes(vp.RootNode, coin.SoAsciiText)[0].string.getValues()[0]
    shown = any(
        s.whichChild.getValue() == coin.SO_SWITCH_ALL
        for s in nodes(vp.RootNode, coin.SoSwitch)
        if any(isinstance(c, coin.SoAsciiText) for c in s.getChildren())
    )
    return text, shown


def axisDrawn(axis):
    """The axis is drawn: shown (its mode switch, isVisible()) and its own switch on (the Onshape
    rule hides an Origin's axis outside a raise without touching isVisible(), ops#1398)."""
    switches = [s for s in nodes(axis.ViewObject.RootNode, coin.SoSwitch) if s.getName() == "AxisShown"]
    return axis.ViewObject.isVisible() and bool(switches) and switches[0].whichChild.getValue() != coin.SO_SWITCH_NONE


class TestDefaultGeometryGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        group = App.ParamGet(KEYMAP)
        cls.savedKeymap = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        pump()

    @classmethod
    def tearDownClass(cls):
        group = App.ParamGet(KEYMAP)
        if cls.savedKeymap is None:
            group.RemString("Keymap")
        else:
            group.SetString("Keymap", cls.savedKeymap)
        pump()

    def setUp(self):
        App.ParamGet(KEYMAP).RemString("Keymap")  # the fork's keymap, Onshape, is the default
        pump(0.3)
        self.doc = models.newDocument("DefaultGeometryGui")
        self.studio = self.doc.addObject("App::Part", "Studio")
        self.bodies = {}
        for name in ("A", "B"):
            body = self.doc.addObject("PartDesign::Body", name)
            self.studio.addObject(body)
            self.bodies[name] = body
            square = models.sketch(self.doc, name + "Sk", models.rectangle(0, 0, 10, 10), body)
            square.AttachmentSupport = [(models.originFeature(body, "XY_Plane"), "")]
            square.MapMode = "FlatFace"
            models.pad(body, square, 5, name=name + "Pad")
        body = self.bodies["A"]
        ring = models.sketch(self.doc, "RingSk", models.rectangle(5, 0, 8, 3), body)
        ring.AttachmentSupport = [(models.originFeature(body, "XZ_Plane"), "")]
        ring.MapMode = "FlatFace"
        self.revolve = body.newObject("PartDesign::Revolution", "Revolve")
        self.revolve.Profile = ring
        self.revolve.ReferenceAxis = (ring, ["V_Axis"])
        self.revolve.Angle = 360
        self.doc.recompute()
        self.assertTrue(self.revolve.isValid(), self.revolve.getStatusString())
        App.setActiveDocument(self.doc.Name)
        Gui.setActiveDocument(self.doc.Name)
        Gui.activateView("Gui::View3DInventor", True)
        Gui.ActiveDocument.ActiveView.setActiveObject("part", self.studio)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
        Gui.Selection.clearSelection()
        pump()

    def tearDown(self):
        if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
            Gui.ActiveDocument.resetEdit()
            pump(0.3)
        App.ParamGet(KEYMAP).RemString("Keymap")
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        pump(0.3)

    def setKeymap(self, name):
        group = App.ParamGet(KEYMAP)
        if name is None:
            group.RemString("Keymap")
        else:
            group.SetString("Keymap", name)
        pump(0.5)  # the view providers' delayed handlers

    def planes(self, origin):
        return {f.Role: f for f in origin.OriginFeatures if f.Role.endswith("_Plane")}

    def savedLook(self, origin):
        """What a save writes of the elements' look: ShapeAppearance and Visibility."""
        return {
            f.Name: (str(f.ViewObject.ShapeAppearance), f.ViewObject.Visibility, f.Visibility)
            for f in origin.OriginFeatures
        }

    # -- the tests --------------------------------------------------------------------------------

    def testPlanesLookUnderTheKeymap(self):
        """The studio's three planes: one neutral colour and their names at the corner under the
        Onshape keymap; their roles' colours and XY, XZ, YZ under FreeCAD's, the label hidden. The
        saved look (ShapeAppearance, Visibility) is the same under both."""
        origin = self.studio.Origin
        saved = self.savedLook(origin)
        names = {"XY_Plane": "Top", "XZ_Plane": "Front", "YZ_Plane": "Right"}
        for role, plane in self.planes(origin).items():
            colours = planeColours(plane.ViewObject)
            self.assertTrue(colours, role)
            # The face and outline neutral, the name a darker shade of it
            self.assertEqual(colours[0], NEUTRAL, (role, colours))
            self.assertIn(DARKER, colours, (role, colours))
            self.assertEqual(planeLabel(plane.ViewObject), (names[role], True), role)
        self.setKeymap("FreeCAD")
        stock = {"XY_Plane": "XY", "XZ_Plane": "XZ", "YZ_Plane": "YZ"}
        seen = set()
        for role, plane in self.planes(origin).items():
            colours = planeColours(plane.ViewObject)
            self.assertNotIn(NEUTRAL, colours, role)
            self.assertNotIn(DARKER, colours, role)
            # Stock materials: ambient as diffuse, the name's a copy of the face's
            ambients = [
                tuple(round(c, 2) for c in m.ambientColor[0].getValue())
                for m in nodes(plane.ViewObject.RootNode, coin.SoMaterial)[1:]
            ]
            self.assertEqual(ambients, colours, role)
            seen.add(colours[0])
            self.assertEqual(planeLabel(plane.ViewObject), (stock[role], False), role)
        self.assertEqual(len(seen), 3, seen)
        self.assertEqual(self.savedLook(origin), saved)
        self.setKeymap(None)
        for role, plane in self.planes(origin).items():
            self.assertEqual(planeColours(plane.ViewObject)[0], NEUTRAL, role)

    def testOriginIsASmallDot(self):
        """An Origin's point: a 0.8 mm dot under the Onshape keymap, the stock 2.5 mm under FreeCAD's."""
        point = next(f for f in self.studio.Origin.OriginFeatures if f.Role == "Origin")
        radius = lambda: round(nodes(point.ViewObject.RootNode, coin.SoSphere)[0].radius.getValue(), 2)
        self.assertEqual(radius(), 0.8)
        self.setKeymap("FreeCAD")
        self.assertEqual(radius(), 2.5)

    def testAxesDrawnOnlyWhileADialogTakesThem(self):
        """The studio's Origin shown with its axes' Visibility on: the axes are not drawn; Revolve's
        dialog raises them and they are drawn; after it, not; Visibility never changes. Under
        FreeCAD's keymap they are drawn as saved."""
        origin = self.studio.Origin
        origin.ViewObject.Visibility = True
        axes = [f for f in origin.OriginFeatures if f.Role.endswith("_Axis")]
        for axis in axes:
            axis.ViewObject.Visibility = True
        pump()
        self.assertTrue(origin.ViewObject.isVisible())
        self.assertEqual([axisDrawn(a) for a in axes], [False] * 3)
        # Shown all the same (the eye, Std_Isolate): only the drawing is held back
        self.assertEqual([a.ViewObject.isVisible() for a in axes], [True] * 3)
        Gui.ActiveDocument.setEdit(self.revolve.Name)
        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "no Revolve dialog")
        pump(0.5)
        self.assertTrue(any(axisDrawn(a) for a in axes))
        Gui.ActiveDocument.resetEdit()
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()))
        pump(0.3)
        self.assertEqual([axisDrawn(a) for a in axes], [False] * 3)
        self.assertEqual([a.ViewObject.Visibility for a in axes], [True] * 3)
        self.setKeymap("FreeCAD")
        self.assertEqual([axisDrawn(a) for a in axes], [True] * 3)

    def testBodyOriginAtTheStudiosIsNeverDrawn(self):
        """ops#1347: part A's own Origin, Visibility on (as NS88's 177 Body Origins), is not drawn
        while A sits at the studio's origin; moved, it is; moved back, not; under FreeCAD's
        keymap, it is. Its Visibility stays on throughout."""
        body = self.bodies["A"]
        own = body.Origin
        own.ViewObject.Visibility = True
        for f in own.OriginFeatures:
            f.ViewObject.Visibility = True
        pump()
        self.assertFalse(own.ViewObject.isVisible())
        body.Placement = App.Placement(App.Vector(50, 0, 0), App.Rotation())
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: own.ViewObject.isVisible()))
        body.Placement = App.Placement()
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: not own.ViewObject.isVisible()))
        self.setKeymap("FreeCAD")
        self.assertTrue(waitFor(lambda: own.ViewObject.isVisible()))
        self.setKeymap(None)
        self.assertTrue(waitFor(lambda: not own.ViewObject.isVisible()))
        self.assertTrue(own.ViewObject.Visibility)
        self.assertTrue(own.Visibility)

    def testHideAndShowAllPlanes(self):
        """Hide all planes hides the studio's three planes and its datum plane; Show all planes
        shows them (the Origin with its planes only, its axes hidden); both write Visibility, as
        the eye does."""
        origin = self.studio.Origin
        datum = self.bodies["A"].newObject("PartDesign::Plane", "DPlane")
        datum.AttachmentSupport = [(models.originFeature(self.bodies["A"], "XY_Plane"), "")]
        datum.MapMode = "FlatFace"
        datum.AttachmentOffset = App.Placement(App.Vector(0, 0, 20), App.Rotation())
        self.doc.recompute()
        planes = list(self.planes(origin).values())

        def drawn():
            return [origin.ViewObject.isVisible() and p.ViewObject.isVisible() for p in planes]

        Gui.runCommand("PartDesign_ShowAllPlanes")
        pump()
        self.assertEqual(drawn(), [True] * 3)
        self.assertTrue(datum.ViewObject.isVisible())
        self.assertTrue(origin.Visibility and all(p.Visibility for p in planes))
        axes = [f for f in origin.OriginFeatures if f.Role.endswith("_Axis")]
        self.assertEqual([axisDrawn(a) for a in axes], [False] * 3)
        Gui.runCommand("PartDesign_HideAllPlanes")
        pump()
        self.assertEqual(drawn(), [False] * 3)
        self.assertFalse(datum.ViewObject.isVisible())
        self.assertFalse(any(p.Visibility for p in planes))
        self.assertFalse(datum.Visibility)
        # A's own Origin was never drawn (ops#1347)
        self.assertFalse(self.bodies["A"].Origin.ViewObject.isVisible())
