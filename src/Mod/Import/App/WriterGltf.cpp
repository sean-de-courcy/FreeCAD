// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2023 Werner Mayer <wmayer[at]users.sourceforge.net>     *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Lesser General Public      *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 **************************************************************************/


#include <boost/core/ignore_unused.hpp>
#include <Standard_Version.hxx>
#include <TColStd_IndexedDataMapOfStringString.hxx>
#include <Message_ProgressRange.hxx>
#include <RWGltf_CafWriter.hxx>
#include <BRepMesh_IncrementalMesh.hxx>
#include <BRepTools.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <IMeshTools_Parameters.hxx>
#include <Poly_Polygon3D.hxx>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <TDF_LabelSequence.hxx>
#include <TopExp.hxx>
#include <TopLoc_Location.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Iterator.hxx>
#include <XCAFDoc_DocumentTool.hxx>
#include <XCAFDoc_ShapeTool.hxx>

#include "WriterGltf.h"
#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/Tools.h>
#include <Mod/Part/App/Tools.h>
#include <Mod/Part/App/encodeFilename.h>

#include <utility>
#include <vector>

using namespace Import;

namespace
{
/** FreeCAD-CH (ops#1303): the writer writes the triangulation it finds and nothing for a face that has
 * none: an object never shown, any object without the GUI. Those faces are
 * meshed for the write only, since the shapes are the document's own and a mesh left in one changes
 * its bounding box. A shape that can't be meshed is left out with a warning, the others are written.
 */
class MissingMeshes
{
public:
    explicit MissingMeshes(const Handle(TDocStd_Document) & hDoc)
        : MissingMeshes()  // so that the destructor also runs when the mesher throws
    {
        // as finely as a view provider's defaults
        constexpr double deviation = 0.2;
        const double angle = Base::toRadians(28.65);

        int left = 0;
        BRep_Builder builder;
        TDF_LabelSequence labels;
        XCAFDoc_DocumentTool::ShapeTool(hDoc->Main())->GetShapes(labels);
        for (const TDF_Label& label : labels) {
            if (!XCAFDoc_ShapeTool::IsSimpleShape(label)) {
                continue;
            }
            TopoDS_Shape shape = XCAFDoc_ShapeTool::GetShape(label);
            TopTools_IndexedMapOfShape all;
            TopExp::MapShapes(shape, TopAbs_FACE, all);
            TopoDS_Compound missing;
            builder.MakeCompound(missing);
            bool any = false;
            for (const TopoDS_Shape& face : all) {
                TopLoc_Location location;
                if (BRep_Tool::Triangulation(TopoDS::Face(face), location).IsNull()) {
                    builder.Add(missing, face);
                    any = true;
                }
            }
            if (!any) {
                continue;
            }
            builder.Add(faces, missing);
            notePolygons(missing);
            try {
                IMeshTools_Parameters parameters;
                parameters.Deflection = Part::Tools::getDeflection(shape, deviation);
                if (!(parameters.Deflection > Precision::Confusion())) {
                    parameters.Deflection = Precision::Confusion();
                }
                parameters.Angle = angle;
                parameters.InParallel = Standard_True;
                parameters.AllowQualityDecrease = Standard_True;
                BRepMesh_IncrementalMesh mesh(missing, parameters);
            }
            catch (const Standard_Failure&) {
                // its faces without a triangulation are counted below
            }
            for (TopoDS_Iterator it(missing); it.More(); it.Next()) {
                TopLoc_Location location;
                if (BRep_Tool::Triangulation(TopoDS::Face(it.Value()), location).IsNull()) {
                    ++left;
                }
            }
        }
        if (left > 0) {
            Base::Console().warning(
                "glTF export: %d face(s) could not be meshed and are not in the file\n",
                left
            );
        }
    }
    ~MissingMeshes()
    {
        // Clean() also takes the polygons of the faces' edges, which a wire on display may share
        BRepTools::Clean(faces);
        BRep_Builder builder;
        for (const auto& [edge, polygon] : polygons) {
            TopLoc_Location location;
            if (BRep_Tool::Polygon3D(edge, location).IsNull()) {
                builder.UpdateEdge(edge, polygon);
            }
        }
    }
    MissingMeshes(const MissingMeshes&) = delete;
    MissingMeshes(MissingMeshes&&) = delete;
    MissingMeshes& operator=(const MissingMeshes&) = delete;
    MissingMeshes& operator=(MissingMeshes&&) = delete;

private:
    MissingMeshes()
    {
        BRep_Builder().MakeCompound(faces);
    }

    void notePolygons(const TopoDS_Shape& shape)
    {
        TopTools_IndexedMapOfShape edges;
        TopExp::MapShapes(shape, TopAbs_EDGE, edges);
        for (const TopoDS_Shape& item : edges) {
            // without its place, so that the polygon goes back as it was stored
            const TopoDS_Edge edge = TopoDS::Edge(item.Located(TopLoc_Location()));
            TopLoc_Location location;
            const Handle(Poly_Polygon3D) polygon = BRep_Tool::Polygon3D(edge, location);
            if (!polygon.IsNull() && location.IsIdentity()) {
                polygons.emplace_back(edge, polygon);
            }
        }
    }

    TopoDS_Compound faces;
    std::vector<std::pair<TopoDS_Edge, Handle(Poly_Polygon3D)>> polygons;
};
}  // namespace

WriterGltf::WriterGltf(const Base::FileInfo& file)  // NOLINT
    : file {file}
{}

void WriterGltf::write(Handle(TDocStd_Document) hDoc) const  // NOLINT
{
    std::string utf8Name = file.filePath();
    std::string name8bit = Part::encodeFilename(utf8Name);

    TColStd_IndexedDataMapOfStringString aMetadata;
    RWGltf_CafWriter aWriter(name8bit.c_str(), file.hasExtension("glb"));
    aWriter.SetTransformationFormat(RWGltf_WriterTrsfFormat_Compact);
    // https://github.com/KhronosGroup/glTF/blob/master/specification/2.0/README.md#coordinate-system-and-units
    aWriter.ChangeCoordinateSystemConverter().SetInputLengthUnit(0.001);  // NOLINT
    aWriter.ChangeCoordinateSystemConverter().SetInputCoordinateSystem(RWMesh_CoordinateSystem_Zup);
#if OCC_VERSION_HEX >= 0x070700
    aWriter.SetParallel(true);
#endif
    const MissingMeshes meshes(hDoc);
    Standard_Boolean ret = aWriter.Perform(hDoc, aMetadata, Message_ProgressRange());
    if (!ret) {
        throw Base::FileException("Cannot save to file: ", file);
    }
}
