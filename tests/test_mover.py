import os
import re
import shutil
from pathlib import Path

from conftest import make_pair, make_photo
from dupefinder import mover, scanner, storage
from dupefinder.mover import build_approved_groups


def scan_groups(root, out, stop, events):
    scanner.scan(str(root), str(out), stop, events)
    return events.last("done")["groups"]


def move(root, out, groups, stop, events):
    mover.move_duplicates(str(root), str(out), groups, stop, events)
    return events.last("move_done")


def test_move_mirrors_structure_and_undo_restores(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    original, copy = make_pair(root)

    info = move(root, out, scan_groups(root, out, stop, events), stop, events)
    assert info["moved"] == 1
    assert not copy.exists() and original.exists()
    assert (out / "Kopien" / "foto.jpg").exists()

    mover.undo(mover.open_journals()[0], events)
    assert copy.exists()
    assert not (out / "Kopien").exists()  # emptied folders are cleaned up
    assert mover.open_journals() == []


def test_nothing_moved_when_original_is_gone(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    original, copy = make_pair(root)
    groups = scan_groups(root, out, stop, events)
    original.unlink()  # deleted by hand after the scan

    assert move(root, out, groups, stop, events)["moved"] == 0
    assert copy.exists()


def test_changed_duplicate_is_skipped(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    _, copy = make_pair(root)
    groups = scan_groups(root, out, stop, events)
    copy.write_bytes(copy.read_bytes() + b"edited")

    assert move(root, out, groups, stop, events)["skipped"] == 1
    assert copy.exists()


def test_name_collision_gets_suffix(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    make_pair(root)
    (out / "Kopien").mkdir(parents=True)
    (out / "Kopien" / "foto.jpg").write_bytes(b"schon da")

    move(root, out, scan_groups(root, out, stop, events), stop, events)
    assert (out / "Kopien" / "foto_1.jpg").exists()
    assert (out / "Kopien" / "foto.jpg").read_bytes() == b"schon da"


def test_undo_does_not_overwrite_new_file(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    _, copy = make_pair(root)
    move(root, out, scan_groups(root, out, stop, events), stop, events)
    copy.write_bytes(b"neue Datei am alten Platz")

    mover.undo(mover.open_journals()[0], events)
    assert events.last("undo_done")["conflicts"] == 1
    assert copy.read_bytes() == b"neue Datei am alten Platz"
    assert mover.open_journals()  # still undoable / deletable


def test_journal_survives_torn_line(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    make_pair(root)
    move(root, out, scan_groups(root, out, stop, events), stop, events)
    journal = mover.open_journals()[0]
    with open(journal.path, "a", encoding="utf-8") as f:
        f.write('{"event": "mo')  # power cut mid-write
    assert len(journal.moves) == 1


def test_stop_during_move_is_undoable(tmp_path, events):
    import threading

    root, out = tmp_path / "Bilder", tmp_path / "out"
    make_pair(root)
    stop = threading.Event()
    groups = scan_groups(root, out, stop, events)
    stop.set()
    mover.move_duplicates(str(root), str(out), groups, stop, events)
    assert "move_stopped" in events.kinds()


def test_review_keeps_at_least_one_file():
    group = {"original": {"path": "a"}, "duplicates": [{"path": "b"}, {"path": "c"}]}
    approved = build_approved_groups([group, group, group], [{"b"}, {"a", "b", "c"}, set()])
    assert len(approved) == 1
    assert approved[0]["original"] == {"path": "a"}
    assert approved[0]["also_keep"] == [{"path": "c"}]
    assert approved[0]["duplicates"] == [{"path": "b"}]


def test_review_can_keep_a_different_image(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    a = make_photo(root / "a.jpg", 1)
    b = make_photo(root / "b.jpg", 2)
    group = {"type": "similar", "original": {"path": str(a)}, "duplicates": [{"path": str(b)}]}
    move(root, out, build_approved_groups([group], [{str(a)}]), stop, events)
    assert not a.exists() and b.exists()


# ─── Safety hardening ─────────────────────────────────────────────────────

import subprocess
import sys

import pytest

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NTFS junctions")


def make_junction(link, target):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


@windows_only
def test_junction_is_not_reported_as_duplicate(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    make_photo(root / "Urlaub" / "foto.jpg", 1)
    make_junction(root / "Verknuepfung", root / "Urlaub")
    assert scan_groups(root, out, stop, events) == []


@windows_only
def test_same_physical_file_is_never_moved(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    photo = make_photo(root / "Urlaub" / "foto.jpg", 1)
    make_junction(root / "Verknuepfung", root / "Urlaub")
    alias = root / "Verknuepfung" / "foto.jpg"
    group = {"type": "exact", "original": {"path": str(photo)}, "duplicates": [{"path": str(alias)}]}

    assert move(root, out, [group], stop, events)["moved"] == 0
    assert photo.exists()


def test_keeper_edited_after_scan_blocks_move(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    original, copy = make_pair(root)
    groups = scan_groups(root, out, stop, events)
    os.utime(original, (3_000_000, 3_000_000))  # edited/replaced since the scan

    assert move(root, out, groups, stop, events)["moved"] == 0
    assert copy.exists()


def test_failed_move_is_not_undone_or_deleted(tmp_path, stop, events, monkeypatch):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    _, copy = make_pair(root)
    groups = scan_groups(root, out, stop, events)

    def broken_move(src, dest):
        raise OSError("disk full")

    monkeypatch.setattr(mover.shutil, "move", broken_move)
    assert move(root, out, groups, stop, events)["errors"] == 1
    assert copy.exists()
    assert mover.open_journals() == []


def test_journal_written_before_the_move(tmp_path, stop, events, monkeypatch):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    make_pair(root)
    groups = scan_groups(root, out, stop, events)
    seen = []
    real_move = mover.shutil.move

    def spy(src, dest):
        seen.append(len(mover.Journal(next(mover.storage.journal_dir().glob("*.jsonl"))).moves))
        return real_move(src, dest)

    monkeypatch.setattr(mover.shutil, "move", spy)
    move(root, out, groups, stop, events)
    assert seen == [1]


def test_review_keeps_the_group_type(tmp_path):
    exact = {"type": "exact", "hash": "abc", "original": {"path": "a"}, "duplicates": [{"path": "b"}]}
    approved = build_approved_groups([exact], [{"b"}])
    assert approved[0]["type"] == "exact"
    assert approved[0]["hash"] == "abc"


def test_keep_reason_never_claims_quality():
    pytest.importorskip("customtkinter", exc_type=ImportError)
    from dupefinder.review import _keep_reason

    keeper = {"path": "a", "pixels": 400, "mtime": 10}
    assert _keep_reason(keeper, [{"path": "b", "pixels": 100, "mtime": 5}]) == "Vorschlag: höchste Auflösung"
    assert _keep_reason(keeper, [{"path": "b", "pixels": 400, "mtime": 20}]) == "Vorschlag: ältestes Bild"
    assert "Qualität" not in _keep_reason(keeper, [{"path": "b"}])


# ─── Pending files and undo ───────────────────────────────────────────────

def moved_pair(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    _, copy = make_pair(root)
    move(root, out, scan_groups(root, out, stop, events), stop, events)
    return out, copy


def test_pending_files_follow_the_output_folder(tmp_path, stop, events):
    out, _ = moved_pair(tmp_path, stop, events)
    journal = mover.open_journals()[0]
    assert [m["dest"] for m in mover.pending_files(journal)] == [str(out / "Kopien" / "foto.jpg")]

    shutil.rmtree(out)  # the user is happy and deletes the folder by hand
    assert mover.pending_files(journal) == []
    assert mover.open_journals() == []


def test_undo_with_unplugged_drive_stays_possible(tmp_path, stop, events, monkeypatch):
    out, copy = moved_pair(tmp_path, stop, events)
    hidden = out.rename(tmp_path / "abgezogen")
    with monkeypatch.context() as m:
        m.setattr(storage, "volume_reachable", lambda path: False)
        mover.undo(mover.open_journals()[0], events)
    assert events.last("undo_done")["restored"] == 0

    hidden.rename(out)
    mover.undo(mover.open_journals()[0], events)
    assert copy.exists()


def test_the_program_contains_no_delete():
    """Hard rule: photos are only ever moved. Lists every call that could remove a file."""
    calls = re.compile(r"\b(?:unlink|rmtree|remove|send2trash|Remove-Item)\b")
    found = {
        (path.name, line.strip())
        for path in Path(mover.__file__).parent.glob("*.py")
        for line in path.read_text(encoding="utf-8").splitlines()
        if calls.search(line)
    }
    assert found == {
        ("storage.py", "os.unlink(tmp)"),  # its own temp file
        # its own exe after moving itself into a subfolder
        ("placement.py", """f"try {{ Remove-Item -LiteralPath '{quoted}' -Force -ErrorAction Stop; break }} \""""),
    }


def test_the_program_contains_no_network_access():
    """Hard rule: fully offline."""
    network = re.compile(r"^\s*(?:import|from)\s+(?:socket|ssl|http|urllib|requests|ftplib|smtplib|webbrowser)\b", re.M)
    for path in Path(mover.__file__).parent.glob("*.py"):
        assert not network.search(path.read_text(encoding="utf-8")), path.name


def test_protected_file_never_moves_even_if_ticked(tmp_path, stop, events):
    root, out = tmp_path / "Bilder", tmp_path / "out"
    a = make_photo(root / "a.jpg", 1)
    b = make_photo(root / "Archiv" / "b.jpg", 2)
    c = make_photo(root / "c.jpg", 3)
    group = {"type": "similar", "original": {"path": str(a)},
             "also_keep": [{"path": str(b), "protected": True}], "duplicates": [{"path": str(c)}]}
    approved = build_approved_groups([group], [{str(b), str(c)}])
    assert [d["path"] for d in approved[0]["duplicates"]] == [str(c)]
    assert [k["path"] for k in approved[0]["also_keep"]] == [str(b)]
    move(root, out, approved, stop, events)
    assert a.exists() and b.exists() and not c.exists()
