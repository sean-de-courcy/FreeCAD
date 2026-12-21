# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1479): the shape of an App::Line or App::Plane read through Part.getShape follows
# that object's own base direction, whichever kind of line a session reads first. One cached edge for
# every line gave every origin axis a Z edge once a Part::DatumLine was read first (and every datum
# line an X edge the other way round).

import unittest

import FreeCAD as App
import Part

V = App.Vector


def roleOf(origin, role):
    [feature] = [f for f in origin.OriginFeatures if f.Role == role]
    return feature


def direction(obj):
    edge = Part.getShape(obj).Edges[0]
    return edge.Curve.Direction


class TestDatumElementShape(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("DatumElementShape")
        self.origin = self.doc.addObject("App::Origin", "Origin")
        self.line = self.doc.addObject("Part::DatumLine", "DatumLine")
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def axis(self, role):
        return roleOf(self.origin, role)

    def assertDirection(self, obj, want):
        got = direction(obj)
        self.assertLess((got - want).Length, 1e-12, "%s: %s, want %s" % (obj.Name, got, want))

    def checkAll(self):
        self.assertDirection(self.axis("X_Axis"), V(1, 0, 0))
        self.assertDirection(self.axis("Y_Axis"), V(0, 1, 0))
        self.assertDirection(self.axis("Z_Axis"), V(0, 0, 1))
        self.assertDirection(self.line, V(0, 0, 1))
        normal = Part.getShape(self.axis("XZ_Plane")).Faces[0].normalAt(0, 0)
        self.assertLess(abs(abs(normal.y) - 1), 1e-12, "XZ_Plane normal %s" % normal)

    def testDatumLineFirst(self):
        self.assertDirection(self.line, V(0, 0, 1))
        self.checkAll()

    def testOriginAxisFirst(self):
        self.assertDirection(self.axis("X_Axis"), V(1, 0, 0))
        self.checkAll()

    def testPlacedDatumLine(self):
        # turned 90 degrees about X, its own Z runs along -Y
        self.assertDirection(self.axis("X_Axis"), V(1, 0, 0))
        self.line.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 90))
        self.doc.recompute()
        self.assertDirection(self.line, V(0, -1, 0))

    def testFreshDocumentsAlternate(self):
        # one process has one first read; fresh documents alternate the order of the next ones
        for first in ("line", "axis", "line"):
            doc = App.newDocument("DatumElementShapeOrder")
            try:
                origin = doc.addObject("App::Origin", "Origin")
                line = doc.addObject("Part::DatumLine", "DatumLine")
                doc.recompute()
                x = roleOf(origin, "X_Axis")
                reads = [line, x] if first == "line" else [x, line]
                for obj in reads:
                    want = V(0, 0, 1) if obj is line else V(1, 0, 0)
                    self.assertDirection(obj, want)
            finally:
                App.closeDocument(doc.Name)
