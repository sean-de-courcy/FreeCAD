// SPDX-License-Identifier: LGPL-2.1-or-later

// The members of a document's file saved on worker threads (ops#1303, fix 6): every
// file, message and order is what the serial code gives.

#include <gtest/gtest.h>

#include <algorithm>
#include <fstream>
#include <functional>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include <App/Application.h>
#include <App/Document.h>
#include <App/MergeDocuments.h>
#include <App/PropertyFile.h>
#include <App/PropertyGeo.h>
#include <Base/Console.h>
#include <Base/DocFileWorkers.h>
#include <Base/Exception.h>
#include <Base/FileInfo.h>
#include <Base/Persistence.h>
#include <Base/Writer.h>
#include <Mod/Part/App/FeaturePartCut.h>
#include <Mod/Part/App/FeaturePartFuse.h>
#include <src/App/InitApplication.h>
#include "PartTestHelpers.h"

using namespace Part;

namespace
{

/// One entry of a zip file as the archive holds it
struct Entry
{
    std::string name;
    unsigned method = 8;
    unsigned long crc = 0;
    unsigned long size = 0;
    std::string bytes;

    bool operator==(const Entry&) const = default;
};
using Entries = std::vector<Entry>;

unsigned long number(const std::string& data, std::size_t at, int count)
{
    unsigned long value = 0;
    for (int i = count - 1; i >= 0; --i) {
        value = value << 8 | static_cast<unsigned char>(data.at(at + i));
    }
    return value;
}

Entries readZip(const std::string& path)
{
    std::ifstream file(path, std::ios::binary);
    std::string data((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
    Entries entries;
    std::size_t at = 0;
    while (number(data, at, 4) == 0x04034b50) {
        Entry entry;
        entry.method = number(data, at + 8, 2);
        entry.crc = number(data, at + 14, 4);
        const auto packed = number(data, at + 18, 4);
        entry.size = number(data, at + 22, 4);
        const auto name = number(data, at + 26, 2);
        const auto extra = number(data, at + 28, 2);
        entry.name = data.substr(at + 30, name);
        entry.bytes = data.substr(at + 30 + name + extra, packed);
        at += 30 + name + extra + packed;
        entries.push_back(entry);
    }
    return entries;
}

bool isShape(const Entry& entry)
{
    return entry.name.ends_with(".bin");
}

/// What the user and the log are told
class Messages final: public Base::ILogger
{
public:
    Messages()
        : _console(std::cout.rdbuf(_printed.rdbuf()))
    {
        bLog = false;
        bErr = bWrn = bMsg = true;
        Base::Console().attachObserver(this);
    }
    ~Messages() override
    {
        Base::Console().detachObserver(this);
        std::cout.rdbuf(_console);
    }
    Messages(const Messages&) = delete;
    Messages(Messages&&) = delete;
    Messages& operator=(const Messages&) = delete;
    Messages& operator=(Messages&&) = delete;

    void sendLog(
        const std::string& /*notifier*/,
        const std::string& message,
        Base::LogStyle /*level*/,
        Base::IntendedRecipient /*recipient*/,
        Base::ContentType /*content*/
    ) override
    {
        _logged += message;
    }
    const char* name() override
    {
        return "DocFileWorkersTest";
    }
    std::string text() const
    {
        return _logged + "|" + _printed.str();
    }

private:
    std::string _logged;
    std::ostringstream _printed;
    std::streambuf* _console;
};

class Threads
{
public:
    explicit Threads(const char* count)
    {
        qputenv("FREECAD_CH_DOCFILE_THREADS", count);
    }
    ~Threads()
    {
        qunsetenv("FREECAD_CH_DOCFILE_THREADS");
    }
    Threads(const Threads&) = delete;
    Threads(Threads&&) = delete;
    Threads& operator=(const Threads&) = delete;
    Threads& operator=(Threads&&) = delete;
};

/// A member that can fail on the worker thread, and on the serial code after it
class Member final: public Base::Persistence
{
public:
    enum Failure
    {
        None,
        OnWorker,
        Always
    };
    explicit Member(Failure failure)
        : _failure(failure)
    {}
    unsigned int getMemSize() const override
    {
        return 0;
    }
    void Save(Base::Writer& /*writer*/) const override
    {}
    void Restore(Base::XMLReader& /*reader*/) override
    {}
    void SaveDocFile(Base::Writer& writer) const override
    {
        if (_failure == Always) {
            throw Base::RuntimeError("cannot be saved");
        }
        writer.Stream() << "content";
    }
    Base::DocFileMode docFileMode(const std::string& /*fileName*/) const override
    {
        return Base::DocFileMode::Parallel;
    }
    std::function<void(std::ostream&)> docFileSaver() const override
    {
        return [failure = _failure](std::ostream& stream) {
            stream << "content";
            if (failure != None) {
                throw Base::RuntimeError("on the worker");
            }
        };
    }

private:
    Failure _failure;
};

/// Saves members to \a path, and returns the error that ended the save
std::string saveMembers(const std::string& path, const std::vector<Member>& members, const char* threads)
{
    Threads setting(threads);
    std::ofstream file(path, std::ios::binary);
    Base::ZipWriter writer(file);
    writer.putNextEntry("Document.xml");
    writer.Stream() << "first";
    for (const auto& member : members) {
        writer.addFile("Member.bin", &member);
    }
    try {
        writer.writeFiles();
    }
    catch (const Base::Exception& e) {
        return e.what();
    }
    return {};
}

}  // namespace

class DocFileWorkersTest: public ::testing::Test, public PartTestHelpers::PartTestHelperClass
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        createTestDoc();
        for (int i = 0; i < 3; ++i) {
            auto* fuse = _doc->addObject<Fuse>();
            fuse->Base.setValue(_boxes[2 * i]);
            fuse->Tool.setValue(_boxes[2 * i + 1]);
            auto* cut = _doc->addObject<Cut>();
            cut->Base.setValue(fuse);
            cut->Tool.setValue(_boxes[(2 * i + 3) % 6]);
        }
        auto* empty = _doc->addObject<Part::Feature>("Empty");
        empty->addDynamicProperty("App::PropertyVectorList", "Points");
        static_cast<App::PropertyVectorList*>(empty->getPropertyByName("Points"))
            ->setValues({Base::Vector3d(1, 2, 3), Base::Vector3d(4, 5, 6)});
        _doc->recompute();
        _path = Base::FileInfo::getTempFileName("docfiles") + ".FCStd";
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_docName.c_str());
        for (const auto& path : {_path, _path + "2.FCStd"}) {
            Base::FileInfo(path).deleteFile();
        }
    }

    Entries saved(const char* threads)
    {
        Threads setting(threads);
        const auto before = Base::docFileWorkerMembersForTesting();
        _doc->saveCopy(_path.c_str());
        _onWorkers = Base::docFileWorkerMembersForTesting() - before;
        return readZip(_path);
    }

    static void expectSame(const Entries& a, const Entries& b)
    {
        ASSERT_EQ(a.size(), b.size());
        for (std::size_t i = 0; i < a.size(); ++i) {
            EXPECT_EQ(a[i].name, b[i].name);
            // Document.xml names the copy's own id
            if (a[i].name != "Document.xml") {
                EXPECT_TRUE(a[i] == b[i]) << a[i].name;
            }
        }
    }

    std::size_t shapesWithContent(const Entries& entries) const
    {
        return std::ranges::count_if(entries, [](const Entry& entry) {
            return isShape(entry) && entry.size != 0;
        });
    }

    std::string _path;
    std::size_t _onWorkers = 0;
};

TEST_F(DocFileWorkersTest, saveWritesTheSameEntries)
{
    const auto serial = saved("0");
    EXPECT_EQ(_onWorkers, 0U);
    const auto workers = saved("4");
    // The shapes, and the compression of the maps and lists
    EXPECT_GT(shapesWithContent(serial), 10U);
    EXPECT_GE(_onWorkers, shapesWithContent(serial));
    expectSame(serial, workers);
    EXPECT_TRUE(std::ranges::any_of(serial, [](const Entry& entry) {
        return isShape(entry) && entry.size == 0;
    }));
}

TEST_F(DocFileWorkersTest, saveComparesInVerifyMode)
{
    Messages messages;
    saved("verify");
    EXPECT_EQ(messages.text(), "|");
}

TEST_F(DocFileWorkersTest, otherFilesKeepTheirPlace)
{
    // A file only the serial code may write, among the shapes
    const std::string source = _path + "2.FCStd";
    std::ofstream(source, std::ios::binary) << "included";
    _boxes[2]->addDynamicProperty("App::PropertyFileIncluded", "Included");
    static_cast<App::PropertyFileIncluded*>(_boxes[2]->getPropertyByName("Included"))
        ->setValue(source.c_str());
    const auto serial = saved("0");
    expectSame(serial, saved("4"));
}

TEST_F(DocFileWorkersTest, textShapesStaySerial)
{
    auto group = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document"
    );
    group->SetBool("SaveBinaryBrep", false);
    const auto serial = saved("0");
    const auto workers = saved("4");
    group->RemoveBool("SaveBinaryBrep");
    EXPECT_EQ(_onWorkers, 0U);
    expectSame(serial, workers);
}

TEST_F(DocFileWorkersTest, repeatedSavesAgree)
{
    const auto file = saved("0");
    for (int i = 0; i < 10; ++i) {
        expectSame(file, saved("8"));
    }
}

TEST_F(DocFileWorkersTest, aMemberThatFailsOnAWorkerIsSavedSerially)
{
    std::vector<Member> members(20, Member(Member::None));
    EXPECT_EQ(saveMembers(_path, members, "0"), "");
    const auto expected = readZip(_path);
    ASSERT_EQ(expected.size(), 21U);

    members[7] = Member(Member::OnWorker);
    const auto before = Base::docFileWorkerMembersForTesting();
    EXPECT_EQ(saveMembers(_path, members, "4"), "");
    EXPECT_EQ(Base::docFileWorkerMembersForTesting() - before, 19U);
    expectSame(expected, readZip(_path));
}

TEST_F(DocFileWorkersTest, aMemberThatCannotBeSavedFailsTheSaveAsBefore)
{
    std::vector<Member> members(20, Member(Member::None));
    members[7] = Member(Member::Always);
    EXPECT_EQ(saveMembers(_path, members, "0"), "cannot be saved");
    EXPECT_EQ(saveMembers(_path, members, "4"), "cannot be saved");
}

TEST_F(DocFileWorkersTest, exportedObjectsAreTheSame)
{
    // Copy and paste, and the merging of a file: exportObjects() and MergeDocuments. Their shapes
    // are text (no "BinaryBrep"), so the serial code does them
    auto exported = [this](const char* threads) {
        Threads setting(threads);
        std::ostringstream stream;
        _doc->exportObjects(_doc->getObjects(), stream);
        return std::move(stream).str();
    };
    auto entries = [this](const std::string& data) {
        std::ofstream(_path, std::ios::binary) << data;
        return readZip(_path);
    };
    const auto data = exported("0");
    const auto before = Base::docFileWorkerMembersForTesting();
    const auto onWorkers = exported("4");
    expectSame(entries(data), entries(onWorkers));

    auto imported = [&data](const char* threads) {
        Threads setting(threads);
        auto* doc = App::GetApplication().newDocument("Merged");
        std::istringstream stream(data);
        App::MergeDocuments merge(doc);
        std::vector<std::string> result;
        Messages messages;
        for (auto* object : merge.importObjects(stream)) {
            std::ostringstream line;
            line << object->getNameInDocument();
            if (auto* part = freecad_cast<Part::Feature*>(object)) {
                const auto& shape = part->Shape.getShape();
                line << ' ' << shape.isNull() << ' ' << shape.getElementMapSize();
            }
            result.push_back(line.str());
        }
        result.push_back(messages.text());
        App::GetApplication().closeDocument(doc->getName());
        return result;
    };
    const auto serial = imported("0");
    EXPECT_GT(serial.size(), 10U);
    EXPECT_EQ(serial, imported("4"));
    EXPECT_EQ(Base::docFileWorkerMembersForTesting(), before);
}
