# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""Large older documents open as saved (FreeCAD-CH, ops#1556 b,
notes/upgrade-check-first-open-1556.md): whether the upgrade check of an open would take too long
to wait for, and the file it is later made against. Nothing here changes a document."""

import glob
import hashlib
import os
import re
import zipfile

# Seconds of the check per MB (2^20 bytes) of saved shapes. Measured on seven real documents: 3 to 9,
# and 18 on a small one. It only has to tell minutes from hours
SECONDS_PER_MB = 6.0

# How long the check at an open may take before the document opens as saved instead. 0: never wait,
# negative: always
LIMIT_SECONDS = 300

SHAPE_ENTRY = re.compile(r"\.Shape\d*\.b")


def shapesMB(path):
    """The size of the saved shapes in the file, unpacked, in MB, read from the archive's directory
    alone: nothing is unpacked. Raises OSError or BadZipFile for a file that can't be read."""
    with zipfile.ZipFile(path) as archive:
        size = sum(e.file_size for e in archive.infolist() if SHAPE_ENTRY.search(e.filename))
    return size / 2**20


def estimate(files):
    """How long the check of one open takes, in seconds. `files`: {path: seconds its last check
    took, or None when that isn't known}. A file that can't be read counts as nothing: the check
    itself then says so."""
    total = 0.0
    for path, known in files.items():
        if known is not None:
            total += known
            continue
        try:
            total += SECONDS_PER_MB * shapesMB(path)
        except (OSError, zipfile.BadZipFile):
            pass
    return total


def takesTooLong(files, limit=LIMIT_SECONDS):
    """Whether the documents of one open are shown as saved. One answer for all of them: checking a
    small part alone would recompute the large assembly that reads it."""
    return limit >= 0 and bool(files) and estimate(files) > limit


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def findOldFile(path, sha256, size=None, fallback=None, original=None):
    """The file with these very bytes, or None: the one at `path` itself or at `original` (where it
    was opened, after a Save As), one in a legacy-before-* folder beside either, or one below
    `fallback` (the user's own folder of kept files). By its bytes, not its name: a second copy is
    X.2.FCStd, and every release has a folder of its own. `size` spares reading files that can't
    be it."""
    places = [p for p in (path, original) if p]
    candidates = list(places)
    for place in places:
        folder = glob.escape(os.path.dirname(os.path.abspath(place)))
        candidates += sorted(glob.glob(os.path.join(folder, "legacy-before-*", "*")))
    if fallback:
        deep = os.path.join(glob.escape(fallback), sha256[:12], "legacy-before-*", "*")
        candidates += sorted(glob.glob(deep))
    seen = set()
    for candidate in candidates:
        real = os.path.normcase(os.path.realpath(candidate))
        if real in seen:
            continue
        seen.add(real)
        try:
            if not candidate.lower().endswith(".fcstd") or not os.path.isfile(candidate):
                continue
            if size is not None and os.path.getsize(candidate) != size:
                continue
            if _sha256(candidate) == sha256:
                return candidate
        except OSError:
            continue  # not synced yet, or not readable: another place may have it
    return None
