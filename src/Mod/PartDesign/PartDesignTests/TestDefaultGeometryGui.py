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

import math
import unittest

import FreeCAD as App
import FreeCADGui as Gui

from pivy import coin
from PySide import QtCore, QtGui, QtWidgets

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


class TestOverlappingPlanesGui(unittest.TestCase):
    """Where the default planes overlap in the view, the nearest one is hovered and clicked
    (ops#1454): they are picked on top of everything, which left them no depth, so Top came first.

    Designed scene: a studio with its three planes and no part. Each plane is drawn over the
    square 8..62 of its two positive axes. Along each view direction below, the line through the
    first plane's point goes on through the second plane and misses the third.

    An axis, or an edge or a vertex of a part, comes before a plane, and at one place there is one
    answer, whatever was hovered before (ops#1522): these tests add the axes or a box."""

    # view direction, point on the nearer plane, its role, the point behind it
    OVERLAPS = (
        ((-1, 1, -1), (50, 0, 20), "XZ_Plane", (30, 20, 0)),
        ((-1, 1, -1), (20, 0, 50), "XZ_Plane", (0, 20, 30)),
        ((1, -1, -1), (0, 50, 20), "YZ_Plane", (20, 30, 0)),
        ((1, -1, -1), (0, 20, 50), "YZ_Plane", (20, 0, 30)),
        ((-1, 1, 1), (20, 20, 0), "XY_Plane", (0, 40, 20)),
        ((1, -1, 1), (20, 20, 0), "XY_Plane", (40, 0, 20)),
    )

    def setUp(self):
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.doc = models.newDocument("OverlappingPlanesGui")
        self.studio = self.doc.addObject("App::Part", "Studio")
        self.studio.Origin.ViewObject.Visibility = True
        for feature in self.studio.Origin.OriginFeatures:
            feature.ViewObject.Visibility = feature.Role.endswith("_Plane")
        self.doc.recompute()
        App.setActiveDocument(self.doc.Name)
        Gui.setActiveDocument(self.doc.Name)
        Gui.activateView("Gui::View3DInventor", True)
        self.view = Gui.ActiveDocument.ActiveView
        Gui.Selection.clearSelection()
        pump()
        self.view.setCameraType("Orthographic")
        pump(0.2)

    def tearDown(self):
        Gui.Selection.clearSelection()
        App.closeDocument(self.doc.Name)
        pump()

    def look(self, direction, height=150, scale=1.0):
        """Turns the view along \a direction, \a height high, with the planes' overlap in the
        middle. The planes keep their size on the screen: zoomed in they are small in the scene.
        Off screen nothing is rendered, which would set that, so \a scale does."""
        for plane in self.studio.Origin.OriginFeatures:
            if plane.Role.endswith("_Plane"):
                node = nodes(plane.ViewObject.RootNode, coin.SoScale)[0]
                node.scaleFactor.setValue(scale, scale, scale)
        camera = self.view.getCameraNode()
        target = App.Vector(30, 30, 30) * scale
        camera.position.setValue(*(target - App.Vector(*direction) * 200))
        camera.pointAt(coin.SbVec3f(*target), coin.SbVec3f(0, 0, 1))
        camera.height.setValue(height)
        # Off screen nothing is rendered, so nothing fits the clipping planes to the scene
        camera.nearDistance.setValue(1)
        camera.farDistance.setValue(1000)
        pump(0.3)
        self.scale = self.drawnScale()

    def drawnScale(self):
        """The planes keep their size on the screen: what one of their units is in the scene."""
        plane = next(f for f in self.studio.Origin.OriginFeatures if f.Role == "XY_Plane")
        search = coin.SoSearchAction()
        search.setNode(nodes(plane.ViewObject.RootNode, coin.SoCoordinate3)[0])
        search.setSearchingAll(True)
        searching = coin.SoBaseKit.isSearchingChildren()
        coin.SoBaseKit.setSearchingChildren(True)
        try:
            search.apply(self.view.getSceneGraph())
        finally:
            coin.SoBaseKit.setSearchingChildren(searching)
        self.assertIsNotNone(search.getPath())
        matrix = coin.SoGetMatrixAction(coin.SbViewportRegion(*self.view.getSize()))
        matrix.apply(search.getPath())
        return matrix.getMatrix().multVecMatrix(coin.SbVec3f(1, 0, 0)).getValue()[0]

    def at(self, *point):
        """The widget point over a point given in the planes' units."""
        x, y = self.view.getPointOnViewport(App.Vector(*point) * self.scale)
        width, height = self.view.getSize()
        if width < height:
            # The viewer shows more in a tall window, which getPointOnViewport leaves out
            x = width / 2 + (x - width / 2) * width / height
            y = height / 2 + (y - height / 2) * width / height
        viewport = self.view.graphicsView().viewport()
        ratio = viewport.devicePixelRatioF()
        point = QtCore.QPoint(round(x / ratio), round(viewport.height() - y / ratio))
        self.assertTrue(viewport.rect().contains(point), point)
        return point

    def mouse(self, kind, point, button=QtCore.Qt.NoButton, buttons=QtCore.Qt.NoButton):
        viewport = self.view.graphicsView().viewport()
        event = QtGui.QMouseEvent(
            kind,
            QtCore.QPointF(point),
            QtCore.QPointF(viewport.mapToGlobal(point)),
            button,
            buttons,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)
        pump(0.1)

    def role(self, name, subs):
        """The plane, or the element (Edge1), that a (pre)selection names."""
        obj = self.doc.getObject(name) if name else None
        if obj is None:
            return None
        element = subs[0].rsplit(".", 1)[-1] if subs else ""
        if element:
            return element
        found = obj.getSubObject(subs[0], 1) if subs and subs[0] else obj
        return getattr(found, "Role", found.Name)

    def hovered(self, point):
        self.mouse(QtCore.QEvent.MouseMove, QtCore.QPoint(3, 3))
        self.mouse(QtCore.QEvent.MouseMove, point)
        sel = Gui.Selection.getPreselection()
        return self.role(sel.ObjectName, sel.SubElementNames)

    def clicked(self, point):
        left = QtCore.Qt.LeftButton
        Gui.Selection.clearSelection()
        self.mouse(QtCore.QEvent.MouseMove, point)
        self.mouse(QtCore.QEvent.MouseButtonPress, point, left, left)
        self.mouse(QtCore.QEvent.MouseButtonRelease, point, left)
        pump(0.3)
        sel = Gui.Selection.getSelectionEx("", 0)
        self.assertEqual(len(sel), 1, sel)
        return self.role(sel[0].ObjectName, sel[0].SubElementNames)

    def testAPlaneDrawnLargeLeavesTheOthersTheirs(self):
        """A plane hovered or selected is drawn over -62..62. From -x, -y and above, Right so drawn
        lies before Top's (24, 20): Top is picked there, as with nothing hovered or selected."""
        self.look((1, 1, -1))
        right, top = self.at(0, 40, 20), self.at(24, 20, 0)
        self.assertLessEqual((top - self.at(0, -4, 24)).manhattanLength(), 2)
        self.assertEqual(self.hovered(top), "XY_Plane")
        self.assertEqual(self.hovered(right), "YZ_Plane")
        self.mouse(QtCore.QEvent.MouseMove, top)
        sel = Gui.Selection.getPreselection()
        self.assertEqual(self.role(sel.ObjectName, sel.SubElementNames), "XY_Plane")
        self.assertEqual(self.clicked(right), "YZ_Plane")
        self.assertEqual(self.hovered(top), "XY_Plane")

    def testHoverHoldsAtASquaresEdge(self):
        """A square's outline is picked from up to 5 pixels away, the plane is then drawn larger,
        and the mouse, still outside the square, stays on it: every move there gives one answer,
        and a click takes it. Farther out it is the plane behind, as steadily."""
        # view direction, point on the nearer plane's edge, the way out, its role, whether the
        # plane behind (Top) goes on under the 8 pixels outside
        edges = (
            ((-1, 1, -1), (40, 0, 8), (0, 0, -1), "XZ_Plane", False),
            ((-1, 1, -1), (8, 0, 40), (-1, 0, 0), "XZ_Plane", False),
            ((-1, 2, -1), (40, 0, 8), (0, 0, -1), "XZ_Plane", True),
            ((2, -1, -1), (0, 40, 8), (0, 0, -1), "YZ_Plane", True),
            ((1, -1, -1), (0, 40, 8), (0, 0, -1), "YZ_Plane", False),
        )
        for direction, edge, out, role, topBehind in edges:
            self.look(direction)
            for pixels in (1, 3, 8) if topBehind else (1, 3):
                with self.subTest(direction=direction, edge=edge, pixels=pixels):
                    self.checkHoverHolds(edge, out, pixels, "XY_Plane" if pixels == 8 else role)

    def testHoverHoldsZoomedIn(self):
        """Zoomed in, the planes are small in the scene. In the home view Front's inner edges lie
        over Right's and Top's, here 0.4 mm before them: the outline of the plane behind, that near
        in the scene, must not win over Front once Front is hovered."""
        edges = (((8, 0, 40), (-1, 0, 0)), ((40, 0, 8), (0, 0, -1)))
        for edge, out in edges:
            self.look((-1, 1, -1), height=15, scale=0.03)
            for pixels in (0, 1, 3):
                with self.subTest(edge=edge, pixels=pixels):
                    self.checkHoverHolds(edge, out, pixels, "XZ_Plane")

    def checkHoverHolds(self, edge, out, pixels, role):
        """Four moves of the mouse at one place, so many \a pixels \a out from a point of a square's
        \a edge, and a click there all give the plane \a role."""
        start = self.at(*edge)
        step = self.at(*(a + 10 * b for a, b in zip(edge, out))) - start
        length = math.hypot(step.x(), step.y())
        self.checkOneAnswer(
            start
            + QtCore.QPoint(
                round(step.x() * pixels / length), round(step.y() * pixels / length)
            ),
            role,
        )

    def checkOneAnswer(self, at, role):
        """Four moves of the mouse at the widget point \a at and a click there all give \a role."""
        Gui.Selection.clearSelection()
        seen = [self.hovered(at)]
        for _ in range(3):
            self.mouse(QtCore.QEvent.MouseMove, at)
            sel = Gui.Selection.getPreselection()
            seen.append(self.role(sel.ObjectName, sel.SubElementNames))
        self.assertEqual(seen, [role] * 4)
        self.assertEqual(self.clicked(at), role, "clicked")

    def testTheNearestPlaneIsPicked(self):
        for direction, point, role, behind in self.OVERLAPS:
            with self.subTest(direction=direction, point=point):
                self.look(direction)
                at = self.at(*point)
                self.assertLessEqual((at - self.at(*behind)).manhattanLength(), 2)
                self.assertEqual(self.hovered(at), role, "hovered")
                self.assertEqual(self.clicked(at), role, "clicked")

    # -- beside an axis or a part (ops#1522) ------------------------------------------------------

    def addBox(self, base, size):
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = size
        box.Placement.Base = App.Vector(*base)
        self.studio.addObject(box)
        self.doc.recompute()
        pump(0.2)
        return box

    def element(self, box, kind, *point):
        """The name of the box's edge, vertex or face with its middle at \a point."""
        shapes = getattr(box.Shape, {"Vertex": "Vertexes", "Edge": "Edges", "Face": "Faces"}[kind])
        for i, shape in enumerate(shapes):
            middle = shape.Point if kind == "Vertex" else shape.CenterOfMass
            if middle.isEqual(App.Vector(*point), 1e-6):
                return "%s%d" % (kind, i + 1)
        self.fail("no %s at %s" % (kind, point))

    def showAxes(self):
        group = App.ParamGet(KEYMAP)
        before = group.GetString("Keymap", "")
        if before:
            self.addCleanup(group.SetString, "Keymap", before)
        else:
            self.addCleanup(group.RemString, "Keymap")
        group.SetString("Keymap", "FreeCAD")  # Onshape's: none outside a dialog
        for feature in self.studio.Origin.OriginFeatures:
            if feature.Role.endswith("_Axis"):
                feature.ViewObject.Visibility = True
        pump()

    def lookWithAxes(self, direction, height, scale):
        self.look(direction, height=height, scale=scale)
        for feature in self.studio.Origin.OriginFeatures:
            node = nodes(feature.ViewObject.RootNode, coin.SoScale)[0]
            node.scaleFactor.setValue(scale, scale, scale)
        pump(0.1)

    def testAnAxisComesBeforeAPlane(self):
        """Front seen nearly edge-on: its inner edge is drawn 1 to 5 pixels beside the Z axis."""
        self.showAxes()
        for height, scale in ((40, 0.27), (15, 0.1)):
            self.lookWithAxes((-1, 0.15, -0.3), height, scale)
            axis = self.at(0, 0, 40)
            for pixels in range(-3, 4):
                with self.subTest(height=height, pixels=pixels):
                    self.checkOneAnswer(axis + QtCore.QPoint(pixels, 0), "Z_Axis")

    def testWhatIsDrawnOnTopComesBeforeAPlane(self):
        """A dragger's arrow over Front: it belongs to no object, is picked on top as the planes are
        and comes before them in the scene. Nothing is highlighted there, whether Front was hovered
        before or not, nor over what the hover adds to Front."""
        self.look((-1, 1, -1))
        arrow = coin.SoSeparator()
        onTop = coin.SoPickStyle()
        onTop.style = coin.SoPickStyle.SHAPE_ON_TOP
        place = coin.SoTranslation()
        ball = coin.SoSphere()
        ball.radius = 4
        for node in (onTop, place, ball):
            arrow.addChild(node)
        scene = self.view.getSceneGraph()
        scene.insertChild(arrow, 0)
        try:
            for point in ((35, 0, 35), (-20, 0, 50)):
                with self.subTest(point=point):
                    place.translation.setValue(*point)
                    self.assertEqual(self.hovered(self.at(50, 0, 20)), "XZ_Plane")
                    for _ in range(3):
                        self.mouse(QtCore.QEvent.MouseMove, self.at(*point))
                        self.assertEqual(Gui.Selection.getPreselection().ObjectName, "")
                    self.assertIsNone(self.hovered(self.at(*point)))
        finally:
            scene.removeChild(arrow)

    def testAPartsEdgeComesBeforeAPlane(self):
        """A box before Front, inside Front's square in the view, zoomed out and in: beside the box,
        its lower edge and a corner on it are taken."""
        for height, scale in ((150, 1.0), (15, 0.1)):
            size = [v * scale for v in (20, 10, 10)]
            box = self.addBox([v * scale for v in (30, -10, 40)], size)
            self.look((-1, 1, -1), height=height, scale=scale)
            edge = self.element(box, "Edge", *(v * scale for v in (40, -10, 40)))
            corner = self.element(box, "Vertex", *(v * scale for v in (30, -10, 40)))
            for point, name, pixels in (
                ((40, -10, 40), edge, 1),
                ((40, -10, 40), edge, 3),
                ((30, -10, 40), corner, 1),
            ):
                with self.subTest(height=height, name=name, pixels=pixels):
                    self.checkOneAnswer(self.at(*point) + QtCore.QPoint(0, pixels), name)
            self.doc.removeObject(box.Name)

    def testAnEdgeInAPlaneHasOneAnswer(self):
        """A box standing on Front at Front's inner corner, zoomed in: its edges in Front lie beside
        Front's own outline, where the highlight went back and forth."""
        box = self.addBox((0.8, 0, 0.8), (2, 1, 1))
        self.look((-1, 1, -1), height=15, scale=0.1)
        for point in ((1.8, 0, 0.8), (0.8, 0, 1.3)):
            name = self.element(box, "Edge", *point)
            at = self.at(*(v / self.scale for v in point))
            for pixels in (-2, 0, 2):
                with self.subTest(name=name, pixels=pixels):
                    across = (0, pixels) if point[0] > 1 else (pixels, 0)
                    self.checkOneAnswer(at + QtCore.QPoint(*across), name)

    def testAPlaneDrawnLargeLeavesAPartItsFace(self):
        """Front, hovered or selected, is drawn over -62..62: a part's face there, beside its square
        at rest, stays the part's. Where there is nothing else, Front keeps the hover."""
        box = self.addBox((-40, 0, 20), (10, 10, 10))
        self.look((-1, 1, -1))
        face = self.element(box, "Face", -35, 0, 25)
        front, onBox, free = self.at(50, 0, 20), self.at(-35, 0, 25), self.at(-20, 0, 50)
        self.assertEqual(self.hovered(front), "XZ_Plane")
        for place, name in ((free, "XZ_Plane"), (onBox, face), (onBox, face)):
            self.mouse(QtCore.QEvent.MouseMove, place)
            sel = Gui.Selection.getPreselection()
            self.assertEqual(self.role(sel.ObjectName, sel.SubElementNames), name)
        self.assertEqual(self.clicked(front), "XZ_Plane")
        self.assertEqual(self.hovered(onBox), face)
