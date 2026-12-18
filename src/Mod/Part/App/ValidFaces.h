// SPDX-License-Identifier: LGPL-2.1-or-later
// FreeCAD-CH: faces already checked valid in this recompute (ops#1463, part B)

#pragma once

#include <Mod/Part/PartGlobal.h>

class TopoDS_Shape;

namespace Part::KernelBudget
{

/** The faces of a Boolean's inputs that its input check found valid, for the feature's result
 * check (ops#1463 B, notes/boolean-speed-1463-design.md): a tool face the fuse didn't change is in
 * its result as the same TShape, orientation and transform, and a shape valid by the shape check
 * has every face valid alone. The notes are this thread's and are kept only inside a
 * ValidFacesScope, which clears them when it closes (exceptions included). Clearing early only
 * loses notes. FREECAD_CH_VALID_INPUT_FACES: "off" notes nothing; "verify" notes, and the result
 * check checks the faces it would skip anyway and logs each disagreement. */
class PartExport ValidFacesScope
{
public:
    ValidFacesScope();
    ~ValidFacesScope();
    ValidFacesScope(const ValidFacesScope&) = delete;
    ValidFacesScope(ValidFacesScope&&) = delete;
    ValidFacesScope& operator=(const ValidFacesScope&) = delete;
    ValidFacesScope& operator=(ValidFacesScope&&) = delete;
};

enum class ValidFacesMode
{
    On,
    Off,
    Verify
};
/// FREECAD_CH_VALID_INPUT_FACES, read once
PartExport ValidFacesMode validFacesMode();

/** The count of in-place repairs (TopoShape::fix()) on any thread so far. Read before a check:
 * a note taken with an older count than the current one is never used */
PartExport unsigned long validFacesGeneration();

/** Notes every face of shape, as its explorer reads it (TShape, orientation, transform), as
 * checked valid when generation was read. Nothing outside a ValidFacesScope, or when off */
PartExport void noteValidFaces(const TopoDS_Shape& shape, unsigned long generation);

/// Whether face is noted: the same TShape, orientation and transform, no repair since
PartExport bool notedValid(const TopoDS_Shape& face);

/** Drops every note, on every thread (from now on): a repair changes the shape it reads, which
 * can share sub-shapes with a noted one */
PartExport void forgetValidFaces();

}  // namespace Part::KernelBudget
