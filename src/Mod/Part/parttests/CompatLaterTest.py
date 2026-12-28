# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""Tests of CompatLater (ops#1556 b): plain files, no document."""

import hashlib
import os
import tempfile
import unittest
import zipfile

import CompatLater


class CompatLaterTest(unittest.TestCase):
    def setUp(self):
        # (brackets in the name: a folder's name is no pattern)
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="compatlater-[x]-"))

    def _file(self, *parts, data=b"old"):
        path = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def _archive(self, name, entries):
        path = os.path.join(self.dir, name)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for entry, size in entries.items():
                archive.writestr(entry, b"\0" * size)
        return path

    @staticmethod
    def _sha(data=b"old"):
        return hashlib.sha256(data).hexdigest()

    def testShapesAreCountedUnpacked(self):
        """Saved shapes only, at their unpacked size: not the maps, not the document's text."""
        path = self._archive(
            "a.FCStd",
            {
                "Pad.Shape.brp": 1 << 20,
                "Box.Shape1.bin": 1 << 20,
                "Pad.Shape.Map.txt": 1 << 20,
                "Document.xml": 1 << 20,
            },
        )
        self.assertEqual(CompatLater.shapesMB(path), 2.0)

    def testTheOpenIsDecidedAsOne(self):
        """Two documents that each stay below the limit are above it together."""
        one = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        two = self._archive("b.FCStd", {"Pad.Shape.brp": 1 << 20})
        limit = 1.5 * CompatLater.SECONDS_PER_MB
        self.assertFalse(CompatLater.takesTooLong({one: None}, limit))
        self.assertTrue(CompatLater.takesTooLong({one: None, two: None}, limit))

    def testAKnownTimeCounts(self):
        """The time the last check took replaces the estimate, both ways."""
        path = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        self.assertTrue(CompatLater.takesTooLong({path: 1000.0}, 300))
        self.assertFalse(CompatLater.takesTooLong({path: 0.5}, 1))

    def testTheLimitsEnds(self):
        """0 never waits for a file with shapes, a negative limit always waits; nothing to check
        is never too long; a file that can't be read is left to the check."""
        path = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        self.assertTrue(CompatLater.takesTooLong({path: None}, 0))
        self.assertFalse(CompatLater.takesTooLong({path: 1e9}, -1))
        self.assertFalse(CompatLater.takesTooLong({}, 0))
        broken = self._file("broken.FCStd", data=b"no archive")
        missing = os.path.join(self.dir, "missing.FCStd")
        self.assertEqual(CompatLater.estimate({broken: None, missing: None}), 0.0)

    def testTheFileOnDiskIsTheOldOneUntilASave(self):
        path = self._file("X.FCStd")
        self._file("legacy-before-fork-9.0.0", "X.FCStd")
        self.assertEqual(CompatLater.findOldFile(path, self._sha()), path)

    def testAKeptFileIsFoundByItsBytes(self):
        """After a save: the second copy X.2.FCStd in another release's folder, not the first,
        which holds another version."""
        path = self._file("X.FCStd", data=b"new")
        self._file("legacy-before-fork-9.0.0", "X.FCStd", data=b"older")
        self._file("legacy-before-fork-9.0.0", "LEGACY.txt")
        kept = self._file("legacy-before-release-99", "X.2.FCStd")
        self.assertEqual(CompatLater.findOldFile(path, self._sha()), kept)
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), size=3), kept)
        self.assertIsNone(CompatLater.findOldFile(path, self._sha(), size=4))

    def testAfterASaveAsAndInTheUsersFolder(self):
        """Saved elsewhere: found at the place it was opened, or beside that, or in the fallback."""
        path = self._file("elsewhere", "Y.FCStd", data=b"new")
        original = self._file("X.FCStd")
        self.assertIsNone(CompatLater.findOldFile(path, self._sha()))
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), original=original), original)
        home = os.path.join(self.dir, "home")
        kept = self._file("home", self._sha()[:12], "legacy-before-fork-9.0.0", "X.FCStd")
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), fallback=home), kept)

    def testNotFound(self):
        """No file at the place at all, and none kept."""
        path = os.path.join(self.dir, "gone", "X.FCStd")
        self.assertIsNone(CompatLater.findOldFile(path, self._sha(), original=path))


if __name__ == "__main__":
    unittest.main()
