"""
Moving duplicates out of the way, and undoing that.

Every move run writes a journal (JSON Lines, one line per moved file, flushed
immediately) so that a crash, a power cut or a change of mind can always be
reversed. This program never deletes a file: getting rid of the duplicates means
that the user removes the output folder by hand.
"""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from . import storage
from .scanner import is_within, normalize_group

STATE_MOVED = "moved"
STATE_UNDONE = "undone"
STATE_DELETED = "deleted"  # only still read from journals written before 1.4.0


# ─── Journal ──────────────────────────────────────────────────────────────

class Journal:
    def __init__(self, path):
        self.path = Path(path)

    @classmethod
    def create(cls, scan_path, output_path):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        journal = cls(storage.journal_dir() / f"verschoben-{stamp}.jsonl")
        journal._append({"event": "start", "scan_path": scan_path, "output_path": output_path,
                         "created": datetime.now().isoformat(timespec="seconds")})
        return journal

    def _append(self, record):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def add_move(self, src, dest, keepers):
        self._append({"event": "move", "src": str(src), "dest": str(dest), "keepers": [str(k) for k in keepers]})

    def add_failed(self, dest):
        self._append({"event": "failed", "dest": str(dest)})

    def mark(self, state):
        self._append({"event": state, "at": datetime.now().isoformat(timespec="seconds")})

    def read(self):
        header, moves, state = {}, [], STATE_MOVED
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # a line cut off by a crash
                    event = record.get("event")
                    if event == "start":
                        header = record
                    elif event == "move":
                        moves.append(record)
                    elif event == "failed":
                        # Cancels the move entry written just before the attempt.
                        for k in range(len(moves) - 1, -1, -1):
                            if moves[k]["dest"] == record.get("dest"):
                                del moves[k]
                                break
                    elif event in (STATE_UNDONE, STATE_DELETED):
                        state = event
        except OSError:
            pass
        return header, moves, state

    @property
    def state(self):
        return self.read()[2]

    @property
    def moves(self):
        return self.read()[1]


def pending_files(journal):
    """
    The moves of ``journal`` whose file still sits in the output folder. Files
    on a drive that is not connected right now count as pending.
    """
    _header, moves, state = journal.read()
    if state != STATE_MOVED:
        return []
    gone = storage.missing_files(m["dest"] for m in moves)
    return [m for m in moves if m["dest"] not in gone]


def open_journals():
    """Journals with files left in the output folder, newest first."""
    result = []
    for path in sorted(storage.journal_dir().glob("verschoben-*.jsonl"), reverse=True):
        journal = Journal(path)
        if pending_files(journal):
            result.append(journal)
    return result


# ─── Review result ────────────────────────────────────────────────────────

def build_approved_groups(groups, decisions):
    """
    Turn review decisions into move groups. Whatever is not ticked is kept; the
    first kept file becomes the group's original, which the mover checks still
    exists before it moves anything. A protected file is always kept, even if
    it somehow ended up ticked.
    """
    approved = []
    for group, chosen in zip(groups, decisions):
        files = [group["original"]] + group.get("also_keep", []) + group["duplicates"]
        move = [f for f in files if f["path"] in chosen and not f.get("protected")]
        keep = [f for f in files if f not in move]
        if not move or not keep:
            continue
        approved.append({"type": group.get("type", "similar"), "hash": group.get("hash"),
                         "original": keep[0], "also_keep": keep[1:], "duplicates": move})
    return approved


# ─── Move ─────────────────────────────────────────────────────────────────

def _unique_destination(dest):
    if not dest.exists():
        return dest
    counter = 1
    while True:
        candidate = dest.with_name(f"{dest.stem}_{counter}{dest.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _still_same(record):
    """The file still exists and was not replaced or edited since the scan."""
    path = Path(record["path"])
    try:
        st = path.stat()
    except OSError:
        return False
    if "size" in record and st.st_size != record["size"]:
        return False
    if "mtime" in record and int(st.st_mtime) != record["mtime"]:
        return False
    return True


def _same_file(a, b):
    """
    True when two paths reach the same physical file — through a junction,
    a symlink or a second drive mapping. Moving such a "duplicate" would move
    the only copy there is.
    """
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def move_duplicates(scan_path, output_path, groups, stop_event, emit):
    """
    Move every duplicate into ``output_path``, mirroring its folder structure.

    A duplicate is only moved while at least one file of its group that is
    meant to be kept still exists — otherwise a scan result from days ago
    could move away the last remaining copy of a photo.
    """
    output_root = Path(output_path)
    output_root.mkdir(parents=True, exist_ok=True)
    groups = [normalize_group(g) for g in groups]
    total = sum(len(g["duplicates"]) for g in groups)
    journal = Journal.create(scan_path, output_path)
    moved = skipped = errors = done = 0

    emit(("status", "Duplikate werden verschoben..."))
    for group in groups:
        kept = [group["original"]] + group.get("also_keep", [])
        kept_paths = {os.path.normcase(os.path.abspath(k["path"])) for k in kept}
        keepers = [k["path"] for k in kept if _still_same(k)]
        keeper_exists = bool(keepers)
        for dupe in group["duplicates"]:
            if stop_event.is_set():
                emit(("log", f"Abgebrochen. {moved} von {total} verschoben."))
                emit(("move_stopped", {"moved": moved, "errors": errors, "skipped": skipped,
                                       "journal": str(journal.path)}))
                return
            done += 1
            if done % 25 == 0:
                emit(("progress", done, total, "Verschieben"))
            src = Path(dupe["path"])
            if not keeper_exists:
                skipped += 1
                emit(("log", f"Übersprungen (Original fehlt oder wurde verändert): {src}"))
                continue
            if os.path.normcase(os.path.abspath(src)) in kept_paths or is_within(src, output_root):
                skipped += 1
                continue
            if not _still_same(dupe):
                skipped += 1
                emit(("log", f"Übersprungen (nicht mehr vorhanden oder verändert): {src}"))
                continue
            if any(_same_file(src, k) for k in keepers):
                skipped += 1
                emit(("log", f"Übersprungen (dieselbe Datei über eine Ordner-Verknüpfung): {src}"))
                continue
            try:
                rel = src.relative_to(scan_path)
            except ValueError:
                rel = Path(src.name)
            dest = _unique_destination(output_root / rel)
            # Journal first: if the program dies mid-move, the entry already
            # points undo at the file.
            journal.add_move(src, dest, keepers)
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dest))
                moved += 1
            except OSError as e:
                journal.add_failed(dest)
                errors += 1
                emit(("log", f"FEHLER: {src} -> {e}"))

    emit(("progress", total, total, "Verschieben"))
    emit(("log", f"Fertig: {moved} verschoben, {skipped} übersprungen, {errors} Fehler."))
    emit(("move_done", {"moved": moved, "errors": errors, "skipped": skipped, "journal": str(journal.path)}))


# ─── Undo ─────────────────────────────────────────────────────────────────

def _prune_empty_dirs(paths, stop_at):
    """Remove folders left empty by undo, never ``stop_at`` itself."""
    stop = os.path.normcase(os.path.abspath(stop_at))
    for path in sorted({Path(p).parent for p in paths}, key=lambda p: len(str(p)), reverse=True):
        current = path
        while os.path.normcase(os.path.abspath(current)) != stop and is_within(current, stop_at):
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent


def undo(journal, emit):
    header, moves, state = journal.read()
    if state != STATE_MOVED:
        emit(("log", "Dieser Vorgang wurde bereits rückgängig gemacht oder gelöscht."))
        emit(("undo_done", {"restored": 0, "conflicts": 0}))
        return
    if any(not storage.volume_reachable(root) for root in {Path(m["dest"]).anchor for m in moves}):
        # Every file would look "removed by hand" and the journal would be closed for good.
        emit(("log", "Der Aussortiert-Ordner ist gerade nicht erreichbar. Bitte das Laufwerk verbinden "
                     "und „Rückgängig“ noch einmal anklicken."))
        emit(("undo_done", {"restored": 0, "conflicts": 0}))
        return
    restored = conflicts = 0
    emit(("status", "Wird rückgängig gemacht..."))
    for i, move in enumerate(reversed(moves)):
        if i % 25 == 0:
            emit(("progress", i, len(moves), "Rückgängig"))
        src, dest = Path(move["src"]), Path(move["dest"])
        if not dest.exists():
            continue  # already restored or removed by hand
        if src.exists():
            conflicts += 1
            emit(("log", f"Nicht zurückgelegt, am Ursprungsort liegt schon eine Datei: {src}"))
            continue
        try:
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dest), str(src))
            restored += 1
        except OSError as e:
            conflicts += 1
            emit(("log", f"FEHLER beim Zurücklegen: {dest} -> {e}"))
    if conflicts == 0:
        journal.mark(STATE_UNDONE)
    if header.get("output_path"):
        _prune_empty_dirs([m["dest"] for m in moves], header["output_path"])
    emit(("progress", 1, 1, "Rückgängig"))
    emit(("log", f"{restored} Dateien zurückgelegt, {conflicts} Konflikte."))
    emit(("undo_done", {"restored": restored, "conflicts": conflicts}))


# The program deliberately has no delete: the user removes the output folder
# by hand once they are happy, which cannot hit an original by accident.
