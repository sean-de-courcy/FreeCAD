# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

"""Corpus cases (ops#1188, class E): a solver document saved at the rename floor or above, below
the build's naming revision, follows its references by name, as after a fix without a bump.

A naming bump at or above the floor is local: it changes only the names of elements its fix
changed itself (a join's), so every other element keeps the name it was saved with. A case saves
its document, ages its stamps to the build's previous revision (at the floor or above; the case
can't be made on a build whose previous revision is below the floor) without renaming anything,
opens it again and edits the profile before the first recompute. By name, each reference follows
its element through the edit; the place-only migration of a rename (`migration_rename`) would read
the edit as a reason to refuse the place picks.

Model (designed, `migration_rename`'s): a 10 x 6 rectangle padded 4 high; a holder references the
top back edge, the right face and the top back right vertex.
"""

import importlib.util
import os
import sys

import FreeCAD as App

from PartDesignTests.Scenarios.harness import X, Y, Z, ScenarioError, edge, face, vertex


def _migrationRename():
    """`migration_rename` of this folder, by path (cases are loaded by path, not as a package)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migration_rename.py")
    spec = importlib.util.spec_from_file_location("local_step_names_mr", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["local_step_names_mr"] = module
    spec.loader.exec_module(module)
    return module


mr = _migrationRename()


def ageStampsLocally(xml):
    """The document's XML with every shape stamped with the build's previous naming revision,
    which must be at the rename floor or above (a local step). A build without the floor (no
    `getNamingRenameFloor`) ages the same way: there the file takes the place-only migration."""
    previous = mr.currentRevision() - 1
    floor = getattr(App, "getNamingRenameFloor", None)
    if floor is not None and previous < floor():
        raise ScenarioError(
            "revision %d is below the rename floor %d: no local step to model" % (previous, floor())
        )

    def age(match):
        return mr.re.sub(r"\.F[0-9]+", ".F%d" % previous, match.group(0))

    return mr.re.sub(r'ElementMap="[^"]*"', age, xml)


class LocalStep(mr.Migrates):
    """`migration_rename.Migrates` with the stamps aged by a local step and no name changed."""

    abstract = True
    area = "local_step_names"
    ISSUE = "ops#1188"
    FOUND_BY = "fx1188"
    REFS = ("back_edge", "right_face", "corner")

    def migrate(self, doc):
        folder = getattr(self, "folder", None) or mr.tempfile.mkdtemp(prefix="NamingScenario")
        self.folder = folder
        path = os.path.join(folder, doc.Name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        files = mr.readFile(path)
        files["Document.xml"] = ageStampsLocally(files["Document.xml"].decode("utf-8")).encode(
            "utf-8"
        )
        mr.writeFile(path, files)
        self.doc = self.openDocument(path)
        self.editAfterOpen(self.doc)

    # the profile's back and right sides after the edit (the saved model: 6 and 10)
    backY = 6
    rightX = 10

    def build(self, doc):
        body = mr.m.body(doc)
        profile = mr.m.sketch(doc, "Profile", mr.m.rectangle(0, 0, 10, 6), body)
        pad = mr.m.pad(body, profile, 4)
        doc.recompute()
        holder = doc.addObject("App::FeaturePython", "Holder")
        for prop in ("Edge", "Face", "Vertex"):
            holder.addProperty("App::PropertyLinkSub", prop)
        holder.Edge = (pad, self.names(pad, self.backEdge()))
        holder.Face = (pad, self.names(pad, self.rightFace()))
        holder.Vertex = (pad, self.names(pad, self.corner()))
        self.ref("back_edge", holder, "Edge", self.backEdge)
        self.ref("right_face", holder, "Face", self.rightFace)
        self.ref("corner", holder, "Vertex", self.corner)

    def backEdge(self):
        return edge("line", direction=X, through=(0, self.backY, 4))

    def rightFace(self):
        return face("plane", normal=X, through=(self.rightX, 1, 1))

    def corner(self):
        return vertex(at=(self.rightX, self.backY, 4))


class LocalStepMovedSides(LocalStep):
    """The profile's back side moved to y = 7 and its right side to x = 11 before the first
    recompute: nothing sits at the saved places, and every reference follows its element by name
    (Onshape keeps all three)."""

    def editAfterOpen(self, doc):
        mr.m.setLines(
            doc.Profile,
            {
                0: ((0, 0), (11, 0)),
                1: ((11, 0), (11, 7)),
                2: ((11, 7), (0, 7)),
                3: ((0, 7), (0, 0)),
            },
        )
        self.backY = 7
        self.rightX = 11


class LocalStepIndexShift(LocalStep):
    """`migration_rename`'s chamfer of the corner (10, 0) before the first recompute: the indexes
    after the front line shift and the referenced elements stay in place. By name each reference
    keeps its element."""

    def editAfterOpen(self, doc):
        mr.m.setLines(doc.Profile, {0: ((0, 0), (8, 0)), 1: ((10, 2), (10, 6))})
        doc.Profile.addGeometry(mr.m.polyline([(8, 0), (10, 2)]), False)
