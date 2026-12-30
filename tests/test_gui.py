"""Smoke tests: the windows open in every state the program can start in."""

import os
import shutil
import time

import pytest

from conftest import make_pair, make_photo
from dupefinder import mover, scanner, storage

if os.environ.get("CI") is None:  # CI must run these; a silent skip there would hide a broken start
    pytest.importorskip("tkinter", reason="Python without Tk", exc_type=ImportError)
    pytest.importorskip("customtkinter", reason="installed without the gui extra", exc_type=ImportError)

import tkinter

from dupefinder import gui
from dupefinder.review import ReviewWindow


@pytest.fixture
def start(monkeypatch):
    """Start the main window; callback errors fail the test instead of being printed."""
    apps, errors = [], []
    monkeypatch.setattr(tkinter.Tk, "report_callback_exception", lambda _self, _type, e, _tb: errors.append(e))

    def run():
        for attempt in range(5):
            try:
                app = gui.DupeFinderApp()
                break
            except tkinter.TclError as e:
                if os.environ.get("CI") is None and "display" in str(e):
                    pytest.skip("no display")
                # Tk on Windows sporadically fails to read its own script files when many
                # interpreters are created in one process; the program creates only one.
                if "usable" not in str(e) or attempt == 4:
                    raise
                time.sleep(0.5)
            except Exception:
                tkinter._default_root.destroy()  # a half-built window would break the next test too
                raise
        apps.append(app)
        app.update()
        return app

    yield run
    for app in apps:
        app.destroy()
    assert errors == []


def enabled(button):
    return button.cget("state") == "normal"


def log_of(app):
    return app.log_text.get("1.0", "end")


def finish(app):
    """Run the event loop until the worker thread is done and its messages are handled."""
    app.worker.join(timeout=30)
    app._poll()
    app.update()


@pytest.fixture
def library(tmp_path, stop, events):
    """A scanned folder with one exact copy, its result stored as after a real search."""
    root, out = tmp_path / "Bilder", tmp_path / "out"
    original, copy = make_pair(root)
    scanner.scan(str(root), str(out), stop, events, None, 100)
    return root, out, original, copy


def move_all(library, stop, events):
    root, out, *_ = library
    mover.move_duplicates(str(root), str(out), events.last("done")["groups"], stop, events)
    storage.clear_results(storage.load_progress())


def test_first_start(start):
    app = start()
    if os.environ.get("DUPEFINDER_SHOW_WINDOWS") != "1":
        assert not app.winfo_viewable()  # tests must never pull focus from the user's screen
    assert enabled(app.start_btn)
    assert not enabled(app.move_btn) and not enabled(app.undo_btn)


def test_start_with_finished_scan(start, library):
    app = start()
    assert enabled(app.move_btn)
    assert "1 exakte" in log_of(app)


def test_start_after_a_move_and_undo(start, library, stop, events, monkeypatch):
    """1.4.0 crashed here on every start."""
    copy = library[3]
    move_all(library, stop, events)
    assert not copy.exists()

    app = start()
    assert "Im Aussortiert-Ordner liegen noch 1 Dateien" in log_of(app)
    assert enabled(app.undo_btn)

    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)
    app._undo()
    finish(app)
    assert copy.exists()
    assert not enabled(app.undo_btn)


def test_start_after_the_output_folder_was_deleted(start, library, stop, events):
    move_all(library, stop, events)
    shutil.rmtree(library[1])
    app = start()
    assert not enabled(app.undo_btn)
    assert "liegen noch" not in log_of(app)


def test_search_from_the_window(start, library):
    app = start()
    app.scan_var.set(str(library[0]))
    app.output_var.set(str(library[1]))
    app._start_scan()
    finish(app)
    assert enabled(app.move_btn)
    assert "Suche fertig" in log_of(app)


def test_review_window_shows_every_group(start, tmp_path):
    a, b = make_photo(tmp_path / "a.jpg", 1), make_photo(tmp_path / "b.jpg", 2)
    broken = tmp_path / "c.jpg"
    broken.write_bytes(b"no image")
    groups = [
        {"type": "exact", "original": {"path": str(a)}, "duplicates": [{"path": str(b)}]},
        {"type": "similar", "original": {"path": str(b)}, "duplicates": [{"path": str(broken)}]},
    ]
    results = []
    window = ReviewWindow(start(), groups, results.append)
    assert window.title() == "Duplikate prüfen"
    window.update()
    if os.environ.get("DUPEFINDER_SHOW_WINDOWS") != "1":
        assert not window.winfo_viewable()
    window._next()
    window._keep_all()
    window._finish()
    assert [g["original"]["path"] for g in results[0]] == [str(a)]


def test_review_never_gives_up_the_last_file(start, tmp_path):
    a, b = make_photo(tmp_path / "a.jpg", 1), make_photo(tmp_path / "b.jpg", 2)
    window = ReviewWindow(start(), [{"original": {"path": str(a)}, "duplicates": [{"path": str(b)}]}], print)
    window.vars[str(a)].set(True)
    window._toggle(str(a))
    assert window.decisions == [{str(b)}]


def test_review_locks_protected_files(start, tmp_path):
    a, b, c = (make_photo(tmp_path / f"{n}.jpg", i) for i, n in enumerate("abc", 1))
    group = {"type": "exact", "original": {"path": str(a), "protected": True},
             "also_keep": [{"path": str(b), "protected": True}], "duplicates": [{"path": str(c)}]}
    results = []
    window = ReviewWindow(start(), [group], results.append)
    window.vars[str(b)].set(True)
    window._toggle(str(b))
    assert window.decisions == [{str(c)}]
    window._finish()
    assert [d["path"] for d in results[0][0]["duplicates"]] == [str(c)]


def test_search_with_protected_folder(start, library):
    root, out, original, copy = library
    app = start()
    app.scan_var.set(str(root))
    app.output_var.set(str(out))
    app.protected_var.set(str(copy.parent))
    app._start_scan()
    finish(app)
    assert app.exact_groups[0]["original"]["path"] == str(copy)
    assert storage.load_settings()["protected_path"] == str(copy.parent)
