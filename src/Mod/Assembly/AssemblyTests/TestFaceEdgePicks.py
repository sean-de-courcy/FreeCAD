# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1381): a joint picked on a circle's centre within a face (a reference
# [part, ["FaceN", "EdgeK"]]) keeps the same circle when the part's faces and edges renumber.
#
# Designed geometry: studio A is a PartDesign Body: an AdditiveBox 40 x 20 x 10 at the origin,
# then two AdditiveCylinder bosses on its top face, P (radius 4, height 5, axis at x 10, y 10)
# and Q (radius 3, height 5, axis at x 30, y 10). A's top face (z 10) has four straight edges
# and the two circles where the bosses stand. Studio C is a box 20 x 10 x 5. The assembly
# grounds A and fastens C's top-face centre onto the centre of P's circle within A's top face:
# C's top-face centre at (10, 10, 10). The renumbering: a Notch (SubtractiveBox 6 x 6 x 4 at
# A's corner x 34..40, y 14..20, z 6..10), inserted after the box, before the bosses. It changes
# A's face and edge numbering and adds edges to the top face. Expected, geometrically: C's
# top-face centre stays at (10, 10, 10), the centre of P's circle, not Q's (30, 10, 10).
#
# FreeCAD-CH (ops#1578): the upgrade check reads a pick saved the old way within its face too, so it
# lists the joint only when the picked edge moved.

import math
import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD as App

import CompatCheck
import CompatRecord
import JointObject
import UtilsAssembly

V = App.Vector
TOL = 1e-6
P_CENTRE = V(10, 10, 10)


class TestFaceEdgePicks(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument(self.__class__.__name__)
        self.files = []
        self.cleanCheck = None

    def tearDown(self):
        if self.cleanCheck:
            self.cleanCheck()
        for name in list(App.listDocuments()):
            if name.startswith(self.__class__.__name__):
                App.closeDocument(name)
        for path in self.files:
            if os.path.exists(path):
                os.remove(path)

    # ---- the model

    BOSSES = (("BossP", 4, 10), ("BossQ", 3, 30))

    def build(self, legacy=False, split=False, length=40, bosses=BOSSES, target=P_CENTRE):
        """Studio A (a box @length x 20 x 10 with @bosses, (name, radius, x) at y 10), studio C, and
        C's top-face centre fastened on the circle centre @target of A's top face."""
        self.target = target
        doc = self.doc
        pdoc = self.doc
        if split:  # the studio in a file of its own, saved first (an XLink needs its owner saved)
            pdoc = App.newDocument(self.__class__.__name__ + "Studio")
            self.pdoc = pdoc
        self.bodyA = pdoc.addObject("PartDesign::Body", "PartA")
        box = self.bodyA.newObject("PartDesign::AdditiveBox", "BoxA")
        box.Length, box.Width, box.Height = length, 20, 10
        for name, r, x in bosses:
            boss = self.bodyA.newObject("PartDesign::AdditiveCylinder", name)
            boss.Radius, boss.Height = r, 5
            boss.Placement = App.Placement(V(x, 10, 10), App.Rotation())
        self.bodyC = pdoc.addObject("PartDesign::Body", "PartC")
        boxC = self.bodyC.newObject("PartDesign::AdditiveBox", "BoxC")
        boxC.Length, boxC.Width, boxC.Height = 20, 10, 5

        if split:
            pdoc.recompute()
            self.studioPath = self.tempPath("Studio")
            pdoc.saveAs(self.studioPath)
            self.asmPath = self.tempPath("Asm")
            doc.saveAs(self.asmPath)
        self.asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.asm.Type = "Assembly"
        self.joints = self.asm.newObject("Assembly::JointGroup", "Joints")
        self.a = self.asm.newObject("App::Link", "A")
        self.a.LinkedObject = self.bodyA
        self.c = self.asm.newObject("App::Link", "C")
        self.c.LinkedObject = self.bodyC
        self.c.Placement = App.Placement(V(60, 0, 0), App.Rotation())
        doc.recompute()
        volume = length * 200 + sum(math.pi * r * r * 5 for _n, r, _x in bosses)
        self.assertAlmostEqual(self.bodyA.Shape.Volume, volume, 6)

        ground = self.joints.newObject("App::FeaturePython", "GroundA")
        JointObject.GroundedJoint(ground, self.a)
        topA = self.topFace(self.bodyA.Shape)
        topC = self.faceAt(self.bodyC.Shape, 5)
        pick = self.circlePick(self.a, topA)
        self.joint = self.joints.newObject("App::FeaturePython", "Fastened")
        JointObject.Joint(self.joint, 0)
        self.joint.Proxy.setJointConnectors(
            self.joint, [[self.c, [topC, topC]], [self.a, [topA, pick]]]
        )
        if legacy:
            self.toLegacy()
        else:
            doc.recompute()
        self.assertNear(self.cTop(), self.target, "C on the picked circle's centre before the edit")

    def toLegacy(self):
        """The joint as the build before the fix saved it: the edge counted within the face, no
        marker (the converter's way c-axis and the dialog wrote this form)."""
        if "FaceEdgeNames" not in self.joint.PropertiesList:
            return  # the build before the fix: its picks are face-local already
        for name in ("Reference1", "Reference2"):
            ref = getattr(self.joint, name)
            obj, subs = ref[0], list(ref[1])
            face = UtilsAssembly.getElementName(subs[0])
            edge = UtilsAssembly.getElementName(subs[1])
            if not face.startswith("Face") or not edge.startswith("Edge"):
                continue
            shape = obj.LinkedObject.Shape
            f = shape.getElement(face)
            e = shape.getElement(edge)
            local = [i for i, fe in enumerate(f.Edges, 1) if fe.isSame(e)]
            if not local:
                continue
            subs[1] = subs[1][: len(subs[1]) - len(edge)] + "Edge" + str(local[0])
            # as the old build saved it: assigned without the joint's recompute (which would read
            # the face-local name the new way, before any save)
            self.joint.Proxy.convertingFaceEdges = True
            try:
                setattr(self.joint, name, [obj, subs])
            finally:
                self.joint.Proxy.convertingFaceEdges = False
        for prop in ("FaceEdgeNames", "FaceLocalEdge1", "FaceLocalEdge2"):
            self.joint.setPropertyStatus(prop, "-LockDynamic")
            self.assertTrue(self.joint.removeProperty(prop), prop)

    @staticmethod
    def faceAt(shape, z):
        found = [
            f"Face{i}"
            for i, f in enumerate(shape.Faces, 1)
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.CenterOfMass.z - z) < 1e-6
            and f.normalAt(0, 0).z > 0.5
        ]
        assert len(found) == 1, found
        return found[0]

    def topFace(self, shape):
        """A's top face: the planar upward face at z 10 (with the two circles)."""
        return self.faceAt(shape, 10)

    def circlePick(self, link, face):
        """The name the dialog stores for P's circle centre on @face (its connector list)."""
        cands = UtilsAssembly.connectorCandidates([link, [face, face]])
        names = [n for p, n, k in cands if k == "circle" and (p - self.target).Length < TOL]
        self.assertEqual(len(names), 1, cands)
        return names[0]

    def cTop(self):
        return self.c.Placement.multVec(V(10, 5, 5))

    def assertNear(self, got, expected, what):
        self.assertLess((got - expected).Length, TOL, f"{what}: {got}, expected {expected}")

    def renumber(self):
        before = [e.hashCode() for e in self.bodyA.Shape.Edges]
        notch = self.bodyA.Document.addObject("PartDesign::SubtractiveBox", "Notch")
        self.bodyA.insertObject(notch, self.bodyA.Document.getObject("BoxA"), True)
        notch.Length, notch.Width, notch.Height = 6, 6, 4
        notch.Placement = App.Placement(V(34, 14, 6), App.Rotation())
        self.bodyA.Document.recompute()
        if self.bodyA.Document is not self.doc and self.doc.Name in App.listDocuments():
            self.doc.recompute()
        self.assertEqual(len(self.bodyA.Shape.getElement(self.topFace(self.bodyA.Shape)).Edges), 8)
        self.assertNotEqual(len(before), len(self.bodyA.Shape.Edges), "the notch renumbers A")

    def check(self, what):
        self.assertNear(self.cTop(), self.target, what + " (before the recompute)")
        self.doc.recompute()
        self.assertTrue(self.joint.isValid(), f"{what}: " + self.joint.getStatusString())
        self.assertEqual(self.asm.solve(), 0, what)
        self.assertNear(self.cTop(), self.target, what)

    def tempPath(self, what):
        path = os.path.join(
            os.path.realpath(tempfile.gettempdir()), f"{self.__class__.__name__}{what}_{os.getpid()}.FCStd"
        )
        self.files.append(path)
        return path

    def saveAndReopen(self):
        path = self.tempPath("")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.asm = self.doc.getObject("Assembly")
        self.joint = self.doc.getObject("Fastened")
        self.bodyA = self.doc.getObject("PartA")
        self.c = self.doc.getObject("C")

    # ---- the cases

    def testNewPickKeepsItsCircleAfterARenumbering(self):
        self.build()
        self.renumber()
        self.check("after the notch")

    def testNewPickKeepsItsCircleAfterReopenAndRenumbering(self):
        self.build()
        self.saveAndReopen()
        self.check("after reopen")
        self.renumber()
        self.check("after reopen and the notch")

    def testLegacyPickOpensTheSameAndThenFollows(self):
        """A file saved with the face-local form opens on the same circle (R3) and, migrated,
        keeps it through a later renumbering."""
        self.build(legacy=True)
        self.saveAndReopen()
        self.check("legacy file reopened")
        self.renumber()
        self.check("legacy file reopened, then the notch")

    def reopenAfterStudioEdit(self, edit):
        """The assembly saved and closed, @edit run on the studio, the studio saved and closed, the
        assembly opened again (its link opens the studio) and recomputed."""
        self.doc.save()
        self.pdoc.save()
        App.closeDocument(self.doc.Name)
        self.doc = self.pdoc
        self.bodyA = self.pdoc.getObject("PartA")
        edit()
        self.pdoc.save()
        App.closeDocument(self.pdoc.Name)
        self.doc = App.openDocument(self.asmPath)
        self.asm = self.doc.getObject("Assembly")
        self.joint = self.doc.getObject("Fastened")
        self.c = self.doc.getObject("C")
        self.doc.recompute()

    def testLegacyPickFollowsItsCircleWhenThePatternShifts(self):
        """Review pr-pre-push r1 (R1-shift): three bosses at x 20, 30, 40; C on the middle one's
        circle (30, 10, 10); with the assembly closed, every boss moves -10 in x. The face's edges
        keep their order, the picked circle is at (20, 10, 10) and another stands where it was.
        Expected, as on the build before ops#1381: C follows the picked boss to (20, 10, 10)."""
        bosses = (("BossA", 3, 20), ("BossB", 3, 30), ("BossC", 3, 40))
        self.build(legacy=True, split=True, length=60, bosses=bosses, target=V(30, 10, 10))

        def shift():
            for name, _r, x in bosses:
                self.pdoc.getObject(name).Placement = App.Placement(V(x - 10, 10, 10), App.Rotation())
            self.pdoc.recompute()

        self.reopenAfterStudioEdit(shift)
        self.target = V(20, 10, 10)
        self.check("legacy pick after the bosses moved")

    def testPanelKeepsAnUnresolvedLegacyPick(self):
        """Review pr-pre-push r1 (T2): a legacy pick that does not resolve (its kept face index past
        the face's edges, its connector detached, so no saved connector chooses another edge)
        passed back unchanged through setJointConnectors (the panel's path) stays kept: it is not
        read the new way."""
        self.build(legacy=True)
        self.saveAndReopen()
        which = 1 if self.joint.FaceLocalEdge1 else 2
        setattr(self.joint, f"Detach{which}", True)
        setattr(self.joint, f"FaceLocalEdge{which}", "Edge99")
        refs = [self.joint.Reference1, self.joint.Reference2]
        self.joint.Proxy.setJointConnectors(self.joint, refs)
        self.doc.recompute()
        self.assertEqual(getattr(self.joint, f"FaceLocalEdge{which}"), "Edge99")

    def testSwapKeepsTheOtherPickWithAKeptIndex(self):
        """Review pr-pre-push r2 (R2-swapkept): parts A (bosses P x 10, Q x 30) and D (bosses R
        x 15, S x 45), D grounded, a Fastened joint from D's top face at R's circle centre to A's
        at Q's, saved legacy. Q deleted (A's pick gone: loud), the grounding moved to A, the
        picks passed back unchanged through setJointConnectors (the panel), which swaps them.
        Expected: D's pick still names R's circle (its connector at (15, 10, 10) in D)."""
        doc = self.doc

        def body(name, xs):
            b = doc.addObject("PartDesign::Body", name)
            box = b.newObject("PartDesign::AdditiveBox", "Box" + name)
            box.Length, box.Width, box.Height = 60, 20, 10
            for boss, x in xs:
                c = b.newObject("PartDesign::AdditiveCylinder", boss)
                c.Radius, c.Height = 3, 5
                c.Placement = App.Placement(V(x, 10, 10), App.Rotation())
            return b

        bodyA = body("PartA", (("BossP", 10), ("BossQ", 30)))
        bodyD = body("PartD", (("BossR", 15), ("BossS", 45)))
        self.asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.asm.Type = "Assembly"
        self.joints = self.asm.newObject("Assembly::JointGroup", "Joints")
        a = self.asm.newObject("App::Link", "A")
        a.LinkedObject = bodyA
        d = self.asm.newObject("App::Link", "D")
        d.LinkedObject = bodyD
        doc.recompute()
        ground = self.joints.newObject("App::FeaturePython", "GroundD")
        JointObject.GroundedJoint(ground, d)

        def pick(link, centre):
            self.target = centre
            top = self.topFace(link.LinkedObject.Shape)
            return [link, [top, self.circlePick(link, top)]]

        self.joint = self.joints.newObject("App::FeaturePython", "Fastened")
        JointObject.Joint(self.joint, 0)
        self.joint.Proxy.setJointConnectors(
            self.joint, [pick(d, V(15, 10, 10)), pick(a, V(30, 10, 10))]
        )
        doc.recompute()
        self.toLegacy()
        self.saveAndReopen()
        doc = self.doc
        bodyA = doc.getObject("PartA")
        bodyA.removeObject(doc.getObject("BossQ"))
        doc.removeObject("BossQ")
        doc.recompute()
        self.joint.touch()
        doc.recompute()
        doc.removeObject("GroundD")
        ground = doc.getObject("Joints").newObject("App::FeaturePython", "GroundA")
        JointObject.GroundedJoint(ground, doc.getObject("A"))
        doc.recompute()
        try:
            self.joint.Proxy.setJointConnectors(self.joint, [self.joint.Reference1, self.joint.Reference2])
        except Exception:
            pass  # A's pick is gone: loud
        doc.recompute()
        index = [i for i in (0, 1) if getattr(self.joint, f"Reference{i + 1}")[0].Name == "D"][0]
        ref, faceLocal = self.joint.Proxy.placementRef(
            self.joint, getattr(self.joint, f"Reference{index + 1}"), index
        )
        self.assertNear(
            UtilsAssembly.findPlacement(ref, False, faceLocal).Base, V(15, 10, 10), "D's pick"
        )

    def testRepickOtherKeepsAnUnresolvedLegacyPickLoud(self):
        """Review pr-pre-push r3 (R3-transient): A (bosses x 10, 22, 34) and D (bosses R x 15,
        S x 45, grounded); a Fastened joint from D at R's circle centre to A at the third boss's,
        saved legacy. That boss deleted (A's pick gone: loud), then only D's pick re-picked (at S)
        through setJointConnectors, A's passed back unchanged. Expected, as before ops#1381: the
        joint stays in error (no re-bind on a connector this build wrote). (The dialog's presolve
        moves A from the gone pick's last connector, on the build before ops#1381 too: not
        checked here.)"""
        doc = self.doc

        def body(name, xs):
            b = doc.addObject("PartDesign::Body", name)
            box = b.newObject("PartDesign::AdditiveBox", "Box" + name)
            box.Length, box.Width, box.Height = 60, 20, 10
            for boss, x in xs:
                c = b.newObject("PartDesign::AdditiveCylinder", boss)
                c.Radius, c.Height = 3, 5
                c.Placement = App.Placement(V(x, 10, 10), App.Rotation())
            return b

        bodyA = body("PartA", (("BossP", 10), ("BossM", 22), ("BossQ", 34)))
        bodyD = body("PartD", (("BossR", 15), ("BossS", 45)))
        self.asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.asm.Type = "Assembly"
        self.joints = self.asm.newObject("Assembly::JointGroup", "Joints")
        a = self.asm.newObject("App::Link", "A")
        a.LinkedObject = bodyA
        d = self.asm.newObject("App::Link", "D")
        d.LinkedObject = bodyD
        doc.recompute()
        ground = self.joints.newObject("App::FeaturePython", "GroundD")
        JointObject.GroundedJoint(ground, d)

        def pick(link, centre):
            self.target = centre
            top = self.topFace(link.LinkedObject.Shape)
            return [link, [top, self.circlePick(link, top)]]

        self.joint = self.joints.newObject("App::FeaturePython", "Fastened")
        JointObject.Joint(self.joint, 0)
        self.joint.Proxy.setJointConnectors(
            self.joint, [pick(d, V(15, 10, 10)), pick(a, V(34, 10, 10))]
        )
        doc.recompute()
        self.asm.solve()
        self.toLegacy()
        self.saveAndReopen()
        doc = self.doc
        bodyA = doc.getObject("PartA")
        bodyA.removeObject(doc.getObject("BossQ"))
        doc.removeObject("BossQ")
        doc.recompute()
        self.joint.touch()
        doc.recompute()
        a, d = doc.getObject("A"), doc.getObject("D")
        refA = [r for r in (self.joint.Reference1, self.joint.Reference2) if r[0].Name == "A"][0]
        try:
            self.joint.Proxy.setJointConnectors(self.joint, [pick(d, V(45, 10, 10)), refA])
        except Exception:
            pass  # A's pick is gone: loud
        doc.recompute()
        self.asm.solve()
        self.assertFalse(self.joint.isValid(), "a gone legacy pick re-bound on a connector this build wrote")

    def testLegacyPickInAStudioRenumberedWhileClosed(self):
        """The CH-CAD case: the assembly saved with the face-local form, then the studio's file
        renumbered and saved while the assembly is closed. On open, the face's name follows the
        face; the joint must keep P's circle (today: the edge name follows an unrelated edge)."""
        self.build(legacy=True, split=True)
        self.doc.save()
        self.pdoc.save()
        App.closeDocument(self.doc.Name)
        self.doc = self.pdoc
        self.bodyA = self.pdoc.getObject("PartA")
        self.renumber()
        self.pdoc.save()
        App.closeDocument(self.pdoc.Name)
        self.doc = App.openDocument(self.asmPath)
        self.asm = self.doc.getObject("Assembly")
        self.joint = self.doc.getObject("Fastened")
        self.c = self.doc.getObject("C")
        self.doc.recompute()
        self.check("legacy assembly opened on a renumbered studio")

    # ---- the upgrade check (ops#1578)

    def circleKey(self):
        """The centre of the circle that the record of the open document reads for the joint's pick on
        A, or None."""
        refs = CompatRecord.record(self.doc, names=False)["objects"]["Fastened"]["refs"]
        found = [r for r in refs.values() if r["sub"].split(".")[-1].startswith("Edge")]
        self.assertEqual(len(found), 1, refs)
        circle = found[0]["key"].get("circle")
        self.assertIsNotNone(circle, found)
        return V(*circle[:3])

    def openedByTheCheck(self, change=None):
        """The document saved as by the release before this one and opened, so that the check compares
        it; @change(doc) stands in for what this build computes differently. Returns the check's
        report."""
        folder = os.path.realpath(tempfile.mkdtemp(prefix="picks1578-"))
        saved = os.path.join(folder, "Saved.FCStd")
        path = os.path.join(folder, self.__class__.__name__ + ".FCStd")
        cache = os.path.join(folder, "cache.json")
        legacy = os.path.join(folder, f"legacy-before-{CompatCheck._folderTag()}")

        def clean():
            copies = [os.path.join(legacy, n) for n in (os.path.basename(path), CompatCheck.LEGACY_RECORD)]
            for name in list(App.listDocuments()):
                if name.startswith(self.__class__.__name__):
                    App.closeDocument(name)
            for file in [saved, path, cache] + copies:
                if os.path.exists(file):
                    os.remove(file)
            for emptied in (legacy, folder):
                if os.path.isdir(emptied) and not os.listdir(emptied):
                    os.rmdir(emptied)

        self.cleanCheck = clean
        for obj in self.doc.Objects:
            obj.purgeTouched()  # up to date when saved, or the check leaves it out
        self.doc.saveAs(saved)
        App.closeDocument(self.doc.Name)
        older = App.getForkRelease() - 1
        with zipfile.ZipFile(saved) as old, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as new:
            for item in old.infolist():
                data = old.read(item.filename)
                if item.filename == "Document.xml":
                    text, count = re.subn(
                        r'(<Document\b[^>]*\bForkRelease=")\d+(")',
                        lambda m: f"{m[1]}{older}{m[2]}",
                        data.decode("utf-8"),
                        count=1,
                    )
                    self.assertEqual(count, 1)
                    data = text.encode("utf-8")
                new.writestr(item, data)
        for name, value in (("cachePath", lambda: cache), ("beforeRecompute", change)):
            self.addCleanup(setattr, CompatCheck, name, getattr(CompatCheck, name))
            setattr(CompatCheck, name, value)
        env = os.environ.pop("FREECAD_COMPAT_CHECK", None)
        if env is not None:
            self.addCleanup(os.environ.__setitem__, "FREECAD_COMPAT_CHECK", env)
        CompatCheck.reports.clear()
        self.doc = App.openDocument(path)
        self.joint = self.doc.getObject("Fastened")
        return CompatCheck.reports[self.doc.Name]

    @staticmethod
    def moveBossP(doc):
        doc.getObject("BossP").Placement = App.Placement(V(13, 10, 10), App.Rotation())

    def pickedEdge(self):
        refs = [getattr(self.joint, n) for n in ("Reference1", "Reference2")]
        names = [UtilsAssembly.getElementName(s) for r in refs for s in r[1]]
        return [n for n in names if n.startswith("Edge")][0]

    def testTheCheckDoesNotListALegacyPickThatStays(self):
        self.build(legacy=True)
        inFace = self.pickedEdge()
        report = self.openedByTheCheck()
        self.assertEqual(report.get("verdict"), "same", report)
        self.assertNotEqual(self.pickedEdge(), inFace, "the edge has another number in the part")
        self.assertNear(self.circleKey(), P_CENTRE, "the pick")

    def testTheCheckListsALegacyPickThatMoved(self):
        """P's boss moves 3 in x: its circle, the joint's pick, moves with it."""
        self.build(legacy=True)
        report = self.openedByTheCheck(self.moveBossP)
        self.assertEqual(report.get("verdict"), "differ", report)
        self.assertRegex(str(report["objects"].get("Fastened")), r"references moved: .*Edge")
        self.assertNear(self.circleKey(), V(13, 10, 10), "the pick")

    def testTheCheckReadsANewPickByThePart(self):
        """A pick saved by its number within the part is not read within the face."""
        self.build()
        report = self.openedByTheCheck()
        self.assertEqual(report.get("verdict"), "same", report)
        self.assertNear(self.circleKey(), P_CENTRE, "the pick")

    def testTheCheckListsANewPickThatMoved(self):
        self.build()
        report = self.openedByTheCheck(self.moveBossP)
        self.assertRegex(str(report["objects"].get("Fastened")), r"references moved: .*Edge")
        self.assertNear(self.circleKey(), V(13, 10, 10), "the pick")

    def testTheRecordReadsAKeptPickWithinItsFace(self):
        """A legacy pick not converted yet (opened by this release, nothing recomputed): kept by its
        number within the face, with or without the mark that it was checked."""
        self.build(legacy=True)
        inFace = self.pickedEdge()
        self.saveAndReopen()
        which = 1 if self.joint.FaceLocalEdge1 else 2
        for kept in (inFace, JointObject.SETTLED + inFace):
            setattr(self.joint, f"FaceLocalEdge{which}", kept)
            self.assertNear(self.circleKey(), P_CENTRE, kept)
