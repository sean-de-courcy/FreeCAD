# SPDX-License-Identifier: LGPL-2.1-or-later

"""Which problems of a recompute interrupt the user (FreeCAD-CH, ops#1455, ops#1434;
notes/message-marks-design-1455.md section 3 in the ops repository, cases P1 to P16).

A warning whose result is whole (a guess, a note) makes no pop-up: it has its mark in the tree and
its line in the report view. A result that lost something does interrupt.

The pop-ups are read from the notification area's list, which holds each one whether or not its
bubble was drawn. Designed models, built by the tests (the reference solver on, V2).

Off screen: QT_QPA_PLATFORM=offscreen, a fresh FREECAD_USER_HOME (notes/build.md)."""

import re
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets

from PartDesignTests.Scenarios import models
from PartDesignTests.Scenarios.harness import Z, edge
from PartDesignTests.TestExpressionFieldsGui import pump


def area():
    """Every message in the notification area, once per time it was raised."""
    messages = []
    for button in Gui.getMainWindow().statusBar().findChildren(QtWidgets.QPushButton):
        menu = button.menu()
        tree = menu.findChild(QtWidgets.QTreeWidget) if menu else None
        if tree is None:
            continue
        menu.aboutToShow.emit()  # moves the pushed notifications into the list
        for i in range(tree.topLevelItemCount()):
            text = tree.topLevelItem(i).text(2)
            times = re.search(r" \((\d+) times\)$", text)
            if times:
                messages += [text[: times.start()]] * int(times.group(1))
            else:
                messages.append(text)
        return messages
    raise AssertionError("no notification area")


def report():
    pump()
    view = Gui.getMainWindow().findChild(QtWidgets.QTextEdit, "Report view")
    return view.toPlainText()


class TestProblemMessagesGui(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("ProblemMessages")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.ReferenceSolver = True

    def tearDown(self):
        App.closeDocument(self.doc.Name)
        pump()

    def popUps(self, edit):
        """The messages edit() and the recompute after it raise. Not Qt's own about the bubble
        ("This plugin does not support raise()")."""
        pump()
        before = area()
        edit()
        self.doc.recompute()
        pump()
        after = area()
        for message in before:
            if message in after:
                after.remove(message)
        return [message for message in after if "raise()" not in message]

    def padWithFillet(self, name="", x=0, corners=((20, 0),)):
        body = self.doc.addObject("PartDesign::Body", "Body" + name)
        profile = models.sketch(self.doc, "Profile" + name, models.rectangle(x, 0, x + 20, 10), body)
        pad = models.pad(body, profile, 10, "Pad" + name)
        self.doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet" + name)
        subs = []
        for cx, cy in corners:
            subs += edge("line", direction=Z, through=(x + cx, cy, 0)).one(pad.Shape)
        fillet.Base = (pad, subs)
        fillet.Radius = 1
        self.doc.recompute()
        self.assertTrue(fillet.isValid())
        self.assertNotIn("Warning", fillet.State)
        return profile, fillet

    @staticmethod
    def drawAgain(profile):
        """The same rectangle the other way round: the fillet finds its edge by geometry."""
        profile.deleteAllGeometry()
        profile.addGeometry(models.polygon([(20, 10), (20, 0), (0, 0), (0, 10)]), False)

    @staticmethod
    def cutCorner(profile):
        """The corner at (20, 0) is cut: the edge there is gone."""
        models.setLines(profile, {0: ((0, 0), (19, 0)), 1: ((20, 1), (20, 10))})
        profile.addGeometry(models.polyline([(19, 0), (20, 1)]), False)

    # ------------------------------------------------------------------------ rows 5 to 8

    def testAGuessDoesNotInterrupt(self):
        """P6: the mark and the report view's line, no pop-up."""
        profile, fillet = self.padWithFillet()
        self.assertEqual(self.popUps(lambda: self.drawAgain(profile)), [])
        self.assertIn("Warning", fillet.State)
        self.assertIn("Fillet: " + fillet.getStatusString().split(";")[0][:20], report())

    def testAPartialResultInterrupts(self):
        """One of two edges is gone: the fillet is made on the other, and that is said."""
        profile, fillet = self.padWithFillet(corners=((20, 0), (0, 10)))
        [message] = self.popUps(lambda: self.cutCorner(profile))
        self.assertIn("Warning", fillet.State)
        self.assertIn("computed on 1 of 2 edges", message)
