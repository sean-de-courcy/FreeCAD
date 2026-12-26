// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <cmath>
#include <functional>
#include <memory>
#include <string>
#include <utility>

#include <BRepPrimAPI_MakeBox.hxx>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Base/Exception.h>
#include <Base/FileInfo.h>
#include <Base/Sequencer.h>
#include <src/App/InitApplication.h>

#include "PartTestHelpers.h"

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
class FeatureFilletTest: public ::testing::Test, public PartTestHelpers::PartTestHelperClass
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        createTestDoc();
        _boxes[0]->Length.setValue(4);
        _boxes[0]->Width.setValue(5);
        _boxes[0]->Height.setValue(6);
        _boxes[0]->Placement.setValue(
            Base::Placement(Base::Vector3d(), Base::Rotation(), Base::Vector3d())
        );
        _boxes[1]->Placement.setValue(
            Base::Placement(Base::Vector3d(0, 1, 6), Base::Rotation(), Base::Vector3d())
        );
        _boxes[1]->Length.setValue(1);
        _boxes[1]->Width.setValue(2);
        _boxes[1]->Height.setValue(3);
        _fused = _doc->addObject<Part::Fuse>();
        _fused->Base.setValue(_boxes[0]);
        _fused->Tool.setValue(_boxes[1]);
        _fused->Refine.setValue(false);
        _fused->execute();
        _fillet = _doc->addObject<Part::Fillet>();
    }

    void TearDown() override
    {}

    Part::Fuse* _fused = nullptr;     // NOLINT Can't be private in a test framework
    Part::Fillet* _fillet = nullptr;  // NOLINT Can't be private in a test framework
};

// Unfortunately for these next two tests, there are upstream errors in OCCT
// at least until 7.5.2 that cause some fillets that intersect each other to
// fail.  Until that's fixed, test subsets of the complete fillet list.

TEST_F(FeatureFilletTest, testOtherEdges)
{
    const double baseVolume = _boxes[0]->Length.getValue() * _boxes[0]->Width.getValue()
            * _boxes[0]->Height.getValue()
        + _boxes[1]->Length.getValue() * _boxes[1]->Width.getValue() * _boxes[1]->Height.getValue();
    // Arrange
    _fillet->Base.setValue(_fused);
    Part::TopoShape ts = _fused->Shape.getValue();
    unsigned long sec = ts.countSubElements("Edge");
    // Assert
    EXPECT_EQ(sec, 25);
    // Act
    _fused->Refine.setValue(true);
    _fused->execute();
    ts = _fused->Shape.getValue();
    sec = ts.countSubElements("Edge");
    // Assert
    EXPECT_EQ(sec, 24);

    // Act
    _fillet->Edges.setValues(PartTestHelpers::_getFilletEdges({15, 17}, 0.5, 0.5));
    double fusedVolume = PartTestHelpers::getVolume(_fused->Shape.getValue());
    double filletVolume = PartTestHelpers::getVolume(_fillet->Shape.getValue());
    // Assert
    EXPECT_DOUBLE_EQ(fusedVolume, baseVolume);
    EXPECT_DOUBLE_EQ(filletVolume, 0.0);
    // Act
    _fillet->execute();
    filletVolume = PartTestHelpers::getVolume(_fillet->Shape.getValue());
    // Assert
    EXPECT_NEAR(filletVolume, 125.57079, 1e-5);
}

TEST_F(FeatureFilletTest, testMostEdges)
{
    // Arrange
    _fused->Refine.setValue(true);
    // _fused->execute();
    _fillet->Base.setValue(_fused);
    _fillet->Edges.setValues(
        PartTestHelpers::_getFilletEdges(
            {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18, 19, 20, 22, 23, 24},
            0.4,
            0.4
        )
    );
    // Act
    std::unique_ptr<App::DocumentObjectExecReturn> ret(_fillet->execute());
    // Assert: on the unrefined base, OCCT (8.0.1) builds this fillet invalid without an error
    // (unorientable faces, volume 118.38763), and no repair makes it valid. The feature fails
    // instead of storing it (FreeCAD-CH, ops#297)
    ASSERT_NE(ret, nullptr);
    EXPECT_EQ(ret->Why, "Resulting shape is invalid");
    EXPECT_TRUE(_fillet->Shape.getValue().IsNull());
}

// Worth noting that FeaturePartCommon with insufficient parameters says MustExecute false,
// but FeatureFillet says MustExecute true.  Not a condition that should ever really be hit.

TEST_F(FeatureFilletTest, testMustExecute)
{
    // Assert
    EXPECT_TRUE(_fillet->mustExecute());
    // Act
    _fillet->Base.setValue(_boxes[0]);
    // Assert
    EXPECT_TRUE(_fillet->mustExecute());
    // Act
    _fillet->Edges.setValues(PartTestHelpers::_getFilletEdges({1}, 0.5, 0.5));
    // Assert
    EXPECT_TRUE(_fillet->mustExecute());
    // Act
    _doc->recompute();
    // Assert
    EXPECT_FALSE(_fillet->mustExecute());
}

TEST_F(FeatureFilletTest, testGetProviderName)
{
    // Act
    _fillet->execute();
    const char* name = _fillet->getViewProviderName();
    // Assert
    EXPECT_STREQ(name, "PartGui::ViewProviderFillet");
}

namespace
{
// A progress reporter whose user cancels (Esc) at the first step at which `when` holds
class CancellingSequencer: public Base::SequencerBase
{
public:
    explicit CancellingSequencer(std::function<bool()> when)
        : when(std::move(when))
    {}
    bool cancelled = false;

protected:
    void nextStep(bool canAbort) override
    {
        if (canAbort && !cancelled && when()) {
            cancelled = true;
            throw Base::AbortException("cancelled by the test");
        }
    }

private:
    std::function<bool()> when;
};
}  // namespace

// FreeCAD-CH (ops#1491): the user cancels between a refusal on shapes read from the file and its
// retry. The held refusal is booked as the failure it was, with the sentence that says how to go
// on, and the next recompute builds. The file holds a box of 1 mm with a round of 0.2 mm and the
// parameters 10 mm and 2 mm: on the file's box that round can't be made, on the parameters' it can
TEST_F(FeatureFilletTest, abortBetweenRefusalAndRetry)
{
    // A file's results count as this build's only when the build has a revision to compare
    auto& revision = App::Application::Config()["BuildRevision"];
    const std::string revisionBefore = revision;
    revision = "Test";
    auto params = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document"
    );
    const long policyBefore = params->GetInt("RetryOnFileInputs", -1);
    params->SetInt("RetryOnFileInputs", 2);

    const std::string path = App::Application::getTempFileName() + ".FCStd";
    {
        const std::string name = App::GetApplication().getUniqueDocumentName("AbortRetry");
        App::Document* doc = App::GetApplication().newDocument(name.c_str(), "AbortRetry");
        auto box = doc->addObject<Part::Box>("Box");
        box->Length.setValue(1);
        box->Width.setValue(1);
        box->Height.setValue(1);
        auto fillet = doc->addObject<Part::Fillet>("Fillet");
        fillet->Base.setValue(box);
        fillet->Edges.setValues(PartTestHelpers::_getFilletEdges({1}, 0.2, 0.2));
        doc->recompute();
        ASSERT_TRUE(fillet->isValid());
        box->Length.setValue(10);
        box->Width.setValue(10);
        box->Height.setValue(10);
        // A Part::Box makes its shape at each change of a length: the file gets the 1 mm one
        box->Shape.setValue(BRepPrimAPI_MakeBox(1.0, 1.0, 1.0).Shape());
        fillet->Edges.setValues(PartTestHelpers::_getFilletEdges({1}, 2, 2));
        box->purgeTouched();
        fillet->purgeTouched();
        ASSERT_TRUE(doc->saveAs(path.c_str()));
        App::GetApplication().closeDocument(name.c_str());
    }

    App::Document* doc = App::GetApplication().openDocument(path.c_str());
    ASSERT_NE(doc, nullptr);
    auto box = freecad_cast<Part::Box*>(doc->getObject("Box"));
    auto fillet = freecad_cast<Part::Fillet*>(doc->getObject("Fillet"));
    ASSERT_NE(box, nullptr);
    ASSERT_NE(fillet, nullptr);
    ASSERT_TRUE(box->isResultFromFile());
    ASSERT_NEAR(PartTestHelpers::getVolume(box->Shape.getValue()), 1.0, 1e-9);

    {
        // The box is enforced when the pass steps back to retry the round, and not before
        CancellingSequencer sequencer([box]() { return box->mustRecompute(); });
        fillet->touch();
        doc->recompute();
        EXPECT_TRUE(sequencer.cancelled);
    }
    EXPECT_TRUE(box->isResultFromFile());  // its run did not come
    EXPECT_FALSE(fillet->isValid());
    const std::string status = fillet->getStatusString();
    const std::string ask = "hold the shapes read from the file";
    EXPECT_NE(status.find(ask), std::string::npos) << status;
    EXPECT_EQ(status.find("which has an error"), std::string::npos) << status;

    doc->recompute();
    EXPECT_TRUE(fillet->isValid()) << fillet->getStatusString();
    EXPECT_FALSE(box->isResultFromFile());
    const double corner = 4.0 * (1.0 - (std::acos(-1.0) / 4.0)) * 10.0;
    EXPECT_NEAR(PartTestHelpers::getVolume(fillet->Shape.getValue()), 1000.0 - corner, 1e-6);

    App::GetApplication().closeDocument(doc->getName());
    Base::FileInfo(path).deleteFile();
    if (policyBefore < 0) {
        params->RemoveInt("RetryOnFileInputs");
    }
    else {
        params->SetInt("RetryOnFileInputs", policyBefore);
    }
    revision = revisionBefore;
}

// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

// void PrintTo(const TopoDS_Shape& ds, std::ostream* os)
// {
//     *os << "TopoDS_Shape ";
//     for (TopExp_Explorer ex(ds, TopAbs_VERTEX); ex.More(); ex.Next()) {
//         gp_Pnt point = BRep_Tool::Pnt(TopoDS::Vertex(ex.Current()));
//         *os << "(" << point.X() << "," << point.Y() << ","  << point.Z() << ") ";
//     }
//     *os << std::endl;
// }

// void edgesAtBusyVertexes(Part::TopoShape ts)
// {
//     const char* categories[] = { "Face", "Wire", "Edge", "Vertex" };

//     for (auto category : categories ) {
//         int count =  ts.countSubShapes(category);
//         for ( int index=1; index <= count; index++ ) {
//             std::string name = category + std::to_string(index);
//             const char * cname = name.c_str();
//             TopoDS_Shape ss = ts.getSubShape(cname);
//             os << cname << ": ";
//             for (TopExp_Explorer ex(ss, TopAbs_VERTEX); ex.More(); ex.Next()) {
//                 gp_Pnt point = BRep_Tool::Pnt(TopoDS::Vertex(ex.Current()));
//                 os << "(" << point.X() << "," << point.Y() << ","  << point.Z() << ") ";
//             }
//             os << std::endl;
//         }
//     }
// }
