# SPDX-License-Identifier: LGPL-2.1-or-later
"""FreeCAD-CH (ops#1529): view provider attributes Python reads while there is nothing behind
them, which dereferenced a null pointer.

- `vp.Object` before the view provider is attached to its object, as while a document opens
  and a Gui document observer reads it in `slotChangedObject`.
- A link's `vp.DraggingPlacement` outside a drag, when there is no dragger.

To run the tests:
    FreeCAD -t TestViewProviderDetachedGui
"""

import os
import shutil
import tempfile
import unittest

import FreeCAD
import FreeCADGui


class _ReadsObjectObserver:
    """Reads vp.Object on every change of a view provider, as an add-on's observer may."""

    def __init__(self):
        self.signals = 0
        self.detached = 0

    def slotChangedObject(self, vp, prop):
        self.signals += 1
        if vp.Object is None:
            self.detached += 1


class TestViewProviderDetachedGui(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="TestViewProviderDetachedGui")
        self.docs = []

    def tearDown(self):
        for name in self.docs:
            if name in FreeCAD.listDocuments():
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.folder, ignore_errors=True)

    def _newDocument(self, name):
        doc = FreeCAD.newDocument(name)
        self.docs.append(doc.Name)
        return doc

    def testObjectWhileTheDocumentOpens(self):
        """A document of a group, two boxes and a link to one opens with an observer that
        reads vp.Object on every change, and afterwards each view provider's Object is its
        object."""
        # Arrange
        doc = self._newDocument("DetachedOpen")
        group = doc.addObject("App::DocumentObjectGroup", "Group")
        first = doc.addObject("Part::Box", "First")
        second = doc.addObject("Part::Box", "Second")
        second.Placement.Base = FreeCAD.Vector(20, 0, 0)
        link = doc.addObject("App::Link", "Link")
        link.LinkedObject = first
        group.addObjects([first, second, link])
        doc.recompute()
        path = os.path.join(self.folder, "DetachedOpen.FCStd")
        doc.saveAs(path)
        FreeCAD.closeDocument(doc.Name)
        observer = _ReadsObjectObserver()
        FreeCADGui.addDocumentObserver(observer)

        # Act
        try:
            opened = FreeCAD.openDocument(path)
            self.docs.append(opened.Name)
        finally:
            FreeCADGui.removeDocumentObserver(observer)

        # Assert
        self.assertGreater(observer.signals, 0)
        self.assertEqual(
            sorted(o.Name for o in opened.Objects), ["First", "Group", "Link", "Second"]
        )
        for obj in opened.Objects:
            self.assertEqual(obj.ViewObject.Object, obj)

    def testDraggingPlacementOutsideADrag(self):
        """A link's DraggingPlacement, with no drag, reads as the last one set, and setting it
        keeps the value."""
        # Arrange
        doc = self._newDocument("DetachedDrag")
        box = doc.addObject("Part::Box", "Box")
        link = doc.addObject("App::Link", "Link")
        link.LinkedObject = box
        doc.recompute()
        placement = FreeCAD.Placement(FreeCAD.Vector(1, 2, 3), FreeCAD.Rotation(0, 0, 90))

        # Act
        before = link.ViewObject.DraggingPlacement
        link.ViewObject.DraggingPlacement = placement
        after = link.ViewObject.DraggingPlacement

        # Assert
        self.assertIsInstance(before, FreeCAD.Placement)
        self.assertTrue(after.isSame(placement, 1e-12))
