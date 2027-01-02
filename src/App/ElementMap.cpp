// SPDX-License-Identifier: LGPL-2.1-or-later

#include "IndexedName.h"
#include "MappedName.h"
#include <exception>
#include <unordered_map>
#ifndef FC_DEBUG
#include <random>
#endif

#include "ElementMap.h"
#include "ElementMapOrder.h"
#include "ElementNamingUtils.h"
#include "ElementSolver.h"
#include "NameTable.h"

#include <algorithm>
#include <cctype>
#include <charconv>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string_view>

#include "App/Application.h"
#include "Base/Console.h"
#include "Document.h"
#include "DocumentObject.h"
#include <Base/Profiler.h>

#include <boost/algorithm/string/classification.hpp>
#include <boost/algorithm/string/predicate.hpp>
#include <boost/algorithm/string/split.hpp>
#include <boost/io/ios_state.hpp>


FC_LOG_LEVEL_INIT("ElementMap", true, 2);  // NOLINT

namespace Data
{

namespace
{

// UnsortedElementMapScope's count on this thread
thread_local int unsortedScopes = 0;

// ElementMapListScope's lists on this thread (ops#1564): by map, each kept alive by its entry so
// that no other map takes its address meanwhile
struct ListedMap
{
    std::shared_ptr<const ElementMap> map;
    std::size_t names = 0;
    qsizetype children = 0;
    std::vector<MappedElement> list;
};
struct ListScopes
{
    int depth = 0;
    std::unordered_map<const ElementMap*, ListedMap> lists;
};
thread_local ListScopes listScopes;

// A V2 name in a map's form (NameTable.h, ops#6): interned in an interned map, full in a plain
// one. A full, interned or mixed name of one content gives the same string.
MappedName toMapForm(const MappedName& name, bool interned)
{
    if (interned) {
        std::string text = name.toString();
        std::string form = NameTable::instance().toInterned(text);
        return form == text ? name : MappedName(form);
    }
    if (name.find(std::string(1, NameTable::Marker)) < 0) {
        return name;
    }
    return MappedName(NameTable::instance().toPlain(name.toString()));
}

// The name with its last section's tag set to newTag, if that tag is 0 (not yet tagged); else a
// null name. A full name is decoded and encoded again as a whole.
MappedName retagFull(const MappedName& name, long newTag)
{
    const DecodedMappedName& cachedName = name.getDecodedMappedName();
    if (cachedName.empty() || cachedName.back().iterationTag != "0") {
        return {};
    }
    // Retag a copy: the decoding is shared by every name with this string
    DecodedMappedName decodedName = cachedName;
    decodedName.back().iterationTag = std::to_string(newTag);
    return MappedName(MappedName::makeEncodedName(decodedName));
}

// As retagFull, for an interned name: only the last section is encoded again, so the prefix
// `~<ID>` and the embedded `~<ID>`s are kept as they are.
MappedName retagInterned(const MappedName& name, long newTag)
{
    std::string text = name.toString();
    std::size_t bar = NameTable::lastTopLevelBar(text);
    std::size_t start = bar == std::string::npos ? 0 : bar + 1;
    const DecodedMappedName& lastSection =
        MappedName::getDecodedMappedName(text.substr(start));
    if (lastSection.size() != 1 || lastSection.back().iterationTag != "0") {
        return {};
    }
    DecodedMappedSection section = lastSection.back();
    section.iterationTag = std::to_string(newTag);
    std::string retagged = text.substr(0, start) + MappedName::makeEncodedSection(section);
    return MappedName(NameTable::instance().toInterned(retagged));
}

// A name read from a file, as the load's remap reads it (NameRemap, ops#6).
// Returns true if it changed. A name the remap drops (a newer naming format) is kept here: it
// counts it, and ComplexGeoData drops the whole map.
bool remapName(NameRemap& remap, std::string& text)
{
    return remap.remapMapName(text) == NameRemap::MapName::Changed;
}

// Writes \a size bytes at \a data of a map's text: through \a fileForm, references in the file's
// form (`~<index>`, ops#6 T2), \a next being the byte that follows in the name.
void writeMapText(std::ostream& stream,
                  const NameRefCollector* fileForm,
                  const char* data,
                  qsizetype size,
                  char next,
                  std::string& buffer)
{
    std::string_view text(data, static_cast<std::size_t>(size));
    if (!fileForm || text.find(NameTable::Marker) == std::string_view::npos) {
        stream.write(data, size);
        return;
    }
    buffer.clear();
    fileForm->appendFileForm(buffer, text, next);
    stream.write(buffer.data(), static_cast<std::streamsize>(buffer.size()));
}

}  // namespace

UnsortedElementMapScope::UnsortedElementMapScope()
{
    ++unsortedScopes;
}

UnsortedElementMapScope::~UnsortedElementMapScope()
{
    --unsortedScopes;
}

bool UnsortedElementMapScope::active()
{
    return unsortedScopes > 0;
}

ElementMapListScope::ElementMapListScope()
{
    ++listScopes.depth;
}

ElementMapListScope::~ElementMapListScope()
{
    if (--listScopes.depth == 0) {
        listScopes.lists.clear();
    }
}

ElementMapListPause::ElementMapListPause()
    : depth(listScopes.depth)
{
    listScopes.depth = 0;
    listScopes.lists.clear();
}

ElementMapListPause::~ElementMapListPause()
{
    listScopes.depth = depth;
    listScopes.lists.clear();
}


// Because the existence of hierarchical element maps, for the same document
// we may store an element map more than once in multiple objects. And because
// we may want to support partial loading, we choose to tolerate such redundancy
// for now.
//
// In order to not waste memory space when the file is loaded, we use the
// following map to assign a one-time id for each unique element map.  The
// id will be saved together with the element map.
//
// Restoring reads the id back but loads every map: a cache of restored maps by
// id was never filled, so it is gone (ops#97). Sharing them on restore would
// need it filled, and cleared per file, as it was meant to be.
//
// TODO: Note that the same redundancy can be found when saving OCC shapes,
// because we currently save shapes for each object separately. After restoring,
// any shape sharing is lost. But again, we do want to keep separate shape files
// because of partial loading. The same technique used here can be applied to
// restore shape sharing.
static std::unordered_map<const ElementMap*, unsigned> _elementMapToId;


void ElementMap::init()
{
    ZoneScoped;

    static bool inited;
    if (!inited) {
        inited = true;
        ::App::GetApplication().signalStartSaveDocument.connect(
            [](const ::App::Document&, const std::string&) {
                _elementMapToId.clear();
            });
        ::App::GetApplication().signalFinishSaveDocument.connect(
            [](const ::App::Document&, const std::string&) {
                _elementMapToId.clear();
            });
    }
}

ElementMap::ElementMap()
{
    init();
}


void ElementMap::beforeSave(const ::App::StringHasherRef& hasherRef) const
{
    unsigned& id = _elementMapToId[this];
    if (id == 0U) {
        id = _elementMapToId.size();
    }
    this->_id = id;

    // The references in the names a document saves (ops#6): its file must hold their entries
    auto* collector = NameRefCollector::active();
    auto collect = [collector](const MappedName& name) {
        const QByteArray& data = name.dataBytes();
        const QByteArray& postfix = name.postfixBytes();
        if (data.contains(NameTable::Marker) || postfix.contains(NameTable::Marker)) {
            collector->add(name.toString());  // whole: a reference may span data and postfix
        }
    };

    if (collector) {
        for (const auto& [element, aliases] : this->aliasNames) {
            for (const MappedName& alias : aliases) {
                collect(alias);
            }
        }
    }

    for (auto& indexedName : this->indexedNames) {
        for (const MappedNameRef& mappedName : indexedName.second.names) {
            for (const MappedNameRef* ref = &mappedName; ref; ref = ref->next.get()) {
                if (collector) {
                    collect(ref->name);
                }
                for (const ::App::StringIDRef& sid : ref->sids) {
                    if (sid.isFromSameHasher(hasherRef)) {
                        sid.mark();
                    }
                }
            }
        }
        for (auto& childPair : indexedName.second.children) {
            if (collector) {
                collector->add(std::string_view(childPair.second.postfix.constData(),
                                                childPair.second.postfix.size()));
            }
            if (childPair.second.elementMap) {
                childPair.second.elementMap->beforeSave(hasherRef);
            }
            for (auto& sid : childPair.second.sids) {
                if (sid.isFromSameHasher(hasherRef)) {
                    sid.mark();
                }
            }
        }
    }
}

void ElementMap::save(std::ostream& stream,
                      int index,
                      const std::map<const ElementMap*, int>& childMapSet,
                      const std::map<QByteArray, int>& postfixMap) const
{
    stream << "\nElementMap " << index << ' ' << this->_id << ' ' << this->indexedNames.size()
           << '\n';

    // A document's save writes the references in its maps as indices into its table (ops#6 T2)
    const NameRefCollector* fileForm = NameRefCollector::fileForm();
    std::string buffer;

    for (auto& indexedName : this->indexedNames) {
        stream << '\n' << indexedName.first << '\n';

        stream << "\nChildCount " << indexedName.second.children.size() << '\n';
        for (auto& vv : indexedName.second.children) {
            auto& child = vv.second;
            int mapIndex = 0;
            if (child.elementMap) {
                auto it = childMapSet.find(child.elementMap.get());
                if (it == childMapSet.end() || it->second == 0) {
                    FC_ERR("Invalid child element map");  // NOLINT
                }
                else {
                    mapIndex = it->second;
                }
            }
            stream << child.indexedName.getIndex() << ' ' << child.offset << ' ' << child.count
                   << ' ' << child.tag << ' ' << mapIndex << ' ';
            writeMapText(stream,
                         fileForm,
                         child.postfix.constData(),
                         child.postfix.size(),
                         '\0',
                         buffer);
            stream << ' ' << '0';
            for (auto& sid : child.sids) {
                if (sid.isMarked()) {
                    stream << '.' << sid.value();
                }
            }
            stream << '\n';
        }

        stream << "\nNameCount " << indexedName.second.names.size() << '\n';
        if (indexedName.second.names.empty()) {
            continue;
        }

        boost::io::ios_flags_saver ifs(stream);
        stream << std::hex;

        for (auto& dequeueOfMappedNameRef : indexedName.second.names) {
            for (auto ref = &dequeueOfMappedNameRef; ref; ref = ref->next.get()) {
                if (!ref->name) {
                    break;
                }

                ::App::StringID::IndexID prefixID {};
                prefixID.id = 0;
                IndexedName idx(ref->name.dataBytes());
                bool printName = true;
                if (idx) {
                    auto key = QByteArray::fromRawData(idx.getType(),
                                                       static_cast<int>(qstrlen(idx.getType())));
                    auto it = postfixMap.find(key);
                    if (it != postfixMap.end()) {
                        stream << ':' << it->second << '.' << idx.getIndex();
                        printName = false;
                    }
                }
                else {
                    prefixID = ::App::StringID::fromString(ref->name.dataBytes());
                    if (prefixID.id != 0) {
                        for (auto& sid : ref->sids) {
                            if (sid.isMarked() && sid.value() == prefixID.id) {
                                stream << '$';
                                stream.write(ref->name.dataBytes().constData(),
                                             ref->name.dataBytes().size());
                                printName = false;
                                break;
                            }
                        }
                        if (printName) {
                            prefixID.id = 0;
                        }
                    }
                }
                const QByteArray& postfix = ref->name.postfixBytes();
                if (printName) {
                    stream << ';';
                    writeMapText(stream,
                                 fileForm,
                                 ref->name.dataBytes().constData(),
                                 ref->name.dataBytes().size(),
                                 postfix.isEmpty() ? '\0' : postfix.front(),
                                 buffer);
                }

                if (postfix.isEmpty()) {
                    stream << ".0";
                }
                else {
                    auto it = postfixMap.find(postfix);
                    assert(it != postfixMap.end());
                    stream << '.' << it->second;
                }
                for (auto& sid : ref->sids) {
                    if (sid.isMarked() && sid.value() != prefixID.id) {
                        stream << '.' << sid.value();
                    }
                }

                stream << ' ';
            }
            stream << "0\n";
        }
    }
    stream << "\nEndMap\n";
}

void ElementMap::save(std::ostream& stream) const
{
    std::map<const ElementMap*, int> childMapSet;
    std::vector<const ElementMap*> childMaps;
    std::map<QByteArray, int> postfixMap;
    std::vector<QByteArray> postfixes;

    collectChildMaps(childMapSet, childMaps, postfixMap, postfixes);

    const NameRefCollector* fileForm = NameRefCollector::fileForm();
    std::string buffer;
    stream << this->_id << " PostfixCount " << postfixes.size() << '\n';
    for (auto& postfix : postfixes) {
        writeMapText(stream, fileForm, postfix.constData(), postfix.size(), '\0', buffer);
        stream << '\n';
    }
    int index = 0;
    stream << "\nMapCount " << childMaps.size() << '\n';
    for (auto& elementMap : childMaps) {
        elementMap->save(stream, ++index, childMapSet, postfixMap);
    }
    saveAliases(stream, childMaps);
}

void ElementMap::saveAliases(std::ostream& stream, const std::vector<const ElementMap*>& maps)
{
    std::size_t count = 0;
    for (const ElementMap* map : maps) {
        for (const auto& [element, aliases] : map->aliasNames) {
            count += aliases.size();
        }
    }
    if (count == 0) {
        return;
    }
    // After the maps, where a build without aliases has stopped reading: it drops them only
    const NameRefCollector* fileForm = NameRefCollector::fileForm();
    std::string buffer;
    stream << "\nAliasCount " << count << '\n';
    for (std::size_t i = 0; i < maps.size(); ++i) {
        for (const auto& [element, aliases] : maps[i]->aliasNames) {
            for (const MappedName& alias : aliases) {
                const std::string text = alias.toString();
                stream << i << ' ' << element.toString() << ' ';
                writeMapText(stream, fileForm, text.data(), static_cast<qsizetype>(text.size()), '\0', buffer);
                stream << '\n';
            }
        }
    }
}

void ElementMap::restoreAliases(std::istream& stream, const std::vector<ElementMap*>& maps)
{
    // Nothing is read past the maps but white space, unless the aliases follow
    if (!stream.good()) {
        return;
    }
    stream >> std::ws;
    if (!stream.good() || stream.peek() != 'A') {
        return;
    }
    std::string tmp;
    std::size_t count = 0;
    if (!(stream >> tmp >> count) || tmp != "AliasCount") {
        FC_THROWM(Base::RuntimeError, "Invalid element map aliases");  // NOLINT
    }
    NameRemap* remap = NameRemap::active();
    for (std::size_t i = 0; i < count; ++i) {
        std::size_t map = 0;
        std::string element;
        if (!(stream >> map >> element >> tmp) || map >= maps.size()) {
            FC_THROWM(Base::RuntimeError, "Invalid element map alias");  // NOLINT
        }
        if (remap) {
            remap->fromFileForm(tmp);
            if (tmp.find(NameTable::Marker) != std::string::npos) {
                remapName(*remap, tmp);
            }
        }
        const IndexedName index(element.c_str());
        if (!index) {
            FC_THROWM(Base::RuntimeError, "Invalid element map alias");  // NOLINT
        }
        maps[map]->aliasNames[index].emplace_back(tmp);
    }
}

void ElementMap::addAlias(const IndexedName& element, const MappedName& alias)
{
    if (!element || !alias) {
        return;
    }
    const MappedName form = toMapForm(alias, interned);
    auto& aliases = aliasNames[element];
    if (std::find(aliases.begin(), aliases.end(), form) == aliases.end()) {
        aliases.push_back(form);
    }
}

std::vector<MappedName> ElementMap::findAliases(const IndexedName& element) const
{
    std::vector<MappedName> res;
    if (!element) {
        return res;
    }
    if (auto it = aliasNames.find(element); it != aliasNames.end()) {
        res = it->second;
    }
    auto type = indexedNames.find(element.getType());
    if (type == indexedNames.end()) {
        return res;
    }
    auto it = type->second.children.upper_bound(element.getIndex());
    if (it != type->second.children.end() && it->second.elementMap
        && it->second.indexedName.getIndex() + it->second.offset <= element.getIndex()) {
        const auto& child = it->second;
        for (MappedName& alias : child.elementMap->findAliases(
                 IndexedName(element.getType(), element.getIndex() - child.offset))) {
            alias += child.postfix;
            res.push_back(alias);
        }
    }
    return res;
}

std::vector<IndexedName> ElementMap::aliasedElements() const
{
    std::set<IndexedName> found;
    for (const auto& [element, aliases] : aliasNames) {
        found.insert(element);
    }
    for (const auto& [type, elements] : indexedNames) {
        for (const auto& [end, child] : elements.children) {
            if (!child.elementMap) {
                continue;
            }
            for (const IndexedName& element : child.elementMap->aliasedElements()) {
                const int first = child.indexedName.getIndex();
                if (std::strcmp(element.getType(), type) == 0 && element.getIndex() >= first
                    && element.getIndex() < first + child.count) {
                    found.insert(
                        IndexedName::fromConst(element.getType(), element.getIndex() + child.offset)
                    );
                }
            }
        }
    }
    return {found.begin(), found.end()};
}

ElementMapPtr ElementMap::restore(::App::StringHasherRef hasherRef, std::istream& stream)
{
    const char* msg = "Invalid element map";

    unsigned id = 0;
    int count = 0;
    std::string tmp;
    if (!(stream >> id >> tmp >> count) || tmp != "PostfixCount") {
        FC_THROWM(Base::RuntimeError, msg);  // NOLINT
    }

    std::vector<std::string> postfixes;
    postfixes.reserve(count);
    NameRemap* remap = NameRemap::active();
    for (int i = 0; i < count; ++i) {
        postfixes.emplace_back();
        stream >> postfixes.back();
        if (remap) {
            remap->fromFileForm(postfixes.back());  // a postfix ends its name (ops#6 T2)
        }
    }

    std::vector<ElementMapPtr> childMaps;
    count = 0;
    constexpr int practicalMaximum {(1 << 30) / sizeof(ElementMapPtr)};  // a 1GB child map vector: almost certainly a bug
    if (!(stream >> tmp >> count) || tmp != "MapCount" || count == 0 || count > practicalMaximum) {
        FC_THROWM(Base::RuntimeError, msg);  // NOLINT
    }
    childMaps.reserve(count - 1);
    for (int i = 0; i < count - 1; ++i) {
        childMaps.push_back(
            std::make_shared<ElementMap>()->restore(hasherRef, stream, childMaps, postfixes));
    }

    ElementMapPtr restored = restore(hasherRef, stream, childMaps, postfixes);
    std::vector<ElementMap*> maps;
    for (const ElementMapPtr& map : childMaps) {
        maps.push_back(map.get());
    }
    maps.push_back(restored.get());
    restoreAliases(stream, maps);
    return restored;
}

ElementMapPtr ElementMap::restore(::App::StringHasherRef hasherRef,
                                  std::istream& stream,
                                  std::vector<ElementMapPtr>& childMaps,
                                  const std::vector<std::string>& postfixes)
{
    const char* msg = "Invalid element map";
    const int hexBase {16};
    const int decBase {10};
    std::string tmp;
    int index = 0;
    int typeCount = 0;
    unsigned id = 0;
    if (!(stream >> tmp >> index >> id >> typeCount) || tmp != "ElementMap") {
        FC_THROWM(Base::RuntimeError, msg);  // NOLINT
    }
    constexpr int maxTypeCount(1000);
    if (typeCount < 0 || typeCount > maxTypeCount) {
        FC_THROWM(Base::RuntimeError, "Bad type count in element map, ignoring map");  // NOLINT
    }

    const char* hasherWarn = nullptr;
    const char* hasherIDWarn = nullptr;
    const char* postfixWarn = nullptr;
    const char* childSIDWarn = nullptr;
    std::vector<std::string> tokens;
    // The references to interned names mean what the file's name table says (ops#6)
    NameRemap* remap = NameRemap::active();
    // The first byte of the postfix a name token's postfix index gives, or none
    auto firstOfPostfix = [&postfixes](const std::string& token) {
        long postfixIndex = strtol(token.c_str(), nullptr, hexBase);
        if (postfixIndex <= 0 || postfixIndex > static_cast<long>(postfixes.size())
            || postfixes[postfixIndex - 1].empty()) {
            return '\0';
        }
        return postfixes[postfixIndex - 1].front();
    };

    for (int i = 0; i < typeCount; ++i) {
        int outerCount = 0;
        if (!(stream >> tmp)) {
            FC_THROWM(Base::RuntimeError, "missing element type");  // NOLINT
        }
        IndexedName idx(tmp.c_str(), 1);

        if (!(stream >> tmp >> outerCount) || tmp != "ChildCount") {
            FC_THROWM(Base::RuntimeError, "missing element child count");  // NOLINT
        }

        auto& indices = this->indexedNames[idx.getType()];
        for (int j = 0; j < outerCount; ++j) {
            int cIndex = 0;
            int offset = 0;
            int count = 0;
            long tag = 0;
            int mapIndex = 0;
            if (!(stream >> cIndex >> offset >> count >> tag >> mapIndex >> tmp)) {
                FC_THROWM(Base::RuntimeError, "Invalid element child");  // NOLINT
            }
            if (cIndex < 0) {
                FC_THROWM(Base::RuntimeError, "Invalid element child index");  // NOLINT
            }
            if (offset < 0) {
                FC_THROWM(Base::RuntimeError, "Invalid element child offset");  // NOLINT
            }
            if (mapIndex >= index || mapIndex < 0 || mapIndex > (int)childMaps.size()) {
                FC_THROWM(Base::RuntimeError, "Invalid element child map index");  // NOLINT
            }
            auto& child = indices.children[cIndex + offset + count];
            child.indexedName = IndexedName::fromConst(idx.getType(), cIndex);
            child.offset = offset;
            child.count = count;
            child.tag = tag;
            if (mapIndex > 0) {
                child.elementMap = childMaps[mapIndex - 1];
            }
            else {
                child.elementMap = nullptr;
            }
            if (remap) {
                remap->fromFileForm(tmp);
                remap->remapSubName(tmp);  // a postfix isn't a name: rewritten as text
            }
            child.postfix = tmp.c_str();
            this->childElements[child.postfix].childMap = &child;
            this->childElementSize += child.count;

            if (!(stream >> tmp)) {
                FC_THROWM(Base::RuntimeError, "Invalid element child string id");  // NOLINT
            }

            tokens.clear();
            boost::split(tokens, tmp, boost::is_any_of("."));
            if (tokens.size() > 1) {
                child.sids.reserve(static_cast<int>(tokens.size()) - 1);
                for (unsigned k = 1; k < tokens.size(); ++k) {
                    // The element child string ID is saved as decimal
                    // instead of hex by accident. To simplify maintenance
                    // of backward compatibility, it is not corrected, and
                    // just restored as decimal here.
                    long childID = strtol(tokens[k].c_str(), nullptr, decBase);
                    auto sid = hasherRef->getID(childID);
                    if (!sid) {
                        childSIDWarn = "Missing element child string id";
                    }
                    else {
                        child.sids.push_back(sid);
                    }
                }
            }
        }

        if (!(stream >> tmp >> outerCount) || tmp != "NameCount") {
            FC_THROWM(Base::RuntimeError, "missing element name outerCount");  // NOLINT
        }

        boost::io::ios_flags_saver ifs(stream);
        stream >> std::hex;

        indices.names.resize(outerCount);
        for (int j = 0; j < outerCount; ++j) {
            idx.setIndex(j);
            auto* ref = &indices.names[j];
            int innerCount = 0;
            while (true) {
                if (!(stream >> tmp)) {
                    FC_THROWM(Base::RuntimeError, "Failed to read element name");  // NOLINT
                }
                if (tmp == "0") {
                    break;
                }
                if (innerCount++ != 0) {
                    ref->next = std::make_unique<MappedNameRef>();
                    ref = ref->next.get();
                }
                tokens.clear();
                boost::split(tokens, tmp, boost::is_any_of("."));
                if (tokens.size() < 2) {
                    FC_THROWM(Base::RuntimeError, "Invalid element entry");  // NOLINT
                }

                int offset = 1;
                ::App::StringID::IndexID prefixID {};
                prefixID.id = 0;

                switch (tokens[0][0]) {
                    case ':': {
                        if (tokens.size() < 3) {
                            FC_THROWM(Base::RuntimeError, "Invalid element entry");  // NOLINT
                        }
                        ++offset;
                        long elementNameIndex = strtol(tokens[0].c_str() + 1, nullptr, hexBase);
                        if (elementNameIndex <= 0 || elementNameIndex > (int)postfixes.size()) {
                            FC_THROWM(Base::RuntimeError, "Invalid element name index");  // NOLINT
                        }
                        long elementIndex = strtol(tokens[1].c_str(), nullptr, hexBase);
                        ref->name = MappedName(
                            IndexedName::fromConst(postfixes[elementNameIndex - 1].c_str(),
                                                   static_cast<int>(elementIndex)));
                        break;
                    }
                    case '$':
                        ref->name = MappedName(tokens[0].c_str() + 1);
                        prefixID = ::App::StringID::fromString(ref->name.dataBytes());
                        break;
                    case ';':
                        if (remap && tokens[0].find(NameTable::Marker) != std::string::npos) {
                            // The references in file form (ops#6 T2), followed by the postfix
                            remap->fromFileForm(tokens[0], firstOfPostfix(tokens[offset]));
                        }
                        ref->name = MappedName(tokens[0].c_str() + 1);
                        break;
                    default:
                        FC_THROWM(Base::RuntimeError, "Invalid element name marker");  // NOLINT
                }

                if (tokens[offset] != "0") {
                    long postfixIndex = strtol(tokens[offset].c_str(), nullptr, hexBase);
                    if (postfixIndex <= 0 || postfixIndex > (int)postfixes.size()) {
                        postfixWarn = "Invalid element postfix index";
                    }
                    else {
                        ref->name += postfixes[postfixIndex - 1];
                    }
                }

                if (remap && (ref->name.dataBytes().contains(NameTable::Marker)
                              || ref->name.postfixBytes().contains(NameTable::Marker))) {
                    std::string text = ref->name.toString();
                    if (remapName(*remap, text)) {
                        ref->name = MappedName(text);
                    }
                }

                this->mappedNames.emplace(ref->name, idx);

                if (!hasherRef) {
                    if (offset + 1 < (int)tokens.size()) {
                        hasherWarn = "No hasherRef";
                    }
                    continue;
                }

                ref->sids.reserve((tokens.size() - offset - 1 + prefixID.id) != 0U ? 1 : 0);
                if (prefixID.id != 0) {
                    auto sid = hasherRef->getID(prefixID.id);
                    if (!sid) {
                        hasherIDWarn = "Missing element name prefix id";
                    }
                    else {
                        ref->sids.push_back(sid);
                    }
                }
                for (int l = offset + 1; l < (int)tokens.size(); ++l) {
                    long readID = strtol(tokens[l].c_str(), nullptr, hexBase);
                    auto sid = hasherRef->getID(readID);
                    if (!sid) {
                        hasherIDWarn = "Invalid element name string id";
                    }
                    else {
                        ref->sids.push_back(sid);
                    }
                }
            }
        }
    }
    if (hasherWarn) {
        FC_WARN(hasherWarn);  // NOLINT
    }
    if (hasherIDWarn) {
        FC_WARN(hasherIDWarn);  // NOLINT
    }
    if (postfixWarn) {
        FC_WARN(postfixWarn);  // NOLINT
    }
    if (childSIDWarn) {
        FC_WARN(childSIDWarn);  // NOLINT
    }

    if (!(stream >> tmp) || tmp != "EndMap") {
        FC_THROWM(Base::RuntimeError, "unexpected end of child element map");  // NOLINT
    }

    return shared_from_this();
}

MappedName ElementMap::addName(MappedName& name,
                               const IndexedName& idx,
                               const ElementIDRefs& sids,
                               bool overwrite,
                               IndexedName* existing)
{
    ZoneScoped;

    if (getHistoryAlgorithm() == App::HistoryAlgorithm::V1 && FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
        if (name.find("#") >= 0 && name.findTagInElementName() < 0) {
            FC_ERR("missing tag postfix " << name);  // NOLINT
        }
    }
    while (true) {
        if (overwrite) {
            erase(idx);
        }
        auto ret = mappedNames.insert(std::make_pair(name, idx));
        if (ret.second) {                // element just inserted did not exist yet in the map
            ret.first->first.compact();  // FIXME see MappedName.cpp
            mappedRef(idx).append(ret.first->first, sids);
            FC_TRACE(idx << " -> " << name);  // NOLINT
            return ret.first->first;
        }
        if (ret.first->second == idx) {
            FC_TRACE("duplicate " << idx << " -> " << name);  // NOLINT
            return ret.first->first;
        }
        if (!overwrite) {
            if (existing) {
                *existing = ret.first->second;
            }
            return {};
        }

        erase(ret.first->first);
    };
}

void ElementMap::addPostfix(const QByteArray& postfix,
                            std::map<QByteArray, int>& postfixMap,
                            std::vector<QByteArray>& postfixes)
{
    ZoneScoped;

    if (postfix.isEmpty()) {
        return;
    }
    auto res = postfixMap.insert(std::make_pair(postfix, 0));
    if (res.second) {
        postfixes.push_back(postfix);
        res.first->second = (int)postfixes.size();
    }
}

MappedName ElementMap::setElementName(const IndexedName& element,
                                      const MappedName& name,
                                      long masterTag,
                                      const ElementIDRefs* sid,
                                      bool overwrite)
{
    ZoneScoped;

    if (!element) {
        throw Base::ValueError("Invalid input");
    }
    if (!name) {
        erase(element);
        return {};
    }

    for (const QByteArray& nameArray : {name.dataBytes(), name.postfixBytes()}) {
        int count = nameArray.size();

        for (int i = 0; i < count; ++i) {
            char check = nameArray[i];
            if (check == '.' || std::isspace((int)check)) {
                FC_THROWM(Base::RuntimeError, "Illegal character in mapped name: " << name);  // NOLINT
            }
        }
    }
    for (const char* readChar = element.getType(); *readChar != 0; ++readChar) {
        char check = *readChar;
        if (check == '.' || (std::isspace((int)check) != 0)) {
            FC_THROWM(Base::RuntimeError,  // NOLINT
                      "Illegal character in element name: " << element);
        }
    }

    // Originally in ComplexGeoData::setElementName
    // LinkStable/src/App/ComplexGeoData.cpp#L1631
    // No longer possible after map separated in ElementMap.cpp

    // if(!_ElementMap)
    //     resetElementMap(std::make_shared<ElementMap>());

    ElementIDRefs _sid;
    if (!sid) {
        sid = &_sid;
    }

    const App::HistoryAlgorithm& selectedHistoryVersion = getHistoryAlgorithm();
    Data::MappedName mappedName(name);

    if (selectedHistoryVersion == App::HistoryAlgorithm::V2) {
        // The map's form, before the duplicate check: the forms of one name give one string
        mappedName = toMapForm(name, interned);
    }

    if (selectedHistoryVersion == App::HistoryAlgorithm::V1) {
        std::ostringstream ss;

        for (int i = 0;;) {
            ZoneScopedN("V1 Duplicate Loop");

            IndexedName existing;
            MappedName res = this->addName(mappedName, element, *sid, overwrite, &existing);
            if (res) {
                return res;
            }
            const int maxAttempts {100};
            if (++i == maxAttempts) {
                FC_ERR("unresolved duplicate element mapping '"  // NOLINT
                    << name << ' ' << element << '/' << existing);
                return name;
            }
            if (sid != &_sid) {
                _sid = *sid;
            }
            mappedName = renameDuplicateElement(i, element, existing, name, _sid, masterTag);
            if (!mappedName) {
                return name;
            }
            sid = &_sid;
        }
    } else if (selectedHistoryVersion == App::HistoryAlgorithm::V2) {
        IndexedName existing;
        MappedName res = this->addName(mappedName, element, *sid, overwrite, &existing);
        if (res) {
            return res;
        }

        auto spliceStringByDuplicateCount = [](
            const std::string& nameString,
            std::string* beforeDuplicateCount,
            std::string* afterDuplicateCount,
            std::string* duplicateCount
        )
        {
            *beforeDuplicateCount = nameString;

            constexpr int DUPLICATE_COUNT_REVERSE_INDEX = Data::SECTION_SIZE - Data::SECTION_DUPLICATE_COUNT_INDEX;
            int currentSectionIndex = 0;

            for (size_t i = beforeDuplicateCount->size(); i-- > 1;) {
                const char& currentCharacter = (*beforeDuplicateCount)[i];

                if (currentSectionIndex < (DUPLICATE_COUNT_REVERSE_INDEX - 1)) {
                    afterDuplicateCount->insert(0, 1, currentCharacter);
                } else if (currentCharacter != Data::SECTION_SUB_DELIMINATOR[0]) {
                    duplicateCount->insert(0, 1, currentCharacter);
                }

                if (currentCharacter == Data::SECTION_SUB_DELIMINATOR[0]
                    && (*beforeDuplicateCount)[i - 1] != Data::SUB_SECTION_ESCAPE_CHAR[0]
                    && ++currentSectionIndex == DUPLICATE_COUNT_REVERSE_INDEX)
                {
                    break;
                }

                beforeDuplicateCount->pop_back();
            }
        };

        std::string mappedNameBeforeDuplicateCount;
        std::string mappedNameAfterDuplicateCount;
        std::string duplicateIndexString;
        
        spliceStringByDuplicateCount(
            mappedName.toString(),
            &mappedNameBeforeDuplicateCount,
            &mappedNameAfterDuplicateCount,
            &duplicateIndexString
        );

        Data::MappedName fixedName;
        unsigned long duplicateIndex = 1;

        // A twin's place, `<k>of<n>` (ops#468, the size rule), is no number to count on from: the
        // place stays, and the collision's count follows it after a `~`. Two twins with one
        // place are a defect of the order that gave the places; the names still differ.
        const bool twinPlace = std::any_of(
            duplicateIndexString.begin(),
            duplicateIndexString.end(),
            [](char c) { return std::isdigit(static_cast<unsigned char>(c)) == 0; }
        ) && duplicateIndexString != Data::EMPTY_VALUE;

        if (!twinPlace
            && duplicateIndexString.size()
            && duplicateIndexString != "0"
            && duplicateIndexString != Data::EMPTY_VALUE)
        {
            try {
                duplicateIndex = std::stoul(duplicateIndexString) + 1;
            } catch(const std::exception& e) {
                // duplicateIndexString was not a number, just give up and leave duplicateIndex at 1.
            }
        }

        // Where the search starts: past the counts known to be taken (takenDuplicateCounts). The
        // search without that start returns the first count that is free or already this
        // element's, so one of this element's own names among the skipped counts is the answer.
        std::string countKey = mappedNameBeforeDuplicateCount;
        countKey += '\n';
        countKey += mappedNameAfterDuplicateCount;
        countKey += '\n';
        countKey += duplicateIndexString;
        size_t i = 0;
        if (auto taken = takenDuplicateCounts.find(countKey);
            taken != takenDuplicateCounts.end() && taken->second > 0) {
            const unsigned long firstCount = duplicateIndex;
            const unsigned long skipped = taken->second;
            const std::string fieldPrefix = twinPlace ? duplicateIndexString + "~" : std::string();
            const MappedNameRef* own = nullptr;
            unsigned long ownCount = 0;
            for (const MappedNameRef* ref = findMappedRef(element); ref; ref = ref->next.get()) {
                if (!ref->name) {
                    continue;
                }
                const std::string held = ref->name.toString();
                const size_t fixedSize = mappedNameBeforeDuplicateCount.size() + fieldPrefix.size()
                    + mappedNameAfterDuplicateCount.size();
                if (held.size() <= fixedSize
                    || held.compare(0, mappedNameBeforeDuplicateCount.size(), mappedNameBeforeDuplicateCount) != 0
                    || held.compare(mappedNameBeforeDuplicateCount.size(), fieldPrefix.size(), fieldPrefix) != 0
                    || held.compare(
                           held.size() - mappedNameAfterDuplicateCount.size(),
                           mappedNameAfterDuplicateCount.size(),
                           mappedNameAfterDuplicateCount
                       ) != 0) {
                    continue;
                }
                const std::string digits = held.substr(
                    mappedNameBeforeDuplicateCount.size() + fieldPrefix.size(),
                    held.size() - fixedSize
                );
                if (digits.size() > 18
                    || !std::all_of(digits.begin(), digits.end(), [](char c) {
                           return std::isdigit(static_cast<unsigned char>(c)) != 0;
                       })) {
                    continue;
                }
                const unsigned long count = std::stoul(digits);
                if (std::to_string(count) != digits || count < firstCount
                    || count - firstCount >= skipped) {
                    continue;
                }
                if (!own || count < ownCount) {
                    own = ref;
                    ownCount = count;
                }
            }
            if (own) {
                return own->name;
            }
            i = skipped;
            duplicateIndex += skipped;
        }

        for (; i < mappedNames.size(); i++) {
            ZoneScopedN("V2 Duplicate Loop");

            const std::string duplicateField = twinPlace
                ? duplicateIndexString + "~" + std::to_string(duplicateIndex)
                : std::to_string(duplicateIndex);
            fixedName = {mappedNameBeforeDuplicateCount + duplicateField + mappedNameAfterDuplicateCount};
            res = this->addName(fixedName, element, *sid, overwrite, &existing);

            if (res) {
                ZoneNameF("%s, %d", name.toString().c_str(), static_cast<int>(duplicateIndex));
                // this count is taken now, and so is every one before it
                takenDuplicateCounts[countKey] = i + 1;
                return res;
            }

            duplicateIndex++;
        }

        ZoneNameF("%s, %d", name.toString().c_str(), static_cast<int>(duplicateIndex));
        return res ? res : mappedName;
    }

    return { };
}

// try to hash element name while preserving the source tag
void ElementMap::encodeElementName(char element_type,
                                   MappedName& name,
                                   std::ostringstream& ss,
                                   ElementIDRefs* sids,
                                   long masterTag,
                                   const char* postfix,
                                   long tag,
                                   bool forceTag) const
{
    ZoneScoped;

    if (getHistoryAlgorithm() != App::HistoryAlgorithm::V1)
        return;

    if (postfix && (postfix[0] != 0)) {
        if (!boost::starts_with(postfix, ELEMENT_MAP_PREFIX)) {
            ss << ELEMENT_MAP_PREFIX;
        }
        ss << postfix;
    }
    long inputTag = 0;
    if (!forceTag && (ss.tellp() == 0)) {
        if ((tag == 0) || tag == masterTag) {
            return;
        }
        name.findTagInElementName(&inputTag, nullptr, nullptr, nullptr, true);
        if (inputTag == tag) {
            return;
        }
    }
    else if ((tag == 0) || (!forceTag && tag == masterTag)) {
        int pos = name.findTagInElementName(&inputTag, nullptr, nullptr, nullptr, true);
        if (inputTag != 0) {
            tag = inputTag;
            // About to encode the same tag used last time. This usually means
            // the owner object is doing multistep modeling. Let's not
            // recursively encode the same tag too many times. It will be a
            // waste of memory, because the intermediate shapes has no
            // corresponding objects, so no real value for history tracing.
            //
            // On the other hand, we still need to distinguish the original name
            // from the input object from the element name of the intermediate
            // shapes. So we limit ourselves to encode only one extra level
            // using the same tag. In order to do that, we need to de-hash the
            // previous level name, and check for its tag.
            Data::MappedName mappedName(name, 0, pos);
            Data::MappedName prev = dehashElementName(mappedName);
            long prevTag = 0;
            prev.findTagInElementName(&prevTag, nullptr, nullptr, nullptr, true);
            if (prevTag == inputTag || prevTag == -inputTag) {
                name = mappedName;
            }
        }
    }

    if (sids && this->hasher) {
        name = hashElementName(name, *sids);
        if (!forceTag && (tag == 0) && (ss.tellp() != 0)) {
            forceTag = true;
        }
    }
    if (forceTag || (tag != 0)) {
        assert(element_type);
        auto pos = ss.tellp();
        boost::io::ios_flags_saver ifs(ss);
        ss << POSTFIX_TAG << std::hex;
        if (tag < 0) {
            ss << '-' << -tag;
        }
        else if (tag != 0) {
            ss << tag;
        }
        assert(pos >= 0);
        if (pos != 0) {
            ss << ':' << pos;
        }
        ss << ',' << element_type;
    }
    name += ss.str();
}

MappedName ElementMap::hashElementName(const MappedName& name, ElementIDRefs& sids) const
{
    ZoneScoped;

    if (!this->hasher || !name) {
        return name;
    }
    if (name.find(ELEMENT_MAP_PREFIX) < 0) {
        return name;
    }
    App::StringIDRef sid = this->hasher->getID(name, sids);
    const auto& related = sid.relatedIDs();
    if (related == sids) {
        sids.clear();
        sids.push_back(sid);
    }
    else {
        ElementIDRefs tmp;
        tmp.push_back(sid);
        for (auto& checkSID : sids) {
            if (related.indexOf(checkSID) < 0) {
                tmp.push_back(checkSID);
            }
        }
        sids = tmp;
    }
    return MappedName(sid.toString());
}

MappedName ElementMap::dehashElementName(const MappedName& name) const
{
    ZoneScoped;

    if (name.empty()) {
        return name;
    }
    if (!this->hasher) {
        return name;
    }
    auto id = App::StringID::fromString(name.toRawBytes());
    if (!id) {
        return name;
    }
    auto sid = this->hasher->getID(id);
    if (!sid) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_TRACE)) {
            FC_WARN("failed to find hash id " << id);  // NOLINT
        }
        else {
            FC_LOG("failed to find hash id " << id);  // NOLINT
        }
        return name;
    }
    if (sid.isHashed()) {
        FC_LOG("cannot de-hash id " << id);  // NOLINT
        return name;
    }
    MappedName ret(sid);
    //        sid.toString());// FIXME .toString() was missing in original function. is this
    //        correct?
    FC_TRACE("de-hash " << name << " -> " << ret);  // NOLINT
    return ret;
}

MappedName ElementMap::renameDuplicateElement(int index,
                                              const IndexedName& element,
                                              const IndexedName& element2,
                                              const MappedName& name,
                                              ElementIDRefs& sids,
                                              long masterTag) const
{
    ZoneScoped;

    if (getHistoryAlgorithm() == App::HistoryAlgorithm::V1) {
        int idx = index;
        std::ostringstream ss;
        ss << ELEMENT_MAP_PREFIX << 'D' << std::hex << idx;
        MappedName renamed(name);
        encodeElementName(element.getType()[0], renamed, ss, &sids, masterTag);
        FC_TRACE("resolved duplicate element mapping '"  // NOLINT
             << name << " -> " << renamed << ' ' << element << '/' << element2);
        return renamed;
    }

    return { };
}

void ElementMap::erase(const MappedName& name)
{
    ZoneScoped;

    auto it = this->mappedNames.find(name);
    if (it == this->mappedNames.end()) {
        return;
    }
    MappedNameRef* ref = findMappedRef(it->second);
    if (!ref) {
        return;
    }
    ref->erase(name);
    this->mappedNames.erase(it);
    forgetTakenCounts();
}

void ElementMap::erase(const IndexedName& idx)
{
    ZoneScoped;

    auto iter = this->indexedNames.find(idx.getType());
    if (iter == this->indexedNames.end()) {
        return;
    }
    auto& indices = iter->second;
    if (idx.getIndex() >= (int)indices.names.size()) {
        return;
    }
    auto& ref = indices.names[idx.getIndex()];
    for (auto* nameRef = &ref; nameRef; nameRef = nameRef->next.get()) {
        this->mappedNames.erase(nameRef->name);
    }
    ref.clear();
    // Its second names came with the erased ones (ops#1506)
    aliasNames.erase(idx);
    forgetTakenCounts();
}

unsigned long ElementMap::size() const
{
    ZoneScoped;

    return mappedNames.size() + childElementSize;
}

bool ElementMap::empty() const
{
    ZoneScoped;

    return mappedNames.empty() && childElementSize == 0;
}

IndexedName ElementMap::find(const MappedName& name, ElementIDRefs* sids) const
{
    ZoneScoped;

    // A name in the other form, e.g. a reference made before its document's InternNames changed
    // or into a document with the other setting, is looked up again in this map's form (ops#6).
    // Converting is idempotent, so this recurses at most once per form. A map can hold names in
    // the other form too (a name stored before its flag was set), so the other form is tried
    // after the map's (ops#97). The interned form is looked up without inserting anything, and
    // only when the table has entries, i.e. when some document interns its names.
    auto inMapForm = [&]() {
        // The map being retried on this thread: a retry looks up each form once, without
        // retrying from there (the two forms would lead back to each other).
        static thread_local const ElementMap* retrying = nullptr;
        if (historyAlgorithm != App::HistoryAlgorithm::V2 || retrying == this) {
            return IndexedName();
        }
        struct Retry
        {
            const ElementMap* previous;
            explicit Retry(const ElementMap* map)
                : previous(retrying)
            {
                retrying = map;
            }
            ~Retry()
            {
                retrying = previous;
            }
            Retry(const Retry&) = delete;
            Retry& operator=(const Retry&) = delete;
        } retry(this);
        for (bool form : {interned, !interned}) {
            if (form && NameTable::instance().size() == 0) {
                continue;
            }
            MappedName converted;
            if (form) {
                // Without inserting: a name whose nodes the table lacks can't be in the map
                std::string text = name.toString();
                auto known = NameTable::instance().toInternedIfKnown(text);
                if (!known) {
                    continue;
                }
                converted = *known == text ? name : MappedName(*known);
            }
            else {
                converted = toMapForm(name, form);
            }
            if (converted == name) {
                continue;
            }
            if (auto res = find(converted, sids)) {
                return res;
            }
        }
        return IndexedName();
    };

    auto nameIter = mappedNames.find(name);
    if (nameIter == mappedNames.end()) {
        if (childElements.isEmpty()) {
            return inMapForm();
        }

        int len = 0;
        if (name.findTagInElementName(nullptr, &len, nullptr, nullptr, false, false) < 0) {
            return inMapForm();
        }
        QByteArray key = name.toRawBytes(len);
        auto it = this->childElements.find(key);
        if (it == this->childElements.end()) {
            return inMapForm();
        }

        const auto& child = *it.value().childMap;
        IndexedName res;

        MappedName childName = MappedName::fromRawData(name, 0, len);
        if (child.elementMap) {
            res = child.elementMap->find(childName, sids);
        }
        else {
            res = childName.toIndexedName();
        }

        if (res && boost::equals(res.getType(), child.indexedName.getType())
            && child.indexedName.getIndex() <= res.getIndex()
            && child.indexedName.getIndex() + child.count > res.getIndex()) {
            res.setIndex(res.getIndex() + it.value().childMap->offset);
            return res;
        }

        return inMapForm();
    }

    if (sids) {
        const MappedNameRef* ref = findMappedRef(nameIter->second);
        for (; ref; ref = ref->next.get()) {
            if (ref->name == name) {
                if (sids->empty()) {
                    *sids = ref->sids;
                }
                else {
                    *sids += ref->sids;
                }
                break;
            }
        }
    }
    return nameIter->second;
}

MappedName ElementMap::find(const IndexedName& idx, ElementIDRefs* sids) const
{
    ZoneScoped;

    if (!idx) {
        return {};
    }

    auto iter = this->indexedNames.find(idx.getType());
    if (iter == this->indexedNames.end()) {
        return {};
    }

    auto& indices = iter->second;
    if (idx.getIndex() < (int)indices.names.size()) {
        const MappedNameRef& ref = indices.names[idx.getIndex()];
        if (ref.name) {
            if (sids) {
                if (!sids->size()) {
                    *sids = ref.sids;
                }
                else {
                    *sids += ref.sids;
                }
            }
            return ref.name;
        }
    }

    auto it = indices.children.upper_bound(idx.getIndex());
    if (it != indices.children.end()
        && it->second.indexedName.getIndex() + it->second.offset <= idx.getIndex()) {
        auto& child = it->second;
        MappedName name;
        IndexedName childIdx(idx.getType(), idx.getIndex() - child.offset);
        if (child.elementMap) {
            name = child.elementMap->find(childIdx, sids);
        }
        else {
            name = MappedName(childIdx);
        }
        if (name) {
            name += child.postfix;
            return name;
        }
    }
    return {};
}

std::vector<std::pair<MappedName, ElementIDRefs>> ElementMap::findAll(const IndexedName& idx) const
{
    ZoneScoped;

    std::vector<std::pair<MappedName, ElementIDRefs>> res;
    if (!idx) {
        return res;
    }

    auto iter = this->indexedNames.find(idx.getType());
    if (iter == this->indexedNames.end()) {
        return res;
    }

    auto& indices = iter->second;
    if (idx.getIndex() < (int)indices.names.size()) {
        const MappedNameRef& ref = indices.names[idx.getIndex()];
        int count = 0;
        for (auto nameRef = &ref; nameRef; nameRef = nameRef->next.get()) {
            if (nameRef->name) {
                ++count;
            }
        }
        if (count != 0) {
            res.reserve(count);
            for (auto nameRef = &ref; nameRef; nameRef = nameRef->next.get()) {
                if (nameRef->name) {
                    res.emplace_back(nameRef->name, nameRef->sids);
                }
            }
            return res;
        }
    }

    auto it = indices.children.upper_bound(idx.getIndex());
    if (it != indices.children.end()
        && it->second.indexedName.getIndex() + it->second.offset <= idx.getIndex()) {
        auto& child = it->second;
        IndexedName childIdx(idx.getType(), idx.getIndex() - child.offset);
        if (child.elementMap) {
            res = child.elementMap->findAll(childIdx);
            for (auto& v : res) {
                v.first += child.postfix;
            }
        }
        else {
            res.emplace_back(MappedName(childIdx) + child.postfix, ElementIDRefs());
        }
    }

    return res;
}

const MappedNameRef* ElementMap::findMappedRef(const IndexedName& idx) const
{
    ZoneScoped;

    auto iter = this->indexedNames.find(idx.getType());
    if (iter == this->indexedNames.end()) {
        return nullptr;
    }
    auto& indices = iter->second;
    if (idx.getIndex() >= (int)indices.names.size()) {
        return nullptr;
    }
    return &indices.names[idx.getIndex()];
}

MappedNameRef* ElementMap::findMappedRef(const IndexedName& idx)
{
    ZoneScoped;

    auto iter = this->indexedNames.find(idx.getType());
    if (iter == this->indexedNames.end()) {
        return nullptr;
    }
    auto& indices = iter->second;
    if (idx.getIndex() >= (int)indices.names.size()) {
        return nullptr;
    }
    return &indices.names[idx.getIndex()];
}

MappedNameRef& ElementMap::mappedRef(const IndexedName& idx)
{
    ZoneScoped;

    assert(idx);
    auto& indices = this->indexedNames[idx.getType()];
    if (idx.getIndex() >= (int)indices.names.size()) {
        indices.names.resize(idx.getIndex() + 1);
    }
    return indices.names[idx.getIndex()];
}

bool ElementMap::hasChildElementMap() const
{
    ZoneScoped;

    return !childElements.empty();
}

void ElementMap::hashChildMaps(long masterTag)
{
    ZoneScoped;

    if (childElements.empty() || !this->hasher) {
        return;
    }
    std::ostringstream ss;
    for (auto& indexedNameIndexedElements : this->indexedNames) {
        for (auto& indexedChild : indexedNameIndexedElements.second.children) {
            auto& child = indexedChild.second;
            int len = 0;
            long tag = 0;
            int pos = MappedName::fromRawData(child.postfix)
                          .findTagInElementName(&tag, &len, nullptr, nullptr, false, false);
            // TODO: What is this 10?
            if (pos > 10) {
                MappedName postfix =
                    hashElementName(MappedName::fromRawData(child.postfix.constData(), pos),
                                    child.sids);
                ss.str("");
                ss << MAPPED_CHILD_ELEMENTS_PREFIX << postfix;
                MappedName tmp;
                encodeElementName(child.indexedName[0],
                                  tmp,
                                  ss,
                                  nullptr,
                                  masterTag,
                                  nullptr,
                                  child.tag,
                                  true);
                this->childElements.remove(child.postfix);
                child.postfix = tmp.toBytes();
                this->childElements[child.postfix].childMap = &child;
            }
        }
    }
}

void ElementMap::collectChildMaps(std::map<const ElementMap*, int>& childMapSet,
                                  std::vector<const ElementMap*>& childMaps,
                                  std::map<QByteArray, int>& postfixMap,
                                  std::vector<QByteArray>& postfixes) const
{
    ZoneScoped;

    auto res = childMapSet.insert(std::make_pair(this, 0));
    if (!res.second) {
        return;
    }

    for (auto& indexedName : this->indexedNames) {
        addPostfix(QByteArray::fromRawData(indexedName.first,
                                           static_cast<int>(qstrlen(indexedName.first))),
                   postfixMap,
                   postfixes);

        for (auto& childPair : indexedName.second.children) {
            auto& child = childPair.second;
            if (child.elementMap) {
                child.elementMap->collectChildMaps(childMapSet, childMaps, postfixMap, postfixes);
            }
        }
    }

    for (auto& mappedName : this->mappedNames) {
        addPostfix(mappedName.first.constPostfix(), postfixMap, postfixes);
    }

    childMaps.push_back(this);
    res.first->second = (int)childMaps.size();
}

void ElementMap::addChildElements(long masterTag, const std::vector<MappedChildElements>& children)
{
    ZoneScoped;

    const App::HistoryAlgorithm& selectedHistoryVersion = getHistoryAlgorithm();
    std::ostringstream ss;
    ss << std::hex;

    // To avoid possibly very long recursive child map lookup, resulting very
    // long mapped names, we try to resolve the grand child map now.
    std::vector<MappedChildElements> expansion;
    for (auto it = children.begin(); it != children.end(); ++it) {
        auto& child = *it;
        if (!child.elementMap || child.elementMap->childElements.empty()) {
            if (!expansion.empty()) {
                expansion.push_back(child);
            }
            continue;
        }
        auto& indices = child.elementMap->indexedNames[child.indexedName.getType()];
        if (indices.children.empty()) {
            if (!expansion.empty()) {
                expansion.push_back(child);
            }
            continue;
        }

        // Note that it is allowable to have both mapped names and child map. We
        // may have to split the current child mapping into pieces.

        int start = child.indexedName.getIndex();
        int end = start + child.count;
        for (auto iter = indices.children.upper_bound(start); iter != indices.children.end();
             ++iter) {
            auto& grandchild = iter->second;
            int istart = grandchild.indexedName.getIndex() + grandchild.offset;
            int iend = istart + grandchild.count;
            if (end <= istart) {
                break;
            }
            if (istart >= end) {
                if (!expansion.empty()) {
                    expansion.push_back(child);
                    expansion.back().indexedName.setIndex(start);
                    expansion.back().count = end - start;
                }
                break;
            }
            if (expansion.empty()) {
                const int extra {10};
                expansion.reserve(children.size() + extra);
                expansion.insert(expansion.end(), children.begin(), it);
            }
            expansion.push_back(child);
            auto* entry = &expansion.back();
            if (istart > start) {
                entry->indexedName.setIndex(start);
                entry->count = istart - start;

                expansion.push_back(child);
                entry = &expansion.back();
            }
            else {
                istart = start;
            }

            if (iend > end) {
                iend = end;
            }

            entry->indexedName.setIndex(istart - grandchild.offset);
            entry->count = iend - istart;
            entry->offset += grandchild.offset;
            entry->elementMap = grandchild.elementMap;
            entry->sids += grandchild.sids;
            if (grandchild.postfix.size() != 0) {
                if ((entry->postfix.size() != 0)
                    && !entry->postfix.startsWith(ELEMENT_MAP_PREFIX)) {
                    entry->postfix = grandchild.postfix + ELEMENT_MAP_PREFIX + entry->postfix;
                }
                else {
                    entry->postfix = grandchild.postfix + entry->postfix;
                }
            }

            start = iend;
            if (start >= end) {
                break;
            }
        }
        if (!expansion.empty() && start < end) {
            expansion.push_back(child);
            expansion.back().indexedName.setIndex(start);
            expansion.back().count = end - start;
        }
    }

    for (auto& child : expansion.empty() ? children : expansion) {
        if (!child.indexedName || (child.count == 0)) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_ERR("invalid mapped child element");  // NOLINT
            }
            continue;
        }

        ss.str("");
        MappedName tmp;

        ChildMapInfo* entry = nullptr;

        // do child mapping only if the child element count >= 5
        const int threshold {5};

        // skip encoding only when masterTag=0, child.tag=0, and count is exactly at threshold
        bool skipEncoding = (masterTag == 0 && child.tag == 0 && child.count == threshold && child.elementMap);

        if (selectedHistoryVersion == App::HistoryAlgorithm::V1
            && ((child.count >= threshold && !skipEncoding)
               || !child.elementMap))
        {
            encodeElementName(child.indexedName[0],
                              tmp,
                              ss,
                              nullptr,
                              masterTag,
                              child.postfix.constData(),
                              child.tag,
                              true);

            // Perform some disambiguation in case the same shape is mapped
            // multiple times, e.g. draft array.
            entry = &childElements[tmp.toBytes()];
            int mapIndex = entry->mapIndices[child.elementMap.get()]++;
            ++entry->index;
            if (entry->index != 1 && child.elementMap && mapIndex == 0) {
                // This child has duplicated 'tag' and 'postfix', but it
                // has its own element map. We'll expand this map now.
                entry = nullptr;
            }
        }

        if (!entry) {
            IndexedName childIdx(child.indexedName);
            IndexedName idx(childIdx.getType(), childIdx.getIndex() + child.offset);
            for (int i = 0; i < child.count; ++i, ++childIdx, ++idx) {
                if (selectedHistoryVersion == App::HistoryAlgorithm::V1) {
                    ElementIDRefs sids;
                    MappedName name = child.elementMap->find(childIdx, &sids);
                    if (!name) {
                        if ((child.tag == 0) || child.tag == masterTag) {
                            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                                FC_WARN("unmapped element");  // NOLINT
                            }
                            continue;
                        }
                        name = MappedName(childIdx);
                    }
                    ss.str("");
                    encodeElementName(idx[0],
                                      name,
                                      ss,
                                      &sids,
                                      masterTag,
                                      child.postfix.constData(),
                                      child.tag);
                    setElementName(idx, name, masterTag, &sids);
                } else if (selectedHistoryVersion == App::HistoryAlgorithm::V2) {
                    std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>> names;
                    if (child.elementMap) {
                        names = child.elementMap->findAll(childIdx);
                    }

                    bool named = false;
                    for (const auto& name : names) {
                        if (!name.first)
                            continue;

                        setElementName(idx, name.first, masterTag);
                        named = true;
                    }

                    // A child element without a mapped name (e.g. from a shape without an
                    // element map) gets an unmapped name, as TopoShape::mapSubElement() gives
                    // the elements of a single shape. The child's postfix holds the op code;
                    // tag 0 means the child has the master's tag.
                    if (!named) {
                        setElementName(idx,
                                       MappedName::makeUnmappedName(
                                           {childIdx.toString()},
                                           static_cast<int>(child.tag ? child.tag : masterTag),
                                           child.postfix.constData(),
                                           childIdx.getType()[0]),
                                       masterTag);
                    }
                }
            }
            continue;
        }

        if (selectedHistoryVersion == App::HistoryAlgorithm::V1 && entry->index != 1) {
            // There is some ambiguity in child mapping. We need some
            // additional postfix for disambiguation. NOTE: We are not
            // using ComplexGeoData::indexPostfix() so we don't confuse
            // other code that actually uses this postfix for indexing
            // purposes. Here, we just need some postfix for
            // disambiguation. We don't need to extract the index.
            ss.str("");
            ss << ELEMENT_MAP_PREFIX << ":C" << entry->index - 1;

            tmp.clear();
            encodeElementName(child.indexedName[0],
                              tmp,
                              ss,
                              nullptr,
                              masterTag,
                              child.postfix.constData(),
                              child.tag,
                              true);

            entry = &childElements[tmp.toBytes()];
            if (entry->childMap) {
                FC_ERR("duplicate mapped child element");  // NOLINT
                continue;
            }
        }

        auto& indices = this->indexedNames[child.indexedName.getType()];
        auto res =
            indices.children.emplace(child.indexedName.getIndex() + child.offset + child.count,
                                     child);
        if (!res.second) {
            if (!entry->childMap) {
                this->childElements.remove(tmp.toBytes());
            }
            FC_ERR("duplicate mapped child element");  // NOLINT
            continue;
        }

        auto& insertedChild = res.first->second;
        insertedChild.postfix = tmp.toBytes();
        entry->childMap = &insertedChild;
        childElementSize += insertedChild.count;
    }
}

std::vector<ElementMap::MappedChildElements> ElementMap::getChildElements() const
{
    ZoneScoped;

    std::vector<MappedChildElements> res;
    res.reserve(this->childElements.size());
    for (auto& childElement : this->childElements) {
        res.push_back(*childElement.childMap);
    }
    return res;
}

std::vector<MappedElement> ElementMap::getAll() const
{
    ZoneScoped;

    // Listed already in this ElementMapListScope (ops#1564): only interned maps, whose list is
    // sorted; a plain one's costs no more than the copy. The entry's reference also makes
    // TopoShape's retag copy a listed map rather than change it in place (use_count())
    const bool listing = listScopes.depth > 0 && interned && !UnsortedElementMapScope::active();
    if (listing) {
        auto listed = listScopes.lists.find(this);
        if (listed != listScopes.lists.end()) {
            if (listed->second.names == this->mappedNames.size()
                && listed->second.children == this->childElements.size()) {
                return listed->second.list;
            }
            listScopes.lists.erase(listed);
        }
    }

    std::vector<MappedElement> ret;
    ret.reserve(size());
    for (auto& mappedName : this->mappedNames) {
        ret.emplace_back(mappedName.first, mappedName.second);
    }
    if (interned && ret.size() > 1 && !UnsortedElementMapScope::active()) {
        // In the byte order of the expansions, as a plain map lists the same names: readers that
        // take the first of several matches pick the same element in both forms (ops#6)
        const auto& table = NameTable::instance();
        std::vector<std::pair<std::string, std::size_t>> texts;
        texts.reserve(ret.size());
        for (std::size_t i = 0; i < ret.size(); ++i) {
            texts.emplace_back(ret[i].name.toString(), i);
        }
        std::stable_sort(texts.begin(), texts.end(), [&table](const auto& a, const auto& b) {
            return table.compareExpanded(a.first, b.first) < 0;
        });
        std::vector<MappedElement> sorted;
        sorted.reserve(size());
        for (const auto& text : texts) {
            sorted.push_back(ret[text.second]);
        }
        ret = std::move(sorted);
    }
    for (auto& childElement : this->childElements) {
        auto& child = *childElement.childMap;
        IndexedName idx(child.indexedName);
        idx.setIndex(idx.getIndex() + child.offset);
        IndexedName childIdx(child.indexedName);
        for (int i = 0; i < child.count; ++i, ++idx, ++childIdx) {
            MappedName name;
            if (child.elementMap) {
                name = child.elementMap->find(childIdx);
            }
            else {
                name = MappedName(childIdx);
            }
            if (name) {
                name += child.postfix;
                ret.emplace_back(name, idx);
            }
        }
    }
    if (listing) {
        // a map no shared_ptr holds (none in practice) isn't kept
        if (auto self = weak_from_this().lock()) {
            listScopes.lists[this] =
                {std::move(self), this->mappedNames.size(), this->childElements.size(), ret};
        }
    }
    return ret;
}

namespace
{

// The op code of a V2 name's boundary section (Part::OpCodes::External, ops#56): the element came
// from another document through the section's object
constexpr const char* externalOpCode = "EXT";

// The last top-level section of \a name if it is a V2 section (nine fields and a decimal
// iteration tag, stored in \a tag), decoded; otherwise null. The decode cache keeps its entries
// for the whole process, so the pointer stays valid.
const DecodedMappedSection* lastV2Section(std::string_view name, long& tag)
{
    auto sections = NameAncestry::splitSections(name);
    if (sections.empty()) {
        return nullptr;
    }
    std::string_view last = sections.back();
    int fields = 1;
    for (std::size_t i = 0; i < last.size(); ++i) {
        // A delimiter after a caret belongs to an embedded name.
        if (last[i] == *SECTION_SUB_DELIMINATOR
            && (i == 0 || last[i - 1] != *SUB_SECTION_ESCAPE_CHAR)) {
            ++fields;
        }
    }
    if (fields != SECTION_SIZE) {
        return nullptr;
    }
    const auto& decoded = MappedName::getDecodedMappedName(std::string(last));
    if (decoded.size() != 1) {
        return nullptr;
    }
    const std::string& text = decoded.front().iterationTag;
    const char* end = text.data() + text.size();
    auto result = std::from_chars(text.data(), end, tag);
    if (result.ec != std::errc() || result.ptr != end) {
        return nullptr;
    }
    return &decoded.front();
}

/* The history of a V2 name (ops#27), in the terms of the V1 history: the tag of the object the
 * element came from, its name there (\a original), and the names in between (\a history).
 *
 * A V2 name has no tag postfixes; its last section's iteration tag is the object that made that
 * section. Elements an operation leaves unchanged keep their names, so:
 * - A last section of another object (not \a masterTag) means the element came unchanged from
 *   that object, where it has the same name. An IDX section names an element of a shape without
 *   an element map by its index, so its name there is the section's reference ID (`Face6`).
 * - A last section of this shape's own object (or untagged) is a step this object made: the
 *   walk goes back to the name before it, the prefix before the last `|` of a split piece (MOD),
 *   or the first linked name of a generated (GEN) or partner (PRJ) element, and goes on from
 *   there. LOW and UPP sections (named after neighbours, not made from them), SRC sections
 *   (sketch geometry) and IDX sections of this object have nothing earlier.
 * If the walk stops at a step of this object, the result is \a masterTag and the last name
 * reached, as in V1; if it stops at once, there is no history (0). Each step makes the name
 * shorter, so the walk ends, and the original is never the name itself under its own tag.
 * A boundary section of this object (EXT, ops#56) means the element came from another document
 * through it: the name before it is that document's, and its tags are that document's object
 * IDs, so its last tag is the source even when it equals \a masterTag.
 */
long getElementHistoryV2(const MappedName& name,
                         long masterTag,
                         MappedName* original,
                         std::vector<MappedName>* history)
{
    std::string start = name.toString();
    if (boost::starts_with(start, ELEMENT_MAP_PREFIX)) {
        start.erase(0, ELEMENT_MAP_PREFIX_SIZE);
    }
    // The walk reads sections and prefixes: an interned name is walked in its plain form, and
    // the names it reaches are plain (ElementMap::find takes either, ops#6)
    if (start.find(NameTable::Marker) != std::string::npos) {
        start = NameTable::instance().toPlain(start);
    }

    std::string current = start;
    std::vector<std::string> visited;  // the names after \a name, \a current last
    std::string source;
    long result = 0;
    bool foreign = false;  // \a current is another document's name (after a boundary section)
    while (true) {
        long tag = 0;
        const DecodedMappedSection* section = lastV2Section(current, tag);
        if (!section) {
            break;
        }
        if (tag != 0 && (foreign || std::abs(tag) != std::abs(masterTag))) {
            result = tag;
            if (section->hasMapperFlag(MAPPER_FLAG_INDEX) && section->referenceIDs.size() == 1
                && current.find(*NAME_SECTION_DELIMINATOR) == std::string::npos) {
                source = section->referenceIDs.front();
            }
            else {
                source = current;
            }
            break;
        }

        std::string next;
        auto sections = NameAncestry::splitSections(current);
        if (sections.size() > 1) {
            auto prefixSize = static_cast<std::size_t>(sections.back().data() - current.data()) - 1;
            next = current.substr(0, prefixSize);
            // Once past a boundary, everything before it is the other document's
            foreign = foreign || section->opCode == externalOpCode;
        }
        else if ((section->hasMapperFlag(MAPPER_FLAG_GENERATED)
                  || section->hasMapperFlag(MAPPER_FLAG_PROJECTION))
                 && !section->linkedNames.empty()) {
            next = section->linkedNames.front();
        }
        if (next.empty() || next.size() >= current.size()) {
            if (!visited.empty()) {
                result = masterTag;
                source = current;
            }
            break;
        }
        visited.push_back(next);
        current = std::move(next);
    }

    if (result == 0) {
        if (original) {
            *original = name;
        }
        return 0;
    }
    if (!visited.empty() && visited.back() == source) {
        visited.pop_back();
    }
    if (original) {
        *original = MappedName(source);
    }
    if (history) {
        for (const auto& step : visited) {
            history->push_back(MappedName(step));
        }
    }
    return result;
}

}  // namespace

long ElementMap::getElementHistory(const MappedName& name,
                                   long masterTag,
                                   MappedName* original,
                                   std::vector<MappedName>* history) const
{
    ZoneScoped;

    long tag = 0;
    int len = 0;
    int pos = name.findTagInElementName(&tag, &len, nullptr, nullptr, true);
    if (pos < 0) {
        // No V1 tag postfix: a V2 name keeps its history in its sections (ops#27).
        return getElementHistoryV2(name, masterTag, original, history);
    }
    if (!original && !history) {
        return tag;
    }

    MappedName tmp;
    MappedName& ret = original ? *original : tmp;
    if (name.startsWith(ELEMENT_MAP_PREFIX)) {
        unsigned offset = ELEMENT_MAP_PREFIX_SIZE;
        ret = MappedName::fromRawData(name, static_cast<int>(offset));
    }
    else {
        ret = name;
    }

    while (true) {
        if ((len == 0) || len > pos) {
            FC_WARN("invalid name length " << name);  // NOLINT
            return 0;
        }
        bool deHashed = false;
        if (ret.startsWith(MAPPED_CHILD_ELEMENTS_PREFIX, len)) {
            int offset = (int)POSTFIX_TAG_SIZE;
            MappedName tmp2 = MappedName::fromRawData(ret, len + offset, pos - len - offset);
            MappedName postfix = dehashElementName(tmp2);
            if (postfix != tmp2) {
                deHashed = true;
                ret = MappedName::fromRawData(ret, 0, len) + postfix;
            }
        }
        if (!deHashed) {
            ret = dehashElementName(MappedName::fromRawData(ret, 0, len));
        }

        long tag2 = 0;
        pos = ret.findTagInElementName(&tag2, &len, nullptr, nullptr, true);
        if (pos < 0 || (tag2 != tag && tag2 != -tag && tag != masterTag && -tag != masterTag)) {
            return tag;
        }
        tag = tag2;
        if (history) {
            history->push_back(ret.copy());
        }
    }
}

void ElementMap::traceElement(const MappedName& name, long masterTag, TraceCallback cb) const
{
    ZoneScoped;

    long encodedTag = 0;
    int len = 0;

    auto pos = name.findTagInElementName(&encodedTag, &len, nullptr, nullptr, true);
    if (cb(name, len, encodedTag, masterTag) || pos < 0) {
        return;
    }

    if (name.startsWith(POSTFIX_EXTERNAL_TAG, len)) {
        return;
    }

    std::set<long> tagSet;

    std::vector<MappedName> names;
    if (masterTag) {
        tagSet.insert(std::abs(masterTag));
    }
    if (encodedTag) {
        tagSet.insert(std::abs(encodedTag));
    }
    names.push_back(name);

    masterTag = encodedTag;
    MappedName tmp;
    bool first = true;

    // TODO: element tracing without object is inherently unsafe, because of
    // possible external linking object which means the element may be encoded
    // using external string table. Looking up the wrong table may accidentally
    // cause circular mapping, and is actually quite easy to reproduce. See
    //
    // https://github.com/realthunder/FreeCAD_assembly3/issues/968
    //
    // An arbitrary depth limit is set here to not waste time. 'tagSet' above is
    // also used for early detection of 'recursive' mapping.

    for (int index = 0; index < 50; ++index) {
        if (!len || len > pos) {
            return;
        }
        if (first) {
            first = false;
            size_t offset = 0;
            if (name.startsWith(ELEMENT_MAP_PREFIX)) {
                offset = ELEMENT_MAP_PREFIX_SIZE;
            }
            tmp = MappedName(name, offset, len);
        }
        else {
            tmp = MappedName(tmp, 0, len);
        }
        tmp = dehashElementName(tmp);
        names.push_back(tmp);
        encodedTag = 0;
        pos = tmp.findTagInElementName(&encodedTag, &len, nullptr, nullptr, true);
        if (pos >= 0 && tmp.startsWith(POSTFIX_EXTERNAL_TAG, len)) {
            break;
        }

        if (encodedTag && masterTag != std::abs(encodedTag)
            && !tagSet.insert(std::abs(encodedTag)).second) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("circular element mapping");
                if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_TRACE)) {
                    auto doc = App::GetApplication().getActiveDocument();
                    if (doc) {
                        auto obj = doc->getObjectByID(masterTag);
                        if (obj) {
                            FC_LOG("\t" << obj->getFullName() << obj->getFullName() << "." << name);
                        }
                    }
                    for (auto& errname : names) {
                        FC_ERR("\t" << errname);
                    }
                }
            }
            break;
        }

        if (cb(tmp, len, encodedTag, masterTag) || pos < 0) {
            return;
        }
        masterTag = encodedTag;
    }
}

ElementMapPtr ElementMap::copy() const
{
    auto res = std::make_shared<ElementMap>();
    res->historyAlgorithm = historyAlgorithm;
    res->interned = interned;
    res->hasher = hasher;
    res->mappedNames = mappedNames;
    res->aliasNames = aliasNames;
    res->childElementSize = childElementSize;
    std::map<const MappedChildElements*, MappedChildElements*> copiedChildren;
    for (const auto& [type, elements] : indexedNames) {
        auto& copied = res->indexedNames[type];
        for (const MappedNameRef& ref : elements.names) {
            // MappedNameRef's copy takes only the first name: copy the element's other names too
            copied.names.push_back(ref);
            MappedNameRef* last = &copied.names.back();
            for (const MappedNameRef* next = ref.next.get(); next; next = next->next.get()) {
                last->next = std::make_unique<MappedNameRef>(*next);
                last = last->next.get();
            }
        }
        copied.children = elements.children;
        for (const auto& [index, child] : elements.children) {
            copiedChildren[&child] = &copied.children[index];
        }
    }
    res->childElements = childElements;
    for (auto& info : res->childElements) {
        auto it = copiedChildren.find(info.childMap);
        if (it != copiedChildren.end()) {
            info.childMap = it->second;
        }
    }
    return res;
}

void ElementMap::retagElementMap(long newTag) {
    if (historyAlgorithm != App::HistoryAlgorithm::V2 || newTag == 0) {
        return;
    }

    for (auto& [element, aliases] : aliasNames) {
        for (MappedName& alias : aliases) {
            if (MappedName retagged = interned ? retagInterned(alias, newTag)
                                               : retagFull(alias, newTag)) {
                alias = retagged;
            }
        }
    }

    for (auto& indexedNameEntry : indexedNames) {
        for (MappedNameRef& head : indexedNameEntry.second.names) {
            // An element's second and later names are in its first name's chain
            for (MappedNameRef* foundNameRef = &head; foundNameRef;
                 foundNameRef = foundNameRef->next.get()) {
                MappedName retagged = interned ? retagInterned(foundNameRef->name, newTag)
                                               : retagFull(foundNameRef->name, newTag);
                if (!retagged) {
                    continue;
                }

                auto it = mappedNames.find(foundNameRef->name);
                foundNameRef->name = retagged;

                if (it != mappedNames.end()) {
                    forgetTakenCounts();
                    auto extractedNode = mappedNames.extract(it);

                    if (extractedNode.key()) {
                        extractedNode.key() = foundNameRef->name;

                        mappedNames.insert(std::move(extractedNode));
                    }
                }
            }
        }
    }
}


}  // Namespace Data
