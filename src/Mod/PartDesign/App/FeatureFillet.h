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

#include <vector>

#include <gp_Trsf.hxx>

#include <App/PropertyLinks.h>
#include <App/PropertyStandard.h>
#include <App/PropertyUnits.h>
#include "FeatureDressUp.h"

namespace PartDesign
{

class PartDesignExport Fillet: public DressUp
{
    PROPERTY_HEADER_WITH_OVERRIDE(PartDesign::Fillet);

public:
    Fillet();

    App::PropertyQuantityConstraint Radius;
    App::PropertyBool UseAllEdges;
    /// Onshape's "Tangent propagation": off fillets only the picked edges (ops#655)
    App::PropertyBool TangentPropagation;
    /// ops#1088: Onshape's partial fillet (notes/partial-fillet-1088.md section 2); off, a full
    /// fillet and every Partial property ignored
    App::PropertyBool Partial;
    /// The end of the chain positions are measured from: a vertex of the base
    App::PropertyLinkSub PartialStart;
    App::PropertyEnumeration PartialFirstType;
    App::PropertyFloat PartialFirstFraction;
    App::PropertyDistance PartialFirstOffset;
    App::PropertyLinkSub PartialFirstReference;
    App::PropertyBool PartialSecond;
    App::PropertyEnumeration PartialSecondType;
    App::PropertyFloat PartialSecondFraction;
    App::PropertyDistance PartialSecondOffset;
    App::PropertyLinkSub PartialSecondReference;
    App::PropertyBool PartialOpposite;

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
    void onChanged(const App::Property* prop) override;

private:
    /// ops#1088: the partial fillet, by the exact construction only
    App::DocumentObjectExecReturn* buildPartial(
        Part::TopoShape& baseShape,
        const std::vector<Part::TopoShape>& edges,
        double radius,
        const gp_Trsf& toBase
    );
    /// Which Partial properties show, for Partial and the bounds' types
    void showPartial();
    void handleChangedPropertyType(
        Base::XMLReader& reader,
        const char* TypeName,
        App::Property* prop
    ) override;
};

}  // namespace PartDesign
