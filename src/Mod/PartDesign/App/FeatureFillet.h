// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Werner Mayer <wmayer[at]users.sourceforge.net>     *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/


#pragma once

#include <App/PropertyStandard.h>
#include <App/PropertyUnits.h>
#include <Mod/Part/App/FilletFallback.h>
#include "FeatureDressUp.h"

namespace Part::BlendSeamJoin
{
class Scope;
}

namespace PartDesign
{

class PartDesignExport Fillet: public DressUp, public Part::FilletFallback::MitreMapOwner
{
    PROPERTY_HEADER_WITH_OVERRIDE(PartDesign::Fillet);

public:
    Fillet();

    App::PropertyQuantityConstraint Radius;
    App::PropertyBool UseAllEdges;
    /// Onshape's "Tangent propagation": off fillets only the picked edges (ops#655)
    App::PropertyBool TangentPropagation;

    /** @name methods override feature */
    //@{
    /// recalculate the feature
    App::DocumentObjectExecReturn* execute() override;
    short mustExecute() const override;
    /// returns the type name of the view provider
    const char* getViewProviderName() const override
    {
        return "PartDesignGui::ViewProviderFillet";
    }
    //@}

protected:
    void Restore(Base::XMLReader& reader) override;
    /// The dress-up itself; execute() adds the partial failure over several parts (ops#701)
    App::DocumentObjectExecReturn* build();
    /** build()'s geometry, from OCCT's or the construction's fillet to the shape before the
     * refine (ops#1385 rule G-c, the fillet witness's build too): on \a baseShape (at identity),
     * \a edges as picked (before the run-outs take their chains) and \a radius, with
     * \a refiner's Refine (null: this one's), the blend seam join \a joined (null: none) and the
     * live \a recorder. Sets \a shape and \a mitred (what the vertex mitres replaced, null when
     * another build's shape stands). Returns the feature's error, or null; throws as build().
     */
    App::DocumentObjectExecReturn* buildShape(
        const Part::TopoShape& baseShape,
        std::vector<Part::TopoShape> edges,
        double radius,
        const Fillet* refiner,
        const Part::BlendSeamJoin::Scope* joined,
        const Part::FilletFallback::Recorder& recorder,
        Part::TopoShape& shape,
        std::shared_ptr<const Data::MakerReplacements>& mitred
    );
    /** The fillet witness's build (ops#1385 P2b, rule G-c, `notes\mitre-witness-1385.md`): the
     * shape build() would set, from \a baseShape, \a edges and \a radius, with the vertex
     * mitres off, inside this fillet's own Shape write. Touches no property, the mitre record or
     * rawShape; this thread's fillet state is put back when it returns (S4). Null where it fails;
     * throws as build() (the hook catches it).
     */
    Part::TopoShape buildWitness(
        const Part::TopoShape& baseShape,
        const std::vector<Part::TopoShape>& edges,
        double radius
    );
    void handleChangedPropertyType(
        Base::XMLReader& reader,
        const char* TypeName,
        App::Property* prop
    ) override;
};

}  // namespace PartDesign
