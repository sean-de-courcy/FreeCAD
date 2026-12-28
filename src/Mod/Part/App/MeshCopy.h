// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <vector>

#include <Standard_Transient.hxx>
#include <TopoDS_Shape.hxx>

#include <Mod/Part/PartGlobal.h>

namespace Part
{

/// The display mesh a shape was given, and with what (FreeCAD-CH ops#1303)
struct PartExport MeshRecord
{
    TopoDS_Shape shape;
    double deflection = -1.0;
    double angle = -1.0;
    /// The faces' triangulations, then the edges' own polygons, in TopExp::MapShapes order
    std::vector<Handle(Standard_Transient)> meshes;
    /// How many of its faces got another shape's mesh (copyMesh())
    int copiedFaces = 0;

    void take(const TopoDS_Shape& meshed, double deflectionUsed, double angleUsed, int copied);
    /// It was made with these parameters, and nothing meshed or cleaned the shape since
    bool holds(double deflectionWanted, double angleWanted) const;
};

struct MeshCopy
{
    /// Faces that got a copy of their counterpart's mesh
    int faces = 0;
    /// Every face and every free edge did, so there is nothing left to mesh
    bool complete = false;
};

/** Gives the faces of `to`, which has no mesh, the mesh of their counterparts in `from`, where
 * meshing them would give the same (FreeCAD-CH ops#1303).
 *
 * Nothing is copied unless both have the same location and are built alike all through: the same
 * tree of subshapes, shared, oriented and placed the same way. Then a face is copied if its
 * surface, tolerance and flags, and each of its edges' curves, ranges, flags and vertices, are equal
 * number for number, 0 and -0 apart. A trimmed 2D curve counts as the curve it trims: the edge's
 * range is what is read. BRepMesh_IncrementalMesh, with the parameters `from` was meshed with,
 * keeps the copies and meshes the other faces to the edges they share with them. Where a subshape has
 * a location, it is every face or none. The copies carry no normals: a display adds its own.
 */
PartExport MeshCopy copyMesh(const TopoDS_Shape& from, const TopoDS_Shape& to);

}  // namespace Part
