# SPDX-License-Identifier: LGPL-2.1-or-later

"""The Import module without the GUI."""

import json
import os
import struct
import tempfile
import unittest

import FreeCAD as App
import Import
import Part


class GltfExportTest(unittest.TestCase):
    """
    FreeCAD-CH (ops#1303): the glTF writer writes the meshes it finds, and without the GUI no shape
    has one: the file was empty, without a message
    """

    def setUp(self):
        self.doc = App.newDocument("GltfExportTest")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def export(self, objects):
        """The exported file's meshes as [(low corner, high corner)], in its own unit and axes"""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.glb")
            Import.export(objects, path)
            with open(path, "rb") as file:
                data = file.read()
        size = struct.unpack("<I", data[12:16])[0]
        content = json.loads(data[20 : 20 + size])
        boxes = []
        for mesh in content.get("meshes", []):
            used = [content["accessors"][p["attributes"]["POSITION"]] for p in mesh["primitives"]]
            boxes.append(
                (
                    [min(a["min"][k] for a in used) for k in range(3)],
                    [max(a["max"][k] for a in used) for k in range(3)],
                )
            )
        return boxes

    def testPartFeature(self):
        """A cylinder of radius 7 and height 9 is in the file, 14 x 14 x 9 mm; the document's shape
        keeps no mesh, so its bounding box stays the exact one"""
        cylinder = self.doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius, cylinder.Height = 7, 9
        self.doc.recompute()

        boxes = self.export([cylinder])

        self.assertEqual(len(boxes), 1)
        sides = sorted(high - low for low, high in zip(*boxes[0]))
        largest = sides[2]
        for side, expected in zip(sides, (9, 14, 14)):
            # in proportion to the largest, whatever the file's unit
            self.assertAlmostEqual(side / largest, expected / 14, delta=0.01)
        self.assertAlmostEqual(cylinder.Shape.BoundBox.YLength, 14, delta=1e-6)

    def testSecondExportIsTheSame(self):
        """An export leaves nothing behind that changes the next one"""
        torus = self.doc.addObject("Part::Torus", "Torus")
        self.doc.recompute()
        first = self.export([torus])
        self.assertEqual(len(first), 1)
        self.assertEqual(self.export([torus]), first)

    def testPartlyMeshed(self):
        """Of two cylinders in one shape one has a mesh, a coarse one: both are in the file, and the
        document's shape keeps the mesh it had"""
        meshed = Part.makeCylinder(7, 9)
        bare = Part.makeCylinder(7, 9, App.Vector(40, 0, 0))
        feature = self.doc.addObject("Part::Feature", "Both")
        feature.Shape = Part.Compound([meshed, bare])
        feature.Shape.Solids[0].tessellate(2.0)
        before = [solid.BoundBox for solid in feature.Shape.Solids]

        boxes = self.export([feature])

        sides = sorted(high - low for low, high in zip(*boxes[0]))
        self.assertEqual(len(boxes), 1)
        self.assertAlmostEqual(sides[2] / sides[0], 54 / 9, delta=0.2)
        for solid, box in zip(feature.Shape.Solids, before):
            for side in ("XLength", "YLength", "ZLength"):
                self.assertAlmostEqual(getattr(solid.BoundBox, side), getattr(box, side), delta=1e-9)

    def testAWireBesideASolid(self):
        """A shape without faces neither stops the export nor empties it"""
        wire = self.doc.addObject("Part::Feature", "Wire")
        wire.Shape = Part.makePolygon([App.Vector(), App.Vector(5, 0, 0), App.Vector(5, 5, 0)])
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        self.assertEqual(len(self.export([wire, box])), 1)
