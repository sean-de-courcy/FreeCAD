// SPDX-License-Identifier: LGPL-2.1-or-later

// The members of a document's file saved and read on worker threads (ops#1303, fixes 6 and 7):
// every file, result, message and order is what the serial code gives.

#include <gtest/gtest.h>

#include <algorithm>
#include <atomic>
#include <cstring>
#include <fstream>
#include <functional>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include <BRep_Builder.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Iterator.hxx>

#include <zlib.h>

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

void append(std::string& data, unsigned long value, int count)
{
    for (int i = 0; i < count; ++i) {
        data += static_cast<char>(value >> (8 * i) & 0xFF);
    }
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

void writeZip(const std::string& path, const Entries& entries)
{
    std::string data;
    std::string directory;
    for (const auto& entry : entries) {
        std::string common;
        append(common, 20, 2);
        append(common, 0, 2);
        append(common, entry.method, 2);
        append(common, 0, 4);
        append(common, entry.crc, 4);
        append(common, entry.bytes.size(), 4);
        append(common, entry.size, 4);
        append(common, entry.name.size(), 2);
        append(common, 0, 2);
        append(directory, 0x02014b50, 4);
        append(directory, 20, 2);
        directory += common;
        append(directory, 0, 2);
        append(directory, 0, 2);
        append(directory, 0, 2);
        append(directory, 0, 4);
        append(directory, data.size(), 4);
        directory += entry.name;
        append(data, 0x04034b50, 4);
        data += common + entry.name + entry.bytes;
    }
    const auto start = data.size();
    data += directory;
    append(data, 0x06054b50, 4);
    append(data, 0, 4);
    append(data, entries.size(), 2);
    append(data, entries.size(), 2);
    append(data, directory.size(), 4);
    append(data, start, 4);
    append(data, 0, 2);
    std::ofstream(path, std::ios::binary) << data;
}

/// The entry with other content, stored without compression
void store(Entry& entry, const std::string& content)
{
    entry.method = 0;
    entry.size = content.size();
    entry.crc = crc32(0, reinterpret_cast<const Bytef*>(content.data()), content.size());
    entry.bytes = content;
}

std::string inflated(const Entry& entry)
{
    std::string text(entry.size, '\0');
    z_stream stream {};
    inflateInit2(&stream, -MAX_WBITS);
    stream.next_in = reinterpret_cast<Bytef*>(const_cast<char*>(entry.bytes.data()));
    stream.avail_in = entry.bytes.size();
    stream.next_out = reinterpret_cast<Bytef*>(text.data());
    stream.avail_out = text.size();
    inflate(&stream, Z_FINISH);
    inflateEnd(&stream);
    return text;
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

/// What an open gave
struct Opened
{
    std::size_t onWorkers = 0;
    std::string messages;
    std::vector<std::string> changes;  // the properties changed, in order
    std::vector<std::string> shapes;   // each object's shape and element map size
    Entries savedAgain;
};

/// Uses that much of the stack, and returns the frames it took
std::size_t useStack(std::size_t bytes)
{
    volatile char frame[4096];
    frame[0] = 1;
    frame[sizeof(frame) - 1] = 0;
    const std::size_t below = bytes > sizeof(frame) ? useStack(bytes - sizeof(frame)) : 0;
    return below + frame[0] + frame[sizeof(frame) - 1];
}

/// The compounds on the way to the innermost one
int nesting(TopoDS_Shape shape)
{
    int depth = 0;
    while (!shape.IsNull() && shape.ShapeType() == TopAbs_COMPOUND) {
        ++depth;
        shape = TopoDS_Iterator(shape).Value();
    }
    return depth;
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

    Opened opened(const char* threads)
    {
        Opened result;
        Threads setting(threads);
        const auto before = Base::docFileWorkerMembersForTesting();
        App::Document* doc = nullptr;
        {
            Messages messages;
            fastsignals::scoped_connection changed = App::GetApplication().signalChangedObject.connect(
                [&result](const App::DocumentObject& object, const App::Property& property) {
                    result.changes.push_back(
                        std::string(object.getNameInDocument()) + "." + property.getName()
                    );
                }
            );
            doc = App::GetApplication().openDocument(_path.c_str());
            result.messages = messages.text();
        }
        result.onWorkers = Base::docFileWorkerMembersForTesting() - before;
        for (auto* object : doc->getObjects()) {
            std::ostringstream line;
            line << object->getNameInDocument() << ' ' << object->isTouched() << object->isValid();
            if (auto* part = freecad_cast<Part::Feature*>(object)) {
                const auto& shape = part->Shape.getShape();
                line << ' ' << shape.isNull() << ' ' << shape.getElementMapSize() << ' '
                     << (!shape.isNull() && shape.getShape().Checked())
                     << part->Shape.isFromFile();
            }
            result.shapes.push_back(line.str());
        }
        doc->saveCopy((_path + "2.FCStd").c_str());
        result.savedAgain = readZip(_path + "2.FCStd");
        App::GetApplication().closeDocument(doc->getName());
        return result;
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

    /// Opens the file with and without workers, and checks that nothing differs
    Opened openedAlike()
    {
        auto serial = opened("0");
        auto workers = opened("4");
        EXPECT_EQ(serial.onWorkers, 0U);
        EXPECT_EQ(serial.messages, workers.messages);
        EXPECT_EQ(serial.changes, workers.changes);
        EXPECT_FALSE(serial.changes.empty());
        EXPECT_EQ(serial.shapes, workers.shapes);
        expectSame(serial.savedAgain, workers.savedAgain);
        return workers;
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

TEST_F(DocFileWorkersTest, aWorkerHasTheStackOfTheMainThread)
{
    // 6 MB of its 8: macOS gives a thread 512 KB if not asked, Windows 1 MB
    std::size_t frames = 0;
    Base::DocFileWorkers workers(1);
    const auto job = workers.submit([&frames] { frames = useStack(std::size_t(6) << 20); });
    EXPECT_TRUE(workers.wait(*job));
    EXPECT_EQ(frames, 1536U);
}

TEST_F(DocFileWorkersTest, eachOfRunOnWorkerThreadsHasTheStackOfTheMainThread)
{
    // ops#1526: Part.shapeDigests ran on std::threads, with macOS's 512 KB, and none of the work
    // runs on the calling thread, which has 1 MB on Windows
    constexpr std::size_t threads = 3;
    std::vector<std::size_t> frames(threads, 0);
    std::atomic<std::size_t> next {0};
    std::mutex mutex;
    std::vector<std::thread::id> ids;
    Base::runOnWorkerThreads(threads, [&] {
        const std::size_t i = next++;
        {
            std::lock_guard lock(mutex);
            ids.push_back(std::this_thread::get_id());
        }
        if (i < threads) {
            frames[i] = useStack(std::size_t(6) << 20);
        }
    });
    EXPECT_EQ(frames, std::vector<std::size_t>(threads, 1536U));
    ASSERT_EQ(ids.size(), threads);
    EXPECT_EQ(std::count(ids.begin(), ids.end(), std::this_thread::get_id()), 0);
    EXPECT_GE(Base::workerStackSize(), std::size_t(8) << 20);
}

TEST_F(DocFileWorkersTest, withoutThreadsTheCallerDoesTheWork)
{
    // As when the system refuses the threads or their stack
    bool ran = false;
    Base::DocFileWorkers workers(0);
    const auto job = workers.submit([&ran] { ran = true; });
    EXPECT_FALSE(workers.wait(*job));
    EXPECT_FALSE(ran);
}

TEST_F(DocFileWorkersTest, aDeeplyNestedCompoundIsSavedAndRead)
{
    // The writer calls itself once per level: a worker thread ran out of stack where the main
    // thread did not. Windows' main thread, with 1 MB, writes up to about 5700 levels
    constexpr int depth = 4000;
    BRep_Builder builder;
    const TopoDS_Shape box = _boxes[0]->Shape.getValue();
    TopoDS_Shape nested = box;
    for (int i = 0; i < depth; ++i) {
        TopoDS_Compound level;
        builder.MakeCompound(level);
        builder.Add(level, nested);
        builder.Add(level, box);
        nested = level;
    }
    for (int i = 0; i < 4; ++i) {
        _doc->addObject<Part::Feature>("Deep")->Shape.setValue(nested);
    }
    const auto serial = saved("0");
    const auto workers = saved("4");
    EXPECT_GE(_onWorkers, shapesWithContent(serial));
    expectSame(serial, workers);

    for (const char* threads : {"0", "4"}) {
        SCOPED_TRACE(threads);
        Threads setting(threads);
        auto* doc = App::GetApplication().openDocument(_path.c_str());
        int found = 0;
        for (auto* object : doc->getObjectsOfType<Part::Feature>()) {
            if (std::string(object->getNameInDocument()).starts_with("Deep")) {
                ++found;
                EXPECT_EQ(nesting(object->Shape.getValue()), depth);
            }
        }
        EXPECT_EQ(found, 4);
        App::GetApplication().closeDocument(doc->getName());
    }
}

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

TEST_F(DocFileWorkersTest, openGivesTheSameDocument)
{
    const auto file = saved("0");
    const auto result = openedAlike();
    // The empty ones too: a worker reads that they are empty
    EXPECT_EQ(result.onWorkers, std::ranges::count_if(file, isShape));
    EXPECT_EQ(result.messages, "|");
}

TEST_F(DocFileWorkersTest, storedEntriesAreRead)
{
    auto file = saved("0");
    for (auto& entry : file) {
        store(entry, inflated(entry));
    }
    writeZip(_path, file);
    const auto result = openedAlike();
    EXPECT_EQ(result.messages, "|");
}

TEST_F(DocFileWorkersTest, damagedShapesFailAsBefore)
{
    using Damage = std::function<void(Entry&)>;
    const std::vector<std::pair<const char*, Damage>> cases {
        {"cut", [](Entry& entry) { store(entry, inflated(entry).substr(0, entry.size / 2)); }},
        {"garbage", [](Entry& entry) { store(entry, std::string(5000, '\x5a')); }},
        {"cut stream", [](Entry& entry) { entry.bytes.resize(entry.bytes.size() / 2); }},
        {"wrong stream", [](Entry& entry) { entry.bytes[entry.bytes.size() / 3] ^= 0x55; }},
    };
    const auto file = saved("0");
    for (const auto& [name, damage] : cases) {
        SCOPED_TRACE(name);
        auto damaged = file;
        auto shape = std::ranges::find_if(damaged, [](const Entry& entry) {
            return isShape(entry) && entry.size > 5000;
        });
        ASSERT_NE(shape, damaged.end());
        damage(*shape);
        writeZip(_path, damaged);
        const auto result = openedAlike();
        EXPECT_NE(result.messages, "|");
    }
}

TEST_F(DocFileWorkersTest, missingAndUnknownFilesAreSkippedAsBefore)
{
    auto file = saved("0");
    auto shape = std::ranges::find_if(file, [](const Entry& entry) {
        return isShape(entry) && entry.size != 0;
    });
    ASSERT_NE(shape, file.end());
    Entry unknown = *shape;
    unknown.name = "Nobody.Shape.bin";
    *shape = unknown;
    writeZip(_path, file);
    openedAlike();
}

TEST_F(DocFileWorkersTest, aFileCutShortOpensAsBefore)
{
    saved("0");
    std::string data;
    {
        std::ifstream file(_path, std::ios::binary);
        data.assign(std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>());
    }
    std::ofstream(_path, std::ios::binary) << data.substr(0, data.size() * 2 / 3);
    openedAlike();
}

TEST_F(DocFileWorkersTest, otherFilesKeepTheirPlace)
{
    // A file only the serial code may write and read, among the shapes
    const std::string source = _path + "2.FCStd";
    std::ofstream(source, std::ios::binary) << "included";
    _boxes[2]->addDynamicProperty("App::PropertyFileIncluded", "Included");
    static_cast<App::PropertyFileIncluded*>(_boxes[2]->getPropertyByName("Included"))
        ->setValue(source.c_str());
    const auto serial = saved("0");
    expectSame(serial, saved("4"));
    openedAlike();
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
    openedAlike();
}

TEST_F(DocFileWorkersTest, repeatedSavesAndOpensAgree)
{
    const auto file = saved("0");
    const auto again = opened("0").savedAgain;
    for (int i = 0; i < 10; ++i) {
        expectSame(file, saved("8"));
        expectSame(again, opened("8").savedAgain);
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
