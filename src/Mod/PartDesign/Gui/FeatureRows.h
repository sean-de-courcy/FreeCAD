// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <string>
#include <vector>

#include <QCoreApplication>

namespace App
{
class Document;
class DocumentObject;
class Part;
}  // namespace App

namespace PartDesignGui
{

/** FreeCAD-CH (ops#1419): the rules of a part studio's lists, without a widget: the shell package
 * (src/Mod/CHShell) draws the lists from the module's functions (PartDesignGui.featureRows,
 * partRows, rollStudio, moveRows, deleteRows, suppressRows, sketchOf, toggleRowVisibility), which
 * FeatureRows.cpp defines. The operations are each one undo step.
 */
class FeatureRows
{
    // the list widget's context, which holds the translations
    Q_DECLARE_TR_FUNCTIONS(PartDesignGui::FeaturesView)

public:
    /// The PartDesign feature that made the shape's element (such as "Face3"): a sketch's or a
    /// binder's element is the feature's whose profile it is. Null when none
    static App::DocumentObject* creatorOf(App::DocumentObject* shape, const char* element);
    /// The sketch a feature is made from (its Profile, a sketch), or null
    static App::DocumentObject* sketchOf(App::DocumentObject* feature);

    /// Rolls every Body of the studio after member (null: the top; toEnd: to the end) in one undo
    /// step, as the tree's bar does (ViewProviderBody::rollBar()); throws Base::Exception
    static void rollStudio(App::Document* doc, App::Part* studio, App::DocumentObject* member, bool toEnd);
    /// Drags rows to after the row after (null: the top) in one undo step "Reorder", the bar
    /// after bar (hinted), and recomputes (PartDesign.moveInStudio, ops#632); a drop that changes
    /// nothing leaves no step. Throws Base::Exception (a refusal, or a dialog open)
    static void moveRows(App::Document* doc,
                         App::Part* studio,
                         const std::vector<App::DocumentObject*>& rows,
                         App::DocumentObject* after,
                         bool hinted,
                         App::DocumentObject* bar);
};

}  // namespace PartDesignGui
