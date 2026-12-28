// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <string>
#include <vector>

#include <src/App/InitApplication.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Selection/SelectionFilter.h>
#include <Gui/Selection/SoFCUnifiedSelection.h>

namespace
{

class ObjectNameGate: public Gui::SelectionGate
{
public:
    explicit ObjectNameGate(const char* allowedName)
        : _allowedName(allowedName)
    {}

    bool allow(App::Document*, App::DocumentObject* obj, const char*) override
    {
        if (!obj || _allowedName != obj->getNameInDocument()) {
            notAllowedReason = "rejected by test gate";
            return false;
        }
        return true;
    }

private:
    std::string _allowedName;
};

class SelectionTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        // Keep this fixture headless even if another Gui gtest already created
        // Gui::Application in the shared binary.
        App::DocumentInitFlags createFlags;
        createFlags.createView = false;
        _docName = App::GetApplication().getUniqueDocumentName("selection_test");
        _doc = App::GetApplication().newDocument(_docName.c_str(), "testUser", createFlags);
        _allowedObject = _doc->addObject("App::FeatureTest", "Allowed");
        _rejectedObject = _doc->addObject("App::FeatureTest", "Rejected");
    }

    void TearDown() override
    {
        Gui::setUserSelectionFilter({});
        Gui::Selection().rmvSelectionGate();
        Gui::Selection().clearSelection();
        if (App::GetApplication().getDocument(_docName.c_str())) {
            App::GetApplication().closeDocument(_docName.c_str());
        }
    }

    std::string _docName;
    App::Document* _doc {};
    App::DocumentObject* _allowedObject {};
    App::DocumentObject* _rejectedObject {};
};

Gui::SelectionPickPolicy::Candidate pickCandidate(
    const void* owner,
    int priority,
    bool closeToFirst,
    bool hasGate,
    bool passesGate
)
{
    Gui::SelectionPickPolicy::Candidate candidate;
    candidate.owner = owner;
    candidate.priority = priority;
    candidate.closeToFirst = closeToFirst;
    candidate.hasGate = hasGate;
    candidate.passesGate = passesGate;
    return candidate;
}

}  // namespace

TEST_F(SelectionTest, testSelectionAllowsObjectsWhenNoGateIsInstalled)
{
    EXPECT_TRUE(Gui::Selection().testSelection(_doc, _allowedObject));
}

TEST_F(SelectionTest, testSelectionUsesActiveGateWithoutKeepingRejectionReason)
{
    auto* gate = new ObjectNameGate(_allowedObject->getNameInDocument());
    gate->notAllowedReason = "existing reason";
    Gui::Selection().addSelectionGate(gate, Gui::ResolveMode::NoResolve);

    EXPECT_TRUE(Gui::Selection().testSelection(_doc, _allowedObject));
    EXPECT_EQ(gate->notAllowedReason, "existing reason");

    EXPECT_FALSE(Gui::Selection().testSelection(_doc, _rejectedObject));
    EXPECT_EQ(gate->notAllowedReason, "existing reason");
    EXPECT_FALSE(Gui::Selection().hasPreselection());
    EXPECT_FALSE(Gui::Selection().hasSelection(_docName.c_str(), Gui::ResolveMode::NoResolve));
}

// FreeCAD-CH (ops#147 review, M1): with only the user's filter on, a pick that it refuses must
// look past the front object, which the pick policy does only for candidates with a gate
TEST_F(SelectionTest, userFilterCountsAsSelectionGate)
{
    EXPECT_FALSE(Gui::Selection().hasSelectionGate(_doc));
    Gui::setUserSelectionFilter("SELECT App::FeatureTest SUBELEMENT Face");
    EXPECT_TRUE(Gui::Selection().hasSelectionGate(_doc));
    Gui::setUserSelectionFilter({});
    EXPECT_FALSE(Gui::Selection().hasSelectionGate(_doc));
}

// FreeCAD-CH (ops#147 review, M3): the user's filter restricts only element picks on shapes;
// a whole object and an object that isn't a Part::Feature or an App::Link pass
TEST_F(SelectionTest, userFilterPassesWholeObjectsAndOtherObjects)
{
    Gui::setUserSelectionFilter("SELECT App::FeatureTest SUBELEMENT Face");
    EXPECT_TRUE(Gui::Selection().testSelection(_doc, _allowedObject));
    EXPECT_TRUE(Gui::Selection().testSelection(_doc, _allowedObject, "Edge1"));
}

TEST(SelectionPickPolicyTest, canFinalizeSinglePickWhenNoGateIsInstalled)
{
    int owner {};
    std::vector<Gui::SelectionPickPolicy::Candidate> candidates {
        pickCandidate(&owner, 0, true, false, true),
    };

    EXPECT_TRUE(Gui::SelectionPickPolicy::canFinalizeSinglePick(candidates));
}

TEST(SelectionPickPolicyTest, continuesSinglePickWhenGateRejectedAllCurrentCandidates)
{
    int owner {};
    std::vector<Gui::SelectionPickPolicy::Candidate> candidates {
        pickCandidate(&owner, 0, true, true, false),
    };

    EXPECT_FALSE(Gui::SelectionPickPolicy::canFinalizeSinglePick(candidates));
}

TEST(SelectionPickPolicyTest, choosesAllowedCandidateWhenPreferredPickIsRejected)
{
    int firstOwner {};
    int secondOwner {};
    std::vector<Gui::SelectionPickPolicy::Candidate> candidates {
        pickCandidate(&firstOwner, 1, true, true, false),
        pickCandidate(&secondOwner, 0, true, true, true),
    };

    EXPECT_EQ(Gui::SelectionPickPolicy::choosePreferredPick(candidates), 1U);
}

TEST(SelectionPickPolicyTest, preservesPriorityChoiceWithinFirstOwner)
{
    int firstOwner {};
    int secondOwner {};
    std::vector<Gui::SelectionPickPolicy::Candidate> candidates {
        pickCandidate(&firstOwner, 1, true, false, true),
        pickCandidate(&firstOwner, 2, true, false, true),
        pickCandidate(&secondOwner, 3, true, false, true),
    };

    EXPECT_EQ(Gui::SelectionPickPolicy::choosePreferredPick(candidates), 1U);
}

TEST(SelectionPickPolicyTest, keepsPreferredPickWhenNoCandidatePassesGate)
{
    int firstOwner {};
    int secondOwner {};
    std::vector<Gui::SelectionPickPolicy::Candidate> candidates {
        pickCandidate(&firstOwner, 1, true, true, false),
        pickCandidate(&secondOwner, 0, true, true, false),
    };

    EXPECT_EQ(Gui::SelectionPickPolicy::choosePreferredPick(candidates), 0U);
}

// FreeCAD-CH (ops#1454): the first plane's own outline may win over its face; not another plane's
// outline, however close. Other picks are weighed against a plane apart (goesBeforePlane())
TEST(SelectionPickPolicyTest, anotherPlanesOutlineDoesNotWin)
{
    int studio {};
    int first {};
    int second {};
    std::vector<Gui::SelectionPickPolicy::Candidate> candidates {
        pickCandidate(&studio, 1, true, false, true),
        pickCandidate(&studio, 2, true, false, true),
    };
    candidates[0].plane = &first;
    candidates[1].plane = &second;
    EXPECT_EQ(Gui::SelectionPickPolicy::choosePreferredPick(candidates), 0U);

    candidates[1].plane = &first;
    EXPECT_EQ(Gui::SelectionPickPolicy::choosePreferredPick(candidates), 1U);

    candidates[1].plane = nullptr;
    EXPECT_EQ(Gui::SelectionPickPolicy::choosePreferredPick(candidates), 1U);
}

// FreeCAD-CH (ops#1522): an axis, an edge or a vertex comes before an origin plane, whether the plane
// is picked by its outline or its face; a face doesn't
TEST(SelectionPickPolicyTest, linesAndPointsGoBeforeAPlane)
{
    int owner {};
    for (int plane : {1, 2}) {
        const auto picked = pickCandidate(&owner, plane, true, false, true);
        for (int other = 0; other <= 3; ++other) {
            EXPECT_EQ(
                Gui::SelectionPickPolicy::goesBeforePlane(
                    pickCandidate(&owner, other, true, false, true),
                    picked
                ),
                other >= 2
            ) << other
              << " and a plane picked with " << plane;
        }
    }
}

// FreeCAD-CH (ops#1522)
TEST(SelectionPickPolicyTest, whatTheGateLetsThroughGoesFirst)
{
    int owner {};
    const auto candidate = [&owner](int priority, bool passes) {
        return pickCandidate(&owner, priority, true, true, passes);
    };
    EXPECT_FALSE(Gui::SelectionPickPolicy::goesBeforePlane(candidate(2, false), candidate(1, true)));
    EXPECT_TRUE(Gui::SelectionPickPolicy::goesBeforePlane(candidate(1, true), candidate(1, false)));
    EXPECT_FALSE(Gui::SelectionPickPolicy::goesBeforePlane(candidate(1, true), candidate(1, true)));
}

// FreeCAD-CH (ops#1454)
TEST(SelectionPickPolicyTest, picksOnTheNearestPlaneComeFirst)
{
    int top {};
    int front {};
    int right {};
    // Each plane's face, then its outline
    std::vector<Gui::SelectionPickPolicy::PlanePick> picks {
        {&top, 30.F},
        {&top, 31.F},
        {&front, 10.F},
        {&right, 20.F},
        {&front, 12.F},
    };

    EXPECT_EQ(
        Gui::SelectionPickPolicy::nearestPlaneFirst(picks),
        (std::vector<std::size_t> {2, 4, 3, 0, 1})
    );
}

TEST(SelectionPickPolicyTest, planePickedOutsideItsRestingSquareComesLast)
{
    int hovered {};
    int top {};
    int front {};
    std::vector<Gui::SelectionPickPolicy::PlanePick> picks {
        {&hovered, 10.F, false},
        {&top, 30.F, true},
        {&front, 20.F, true},
    };

    EXPECT_EQ(
        Gui::SelectionPickPolicy::nearestPlaneFirst(picks),
        (std::vector<std::size_t> {2, 1, 0})
    );

    // Its outline picked outside the square and its face on it: on it
    picks.push_back({&hovered, 11.F, true});
    EXPECT_EQ(
        Gui::SelectionPickPolicy::nearestPlaneFirst(picks),
        (std::vector<std::size_t> {0, 3, 2, 1})
    );
}

TEST(SelectionPickPolicyTest, planesAtOneDepthKeepTheirOrder)
{
    int studioTop {};
    int partTop {};
    int front {};
    std::vector<Gui::SelectionPickPolicy::PlanePick> picks {
        {&front, 2000.F},
        {&studioTop, 1000.001F},
        {&partTop, 1000.F},
    };

    EXPECT_EQ(
        Gui::SelectionPickPolicy::nearestPlaneFirst(picks),
        (std::vector<std::size_t> {1, 2, 0})
    );
}
