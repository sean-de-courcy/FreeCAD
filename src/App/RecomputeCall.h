// SPDX-License-Identifier: LGPL-2.1-or-later

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/

#pragma once

#include <FCGlobal.h>

namespace App
{

class DocumentObject;

/**
 * Records that \a obj's Shape took new geometry (another TShape) in the recompute call open on
 * this thread, if one is open (FreeCAD-CH, ops#1491). A refusal of an object whose run wrote new
 * geometry is not held for a retry after its file inputs (Document::_recomputeFeature()): the
 * retry would run the object's write twice in one call. A write that keeps the TShape (a
 * Placement) is no new geometry: a whole recompute makes the same one.
 */
AppExport void noteNewGeometryInRecompute(const DocumentObject* obj);

}  // namespace App
