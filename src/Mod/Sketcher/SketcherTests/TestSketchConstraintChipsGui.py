# SPDX-License-Identifier: LGPL-2.1-or-later

"""Constraint chips (ops#1402, GUI row V5; Ward 12-11, question 2: Onshape's marks are boxes).

Under the fork's keymap each constraint icon group is drawn as a chip: the theme's surface colour,
a 1 px border, rounded, FreeCAD's own pictogram tinted dark, 16 px on screen. The chip is the pick
rectangle. A coincident constraint gets a chip beside its point, away from the curves. Under
FreeCAD's keymap a coincident constraint has no icon, as before. Drawing only."""

import FreeCAD
import Part
import Sketcher
import SketcherGui
from SketcherTests.GuiTestCase import FreeCADGui, QtGui, SketcherGuiTestCase

V = FreeCAD.Vector

GENERAL_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher/General"
KEYMAP_PARAMS = "User parameter:BaseApp/Preferences/General"  # Keymap: "Onshape" (default) or "FreeCAD"

CHIP = 16  # the chip's side at a device pixel ratio of 1
FIRST_ICON = 2  # ConstraintNodePosition::FirstIconIndex
FIRST_ID = 3  # ConstraintNodePosition::FirstConstraintIdIndex


class TestSketchConstraintChipsGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.saved_params = []
        self.set_param(GENERAL_PARAMS, "Bool", "ShowConstraints", True)
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "Onshape")
        self.doc = FreeCAD.newDocument("TestSketchConstraintChipsGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        FreeCADGui.getMainWindow().show()
        self.view = FreeCADGui.ActiveDocument.ActiveView

    def tearDown(self):
        FreeCADGui.Selection.clearPreselection()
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

    # Building and viewing ------------------------------------------------------------------------

    def line(self, start, end):
        return self.sketch.addGeometry(Part.LineSegment(start, end), False)

    def enter(self):
        self.doc.recompute()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(100)
        self.fix_view_height(self.view)
        self.view.viewTop()
        self.flush_gui(50)
        self.view.fitAll()
        self.flush_gui(150)

    def leave(self):
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)

    def rectangle(self):
        """A 40 x 20 rectangle as the rectangle tool builds it: four lines, four coincident
        corners, two horizontal and two vertical. Returns the corners' constraint indices and
        points, and the rectangle's centre."""
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        lines = [self.line(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        coincident = {}
        for i in range(4):
            index = self.sketch.addConstraint(
                Sketcher.Constraint("Coincident", lines[i], 2, lines[(i + 1) % 4], 1)
            )
            coincident[index] = corners[(i + 1) % 4]
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", lines[0]))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", lines[2]))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[1]))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", lines[3]))
        return coincident, V(20, 10, 0)

    # The scene graph ----------------------------------------------------------------------------

    def constraint_node(self, index):
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName(coin.SbName("ConstraintGroup"))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.apply(self.view.getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, "Expected the ConstraintGroup node in edit mode")
        group = coin.cast(path.getTail(), "SoGroup")
        return coin.cast(group.getChild(index), "SoSeparator")

    def first_icon(self, index):
        """(width, height, pixels as (r, g, b, a) rows) of the constraint's first icon, and the ids
        its icon stands for. SoSFImage.getValue() can't be read from pivy (it decodes the bytes as
        text), so the field's text form is parsed: "w h nc" then one 0xRRGGBBAA per pixel."""
        from pivy import coin

        sep = self.constraint_node(index)
        if sep.getNumChildren() <= FIRST_ID:
            return None, None
        image = coin.cast(sep.getChild(FIRST_ICON), "SoImage")
        info = coin.cast(sep.getChild(FIRST_ID), "SoInfo")
        # An icon merged into another's image keeps no ids ("<Undefined info>")
        words = info.string.getValue().getString().split(",")
        ids = {int(i) for i in words if i.strip().isdigit()}
        text = image.image.get()
        text = text.getString() if hasattr(text, "getString") else str(text)
        words = text.split()
        width, height, components = int(words[0]), int(words[1]), int(words[2])
        if not width or not height:
            return (0, 0, []), ids
        self.assertEqual(components, 4, "Expected an RGBA chip")
        values = [int(w, 16) for w in words[3 : 3 + width * height]]
        pixels = [
            [
                ((v >> 24) & 255, (v >> 16) & 255, (v >> 8) & 255, v & 255)
                for v in values[row * width : (row + 1) * width]
            ]
            for row in range(height)
        ]
        return (width, height, pixels), ids

    # Picking ------------------------------------------------------------------------------------

    def hits(self, center, name, span):
        """The viewport points within span pixels of center where the preselection is name."""
        found = []
        for dy in range(-span, span + 1):
            for dx in range(-span, span + 1):
                point = (center[0] + dx, center[1] + dy)
                info = SketcherGui.getActiveSketchPreselection(point)
                if info and name in (info.get("SubElementNames") or []):
                    found.append(point)
        return found

    def viewport_point(self, world):
        return tuple(int(round(v)) for v in self.view.getPointOnViewport(world))

    # Tests --------------------------------------------------------------------------------------

    def test_a_horizontal_and_equal_line_draws_two_chips(self):
        """The row's first unit: a horizontal line equal to another; its two icons merge into one
        image of two chips, each a filled surface with a dark pictogram."""
        bottom = self.line(V(0, 0, 0), V(30, 0, 0))
        top = self.line(V(0, 15, 0), V(30, 15, 0))
        horizontal = self.sketch.addConstraint(Sketcher.Constraint("Horizontal", bottom))
        equal = self.sketch.addConstraint(Sketcher.Constraint("Equal", bottom, top))
        self.enter()

        merged = None
        seen = []
        for index in (horizontal, equal):
            image, ids = self.first_icon(index)
            seen.append((index, image[:2] if image else None, ids))
            if image and image[0] and {horizontal, equal} <= ids:
                merged = image
        self.assertIsNotNone(merged, f"Expected the bottom line's two icons in one image: {seen}")
        width, height, pixels = merged
        self.assertGreaterEqual(width, CHIP)
        self.assertGreaterEqual(height, 2 * CHIP)

        palette = QtGui.QApplication.palette()
        base = palette.color(QtGui.QPalette.Base)
        text = palette.color(QtGui.QPalette.Text)
        surface = (base.red(), base.green(), base.blue())
        ink = (text.red(), text.green(), text.blue())

        def near(pixel, colour, tolerance=40):
            return pixel[3] > 200 and all(abs(p - c) <= tolerance for p, c in zip(pixel, colour))

        # Coin keeps the rows bottom up: turn the image the right way up. The merged image stacks
        # one chip per constraint type; the first fills rows 0-15, the second starts at row 16
        # (or a few rows lower, after the first row's label descent)
        pixels = pixels[::-1]
        def inkier(pixel):
            to_ink = sum(abs(p - c) for p, c in zip(pixel, ink))
            to_surface = sum(abs(p - c) for p, c in zip(pixel, surface))
            return to_ink < to_surface

        bands = {"first": (0, CHIP), "second": (CHIP, height)}
        surface_count = 0
        for band, (y0, y1) in bands.items():
            chip_pixels = [pixels[y][x] for y in range(y0, y1) for x in range(CHIP)]
            fill = sum(1 for p in chip_pixels if near(p, surface, 12))
            # pictogram pixels: nearer the ink than the surface (its strokes are antialiased)
            dark = sum(1 for p in chip_pixels if p[3] > 200 and inkier(p))
            surface_count += fill
            self.assertGreater(fill, 40, f"Expected a filled chip background in the {band} chip")
            self.assertGreater(dark, 6, f"Expected a dark pictogram in the {band} chip ({dark})")
        # More filled background than one 16 px chip holds: two chips
        self.assertGreater(surface_count, (CHIP - 2) ** 2)

        # A chip's corner pixel is outside its rounded border: transparent
        self.assertLess(pixels[0][0][3], 128, "Expected rounded chip corners")

    def test_b_a_pick_at_the_chip_selects_the_constraint(self):
        """The chip rectangle is the pick rectangle (no padding): the hover area of a lone
        horizontal constraint's chip is about 16 x 16 pixels, and a click at its centre selects
        the constraint."""
        line = self.line(V(0, 0, 0), V(30, 0, 0))
        horizontal = self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        name = f"Constraint{horizontal + 1}"
        self.enter()

        # The viewport points are device pixels: on a Retina display (macOS, a ratio of 2) the
        # 16 px chip covers 32 of them (ops#673)
        ratio = self.device_pixel_ratio(self.view.graphicsView().viewport())
        side = int(round(CHIP * ratio))
        found = self.hits(self.viewport_point(V(15, 0, 0)), name, int(round(40 * ratio)))
        self.assertTrue(found, "Expected the horizontal constraint's chip near the line's middle")
        xs = [p[0] for p in found]
        ys = [p[1] for p in found]
        self.assertLessEqual(max(xs) - min(xs) + 1, side + 1, "Hover area wider than the chip")
        self.assertLessEqual(max(ys) - min(ys) + 1, side + 1, "Hover area taller than the chip")
        self.assertGreaterEqual(len(found), (side - 4) ** 2, "Hover area smaller than the chip")

        center = (sum(xs) // len(xs), sum(ys) // len(ys))
        viewport = self.view.graphicsView().viewport()
        point = self.viewport_to_qpoint(self.view, viewport, center)
        FreeCADGui.Selection.clearSelection()
        self.move(viewport, point)
        self.click(viewport, point)
        self.flush_gui(100)
        selected = [
            sub for sel in FreeCADGui.Selection.getSelectionEx() for sub in sel.SubElementNames
        ]
        self.assertIn(name, selected)

    def test_c_rectangle_corners_carry_coincident_chips(self):
        """Each of a rectangle's four corners carries a coincident chip with Show constraints on,
        outside the rectangle; under FreeCAD's keymap coincident constraints have no icon."""
        coincident, middle = self.rectangle()
        self.enter()

        center = self.viewport_point(middle)
        for index, corner in coincident.items():
            image, ids = self.first_icon(index)
            self.assertIsNotNone(image, f"Expected an icon node for coincident {index}")
            self.assertGreaterEqual(image[0], CHIP, f"Expected a chip for coincident {index}")
            self.assertIn(index, ids)

            corner_point = self.viewport_point(corner)
            found = self.hits(corner_point, f"Constraint{index + 1}", 40)
            self.assertTrue(found, f"Expected coincident {index}'s chip by its corner {corner}")
            cx = sum(p[0] for p in found) / len(found)
            cy = sum(p[1] for p in found) / len(found)
            # Away from the rectangle: beyond the corner on both axes
            self.assertGreater((cx - center[0]) * (corner_point[0] - center[0]), 0)
            self.assertGreater(abs(cx - center[0]), abs(corner_point[0] - center[0]))
            self.assertGreater(abs(cy - center[1]), abs(corner_point[1] - center[1]))

        # FreeCAD's keymap: no coincident icon, as before
        self.leave()
        self.set_param(KEYMAP_PARAMS, "String", "Keymap", "FreeCAD")
        self.enter()
        for index in coincident:
            self.assertEqual(self.constraint_node(index).getNumChildren(), 0)
