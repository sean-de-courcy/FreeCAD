// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <array>
#include <optional>
#include <utility>

#include <Base/Persistence.h>
#include <Base/Quantity.h>
#include <Base/Bitmask.h>
#include <Base/Vector3D.h>

#include <boost/uuid/uuid.hpp>
#include <boost/uuid/uuid_generators.hpp>

#include "GeoEnum.h"


// Flipping this to 0 removes old legazy members First, FirstPos, Second...
// Will be used when everything has been migrated to new api.
#define SKETCHER_CONSTRAINT_USE_LEGACY_ELEMENTS 1


namespace Sketcher
{
/*!
 Important note: New constraint types must be always added at the end but before
 'NumConstraintTypes'. This is mandatory in order to keep the handling of constraint types upward
 compatible which means that this program version ignores later introduced constraint types when
 reading them from a project file. They also must be added to the 'type2str' array in this file.
 */
enum ConstraintType : int
{
    None = 0,
    Coincident = 1,
    Horizontal = 2,
    Vertical = 3,
    Parallel = 4,
    Tangent = 5,
    Distance = 6,
    DistanceX = 7,
    DistanceY = 8,
    Angle = 9,
    Perpendicular = 10,
    Radius = 11,
    Equal = 12,
    PointOnObject = 13,
    Symmetric = 14,
    InternalAlignment = 15,
    SnellsLaw = 16,
    Block = 17,
    Diameter = 18,
    Weight = 19,
    Group = 20,
    Text = 21,
    // FreeCAD-CH (ops#656): a point (First, FirstPos) at the middle of an arc of circle (Second):
    // on its circle at the mean of its end angles
    Midpoint = 22,
    // FreeCAD-CH (Onshape's Pierce): a point (First, FirstPos) where a model edge crosses the
    // sketch plane: Second is a point of the edge's implicit Intersection external (SecondPos
    // start), and the solver keeps the two coincident (SketchObject::addPierce)
    Pierce = 23,
    // FreeCAD-CH (Onshape's sketch patterns): one circular or linear pattern. Its elements are the
    // seeds, then the pattern-owned pivot point or direction lines, then the instance table (a
    // copy's GeoId per slot, GeoUndef for an empty slot); its kind and counts are in MetaData and
    // a circular pattern's total angle is its Value (SketchPattern.h)
    Pattern = 24,
    NumConstraintTypes  // must be the last item!
};

enum InternalAlignmentType
{
    Undef = 0,
    EllipseMajorDiameter = 1,
    EllipseMinorDiameter = 2,
    EllipseFocus1 = 3,
    EllipseFocus2 = 4,
    HyperbolaMajor = 5,
    HyperbolaMinor = 6,
    HyperbolaFocus = 7,
    ParabolaFocus = 8,
    BSplineControlPoint = 9,
    BSplineKnotPoint = 10,
    ParabolaFocalAxis = 11,
    NumInternalAlignmentType  // must be the last item!
};
enum class ConstraintOrientations
{
    None = 0,
    CounterClockwise = 1,
    Clockwise = 2,
    Internal = 4,
    External = 8,
    /// FreeCAD-CH (ops#1523): on a driving Angle of one or two lines, the direction is the value plus
    /// half a turn: an edit took the ends of (one of) the lines past each other. Clear of upstream's bits
    HalfTurn = 1 << 16
};
using ConstraintOrientation = Base::Flags<ConstraintOrientations>;

/// FreeCAD-CH (ops#1486, ops#1455): the mark of a constraint whose line a recompute turned to a side that
/// is the user's to check. It stays until it is accepted, the line or the constraint is edited, or the
/// lines are back. Saved as the constraint's `Turned` attribute, only where set
struct TurnedMark
{
    bool isSet {false};
    /// How the lines ran before the turn: the directions of the constraint's First and Second; of a
    /// Distance or a Tangent (ops#1455) that of the external line its side is read against, and its side
    struct Before
    {
        Base::Vector3d first;
        Base::Vector3d second;
        ConstraintOrientation side {ConstraintOrientations::None};
    };
    /// Not saved: known only while the file is open
    std::optional<Before> from;
    /// (ops#1574) The line's source turned over and the side stayed. Saved, as a `Turned` of 2; no `from`:
    /// the mark goes when the source turns over again
    bool left {false};
};

class SketcherExport Constraint: public Base::Persistence
{
    TYPESYSTEM_HEADER_WITH_OVERRIDE();

public:
    Constraint();
    // PVS V690: It is perfectly fine to use copy operator only internally

    // Constraints objects explicitly not copiable with standard methods
    // Copy constructor is private for internal use only
    Constraint& operator=(const Constraint& a) = delete;

    // Constraints objects explicitly not movable
    Constraint(Constraint&&) = delete;
    Constraint& operator=(Constraint&&) = delete;

    ~Constraint() override = default;

    // does copy the tag, it will be treated as a rename by the expression engine.
    Constraint* clone() const;
    // does not copy the tag, but generates a new one
    Constraint* copy() const;

    // from base class
    unsigned int getMemSize() const override;
    void Save(Base::Writer& /*writer*/) const override;
    void Restore(Base::XMLReader& /*reader*/) override;

    PyObject* getPyObject() override;

    Base::Quantity getPresentationValue() const;
    inline void setValue(double newValue)
    {
        Value = newValue;
    }
    inline double getValue() const
    {
        return Value;
    }

    inline bool isDimensional() const
    {
        return Type == Distance || Type == DistanceX || Type == DistanceY || Type == Radius
            || Type == Diameter || Type == Angle || Type == SnellsLaw || Type == Weight;
    }

    /// utility function to swap the index in elements of the provided constraint from the
    /// fromGeoId GeoId to toGeoId
    void substituteIndex(int fromGeoId, int toGeoId);

    /// utility function to swap the index and position in elements of the provided
    /// constraint from {fromGeoId, fromPosId} to {toGeoId, toPosId}.
    void substituteIndexAndPos(int fromGeoId, PointPos fromPosId, int toGeoId, PointPos toPosId);

    /// utility function to check if `geoId` is one of the geometries
    bool involvesGeoId(int geoId) const;

    /// utility function to check if (`geoId`, `posId`) is one of the points/curves
    bool involvesGeoIdAndPosId(int geoId, PointPos posId) const;

    std::string toString() const;

    std::string elementsToString() const;

    std::string typeToString() const
    {
        return typeToString(Type);
    }
    static std::string typeToString(ConstraintType type);

    std::string internalAlignmentTypeToString() const
    {
        return internalAlignmentTypeToString(AlignmentType);
    }
    static std::string internalAlignmentTypeToString(InternalAlignmentType alignment);

    friend class PropertyConstraintList;

private:
    Constraint(const Constraint&) = default;  // only for internal use

private:
    double Value {0.0};

    // clang-format off
    constexpr static std::array<const char*, ConstraintType::NumConstraintTypes> type2str {
        {"None",
         "Coincident",
         "Horizontal",
         "Vertical",
         "Parallel",
         "Tangent",
         "Distance",
         "DistanceX",
         "DistanceY",
         "Angle",
         "Perpendicular",
         "Radius",
         "Equal",
         "PointOnObject",
         "Symmetric",
         "InternalAlignment",
         "SnellsLaw",
         "Block",
         "Diameter",
         "Weight",
         "Group",
         "Text",
         "Midpoint",
         "Pierce",
         "Pattern"}};
    // clang-format on

    constexpr static std::array<const char*, InternalAlignmentType::NumInternalAlignmentType>
        internalAlignmentType2str {
            {"Undef",
             "EllipseMajorDiameter",
             "EllipseMinorDiameter",
             "EllipseFocus1",
             "EllipseFocus2",
             "HyperbolaMajor",
             "HyperbolaMinor",
             "HyperbolaFocus",
             "ParabolaFocus",
             "BSplineControlPoint",
             "BSplineKnotPoint",
             "ParabolaFocalAxis"}
    };

public:
    ConstraintType Type {None};
    InternalAlignmentType AlignmentType {Undef};
    ConstraintOrientation Orientation {ConstraintOrientations::None};
    /// FreeCAD-CH (ops#1523): whether an Angle's direction is its value plus half a turn
    inline bool isHalfTurn() const;
    /// FreeCAD-CH (ops#1486): clone() keeps it, copy() does not: a copy has not turned
    TurnedMark turned;

    std::string Name;
    std::string MetaData;
    float LabelDistance {10.F};
    float LabelPosition {0.F};
    bool isDriving {true};
    // Note: for InternalAlignment Type this index indexes equal internal geometry elements (e.g.
    // index of pole in a bspline). It is not a GeoId!!
    int InternalAlignmentIndex {-1};
    bool isInVirtualSpace {false};
    bool isVisible {true};

    bool isActive {true};

    GeoElementId getElement(size_t index) const;
    void setElement(size_t index, GeoElementId element);
    void addElement(GeoElementId element);
    bool hasElement(size_t index) const;
    size_t getElementsSize() const;
    bool isElementsEmpty() const;
    void truncateElements(size_t newSize);
    int getGeoId(size_t index) const;
    PointPos getPosId(size_t index) const;
    int getPosIdAsInt(size_t index) const;
    void setGeoId(size_t index, int geoId);
    void setPosId(size_t index, PointPos pos);
    void setPosId(size_t index, int pos);
    void swapElements(size_t index1, size_t index2);
    bool ensureElementExists(size_t index);
    size_t getElementIndexForGeoId(int geoId) const;

    std::string getText() const;
    void setText(const std::string& text);
    std::string getFont() const;
    void setFont(const std::string& font);
    bool getIsTextHeight() const;
    void setIsTextHeight(bool val);

#ifdef SKETCHER_CONSTRAINT_USE_LEGACY_ELEMENTS
    // Deprecated, use getElement/setElement instead
    int First {GeoEnum::GeoUndef};
    int Second {GeoEnum::GeoUndef};
    int Third {GeoEnum::GeoUndef};
    PointPos FirstPos {PointPos::none};
    PointPos SecondPos {PointPos::none};
    PointPos ThirdPos {PointPos::none};
#endif

private:
    // New way to access point ids and positions.
    // While the old way is still supported, it is recommended to use the getters and setters instead.
    std::vector<GeoElementId> elements {GeoElementId(), GeoElementId(), GeoElementId()};

protected:
    boost::uuids::uuid tag;
};

}  // namespace Sketcher

ENABLE_BITMASK_OPERATORS(Sketcher::ConstraintOrientations);

// after the operators: Clang instantiates testFlag(), which uses them, where it is called
inline bool Sketcher::Constraint::isHalfTurn() const
{
    return Type == Angle && isDriving && Orientation.testFlag(ConstraintOrientations::HalfTurn);
}
