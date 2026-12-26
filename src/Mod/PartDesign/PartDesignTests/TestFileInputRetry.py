# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1491): a feature that refuses on shapes read from a file is retried after those
# shapes are recomputed (notes\dressup-alone-old-base-1491.md 7.8 J with 7.9's corrections).
# Designed geometry only: Python features and a 10 mm box.
#
# The stand-in for the knife edge (005 F056, 006 F042) does not read the fix's mark: `Follower`
# refuses while an input still holds the very shape (same TShape) the open read from the file,
# which the test snapshots right after each open. So on integration it refuses for the real
# reason, and every test is red for its behaviour, not only for the missing attribute.

import json
import os
import shutil
import tempfile
import unittest
import re
import zipfile

import FreeCAD as App
import Part

V = App.Vector
PARAMS = "User parameter:BaseApp/Preferences/Document"
POLICY = "RetryOnFileInputs"  # int: 0 Off, 1 Ask, 2 Auto; absent: Auto without a GUI, Ask with one
EVERY = "RetryOnFileInputsEveryFeature"  # bool: the scope widened to every feature (7.8 G)
OFF, ASK, AUTO = 0, 1, 2
# Ask's sentence (7.8 H), the part the test pins; the full text is in the fix
ASK_TEXT = "hold the shapes read from the file"
REFUSAL = "an input holds the shape read from the file (designed)"

RUNS = {}  # object name -> runs since the last reset
ORDER = []  # object names in the order they ran since the last reset (tests 20, 23)
FROM_FILE = {}  # (document name, object name) -> its Shape as the open read it
ABORT = set()  # names whose next run raises FreeCADAbort (test 15)
BROKEN = set()  # names whose every run fails, of its own (test 26)


def _fromFile(obj):
    """Whether obj still holds the shape the open read (the stand-in's test, not the mark)."""
    seen = FROM_FILE.get((obj.Document.Name, obj.Name))
    shape = getattr(obj, "Shape", None)
    return seen is not None and shape is not None and not shape.isNull() and shape.isPartner(seen)


class Counter:
    """A Part::FeaturePython that counts its runs. Kind: "box" (10 mm at the origin), "notch"
    (its Base cut by a 2 mm corner box at `At`), "copy" (its Base moved by 20 in x)."""

    def __init__(self, obj, kind, base=None, at=V(8, 8, 8), link="App::PropertyLink"):
        obj.addProperty("App::PropertyString", "Kind")
        obj.addProperty(link, "Base")
        obj.addProperty("App::PropertyVector", "At")
        obj.Kind, obj.Base, obj.At = kind, base, at
        obj.Proxy = self

    def make(self, obj):
        if obj.Kind == "box":
            return Part.makeBox(10, 10, 10)
        base = obj.Base.Shape
        if obj.Kind == "notch":
            return base.cut(Part.makeBox(2, 2, 2, obj.At))
        moved = base.copy()
        moved.translate(V(20, 0, 0))
        return moved

    def execute(self, obj):
        RUNS[obj.Name] = RUNS.get(obj.Name, 0) + 1
        ORDER.append(obj.Name)
        if obj.Name in ABORT:
            ABORT.discard(obj.Name)
            raise App.Base.FreeCADAbort("stopped by the test")
        if obj.Name in BROKEN:
            raise RuntimeError("fails of its own (designed)")
        obj.Shape = self.make(obj)

    def dumps(self):
        return None

    def loads(self, state):
        return None


class Follower(Counter):
    """The stand-in: refuses while any input (out-list closure, plain Part::Feature left out: its
    shape is the file's for good) holds the shape the open read; with `Refuse` set, always.
    `Before`, done before that test: "write" its shape (new geometry, as a result check's refusal
    after `execute` wrote, test 17), "move" its Placement (the same TShape, as a Fillet's
    positionByBaseFeature(), test 19), "nested:<name>" recompute that object (a nested
    recomputeFeature(), test 23)."""

    def __init__(self, obj, base, link="App::PropertyLink"):
        super().__init__(obj, "notch", base, V(0, 0, 8), link)
        obj.addProperty("App::PropertyBool", "Refuse")
        obj.addProperty("App::PropertyString", "Before")

    def execute(self, obj):
        RUNS[obj.Name] = RUNS.get(obj.Name, 0) + 1
        ORDER.append(obj.Name)
        before = obj.Before
        if before == "write":
            obj.Shape = self.make(obj)
        elif before == "move":
            obj.Placement = App.Placement(V(0, 0, 1), App.Rotation())
        elif before.startswith("nested:"):
            obj.Document.getObject(before[len("nested:") :]).recompute()
        inputs = [o for o in obj.OutListRecursive if o.TypeId != "Part::Feature"]
        if obj.Refuse or any(_fromFile(o) for o in inputs):
            raise RuntimeError(REFUSAL)
        obj.Shape = self.make(obj)


class Holder:
    """A Part::FeaturePython holding an element reference (`Ref`, a face of B): its shape is a
    copy of that face, and it counts its runs (test 16)."""

    def __init__(self, obj, ref):
        obj.addProperty("App::PropertyLinkSub", "Ref")
        obj.Ref = ref
        obj.Proxy = self

    def execute(self, obj):
        RUNS[obj.Name] = RUNS.get(obj.Name, 0) + 1
        target, subs = obj.Ref
        obj.Shape = target.Shape.getElement(subs[0]).copy()

    def dumps(self):
        return None

    def loads(self, state):
        return None


class AddCube:
    """A PartDesign::FeatureAdditivePython that adds a 4 mm cube at `At`, counts its runs and,
    with `Refuses`, refuses while its BaseFeature holds the shape the open read (test 14)."""

    def __init__(self, obj, at, refuses):
        obj.addProperty("App::PropertyVector", "At")
        obj.addProperty("App::PropertyBool", "Refuses")
        obj.At, obj.Refuses = at, refuses
        obj.Proxy = self

    def execute(self, obj):
        RUNS[obj.Name] = RUNS.get(obj.Name, 0) + 1
        if obj.Refuses and _fromFile(obj.BaseFeature):
            raise RuntimeError(REFUSAL)
        cube = Part.makeBox(4, 4, 4, obj.At)
        obj.AddSubShape = cube
        obj.Shape = obj.BaseFeature.Shape.fuse(cube).removeSplitter()

    def dumps(self):
        return None

    def loads(self, state):
        return None


class _ShapeWrites:
    """Records the volume of each write to one object's Shape (test 14: no pass-through)."""

    def __init__(self, name):
        self.name, self.volumes = name, []

    def slotChangedObject(self, obj, prop):
        if obj.Name == self.name and prop == "Shape" and not obj.Shape.isNull():
            self.volumes.append(obj.Shape.Volume)


class TestFileInputRetry(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="fileinputretry-"))
        self.params = App.ParamGet(PARAMS)
        self.saved = {
            POLICY: self.params.GetInt(POLICY, -1),
            EVERY: self.params.GetBool(EVERY, False),
        }
        self.params.SetInt(POLICY, AUTO)
        self.params.SetBool(EVERY, True)
        self.env = os.environ.get("FREECAD_COMPAT_CHECK")
        os.environ["FREECAD_COMPAT_CHECK"] = "0"
        self.cachePath = None
        RUNS.clear()
        ORDER.clear()
        FROM_FILE.clear()
        ABORT.clear()
        BROKEN.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        if self.saved[POLICY] < 0:
            self.params.RemInt(POLICY)
        else:
            self.params.SetInt(POLICY, self.saved[POLICY])
        self.params.SetBool(EVERY, self.saved[EVERY])
        if self.env is None:
            os.environ.pop("FREECAD_COMPAT_CHECK", None)
        else:
            os.environ["FREECAD_COMPAT_CHECK"] = self.env
        if self.cachePath:
            import CompatCheck

            CompatCheck.cachePath = self.cachePath
        for name in list(App.listDocuments()):
            if name.startswith("FileInputRetry"):
                App.closeDocument(name)
        shutil.rmtree(self.dir, ignore_errors=True)

    # -- the model ---------------------------------------------------------------------------

    def _chain(
        self,
        name="FileInputRetry",
        root=False,
        plain=False,
        side=False,
        frozen=False,
        sideFirst=False,
        unrelated=False,
        before="",
    ):
        """A (box) -> B (notch) -> Follower -> After (copy), saved and closed; returns the path.
        root: A is a notch of `Root` (a box); plain: A is a notch of `P`, a plain Part::Feature
        box; side: `S`, a notch of A outside Follower's closure; frozen: Follower reads A
        directly (7.9 J: with B between, B would be a marked unfrozen input); sideFirst: S made
        before Follower, so a pass runs it first; unrelated: `U`, a box on nothing, made before
        Follower; before: Follower's `Before`."""
        doc = App.newDocument(name)
        top = None
        if root:
            top = doc.addObject("Part::FeaturePython", "Root")
            Counter(top, "box")
        if plain:
            top = doc.addObject("Part::Feature", "P")
            top.Shape = Part.makeBox(10, 10, 10)
        a = doc.addObject("Part::FeaturePython", "A")
        Counter(a, "notch" if top else "box", top, V(8, 0, 8))
        b = doc.addObject("Part::FeaturePython", "B")
        Counter(b, "notch", a)
        if sideFirst:
            s = doc.addObject("Part::FeaturePython", "S")
            Counter(s, "notch", a, V(0, 8, 8))
        if unrelated:
            u = doc.addObject("Part::FeaturePython", "U")
            Counter(u, "box")
        f = doc.addObject("Part::FeaturePython", "Follower")
        Follower(f, a if frozen else b)
        f.Before = before
        after = doc.addObject("Part::FeaturePython", "After")
        Counter(after, "copy", f)
        if side:
            s = doc.addObject("Part::FeaturePython", "S")
            Counter(s, "notch", a, V(0, 8, 8))
        doc.recompute()
        for o in doc.Objects:
            self.assertTrue(o.isValid(), o.Name)
        path = os.path.join(self.dir, name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        return path

    def _reopen(self, path):
        doc = App.openDocument(path)
        for o in doc.Objects:
            if hasattr(o, "Shape"):
                FROM_FILE[(doc.Name, o.Name)] = o.Shape
        RUNS.clear()
        ORDER.clear()
        return doc

    def _editXml(self, path, edit):
        temp = path + ".tmp"
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "Document.xml":
                    data = edit(data.decode("utf-8")).encode("utf-8")
                zout.writestr(item, data)
        os.replace(temp, path)

    def _subXml(self, path, pattern, repl):
        def edit(text):
            text, n = re.subn(pattern, repl, text, count=1)
            self.assertEqual(n, 1, pattern)
            return text

        self._editXml(path, edit)

    def assertValidNow(self, obj):
        self.assertTrue(obj.isValid(), f"{obj.Name}: {obj.getStatusString()}")
        self.assertNotIn("Invalid", obj.State)
        self.assertEqual(obj.getStatusString(), "Valid")

    def assertRefused(self, obj):
        self.assertFalse(obj.isValid())
        self.assertIn("Invalid", obj.State)
        self.assertIn(REFUSAL, obj.getStatusString())

    def marks(self, doc, *names):
        return [doc.getObject(n).ResultFromFile for n in names]

    def assertBookedWithSentence(self, obj):
        """Refused, its refusal not retried: booked with Ask's sentence (9.2)."""
        self.assertRefused(obj)
        text = obj.getStatusString()
        self.assertIn(ASK_TEXT, text[text.index(REFUSAL) + len(REFUSAL) :], text)

    def assertSameAsWhole(self, f, whole):
        """f's shape and names equal those of Follower in a copy of the file recomputed whole."""
        ref = App.openDocument(whole)  # not snapshotted: its Follower never refuses
        for o in ref.Objects:
            o.touch()
        ref.recompute()
        rf = ref.getObject("Follower")
        self.assertValidNow(rf)
        self.assertAlmostEqual(f.Shape.Volume, rf.Shape.Volume, places=9)
        keys = ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")  # BoundBox has no == by value
        self.assertEqual(
            [round(getattr(f.Shape.BoundBox, k), 9) for k in keys],
            [round(getattr(rf.Shape.BoundBox, k), 9) for k in keys],
        )
        self.assertEqual(dict(f.Shape.ElementMap), dict(rf.Shape.ElementMap))
        App.closeDocument(ref.Name)

    # -- 1. the mark -------------------------------------------------------------------------

    def testMark(self):
        """1. After the reopen A and B are marked; a recompute drops it; undoing that step brings
        it back with the file's shape; a copy by paste or import has none; a write that keeps the
        TShape keeps it, one that makes a new one drops it.
        Red on integration: DocumentObject has no ResultFromFile (AttributeError)."""
        path = self._chain()
        doc = self._reopen(path)
        a, b = doc.getObject("A"), doc.getObject("B")
        self.assertEqual(self.marks(doc, "A", "B"), [True, True])
        # A write that keeps the TShape (a placement) keeps the mark; one with a new TShape drops it
        b.Placement = App.Placement(V(0, 0, 1), App.Rotation())
        self.assertTrue(b.ResultFromFile)
        b.Placement = App.Placement()
        copy = doc.copyObject(a)  # paste: exportObjects/importObjects
        self.assertFalse(copy.ResultFromFile)
        doc.removeObject(copy.Name)
        # Undo of an edit and its recompute brings the file's shape and its mark back (a step
        # that changes no input is no undo step, ops#640: A's At, unused by a box, is the edit)
        doc.UndoMode = 1
        doc.openTransaction("edit A")
        a.At = V(8, 8, 8.5)
        doc.recompute()
        doc.commitTransaction()
        self.assertEqual(self.marks(doc, "A", "B"), [False, False])
        self.assertFalse(_fromFile(a))
        doc.undo()
        self.assertTrue(a.ResultFromFile)
        self.assertTrue(_fromFile(a), "undo did not bring the file's shape back")
        a.Shape = a.Shape.copy()  # a new TShape
        self.assertFalse(a.ResultFromFile)
        # Import (mergeProject: importObjects) never marks
        other = App.newDocument("FileInputRetryMerge")
        other.mergeProject(path)
        self.assertTrue(other.Objects)
        for o in other.Objects:
            self.assertFalse(o.ResultFromFile, o.Name)

    # -- 2, 3. the retry alone and in a pass -------------------------------------------------

    def testAlone(self):
        """2. Follower.recompute() ends valid; A and B ran once; no mark left; Follower's shape and
        names equal those of a copy of the file recomputed whole.
        Red on integration: Follower ends in error (A and B never recompute)."""
        path = self._chain()
        whole = os.path.join(self.dir, "whole.FCStd")
        shutil.copyfile(path, whole)
        doc = self._reopen(path)
        f = doc.getObject("Follower")
        f.recompute()
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B"), RUNS.get("Follower")), (1, 1, 2))
        self.assertEqual(self.marks(doc, "A", "B", "Follower"), [False, False, False])
        self.assertSameAsWhole(f, whole)

    def testInAPass(self):
        """3. Follower touched, doc.recompute(): A and B ran once, no mark left; After ran once and
        is valid; Follower has no error status, no log text, status string "Valid".
        Red on integration: Follower ends in error, and After fails naming it."""
        doc = self._reopen(self._chain())
        f, after = doc.getObject("Follower"), doc.getObject("After")
        f.touch()
        doc.recompute()
        self.assertValidNow(f)
        self.assertValidNow(after)
        self.assertEqual((RUNS.get("A"), RUNS.get("B"), RUNS.get("After")), (1, 1, 1))
        self.assertEqual(self.marks(doc, "A", "B"), [False, False])

    # -- 4, 5. what lies between, side branches ----------------------------------------------

    def testBetween(self):
        """4. B recomputed alone before, so only A is marked: the retry runs B again.
        Red on integration: Follower ends in error (a retry of the marked objects alone would
        leave B built on the file's A and Follower refusing on A)."""
        doc = self._reopen(self._chain())
        doc.getObject("B").recompute()
        self.assertEqual(self.marks(doc, "A", "B"), [True, False])
        RUNS.clear()
        f = doc.getObject("Follower")
        f.recompute()
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))

    def testSideBranch(self):
        """5. S, on A outside Follower's closure: after the alone retry it is touched and did not
        run; after doc.recompute() it ran once. In a whole-document pass it ran once in it.
        Red on integration: Follower ends in error and A never runs, so S is never touched."""
        doc = self._reopen(self._chain(side=True))
        s, f = doc.getObject("S"), doc.getObject("Follower")
        f.recompute()
        self.assertValidNow(f)
        self.assertIn("Touched", s.State)
        self.assertEqual(RUNS.get("S", 0), 0)
        doc.recompute()
        self.assertEqual(RUNS.get("S"), 1)
        self.assertValidNow(s)
        App.closeDocument(doc.Name)
        doc = self._reopen(os.path.join(self.dir, "FileInputRetry.FCStd"))
        doc.getObject("Follower").touch()
        doc.recompute()
        self.assertValidNow(doc.getObject("Follower"))
        self.assertEqual(RUNS.get("S"), 1)

    # -- 6, 7, 8. no retry: a real refusal, out of scope, frozen ------------------------------

    def _boxAndFillet(self, radius):
        doc = App.newDocument("FileInputRetryFillet")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (box, ["Edge1"])
        fillet.Radius = 1
        doc.recompute()
        self.assertTrue(fillet.isValid())
        fillet.Radius = radius
        path = os.path.join(self.dir, "FileInputRetryFillet.FCStd")
        doc.saveAs(path)  # saved touched at the new radius: the reopen does not recompute it
        App.closeDocument(doc.Name)
        return path

    def testRealRefusal(self):
        """6. A fillet of radius 20 on the 10 mm box, default scope: it ends in error with its
        text; the box was recomputed (lost its mark); a second recompute() does not retry again
        (the box's shape object stays the same).
        Red on integration: the box keeps the file's shape after the first recompute (no retry),
        and there is no ResultFromFile."""
        self.params.SetBool(EVERY, False)
        doc = self._reopen(self._boxAndFillet(20))
        box, fillet = doc.getObject("Box"), doc.getObject("Fillet")
        fillet.recompute()
        self.assertFalse(fillet.isValid())
        self.assertIn("Invalid", fillet.State)
        self.assertNotEqual(fillet.getStatusString(), "")
        self.assertFalse(_fromFile(box), "the box was not recomputed by the retry")
        self.assertFalse(box.ResultFromFile)
        shape = box.Shape
        fillet.recompute()
        self.assertFalse(fillet.isValid())
        self.assertTrue(box.Shape.isSame(shape), "a second refusal retried again")

    def testScope(self):
        """7. Default scope (dress-ups only): Follower, a Part::FeaturePython, gets no retry: it
        ends in error, A and B did not run and keep their marks.
        Red on integration only through the mark (AttributeError): integration has no retry, so
        the behaviour itself already holds there."""
        self.params.SetBool(EVERY, False)
        doc = self._reopen(self._chain())
        f = doc.getObject("Follower")
        f.recompute()
        self.assertRefused(f)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0)), (0, 0))
        self.assertEqual(self.marks(doc, "A", "B"), [True, True])

    def testFrozen(self):
        """8. A frozen (Freeze="1" in the file; Follower reads A directly, 7.9 J): Follower ran
        once and ends in error, A keeps its mark, Root above A did not run.
        Red on integration only through the mark (AttributeError), as 7."""
        path = self._chain(root=True, frozen=True)
        self._subXml(path, r'(<Object type="[^"]*" name="A" id="[0-9]+" )', r'\1Freeze="1" ')
        doc = self._reopen(path)
        self.assertIn("Freezed", doc.getObject("A").getStatusString())
        f = doc.getObject("Follower")
        f.recompute()
        self.assertRefused(f)
        self.assertEqual(RUNS.get("Follower"), 1)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("Root", 0)), (0, 0))
        self.assertTrue(doc.getObject("A").ResultFromFile)

    # -- 9. where the full recompute is the reference ----------------------------------------

    def testReference(self):
        """9. (a) ForkRelease lowered by one, check off: no retry, marks stay. (b) This build's
        release but another ProgramVersion (7.9 B): no retry. (c) Through the check: the first
        open checks and caches "same" (no retry needed: it recomputed all); the second open is a
        cache hit "same": retry, Follower valid. (d) That entry from another build of this
        release vouches for nothing (7.9 B): no retry.
        Red on integration: (c) Follower ends in error; (a), (b) only through the mark."""
        import CompatCheck

        path = self._chain()
        lowered = os.path.join(self.dir, "FileInputRetryLow.FCStd")
        other = os.path.join(self.dir, "FileInputRetryVer.FCStd")
        shutil.copyfile(path, lowered)
        shutil.copyfile(path, other)
        release = App.getForkRelease()
        self._subXml(lowered, r'(<Document\b[^>]*\bForkRelease=")\d+(")', rf"\g<1>{release - 1}\2")
        self._subXml(other, r'(<Document\b[^>]*\bProgramVersion=")([^"]*)(")', r"\1\2 other\3")
        for p in (lowered, other):
            doc = self._reopen(p)
            f = doc.getObject("Follower")
            f.recompute()
            self.assertRefused(f)
            self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0)), (0, 0), p)
            self.assertEqual(self.marks(doc, "A", "B"), [True, True], p)
            App.closeDocument(doc.Name)
        # Through the check, its cache in this test's folder
        os.environ.pop("FREECAD_COMPAT_CHECK", None)
        self.cachePath = CompatCheck.cachePath
        cache = os.path.join(self.dir, "cache", "cache.json")
        CompatCheck.cachePath = lambda: cache
        CompatCheck.reports.clear()
        FROM_FILE.clear()
        doc = App.openDocument(lowered)
        self.assertEqual(CompatCheck.reports.get(doc.Name, {}).get("verdict"), "same")
        App.closeDocument(doc.Name)
        CompatCheck.reports.clear()
        doc = self._reopen(lowered)  # the cache hit: not recomputed
        self.assertEqual(self.marks(doc, "A", "B"), [True, True])
        f = doc.getObject("Follower")
        f.recompute()
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))
        App.closeDocument(doc.Name)
        # (d) The same entry, stored by another build of this release
        with open(cache, encoding="utf-8") as fh:
            data = json.load(fh)
        for entry in data["entries"].values():
            self.assertTrue(entry["complete"])
            entry["build"] += " other"
        with open(cache, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        CompatCheck.reports.clear()
        doc = self._reopen(lowered)
        f = doc.getObject("Follower")
        f.recompute()
        self.assertRefused(f)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0)), (0, 0))

    # -- 10, 11. undo and abort, an object that writes no shape ------------------------------

    def testUndoAndAbort(self):
        """10. The alone retry in a transaction: after undo() (and, from a fresh open, after
        abortTransaction()) A and B hold the file's shape and mark again, and the next
        recompute() retries again and ends valid.
        Red on integration: the first Follower.recompute() ends in error."""
        path = self._chain()
        for close in ("undo", "abort"):
            doc = self._reopen(path)
            doc.UndoMode = 1
            a, b, f = doc.getObject("A"), doc.getObject("B"), doc.getObject("Follower")
            doc.openTransaction("retry")
            f.At = V(0, 0, 8.5)  # the edit that makes it a step (ops#640)
            f.recompute()
            self.assertValidNow(f)
            self.assertFalse(_fromFile(a), close)
            if close == "undo":
                doc.commitTransaction()
                doc.undo()
            else:
                doc.abortTransaction()
            self.assertTrue(_fromFile(a) and _fromFile(b), close)
            self.assertEqual(self.marks(doc, "A", "B"), [True, True], close)
            RUNS.clear()
            f.recompute()
            self.assertValidNow(f)
            self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1), close)
            App.closeDocument(doc.Name)

    def testNoShapeWritten(self):
        """11. P, a plain Part::Feature above A (its recompute writes no new shape): unmarked after
        the first retry; a second refusal (Refuse set: no input holds a file's shape) does not run
        the chain again.
        Red on integration: the first Follower.recompute() ends in error."""
        doc = self._reopen(self._chain(plain=True))
        f = doc.getObject("Follower")
        f.recompute()
        self.assertValidNow(f)
        self.assertFalse(doc.getObject("P").ResultFromFile)
        RUNS.clear()
        f.Refuse = True
        f.recompute()
        self.assertRefused(f)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0), RUNS.get("Follower")), (0, 0, 1))

    # -- 12. Ask -----------------------------------------------------------------------------

    def testAsk(self):
        """12. Policy Ask: the error stays, its text ends with Ask's sentence, nothing else ran;
        recomputeWithFileInputs() then gives 2's result.
        Red on integration: no sentence (and no recomputeWithFileInputs)."""
        self.params.SetInt(POLICY, ASK)
        doc = self._reopen(self._chain())
        f = doc.getObject("Follower")
        f.recompute()
        self.assertRefused(f)
        text = f.getStatusString()
        self.assertIn(ASK_TEXT, text[text.index(REFUSAL) + len(REFUSAL):], text)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0)), (0, 0))
        RUNS.clear()
        f.recomputeWithFileInputs()
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))
        self.assertEqual(self.marks(doc, "A", "B"), [False, False])

    # -- 14. the claimed path (a Body's continuation rule) -----------------------------------

    def testClaimed(self):
        """14. In a Body: Box -> Addy (refuses on the file's Box) -> Next. In a pass after the
        retry Addy is valid, no pass-through (a write of the Box's volume) went to Addy's shape,
        and Next ran once.
        Red on integration: Addy ends in error and its pass-through (1000 mm3) is written."""
        doc = App.newDocument("FileInputRetryBody")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        addy = doc.addObject("PartDesign::FeatureAdditivePython", "Addy")
        AddCube(addy, V(10, 0, 0), True)
        body.addObject(addy)
        nxt = doc.addObject("PartDesign::FeatureAdditivePython", "Next")
        AddCube(nxt, V(0, 0, 10), False)
        body.addObject(nxt)
        doc.recompute()
        self.assertTrue(nxt.isValid())
        path = os.path.join(self.dir, "FileInputRetryBody.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        doc = self._reopen(path)
        addy, nxt = doc.getObject("Addy"), doc.getObject("Next")
        writes = _ShapeWrites("Addy")
        App.addDocumentObserver(writes)
        try:
            addy.touch()
            doc.recompute()
        finally:
            App.removeDocumentObserver(writes)
        self.assertValidNow(addy)
        self.assertTrue(writes.volumes)
        for vol in writes.volumes:
            self.assertAlmostEqual(vol, 1064, places=6, msg=f"pass-through written: {writes.volumes}")
        self.assertEqual(RUNS.get("Next"), 1)
        self.assertAlmostEqual(nxt.Shape.Volume, 1128, places=6)

    # -- 15. an abort between the refusal and the second run ---------------------------------

    def testAbortBetween(self):
        """15. A's retry run raises FreeCADAbort (in a pass, and alone). From Python that is an
        ordinary failure of A, not the end of the pass: B and Follower are stopped, each naming
        its input, and the held refusal is gone. The abort that does end the pass (Esc) is
        FeatureFillet.cpp's abortBetweenRefusalAndRetry.
        Red on integration: A never runs (no retry), so the abort never happens."""
        path = self._chain()
        for alone in (False, True):
            doc = self._reopen(path)
            f = doc.getObject("Follower")
            ABORT.add("A")
            if alone:
                f.recompute()
            else:
                f.touch()
                doc.recompute()
            self.assertEqual(RUNS.get("A"), 1, f"alone={alone}: A's retry run did not happen")
            self.assertIn("stopped by the test", doc.getObject("A").getStatusString())
            self.assertIn("'A'", doc.getObject("B").getStatusString())
            self.assertFalse(f.isValid())
            self.assertIn("'B'", f.getStatusString())
            self.assertNotIn(ASK_TEXT, f.getStatusString())
            App.closeDocument(doc.Name)

    # -- 16. an edited input runs before the refusal: no retry in that call ------------------

    def _records(self, doc):
        """What C's reference into B comes to: its subs (short and mapped), B's names, C's face,
        its status, its reference report and the fingerprint a save writes for it."""
        b, c = doc.getObject("B"), doc.getObject("C")
        prop = c.getPropertyByName("Ref")
        path = os.path.join(self.dir, "records-%s.FCStd" % doc.Name)
        doc.saveCopy(path)
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("Document.xml").decode("utf-8")
        os.remove(path)
        data = xml[xml.index('<Object name="C"', xml.index("<ObjectData")) :]
        data = data[: data.index("</Object>")]
        return {
            "subs": tuple(prop[1]),
            "map": dict(b.Shape.ElementMap),
            "area": round(c.Shape.Area, 9),
            "center": tuple(round(v, 9) for v in c.Shape.CenterOfMass),
            "state": sorted(s for s in c.State if s != "Touched"),
            "status": c.getStatusString(),
            "report": repr(App.getReferenceReport(c)).replace(doc.Name, "<doc>"),
            "fp": re.findall(r'\bfp="([^"]*)"', data),
        }

    def testRecordsTwice(self):
        """16. B, edited, runs in the pass on the file's A before Follower refuses: a retry would
        run B a second time in the call (9.2), so the refusal is booked with Ask's sentence. B
        ran once, A did not run and keeps its mark, C's records are those of B's one run (as in
        a copy given the same edit and pass). recomputeWithFileInputs() then ends valid, and
        after the pass that runs C, C's records equal those of the copy recomputed whole."""
        doc = App.newDocument("FileInputRetry")
        a = doc.addObject("Part::FeaturePython", "A")
        Counter(a, "box")
        b = doc.addObject("Part::FeaturePython", "B")
        Counter(b, "notch", a)
        f = doc.addObject("Part::FeaturePython", "Follower")
        Follower(f, b)
        doc.recompute()
        notch = [
            i + 1
            for i, face in enumerate(b.Shape.Faces)
            if abs(face.Area - 4) < 1e-9 and abs(face.CenterOfMass.z - 8) < 1e-9
        ]
        self.assertEqual(len(notch), 1)
        c = doc.addObject("Part::FeaturePython", "C")
        Holder(c, (b, [f"Face{notch[0]}"]))
        doc.recompute()
        for o in doc.Objects:
            self.assertTrue(o.isValid(), o.Name)
        path = os.path.join(self.dir, "FileInputRetry.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        whole = os.path.join(self.dir, "whole.FCStd")
        shutil.copyfile(path, whole)

        doc = self._reopen(path)
        f = doc.getObject("Follower")
        doc.getObject("B").At = V(8, 8, 8.5)  # B touched: it runs before Follower refuses
        doc.recompute()
        self.assertBookedWithSentence(f)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B"), RUNS.get("C")), (0, 1, 1))
        self.assertTrue(doc.getObject("A").ResultFromFile)
        once = self._records(doc)

        ref = App.openDocument(whole)  # not snapshotted: its Follower never refuses
        ref.getObject("B").At = V(8, 8, 8.5)
        ref.recompute()
        self.assertEqual(once, self._records(ref))
        for o in ref.Objects:
            o.touch()
        ref.recompute()
        self.assertValidNow(ref.getObject("C"))
        theirs = self._records(ref)
        App.closeDocument(ref.Name)

        RUNS.clear()
        self.assertTrue(f.recomputeWithFileInputs())
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))
        doc.recompute()
        self.assertValidNow(doc.getObject("C"))
        mine = self._records(doc)
        self.assertEqual(mine, theirs)
        self.assertAlmostEqual(mine["center"][2], 8.5, places=9)

    # -- 17 to 24. the rule: the retry runs no object twice in one call (9.2, 9.6) -----------

    def testWroteBeforeRefusing(self):
        """17. Follower writes new geometry and then refuses (as a result check after `execute`
        wrote): alone under Auto it is not retried, ends in error with the sentence, A and B did
        not run and keep their marks; recomputeWithFileInputs() ends valid."""
        doc = self._reopen(self._chain(before="write"))
        f = doc.getObject("Follower")
        f.recompute()
        self.assertBookedWithSentence(f)
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0), RUNS.get("Follower")), (0, 0, 1))
        self.assertEqual(self.marks(doc, "A", "B"), [True, True])
        RUNS.clear()
        self.assertTrue(f.recomputeWithFileInputs())
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))

    def testMovedBeforeRefusing(self):
        """19. Follower rewrites its shape by a Placement only (the same TShape, as a Fillet's
        positionByBaseFeature()) and then refuses: that is no new geometry, so the retry runs,
        and Follower equals the whole recompute's."""
        path = self._chain(before="move")
        whole = os.path.join(self.dir, "whole.FCStd")
        shutil.copyfile(path, whole)
        doc = self._reopen(path)
        f = doc.getObject("Follower")
        f.recompute()
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B"), RUNS.get("Follower")), (1, 1, 2))
        self.assertSameAsWhole(f, whole)

    def testSideBranchRanFirst(self):
        """20. S, a side branch of A outside Follower's closure, touched and run before Follower
        in the pass: it depends on a taken input, so the refusal is not held (booked with the
        sentence) and A did not run."""
        doc = self._reopen(self._chain(sideFirst=True))
        doc.getObject("S").touch()
        doc.getObject("Follower").touch()
        doc.recompute()
        self.assertLess(ORDER.index("S"), ORDER.index("Follower"), ORDER)
        self.assertBookedWithSentence(doc.getObject("Follower"))
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0), RUNS.get("S")), (0, 0, 1))
        self.assertEqual(self.marks(doc, "A", "B"), [True, True])

    def testUnrelatedRanFirst(self):
        """21. U, on nothing, touched and run before Follower in the pass: the retry still runs
        and Follower ends valid."""
        doc = self._reopen(self._chain(unrelated=True))
        doc.getObject("U").touch()
        doc.getObject("Follower").touch()
        doc.recompute()
        self.assertLess(ORDER.index("U"), ORDER.index("Follower"), ORDER)
        self.assertValidNow(doc.getObject("Follower"))
        self.assertEqual((RUNS.get("A"), RUNS.get("B"), RUNS.get("U")), (1, 1, 1))

    def testWriteBetweenCalls(self):
        """22. A Python write of Follower's shape between two calls is in no call: the next
        retry still runs."""
        doc = self._reopen(self._chain(unrelated=True))
        doc.getObject("U").recompute()  # a call before
        f = doc.getObject("Follower")
        f.Shape = Part.makeBox(1, 1, 1)
        RUNS.clear()
        f.recompute()
        self.assertValidNow(f)
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))

    def testNestedCall(self):
        """23. In a pass S (a dependant of A) runs, then Follower's `execute` recomputes U by a
        nested recomputeFeature() and refuses: the outer call's records survive the nested
        call, so the refusal is not held."""
        doc = self._reopen(self._chain(sideFirst=True, unrelated=True, before="nested:U"))
        doc.getObject("S").touch()
        doc.getObject("Follower").touch()
        doc.recompute()
        self.assertLess(ORDER.index("S"), ORDER.index("Follower"), ORDER)
        # U ran inside Follower's run (the pass runs it again after: a lone recompute leaves it
        # touched, as in test 5)
        self.assertLess(ORDER.index("Follower"), ORDER.index("U"), ORDER)
        self.assertBookedWithSentence(doc.getObject("Follower"))
        self.assertEqual((RUNS.get("A", 0), RUNS.get("B", 0)), (0, 0))
        # Without S, the same nested call leaves the retry alone
        App.closeDocument(doc.Name)
        doc = self._reopen(os.path.join(self.dir, "FileInputRetry.FCStd"))
        doc.getObject("Follower").touch()
        doc.recompute()
        self.assertValidNow(doc.getObject("Follower"))
        self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))

    def testOtherDocument(self):
        """24. A and B in one document, Follower in another, by an XLink to B. Alone: the retry
        runs A and B there and Follower ends valid. In a pass of Follower's document that runs
        an edited B first: not held (booked with the sentence), A did not run; then
        recomputeWithFileInputs() ends valid."""
        src = App.newDocument("FileInputRetrySrc")
        a = src.addObject("Part::FeaturePython", "A")
        Counter(a, "box")
        b = src.addObject("Part::FeaturePython", "B")
        Counter(b, "notch", a)
        src.recompute()
        srcPath = os.path.join(self.dir, "FileInputRetrySrc.FCStd")
        src.saveAs(srcPath)
        doc = App.newDocument("FileInputRetryUse")
        path = os.path.join(self.dir, "FileInputRetryUse.FCStd")
        doc.saveAs(path)  # an XLink's owner document must be saved
        f = doc.addObject("Part::FeaturePython", "Follower")
        Follower(f, b, "App::PropertyXLink")
        doc.recompute()
        self.assertTrue(f.isValid())
        doc.save()
        App.closeDocument(doc.Name)
        App.closeDocument(src.Name)
        for alone in (True, False):
            src = self._reopen(srcPath)
            doc = App.openDocument(path)
            for o in doc.Objects:
                FROM_FILE[(doc.Name, o.Name)] = o.Shape
            f = doc.getObject("Follower")
            self.assertEqual(self.marks(src, "A", "B"), [True, True])
            if alone:
                f.recompute()
                self.assertValidNow(f)
                self.assertEqual((RUNS.get("A"), RUNS.get("B")), (1, 1))
                self.assertEqual(self.marks(src, "A", "B"), [False, False])
            else:
                src.getObject("B").At = V(8, 8, 8.5)
                doc.recompute()
                self.assertEqual(RUNS.get("B"), 1, ORDER)
                self.assertBookedWithSentence(f)
                self.assertEqual(RUNS.get("A", 0), 0)
                RUNS.clear()
                self.assertTrue(f.recomputeWithFileInputs())
                self.assertValidNow(f)
                self.assertEqual(RUNS.get("A"), 1)
            App.closeDocument(doc.Name)
            App.closeDocument(src.Name)

    def testCacheClearedBeforeRefusing(self):
        """25. A Fillet whose file holds an AddSubShape (a pattern's cache) and whose base was
        moved by a Placement between calls (the same TShape: the box keeps its mark): its run
        moves its shape and DressUp::onChanged(Shape) clears the cache, which is no new result,
        so the retry runs, as it does without the cache (9.6, condition 2; review pr1491f-r1 F1)."""
        self.params.SetBool(EVERY, False)
        for cache in (False, True):
            doc = App.newDocument("FileInputRetryCache")
            body = doc.addObject("PartDesign::Body", "Body")
            box = body.newObject("PartDesign::AdditiveBox", "Box")
            box.Length = box.Width = box.Height = 10
            doc.recompute()
            fillet = body.newObject("PartDesign::Fillet", "Fillet")
            fillet.Base = (box, ["Edge1"])
            fillet.Radius = 1
            doc.recompute()
            if cache:
                fillet.AddSubShape = Part.makeBox(1, 1, 1)  # as a pattern's getAddSubShape() leaves it
            fillet.Radius = 20
            path = os.path.join(self.dir, "FileInputRetryCache%d.FCStd" % cache)
            doc.saveAs(path)
            App.closeDocument(doc.Name)
            doc = self._reopen(path)
            box, fillet = doc.getObject("Box"), doc.getObject("Fillet")
            self.assertEqual(fillet.AddSubShape.isNull(), not cache)
            box.Placement = App.Placement(V(0, 0, 0.5), App.Rotation())
            self.assertTrue(box.ResultFromFile)
            fillet.recompute()
            self.assertFalse(fillet.isValid())
            self.assertFalse(box.ResultFromFile, "cache=%s: the retry did not run" % cache)
            App.closeDocument(doc.Name)

    def testInputFailsInTheRetry(self):
        """26. B fails of its own when the retry runs it, so Follower is stopped without running
        again: its error names B, as the whole recompute's does, and the held refusal, whose advice
        would lead nowhere, is gone (review pr1491f-r1). B healthy again, all is made."""
        path = self._chain()

        def outcome(doc):
            return [doc.getObject(n).getStatusString() for n in ("A", "B", "Follower", "After")]

        doc = self._reopen(path)
        FROM_FILE.clear()  # the reference: Follower never refuses
        BROKEN.add("B")
        for o in doc.Objects:
            o.touch()
        doc.recompute()
        whole = outcome(doc)
        self.assertIn("'B'", whole[2])
        App.closeDocument(doc.Name)
        for how in ("alone", "pass", "withFileInputs"):
            BROKEN.clear()
            doc = self._reopen(path)
            BROKEN.add("B")
            f = doc.getObject("Follower")
            if how == "alone":
                f.recompute()
            elif how == "pass":
                f.touch()
                doc.recompute()
            else:
                f.recomputeWithFileInputs()
            self.assertEqual(RUNS.get("B"), 1, how)
            self.assertFalse(f.isValid(), how)
            self.assertEqual(outcome(doc), whole, how)
            BROKEN.clear()
            doc.recompute()
            for o in doc.Objects:
                self.assertValidNow(o)
            App.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
