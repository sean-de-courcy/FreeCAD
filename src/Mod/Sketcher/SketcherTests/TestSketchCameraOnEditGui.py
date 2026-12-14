# SPDX-License-Identifier: LGPL-2.1-or-later

"""The camera on sketch edit (ops#145): turning the view to the sketch is a preference,
Mod/Sketcher/General/OrientViewOnEdit, off by default. Off, opening a sketch doesn't move the
view at all (no turn, no fit); Sketcher_ViewSketch turns it on demand.

ops#1397 V4 (Ward, 12-11, question 5: "No, as Onshape"): the default stays off under the fork's
keymap, so entering a sketch keeps the camera (C2), and View normal to sketch
(Sketcher_ViewSketchNormal, in the sketch's right-click menus: TestContextMenuGui, TestFeaturesViewGui) turns the view normal
to a selected sketch, in edit or not (C7).

ops#1419: the shell has its own camera on sketch edit as an option (chshell/sketch.py: it faces
and fits the sketch, and gives the camera back on leaving; Shell/SketchFaceCamera). It is off by
default, for the same answer of Ward's (test_c2_the_shell_keeps_the_camera_by_default,
test_the_shell_option_turns_the_view_and_gives_it_back). The other tests are about Sketcher's own
rules and run with the shell's off, as SketcherGuiTestCase.setUp leaves it."""

import math
import re

import FreeCAD
import Part
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

V = FreeCAD.Vector

GENERAL_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher/General"
SHELL_PARAMS = "User parameter:BaseApp/Preferences/Shell"
VIEW_PARAMS = "User parameter:BaseApp/Preferences/View"
KEYMAP_PARAMS = "User parameter:BaseApp/Preferences/General"  # Keymap: "Onshape" (default) or "FreeCAD"

TOLERANCE = 1e-6


class TestSketchCameraOnEditGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.saved_params = []
        # Camera reads mustn't land mid-animation.
        self.set_param(VIEW_PARAMS, "Bool", "UseNavigationAnimations", False)

        self.doc = FreeCAD.newDocument("TestSketchCameraOnEditGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.Placement = FreeCAD.Placement(V(0, 0, 5), FreeCAD.Rotation(V(1, 0, 0), 30))
        self.doc.recompute()

        FreeCADGui.getMainWindow().show()
        self.view = FreeCADGui.ActiveDocument.ActiveView

    def tearDown(self):
        try:
            super().tearDown()
        finally:
            for path, kind, name, had, value in reversed(getattr(self, "saved_params", [])):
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

    def add_line(self, start, end):
        self.sketch.addGeometry(Part.LineSegment(start, end), False)
        self.doc.recompute()

    # The camera ------------------------------------------------------------------------------

    def camera(self):
        """Orientation (a Rotation), position (a Vector), the camera type, and its height or
        height angle and focal distance, read from the view."""
        text = self.view.getCamera()

        def field(name):
            match = re.search(r"\b" + name + r"\s+([-0-9.eE+ ]+)", text)
            return [float(v) for v in match.group(1).split()] if match else None

        return {
            "orientation": self.view.getCameraOrientation(),
            "position": V(*field("position")[:3]),
            "type": self.view.getCameraType(),
            "height": (field("height") or field("heightAngle") or [None])[0],
            "focal": field("focalDistance")[0],
        }

    def start_from_isometric(self):
        self.view.viewIsometric()
        self.view.fitAll()
        self.flush_gui(100)
        return self.camera()

    def set_edit(self):
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")

    def assert_same_rotation(self, actual, expected, message):
        """Quaternions up to sign."""
        a = actual.Q
        b = expected.Q
        same = all(abs(x - y) < TOLERANCE for x, y in zip(a, b))
        opposite = all(abs(x + y) < TOLERANCE for x, y in zip(a, b))
        self.assertTrue(same or opposite, f"{message}: expected {b}, got {a}")

    def assert_camera_unchanged(self, before, after):
        self.assert_same_rotation(
            after["orientation"], before["orientation"], "Expected the same orientation"
        )
        self.assertLess(
            (after["position"] - before["position"]).Length,
            TOLERANCE,
            f"Expected the same position {before['position']}, got {after['position']}",
        )
        self.assertAlmostEqual(after["height"], before["height"], delta=TOLERANCE)
        self.assertAlmostEqual(after["focal"], before["focal"], delta=TOLERANCE)

    # C1-C4 -------------------------------------------------------------------------------------

    def test_c1_preference_on_turns_the_view(self):
        """C1: with OrientViewOnEdit on, the view turns to the sketch's rotation."""
        self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", True)
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        self.start_from_isometric()

        self.set_edit()
        self.assert_same_rotation(
            self.camera()["orientation"], self.sketch.Placement.Rotation, "Expected the turn"
        )

    def test_c2_preference_off_keeps_the_view(self):
        """C2: with it off (the default), the camera doesn't change on edit. Align View to
        Sketch then turns it to the sketch."""
        self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", False)
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        before = self.start_from_isometric()

        self.set_edit()
        self.assert_camera_unchanged(before, self.camera())

        FreeCADGui.runCommand("Sketcher_ViewSketch")
        self.flush_gui(200)
        self.assert_same_rotation(
            self.camera()["orientation"],
            self.sketch.Placement.Rotation,
            "Expected Align View to Sketch to turn the view",
        )

    def test_c2_default_is_off(self):
        """The preference's default is off: without the entry, the camera doesn't change. Under
        the fork's keymap too (ops#1397 V4, Ward 12-11: "No, as Onshape")."""
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        group = FreeCAD.ParamGet(GENERAL_PARAMS)
        if "OrientViewOnEdit" in group.GetBools():
            self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", False)
            group.RemBool("OrientViewOnEdit")
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        before = self.start_from_isometric()

        self.set_edit()
        self.assert_camera_unchanged(before, self.camera())

    def test_c2_the_shell_keeps_the_camera_by_default(self):
        """Without the shell's SketchFaceCamera entry, entering a sketch leaves the camera where
        it is, also a second after (the option's fit comes 0.9 s after its turn), and so does
        leaving it."""
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.set_param(SHELL_PARAMS, "Bool", "SketchFaceCamera", False)
        FreeCAD.ParamGet(SHELL_PARAMS).RemBool("SketchFaceCamera")
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        before = self.start_from_isometric()

        self.set_edit()
        self.flush_gui(1200)
        self.assert_camera_unchanged(before, self.camera())
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(300)
        self.assert_camera_unchanged(before, self.camera())

    def test_the_shell_option_turns_the_view_and_gives_it_back(self):
        """With Shell/SketchFaceCamera on, the view turns to the sketch as it opens, and leaving
        the sketch gives the camera back."""
        self.set_param(SHELL_PARAMS, "Bool", "SketchFaceCamera", True)
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        before = self.start_from_isometric()

        self.set_edit()
        self.flush_gui(1300)
        self.assert_same_rotation(
            self.camera()["orientation"], self.sketch.Placement.Rotation, "Expected the turn"
        )
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(400)
        self.assert_camera_unchanged(before, self.camera())

    def test_c3_force_ortho_and_restore_still_work(self):
        """C3: off, with RestoreCamera and ForceOrtho: in edit the camera is orthographic at
        the same orientation; after the edit, the recorded type and orientation are back."""
        self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", False)
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        self.sketch.ViewObject.RestoreCamera = True
        self.sketch.ViewObject.ForceOrtho = True
        self.view.setCameraType("Perspective")
        self.flush_gui(50)
        before = self.start_from_isometric()
        self.assertEqual(before["type"], "Perspective")

        self.set_edit()
        during = self.camera()
        self.assertEqual(during["type"], "Orthographic")
        self.assert_same_rotation(
            during["orientation"], before["orientation"], "Expected the same orientation in edit"
        )

        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(200)
        after = self.camera()
        self.assertEqual(after["type"], "Perspective")
        self.assert_same_rotation(
            after["orientation"], before["orientation"], "Expected the orientation restored"
        )

    def test_c4_no_fit_to_far_geometry(self):
        """C4 (Q5: no view change at all): off, a sketch whose only line is far outside the
        view doesn't make the view fit it."""
        self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", False)
        helper = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        before = self.start_from_isometric()  # fits the box only

        self.add_line(V(1000, 1000, 0), V(1010, 1000, 0))
        self.flush_gui(50)
        self.set_edit()
        self.assert_camera_unchanged(before, self.camera())
        self.assertIsNotNone(helper)

    def axis_points(self, name):
        """The two ends of an edit-mode axis (sketch coordinates), read from the scene graph."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName(coin.SbName(name))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.apply(self.view.getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, f"Expected the {name} node in edit mode")
        points = coin.cast(path.getTail(), "SoCoordinate3").point
        return [points[i].getValue() for i in range(points.getNum())]

    def test_c5_axes_follow_the_unchanged_camera(self):
        """C5: off, the camera doesn't move on edit, but the axes still span the view at once.
        They were only sized on a camera change, so they kept uninitialised ends; fitAll
        included them and set an infinite camera height, and the grid then wrote outside its
        vertex array (the crash in the OVP tests)."""
        self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", False)
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        self.start_from_isometric()  # the line, and with it the sketch origin, in view

        self.set_edit()
        h_axis = self.axis_points("RootCrossHCoordinate")
        v_axis = self.axis_points("RootCrossVCoordinate")
        for point in h_axis + v_axis:
            self.assertTrue(all(math.isfinite(c) for c in point), f"Axis end {point}")
        h_min, h_max = sorted(p[0] for p in h_axis)
        self.assertLess(h_min, 0.0, f"Expected the H axis to span the view, got {h_axis}")
        self.assertGreater(h_max, 10.0, f"Expected the H axis to span the view, got {h_axis}")
        v_min, v_max = sorted(p[1] for p in v_axis)
        self.assertLess(v_min, 0.0, f"Expected the V axis to span the view, got {v_axis}")
        self.assertGreater(v_max, 0.0, f"Expected the V axis to span the view, got {v_axis}")

        self.view.fitAll()
        self.flush_gui(100)
        height = self.camera()["height"]
        self.assertTrue(math.isfinite(height) and height < 1e6, f"Camera height {height}")

    # C6: the grid with a camera it can't draw for (ops#175) -------------------------------------

    def grid_part_count(self):
        """The number of grid parts (line sets with their styles) under the edit mode's
        GridRoot: none while the grid is off or too dense."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName(coin.SbName("GridRoot"))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.apply(self.view.getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, "Expected the grid's root in edit mode")
        return coin.cast(path.getTail(), "SoSeparator").getNumChildren()

    def test_c6_grid_with_a_non_finite_camera(self):
        """C6: with the grid shown (fixed 1 mm spacing), an orthographic camera of infinite
        height, and then one centred 1e12 mm away, leave no grid (too dense, or line offsets
        beyond what an int holds) instead of writing outside the grid's vertex array (the
        overflow the grid's guard stops, ops#145). A camera 30 mm high over the sketch then
        draws the grid again."""
        self.set_param(GENERAL_PARAMS, "Bool", "OrientViewOnEdit", True)
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        self.view.setCameraType("Orthographic")
        self.set_edit()
        view_provider = self.sketch.ViewObject
        view_provider.GridAuto = False
        view_provider.GridSize = 1.0
        view_provider.ShowGrid = True
        self.flush_gui(100)
        self.assertGreater(self.grid_part_count(), 0, "Expected the grid in the fitted view")

        camera = self.view.getCameraNode()
        height = camera.height.getValue()
        position = camera.position.getValue().getValue()  # a copy: the field's SbVec3f is live

        camera.height.setValue(math.inf)
        self.flush_gui(100)
        self.assertEqual(self.grid_part_count(), 0, "Expected no grid for an infinite height")

        camera.height.setValue(height)
        self.flush_gui(100)
        self.assertGreater(self.grid_part_count(), 0, "Expected the grid back")

        far = list(position)
        far[0] += 1e12
        camera.position.setValue(far)
        self.flush_gui(100)
        self.assertEqual(self.grid_part_count(), 0, "Expected no grid 1e12 mm away")

        camera.position.setValue(position)
        self.flush_gui(100)
        self.assertGreater(self.grid_part_count(), 0, "Expected the grid back")

    # C7: View normal to sketch (ops#1397 V4) -------------------------------------------------------

    def test_c7_view_sketch_turns_to_the_selected_sketch(self):
        """C7: Sketcher_ViewSketchNormal (View normal to sketch in the sketch's right-click
        menus) turns the view normal to a selected sketch without opening it, and to the sketch in edit,
        whose entry kept the camera."""
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        self.start_from_isometric()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        FreeCADGui.runCommand("Sketcher_ViewSketchNormal")
        self.flush_gui(200)
        self.assert_same_rotation(
            self.camera()["orientation"], self.sketch.Placement.Rotation, "Expected the turn"
        )
        self.assertIsNone(FreeCADGui.ActiveDocument.getInEdit(), "the command opened the sketch")
        FreeCADGui.Selection.clearSelection()

        before = self.start_from_isometric()
        self.set_edit()
        self.assert_camera_unchanged(before, self.camera())
        FreeCADGui.runCommand("Sketcher_ViewSketchNormal")
        self.flush_gui(200)
        self.assert_same_rotation(
            self.camera()["orientation"], self.sketch.Placement.Rotation, "Expected the turn in edit"
        )

    # V3: the sketch's axes subdued under the fork's keymap (ops#1397) ------------------------------

    def node(self, name, kind):
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName(coin.SbName(name))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.apply(self.view.getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, f"Expected the {name} node in edit mode")
        return coin.cast(path.getTail(), kind)

    def axis_style(self):
        """The visible axes' line width, and per axis its colour and transparency."""
        style = {"width": self.node("RootCrossDrawStyle", "SoDrawStyle").lineWidth.getValue()}
        for axis in ("H", "V"):
            material = self.node(f"RootCross{axis}Materials", "SoMaterial")
            style[axis] = (tuple(material.diffuseColor[0].getValue()), material.transparency[0])
        return style

    def axis_span(self, name, index):
        ends = sorted(p[index] for p in self.axis_points(name))
        return ends[0], ends[1]

    def nudge_camera(self):
        """A camera change, which sizes the axes again."""
        camera = self.view.getCameraNode()
        position = list(camera.position.getValue().getValue())
        position[0] += 1e-3
        camera.position.setValue(position)
        self.flush_gui(100)

    def test_v3_axes_subdued_under_the_keymap(self):
        """V3: under the fork's keymap the axes are 1 px wide (half FreeCAD's 2), a neutral grey
        at half transparency, and cross a rectangle around the geometry and the origin (a margin
        of a fifth of the geometry's size at least) instead of the whole view; they follow new
        geometry; a selected axis is still highlighted. Without the keymap, FreeCAD's axes."""
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.add_line(V(0, 0, 0), V(10, 0, 0))
        self.view.setCameraType("Orthographic")
        self.start_from_isometric()
        self.set_edit()
        subdued = self.axis_style()
        for axis in ("H", "V"):
            color, transparency = subdued[axis]
            self.assertTrue(all(abs(c - 0.45) < 1e-3 for c in color), f"{axis} colour {color}")
            self.assertAlmostEqual(transparency, 0.5, places=3)
        h_min, h_max = self.axis_span("RootCrossHCoordinate", 0)
        v_min, v_max = self.axis_span("RootCrossVCoordinate", 1)
        self.assertLessEqual(h_min, -2.0 + 1e-3)
        self.assertGreaterEqual(h_max, 12.0 - 1e-3)
        self.assertLessEqual(v_min, -2.0 + 1e-3)
        self.assertGreaterEqual(v_max, 2.0 - 1e-3)

        # Zoomed out: FreeCAD's axes span the view, the subdued ones a twelfth of it each side
        camera = self.view.getCameraNode()
        camera.height.setValue(camera.height.getValue() * 20)
        self.flush_gui(100)
        sub_min, sub_max = self.axis_span("RootCrossHCoordinate", 0)
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "FreeCAD")
        self.nudge_camera()
        full_min, full_max = self.axis_span("RootCrossHCoordinate", 0)
        self.assertLess(sub_max - sub_min, 0.5 * (full_max - full_min))
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.nudge_camera()

        # New geometry: the axes follow it
        self.add_line(V(0, 0, 0), V(400, 0, 0))
        self.flush_gui(100)
        h_min, h_max = self.axis_span("RootCrossHCoordinate", 0)
        self.assertGreaterEqual(h_max, 400.0 + 80.0 - 1e-3)

        # A selected axis is highlighted, as before
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "H_Axis")
        self.flush_gui(100)
        color = self.axis_style()["H"][0]
        self.assertFalse(all(abs(c - 0.45) < 1e-3 for c in color), f"H colour {color} when selected")
        FreeCADGui.Selection.clearSelection()

        width = subdued["width"]
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "FreeCAD")
        self.set_edit()
        plain = self.axis_style()
        self.assertAlmostEqual(plain["width"], 2 * width, places=3)
        for axis in ("H", "V"):
            color, transparency = plain[axis]
            self.assertFalse(all(abs(c - 0.45) < 1e-3 for c in color), f"{axis} colour {color}")
