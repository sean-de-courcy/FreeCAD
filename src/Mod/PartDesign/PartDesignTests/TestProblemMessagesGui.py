# SPDX-License-Identifier: LGPL-2.1-or-later

"""Which problems of a recompute interrupt the user (FreeCAD-CH, ops#1455, ops#1434;
notes/message-marks-design-1455.md section 3 in the ops repository, cases P1 to P16).

A warning whose result is whole (a guess, a note) makes no pop-up: it has its mark in the tree and
its line in the report view. What got worse in a recompute (a failure, a result that lost
something, a sketch that left constraints out) gives one message for the whole recompute, and an
old problem gives none, whatever its text says now.

The pop-ups are read from the notification area's list, which holds each one whether or not its
bubble was drawn. Designed models, built by the tests (the reference solver on, V2).

Off screen: QT_QPA_PLATFORM=offscreen, a fresh FREECAD_USER_HOME (notes/build.md)."""

import os
import re
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher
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


AREA = "User parameter:BaseApp/Preferences/NotificationArea"


class TestProblemMessagesGui(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("ProblemMessages")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.ReferenceSolver = True

    def tearDown(self):
        App.ParamGet(AREA).RemInt("FeatureProblems")
        App.closeDocument(self.doc.Name)
        pump()

    def popUps(self, edit):
        """The messages edit() and the recompute after it raise. Not Qt's own, off screen
        ("This plugin does not support raise()", "No valid GL context found!")."""
        pump()
        before = area()
        edit()
        self.doc.recompute()
        pump()
        after = area()
        for message in before:
            if message in after:
                after.remove(message)
        return [
            message
            for message in after
            if not message.startswith(("This plugin does not support ", "No valid GL context"))
            and not message.endswith(" is not supported on this platform.")
        ]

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
        text = fillet.getStatusString()[len("Warning: "):]
        self.assertIn("Fillet: " + text, report())

    def testAPartialResultInterrupts(self):
        """One of two edges is gone: the fillet is made on the other, and that is said."""
        profile, fillet = self.padWithFillet(corners=((20, 0), (0, 10)))
        [message] = self.popUps(lambda: self.cutCorner(profile))
        self.assertIn("Warning", fillet.State)
        self.assertIn("computed on 1 of 2 edges", message)
        self.assertTrue(message.startswith("Fillet: "), message)
        self.assertIn("computed on 1 of 2 edges", report())

    # ------------------------------------------------------------------------ rows 2 to 4

    def pocketed(self, count, first=0):
        """Pockets that compute, each in a Body of its own."""
        pockets = []
        for i in range(first, first + count):
            body = self.doc.addObject("PartDesign::Body", f"Part{i}")
            x = 30 * i
            pad = models.sketch(self.doc, f"Outline{i}", models.rectangle(x, 0, x + 20, 10), body)
            models.pad(body, pad, 10, f"Block{i}")
            hole = models.sketch(
                self.doc, f"Square{i}", models.rectangle(x + 2, 2, x + 4, 4), body, z=10
            )
            pockets.append(models.pocket(body, hole, 3, f"Pocket{i}"))
        self.doc.recompute()
        for pocket in pockets:
            self.assertTrue(pocket.isValid())
        return pockets

    @staticmethod
    def spoil(*pockets):
        """Up to a face, with no face picked: they fail."""
        for pocket in pockets:
            pocket.Type = "UpToFace"

    def testOneFailureAndWhatFollowsIt(self):
        """P1: four fillets come after the pocket: its own text, once; the report view has it."""
        [pocket] = self.pocketed(1)
        body = pocket.getParentGeoFeatureGroup()
        for i, at in enumerate(((0, 0, 0), (20, 0, 0), (0, 10, 0), (20, 10, 0))):
            before = body.Tip
            fillet = body.newObject("PartDesign::Fillet", f"After{i}")
            fillet.Base = (before, edge("line", direction=Z, through=at).one(before.Shape))
            fillet.Radius = 0.5
            self.doc.recompute()
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
        [message] = self.popUps(lambda: self.spoil(pocket))
        self.assertFalse(pocket.isValid())
        self.assertIn("Pocket0", message)
        self.assertIn("Pocket0: " + pocket.getStatusString(), report())

    def testSeveralFailuresGiveOneMessage(self):
        """P2, P4: two at once are one message naming both; the next edit names only the new one."""
        a, b, c = self.pocketed(3)
        [message] = self.popUps(lambda: self.spoil(a, b))
        self.assertEqual(message, "Failed: Pocket0, Pocket1")
        [message] = self.popUps(lambda: self.spoil(c))
        self.assertTrue(message.startswith("Pocket2: "), message)
        self.assertEqual(self.popUps(a.touch), [])

    def testANewNameIsNoNewProblem(self):
        """What fails through a failed feature is not news once that feature is renamed."""
        [pocket] = self.pocketed(1)
        reader = self.doc.addObject("PartDesign::SubShapeBinder", "Reader")
        reader.Support = [(pocket, ("",))]
        self.doc.recompute()
        self.popUps(lambda: self.spoil(pocket))
        pocket.Label = "Renamed"
        self.assertEqual(self.popUps(lambda: self.pocketed(1, first=1)), [])

    def testAFailureInALinkedDocumentIsKnownThere(self):
        """An old failure in another document says nothing when a link to it is recomputed."""
        folder = tempfile.mkdtemp(prefix="linked1455-")
        self.addCleanup(os.rmdir, folder)
        for name in ("part.FCStd", "assembly.FCStd"):
            self.addCleanup(os.remove, os.path.join(folder, name))
        [pocket] = self.pocketed(1)
        self.popUps(lambda: self.spoil(pocket))
        self.doc.saveAs(os.path.join(folder, "part.FCStd"))
        other = App.newDocument("Assembly1455")
        try:
            other.saveAs(os.path.join(folder, "assembly.FCStd"))
            link = other.addObject("App::Link", "Placed")
            link.LinkedObject = pocket.getParentGeoFeatureGroup()
            self.assertEqual(self.popUps(other.recompute), [])
        finally:
            App.closeDocument(other.Name)

    def testSevenFailuresNameThree(self):
        """P9"""
        pockets = self.pocketed(7)
        [message] = self.popUps(lambda: self.spoil(*pockets))
        self.assertEqual(message, "Failed: Pocket0, Pocket1, Pocket2 and 4 more")

    def testAFailureAndAPartialResult(self):
        """The failed ones first."""
        profile, fillet = self.padWithFillet(corners=((20, 0), (0, 10)))
        [pocket] = self.pocketed(1, first=2)

        def edit():
            self.cutCorner(profile)
            self.spoil(pocket)

        self.assertEqual(self.popUps(edit), ["Failed: Pocket2. Made only in part: Fillet"])

    def drivenSketches(self):
        """A sketch, and the copy of it that a transferred document has beside it to give a feature
        every region: hidden, without imprints, its dimensions driven by the sketch's. One line 20
        long, its length given twice, as the variables a and b."""
        sizes = self.doc.addObject("Spreadsheet::Sheet", "Sizes")
        for cell, name in (("A1", "a"), ("A2", "b")):
            sizes.set(cell, "20")
            sizes.setAlias(cell, name)
        self.doc.recompute()
        made = []
        for name, source in (("Drawn", "Sizes.{}"), ("Copied", "Drawn.Constraints.{}")):
            sketch = self.doc.addObject("Sketcher::SketchObject", name)
            sketch.addGeometry(Part.LineSegment(App.Vector(0, 0, 0), App.Vector(20, 0, 0)), False)
            sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
            for constraint in ("a", "b"):
                kind = "DistanceX" if constraint == "a" else "Distance"
                at = (0, 1, 0, 2) if constraint == "a" else (0,)
                i = sketch.addConstraint(Sketcher.Constraint(kind, *at, 20.0))
                sketch.renameConstraint(i, constraint)
                sketch.setExpression("Constraints." + constraint, source.format(constraint))
            made.append(sketch)
        made[1].DisableImprinting = True
        made[1].Visibility = False
        self.doc.recompute()
        for sketch in made:
            self.assertTrue(sketch.isValid(), sketch.getStatusString())
            self.assertNotIn("could not be solved", sketch.getStatusString())
        return sizes, *made

    def testAHiddenCopySaysNothingBesideItsSketch(self):
        """ops#1593: both can't be solved; the sketch alone is named, once."""
        sizes, drawn, copied = self.drivenSketches()
        messages = self.popUps(lambda: sizes.set("A2", "25"))
        for sketch in (drawn, copied):
            self.assertRegex(sketch.getStatusString(), "could not be solved|conflict|redundant")
        self.assertEqual(len(messages), 1, messages)
        self.assertTrue(messages[0].startswith("Drawn: "), messages)
        self.assertNotIn("Copied", messages[0])
        self.assertIn("Copied: ", report(), "its own line in the report view")

    def testACopyTheUserShowsIsNamed(self):
        """Shown, it is a sketch like any other."""
        sizes, _drawn, copied = self.drivenSketches()
        copied.Visibility = True
        messages = self.popUps(lambda: sizes.set("A2", "25"))
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("Drawn", messages[0])
        self.assertIn("Copied", messages[0])

    def testAHiddenCopyAloneInTroubleIsNamed(self):
        """Its sketch is fine: the fault is the copy's own."""
        _sizes, _drawn, copied = self.drivenSketches()

        def edit():
            copied.setExpression("Constraints.b", "Drawn.Constraints.b + 5 mm")

        messages = self.popUps(edit)
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("Copied", messages[0])

    def testAHiddenCopyLeftInTroubleIsNamed(self):
        """The sketch's problem covers the copy's only while the sketch has it: another edit says
        nothing, and once the sketch alone is fixed, the copy is named."""
        sizes, drawn, copied = self.drivenSketches()
        self.assertEqual(len(self.popUps(lambda: sizes.set("A2", "25"))), 1)
        self.assertEqual(self.popUps(lambda: sizes.set("A2", "26")), [])

        def fixTheSketch():
            copied.setExpression("Constraints.b", "Drawn.Constraints.b + 5 mm")
            sizes.set("A2", "20")

        messages = self.popUps(fixTheSketch)
        self.assertNotIn("could not be solved", drawn.getStatusString())
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("Copied", messages[0])

    def testAHiddenCopyFixedWithItsSketchSaysNothing(self):
        """Both could not be solved, and both can again; the next trouble is told as the first."""
        sizes, drawn, copied = self.drivenSketches()
        self.assertEqual(len(self.popUps(lambda: sizes.set("A2", "25"))), 1)
        self.assertEqual(self.popUps(lambda: sizes.set("A2", "20")), [])
        for sketch in (drawn, copied):
            self.assertNotIn("could not be solved", sketch.getStatusString())
        messages = self.popUps(lambda: sizes.set("A2", "25"))
        self.assertEqual(len(messages), 1, messages)
        self.assertTrue(messages[0].startswith("Drawn: "), messages)

    def testAHiddenCopysNewTroubleBesideAnOldOneIsNamed(self):
        """The sketch's problem is an old one, told before the copy had any."""
        _sizes, drawn, copied = self.drivenSketches()
        copied.setExpression("Constraints.b", None)
        self.doc.recompute()
        messages = self.popUps(lambda: drawn.setExpression("Constraints.b", "25 mm"))
        self.assertEqual(len(messages), 1, messages)
        self.assertTrue(messages[0].startswith("Drawn: "), messages)

        messages = self.popUps(
            lambda: copied.setExpression("Constraints.b", "Drawn.Constraints.b")
        )
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("Copied", messages[0])

    def testAnOldProblemWithANewTextIsSilent(self):
        """P3: the fillet stays partial while its text changes."""
        profile, fillet = self.padWithFillet(corners=((20, 0), (0, 10)))
        self.popUps(lambda: self.cutCorner(profile))
        old = fillet.getStatusString()

        def edit():
            models.setLines(
                profile, {0: ((0, 0), (17, 0)), 1: ((20, 3), (20, 10)), 4: ((17, 0), (20, 3))}
            )

        self.assertEqual(self.popUps(edit), [])
        self.assertIn("computed on 1 of 2 edges", fillet.getStatusString())
        self.assertNotEqual(fillet.getStatusString(), old, "the text changed")

    def testWorseSpeaksBetterDoesNot(self):
        """P7, P8: partial, then failed: said. Failed, then partial again: not."""
        profile, fillet = self.padWithFillet(corners=((20, 0), (0, 10)))
        self.popUps(lambda: self.cutCorner(profile))
        [message] = self.popUps(lambda: setattr(fillet, "Radius", 500))
        self.assertFalse(fillet.isValid())
        self.assertTrue(message.startswith("Fillet: "), message)
        self.assertEqual(self.popUps(lambda: setattr(fillet, "Radius", 1)), [])
        self.assertIn("computed on 1 of 2 edges", fillet.getStatusString())

    def testAProblemThatComesBackIsNew(self):
        """P5"""
        [pocket] = self.pocketed(1)
        self.assertEqual(len(self.popUps(lambda: self.spoil(pocket))), 1)
        self.assertEqual(self.popUps(lambda: setattr(pocket, "Type", "Length")), [])
        self.assertTrue(pocket.isValid())
        self.assertEqual(len(self.popUps(lambda: self.spoil(pocket))), 1)

    def testTheSwitch(self):
        """P10: 0: no message; the mark and the report view's line stay."""
        App.ParamGet(AREA).SetInt("FeatureProblems", 0)
        [pocket] = self.pocketed(1)
        self.assertEqual(self.popUps(lambda: self.spoil(pocket)), [])
        self.assertIn("Invalid", pocket.State)
        self.assertIn("Pocket0: " + pocket.getStatusString(), report())

    def testWhatAFileWasSavedWithIsKnown(self):
        """P12: a failed and a partial feature in a saved file: opening it and an edit of
        something else say nothing; a new failure is said alone."""
        profile, fillet = self.padWithFillet(corners=((20, 0), (0, 10)))
        bad, good = self.pocketed(2, first=2)
        self.cutCorner(profile)
        self.spoil(bad)
        self.doc.recompute()
        folder = tempfile.mkdtemp(prefix="messages1455-")
        self.addCleanup(os.rmdir, folder)
        path = os.path.join(folder, "problems.FCStd")
        self.addCleanup(os.remove, path)
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)

        def reopen():
            self.doc = App.openDocument(path)

        self.assertEqual(self.popUps(reopen), [])
        self.assertIn("Invalid", self.doc.Pocket2.State)
        self.assertEqual(self.popUps(lambda: setattr(self.doc.Block3, "Length", 12)), [])
        self.assertEqual(self.popUps(lambda: self.doc.recompute(None, True)), [])
        [message] = self.popUps(lambda: self.spoil(self.doc.Pocket3))
        self.assertTrue(message.startswith("Pocket3: "), message)
