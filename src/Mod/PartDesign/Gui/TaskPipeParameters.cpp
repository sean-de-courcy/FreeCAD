// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2015 Stefan Tröger <stefantroeger@gmx.net>              *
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


#include <QAction>
#include <QMessageBox>
#include <QMetaObject>


#include <algorithm>
#include <cstring>
#include <functional>
#include <map>
#include <memory>
#include <set>

#include <Standard_Failure.hxx>
#include <fmt/format.h>

#include <QPointer>
#include <QSignalBlocker>
#include <QTimer>

#include <boost/algorithm/string/predicate.hpp>

#include <App/Application.h>
#include <App/DocumentObject.h>
#include <App/ElementNamingUtils.h>
#include <App/Origin.h>
#include <Base/Console.h>
#include <Base/Quantity.h>
#include <Base/Unit.h>
#include <Base/Tools.h>
#include <Gui/CommandT.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Tools.h>
#include <Gui/ViewProvider.h>
#include <Gui/QuantitySpinBox.h>
#include <Gui/Widgets.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeaturePipe.h>
#include <Mod/PartDesign/App/ShapeBinder.h>

#include "ui_TaskPipeParameters.h"
#include "ui_TaskPipeOrientation.h"
#include "ui_TaskPipeScaling.h"
#include <ui_DlgReference.h>

#include "TaskPipeParameters.h"
#include "TaskFeaturePick.h"
#include "TaskReferences.h"
#include "TaskSketchBasedParameters.h"
#include "Utils.h"


Q_DECLARE_METATYPE(App::PropertyLinkSubList::SubSet)

using namespace PartDesignGui;
using namespace Gui;

/* TRANSLATOR PartDesignGui::TaskPipeParameters */

namespace
{
bool isSubtractivePipe(ViewProviderPipe* view)
{
    auto* pipe = view->getObject<PartDesign::Pipe>();
    return pipe->getAddSubType() == PartDesign::FeatureAddSub::Type::Subtractive;
}

std::string pipeTaskIconName(ViewProviderPipe* view)
{
    return isSubtractivePipe(view) ? "PartDesign_SubtractivePipe" : "PartDesign_AdditivePipe";
}

QString pipeTaskTitle(ViewProviderPipe* view)
{
    return isSubtractivePipe(view) ? TaskPipeParameters::tr("Sweep (remove) Parameters")
                                   : TaskPipeParameters::tr("Sweep Parameters");
}

QString pipeOrientationTitle(ViewProviderPipe* view)
{
    return isSubtractivePipe(view) ? TaskPipeOrientation::tr("Sweep (remove) Profile Orientation")
                                   : TaskPipeOrientation::tr("Sweep Profile Orientation");
}

QString pipeScalingTitle(ViewProviderPipe* view)
{
    return isSubtractivePipe(view) ? TaskPipeScaling::tr("Sweep (remove) Profile Transformation")
                                   : TaskPipeScaling::tr("Sweep Profile Transformation");
}

// A sketch is taken whole, unless one of its points or regions is picked: the pipe takes the
// whole sketch for any other element of it, and a picked region as it is (as the loft,
// Loft::getSectionShape)
std::string sectionElement(App::DocumentObject* obj, const char* sub)
{
    std::string element = Base::Tools::isNullOrEmpty(sub) ? std::string() : std::string(sub);
    if (obj && obj->isDerivedFrom<Part::Part2DObject>()
        && !ReferenceField::keepsSketchElement(element)) {
        element.clear();
    }
    return element;
}

// An element's name, old style, in whichever form it is stored (`;g3;SKT.Edge3`, `Edge3`)
std::string bareElement(const std::string& sub)
{
    const char* element = Data::findElementName(sub.c_str());
    return Data::oldElementName(element ? element : sub.c_str());
}

// Whether \a obj with \a element (empty: whole) is what \a linked and its \a used elements
// already give the pipe: the object whole on both sides, or the same element. Other uses of one
// object stay allowed, as in stock: a face of a solid as the profile and that solid's edges as
// the path (PR 166 review, Medium 2)
bool usedAlike(App::DocumentObject* obj,
               const std::string& element,
               App::DocumentObject* linked,
               const std::vector<std::string>& used)
{
    if (!obj || obj != linked) {
        return false;
    }
    std::vector<std::string> elements;
    for (const std::string& sub : used) {
        if (!sub.empty()) {
            elements.push_back(bareElement(sub));
        }
    }
    if (element.empty()) {
        return elements.empty();
    }
    return std::ranges::find(elements, bareElement(element)) != elements.end();
}

// The profile or a section as the pipe takes it: a sketch whole unless a point
std::vector<std::string> sectionElements(App::DocumentObject* obj,
                                         const std::vector<std::string>& subs)
{
    std::vector<std::string> elements;
    for (const std::string& sub : subs) {
        elements.push_back(sectionElement(obj, sub.c_str()));
    }
    return elements;
}

bool usedAsProfile(PartDesign::Pipe* pipe, App::DocumentObject* obj, const std::string& element)
{
    if (!pipe) {
        return false;
    }
    App::DocumentObject* profile = pipe->Profile.getValue();
    return usedAlike(obj, element, profile, sectionElements(profile, pipe->Profile.getSubValues()));
}

bool usedAsSection(PartDesign::Pipe* pipe, App::DocumentObject* obj, const std::string& element)
{
    if (!pipe) {
        return false;
    }
    for (const auto& [section, subs] : pipe->Sections.getSubListValues()) {
        if (usedAlike(obj, element, section, sectionElements(section, subs))) {
            return true;
        }
    }
    return false;
}

bool usedAsPath(PartDesign::Pipe* pipe, App::DocumentObject* obj, const std::string& element)
{
    if (!pipe) {
        return false;
    }
    if (usedAlike(obj, element, pipe->Spine.getValue(), pipe->Spine.getSubValues())) {
        return true;
    }
    for (const auto& [more, subs] : pipe->SpineMore.getSubListValues()) {
        if (usedAlike(obj, element, more, subs)) {
            return true;
        }
    }
    // The auxiliary path counts in Mode Auxiliary only: in another mode it is a leftover the pipe
    // doesn't use
    return std::strcmp(pipe->Mode.getValueAsString(), "Auxiliary") == 0
        && usedAlike(obj,
                     element,
                     pipe->AuxiliarySpine.getValue(),
                     pipe->AuxiliarySpine.getSubValues());
}

// The pipe takes a whole object as its profile or a section only when it is a sketch
// (Pipe::execute; PR 166 review, Medium 1): a wire or a datum point whole would break it
bool takesWhole(App::DocumentObject* obj, const char* sub, std::string& why)
{
    if (Base::Tools::isNullOrEmpty(sub) && !obj->isDerivedFrom<Part::Part2DObject>()) {
        why = QT_TR_NOOP("A pipe takes a whole object only when it is a sketch: pick a point or a "
                         "face of it.");
        return false;
    }
    return true;
}

// A path: edges, or a whole object of edges or wires (a sketch, a wire), whose edges the pipe
// joins into one wire (Pipe::buildPipePath); not what the pipe's profile or a section already
// uses
bool acceptPath(const App::DocumentObjectT& pipeT,
                App::DocumentObject* obj,
                const char* sub,
                std::string& why)
{
    if (!obj || !obj->isDerivedFrom<Part::Feature>()) {
        why = QT_TR_NOOP("Pick an edge, or a sketch or a wire whole.");
        return false;
    }
    auto pipe = freecad_cast<PartDesign::Pipe*>(pipeT.getObject());
    const std::string element = Base::Tools::isNullOrEmpty(sub) ? std::string() : std::string(sub);
    if (usedAsProfile(pipe, obj, element)) {
        why = QT_TR_NOOP("This is the pipe's profile: it can't be its path too.");
        return false;
    }
    if (usedAsSection(pipe, obj, element)) {
        why = QT_TR_NOOP("This is a section of the pipe: it can't be its path too.");
        return false;
    }
    if (!Base::Tools::isNullOrEmpty(sub)) {
        if (ReferenceActions::subElementType(sub) != "Edge") {
            why = QT_TR_NOOP("A path is made of edges: pick an edge.");
            return false;
        }
        return true;
    }
    try {
        Part::TopoShape shape = Part::Feature::getTopoShape(
            obj,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
        if (!shape.isNull() && shape.hasSubShape(TopAbs_EDGE) && !shape.hasSubShape(TopAbs_FACE)) {
            return true;
        }
    }
    catch (const Base::Exception&) {
    }
    why = QT_TR_NOOP("A whole object is a path only when it is edges or wires: pick its edges.");
    return false;
}

// The path and the auxiliary path: Profile fields of edges (ops#150 W8)
ReferenceField::Options pathOptions(const App::DocumentObjectT& pipeT)
{
    ReferenceField::Options options;
    options.kind = ReferenceField::Kind::Profile;
    options.use = ReferenceField::ProfileUse::Path;
    options.noDependents = true;
    options.kinds = TaskPipeParameters::tr("Edges, or a sketch or a wire whole");
    options.accept = [pipeT](App::DocumentObject* obj, const char* sub, std::string& why) {
        return acceptPath(pipeT, obj, sub, why);
    };
    return options;
}
}  // namespace


//**************************************************************************
//**************************************************************************
// Task Parameter
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskPipeParameters::TaskPipeParameters(ViewProviderPipe* PipeView, bool /*newObj*/, QWidget* parent)
    : TaskSketchBasedParameters(PipeView, parent, pipeTaskIconName(PipeView), pipeTaskTitle(PipeView))
    , ui(new Ui_TaskPipeParameters)
{
    // we need a separate container widget to add all controls to
    proxy = new QWidget(this);
    ui->setupUi(proxy);

    QMetaObject::connectSlotsByName(this);

    connect(
        ui->comboBoxTransition,
        qOverload<int>(&QComboBox::currentIndexChanged),
        this,
        &TaskPipeParameters::onTransitionChanged
    );
    connect(
        ui->comboBoxProfileControl,
        qOverload<int>(&QComboBox::currentIndexChanged),
        this,
        &TaskPipeParameters::onProfileControlChanged
    );
    connect(
        ui->checkBoxExtendToFullPath,
        &QCheckBox::toggled,
        this,
        &TaskPipeParameters::onExtendToFullPathChanged
    );
    connect(
        ui->checkBoxOppositeDirection,
        &QCheckBox::toggled,
        this,
        &TaskPipeParameters::onOppositeDirectionChanged
    );
    connect(ui->checkBoxTwist, &QCheckBox::toggled, this, &TaskPipeParameters::onTwistChanged);
    connect(
        ui->comboBoxTwistType,
        qOverload<int>(&QComboBox::currentIndexChanged),
        this,
        &TaskPipeParameters::onTwistTypeChanged
    );
    connect(
        ui->doubleSpinBoxTurns,
        qOverload<double>(&QDoubleSpinBox::valueChanged),
        this,
        &TaskPipeParameters::onTurnsChanged
    );
    // The quantity boxes give the value in the property's own unit, whatever the unit schema
    connect(
        ui->quantitySpinBoxTwistAngle,
        qOverload<const Base::Quantity&>(&Gui::QuantitySpinBox::valueChanged),
        this,
        [this](const Base::Quantity& value) { onTwistAngleChanged(value.getValue()); }
    );
    connect(
        ui->quantitySpinBoxTwistPitch,
        qOverload<const Base::Quantity&>(&Gui::QuantitySpinBox::valueChanged),
        this,
        [this](const Base::Quantity& value) { onTwistPitchChanged(value.getValue()); }
    );
    connect(
        ui->checkBoxTwistCCW,
        &QCheckBox::toggled,
        this,
        &TaskPipeParameters::onTwistCCWChanged
    );
    connect(ui->checkBoxScale, &QCheckBox::toggled, this, &TaskPipeParameters::onScaleChanged);
    connect(
        ui->doubleSpinBoxScaleFactor,
        qOverload<double>(&QDoubleSpinBox::valueChanged),
        this,
        &TaskPipeParameters::onScaleFactorChanged
    );
    connect(
        ui->comboBoxBodyType,
        qOverload<int>(&QComboBox::currentIndexChanged),
        this,
        &TaskPipeParameters::onBodyTypeChanged
    );
    connect(
        ui->quantitySpinBoxThickness,
        qOverload<const Base::Quantity&>(&Gui::QuantitySpinBox::valueChanged),
        this,
        [this](const Base::Quantity& value) { onThicknessChanged(value.getValue()); }
    );
    connect(
        ui->quantitySpinBoxThickness2,
        qOverload<const Base::Quantity&>(&Gui::QuantitySpinBox::valueChanged),
        this,
        [this](const Base::Quantity& value) { onThickness2Changed(value.getValue()); }
    );
    connect(
        ui->checkBoxMidplane,
        &QCheckBox::toggled,
        this,
        &TaskPipeParameters::onMidplaneChanged
    );
    connect(ui->checkBoxFlipWall, &QCheckBox::toggled, this, &TaskPipeParameters::onFlipWallChanged);
    connect(
        ui->checkBoxTrimEnds,
        &QCheckBox::toggled,
        this,
        &TaskPipeParameters::onTrimEndsChanged
    );

    this->groupLayout()->addWidget(proxy);

    PartDesign::Pipe* pipe = PipeView->getObject<PartDesign::Pipe>();

    // make sure the user sees all important things; what is shown goes back as it was when the
    // dialog closes, on OK and Cancel (ops#162 B13)
    shown.show(pipe->Spine.getValue());
    shown.show(pipe->Profile.getValue());
    shown.show(pipe->AuxiliarySpine.getValue());
    if (!pipe->Spine.getSubValues().empty()) {
        PipeView->makeTemporaryVisible(true);
    }

    {
        // FreeCAD-CH (ops#180): show, don't write: the combo's signal would write Transition and
        // recompute a pipe with corners (Right, Round) at every open
        QSignalBlocker blockTransition(ui->comboBoxTransition);
        ui->comboBoxTransition->setCurrentIndex(pipe->Transition.getValue());
    }
    showProfileControl();
    createFields();

    this->blockSelection(false);
}

void TaskPipeParameters::createFields()
{
    App::DocumentObjectT pipeT(getObject());

    // The profile: one sketch, sketch point or face (ops#150 W8, as the loft's)
    ReferenceField::Options profile;
    profile.kind = ReferenceField::Kind::SingleElement;
    profile.acceptOnly = true;
    profile.noDependents = true;
    profile.removable = false;
    profile.label = tr("Profile");
    profile.kinds = tr("A sketch, a sketch point or a face");
    profile.accept = [pipeT](App::DocumentObject* obj, const char* sub, std::string& why) {
        if (!obj || !obj->isDerivedFrom<Part::Feature>()) {
            why = QT_TR_NOOP("Pick a sketch, a sketch point or a face.");
            return false;
        }
        if (!takesWhole(obj, sub, why)) {
            return false;
        }
        auto pipe = freecad_cast<PartDesign::Pipe*>(pipeT.getObject());
        const std::string element = sectionElement(obj, sub);
        if (usedAsPath(pipe, obj, element)) {
            why = QT_TR_NOOP("This is the pipe's path: it can't be its profile too.");
            return false;
        }
        if (usedAsSection(pipe, obj, element)) {
            why = QT_TR_NOOP("This is a section of the pipe: the profile can't be one too.");
            return false;
        }
        return true;
    };
    profile.resolve = [](const Gui::SelectionChanges& msg,
                         App::DocumentObject*& obj,
                         std::vector<std::string>& subs) {
        subs.clear();
        if (std::string element = sectionElement(obj, msg.pSubName); !element.empty()) {
            subs.push_back(element);
        }
        return obj != nullptr;
    };
    auto profileSelf = std::make_shared<QPointer<ReferenceField>>();
    auto writeProfile = [this, profileSelf](App::DocumentObject* obj,
                                            const std::vector<std::string>& subs) {
        if (*profileSelf) {
            (*profileSelf)->assign(obj, subs);
        }
        shown.show(obj);
        recomputeFeature();
        TaskResultParameters::profileTaken(getObject());  // ops#640, round 3: where it opens
    };
    profileField = new ReferenceField(getObject(), "Profile", profile, writeProfile, proxy);
    *profileSelf = profileField;
    profileField->takePlaceOf(ui->profileFieldPlaceholder);

    // The path: its edges, or a sketch or wire whole; a pick of another object starts the path
    // on it, a pick in the tree takes it whole (ops#162 B9, B10)
    ReferenceField::Options spine = pathOptions(pipeT);
    spine.label = tr("Sweep path");  // FreeCAD-CH (ops#796): Onshape's words
    auto spineSelf = std::make_shared<QPointer<ReferenceField>>();
    auto writeSpine = [this, spineSelf](App::DocumentObject* obj,
                                        const std::vector<std::string>& subs) {
        if (*spineSelf) {
            (*spineSelf)->assign(obj, subs);
        }
        shown.show(obj);
        recomputeFeature();
        TaskResultParameters::profileTaken(getObject());  // ops#640, round 3: where it opens
    };
    spineField = new ReferenceField(getObject(), "Spine", spine, writeSpine, proxy);
    *spineSelf = spineField;
    spineField->takePlaceOf(ui->spineFieldPlaceholder);

    // More path edges from other objects (SpineMore): joined with the path's in any order, as
    // Onshape picks path edges one by one
    ReferenceField::Options more = pathOptions(pipeT);
    more.kind = ReferenceField::Kind::Sections;
    more.label = tr("More path edges");
    more.required = false;  // optional: a new or multisection pipe arms its own field first
    auto moreSelf = std::make_shared<QPointer<ReferenceField>>();
    auto writeMore = [this, moreSelf](const std::vector<App::PropertyLinkSubList::SubSet>& list) {
        if (*moreSelf) {
            (*moreSelf)->assign(list);
        }
        for (const auto& entry : list) {
            shown.show(entry.first);
        }
        recomputeFeature();
    };
    spineMoreField = new ReferenceField(
        getObject(),
        "SpineMore",
        more,
        ReferenceField::SectionsWriter(writeMore),
        proxy
    );
    *moreSelf = spineMoreField;
    spineMoreField->takePlaceOf(ui->spineMoreFieldPlaceholder);

    // The faces for ProfileControl "Lock faces": several faces of the solid before the pipe
    // (Onshape's "Lock faces"); optional, shown with its control only
    ReferenceField::Options facesOptions;
    facesOptions.kind = ReferenceField::Kind::Elements;
    facesOptions.flags = AllowSelection::FACE;
    facesOptions.target = [this]() -> App::DocumentObject* {
        auto pipe = getObject<PartDesign::Pipe>();
        return pipe ? pipe->getBaseObject(/* silent = */ true) : nullptr;
    };
    facesOptions.label = tr("Faces to lock to");
    facesOptions.kinds = tr("Faces");
    facesOptions.required = false;
    auto writeFaces = [this](App::DocumentObject* obj, const std::vector<std::string>& subs) {
        if (lockFacesField) {
            lockFacesField->assign(obj, subs);
        }
        recomputeFeature();
    };
    lockFacesField = new ReferenceField(getObject(), "LockFaces", facesOptions, writeFaces, proxy);
    lockFacesField->takePlaceOf(ui->lockFacesFieldPlaceholder);

    // The direction for "Lock direction": one plane, planar face or straight edge
    ReferenceField::Options directionOptions;
    directionOptions.kind = ReferenceField::Kind::SingleElement;
    directionOptions.flags = AllowSelection::EDGE | AllowSelection::FACE | AllowSelection::PLANAR;
    directionOptions.label = tr("Direction to lock to");
    directionOptions.kinds = tr("A plane, a planar face or a straight edge");
    directionOptions.required = false;
    auto writeDirection = [this](App::DocumentObject* obj, const std::vector<std::string>& subs) {
        if (lockDirectionField) {
            lockDirectionField->assign(obj, subs);
        }
        recomputeFeature();
    };
    lockDirectionField = new ReferenceField(
        getObject(),
        "LockDirection",
        directionOptions,
        writeDirection,
        proxy
    );
    lockDirectionField->takePlaceOf(ui->lockDirectionFieldPlaceholder);

    // Hidden until their control is chosen
    updateSweepWidgets();
}

std::vector<ReferenceField*> TaskPipeParameters::referenceFields() const
{
    return {profileField, spineField, spineMoreField, lockFacesField, lockDirectionField};
}

void TaskPipeParameters::showProfileControl()
{
    auto pipe = getObject<PartDesign::Pipe>();
    if (!pipe) {
        return;
    }
    QSignalBlocker blockControl(ui->comboBoxProfileControl);
    QSignalBlocker blockExtend(ui->checkBoxExtendToFullPath);
    QSignalBlocker blockOpposite(ui->checkBoxOppositeDirection);
    ui->comboBoxProfileControl->setCurrentIndex(pipe->ProfileControl.getValue());
    ui->checkBoxExtendToFullPath->setChecked(pipe->ExtendToFullPath.getValue());
    ui->checkBoxOppositeDirection->setChecked(pipe->PathReversed.getValue());
    // Only a one-way sweep has a direction to flip (Onshape, SW1: no effect when extended)
    ui->checkBoxOppositeDirection->setEnabled(!pipe->ExtendToFullPath.getValue());

    // The Sweep's twist, scale and thin wall, as the pipe has them
    QSignalBlocker blockTwist(ui->checkBoxTwist);
    QSignalBlocker blockTwistType(ui->comboBoxTwistType);
    QSignalBlocker blockTurns(ui->doubleSpinBoxTurns);
    QSignalBlocker blockAngle(ui->quantitySpinBoxTwistAngle);
    QSignalBlocker blockPitch(ui->quantitySpinBoxTwistPitch);
    QSignalBlocker blockCCW(ui->checkBoxTwistCCW);
    QSignalBlocker blockScale(ui->checkBoxScale);
    QSignalBlocker blockFactor(ui->doubleSpinBoxScaleFactor);
    QSignalBlocker blockBody(ui->comboBoxBodyType);
    QSignalBlocker blockThickness(ui->quantitySpinBoxThickness);
    QSignalBlocker blockThickness2(ui->quantitySpinBoxThickness2);
    QSignalBlocker blockMidplane(ui->checkBoxMidplane);
    QSignalBlocker blockFlip(ui->checkBoxFlipWall);
    QSignalBlocker blockTrim(ui->checkBoxTrimEnds);
    ui->checkBoxTwist->setChecked(pipe->HasTwist.getValue());
    ui->comboBoxTwistType->setCurrentIndex(pipe->TwistType.getValue());
    ui->doubleSpinBoxTurns->setValue(pipe->Turns.getValue());
    ui->quantitySpinBoxTwistAngle->setValue(
        Base::Quantity(pipe->TwistAngle.getValue(), Base::Unit::Angle)
    );
    ui->quantitySpinBoxTwistPitch->setValue(
        Base::Quantity(pipe->TwistPitch.getValue(), Base::Unit::Length)
    );
    ui->checkBoxTwistCCW->setChecked(pipe->TwistCCW.getValue());
    ui->checkBoxScale->setChecked(pipe->HasScale.getValue());
    ui->doubleSpinBoxScaleFactor->setValue(pipe->ScaleFactor.getValue());
    ui->comboBoxBodyType->setCurrentIndex(pipe->BodyType.getValue());
    ui->quantitySpinBoxThickness->setValue(
        Base::Quantity(pipe->Thickness1.getValue(), Base::Unit::Length)
    );
    ui->quantitySpinBoxThickness2->setValue(
        Base::Quantity(pipe->Thickness2.getValue(), Base::Unit::Length)
    );
    ui->checkBoxMidplane->setChecked(pipe->Midplane.getValue());
    ui->checkBoxFlipWall->setChecked(pipe->FlipWall.getValue());
    ui->checkBoxTrimEnds->setChecked(pipe->TrimEnds.getValue());
    updateSweepWidgets();
}

void TaskPipeParameters::updateSweepWidgets()
{
    // Onshape shows the twist only for a profile that turns with the path or keeps its
    // orientation (None, Keep orientation)
    const int control = ui->comboBoxProfileControl->currentIndex();
    const bool twistShown = control == 0 || control == 1;
    const bool twisting = twistShown && ui->checkBoxTwist->isChecked();
    const int twistType = ui->comboBoxTwistType->currentIndex();  // Turns, Angle, Pitch
    ui->checkBoxTwist->setVisible(twistShown);
    for (QWidget* widget : {static_cast<QWidget*>(ui->labelTwistType),
                            static_cast<QWidget*>(ui->comboBoxTwistType),
                            static_cast<QWidget*>(ui->labelTwistValue),
                            static_cast<QWidget*>(ui->widgetTwistValue),
                            static_cast<QWidget*>(ui->checkBoxTwistCCW)}) {
        widget->setVisible(twisting);
    }
    ui->doubleSpinBoxTurns->setVisible(twistType == 0);
    ui->quantitySpinBoxTwistAngle->setVisible(twistType == 1);
    ui->quantitySpinBoxTwistPitch->setVisible(twistType == 2);
    ui->labelTwistValue->setText(
        twistType == 0 ? tr("Turns") : (twistType == 1 ? tr("Angle") : tr("Pitch"))
    );

    const bool scaling = ui->checkBoxScale->isChecked();
    ui->labelScaleFactor->setVisible(scaling);
    ui->doubleSpinBoxScaleFactor->setVisible(scaling);

    const bool thin = ui->comboBoxBodyType->currentIndex() == 1;
    const bool midplane = ui->checkBoxMidplane->isChecked();
    ui->labelThickness->setVisible(thin);
    ui->quantitySpinBoxThickness->setVisible(thin);
    ui->checkBoxMidplane->setVisible(thin);
    ui->checkBoxFlipWall->setVisible(thin);
    ui->labelThickness2->setVisible(thin && !midplane);
    ui->quantitySpinBoxThickness2->setVisible(thin && !midplane);
    ui->checkBoxTrimEnds->setVisible(thin);

    // Each lock field shows with its control; one that goes is disarmed, not left gating picks
    const std::pair<ReferenceField*, bool> locks[] = {{lockFacesField, control == 3},
                                                      {lockDirectionField, control == 4}};
    for (const auto& [field, shownNow] : locks) {
        if (field) {
            if (!shownNow) {
                field->setArmed(false);
            }
            field->setVisible(shownNow);
        }
    }
}

void TaskPipeParameters::writePipe(const std::function<void(PartDesign::Pipe*)>& write)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        write(pipe);
        recomputeFeature();
    }
}

void TaskPipeParameters::onTwistChanged(bool checked)
{
    writePipe([checked](PartDesign::Pipe* pipe) { pipe->HasTwist.setValue(checked); });
    updateSweepWidgets();
}

void TaskPipeParameters::onTwistTypeChanged(int idx)
{
    writePipe([idx](PartDesign::Pipe* pipe) { pipe->TwistType.setValue(idx); });
    updateSweepWidgets();
}

void TaskPipeParameters::onTurnsChanged(double turns)
{
    writePipe([turns](PartDesign::Pipe* pipe) { pipe->Turns.setValue(turns); });
}

void TaskPipeParameters::onTwistAngleChanged(double degrees)
{
    writePipe([degrees](PartDesign::Pipe* pipe) { pipe->TwistAngle.setValue(degrees); });
}

void TaskPipeParameters::onTwistPitchChanged(double length)
{
    writePipe([length](PartDesign::Pipe* pipe) { pipe->TwistPitch.setValue(length); });
}

void TaskPipeParameters::onTwistCCWChanged(bool checked)
{
    writePipe([checked](PartDesign::Pipe* pipe) { pipe->TwistCCW.setValue(checked); });
}

void TaskPipeParameters::onScaleChanged(bool checked)
{
    writePipe([checked](PartDesign::Pipe* pipe) { pipe->HasScale.setValue(checked); });
    updateSweepWidgets();
}

void TaskPipeParameters::onScaleFactorChanged(double factor)
{
    writePipe([factor](PartDesign::Pipe* pipe) { pipe->ScaleFactor.setValue(factor); });
}

void TaskPipeParameters::onBodyTypeChanged(int idx)
{
    writePipe([idx](PartDesign::Pipe* pipe) { pipe->BodyType.setValue(idx); });
    updateSweepWidgets();
}

void TaskPipeParameters::onThicknessChanged(double length)
{
    writePipe([length](PartDesign::Pipe* pipe) { pipe->Thickness1.setValue(length); });
}

void TaskPipeParameters::onThickness2Changed(double length)
{
    writePipe([length](PartDesign::Pipe* pipe) { pipe->Thickness2.setValue(length); });
}

void TaskPipeParameters::onMidplaneChanged(bool checked)
{
    writePipe([checked](PartDesign::Pipe* pipe) { pipe->Midplane.setValue(checked); });
    updateSweepWidgets();
}

void TaskPipeParameters::onFlipWallChanged(bool checked)
{
    writePipe([checked](PartDesign::Pipe* pipe) { pipe->FlipWall.setValue(checked); });
}

void TaskPipeParameters::onTrimEndsChanged(bool checked)
{
    writePipe([checked](PartDesign::Pipe* pipe) { pipe->TrimEnds.setValue(checked); });
}

void TaskPipeParameters::onProfileControlChanged(int idx)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        pipe->ProfileControl.setValue(idx);
        recomputeFeature();
    }
    updateSweepWidgets();
    if (profileControlSet) {
        profileControlSet();
    }
}

void TaskPipeParameters::onExtendToFullPathChanged(bool checked)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        pipe->ExtendToFullPath.setValue(checked);
        recomputeFeature();
    }
    ui->checkBoxOppositeDirection->setEnabled(!checked);
}

void TaskPipeParameters::onOppositeDirectionChanged(bool checked)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        pipe->PathReversed.setValue(checked);
        recomputeFeature();
    }
}

TaskPipeParameters::~TaskPipeParameters()
{
    try {
        if (auto pipe = getObject<PartDesign::Pipe>()) {
            // setting visibility to true is needed when preselecting profile and path prior to
            // invoking sweep
            Gui::cmdGuiObject(pipe, "Visibility = True");
        }
    }
    catch (const Standard_OutOfRange&) {
    }
    catch (const Base::Exception& e) {
        // getDocument() may raise an exception
        e.reportException();
    }
    catch (const Py::Exception&) {
        Base::PyException e;  // extract the Python error text
        e.reportException();
    }
}

void TaskPipeParameters::onSelectionChanged(const Gui::SelectionChanges& /*msg*/)
{
    // The fields take the picks
}

void TaskPipeParameters::onTransitionChanged(int idx)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        pipe->Transition.setValue(idx);
        recomputeFeature();
    }
}


void TaskPipeParameters::onReferenceSelectionTaken()
{
    // The dialog's group disarms the fields
}

void TaskPipeParameters::setVisibilityOfSpineAndProfile()
{
    // As when the pipe was opened; the sections are the Scaling panel's (ops#162 B13: they took the
    // profile's state)
    shown.restore();
}

namespace
{

// FreeCAD-CH (ops#170, ops#180): each spine on its own (both can be outside the body), neither
// when missing (makeCopy(nullptr) put a null into the body after the commit), one copy of an
// object used twice (the spine as the auxiliary spine too), and the original kept where makeCopy
// makes none (an App::Link). Throws when a copy fails or doesn't keep a reference (ops#234).
void copyOutsideObjects(
    PartDesign::Pipe* pipe,
    PartDesign::Body* body,
    const std::function<bool(App::DocumentObject*)>& outside,
    bool independent,
    std::vector<App::DocumentObject*>& copies
)
{
    App::DocumentObject* spine = pipe->Spine.getValue();
    App::DocumentObject* auxSpine = pipe->AuxiliarySpine.getValue();
    std::map<App::DocumentObject*, App::DocumentObject*> copyOf;
    auto copied = [&](App::DocumentObject* obj) {
        auto [it, added] = copyOf.try_emplace(obj, nullptr);
        if (added) {
            it->second = PartDesignGui::TaskFeaturePick::makeCopy(obj, "", independent, body);
            if (it->second) {
                copies.push_back(it->second);
                // ops#225: its own shape before a link maps names in it: the shape pasted from
                // the original names its elements after the original, and the pipe's references
                // were then found again by geometry, with a warning.
                // ops#234: a copy that fails (or that an ops#127 reorder continuation blocks)
                // ends OK, named, with its reason
                if (!it->second->recomputeFeature()) {
                    throw Base::RuntimeError(fmt::format(
                        "{}: a copy of '{}' doesn't recompute: {}",
                        pipe->Label.getValue(),
                        obj->Label.getValue(),
                        it->second->getStatusString()
                    ));
                }
            }
            else {
                // ops#225: say so, since the pipe still reaches outside its body
                Base::Console().warning(
                    "%s: '%s' can't be copied into the body; it stays a reference to "
                    "outside it\n",
                    pipe->Label.getValue(),
                    obj->Label.getValue()
                );
            }
        }
        return it->second ? it->second : obj;
    };
    // ops#234: every copy is made (and recomputed) before any of the three properties is written
    for (auto obj : {spine, auxSpine}) {
        if (outside(obj)) {
            copied(obj);
        }
    }
    std::vector<App::DocumentObject*> objs = pipe->Sections.getValues();
    for (auto obj : objs) {
        if (outside(obj)) {
            copied(obj);
        }
    }

    // ops#234 round: the references are written as index names, so each must name on the copy
    // the element it names on the original. A copy can have another shape (a primitive without
    // the BaseFeature it was fused with, a sketch edited and not recomputed), and the index would
    // then name another element, silently.
    auto checkKept = [&](const char* property,
                         App::DocumentObject* obj,
                         const std::vector<std::string>& subs) {
        for (const std::string& sub : subs) {
            if (!PartDesignGui::TaskFeaturePick::sameElement(obj, copied(obj), sub)) {
                throw Base::RuntimeError(fmt::format(
                    "{}: {} '{}' of '{}' would name another element on a copy, whose shape "
                    "differs (or the element can't be read). If '{}' isn't up to date, "
                    "recompute it and pick the reference again; otherwise make a "
                    "cross-reference instead.",
                    pipe->Label.getValue(),
                    property,
                    sub,
                    obj->Label.getValue(),
                    obj->Label.getValue()
                ));
            }
        }
    };

    // ops#234: a guess stays a guess on the copy, which has the same element under the same
    // index name: its record is carried over (the re-target record was about the original, so it
    // ends), else the copy's exact match hid the guess and its warning
    auto carried = [](std::vector<App::ElementRecords> records) {
        for (auto& record : records) {
            record.retarget = App::RetargetRecord();
        }
        return records;
    };

    // a property is written only when its object was copied: setValue with the original would
    // drop its shadows and guess record (ops#127)
    struct SpineWrite
    {
        App::PropertyLinkSub* prop;
        App::DocumentObject* obj;
        std::vector<std::string> subs;
    };
    std::vector<SpineWrite> spineWrites;
    for (auto [prop, obj] : {std::pair {&pipe->Spine, spine}, {&pipe->AuxiliarySpine, auxSpine}}) {
        if (outside(obj) && copied(obj) != obj) {
            spineWrites.push_back({prop, obj, prop->getSubValues(false)});
            checkKept(prop->getName(), obj, spineWrites.back().subs);
        }
    }

    // ops#225: the sections entry by entry, written only when one was copied; the others keep
    // their shadows, so their guess records stay (setSubListValues dropped them all)
    std::vector<std::string> subs = pipe->Sections.getSubValues();
    std::vector<App::PropertyLinkBase::ShadowSub> shadows = pipe->Sections.getShadowSubs();
    shadows.resize(subs.size());
    std::vector<App::ElementRecords> records = pipe->Sections.getElementRecords();
    records.resize(subs.size());
    bool changed = false;
    for (std::size_t i = 0; i < objs.size(); ++i) {
        if (outside(objs[i]) && copied(objs[i]) != objs[i]) {
            // the index name, as for the spines (ops#234)
            if (!shadows[i].oldName.empty()) {
                subs[i] = shadows[i].oldName;
            }
            checkKept("Sections", objs[i], {subs[i]});
            objs[i] = copied(objs[i]);
            shadows[i] = App::PropertyLinkBase::ShadowSub();
            records[i].retarget = App::RetargetRecord();
            changed = true;
        }
    }

    // every check passed: the writes. A spine keeps its guess records and the names a guess was
    // expanded from (a continued guess merges back through them; setValue clears them)
    for (auto& write : spineWrites) {
        auto spineRecords = carried(write.prop->getElementRecords());
        auto froms = write.prop->getExpandedFroms();
        write.prop->setValue(copied(write.obj), write.subs);
        write.prop->setElementRecords(std::move(spineRecords));
        write.prop->setExpandedFroms(std::move(froms));
    }
    if (changed) {
        pipe->Sections.setValues(std::move(objs), std::move(subs), std::move(shadows));
        // the copied entries' guesses (ops#234); the kept entries' records are unchanged
        pipe->Sections.setElementRecords(std::move(records));
    }
}

}  // namespace

bool TaskPipeParameters::accept()
{
    // see what to do with external references
    // check the prerequisites for the selected objects
    // the user has to decide which option we should take if external references are used
    auto pipe = getObject<PartDesign::Pipe>();
    auto pcActiveBody = PartDesignGui::getBodyFor(pipe, false);
    if (!pcActiveBody) {
        QMessageBox::warning(this, tr("Input Error"), tr("No active body"));
        return false;
    }
    // auto pcActivePart = PartDesignGui::getPartFor (pcActiveBody, false);
    std::vector<App::DocumentObject*> copies;

    bool extReference = false;
    App::DocumentObject* spine = pipe->Spine.getValue();
    App::DocumentObject* auxSpine = pipe->AuxiliarySpine.getValue();

    // Outside the body and its origin; a missing link isn't (ops#170). FreeCAD-CH (ops#634 D2):
    // nor is another Body of the same studio, linked directly as Onshape's Sweep takes any part's
    // path or profile; another App::Part still asks
    auto outside = [pcActiveBody, pipe](App::DocumentObject* obj) {
        return obj && !pcActiveBody->hasObject(obj) && !pcActiveBody->getOrigin()->hasObject(obj)
            && !Part::BodyBase::isInOneStudio(pipe, obj);
    };
    if (outside(spine) || outside(auxSpine)) {
        extReference = true;
    }
    else {
        for (App::DocumentObject* obj : pipe->Sections.getValues()) {
            if (outside(obj)) {
                extReference = true;
                break;
            }
        }
    }

    // FreeCAD-CH (ops#234 round): the choice is asked first, then the copy step runs
    bool copyOutside = false;
    bool independent = false;
    if (extReference) {
        QDialog dia(Gui::getMainWindow());
        Ui_DlgReference dlg;
        dlg.setupUi(&dia);
        dia.setModal(true);
        int result = dia.exec();
        if (result == QDialog::DialogCode::Rejected) {
            return false;
        }
        copyOutside = !dlg.radioXRef->isChecked();
        independent = dlg.radioIndependent->isChecked();
    }

    // FreeCAD-CH (ops#234 round 2, ops#243): a copy that fails, or a reference a copy can't
    // keep, stops the copy step before it writes anything, and a pipe that then fails to
    // recompute undoes it. Only the copy step is undone, inside the edit's still-open transaction:
    // its objects, created and removed in it, leave nothing, and the three properties get their
    // values from before it back. The edit stays open: the user can fix it and press OK again, or
    // Cancel, which restores the state from before the edit. Aborting the transaction undid the
    // whole edit under the open panel, and OK again then committed the old spine, outside undo.
    std::unique_ptr<App::Property> spineBefore;
    std::unique_ptr<App::Property> auxSpineBefore;
    std::unique_ptr<App::Property> sectionsBefore;
    std::vector<std::pair<App::Document*, std::set<App::DocumentObject*>>> objectsBefore;
    // true when a property was written back
    auto undoCopyStep = [&]() {
        bool restored = false;
        if (spineBefore) {
            // the links first, so none is left on a removed object; a property is written only
            // when the copy step changed it (its objects are replaced by copies)
            auto restore = [&](App::PropertyLinkSub& prop, const App::Property& before) {
                auto& old = static_cast<const App::PropertyLinkSub&>(before);
                if (prop.getValue() != old.getValue()) {
                    prop.Paste(before);
                    restored = true;
                }
            };
            restore(pipe->Spine, *spineBefore);
            restore(pipe->AuxiliarySpine, *auxSpineBefore);
            if (pipe->Sections.getValues()
                != static_cast<const App::PropertyLinkSubList&>(*sectionsBefore).getValues()) {
                pipe->Sections.Paste(*sectionsBefore);
                restored = true;
            }
        }
        // every object the copy step made, also one makeCopy didn't finish, each through its own
        // document: makeCopy makes them in the active one. By name: an object made and removed in
        // the same transaction is deleted at once, and removing one may remove another (PR 226
        // review L2, ops#253)
        for (auto& [doc, before] : objectsBefore) {
            std::vector<std::string> names;
            for (App::DocumentObject* obj : doc->getObjects()) {
                if (!before.count(obj)) {
                    names.emplace_back(obj->getNameInDocument());
                }
            }
            for (auto it = names.rbegin(); it != names.rend(); ++it) {
                if (doc->getObject(it->c_str())) {
                    doc->removeObject(it->c_str());
                }
            }
        }
        copies.clear();
        return restored;
    };
    auto stop = [&](const QString& what) {
        if (undoCopyStep()) {
            // the panel shows the pipe it would commit, and the features after it come out of
            // the failed recompute's errors (ops#253: they stayed in error until the next one)
            pipe->getDocument()->recompute();
        }
        // the panel stays open, so it shows the spines and the profile again: a recompute
        // failure comes after setVisibilityOfSpineAndProfile() put them back as they were before
        // the edit (PR 226 review L1, ops#253)
        shown.show(pipe->Spine.getValue());
        shown.show(pipe->Profile.getValue());
        shown.show(pipe->AuxiliarySpine.getValue());
        QMessageBox::warning(
            this,
            tr("Input Error"),
            what + QStringLiteral("\n\n")
                + (copyOutside ? tr("No copy was kept, and the edit is still open.")
                               : tr("The edit is still open."))
        );
        return false;
    };

    if (copyOutside) {
        spineBefore.reset(pipe->Spine.Copy());
        auxSpineBefore.reset(pipe->AuxiliarySpine.Copy());
        sectionsBefore.reset(pipe->Sections.Copy());
        for (App::Document* doc : {pipe->getDocument(), App::GetApplication().getActiveDocument()}) {
            if (doc && (objectsBefore.empty() || objectsBefore.front().first != doc)) {
                std::vector<App::DocumentObject*> objs = doc->getObjects();
                objectsBefore.emplace_back(
                    doc,
                    std::set<App::DocumentObject*>(objs.begin(), objs.end())
                );
            }
        }
        try {
            copyOutsideObjects(pipe, pcActiveBody, outside, independent, copies);
        }
        catch (const Base::Exception& e) {
            return stop(QApplication::translate("Exception", e.what()));
        }
        catch (const Standard_Failure& e) {
            return stop(QString::fromUtf8(e.GetMessageString()));
        }
    }

    // FreeCAD-CH (ops#325 1b-2): the copies join the body only after the commit (below); until
    // then the placed-elsewhere check reads them as in it, not at the root where they are made
    pipe->setPendingMembers({copies.begin(), copies.end()});
    struct PendingCleared
    {
        PartDesign::Pipe* pipe;
        ~PendingCleared()
        {
            pipe->setPendingMembers({});
        }
    } pendingCleared {pipe};

    try {
        setVisibilityOfSpineAndProfile();

        // Spine isn't written again here: the dialog sets it at selection time, and written
        // again with plain names it would lose its guess record and warning (ops#127).

        Gui::cmdAppDocument(pipe, "recompute()");
        // A sweep in error is committed as it is, as Onshape's check does and as the other
        // feature dialogs' OK does (F7, ops#640): it stays red, to be repaired later. A required
        // selection left empty (no profile or no path) still refuses: Onshape's check is greyed
        // until it is made (D4)
        if (!pipe->isValid()) {
            if (!pipe->Profile.getValue() || !pipe->Spine.getValue()) {
                throw Base::RuntimeError(pipe->getStatusString());
            }
            Base::Console().warning("%s: %s\n", pipe->Label.getValue(), pipe->getStatusString());
        }
    }
    catch (const Base::Exception& e) {
        return stop(QApplication::translate("Exception", e.what()));
    }
    catch (const Standard_Failure& e) {
        return stop(QString::fromUtf8(e.GetMessageString()));
    }

    try {
        Gui::cmdGuiDocument(pipe, "resetEdit()");
        pipe->getDocument()->commitTransaction();

        // we need to add the copied features to the body after the command action, as otherwise
        // FreeCAD crashes unexplainably (copies holds no null, ops#180)
        for (auto obj : copies) {
            pcActiveBody->addObject(obj);
        }
        // FreeCAD-CH (ops#244, PR 244 verification 1): a dependent copy (a shape binder that
        // traces its support) was computed at the root, so in a body placed otherwise it moves
        // now, and the pipe with it; the pipe was left built along its root place. Not for a
        // primitive copy, which the add puts on the body's solid (ops#244 P5)
        auto touched = [](App::DocumentObject* obj) {
            auto* binder = freecad_cast<PartDesign::ShapeBinder*>(obj);
            return binder && binder->TraceSupport.getValue() && binder->isTouched();
        };
        if (std::ranges::any_of(copies, touched)) {
            Gui::cmdAppDocument(pipe, "recompute()");
            // after the commit: said, not undone (PR 244 verification 2, L3)
            if (!pipe->isValid()) {
                Base::Console().warning(
                    "%s: fails once its copies are in the body: %s\n",
                    pipe->Label.getValue(),
                    pipe->getStatusString()
                );
            }
        }
    }
    catch (const Base::Exception& e) {
        pipe->getDocument()->abortTransaction();
        QMessageBox::warning(this, tr("Input Error"), QApplication::translate("Exception", e.what()));
        return false;
    }
    catch (const Standard_Failure& e) {
        // ops#234 round 2: as above, not out of accept() with the copies in the open transaction
        pipe->getDocument()->abortTransaction();
        QMessageBox::warning(this, tr("Input Error"), QString::fromUtf8(e.GetMessageString()));
        return false;
    }

    return true;
}


//**************************************************************************
//**************************************************************************
// Task Orientation
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskPipeOrientation::TaskPipeOrientation(ViewProviderPipe* PipeView, bool /*newObj*/, QWidget* parent)
    : TaskSketchBasedParameters(PipeView, parent, pipeTaskIconName(PipeView), pipeOrientationTitle(PipeView))
    , ui(new Ui_TaskPipeOrientation)
{
    // we need a separate container widget to add all controls to
    proxy = new QWidget(this);
    ui->setupUi(proxy);
    QMetaObject::connectSlotsByName(this);

    // clang-format off
    connect(ui->comboBoxMode, qOverload<int>(&QComboBox::currentIndexChanged),
            this, &TaskPipeOrientation::onOrientationChanged);
    connect(ui->buttonProfileClear, &QToolButton::clicked,
            this, &TaskPipeOrientation::onClearButton);
    connect(ui->stackedWidget, &QStackedWidget::currentChanged,
            this, &TaskPipeOrientation::updateUI);
    connect(ui->curvilinear, &QCheckBox::toggled,
            this, &TaskPipeOrientation::onCurvilinearChanged);
    connect(ui->doubleSpinBoxX, qOverload<double>(&QDoubleSpinBox::valueChanged),
            this, &TaskPipeOrientation::onBinormalChanged);
    connect(ui->doubleSpinBoxY, qOverload<double>(&QDoubleSpinBox::valueChanged),
            this, &TaskPipeOrientation::onBinormalChanged);
    connect(ui->doubleSpinBoxZ, qOverload<double>(&QDoubleSpinBox::valueChanged),
            this, &TaskPipeOrientation::onBinormalChanged);
    // clang-format on

    this->groupLayout()->addWidget(proxy);

    PartDesign::Pipe* pipe = PipeView->getObject<PartDesign::Pipe>();

    {
        // FreeCAD-CH (ops#180): loading writes nothing and recomputes nothing. The mode and the
        // curvilinear box (checked by default in the pipe, not in the .ui) wrote their value back
        // and recomputed the pipe at every open. The blocked combo doesn't turn the page (its .ui
        // connection), so the page is set here.
        QSignalBlocker blockMode(ui->comboBoxMode);
        QSignalBlocker blockCurvilinear(ui->curvilinear);
        ui->comboBoxMode->setCurrentIndex(pipe->Mode.getValue());
        ui->stackedWidget->setCurrentIndex(pipe->Mode.getValue());
        ui->curvilinear->setChecked(pipe->AuxiliaryCurvilinear.getValue());
    }
    {
        // FreeCAD-CH (ops#170): the binormal as stored. The boxes kept their 0, and editing one
        // wrote all three. Loading writes nothing. Six decimals (ops#180): with the .ui's two,
        // (1/3, ...) showed rounded, and editing one box wrote the other two rounded.
        const Base::Vector3d& binormal = pipe->Binormal.getValue();
        QSignalBlocker blockX(ui->doubleSpinBoxX);
        QSignalBlocker blockY(ui->doubleSpinBoxY);
        QSignalBlocker blockZ(ui->doubleSpinBoxZ);
        for (QDoubleSpinBox* box : {ui->doubleSpinBoxX, ui->doubleSpinBoxY, ui->doubleSpinBoxZ}) {
            box->setDecimals(6);
        }
        ui->doubleSpinBoxX->setValue(binormal.x);
        ui->doubleSpinBoxY->setValue(binormal.y);
        ui->doubleSpinBoxZ->setValue(binormal.z);
    }
    createAuxiliarySpineField();

    // should be called after panel has become visible
    QMetaObject::invokeMethod(this, "updateUI", Qt::QueuedConnection, Q_ARG(int, pipe->Mode.getValue()));
    this->blockSelection(false);
}

void TaskPipeOrientation::createAuxiliarySpineField()
{
    // Used in Mode Auxiliary only, and shown only there (its page); optional, so Delete on the
    // whole object clears it (ops#150 W8)
    ReferenceField::Options options = pathOptions(App::DocumentObjectT(getObject()));
    options.label = tr("Auxiliary path");
    options.required = false;
    auto self = std::make_shared<QPointer<ReferenceField>>();
    auto write = [this, self](App::DocumentObject* obj, const std::vector<std::string>& subs) {
        if (*self) {
            (*self)->assign(obj, subs);
        }
        shown.show(obj);
        recomputeFeature();
    };
    auxiliarySpineField = new ReferenceField(getObject(), "AuxiliarySpine", options, write, proxy);
    *self = auxiliarySpineField;
    auxiliarySpineField->takePlaceOf(ui->auxiliarySpineFieldPlaceholder);
}

std::vector<ReferenceField*> TaskPipeOrientation::referenceFields() const
{
    return {auxiliarySpineField};
}

TaskPipeOrientation::~TaskPipeOrientation() = default;

void TaskPipeOrientation::showMode()
{
    auto pipe = getObject<PartDesign::Pipe>();
    if (!pipe) {
        return;
    }
    QSignalBlocker blockMode(ui->comboBoxMode);
    ui->comboBoxMode->setCurrentIndex(pipe->Mode.getValue());
    ui->stackedWidget->setCurrentIndex(pipe->Mode.getValue());
}

void TaskPipeOrientation::onOrientationChanged(int idx)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        pipe->Mode.setValue(idx);
        recomputeFeature();
    }
    if (modeSet) {
        modeSet();
    }
    // Its page hides: an armed auxiliary path would take picks out of sight (PR 166 review). The
    // constructor sets the mode before the field exists
    if (idx != 3 && auxiliarySpineField) {
        auxiliarySpineField->setArmed(false);
    }
}

void TaskPipeOrientation::onReferenceSelectionTaken()
{
    // The dialog's group disarms the fields
}

void TaskPipeOrientation::onClearButton()
{
    // Through the field, as a step of its undo (PR 166 review); its writer recomputes (ops#170)
    auxiliarySpineField->setArmed(false);
    auxiliarySpineField->clear();
}

void TaskPipeOrientation::onCurvilinearChanged(bool checked)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        pipe->AuxiliaryCurvilinear.setValue(checked);
        recomputeFeature();
    }
}

void TaskPipeOrientation::onBinormalChanged(double)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        Base::Vector3d vec(
            ui->doubleSpinBoxX->value(),
            ui->doubleSpinBoxY->value(),
            ui->doubleSpinBoxZ->value()
        );

        pipe->Binormal.setValue(vec);
        recomputeFeature();
    }
}

void TaskPipeOrientation::onSelectionChanged(const SelectionChanges& /*msg*/)
{
    // The auxiliary path field takes the picks
}

void TaskPipeOrientation::updateUI(int idx)
{
    // make sure we resize to the size of the current page
    for (int i = 0; i < ui->stackedWidget->count(); ++i) {
        ui->stackedWidget->widget(i)->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Ignored);
    }

    if (idx < ui->stackedWidget->count()) {
        ui->stackedWidget->widget(idx)->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    }
}


//**************************************************************************
//**************************************************************************
// Task Scaling
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
TaskPipeScaling::TaskPipeScaling(ViewProviderPipe* PipeView, bool /*newObj*/, QWidget* parent)
    : TaskSketchBasedParameters(PipeView, parent, pipeTaskIconName(PipeView), pipeScalingTitle(PipeView))
    , ui(new Ui_TaskPipeScaling)
{
    // we need a separate container widget to add all controls to
    proxy = new QWidget(this);
    ui->setupUi(proxy);
    QMetaObject::connectSlotsByName(this);

    // some buttons are handled in a buttongroup
    connect(
        ui->comboBoxScaling,
        qOverload<int>(&QComboBox::currentIndexChanged),
        this,
        &TaskPipeScaling::onScalingChanged
    );
    connect(ui->stackedWidget, &QStackedWidget::currentChanged, this, &TaskPipeScaling::updateUI);

    this->groupLayout()->addWidget(proxy);

    // The sections show for the edit, each put back as it was when the dialog closes (ops#162 B13)
    PartDesign::Pipe* pipe = PipeView->getObject<PartDesign::Pipe>();
    for (App::DocumentObject* obj : pipe->Sections.getValues()) {
        shown.show(obj);
    }

    {
        // Loading writes nothing (the slot recomputes, ops#170); updateUI is queued below
        QSignalBlocker block(ui->comboBoxScaling);
        ui->comboBoxScaling->setCurrentIndex(pipe->Transformation.getValue());
    }
    // The blocked box doesn't turn the page (its .ui connection): a multisection pipe opened on
    // the Constant page, its sections out of sight (ops#150)
    ui->stackedWidget->setCurrentIndex(pipe->Transformation.getValue());
    createSectionsField();

    // should be called after panel has become visible
    QMetaObject::invokeMethod(
        this,
        "updateUI",
        Qt::QueuedConnection,
        Q_ARG(int, pipe->Transformation.getValue())
    );
}

TaskPipeScaling::~TaskPipeScaling() = default;

void TaskPipeScaling::createSectionsField()
{
    App::DocumentObjectT pipeT(getObject());
    ReferenceField::Options options;
    options.kind = ReferenceField::Kind::Sections;
    options.noDependents = true;
    options.label = tr("Sections");
    options.kinds = tr("Sketches, sketch points or faces");
    options.accept = [pipeT](App::DocumentObject* obj, const char* sub, std::string& why) {
        if (!obj || !obj->isDerivedFrom<Part::Feature>()) {
            why = QT_TR_NOOP("Pick a sketch, a sketch point or a face.");
            return false;
        }
        if (!takesWhole(obj, sub, why)) {
            return false;
        }
        auto pipe = freecad_cast<PartDesign::Pipe*>(pipeT.getObject());
        const std::string element = sectionElement(obj, sub);
        if (usedAsProfile(pipe, obj, element)) {
            why = QT_TR_NOOP("This is the pipe's profile: it can't be a section too.");
            return false;
        }
        if (usedAsPath(pipe, obj, element)) {
            why = QT_TR_NOOP("This is the pipe's path: it can't be a section too.");
            return false;
        }
        return true;
    };
    // Only the last section can be a point (Pipe::execute)
    options.checkSections = [](const std::vector<App::PropertyLinkSubList::SubSet>& sections,
                               std::string& why) {
        for (std::size_t i = 0; i + 1 < sections.size(); ++i) {
            if (isPointSection(sections[i])) {
                why = QT_TR_NOOP("Only the last section can be a point.");
                return false;
            }
        }
        return true;
    };
    auto self = std::make_shared<QPointer<ReferenceField>>();
    auto write = [this, self](const std::vector<App::PropertyLinkSubList::SubSet>& list) {
        if (*self) {
            (*self)->assign(list);
        }
        for (const auto& section : list) {
            shown.show(section.first);
        }
        recomputeFeature();
        TaskResultParameters::profileTaken(getObject());  // ops#640, round 3: where it opens
    };
    sectionsField = new ReferenceField(
        getObject(),
        "Sections",
        options,
        ReferenceField::SectionsWriter(write),
        proxy
    );
    *self = sectionsField;
    sectionsField->takePlaceOf(ui->sectionsFieldPlaceholder);
    auto pipe = getObject<PartDesign::Pipe>();
    sectionsField->setRequired(pipe && pipe->Transformation.getValue() == 1);
}

bool TaskPipeScaling::isPointSection(const App::PropertyLinkSubList::SubSet& section)
{
    // A point of a sketch, or a shape of points only; a sub may be mapped or missing
    for (const auto& sub : section.second) {
        if (ReferenceActions::subElementType(sub) == "Vertex") {
            return true;
        }
    }
    try {
        std::vector<std::string> subs = section.second;
        std::erase(subs, std::string());
        if (!subs.empty() || !section.first) {
            return false;
        }
        Part::TopoShape shape = Part::Feature::getTopoShape(
            section.first,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
        return !shape.isNull() && !shape.hasSubShape(TopAbs_EDGE)
            && shape.hasSubShape(TopAbs_VERTEX);
    }
    catch (const Base::Exception&) {
        return false;
    }
}

std::vector<ReferenceField*> TaskPipeScaling::referenceFields() const
{
    return {sectionsField};
}

void TaskPipeScaling::onScalingChanged(int idx)
{
    if (auto pipe = getObject<PartDesign::Pipe>()) {
        updateUI(idx);
        pipe->Transformation.setValue(idx);
        recomputeFeature();  // FreeCAD-CH (ops#170): it waited for OK
    }
    // Multisection with no sections: the field takes the next pick, once its page shows
    const bool multisection = idx == 1;
    sectionsField->setRequired(multisection);
    if (!multisection) {
        sectionsField->setArmed(false);
        return;
    }
    QTimer::singleShot(0, sectionsField, [field = QPointer<ReferenceField>(sectionsField)]() {
        if (field && field->isVisible() && field->entries().empty()) {
            field->setArmed(true);
            if (field->isArmed()) {
                field->list()->setFocus(Qt::OtherFocusReason);
            }
        }
    });
}

void TaskPipeScaling::onSelectionChanged(const SelectionChanges& /*msg*/)
{
    // The sections field takes the picks
}

void TaskPipeScaling::updateUI(int idx)
{
    // make sure we resize to the size of the current page
    for (int i = 0; i < ui->stackedWidget->count(); ++i) {
        ui->stackedWidget->widget(i)->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Ignored);
    }

    if (idx < ui->stackedWidget->count()) {
        ui->stackedWidget->widget(idx)->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    }
}


//**************************************************************************
//**************************************************************************
// TaskDialog
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskDlgPipeParameters::TaskDlgPipeParameters(ViewProviderPipe* PipeView, bool newObj)
    : TaskDlgSketchBasedParameters(PipeView)
{
    assert(PipeView);
    parameter = new TaskPipeParameters(PipeView, newObj);
    orientation = new TaskPipeOrientation(PipeView, newObj);
    scaling = new TaskPipeScaling(PipeView, newObj);

    // ProfileControl sets Mode, and Mode set directly makes it "Advanced": each panel shows the
    // change the other made
    parameter->profileControlSet = [this]() {
        orientation->showMode();
    };
    orientation->modeSet = [this]() {
        parameter->showProfileControl();
    };

    Content.push_back(parameter);
    Content.push_back(orientation);
    Content.push_back(scaling);
    addResultBox();
    Content.push_back(preview);
    // The fields of the three panels share the dialog's group: one armed at a time (ops#150 W8)
}

TaskDlgPipeParameters::~TaskDlgPipeParameters() = default;

//==== calls from the TaskView ===============================================================


bool TaskDlgPipeParameters::accept()
{
    // As the base dialog's OK does first: no field or Re-pick takes a pick past this point
    fieldGroup->disarm();
    if (references) {
        references->stopPick();
    }
    if (!parameter->accept()) {
        return false;
    }
    // What the edit showed goes back as it was, then the sections the pipe uses are hidden, as
    // the loft's are (the user's answer to PR 163's review, Low 2; ops#150); a constant pipe's
    // leftover sections stay as they were
    orientation->shown.restore();
    scaling->shown.restore();
    auto pipe = getObject<PartDesign::Pipe>();
    if (pipe && pipe->Transformation.getValue() == 1) {
        for (App::DocumentObject* obj : pipe->Sections.getValues()) {
            if (obj && obj->Visibility.getValue()) {  // (see TaskDlgSketchBasedParameters::accept)
                Gui::cmdAppObjectHide(obj);
            }
        }
    }
    return true;
}

bool TaskDlgPipeParameters::reject()
{
    // What the edit showed goes back first: the abort that follows shows a new pipe's profile
    // again, and a restore after it (the panels' destructors) would hide it (ops#150)
    parameter->shown.restore();
    orientation->shown.restore();
    scaling->shown.restore();
    return TaskDlgSketchBasedParameters::reject();
}


#include "moc_TaskPipeParameters.cpp"
