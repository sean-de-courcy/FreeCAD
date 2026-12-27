// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Jürgen Riegel <juergen.riegel@web.de>              *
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


#include <deque>
#include <functional>
#include <memory>
#include <optional>
#include <set>
#include <sstream>
#include <vector>
#include <string>

#include <limits>
#include <locale>
#include <iomanip>

#include "Writer.h"
#include "Base64.h"
#include "Base64Filter.h"
#include "Console.h"
#include "DocFileWorkers.h"
#include "Exception.h"
#include "FileInfo.h"
#include "Persistence.h"
#include "Stream.h"
#include "Tools.h"

#include <boost/iostreams/filtering_stream.hpp>
#include <zipios++/zipinputstream.h>

using namespace Base;

// boost iostream filter to escape ']]>' in text file saved into CDATA section.
// It does not check if the character is valid utf8 or not.
struct cdata_filter
{

    using char_type = char;
    using category = boost::iostreams::output_filter_tag;

    template<typename Device>
    inline bool put(Device& dev, char ch)
    {
        switch (state) {
            case 0:
            case 1:
                if (ch == ']') {
                    ++state;
                }
                else {
                    state = 0;
                }
                break;
            case 2:
                if (ch == '>') {
                    static const char escape[] = "]]><![CDATA[";
                    boost::iostreams::write(dev, escape, sizeof(escape) - 1);
                }
                state = 0;
                break;
        }
        return boost::iostreams::put(dev, ch);
    }

    int state = 0;
};

// ---------------------------------------------------------------------------
//  Writer: Constructors and Destructor
// ---------------------------------------------------------------------------

Writer::Writer()
{
    indBuf[0] = '\0';
}

Writer::~Writer() = default;

void Writer::clear()
{
    Stream().clear();
}

bool Writer::isGood() const
{
    return Stream().good();
}

bool Writer::hasFailed() const
{
    return Stream().fail();
}

bool Writer::isBad() const
{
    return Stream().bad();
}

bool Writer::isEof() const
{
    return Stream().eof();
}

std::ostream& Writer::beginCharStream(CharStreamFormat format)
{
    if (CharStream) {
        throw Base::RuntimeError("Writer::beginCharStream(): invalid state");
    }
    charStreamFormat = format;
    if (format == CharStreamFormat::Base64Encoded) {
        CharStream = create_base64_encoder(Stream(), Base::base64DefaultBufferSize);
    }
    else {
        Stream() << "<![CDATA[";
        CharStream = std::make_unique<boost::iostreams::filtering_ostream>();
        auto* filteredStream = dynamic_cast<boost::iostreams::filtering_ostream*>(CharStream.get());
        filteredStream->push(cdata_filter());
        filteredStream->push(Stream());
        *filteredStream << std::setprecision(std::numeric_limits<double>::digits10 + 1);
    }

    checkErrNo();

    return *CharStream;
}

std::ostream& Writer::endCharStream()
{
    if (CharStream) {
        CharStream.reset();
        if (charStreamFormat == CharStreamFormat::Raw) {
            Stream() << "]]>";
        }
    }

    checkErrNo();

    return Stream();
}

std::ostream& Writer::charStream()
{
    if (!CharStream) {
        throw Base::RuntimeError("Writer::endCharStream(): no current character stream");
    }
    return *CharStream;
}

void Writer::insertText(const std::string& str)
{
    beginCharStream() << str;
    endCharStream();
}

void Writer::insertAsciiFile(const char* FileName)
{
    Base::FileInfo fi(FileName);
    Base::ifstream from(fi);
    if (!from) {
        throw Base::FileException("Writer::insertAsciiFile() Could not open file!");
    }

    Stream() << "<![CDATA[";
    char ch {};
    while (from.get(ch)) {
        Stream().put(ch);
    }
    Stream() << "]]>" << std::endl;

    checkErrNo();
}

void Writer::insertBinFile(const char* FileName)
{
    Base::FileInfo fi(FileName);
    Base::ifstream from(fi, std::ios::in | std::ios::binary | std::ios::ate);
    if (!from) {
        throw Base::FileException("Writer::insertAsciiFile() Could not open file!");
    }

    Stream() << "<![CDATA[";
    std::ifstream::pos_type fileSize = from.tellg();
    from.seekg(0, std::ios::beg);
    std::vector<unsigned char> bytes(static_cast<size_t>(fileSize));
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast)
    from.read(reinterpret_cast<char*>(bytes.data()), fileSize);
    Stream() << Base::base64_encode(bytes.data(), static_cast<unsigned int>(fileSize));
    Stream() << "]]>" << std::endl;

    checkErrNo();
}

void Writer::setForceXML(bool on)
{
    forceXML = on;
}

bool Writer::isForceXML() const
{
    return forceXML;
}

void Writer::setFileVersion(int version)
{
    fileVersion = version;
}

int Writer::getFileVersion() const
{
    return fileVersion;
}

void Writer::setMode(const std::string& mode)
{
    Modes.insert(mode);
}

void Writer::setModes(const std::set<std::string>& modes)
{
    Modes = modes;
}

bool Writer::getMode(const std::string& mode) const
{
    std::set<std::string>::const_iterator it = Modes.find(mode);
    return (it != Modes.end());
}

std::set<std::string> Writer::getModes() const
{
    return Modes;
}

void Writer::clearMode(const std::string& mode)
{
    std::set<std::string>::iterator it = Modes.find(mode);
    if (it != Modes.end()) {
        Modes.erase(it);
    }
}

void Writer::clearModes()
{
    Modes.clear();
}

void Writer::addError(const std::string& msg)
{
    Errors.push_back(msg);
}

void Writer::checkErrNo()
{
    switch (errno) {
        case ENOSPC:  // No space left
        case EROFS:   // Read only
        case ENODEV:  // No such device
        case EACCES:  // Access denied
            addError(strerror(errno));
    }
}

bool Writer::hasErrors() const
{
    return (!Errors.empty());
}

void Writer::clearErrors()
{
    Errors.clear();
}

std::vector<std::string> Writer::getErrors() const
{
    return Errors;
}

std::string Writer::addFile(const char* Name, const Base::Persistence* Object)
{
    // always check isForceXML() before requesting a file!
    // assert(!isForceXML()); Changes introduced in 1.0 differ from LS3 (TNP), so this assertion is
    // not valid anymore.

    FileEntry temp;
    temp.FileName = Name ? Name : "";
    if (FileNameManager.containsName(temp.FileName)) {
        temp.FileName = FileNameManager.makeUniqueName(temp.FileName);
    }
    temp.Object = Object;

    FileList.push_back(temp);
    FileNameManager.addExactName(temp.FileName);

    // return the unique file name
    return temp.FileName;
}

void Writer::incInd()
{
    if (indent < 1020) {
        indBuf[indent] = ' ';
        indBuf[indent + 1] = ' ';
        indBuf[indent + 2] = ' ';
        indBuf[indent + 3] = ' ';
        indBuf[indent + 4] = '\0';
        indent += 4;
    }
}

void Writer::decInd()
{
    if (indent >= 4) {
        indent -= 4;
    }
    else {
        indent = 0;
    }
    indBuf[indent] = '\0';
}

void Writer::putNextEntry(const char* file, const char* obj)
{
    ObjectName = obj ? obj : file;
}

// ----------------------------------------------------------------------------

ZipWriter::ZipWriter(const char* FileName)
    : ZipStream(FileName)
{
    ZipStream.imbue(std::locale::classic());
    ZipStream.precision(std::numeric_limits<double>::digits10 + 1);
    ZipStream.setf(std::ios::fixed, std::ios::floatfield);
}

ZipWriter::ZipWriter(std::ostream& os)
    : ZipStream(os)
{
    ZipStream.imbue(std::locale::classic());
    ZipStream.precision(std::numeric_limits<double>::digits10 + 1);
    ZipStream.setf(std::ios::fixed, std::ios::floatfield);
}

void ZipWriter::putNextEntry(const char* file, const char* obj)
{
    Writer::putNextEntry(file, obj);

    ZipStream.putNextEntry(file);

    Writer::checkErrNo();
}

namespace
{

/// The writer an Ordered file is made with: its text stays in memory
class MemberWriter: public Writer
{
public:
    MemberWriter(const Writer& parent, const std::string& fileName)
        : parent(parent)
    {
        StrStream.copyfmt(parent.Stream());
        setModes(parent.getModes());
        setFileVersion(parent.getFileVersion());
        setForceXML(parent.isForceXML());
        ObjectName = fileName;
    }

    std::ostream& Stream() override
    {
        return StrStream;
    }
    const std::ostream& Stream() const override
    {
        return StrStream;
    }
    const Writer* fileWriter() const override
    {
        return parent.fileWriter();
    }
    void writeFiles() override
    {
        throw Base::RuntimeError("A member file cannot hold others");
    }
    std::string takeText()
    {
        if (!FileList.empty()) {
            writeFiles();
        }
        return std::move(StrStream).str();
    }

private:
    const Writer& parent;
    std::ostringstream StrStream;
};

/// One member's entry in the zip
struct DeflatedMember
{
    std::string bytes;
    zipios::uint32 crc = 0;
    zipios::uint32 size = 0;

    bool operator==(const DeflatedMember&) const = default;
};

using MemberSaver = std::function<void(std::ostream&)>;

/// Makes what the zip stream would have written for \a save: the same buffer class at the same
/// level, fed by a stream of the same format
DeflatedMember deflateMember(const MemberSaver& save, int level, const std::ios& format)
{
    std::ostringstream sink;
    DeflatedMember result;
    {
        zipios::DeflateOutputStreambuf deflater(sink.rdbuf());
        if (!deflater.init(level)) {
            throw Base::RuntimeError("Deflation failed");
        }
        std::ostream stream(&deflater);
        stream.copyfmt(format);
        save(stream);
        if (!stream || !deflater.closeStream()) {
            throw Base::RuntimeError("Deflation failed");
        }
        result.crc = deflater.getCrc32();
        result.size = deflater.getCount();
    }
    result.bytes = std::move(sink).str();
    return result;
}

/// A member on its way through the workers
struct PendingMember
{
    MemberSaver save;
    std::unique_ptr<std::ios> format;
    DeflatedMember result;
    std::size_t textSize = 0;
    bool compare = false;
};

}  // namespace

void ZipWriter::writeFile(const FileEntry& entry)
{
    putNextEntry(entry.FileName.c_str());
    indent = 0;
    indBuf[0] = 0;
    entry.Object->SaveDocFile(*this);
}

void ZipWriter::writeFiles()
{
    const auto setting = DocFileWorkers::setting();
    if (setting.threads != 0) {
        std::size_t parallel = 0;
        for (const auto& entry : FileList) {
            if (entry.Object->docFileMode(entry.FileName) == DocFileMode::Parallel
                && ++parallel == DocFileWorkers::MinMembers) {
                writeFilesOnWorkers(setting.threads, setting.verify);
                return;
            }
        }
    }

    // use a while loop because it is possible that while
    // processing the files new ones can be added
    size_t index = 0;
    while (index < FileList.size()) {
        FileEntry entry = FileList[index];
        writeFile(entry);
        index++;
    }
}

void ZipWriter::writeFilesOnWorkers(unsigned threads, bool verify)
{
    struct Pending
    {
        FileEntry entry;
        std::shared_ptr<PendingMember> member;  // none: an empty file
        DocFileWorkers::JobPtr job;
    };
    // Outlives the workers, so that what the jobs hold is destroyed on this thread
    std::deque<Pending> pending;
    DocFileWorkers workers(threads);
    std::optional<DeflatedMember> emptyMember;

    auto put = [this](const std::string& name, const DeflatedMember& member) {
        Writer::putNextEntry(name.c_str());
        ZipStream.putRawEntry(name, member.crc, member.size, member.bytes);
        Writer::checkErrNo();
    };
    auto writeFront = [&] {
        Pending front = std::move(pending.front());
        pending.pop_front();
        if (!front.member) {
            if (!emptyMember) {
                emptyMember = deflateMember([](std::ostream&) {}, compressionLevel, ZipStream);
            }
            put(front.entry.FileName, *emptyMember);
            return;
        }
        if (!workers.wait(*front.job)) {
            // With today's serial code, which reports what is wrong
            writeFile(front.entry);
            return;
        }
        const auto& member = *front.member;
        if (member.compare
            && deflateMember(member.save, compressionLevel, *member.format) != member.result) {
            Base::Console().error(
                "Saving on worker threads: %s differs\n",
                front.entry.FileName.c_str()
            );
        }
        put(front.entry.FileName, member.result);
    };
    auto tooMuchPending = [&] {
        if (pending.size() > DocFileWorkers::MaxPending) {
            return true;
        }
        std::size_t bytes = 0;
        for (const auto& it : pending) {
            if (it.member) {
                bytes += it.member->textSize;
                if (workers.isDone(*it.job)) {
                    bytes += it.member->result.bytes.size();
                }
            }
        }
        return bytes > DocFileWorkers::MaxPendingBytes;
    };

    // The files can become more meanwhile (a Barrier's)
    for (std::size_t index = 0; index < FileList.size(); ++index) {
        const FileEntry entry = FileList[index];
        const DocFileMode mode = entry.Object->docFileMode(entry.FileName);
        if (mode == DocFileMode::Barrier) {
            while (!pending.empty()) {
                writeFront();
            }
            writeFile(entry);
            continue;
        }

        Pending next {entry, nullptr, nullptr};
        MemberSaver save;
        std::size_t textSize = 0;
        if (mode == DocFileMode::Parallel) {
            save = entry.Object->docFileSaver();
        }
        else {
            MemberWriter writer(*this, entry.FileName);
            entry.Object->SaveDocFile(writer);
            for (const auto& error : writer.getErrors()) {
                addError(error);
            }
            auto text = std::make_shared<const std::string>(writer.takeText());
            textSize = text->size();
            if (textSize != 0) {
                save = [text](std::ostream& stream) {
                    stream.write(text->data(), static_cast<std::streamsize>(text->size()));
                };
            }
        }
        if (save) {
            next.member = std::make_shared<PendingMember>();
            auto& member = *next.member;
            member.save = std::move(save);
            member.format = std::make_unique<std::ios>(nullptr);
            member.format->copyfmt(ZipStream);
            member.textSize = textSize;
            member.compare = verify && mode == DocFileMode::Parallel;
        }
        // Kept before a worker can use it
        pending.push_back(std::move(next));
        if (pending.back().member) {
            auto& member = *pending.back().member;
            pending.back().job = workers.submit([&member, level = compressionLevel] {
                member.result = deflateMember(member.save, level, *member.format);
            });
        }

        while (!pending.empty()
               && (tooMuchPending() || !pending.front().job
                   || workers.isDone(*pending.front().job))) {
            writeFront();
        }
    }
    while (!pending.empty()) {
        writeFront();
    }
}

ZipWriter::~ZipWriter()
{
    ZipStream.close();
}

// ----------------------------------------------------------------------------

FileWriter::FileWriter(const char* DirName)
    : DirName(DirName)
{}

FileWriter::~FileWriter() = default;

void FileWriter::putNextEntry(const char* file, const char* obj)
{
    Writer::putNextEntry(file, obj);

    std::string fileName = DirName + "/" + file;
    this->FileStream.open(fileName.c_str(), std::ios::out | std::ios::binary);

    Writer::checkErrNo();
}

bool FileWriter::shouldWrite(const std::string& /*name*/, const Base::Persistence* /*obj*/) const
{
    return true;
}

void FileWriter::writeFiles()
{
    // use a while loop because it is possible that while
    // processing the files new ones can be added
    size_t index = 0;
    this->FileStream.close();
    while (index < FileList.size()) {
        FileEntry entry = FileList[index];

        if (shouldWrite(entry.FileName, entry.Object)) {
            std::string filePath = entry.FileName;
            std::string::size_type pos = 0;
            while ((pos = filePath.find('/', pos)) != std::string::npos) {
                std::string dirName = DirName + "/" + filePath.substr(0, pos);
                pos++;
                Base::FileInfo fi(dirName);
                fi.createDirectory();
            }

            putNextEntry(entry.FileName.c_str());
            indent = 0;
            indBuf[0] = 0;
            entry.Object->SaveDocFile(*this);
            this->FileStream.close();
        }

        index++;
    }

    Writer::checkErrNo();
}
