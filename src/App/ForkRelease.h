// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <string>
#include <utility>
#include <vector>

#include "FCGlobal.h"

namespace App
{

class Document;
class DocumentObject;

/** The fork release a file was saved by, and files of a newer release (ops#323).
 *
 * Every saved document, and every copy exportObjects() writes, carries `ForkRelease="<n>"` on its
 * `Document` element: the release number of the build that wrote it. Files without it (fork
 * previews before ops#323, FreeCAD itself) count as 0.
 *
 * A file is **newer** when it holds any marker above this build's: its `ForkRelease`, its
 * `NamingFormat`, its `NamingRevision`, or a shape's element map version token `.F<n>` or `.N<n>`.
 * Such a document opens with one console error and, in the GUI, a warning; a GUI save asks first,
 * a FreeCADCmd save warns and saves. Objects or properties the build doesn't know are dropped
 * while the file is read, so a save here loses them for good (notes/beta-compatibility.md 2.3).
 *
 * Defined in Document.cpp.
 */

/** This build's fork release: the count of fork releases, the next one included. fork-0.1.0 to
 * fork-0.6.1 are 1 to 7, fork-0.7.0 is 8, fork-0.8.1 is 9 (as was fork-0.8.0, superseded before
 * it was handed off), fork-0.9.0 (the Onshape experiment's first modelling build, tagged on
 * `feat/onshape-experiment`) is 10, fork-0.10.0 (tagged on the same branch) is 11, fork-1.0.0 is
 * 12, fork-1.0.1 to fork-1.0.3 are 13 (no bump followed fork-1.0.1 or fork-1.0.2), fork-1.0.4 to
 * fork-1.0.10 are 14 (no bump followed fork-1.0.4 to fork-1.0.9; ops#1049), fork-2.0.0 is 15
 * (ops#1338),
 * fork-2.1.0 and fork-2.2.0 are 16 (no bump followed fork-2.1.0; ops#1400), fork-2.3.0 is 17
 * (ops#1419), fork-2.4.0 is 18 (ops#1303), fork-2.4.1 is 19 (ops#1491),
 * fork-2.4.2 is 20 (ops#1303), fork-2.4.5 is 21 to 23 (21 and 22, meant for fork-2.4.3 and
 * fork-2.4.4, were never tagged; ops#1303), fork-2.4.6 is 24 (ops#1303),
 * fork-2.4.7 is 25 (ops#1303), fork-2.4.8 is 26 (ops#1303),
 * fork-2.4.9 is 27 (ops#1303),
 * fork-2.4.10 is 28 (ops#1303),
 * fork-2.4.11 is 29 (ops#1303),
 * fork-2.4.12 is 30 (ops#1303). The release
 * routine bumps it in the first commit after each release tag on the branch it was cut from, so a
 * release build carries its own number and every later build a higher one.
 */
constexpr int ForkRelease = 31;

/// The `ForkRelease` \a doc was opened from, 0 for a file without one; this build's for a new
/// document and after a save to the document's own file.
AppExport int forkReleaseOf(const Document* doc);

/// Records that \a doc holds a marker above this build's (\a marker says which, e.g.
/// `NamingRevision 3`). Reported by reportNewerFormat().
AppExport void noteNewerFormat(const Document* doc, const std::string& marker);

/// Whether \a doc was opened from (or imported objects of) a newer file and hasn't been saved
/// to its own file since.
AppExport bool isNewerFormat(const Document* doc);

/// What tells that \a doc is newer: one line naming the file's release and this build's, and the
/// markers above this build's. Empty when it isn't newer.
AppExport std::string newerFormatMessage(const Document* doc);

/// True once for each newer document: whether the GUI is yet to show its warning.
AppExport bool takeNewerFormatNotice(const Document* doc);

/** The upgrade check's flags on an open document (ops#323 PR E2, notes/upgrade-check-e2.md in the
 * ops repo), set by `CompatCheck.py`, never saved. `LegacyCopy`: the document shows a file as an
 * older release saved it (a legacy copy, or "Reopen as saved"); Document::save() refuses to write
 * it in place. `NoLegacyCopy`: the file computes differently in this build and no copy of it as
 * it was could be made; the GUI asks before a save in place. `ResultsCurrent` (ops#1491): the
 * check's cache vouches for every result the file holds (Document::fileResultsCurrent()).
 * `OlderResults` (ops#1556): the file was opened as saved; its message is OlderResults::file, which a
 * Revert sets again. `CheckRunning` (ops#1599): the check's recompute is running; what gets worse in
 * it is kept in `CheckErrors` or `CheckWarnings`, which the check's message at the open takes.
 * Each holds its message and the file
 * it was set for, and holds only while the document has that file; a save to it clears both.
 * An empty \a message clears the flag.
 */
/// With \a bound, the flag belongs to the place (a file in a legacy folder is a legacy copy
/// whatever version is there): it outlives a restore that reads another version of that path.
AppExport void setCompatFlag(const Document* doc,
                             const std::string& name,
                             const std::string& message,
                             bool bound = false);
/// The message of \a doc's flag \a name, or "" when it isn't set (or the document has another file).
AppExport std::string compatFlag(const Document* doc, const std::string& name);
/// Clears every flag of \a doc.
AppExport void forgetCompatFlags(const Document* doc);

/** Whose results a document holds, when nobody has compared them with this build's (ops#1556): a
 * large document of an older release opens as saved, and its check comes later or never. Saved as
 * `ResultsRelease` and `ResultsFile` on the `Document` element, beside `ForkRelease`, which stays
 * the saving build's: a file saved in between still holds the older results. Kept by every save,
 * copy and recovery snapshot; objects pasted or merged from such a document bring its release.
 */
struct OlderResults
{
    int release = 0;   ///< the release that computed them, 0: none, the document's are its own
    std::string file;  ///< that release's file, "<SHA-256>:<size>"; "" after a paste: none to compare
};
AppExport OlderResults olderResultsOf(const Document* doc);
/// Sets them; \a results with release 0 clears them.
AppExport void setOlderResults(const Document* doc, const OlderResults& results);

/// Whether an element map version (`_Ver` of a saved shape) holds a fork token above this
/// build's: `.F<n>` above forkNamingRevision(), or `.N<n>` above the names form this build writes.
/// Such a shape takes no naming migration: its names are resolved as they are.
AppExport bool hasNewerForkTokens(const std::string& elementMapVersion);
/** Objects touched while their document was restored for a reason other than a naming migration
 * (ops#323 PR E1, notes/upgrade-check-e1.md 7.1 in the ops repo): saved touched, an expression run
 * at the restore that changed a value, a link whose restore check failed (a link stamp, a missing
 * target), a shape that failed to restore. The difference check at the open leaves them, and what
 * depends on them, out of its comparison; a migration's own touches are not here. Kept from the
 * document's restore until its next restore or its deletion. Defined in Document.cpp.
 */
AppExport void noteRestoreTouch(const DocumentObject* obj, const char* reason);
/// The objects noteRestoreTouch() recorded for \a doc: {object name, reason}
AppExport std::vector<std::pair<std::string, std::string>> restoreTouchesOf(const Document* doc);
/// Forgets \a doc's restore touches (its restore starts, or it is deleted)
AppExport void forgetRestoreTouches(const Document* doc);

}  // namespace App
