// SPDX-License-Identifier: LGPL-2.1-or-later

// A sketch with a constraint on geometry it doesn't have (ops#1525): its constraints read as none,
// so what an open or an edit reads then is never written back, and an open names such sketches once.
// The older files that get there by themselves: SketcherTests/TestSketchWithheldConstraints.py

#include <gtest/gtest.h>

#include <algorithm>
#include <iterator>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include <App/Application.h>
#include <App/Document.h>
#include <Base/Console.h>
#include <src/App/InitApplication.h>
#include <src/TempDirectory.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Sketcher/App/GeoEnum.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include "SketcherTestHelpers.h"

using namespace Sketcher;

namespace
{

class MessageCollector final: public Base::ILogger
{
public:
    MessageCollector()
    {
        Base::Console().attachObserver(this);
    }
    ~MessageCollector() override
    {
        Base::Console().detachObserver(this);
    }
    MessageCollector(const MessageCollector&) = delete;
    MessageCollector(MessageCollector&&) = delete;
    MessageCollector& operator=(const MessageCollector&) = delete;
    MessageCollector& operator=(MessageCollector&&) = delete;

    void sendLog(
        const std::string& /*notifier*/,
        const std::string& msg,
        Base::LogStyle level,
        Base::IntendedRecipient /*recipient*/,
        Base::ContentType /*content*/
    ) override
    {
        if (level == Base::LogStyle::Warning || level == Base::LogStyle::Error) {
            messages.push_back(msg);
        }
    }
    const char* name() override
    {
        return "MessageCollector";
    }

    std::vector<std::string> with(const std::string& text) const
    {
        std::vector<std::string> found;
        std::ranges::copy_if(messages, std::back_inserter(found), [&](const std::string& msg) {
            return msg.find(text) != std::string::npos;
        });
        return found;
    }

private:
    std::vector<std::string> messages;
};

std::unique_ptr<Constraint> horizontalOn(int geoId)
{
    auto constraint = std::make_unique<Constraint>();
    constraint->Type = ConstraintType::Horizontal;
    constraint->First = geoId;
    return constraint;
}

// A line made horizontal; `beyond` adds a constraint on a geometry the sketch doesn't have
void addSketch(App::Document* doc, const char* label, bool beyond)
{
    auto sketch = doc->addObject<SketchObject>("Sketch");
    sketch->Label.setValue(label);
    Part::GeomLineSegment line;
    line.setPoints(Base::Vector3d(0, 0, 0), Base::Vector3d(5, 0, 0));
    sketch->addGeometry(&line);
    sketch->addConstraint(horizontalOn(0));
    if (beyond) {
        auto other = horizontalOn(7);
        std::vector<Constraint*> constraints = sketch->Constraints.getValues();
        constraints.push_back(other.get());
        const auto& list = constraints;
        sketch->Constraints.setValues(list);  // copies them
    }
}

}  // namespace

class SketchObjectWithheldTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void TearDown() override
    {
        if (App::GetApplication().getDocument(name.c_str())) {
            App::GetApplication().closeDocument(name.c_str());
        }
    }

    // Saves the sketches to a file and opens it
    App::Document* reopened(const std::vector<std::pair<const char*, bool>>& sketches)
    {
        auto doc = App::GetApplication().newDocument("Withheld", "Withheld");
        for (const auto& [label, beyond] : sketches) {
            addSketch(doc, label, beyond);
        }
        const std::string file = dir.string() + "/withheld.FCStd";
        doc->saveAs(file.c_str());
        App::GetApplication().closeDocument(doc->getName());
        collector = std::make_unique<MessageCollector>();
        doc = App::GetApplication().openDocument(file.c_str());
        name = doc->getName();
        return doc;
    }

    tests::TempDirectory dir;
    std::unique_ptr<MessageCollector> collector;
    std::string name;
};

TEST_F(SketchObjectWithheldTest, anOpenNamesThemInOneLine)
{
    auto doc = reopened({{"Lid", true}, {"Good", false}, {"Hinge", true}});

    const auto lines = collector->with("Constraints on missing geometry");
    ASSERT_EQ(lines.size(), 1);
    EXPECT_NE(lines[0].find("Lid"), std::string::npos);
    EXPECT_NE(lines[0].find("Hinge"), std::string::npos);
    EXPECT_EQ(lines[0].find("Good"), std::string::npos);
    // and not one more per sketch
    EXPECT_TRUE(collector->with("Unmanaged change").empty());

    for (auto sketch : doc->getObjectsOfType<SketchObject>()) {
        const bool withheld = sketch->Label.getStrValue() != "Good";
        EXPECT_EQ(sketch->Constraints.getSize(), withheld ? 2 : 1);
        EXPECT_EQ(sketch->Constraints.isWithheld(), withheld);
    }
}

TEST_F(SketchObjectWithheldTest, anOpenWithoutThemSaysNothing)
{
    reopened({{"Good", false}});
    EXPECT_TRUE(collector->with("Constraints on missing geometry").empty());
}

TEST_F(SketchObjectWithheldTest, anEditIsRefusedUntilTheRepair)
{
    auto doc = reopened({{"Lid", true}});
    auto sketch = doc->getObjectsOfType<SketchObject>().front();

    EXPECT_EQ(sketch->addConstraint(horizontalOn(0)), -1);
    EXPECT_EQ(sketch->delGeometry(0), -1);
    EXPECT_EQ(sketch->Constraints.getSize(), 2);
    EXPECT_EQ(sketch->getHighestCurveIndex(), 0);

    sketch->validateConstraints();
    EXPECT_FALSE(sketch->Constraints.isWithheld());
    EXPECT_EQ(sketch->Constraints.getSize(), 1);
    EXPECT_EQ(sketch->Constraints.getValues().size(), 1);
    EXPECT_EQ(sketch->delGeometry(0), 0);
}
