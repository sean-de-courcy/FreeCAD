# SPDX-License-Identifier: LGPL-2.1-or-later
"""FreeCAD-CH (ops#1521): a view's line formats read from Python.

The view owns its formats; Python only reads them. Each case runs in a FreeCADCmd of its own, since
a format freed twice ends the process."""

import os
import subprocess
import sys
import tempfile
import unittest

import FreeCAD as App

COUNT = 50

CHILD = """\
import os, traceback
import FreeCAD as App
COUNT = {count}
out = open(os.environ["LINE_FORMAT_TEST_OUT"], "w", encoding="utf-8")
def say(text):
    out.write(text + chr(10))
    out.flush()
def tag(item):
    try:
        return item.Tag
    except ReferenceError:
        return "gone"
try:
    doc = App.newDocument("LineFormats")
    view = doc.addObject("TechDraw::DrawViewPart", "View")
    for i in range(COUNT):
        view.formatGeometricEdge(i, 2, 0.7, (1.0, 0.0, 0.0), True)
{body}
    # the freed memory is used again, so that a second free shows
    junk = [bytearray(64 + i % 200) for i in range(20000)]
    del junk
    say("end")
except BaseException:
    say(traceback.format_exc())
out.close()
os._exit(0)
"""


def _freecadCmd():
    name = "FreeCADCmd.exe" if sys.platform == "win32" else "FreeCADCmd"
    if os.path.basename(sys.executable).lower().startswith("freecadcmd"):
        return sys.executable
    for folder in ("bin", "MacOS", ""):
        path = os.path.join(App.getHomePath(), folder, name)
        if os.path.isfile(path):
            return path
    raise FileNotFoundError("FreeCADCmd next to " + App.getHomePath())


class LineFormatTest(unittest.TestCase):
    def _run(self, *body):
        """The lines the child wrote, `body` run on a view with COUNT restyled lines."""
        with tempfile.TemporaryDirectory(prefix="lineformat-") as folder:
            script = os.path.join(folder, "child.py")
            out = os.path.join(folder, "out.txt")
            home = os.path.join(folder, "home")
            os.mkdir(home)
            with open(script, "w", encoding="utf-8") as fh:
                text = "".join("    " + line + chr(10) for line in body)
                fh.write(CHILD.format(count=COUNT, body=text))
            run = subprocess.run(
                [_freecadCmd(), script],
                env=dict(os.environ, LINE_FORMAT_TEST_OUT=out, FREECAD_USER_HOME=home),
                cwd=folder,
                timeout=120,
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            with open(out, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        self.assertEqual(run.returncode, 0, lines)
        self.assertEqual(lines[-1:], ["end"], lines)
        return lines

    def testReadAndClosed(self):
        """The formats are read, let go of, and the document is closed (what the upgrade check
        does at an open)."""
        lines = self._run("say(str(len(view.GeomFormats)))", "App.closeDocument(doc.Name)")
        self.assertEqual(lines[0], str(COUNT))

    def testHeldPastTheDocument(self):
        """A format a script holds past its document is gone, not a stale pointer."""
        lines = self._run(
            "held = view.GeomFormats",
            "say(str(tag(held[0]) != 'gone'))",
            "App.closeDocument(doc.Name)",
            "say(tag(held[0]))",
            "del held",
        )
        self.assertEqual(lines[:2], ["True", "gone"])

    def testReplacedOnesWrittenBack(self):
        """Formats the view has replaced since they were read are refused when written back, in a
        list or alone, and the view keeps its own."""
        lines = self._run(
            "held = view.GeomFormats",
            "view.formatGeometricEdge(99, 2, 0.7, (1.0, 0.0, 0.0), True)",
            "for value in (held[:-1], held[0]):",
            "    try:",
            "        view.GeomFormats = value",
            "        say('written')",
            "    except ReferenceError:",
            "        say('refused')",
            "say(str(len(view.GeomFormats)))",
        )
        self.assertEqual(lines[:3], ["refused", "refused", str(COUNT + 1)])

    def testCosmeticsClearedAfterReading(self):
        """A view's cosmetic lines and points, read and then cleared: the view has none, the ones a
        script holds stay readable, and an undo brings them back."""
        lines = self._run(
            "box = doc.addObject('Part::Box', 'Box')",
            "page = doc.addObject('TechDraw::DrawPage', 'Page')",
            "page.Template = doc.addObject('TechDraw::DrawSVGTemplate', 'Template')",
            "view.Source = [box]",
            "page.addView(view)",
            "doc.recompute()",  # a line needs a view with geometry
            "v = App.Vector",
            "for i in range(COUNT):",
            "    view.makeCosmeticLine(v(i, 0, 0), v(i, 9, 0))",
            "    view.makeCosmeticVertex(v(i, 0, 0))",
            "held = view.CosmeticEdges + view.CosmeticVertexes",
            "say(str(len(held)))",
            "tags = [tag(c) for c in held]",
            "doc.openTransaction('clear')",
            "view.clearCosmeticEdges()",
            "view.clearCosmeticVertices()",
            "doc.commitTransaction()",
            "say(str(len(view.CosmeticEdges + view.CosmeticVertexes)))",
            "junk = [bytearray(64 + i % 400) for i in range(20000)]",
            "say(str([tag(c) for c in held] == tags))",
            "doc.undo()",
            "say(str([tag(c) for c in view.CosmeticEdges + view.CosmeticVertexes] == tags))",
            "del held, junk",
            "App.closeDocument(doc.Name)",
        )
        self.assertEqual(lines[:4], [str(2 * COUNT), "0", "True", "True"])

    def testWrittenBack(self):
        """The formats read are written back, which replaces the view's own by copies: the same
        formats by their tags, the replaced ones gone."""
        lines = self._run(
            "held = view.GeomFormats",
            "tags = [tag(f) for f in held]",
            "view.GeomFormats = held",
            "say(tag(held[0]))",
            "say(str([tag(f) for f in view.GeomFormats] == tags))",
            "del held",
            "App.closeDocument(doc.Name)",
        )
        self.assertEqual(lines[:2], ["gone", "True"])
