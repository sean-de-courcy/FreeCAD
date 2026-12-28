// SPDX-License-Identifier: LGPL-2.1-or-later

#include "ElementFingerprint.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>

namespace Data
{

namespace
{

constexpr char fieldDelimiter = '|';
constexpr char listDelimiter = ',';
constexpr const char* emptyField = "_";
constexpr char faceDelimiter = ';';
// Version 7's sides and marks (ops#526 D2)
constexpr char entryDelimiter = '/';
constexpr char markDelimiter = ':';
// A mark's suppressed flag (ops#549 PS)
constexpr std::string_view suppressedFlag = "s";
// A mark's failed flag (ops#814), after the suppressed flag when both are set
constexpr std::string_view failedFlag = "f";
// A closure's marks cut down to its suppressed objects (ops#549, decision 216)
constexpr std::string_view partialMarks = "+";
// An object's digest of its other inputs in version 8's sources (decision 231): 64 bits in hex
constexpr int digestDigits = 16;
constexpr int fieldCount = 7;

std::vector<std::string_view> split(std::string_view text, char delimiter)
{
    std::vector<std::string_view> parts;
    std::size_t start = 0;
    while (true) {
        auto end = text.find(delimiter, start);
        if (end == std::string_view::npos) {
            parts.push_back(text.substr(start));
            return parts;
        }
        parts.push_back(text.substr(start, end - start));
        start = end + 1;
    }
}

// A number in the classic locale; the whole text must be the number.
std::optional<double> parseNumber(std::string_view text)
{
    if (text.empty()) {
        return std::nullopt;
    }
    std::istringstream stream {std::string(text)};
    stream.imbue(std::locale::classic());
    double value = 0.0;
    stream >> value;
    if (stream.fail() || !stream.eof() || !std::isfinite(value)) {
        return std::nullopt;
    }
    return value;
}

// A list of numbers, or nothing for `_`. Fails (returns false) on a malformed list.
bool parseList(std::string_view text, std::vector<double>& values)
{
    values.clear();
    if (text == emptyField) {
        return true;
    }
    for (auto part : split(text, listDelimiter)) {
        auto value = parseNumber(part);
        if (!value) {
            return false;
        }
        values.push_back(*value);
    }
    return true;
}

bool parseVector(std::string_view text, std::optional<Base::Vector3d>& vector)
{
    std::vector<double> values;
    if (!parseList(text, values)) {
        return false;
    }
    if (values.empty()) {
        vector.reset();
        return true;
    }
    if (values.size() != 3) {
        return false;
    }
    vector = Base::Vector3d(values[0], values[1], values[2]);
    return true;
}

bool validKind(char type, std::string_view kind)
{
    static const std::vector<std::string_view> faces {
        "Plane", "Cylinder", "Cone", "Sphere", "Torus", "Revolution",
        "Extrusion", "Bezier", "BSpline", "Offset", "Other"};
    static const std::vector<std::string_view> edges {
        "Line", "Circle", "Ellipse", "Hyperbola", "Parabola", "Bezier", "BSpline", "Offset", "Other"};
    const auto& list = type == 'F' ? faces : edges;
    if (type == 'V') {
        return kind == "Point";
    }
    return std::find(list.begin(), list.end(), kind) != list.end();
}

// An object's name in its document: letters, digits and underscores, not starting with a digit
// (version 6's owner of an up-to face)
bool validOwner(std::string_view name)
{
    auto alpha = [](char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
    };
    return !name.empty() && alpha(name.front())
        && std::all_of(name.begin(), name.end(), [&](char c) {
               return alpha(c) || (c >= '0' && c <= '9');
           });
}

// Version 6's up-to faces: one or two, each its owner and 13 numbers (box, area, normal, the
// outer wire's centre), or 16 with the foot (ops#524)
bool parseUpToFaces(std::string_view text, std::vector<ElementFingerprint::UpToFace>& faces)
{
    faces.clear();
    for (auto part : split(text, faceDelimiter)) {
        const auto comma = part.find(listDelimiter);
        if (comma == std::string_view::npos) {
            return false;
        }
        std::vector<double> values;
        if (!validOwner(part.substr(0, comma)) || part.substr(comma + 1) == emptyField
            || !parseList(part.substr(comma + 1), values)
            || (values.size() != 13 && values.size() != 16)) {
            return false;
        }
        ElementFingerprint::UpToFace face;
        face.owner = std::string(part.substr(0, comma));
        face.boxMin = Base::Vector3d(values[0], values[1], values[2]);
        face.boxMax = Base::Vector3d(values[3], values[4], values[5]);
        face.area = values[6];
        face.normal = Base::Vector3d(values[7], values[8], values[9]);
        face.wireCentre = Base::Vector3d(values[10], values[11], values[12]);
        if (values.size() == 16) {
            face.foot = Base::Vector3d(values[13], values[14], values[15]);
        }
        faces.push_back(std::move(face));
    }
    return !faces.empty() && faces.size() <= ElementFingerprint::MaxUpToFaces;
}

// A whole number, the whole text: digits with an optional minus sign.
std::optional<long> parseWhole(std::string_view text)
{
    const std::size_t start = !text.empty() && text.front() == '-' ? 1 : 0;
    if (text.size() <= start || text.size() - start > 15
        || !std::all_of(text.begin() + start, text.end(), [](char c) {
               return c >= '0' && c <= '9';
           })) {
        return std::nullopt;
    }
    return std::stol(std::string(text));
}

// A digest as the records write it: 16 hex digits, lower case
std::optional<std::uint64_t> parseDigest(std::string_view text)
{
    if (text.size() != 16) {
        return std::nullopt;
    }
    std::uint64_t value = 0;
    for (char c : text) {
        const int d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
        if (d < 0) {
            return std::nullopt;
        }
        value = (value << 4) | static_cast<std::uint64_t>(d);
    }
    return value;
}

std::string digestText(std::uint64_t digest)
{
    char hex[17];
    std::snprintf(hex, sizeof(hex), "%016llx", static_cast<unsigned long long>(digest));
    return hex;
}

// Version 12's corner: `k`, three digests, sorted and distinct, and `+` or `-`
std::optional<ElementFingerprint::Corner> parseCorner(std::string_view text)
{
    if (text.empty() || text[0] != 'k') {
        return std::nullopt;
    }
    const auto parts = split(text.substr(1), listDelimiter);
    ElementFingerprint::Corner corner;
    if (parts.size() != corner.edges.size() + 1 || (parts.back() != "+" && parts.back() != "-")) {
        return std::nullopt;
    }
    for (std::size_t i = 0; i < corner.edges.size(); ++i) {
        const auto digest = parseDigest(parts[i]);
        if (!digest || (i > 0 && *digest <= corner.edges[i - 1])) {
            return std::nullopt;
        }
        corner.edges[i] = *digest;
    }
    corner.rightHanded = parts.back() == "+";
    return corner;
}

// Version 7's sides: `_`, or entries separated by `/`, each a unit direction or `c+`, `c-`, `c0`
bool parseSides(std::string_view text, std::vector<ElementFingerprint::Side>& sides)
{
    sides.clear();
    if (text == emptyField) {
        return true;
    }
    for (auto part : split(text, entryDelimiter)) {
        ElementFingerprint::Side side;
        if (part == "c+" || part == "c-" || part == "c0") {
            side.curve = part[1];
        }
        else {
            std::optional<Base::Vector3d> direction;
            if (!parseVector(part, direction) || !direction
                || std::abs(direction->Length() - 1.0) > 1e-6) {
                return false;
            }
            side.direction = *direction;
        }
        sides.push_back(side);
    }
    return sides.size() <= ElementFingerprint::MaxSides;
}

// Version 7's marks: `_`, or entries separated by `/`, each `<tag>:<mark>` or `<tag>:_`, and
// `:s` after either for an object suppressed when the record was taken (ops#549 PS), `:f` for one
// passing its base through after a failure (ops#814), `:sf` for both; a first entry `+` for a
// closure too large, whose entries are only the flagged ones (decision 216)
bool parseMarks(std::string_view text, std::vector<ElementFingerprint::Mark>& marks, bool& partial)
{
    marks.clear();
    partial = false;
    if (text == emptyField) {
        return true;
    }
    for (auto part : split(text, entryDelimiter)) {
        if (part == partialMarks && marks.empty() && !partial) {
            partial = true;
            continue;
        }
        const auto colon = part.find(markDelimiter);
        if (colon == std::string_view::npos) {
            return false;
        }
        const auto tag = parseWhole(part.substr(0, colon));
        auto value = part.substr(colon + 1);
        bool suppressed = false;
        bool failed = false;
        if (const auto flag = value.find(markDelimiter); flag != std::string_view::npos) {
            auto flags = value.substr(flag + 1);
            if (flags.substr(0, suppressedFlag.size()) == suppressedFlag) {
                suppressed = true;
                flags.remove_prefix(suppressedFlag.size());
            }
            if (flags == failedFlag) {
                failed = true;
                flags.remove_prefix(failedFlag.size());
            }
            if (!flags.empty() || (!suppressed && !failed)) {
                return false;
            }
            value = value.substr(0, flag);
        }
        const auto mark = value == emptyField ? std::optional<long>(-1) : parseWhole(value);
        if (!tag || *tag < 0 || !mark || *mark < -1) {
            return false;
        }
        if (partial && !suppressed && !failed) {
            return false;
        }
        marks.push_back({*tag, *mark, suppressed, failed});
    }
    return marks.size() <= ElementFingerprint::MaxMarks;
}

// Version 8's placements: a position and a unit quaternion, its real part not negative when
// written, so that one rotation has one text (ops#557)
std::string placementText(const Base::Placement& placement)
{
    double q0 = 0.0;
    double q1 = 0.0;
    double q2 = 0.0;
    double q3 = 1.0;
    placement.getRotation().getValue(q0, q1, q2, q3);
    if (q3 < 0.0) {
        q0 = -q0;
        q1 = -q1;
        q2 = -q2;
        q3 = -q3;
    }
    const Base::Vector3d& position = placement.getPosition();
    std::string text;
    for (double value : {position.x, position.y, position.z, q0, q1, q2, q3}) {
        if (!text.empty()) {
            text += listDelimiter;
        }
        text += ElementFingerprint::formatNumber(value);
    }
    return text;
}

bool parsePlacement(std::string_view text, Base::Placement& placement)
{
    std::vector<double> values;
    if (text == emptyField || !parseList(text, values) || values.size() != 7) {
        return false;
    }
    const double norm = std::sqrt(
        values[3] * values[3] + values[4] * values[4] + values[5] * values[5] + values[6] * values[6]
    );
    if (std::abs(norm - 1.0) > 1e-6) {
        return false;
    }
    placement = Base::Placement(
        Base::Vector3d(values[0], values[1], values[2]),
        Base::Rotation(values[3] / norm, values[4] / norm, values[5] / norm, values[6] / norm)
    );
    return true;
}

// Version 8's sources (decision 218): `_`, or entries separated by `/`, each `<key>:<placement>`
// or `L<key>:` / `P<key>:` / `M<key>:` and a point and a unit direction, or `V<key>.<property>:`
// and a vector, or `D<key>:` and a digest in 16 hex digits; a key is an ID, `@<document>` after it
// for another document's object
bool parseSources(std::string_view text, std::vector<ElementFingerprint::Source>& sources)
{
    sources.clear();
    if (text == emptyField) {
        return true;
    }
    for (auto part : split(text, entryDelimiter)) {
        const auto colon = part.find(markDelimiter);
        if (colon == std::string_view::npos || colon == 0) {
            return false;
        }
        ElementFingerprint::Source source;
        std::string_view key = part.substr(0, colon);
        if (key.front() == 'L' || key.front() == 'P' || key.front() == 'M' || key.front() == 'V'
            || key.front() == 'D') {
            source.locus = key.front();
            key.remove_prefix(1);
        }
        std::string_view object = key;
        if (source.locus == 'V') {
            const auto dot = key.rfind('.');
            if (dot == std::string_view::npos || dot + 1 == key.size()
                || !std::all_of(key.begin() + dot + 1, key.end(), [](char c) {
                       return std::isalnum(static_cast<unsigned char>(c)) || c == '_';
                   })) {
                return false;
            }
            object = key.substr(0, dot);
        }
        const auto at = object.find('@');
        const auto tag = parseWhole(object.substr(0, at));
        if (!tag || *tag < 0
            || (at != std::string_view::npos && !validOwner(object.substr(at + 1)))) {
            return false;
        }
        source.key = std::string(key);
        const auto value = part.substr(colon + 1);
        if (source.locus == 'D') {
            if (value.size() != static_cast<std::size_t>(digestDigits)
                || !std::all_of(value.begin(), value.end(), [](char c) {
                       return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
                   })) {
                return false;
            }
            for (char c : value) {
                source.digest = source.digest * 16 + (c <= '9' ? c - '0' : c - 'a' + 10);
            }
        }
        else if (source.locus == 'V') {
            std::vector<double> values;
            if (!parseList(value, values) || values.size() != 3) {
                return false;
            }
            source.point = Base::Vector3d(values[0], values[1], values[2]);
        }
        else if (source.locus) {
            std::vector<double> values;
            if (!parseList(value, values) || values.size() != 6) {
                return false;
            }
            source.point = Base::Vector3d(values[0], values[1], values[2]);
            source.direction = Base::Vector3d(values[3], values[4], values[5]);
            if (std::abs(source.direction.Length() - 1.0) > 1e-6) {
                return false;
            }
        }
        else if (!parsePlacement(value, source.placement)) {
            return false;
        }
        sources.push_back(std::move(source));
    }
    return sources.size() <= ElementFingerprint::MaxSources;
}

}  // namespace

std::string ElementFingerprint::formatNumber(double value)
{
    // Numerical noise (|value| < 1e-12, far below any modelling tolerance) and -0 write as 0, so
    // that noise that differs between platforms doesn't reach the text.
    constexpr double noise = 1e-12;
    if (std::abs(value) < noise) {
        value = 0.0;
    }
    std::ostringstream stream;
    stream.imbue(std::locale::classic());
    stream << std::setprecision(12) << value;
    return stream.str();
}

std::uint64_t ElementFingerprint::nameDigest(std::string_view name)
{
    std::uint64_t digest = DigestSeed;
    for (char c : name) {
        digest ^= static_cast<unsigned char>(c);
        digest *= 1099511628211ULL;
    }
    return digest;
}

std::uint64_t ElementFingerprint::namesDigest(std::vector<std::string> names)
{
    std::sort(names.begin(), names.end());
    std::string all;
    for (const auto& name : names) {
        all += name;
        all += '\n';
    }
    return nameDigest(all);
}

bool ElementFingerprint::validSoleEdge(const std::vector<std::uint64_t>& faces)
{
    return faces.empty() || (faces.size() == 2 && faces[0] < faces[1]);
}

bool ElementFingerprint::validEnds(const std::vector<std::vector<std::uint64_t>>& ends)
{
    return ends.size() == 2 && std::all_of(ends.begin(), ends.end(), [](const auto& end) {
               return !end.empty() && end.size() <= MaxEndFaces
                   && std::adjacent_find(end.begin(), end.end(), [](auto a, auto b) {
                          return a >= b;
                      }) == end.end();
           });
}

void ElementFingerprint::foldDigest(std::uint64_t& digest, std::string_view text)
{
    auto fold = [&digest](std::string_view part) {
        for (char c : part) {
            digest ^= static_cast<unsigned char>(c);
            digest *= 1099511628211ULL;
        }
    };
    auto digit = [&text](std::size_t i) {
        return i < text.size() && text[i] >= '0' && text[i] <= '9';
    };
    auto word = [&text](std::size_t i) {
        const char c = text[i];
        return std::isalnum(static_cast<unsigned char>(c)) || c == '_' || c == '.';
    };
    std::size_t done = 0;
    std::size_t i = 0;
    while (i < text.size()) {
        // A number starts at a digit, a sign or a point before one, and not inside a name
        std::size_t end = i;
        if (text[end] == '-' || text[end] == '+') {
            ++end;
        }
        if (end < text.size() && text[end] == '.') {
            ++end;
        }
        if (!digit(end) || (i > 0 && word(i - 1))) {
            ++i;
            continue;
        }
        end = i;
        if (text[end] == '-' || text[end] == '+') {
            ++end;
        }
        bool fraction = false;
        while (digit(end)) {
            ++end;
        }
        if (end < text.size() && text[end] == '.') {
            fraction = true;
            ++end;
            while (digit(end)) {
                ++end;
            }
        }
        if (end < text.size() && (text[end] == 'e' || text[end] == 'E')) {
            std::size_t exponent = end + 1;
            if (exponent < text.size() && (text[exponent] == '-' || text[exponent] == '+')) {
                ++exponent;
            }
            if (digit(exponent)) {
                fraction = true;
                end = exponent;
                while (digit(end)) {
                    ++end;
                }
            }
        }
        const auto value = fraction && (end == text.size() || !word(end))
            ? parseNumber(text.substr(i, end - i))
            : std::nullopt;
        if (value) {
            fold(text.substr(done, i - done));
            fold(formatNumber(*value));
            done = end;
        }
        i = end;
    }
    fold(text.substr(done));
}

std::string ElementFingerprint::toString() const
{
    if (!isValid()) {
        return {};
    }
    auto vector = [](const std::optional<Base::Vector3d>& v) {
        if (!v) {
            return std::string(emptyField);
        }
        return formatNumber(v->x) + listDelimiter + formatNumber(v->y) + listDelimiter
            + formatNumber(v->z);
    };
    const bool withExtent = extentMin && extentMax;
    // Twins with their centroid, or a lone order-keyed element's count alone (ops#503 D1)
    const bool withTwins = (twinCentroid && twinCount >= 2) || (!twinCentroid && twinCount == 1);
    const bool withUpTo = withExtent && !upToFaces.empty() && upToFaces.size() <= MaxUpToFaces
        && std::all_of(upToFaces.begin(), upToFaces.end(), [](const UpToFace& face) {
               return validOwner(face.owner);
           });
    // Version 8 for a record with its target's frame or sources (ops#557): version 7's fields,
    // the frame and the sources
    // Version 10 for a twin edge's record with its end faces (ops#1472): version 9's fields, then
    // the ends
    const bool withEnds = type == 'E' && validEnds(ends);
    // Version 11 for a record of a face or an edge with a second name (ops#1545): version 10's
    // fields, then the name
    const bool withSource = type != 'V' && !source.empty() && source.size() <= MaxSource;
    // Version 12 for a crossing's record with its corner (ops#1455): version 10's fields, one empty,
    // then the corner
    const bool withCorner = type == 'V' && corner.has_value();
    // Version 13 for a closed edge's piece's record with its soleEdge (ops#1560): version 12's
    // fields, the corner empty, then the faces
    const bool withSole = type == 'E' && soleEdge && validSoleEdge(*soleEdge);
    const bool withFrame = frame.has_value() || !sources.empty() || codeSiblings >= 1 || withEnds
        || withSource || withCorner || withSole;
    // Version 9 for a record of an element with code siblings (ops#1334): version 8's fields, then
    // the count
    const bool withCodes = codeSiblings >= 1 || withEnds || withSource || withCorner || withSole;
    // Version 7 for any element with sides or marks (ops#526 D2), a vertex included
    const bool withSides = !sides.empty() || !marks.empty() || marksPartial || withFrame;
    std::string text = std::to_string(
        withSole         ? VersionWithSoleEdge
            : withCorner ? VersionWithCorner
            : withSource ? VersionWithSource
            : withEnds   ? VersionWithEnds
            : withCodes  ? VersionWithCodeSiblings
            : withFrame  ? VersionWithFrame
            : withSides  ? VersionWithSides
            : withUpTo   ? VersionWithUpTo
            : withExtent ? VersionWithBox
            : withTwins  ? VersionWithTwins
            : location  ? VersionWithLocation
                        : Version
    );
    text += fieldDelimiter;
    text += type;
    text += fieldDelimiter;
    text += kind.empty() ? std::string(emptyField) : kind;
    text += fieldDelimiter;
    text += size ? formatNumber(*size) : std::string(emptyField);
    text += fieldDelimiter;
    text += vector(center);
    text += fieldDelimiter;
    text += vector(direction);
    text += fieldDelimiter;
    if (radii.empty()) {
        text += emptyField;
    }
    for (std::size_t i = 0; i < radii.size(); ++i) {
        if (i) {
            text += listDelimiter;
        }
        text += formatNumber(radii[i]);
    }
    if (withExtent || withSides) {
        // Version 5: the location, the extent, the twins and the outline, each field always there
        // (version 7: `_` for an element without an extent)
        text += fieldDelimiter;
        text += vector(location);
        text += fieldDelimiter;
        text += withExtent ? vector(extentMin) + listDelimiter + vector(extentMax)
                           : std::string(emptyField);
        text += fieldDelimiter;
        text += withTwins ? vector(twinCentroid) + listDelimiter + std::to_string(twinCount)
                          : std::string(emptyField);
        text += fieldDelimiter;
        // At most MaxOutline points (round 6: every k-th of a longer one, where round 5 wrote none)
        const auto points = thinOutline(outline);
        if (points.empty()) {
            text += emptyField;
        }
        for (std::size_t i = 0; i < points.size(); ++i) {
            if (i) {
                text += listDelimiter;
            }
            text += vector(points[i]);
        }
        // Round 6: a point inside the face, a twelfth field only when there is one; version 6
        // always has it, `_` for none, and the up-to faces
        if (inside || withUpTo || withSides) {
            text += fieldDelimiter;
            text += vector(inside);
        }
        if (withSides && !withUpTo) {
            text += fieldDelimiter;
            text += emptyField;
        }
        if (withUpTo) {
            text += fieldDelimiter;
            for (std::size_t i = 0; i < upToFaces.size(); ++i) {
                const UpToFace& face = upToFaces[i];
                if (i) {
                    text += faceDelimiter;
                }
                text += face.owner;
                text += listDelimiter;
                text += vector(face.boxMin) + listDelimiter + vector(face.boxMax) + listDelimiter;
                text += formatNumber(face.area) + listDelimiter + vector(face.normal);
                text += listDelimiter + vector(face.wireCentre);
                if (face.foot) {
                    text += listDelimiter + vector(face.foot);
                }
            }
        }
        if (withSides) {
            // Version 7: the sides, then the marks (ops#526 D2)
            text += fieldDelimiter;
            for (std::size_t i = 0; i < sides.size(); ++i) {
                if (i) {
                    text += entryDelimiter;
                }
                const Side& side = sides[i];
                text += side.curve ? std::string("c") + side.curve
                                   : vector(std::optional<Base::Vector3d>(side.direction));
            }
            if (sides.empty()) {
                text += emptyField;
            }
            text += fieldDelimiter;
            if (marksPartial) {
                text += partialMarks;
            }
            for (std::size_t i = 0; i < marks.size(); ++i) {
                if (i || marksPartial) {
                    text += entryDelimiter;
                }
                text += std::to_string(marks[i].tag);
                text += markDelimiter;
                text += marks[i].mark < 0 ? std::string(emptyField) : std::to_string(marks[i].mark);
                if (marks[i].world() != 0) {
                    text += markDelimiter;
                    if (marks[i].suppressed) {
                        text += suppressedFlag;
                    }
                    if (marks[i].failed) {
                        text += failedFlag;
                    }
                }
            }
            if (marks.empty() && !marksPartial) {
                text += emptyField;
            }
        }
        if (withFrame) {
            // Version 8: the frame, then the placement sources and loci (ops#557, decision 218)
            text += fieldDelimiter;
            text += frame ? placementText(*frame) : std::string(emptyField);
            text += fieldDelimiter;
            for (std::size_t i = 0; i < sources.size(); ++i) {
                const Source& source = sources[i];
                if (i) {
                    text += entryDelimiter;
                }
                if (source.locus) {
                    text += source.locus;
                }
                text += source.key;
                text += markDelimiter;
                if (source.locus == 'D') {
                    static constexpr char hex[] = "0123456789abcdef";
                    for (int shift = 4 * (digestDigits - 1); shift >= 0; shift -= 4) {
                        text += hex[(source.digest >> shift) & 0xf];
                    }
                }
                else if (source.locus == 'V') {
                    text += vector(source.point);
                }
                else {
                    text += source.locus
                        ? vector(source.point) + listDelimiter + vector(source.direction)
                        : placementText(source.placement);
                }
            }
            if (sources.empty()) {
                text += emptyField;
            }
        }
        if (withCodes) {
            // Version 9: the count of code siblings (ops#1334)
            text += fieldDelimiter;
            text += codeSiblings >= 1 ? 'c' + std::to_string(codeSiblings) : std::string(emptyField);
        }
        if (withEnds) {
            // Version 10: the end faces, `/` between the ends (ops#1472)
            text += fieldDelimiter;
            text += 'e';
            for (std::size_t end = 0; end < ends.size(); ++end) {
                if (end > 0) {
                    text += '/';
                }
                for (std::size_t k = 0; k < ends[end].size(); ++k) {
                    if (k > 0) {
                        text += listDelimiter;
                    }
                    text += digestText(ends[end][k]);
                }
            }
        }
        if (withSource) {
            // Version 11: the second name, the ends `_` where there are none (ops#1545)
            if (!withEnds) {
                text += fieldDelimiter;
                text += emptyField;
            }
            text += fieldDelimiter;
            text += 's';
            for (char c : source) {
                if (c == '%') {
                    text += "%25";
                }
                else if (c == fieldDelimiter) {
                    text += "%7C";
                }
                else {
                    text += c;
                }
            }
        }
        if (withCorner) {
            // Version 12: the corner (ops#1455), after the ends and version 11's field, both empty
            for (int empty = 0; empty < 2; ++empty) {
                text += fieldDelimiter;
                text += emptyField;
            }
            text += fieldDelimiter;
            text += 'k';
            for (const std::uint64_t edge : corner->edges) {
                text += digestText(edge);
                text += listDelimiter;
            }
            text += corner->rightHanded ? '+' : '-';
        }
        if (withSole) {
            // Version 13: the faces (ops#1560), after the ends, version 11's field and the corner
            for (int empty = withSource ? 2 : withEnds ? 1 : 0; empty < 3; ++empty) {
                text += fieldDelimiter;
                text += emptyField;
            }
            text += fieldDelimiter;
            text += 's';
            text += soleEdge->empty()
                ? std::string("o")
                : digestText(soleEdge->front()) + listDelimiter + digestText(soleEdge->back());
        }
        return text;
    }
    if (location) {
        text += fieldDelimiter;
        text += vector(location);
    }
    else if (withTwins) {
        text += fieldDelimiter;
        text += emptyField;
    }
    if (withTwins) {
        text += fieldDelimiter;
        text += vector(twinCentroid) + listDelimiter + std::to_string(twinCount);
    }
    return text;
}

ElementFingerprint ElementFingerprint::fromString(std::string_view text)
{
    auto fields = split(text, fieldDelimiter);
    const bool circle = fields.size() > 2 && fields[1] == "E" && fields[2] == "Circle";
    const bool plane = fields.size() > 2 && fields[1] == "F" && fields[2] == "Plane";
    const bool withLocation = fields.size() == fieldCount + 1
        && fields[0] == std::to_string(VersionWithLocation) && circle;
    const bool withExtent = fields.size() == fieldCount + 1
        && fields[0] == std::to_string(VersionWithExtent) && plane;
    const bool withTwins = fields.size() == fieldCount + 2
        && fields[0] == std::to_string(VersionWithTwins);
    // Version 5 with or without the inside point (round 6); version 6 with both fields (ops#522)
    const bool withUpTo = fields.size() == fieldCount + 6
        && fields[0] == std::to_string(VersionWithUpTo) && (fields[1] == "F" || fields[1] == "E");
    // Version 10: version 9's fields, the count or `_`, and a twin edge's ends (ops#1472)
    // Version 13: version 10's fields, the ends or `_`, version 11's second name or `_`, one more `_`,
    // and the soleEdge (ops#1560)
    const bool withSole = fields.size() == fieldCount + 15
        && fields[0] == std::to_string(VersionWithSoleEdge) && fields[1] == "E"
        && fields[20] == emptyField;
    // Version 11: version 10's fields, any of the last two `_`, and the second name (ops#1545)
    const bool withSource = (withSole && fields[19] != emptyField)
        || (fields.size() == fieldCount + 13 && fields[0] == std::to_string(VersionWithSource)
            && (fields[1] == "F" || fields[1] == "E"));
    const bool withEnds = ((withSole || (withSource && fields[1] == "E")) && fields[18] != emptyField)
        || (fields.size() == fieldCount + 12 && fields[0] == std::to_string(VersionWithEnds)
            && fields[1] == "E");
    if (withSource && !withEnds && fields[18] != emptyField) {
        return {};
    }
    // Version 12: version 10's fields and one more, both `_`, and the corner (ops#1455), a vertex's
    const bool withCorner = fields.size() == fieldCount + 14
        && fields[0] == std::to_string(VersionWithCorner) && fields[1] == "V"
        && fields[18] == emptyField && fields[19] == emptyField;
    // Version 9: version 8's fields and the count of code siblings (ops#1334)
    const bool withCodes = withEnds || withSource || withCorner || withSole
        || (fields.size() == fieldCount + 11 && fields[0] == std::to_string(VersionWithCodeSiblings)
            && (fields[1] == "F" || fields[1] == "E" || fields[1] == "V"));
    // Version 8: version 7's fields and the frame (ops#557)
    const bool withFrame = withCodes
        || (fields.size() == fieldCount + 10 && fields[0] == std::to_string(VersionWithFrame)
            && (fields[1] == "F" || fields[1] == "E" || fields[1] == "V"));
    // Version 7: version 6's fields, any of them `_`, the sides and the marks (ops#526 D2); a
    // vertex too
    const bool withSides = withFrame
        || (fields.size() == fieldCount + 8 && fields[0] == std::to_string(VersionWithSides)
            && (fields[1] == "F" || fields[1] == "E" || fields[1] == "V"));
    const bool withBox = withUpTo || withSides
        || ((fields.size() == fieldCount + 4 || fields.size() == fieldCount + 5)
            && fields[0] == std::to_string(VersionWithBox) && (fields[1] == "F" || fields[1] == "E"));
    if (!withLocation && !withExtent && !withTwins && !withBox
        && (fields.size() != fieldCount || fields[0] != std::to_string(Version))) {
        return {};
    }
    ElementFingerprint result;
    if (fields[1].size() != 1 || (fields[1][0] != 'F' && fields[1][0] != 'E' && fields[1][0] != 'V')
        || !validKind(fields[1][0], fields[2])) {
        return {};
    }
    result.kind = std::string(fields[2]);
    if (fields[3] != emptyField) {
        result.size = parseNumber(fields[3]);
        if (!result.size) {
            return {};
        }
    }
    if (!parseVector(fields[4], result.center) || !parseVector(fields[5], result.direction)
        || !parseList(fields[6], result.radii) || result.radii.size() > 2) {
        return {};
    }
    if (withLocation && (!parseVector(fields[7], result.location) || !result.location)) {
        return {};
    }
    if (withExtent) {
        std::vector<double> corners;
        if (!parseList(fields[7], corners) || corners.size() != 6) {
            return {};
        }
        result.extentMin = Base::Vector3d(corners[0], corners[1], corners[2]);
        result.extentMax = Base::Vector3d(corners[3], corners[4], corners[5]);
    }
    if (withTwins) {
        // The eighth field holds a circle's centre or a plane's extent, as in versions 2 and 3,
        // or nothing.
        std::vector<double> extra;
        if (!parseList(fields[7], extra)) {
            return {};
        }
        if (extra.size() == 3 && circle) {
            result.location = Base::Vector3d(extra[0], extra[1], extra[2]);
        }
        else if (extra.size() == 6 && plane) {
            result.extentMin = Base::Vector3d(extra[0], extra[1], extra[2]);
            result.extentMax = Base::Vector3d(extra[3], extra[4], extra[5]);
        }
        else if (!extra.empty()) {
            return {};
        }
        // A lone order-keyed element: its count alone, 1 (ops#503 D1)
        const std::string lone = std::string(emptyField) + listDelimiter + "1";
        if (fields[8] == lone) {
            result.twinCount = 1;
        }
        else {
            std::vector<double> twins;
            if (!parseList(fields[8], twins) || twins.size() != 4 || twins[3] < 2
                || twins[3] != std::floor(twins[3]) || twins[3] > 1e6) {
                return {};
            }
            result.twinCentroid = Base::Vector3d(twins[0], twins[1], twins[2]);
            result.twinCount = static_cast<int>(twins[3]);
        }
    }
    if (withBox) {
        // A circle's centre or nothing; the extent, always; the twins or nothing
        if (!parseVector(fields[7], result.location) || (result.location && !circle)) {
            return {};
        }
        // (version 7: or `_`, a vertex's)
        std::vector<double> corners;
        if (!parseList(fields[8], corners)
            || (corners.size() != 6 && !(withSides && corners.empty()))) {
            return {};
        }
        if (!corners.empty()) {
            result.extentMin = Base::Vector3d(corners[0], corners[1], corners[2]);
            result.extentMax = Base::Vector3d(corners[3], corners[4], corners[5]);
        }
        // A lone order-keyed element: its count alone, 1, as in version 4 (ops#503 D1)
        std::vector<double> twins;
        if (fields[9] == std::string(emptyField) + listDelimiter + "1") {
            result.twinCount = 1;
        }
        else if (!parseList(fields[9], twins)) {
            return {};
        }
        if (!twins.empty()) {
            if (twins.size() != 4 || twins[3] < 2 || twins[3] != std::floor(twins[3])
                || twins[3] > 1e6) {
                return {};
            }
            result.twinCentroid = Base::Vector3d(twins[0], twins[1], twins[2]);
            result.twinCount = static_cast<int>(twins[3]);
        }
        // The outline: whole points, at least two of them
        std::vector<double> points;
        if (!parseList(fields[10], points) || points.size() % 3 != 0 || points.size() == 3
            || points.size() > 3 * MaxOutline) {
            return {};
        }
        for (std::size_t i = 0; i < points.size(); i += 3) {
            result.outline.emplace_back(points[i], points[i + 1], points[i + 2]);
        }
        // The inside point, a face's, when its field is there (version 6: or `_`)
        if (fields.size() >= fieldCount + 5
            && (!parseVector(fields[11], result.inside)
                || (!withUpTo && !withSides && !result.inside)
                || (result.inside && fields[1] != "F"))) {
            return {};
        }
        if (withUpTo && !parseUpToFaces(fields[12], result.upToFaces)) {
            return {};
        }
        // Version 7: the up-to faces or `_` (only an element with an extent has them), the sides
        // and the marks
        if (withSides
            && ((fields[12] != emptyField
                 && (!result.extentMin || !parseUpToFaces(fields[12], result.upToFaces)))
                || !parseSides(fields[13], result.sides) || !parseMarks(fields[14], result.marks, result.marksPartial))) {
            return {};
        }
        // Version 8: the frame or `_`, then the sources or `_` (ops#557, decision 218)
        if (withFrame) {
            if (fields[15] != emptyField) {
                Base::Placement placement;
                if (!parsePlacement(fields[15], placement)) {
                    return {};
                }
                result.frame = placement;
            }
            if (!parseSources(fields[16], result.sources)) {
                return {};
            }
        }
        // Version 9: `c<count>`, 1 or more (ops#1334)
        if (withCodes && !((withEnds || withSource || withCorner || withSole) && fields[17] == emptyField)) {
            const std::string_view field = fields[17];
            int count = 0;
            if (field.size() < 2 || field.size() > 6 || field[0] != 'c'
                || !std::all_of(field.begin() + 1, field.end(), [](char c) {
                       return c >= '0' && c <= '9';
                   })) {
                return {};
            }
            for (char c : field.substr(1)) {
                count = count * 10 + (c - '0');
            }
            if (count < 1) {
                return {};
            }
            result.codeSiblings = count;
        }
        // Version 10: `e<hex>,.../<hex>,...`, two ends, each sorted and unique (ops#1472)
        if (withEnds) {
            const std::string_view field = fields[18];
            if (field.size() < 2 || field[0] != 'e') {
                return {};
            }
            for (auto part : split(field.substr(1), '/')) {
                std::vector<std::uint64_t> end;
                for (auto item : split(part, listDelimiter)) {
                    const auto value = parseDigest(item);
                    if (!value) {
                        return {};
                    }
                    end.push_back(*value);
                }
                result.ends.push_back(std::move(end));
            }
            if (!validEnds(result.ends)) {
                return {};
            }
        }
        // Version 11: `s<name>` (ops#1545)
        if (withSource) {
            const std::string_view field = fields[19];
            if (field.size() < 2 || field[0] != 's') {
                return {};
            }
            for (std::size_t i = 1; i < field.size(); ++i) {
                if (field[i] != '%') {
                    result.source += field[i];
                }
                else if (field.substr(i, 3) == "%25") {
                    result.source += '%';
                    i += 2;
                }
                else if (field.substr(i, 3) == "%7C") {
                    result.source += fieldDelimiter;
                    i += 2;
                }
                else {
                    return {};
                }
            }
            if (result.source.size() > MaxSource) {
                return {};
            }
        }
        // Version 12: `k<hex>,<hex>,<hex>,<sign>` (ops#1455)
        if (withCorner) {
            result.corner = parseCorner(fields[20]);
            if (!result.corner) {
                return {};
            }
        }
        // Version 13: `s<hex>,<hex>` or `so` (ops#1560)
        if (withSole) {
            const std::string_view field = fields[21];
            std::vector<std::uint64_t> faces;
            if (field != "so") {
                if (field.empty() || field[0] != 's') {
                    return {};
                }
                for (auto item : split(field.substr(1), listDelimiter)) {
                    const auto value = parseDigest(item);
                    if (!value) {
                        return {};
                    }
                    faces.push_back(*value);
                }
                if (faces.empty() || !validSoleEdge(faces)) {
                    return {};
                }
            }
            result.soleEdge = std::move(faces);
        }
    }
    result.type = fields[1][0];
    return result;
}

std::vector<Base::Vector3d> ElementFingerprint::thinOutline(const std::vector<Base::Vector3d>& points)
{
    if (points.size() <= MaxOutline) {
        return points;
    }
    const std::size_t step = (points.size() + MaxOutline - 1) / MaxOutline;
    std::vector<Base::Vector3d> kept;
    for (std::size_t i = 0; i < points.size(); i += step) {
        kept.push_back(points[i]);
    }
    return kept;
}

namespace
{
// The normal of a convex outline, as long as twice its area
Base::Vector3d outlineNormal(const std::vector<Base::Vector3d>& outline)
{
    Base::Vector3d sum;
    for (std::size_t i = 1; i + 1 < outline.size(); ++i) {
        sum += (outline[i] - outline.front()) % (outline[i + 1] - outline.front());
    }
    return sum;
}
}  // namespace

double ElementFingerprint::hiddenArea() const
{
    if (!size || outline.size() < 3) {
        return std::numeric_limits<double>::infinity();
    }
    // An edge gives 17 points at least: the 16 chords of a circle hold 0.9745 of it, those of a long
    // ellipse, evenly spaced, 0.956
    constexpr double leastShare = 0.94;
    return std::max(0.0, outlineNormal(outline).Length() / 2.0 / leastShare - *size);
}

std::optional<Base::Vector3d> ElementFingerprint::pointSharedWith(const ElementFingerprint& other) const
{
    if (inside) {
        return inside;
    }
    // (a face that fills less has an inside point, unless none was found)
    if (!center || !size || outline.size() < 3
        || *size < 0.98 * outlineNormal(outline).Length() / 2.0
        || !other.size || *other.size <= hiddenArea()) {
        return std::nullopt;
    }
    return center;
}

bool ElementFingerprint::coversPartOf(const ElementFingerprint& other, double slack) const
{
    if (!other.size || other.outline.size() < 3 || *other.size <= hiddenArea()) {
        return false;
    }
    Base::Vector3d normal = outlineNormal(outline);
    normal.Normalize();
    for (std::size_t i = 0; i < outline.size(); ++i) {
        const auto& from = outline[i];
        const Base::Vector3d side = outline[(i + 1) % outline.size()] - from;
        const double least = -slack * side.Length();
        if (std::any_of(other.outline.begin(), other.outline.end(), [&](const auto& point) {
                return (side % (point - from)) * normal < least;
            })) {
            return false;
        }
    }
    return true;
}

ElementFingerprint ElementFingerprint::transformed(const Base::Placement& motion, double angle) const
{
    ElementFingerprint result = *this;
    auto move = [&](Base::Vector3d& point) {
        motion.multVec(point, point);
    };
    const Base::Rotation& rotation = motion.getRotation();
    for (auto* point : {&result.center, &result.location, &result.twinCentroid, &result.inside}) {
        if (*point) {
            move(**point);
        }
    }
    for (auto& point : result.outline) {
        move(point);
    }
    if (result.direction) {
        rotation.multVec(*result.direction, *result.direction);
        // An axis or a line direction up to its sign, as the producer writes it: the first
        // component that isn't zero positive. A plane's normal keeps its sense.
        if (type != 'F' || kind != "Plane") {
            constexpr double zero = 1e-12;
            Base::Vector3d& d = *result.direction;
            for (double c : {d.x, d.y, d.z}) {
                if (std::abs(c) > zero) {
                    if (c < 0.0) {
                        d = -d;
                    }
                    break;
                }
            }
        }
    }
    // The sides are oriented: an outward normal, an edge's direction away from a vertex
    for (auto& side : result.sides) {
        if (!side.curve) {
            rotation.multVec(side.direction, side.direction);
        }
    }
    // The box, when the rotation takes each axis onto an axis: its eight corners moved and boxed
    // again. Turned otherwise, a box is wider than the element: none.
    if (result.extentMin && result.extentMax) {
        const double cosine = std::cos(angle);
        bool permutation = true;
        for (int k = 0; k < 3; ++k) {
            const Base::Vector3d image = rotation.multVec(
                Base::Vector3d(k == 0 ? 1.0 : 0.0, k == 1 ? 1.0 : 0.0, k == 2 ? 1.0 : 0.0)
            );
            permutation = permutation
                && std::max({std::abs(image.x), std::abs(image.y), std::abs(image.z)}) >= cosine;
        }
        if (permutation) {
            const Base::Vector3d low = *result.extentMin;
            const Base::Vector3d high = *result.extentMax;
            std::optional<Base::Vector3d> newLow;
            std::optional<Base::Vector3d> newHigh;
            for (int corner = 0; corner < 8; ++corner) {
                Base::Vector3d point(
                    (corner & 1) ? high.x : low.x,
                    (corner & 2) ? high.y : low.y,
                    (corner & 4) ? high.z : low.z
                );
                move(point);
                if (!newLow) {
                    newLow = point;
                    newHigh = point;
                    continue;
                }
                newLow = Base::Vector3d(
                    std::min(newLow->x, point.x),
                    std::min(newLow->y, point.y),
                    std::min(newLow->z, point.z)
                );
                newHigh = Base::Vector3d(
                    std::max(newHigh->x, point.x),
                    std::max(newHigh->y, point.y),
                    std::max(newHigh->z, point.z)
                );
            }
            result.extentMin = newLow;
            result.extentMax = newHigh;
        }
        else {
            result.extentMin.reset();
            result.extentMax.reset();
        }
    }
    // The up-to faces are in their owners' frames; the marks have no place and stay
    result.upToFaces.clear();
    result.frame.reset();
    result.sources.clear();
    return result;
}

std::optional<Base::Placement> ElementFingerprint::rigidMotion(
    const std::vector<Source>& saved,
    const std::vector<Source>& now,
    double distance,
    double angle
)
{
    // Nothing else changed (decision 231): a turn made with another edit isn't rigid
    const auto piece = pieceMotion(saved, now, distance, angle);
    if (!piece || piece->changed) {
        return std::nullopt;
    }
    return piece->motion;
}

std::optional<ElementFingerprint::PieceMotion> ElementFingerprint::pieceMotion(
    const std::vector<Source>& saved,
    const std::vector<Source>& now,
    double distance,
    double angle
)
{
    // The keys both lists have, paired in their order (by locus, then key); a key in one list
    // only, or a digest that differs, is another edit (decision 234)
    PieceMotion result;
    std::vector<std::pair<const Source*, const Source*>> shared;
    auto precedes = [](const Source& a, const Source& b) {
        return a.locus != b.locus ? a.locus < b.locus : a.key < b.key;
    };
    for (std::size_t i = 0, j = 0; i < saved.size() || j < now.size();) {
        if (j == now.size() || (i < saved.size() && precedes(saved[i], now[j]))) {
            result.changed = true;
            ++i;
        }
        else if (i == saved.size() || precedes(now[j], saved[i])) {
            result.changed = true;
            ++j;
        }
        else {
            result.changed = result.changed || saved[i].digest != now[j].digest;
            shared.emplace_back(&saved[i], &now[j]);
            ++i;
            ++j;
        }
    }
    // The rotation between two placements, as an angle
    auto turnOf = [](const Base::Rotation& rotation) {
        double q0 = 0.0;
        double q1 = 0.0;
        double q2 = 0.0;
        double q3 = 1.0;
        rotation.getValue(q0, q1, q2, q3);
        return 2.0 * std::acos(std::min(1.0, std::abs(q3)));
    };
    auto same = [&](const Base::Placement& a, const Base::Placement& b) {
        return Base::Distance(a.getPosition(), b.getPosition()) <= distance
            && turnOf(a.getRotation().inverse() * b.getRotation()) <= angle;
    };
    // The motion from the first source that moved
    Base::Placement motion;
    for (const auto& [was, is] : shared) {
        if (!was->locus && !same(was->placement, is->placement)) {
            motion = is->placement * was->placement.inverse();
            break;
        }
    }
    const Base::Rotation& rotation = motion.getRotation();
    // With its sense: a revolve short of a full turn, a pattern, a draft's pull or a pad's
    // direction reads it (ReviewQuarterRevolveFlipped); a mirror plane's normal has none
    auto parallel = [&](const Base::Vector3d& a, const Base::Vector3d& b, bool sense) {
        const double along = a * b;
        return std::atan2((a % b).Length(), sense ? along : std::abs(along)) <= angle;
    };
    for (const auto& [was, is] : shared) {
        const Source& before = *was;
        const Source& after = *is;
        if (before.locus == 'D') {
            continue;
        }
        if (!before.locus) {
            if (!same(motion * before.placement, after.placement)) {
                return std::nullopt;
            }
            continue;
        }
        // A vector input turns with the part, as a direction: a custom direction left in the body
        // isn't one piece (ReviewPadCustomDirectionFlipped). Never also as a point: a direction
        // whose tip the motion fixes passed that way (ReviewPadCustomDirectionFlippedAtZ1)
        if (before.locus == 'V') {
            const Base::Vector3d turned = rotation.multVec(before.point);
            const double length = turned.Length();
            if (std::abs(length - after.point.Length()) > distance * std::max(1.0, length)
                || (length > 0.0 && !parallel(turned, after.point, true))) {
                return std::nullopt;
            }
            continue;
        }
        // A locus stays where it was, and the motion maps it onto itself: a line's direction
        // and a point on it, a plane's normal and a point in it
        const bool sense = before.locus != 'M';
        if (Base::Distance(before.point, after.point) > distance
            || !parallel(before.direction, after.direction, sense)) {
            return std::nullopt;
        }
        const Base::Vector3d direction = rotation.multVec(before.direction);
        Base::Vector3d point;
        motion.multVec(before.point, point);
        const Base::Vector3d offset = point - before.point;
        const double off = before.locus == 'L' ? (offset % before.direction).Length()
                                               : std::abs(offset * before.direction);
        if (!parallel(direction, before.direction, sense) || off > distance) {
            return std::nullopt;
        }
    }
    result.motion = motion;
    return result;
}

std::vector<Base::Vector3d> ElementFingerprint::convexOutline(
    const std::vector<Base::Vector3d>& points,
    const Base::Vector3d& normal
)
{
    // Two axes across the normal, and each point's place on them; the monotone chain's hull
    Base::Vector3d n = normal;
    if (n.Length() <= 0.0 || points.empty()) {
        return {};
    }
    n.Normalize();
    Base::Vector3d u = std::abs(n.x) < 0.9 ? Base::Vector3d(1, 0, 0) % n
                                           : Base::Vector3d(0, 1, 0) % n;
    u.Normalize();
    const Base::Vector3d v = n % u;
    struct Place
    {
        double x;
        double y;
        std::size_t index;
    };
    std::vector<Place> places;
    places.reserve(points.size());
    for (std::size_t i = 0; i < points.size(); ++i) {
        places.push_back({points[i] * u, points[i] * v, i});
    }
    std::sort(places.begin(), places.end(), [](const Place& a, const Place& b) {
        return a.x < b.x || (a.x == b.x && a.y < b.y);
    });
    auto turn = [](const Place& o, const Place& a, const Place& b) {
        return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
    };
    std::vector<Place> hull(2 * places.size());
    std::size_t k = 0;
    for (const auto& place : places) {
        while (k >= 2 && turn(hull[k - 2], hull[k - 1], place) <= 0.0) {
            --k;
        }
        hull[k++] = place;
    }
    for (std::size_t i = places.size() - 1, lower = k + 1; i > 0; --i) {
        while (k >= lower && turn(hull[k - 2], hull[k - 1], places[i - 1]) <= 0.0) {
            --k;
        }
        hull[k++] = places[i - 1];
    }
    // The chain ends where it began
    hull.resize(k > 1 ? k - 1 : k);
    std::vector<Base::Vector3d> result;
    result.reserve(hull.size());
    for (const auto& place : hull) {
        result.push_back(points[place.index]);
    }
    return result;
}

}  // namespace Data
