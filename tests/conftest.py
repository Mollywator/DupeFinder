import os
import shutil
import threading

import numpy as np
import pytest
from PIL import Image


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep progress files and journals out of the real data folder."""
    home = tmp_path / "_appdata"
    monkeypatch.setenv("DUPEFINDER_HOME", str(home))
    return home


class Recorder(list):
    def __call__(self, msg):
        self.append(msg)

    def last(self, kind):
        return next(m[1] for m in reversed(self) if m[0] == kind)

    def kinds(self):
        return [m[0] for m in self]


@pytest.fixture
def events():
    return Recorder()


@pytest.fixture
def stop():
    return threading.Event()


def make_photo(path, seed, size=(640, 480), quality=95):
    """A structured random image — distinct seeds give visually distinct pictures."""
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 256, (36, 48, 3), dtype=np.uint8)  # photo-like detail at all frequencies
    img = Image.fromarray(small).resize(size, Image.BICUBIC)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() in (".jpg", ".jpeg"):
        img.save(path, quality=quality)
    else:
        img.save(path)
    return path


def make_pair(root):
    """An older original plus a byte-identical copy in another folder."""
    original = make_photo(root / "2020" / "foto.jpg", 1)
    copy = root / "Kopien" / "foto.jpg"
    copy.parent.mkdir(parents=True)
    shutil.copy(original, copy)
    os.utime(original, (1_000_000, 1_000_000))
    return original, copy


@pytest.fixture(autouse=True)
def hidden_windows(monkeypatch):
    """
    Keep every test window hidden and unable to take focus, so the suite can
    run while someone uses the PC (a full-screen game loses focus to any new
    window). Set DUPEFINDER_SHOW_WINDOWS=1 to watch the windows instead.
    """
    if os.environ.get("DUPEFINDER_SHOW_WINDOWS") == "1":
        return
    try:
        import tkinter
        from tkinter import commondialog
    except ImportError:
        return

    def noop(*_args, **_kwargs):
        return None

    def hidden_init(original):
        def init(self, *args, **kwargs):
            original(self, *args, **kwargs)
            tkinter.Wm.wm_withdraw(self)  # before Tk maps the window at the next idle
        return init

    original_state = tkinter.Wm.wm_state

    def state(self, newstate=None):
        if newstate in (None, "withdrawn", "iconic"):
            return original_state(self, newstate)
        return None

    monkeypatch.setattr(tkinter.Tk, "__init__", hidden_init(tkinter.Tk.__init__))
    monkeypatch.setattr(tkinter.Toplevel, "__init__", hidden_init(tkinter.Toplevel.__init__))
    for name in ("wm_deiconify", "deiconify"):
        monkeypatch.setattr(tkinter.Wm, name, noop)
    for name in ("wm_state", "state"):
        monkeypatch.setattr(tkinter.Wm, name, state)
    for name in ("focus_force", "focus_set", "focus", "lift", "tkraise", "grab_set", "grab_set_global"):
        monkeypatch.setattr(tkinter.Misc, name, noop)

    def no_dialog(self, **_options):
        raise AssertionError(f"a {type(self).__name__} dialog would open and take focus; patch it in the test")

    monkeypatch.setattr(commondialog.Dialog, "show", no_dialog)
