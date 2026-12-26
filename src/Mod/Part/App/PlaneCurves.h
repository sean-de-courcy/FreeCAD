// SPDX-License-Identifier: LGPL-2.1-or-later
// FreeCAD-CH: a plane face's copy with its plane curves stored once (ops#1303)

#pragma once

#include <TopoDS_Face.hxx>

#include <Mod/Part/PartGlobal.h>

namespace Part::KernelBudget
{

/** A private copy of a plane face whose edges carry the curve on the plane that
 * BRep_Tool::CurveOnPlane would build at every read, stored once (notes/boolean-040-speed-1303.md
 * 2g; the result check's copy). The same wires, edges' contents, vertices, locations and
 * orientations; an edge whose vertex lies further than half its tolerance from that curve's end
 * keeps none. The edges stored and kept are counted (stepCount) under the names given. The face
 * is only read. Null when the face is not one to copy (not on a Geom_Plane, a wire used twice, a
 * child of an unexpected type) */
PartExport TopoDS_Face
withPlaneCurves(const TopoDS_Face& face, const char* storedName, const char* keptName);

}  // namespace Part::KernelBudget
