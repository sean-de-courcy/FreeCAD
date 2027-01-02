# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""Large older documents open as saved (FreeCAD-CH, ops#1556 b,
notes/upgrade-check-first-open-1556.md): whether the upgrade check of an open would take too long
to wait for, the file it is later made against, and the second process that makes it. FreeCAD is
not asked here: the caller hands over what is needed."""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

# Seconds of the check per MB (2^20 bytes) of saved shapes, until this computer has made checks of
# its own. Measured on real documents: 3 to 9 on a busy PC (18 on a small one), 0.7 to 2.2 on a
# quiet Mac. It only has to tell minutes from hours
SECONDS_PER_MB = 3.0

# How many MB of checks made here that start value weighs as much as
START_WEIGHT_MB = 50.0

# The checks remembered, the oldest dropped first
SPEED_LIMIT = 200

# What the second process needs: FGC - ALL's recompute took 18 times its saved shapes, and this much
# stays free for the program and the rest of the computer
MEMORY_PER_SHAPES = 18.0
MEMORY_SPARE_GB = 6.0

# How long the check at an open may take before the document opens as saved instead. 0: never wait,
# negative: always
LIMIT_SECONDS = 300

# A comparison's folder nobody removed (a crash) is removed by the next one after this many hours
LEFTOVER_HOURS = 24

SHAPE_ENTRY = re.compile(r"\.Shape\d*\.b")


def shapesMB(path):
    """The size of the saved shapes in the file, unpacked, in MB, read from the archive's directory
    alone: nothing is unpacked. Raises OSError or BadZipFile for a file that can't be read."""
    with zipfile.ZipFile(path) as archive:
        size = sum(e.file_size for e in archive.infolist() if SHAPE_ENTRY.search(e.filename))
    return size / 2**20


def noteCheck(speed, seconds, sizes):
    """Adds a check made here to `speed` ({canonical path: [MB, seconds]}, in the order they were
    made). `sizes`: {path: MB} of the documents it checked together."""
    whole = sum(sizes.values())
    if whole <= 0 or seconds <= 0:
        return
    for path, size in sizes.items():
        speed.pop(path, None)
        if size > 0:
            speed[path] = [size, seconds * size / whole]
    for path in list(speed)[: max(0, len(speed) - SPEED_LIMIT)]:
        del speed[path]


def secondsPerMB(speed):
    """This computer's own, as far as the checks made here tell"""
    size = START_WEIGHT_MB + sum(entry[0] for entry in speed.values())
    seconds = START_WEIGHT_MB * SECONDS_PER_MB + sum(entry[1] for entry in speed.values())
    return seconds / size


def estimate(files, speed=None):
    """How long the check of one open takes, in seconds. `files`: canonical paths. One checked here
    before takes as long per MB as then. A file that can't be read counts as nothing: the check
    itself then says so."""
    speed = speed or {}
    usual = secondsPerMB(speed)
    total = 0.0
    for path in files:
        try:
            size = shapesMB(path)
        except (OSError, zipfile.BadZipFile):
            continue
        before = speed.get(path)
        total += size * (before[1] / before[0] if before else usual)
    return total


def takesTooLong(files, limit=LIMIT_SECONDS, speed=None):
    """Whether the documents of one open are shown as saved. One answer for all of them: checking a
    small part alone would recompute the large assembly that reads it."""
    return limit >= 0 and bool(files) and estimate(files, speed) > limit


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
        # in a folder named by the first file of the set it was copied with, which can be another one
        deep = os.path.join(glob.escape(fallback), "*", "legacy-before-*", "*")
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


# ---------------------------------------------------------------------------------------------
# The second process
# ---------------------------------------------------------------------------------------------


def freeMemoryGB():
    """What a new process can use without anything being moved out to the disk; None: not known"""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong)
                    for name in ("total", "free", "totalPage", "freePage", "totalV", "freeV", "ext")
                ]

            status = Status(length=ctypes.sizeof(Status))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return status.free / 2**30
        if sys.platform == "darwin":
            text = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout
            page = int(re.search(r"page size of (\d+)", text)[1])
            pages = re.findall(r"Pages (?:free|inactive|speculative):\s+(\d+)", text)
            return sum(int(n) for n in pages) * page / 2**30
        with open("/proc/meminfo", encoding="ascii") as fh:
            return int(re.search(r"MemAvailable:\s+(\d+) kB", fh.read())[1]) / 2**20
    except Exception:
        return None


def neededMemoryGB(sizeMB):
    return MEMORY_PER_SHAPES * sizeMB / 1024 + MEMORY_SPARE_GB


def consoleProgram(home):
    """FreeCADCmd of the installation at `home`, or None"""
    for name in ("FreeCADCmd.exe", "FreeCADCmd", "freecadcmd"):
        path = os.path.join(home, "bin", name)
        if os.path.isfile(path):
            return path
    return None


class _EndsWithUs:
    """A process that doesn't outlive this one, whatever ends it: on Windows a job object, whose
    last handle the system closes; elsewhere a shell beside it that looks for both"""

    WATCH = (
        'parent=$1; shift; "$@" & child=$!; '
        'while kill -0 "$child" 2>/dev/null; do '
        'kill -0 "$parent" 2>/dev/null || { kill -9 "$child"; exit 1; }; sleep 2; done; '
        'wait "$child"'
    )

    def __init__(self, command, env, log):
        self.job = None
        options = {
            "stdin": subprocess.DEVNULL,
            "stdout": log,
            "stderr": subprocess.STDOUT,
            "env": env,
        }
        if sys.platform == "win32":
            self.job = self._makeJob()
            flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
            self.process = subprocess.Popen(command, creationflags=flags, **options)
            if not _kernel().AssignProcessToJobObject(self.job, int(self.process._handle)):
                self.process.kill()
                raise OSError("the second process could not be tied to this one")
        else:
            watched = ["/bin/sh", "-c", self.WATCH, "sh", str(os.getpid()), "nice", "-n", "10"]
            self.process = subprocess.Popen(watched + command, start_new_session=True, **options)

    @staticmethod
    def _makeJob():
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [
                ("perProcessTime", ctypes.c_int64),
                ("perJobTime", ctypes.c_int64),
                ("flags", wintypes.DWORD),
                ("minSet", ctypes.c_size_t),
                ("maxSet", ctypes.c_size_t),
                ("processes", wintypes.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("basic", Basic),
                ("io", ctypes.c_uint64 * 6),
                ("limits", ctypes.c_size_t * 4),
            ]

        limits = Extended()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        job = _kernel().CreateJobObjectW(None, None)
        if not job or not _kernel().SetInformationJobObject(
            job, 9, ctypes.byref(limits), ctypes.sizeof(limits)  # JobObjectExtendedLimitInformation
        ):
            raise OSError("no job object for the second process")
        return job

    def stop(self):
        if self.job is not None:
            _kernel().CloseHandle(self.job)  # ends what still runs in it
            self.job = None
        elif self.process.poll() is None:
            import signal

            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except OSError:
                pass
        self.process.wait(30)


def _kernel():
    """Windows' job functions, with their types: a handle is wider than ctypes' int"""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    handle = ctypes.c_void_p
    kernel.CreateJobObjectW.restype = handle
    kernel.CreateJobObjectW.argtypes = (handle, ctypes.c_wchar_p)
    kernel.SetInformationJobObject.argtypes = (handle, ctypes.c_int, handle, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (handle, handle)
    kernel.CloseHandle.argtypes = (handle,)
    return kernel


class Comparison:
    """Compares older files with this build's results in a second process, from copies in a folder of
    its own: the files themselves and the user's settings are not touched, and it only reports.

    `files`: [{"place": where the document's file belongs, "source": the file with the older
    results, there or a kept copy, "sha256": of its bytes, or None}]; the copies lie to each other as
    the places do, so that links between them hold. `main`: the places to open. `settings`: what
    the second process sets before it opens them (CompatChild.py)."""

    def __init__(self, program, files, main, settings=None):
        self.program = program
        self.files = [dict(entry) for entry in files]
        self.main = list(main)
        self.settings = settings or {}
        self.folder = None
        self.running = None
        self.error = None
        self._stopped = threading.Event()
        self._thread = None

    def start(self):
        """Copying large files takes seconds: beside the program too"""
        for old in leftovers():
            discard(old)
        needed = sum(os.path.getsize(entry["source"]) for entry in self.files)
        if shutil.disk_usage(tempfile.gettempdir()).free < 2 * needed + 2**30:
            raise OSError(f"too little space in {tempfile.gettempdir()}")
        self.folder = tempfile.mkdtemp(prefix=FOLDER)
        for name in ("home", "files"):
            os.mkdir(os.path.join(self.folder, name))
        self._thread = threading.Thread(target=self._prepare, daemon=True)
        self._thread.start()

    def _prepare(self):
        try:
            places = [os.path.abspath(entry["place"]) for entry in self.files]
            try:
                root = os.path.commonpath([os.path.dirname(p) for p in places])
            except ValueError:
                raise OSError("its files are on different drives") from None
            for entry, place in zip(self.files, places):
                if self._stopped.is_set():
                    return
                copy = os.path.join(self.folder, "files", os.path.relpath(place, root))
                os.makedirs(os.path.dirname(copy), exist_ok=True)
                shutil.copy2(entry["source"], copy)
                sha256 = _sha256(copy)
                if entry["sha256"] is not None and sha256 != entry["sha256"]:
                    raise OSError(f"{os.path.basename(place)} was replaced meanwhile")
                entry.update(copy=copy, sha256=sha256)
            job = {
                "files": self.files,
                "main": self.main,
                "settings": self.settings,
                "report": os.path.join(self.folder, "report.json"),
            }
            path = os.path.join(self.folder, "job.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(job, fh)
            env = dict(os.environ)
            for name in ("FREECAD_COMPAT_CHECK", "FREECAD_USER_DATA", "FREECAD_USER_TEMP"):
                env.pop(name, None)  # the last two come before the home: they are the user's
            env["FREECAD_USER_HOME"] = os.path.join(self.folder, "home")
            env["FREECAD_COMPARE_JOB"] = path
            child = os.path.join(os.path.dirname(os.path.abspath(__file__)), "CompatChild.py")
            with open(os.path.join(self.folder, "log.txt"), "wb") as log:
                if not self._stopped.is_set():
                    self.running = _EndsWithUs([self.program, child], env, log)
        except Exception as e:
            self.error = str(e) or type(e).__name__

    def poll(self):
        """None while it runs; then the documents' reports ([{"place", "sha256", ...}]). Raises
        OSError with the reason when there are none."""
        if self._thread is None or self._thread.is_alive():
            return None
        if self.error:
            raise OSError(self.error)
        if self.running is None:
            raise OSError("stopped")
        code = self.running.process.poll()
        if code is None:
            return None
        try:
            with open(os.path.join(self.folder, "report.json"), encoding="utf-8") as fh:
                report = json.load(fh)
            if "error" not in report:
                return report["documents"]
        except (OSError, ValueError, KeyError):
            raise OSError(f"the second process ended without a report (exit code {code})") from None
        raise OSError(report["error"])

    def stop(self):
        """Ends it, if it still runs, and removes its folder"""
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(60)
        if self.running is not None:
            self.running.stop()
            self.running = None
        if self.folder:
            discard(self.folder)
            self.folder = None


FOLDER = "FreeCAD-compare-"


def leftovers(folder=None):
    """The folders of comparisons that ended with a crash of the program"""
    found = []
    for path in glob.glob(os.path.join(glob.escape(folder or tempfile.gettempdir()), FOLDER + "*")):
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                newest = max(os.path.getmtime(p) for p in [path, *glob.glob(glob.escape(path) + "/*")])
                if time.time() - newest > LEFTOVER_HOURS * 3600:
                    found.append(path)
        except OSError:
            pass
    return found


def discard(folder):
    """Removes a folder start() made"""
    shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------------------------------
# How long a document's results are an older release's
# ---------------------------------------------------------------------------------------------


def readBy(doc):
    """`doc` and every document it reads from"""
    try:
        return list(doc.getDependentDocuments(False))
    except Exception:
        return [doc]


class Watch:
    """A document observer. The mark (App.setOlderResults) ends when every object that held older
    results has been recomputed here, and no document it reads from has one; an undo after that
    brings it back, unless the undo itself recomputed every object. And a file saved to another
    folder gets its old file beside it.

    `get`, `put`: App.getOlderResults and App.setOlderResults. `keep(doc, path)`: called after a
    save, for a document with a mark. `frozen(obj)`: left out of every recompute, by the user."""

    def __init__(self, get, put, keep, frozen=lambda obj: False):
        self.get, self.put, self.keep, self.frozen = get, put, keep, frozen
        self.left = {}  # document name -> its objects with older results
        self.ended = {}  # document name -> the mark that ended
        self.added = {}  # document name -> the objects made or pasted since, not recomputed yet
        self.after = {}  # document name -> the same, of those made or pasted after the mark ended
        # document name -> (its steps to undo and to redo, the objects recomputed while it had these):
        # an undo moves one over, regenerates the model (ops#640) and is told only then. A step made
        # in between starts anew: its end leaves none to redo
        self.fresh = {}

    def _objects(self, doc):
        return {o.Name for o in doc.Objects if not self.frozen(o)}

    def begin(self, doc):
        self.left[doc.Name] = self._objects(doc)
        self.added[doc.Name] = set(self.after.get(doc.Name, ()))

    def forget(self, doc):
        """`doc` has no mark any more"""
        for kept in (self.left, self.added, self.ended, self.after, self.fresh):
            kept.pop(doc.Name, None)

    def endAsCompared(self, doc):
        """The results of `doc`'s older file are this build's too. Objects pasted since are not of
        that file: the mark stays for them, without a file to compare."""
        added = self.added.get(doc.Name, set()) & self._objects(doc)
        mark = self.get(doc)
        self.forget(doc)
        if added and mark:
            self.put(doc, mark[0], "")
            self.left[doc.Name], self.added[doc.Name] = set(added), set(added)
        else:
            self.put(doc, 0)

    def slotCreatedObject(self, obj):
        name = obj.Document.Name
        if obj.Document.Restoring and not obj.Document.Importing:  # a paste is both
            # a Revert, which sends no "document deleted" before it when every object was deleted:
            # read from the document's own file, so not pasted
            if name in self.left:
                self.left[name].add(obj.Name)
            for kept in (self.added, self.after):
                kept.get(name, set()).discard(obj.Name)
            return
        if name in self.left:  # pasted, it can hold older results; a new one is recomputed anyway
            self.left[name].add(obj.Name)
            self.added[name].add(obj.Name)
        if name in self.ended:
            self.after.setdefault(name, set()).add(obj.Name)

    def slotRecomputedObject(self, obj):
        name = obj.Document.Name
        if obj.isValid():
            for kept in (self.left, self.added, self.after):
                kept.get(name, set()).discard(obj.Name)
            if name in self.left or name in self.ended:
                steps = self._steps(obj.Document)
                if self.fresh.get(name, (None,))[0] != steps:
                    self.fresh[name] = (steps, set())
                self.fresh[name][1].add(obj.Name)
        elif name in self.fresh:
            self.fresh[name][1].discard(obj.Name)

    def slotRecomputedDocument(self, doc):
        mark = self.get(doc)
        if not mark:
            return
        left = self.left.get(doc.Name)
        if left is None:  # pasted objects brought it: counted from now on
            self.begin(doc)
            return
        left &= self._objects(doc)
        if left or self._readsOlder(doc):
            return
        before = self.ended.get(doc.Name)
        fresh = self.fresh.get(doc.Name)
        self.forget(doc)
        if fresh:  # an undo of several steps is told once more after this
            self.fresh[doc.Name] = fresh
        # what was pasted after a first end has no file: the one the document came from still counts
        self.ended[doc.Name] = before if before and not mark[1] else mark
        self.put(doc, 0)

    @staticmethod
    def _steps(doc):
        return doc.UndoCount, doc.RedoCount

    def _readsOlder(self, doc):
        return any(other is not doc and self.get(other) for other in readBy(doc))

    def slotUndoDocument(self, doc):
        if doc.Name not in self.ended and doc.Name not in self.left:
            return
        steps, fresh = self.fresh.pop(doc.Name, (None, set()))
        if steps != self._steps(doc):
            fresh = set()  # recomputed before this undo, which can have brought older results back
        older = self._objects(doc) - fresh
        if doc.Name in self.ended:
            if not self.get(doc):  # a paste brings a mark: these were only new, or deleted before
                self.after.pop(doc.Name, None)
            if not older and not self._readsOlder(doc):
                return  # the undo computed every object anew: still this build's results
            self.put(doc, *self.ended.pop(doc.Name))
            self.begin(doc)  # with what was pasted after the end: that file doesn't have it
            self.after.pop(doc.Name, None)
            self.left[doc.Name] = older
        elif doc.Name in self.left:
            self.left[doc.Name] = older

    def slotRedoDocument(self, doc):
        self.fresh.pop(doc.Name, None)

    slotCommitTransaction = slotAbortTransaction = slotRedoDocument

    def slotDeletedDocument(self, doc):  # and before a Revert reads the file again
        self.forget(doc)

    def slotFinishSaveDocument(self, doc, path):
        if self.get(doc):
            self.keep(doc, path)
