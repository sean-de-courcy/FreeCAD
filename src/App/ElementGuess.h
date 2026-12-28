// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <limits>
#include <string>
#include <vector>

namespace App
{

/// The kind of a record that is no guess (ops#1545): the reference broke, and holds the one element
/// with its source's name. The record keeps the original; every solve starts from that. No warning.
inline constexpr const char* sourceGuessKind = "source";

/** The saved record of a reference the solver resolved provisionally (ops#127, ops#107; design
 * note N2 section 3): a guess, a resolution by geometry (tiers 2-3), a continuation or split
 * expanded, or a naming migration's index carry. Its owner computes with a warning while it is
 * set.
 *
 * The reference's sub and shadow name the element picked, and the reference follows that element
 * as any resolved one does (by name, with its own fingerprint); the record keeps the original
 * reference. When the original's name gives an element again and that element agrees with the
 * original's saved fingerprint, the reference snaps back to it and the record goes (ops#133: the
 * name alone can give a piece of the original). Accepting it, a repair, marking it broken or any
 * setter clears it too. Saved as the `guess`, `orig`, `alt` and `ofp` attributes of the
 * reference, in solver documents only.
 */
struct GuessRecord
{
    /// One other element the reference could be: its index name, why it is one (`structural`,
    /// `geometric`, `piece`, `place`, ...) and its centre's distance from the saved centre (NaN
    /// where unknown).
    struct Alternative
    {
        std::string index;
        std::string role;
        double distance = std::numeric_limits<double>::quiet_NaN();

        bool operator==(const Alternative& other) const
        {
            return index == other.index && role == other.role
                && (distance == other.distance
                    || (std::isnan(distance) && std::isnan(other.distance)));
        }
    };

    /// `nearest`, `geometric`, `piece` (the guess rules), `tier2`, `tier3`, `continued`,
    /// `expanded`, `index`; empty: no record.
    std::string kind;
    /// The original reference: its bare mapped name as the shadow held it (empty if it had none)
    /// and its index name.
    std::string origName;
    std::string origIndex;
    /// The other elements, in rank order (the picked one is not among them).
    std::vector<Alternative> alternatives;
    /// The original's fingerprint text as it was saved when the record was written (empty if it
    /// had none, and in records saved before ops#133). A snapshot, never refreshed: it only
    /// tells whether the element the original's name gives is the original again (the
    /// snap-back), so a stale one can at worst prevent a snap-back. The reference's own
    /// fingerprint is the picked element's.
    std::string origFingerprint;

    /// An element the reference held under this record before a later re-pick moved it on
    /// (ops#1468): its bare mapped name and index, its fingerprint as saved then, and the record
    /// it had there (kind and alternatives; the original is the record's own). When an edit is
    /// undone, the probe returns the reference to the newest one whose name gives an element
    /// agreeing with its fingerprint again, with the record it had there; the original's probe
    /// wins over them. Newest first, at most `maxHeld`. Saved as `held`, `hfp`, `hkind` and
    /// `halt`, then `held1`... for the older ones.
    struct Held
    {
        std::string name;
        std::string index;
        std::string fingerprint;
        std::string kind;
        std::vector<Alternative> alternatives;

        bool operator==(const Held& other) const
        {
            return name == other.name && index == other.index && fingerprint == other.fingerprint
                && kind == other.kind && alternatives == other.alternatives;
        }
    };
    static constexpr std::size_t maxHeld = 3;
    std::vector<Held> held;

    bool empty() const
    {
        return kind.empty();
    }

    /// Whether the original is a piece the reference is held for on a rejoined element, and returns to
    /// (ops#1576): `rejoin`, or `equivalent` once that guess is accepted. Two references holding one
    /// element with other originals are then not the same reference.
    bool standsForPiece() const
    {
        return !origName.empty() && (kind == "rejoin" || kind == "equivalent");
    }

    /// Whether the original's name says which piece the reference stands for (ops#1588): as
    /// standsForPiece(), or a guess on one piece (`piece`). Two references hold one piece so when
    /// several had joined and another cut parts the joined element again: with other originals they
    /// are not the same reference either. The solver's way back asks standsForPiece() alone.
    bool namesPiece() const
    {
        return standsForPiece() || (kind == "piece" && !origName.empty());
    }

    /// The role of the alternative that marks the original's own name as rejected (ops#1503): the
    /// element rejected held it (the original moved, kept by its name), so the name alone never
    /// takes that element again, only where the original was as saved. Not an element to offer.
    static constexpr const char* rejectedNameRole = "rejected-name";

    bool rejectsOriginalName() const
    {
        return kind == "rejected"
            && std::any_of(alternatives.begin(), alternatives.end(), [](const auto& alternative) {
                   return alternative.role == rejectedNameRole;
               });
    }

    bool operator==(const GuessRecord& other) const
    {
        return kind == other.kind && origName == other.origName && origIndex == other.origIndex
            && alternatives == other.alternatives && origFingerprint == other.origFingerprint
            && held == other.held;
    }

    /// The record the reference had when it held `held[level]`: its kind and alternatives, the
    /// same original, and the levels older than it.
    GuessRecord restoredAt(std::size_t level) const
    {
        GuessRecord record;
        if (level >= held.size()) {
            return record;
        }
        record.kind = held[level].kind;
        record.origName = origName;
        record.origIndex = origIndex;
        record.origFingerprint = origFingerprint;
        record.alternatives = held[level].alternatives;
        record.held.assign(held.begin() + static_cast<std::ptrdiff_t>(level) + 1, held.end());
        return record;
    }

    /// Records \a level as the newest element held, dropping the oldest beyond `maxHeld`.
    void pushHeld(Held level)
    {
        held.insert(held.begin(), std::move(level));
        if (held.size() > maxHeld) {
            held.resize(maxHeld);
        }
    }

    /// `;<name>.<index>`, or the index alone (the `orig` and `held` attributes' form).
    static std::string namedText(const std::string& name, const std::string& index)
    {
        return name.empty() ? index : ";" + name + "." + index;
    }

    /// The name and index of a `namedText()`.
    static void parseNamed(const std::string& text, std::string& name, std::string& index)
    {
        name.clear();
        index.clear();
        if (!text.empty() && text.front() == ';') {
            auto dot = text.rfind('.');
            if (dot != std::string::npos && dot > 0) {
                name = text.substr(1, dot - 1);
                index = text.substr(dot + 1);
            }
            else {
                name = text.substr(1);
            }
        }
        else {
            index = text;
        }
    }
    bool operator!=(const GuessRecord& other) const
    {
        return !(*this == other);
    }

    /// The `orig` attribute: the original in shadow form, `;<name>.<index>`, or the index alone.
    std::string origText() const
    {
        return namedText(origName, origIndex);
    }

    /// The `alt` attribute: `index|role|distance` per alternative, joined by `,` (the distance
    /// with 6 significant digits, empty when unknown).
    std::string altText() const
    {
        return altTextOf(alternatives);
    }

    static std::string altTextOf(const std::vector<Alternative>& alternatives)
    {
        std::string text;
        for (const auto& alternative : alternatives) {
            if (!text.empty()) {
                text += ',';
            }
            text += alternative.index + '|' + alternative.role + '|';
            if (!std::isnan(alternative.distance)) {
                char buffer[32];
                std::snprintf(buffer, sizeof(buffer), "%.6g", alternative.distance);
                text += buffer;
            }
        }
        return text;
    }

    /// The alternatives of an `alt` attribute.
    static std::vector<Alternative> parseAlternatives(const std::string& alt)
    {
        std::vector<Alternative> alternatives;
        std::size_t start = 0;
        while (start < alt.size()) {
            std::size_t end = alt.find(',', start);
            if (end == std::string::npos) {
                end = alt.size();
            }
            const std::string item = alt.substr(start, end - start);
            start = end + 1;
            if (item.empty()) {
                continue;
            }
            Alternative alternative;
            std::size_t bar = item.find('|');
            alternative.index = item.substr(0, bar);
            if (bar != std::string::npos) {
                std::size_t bar2 = item.find('|', bar + 1);
                alternative.role = bar2 == std::string::npos ? item.substr(bar + 1)
                                                             : item.substr(bar + 1, bar2 - bar - 1);
                if (bar2 != std::string::npos && bar2 + 1 < item.size()) {
                    try {
                        alternative.distance = std::stod(item.substr(bar2 + 1));
                    }
                    catch (...) {
                        alternative.distance = std::numeric_limits<double>::quiet_NaN();
                    }
                }
            }
            alternatives.push_back(std::move(alternative));
        }
        return alternatives;
    }

    /// The record read back from its attributes; empty if \a kind is.
    static GuessRecord fromAttributes(const std::string& kind,
                                      const std::string& orig,
                                      const std::string& alt,
                                      const std::string& ofp = std::string())
    {
        GuessRecord record;
        if (kind.empty()) {
            return record;
        }
        record.kind = kind;
        record.origFingerprint = ofp;
        parseNamed(orig, record.origName, record.origIndex);
        record.alternatives = parseAlternatives(alt);
        return record;
    }
};

}  // namespace App
