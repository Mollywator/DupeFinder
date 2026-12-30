"""
Duplicate detection.

Phases 1-3 find byte-identical files (size -> 64 KB partial hash -> full hash).
Phase 4 finds visually similar images via perceptual hashing.

Fully local — no network calls, and importing this module changes no global
Pillow setting, so other programs can use it as a library. Progress is reported through ``emit``, which
receives tuples such as ("status", text) or ("progress", current, total, phase);
the GUI feeds them from a queue.
"""

import hashlib
import io
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import storage

try:
    import numpy as np
    from PIL import Image, ImageCms, ImageFilter, ImageOps
    import imagehash

    from .similarity import cluster_similar

    PERCEPTUAL_AVAILABLE = True
except ImportError:  # pragma: no cover - the packaged build always has them
    PERCEPTUAL_AVAILABLE = False

EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif", ".webp", ".heic", ".heif",
    ".cr2", ".nef", ".arw", ".dng",
    ".mp4", ".mov", ".avi", ".mkv",
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif", ".webp"}

# HEIC needs a decoder Pillow does not ship with; register it when present so
# iPhone photos take part in the visual comparison instead of exact-match only.
try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    IMAGE_EXTENSIONS |= {".heic", ".heif"}
except ImportError:
    pass


def allow_large_images():
    """
    Lift Pillow's decompression-bomb limit for this process.

    Photo libraries contain panoramas and scans far beyond it. The desktop app
    calls this because it only reads the user's own files; a program that uses
    this module as a library decides for itself.
    """
    if PERCEPTUAL_AVAILABLE:
        Image.MAX_IMAGE_PIXELS = None


PARTIAL_HASH_SIZE = 65536  # 64 KB
# 256-bit perceptual hash. Calibrated on ~1,300 real phone photos: the 64-bit
# hash needed a looser threshold to catch every re-encoded copy and then also
# grabbed twice as many burst shots, while 256 bits separates the two cleanly.
HASH_SIZE = 16
HASH_BITS = HASH_SIZE * HASH_SIZE
PHASH_KEY = "phash16b"  # cache key; bumped whenever the hashing rules change
# Images this small or this flat carry no usable perceptual hash.
MIN_SIMILAR_SIDE = 32
MIN_DETAIL_STD = 3.0
# Pixel verification for the "same photo" level — calibrated on public sample
# images (see looks_identical).
VERIFY_CAP = 512
VERIFY_BLUR = 1.0
VERIFY_LEVEL = 48
# Copies this large carry little compression noise, so fainter edits show.
VERIFY_FINE_SIDE = 1000
VERIFY_FINE_LEVEL = 32
VERIFY_MAX_PERCENT = 0.005
# Average colour per tile: compression noise cancels out within a tile, an edit
# of brightness, contrast or colour does not.
VERIFY_TILE = 32
VERIFY_TILE_SHIFT = 4.5
# Formats whose further frames are content. (Phones store extra frames such as
# depth maps in JPEG/HEIC; those do not make a photo an animation.)
ANIMATED_FORMATS = {"GIF", "PNG", "WEBP", "TIFF"}
# Re-encoding alone moves a 256-bit hash by up to ~3 %, so "100 %" in the UI
# means "the same photo in any quality", not "bit-identical hash".
IDENTICAL_SIMILARITY = 97
AUTOSAVE_SECONDS = 60
IO_WORKERS = 8


# ─── Paths ────────────────────────────────────────────────────────────────

def norm(path):
    return os.path.normcase(os.path.abspath(str(path)))


def is_within(path, root):
    try:
        return os.path.commonpath([norm(path), norm(root)]) == norm(root)
    except ValueError:  # different drives
        return False


def validate_paths(scan_path, output_path, protected_path=None):
    """Return a German error message, or None when the paths are usable."""
    if not scan_path or not Path(scan_path).is_dir():
        return "Der Such-Ordner existiert nicht."
    if not output_path:
        return "Bitte einen Ordner für aussortierte Dateien angeben."
    if norm(scan_path) == norm(output_path):
        return "Such-Ordner und Aussortiert-Ordner dürfen nicht derselbe Ordner sein."
    if is_within(scan_path, output_path):
        return "Der Such-Ordner darf nicht im Aussortiert-Ordner liegen."
    if protected_path:
        if not Path(protected_path).is_dir():
            return "Der Ordner bei „Nie verschieben“ existiert nicht."
        if norm(protected_path) == norm(scan_path):
            return ("„Nie verschieben“ darf nicht der ganze Such-Ordner sein – dann gäbe es nichts "
                    "auszusortieren. Wähle einen Unterordner, z. B. dein sortiertes Fotoarchiv.")
        if not is_within(protected_path, scan_path):
            return ("Der Ordner bei „Nie verschieben“ muss im Such-Ordner liegen, "
                    "sonst wird er gar nicht durchsucht.")
        if is_within(protected_path, output_path):
            return "Der Ordner bei „Nie verschieben“ darf nicht im Aussortiert-Ordner liegen."
    return None


def protect_groups(groups, protected_path):
    """
    Keep every file under ``protected_path`` where it is.

    Protected files leave the move list of their group and are kept next to the
    suggestion (``also_keep``, marked ``"protected": True``). In a group of exact
    copies the oldest protected copy becomes the file to keep instead: every
    copy is the same picture, so the copy in the user's sorted archive stays and
    the stray one elsewhere moves. Similar groups keep their suggestion, so
    protection only ever takes files off the move list there. Groups left with
    nothing to move are dropped.
    """
    if not protected_path:
        return groups

    def guarded(record):
        return is_within(record["path"], protected_path)

    result = []
    for group in groups:
        group = normalize_group(dict(group))
        original = group["original"]
        files = [original] + group.get("also_keep", []) + group["duplicates"]
        if not any(guarded(f) for f in files):
            result.append(group)
            continue
        safe = [dict(f, protected=True) for f in files if guarded(f)]
        rest = [f for f in files if not guarded(f)]
        if group["type"] == "exact":
            # Exact groups are ordered oldest first, so safe[0] is the oldest protected copy.
            keep, also_keep, duplicates = safe[0], safe[1:], rest
        else:
            keep = dict(original, protected=True) if guarded(original) else original
            also_keep = [f for f in safe if f["path"] != original["path"]]
            duplicates = [f for f in rest if f["path"] != original["path"]]
        if not duplicates:
            continue
        group.update(original=keep, also_keep=also_keep, duplicates=duplicates)
        result.append(group)
    return result


# ─── Hashing ──────────────────────────────────────────────────────────────

def partial_hash(filepath, size=PARTIAL_HASH_SIZE):
    h = hashlib.sha256()
    try:
        with open(filepath, "rb") as f:
            h.update(f.read(size))
    except OSError:
        return None
    return h.hexdigest()


def full_hash(filepath):
    h = hashlib.sha256()
    try:
        with open(filepath, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def perceptual_info(filepath):
    """
    Return (phash hex, pixel count), or None when the image must not take part
    in the similarity comparison at all.

    Excluded are images too small or too flat to carry a meaningful hash: a
    1x1, 8x45 or single-colour image resembles every other one of its kind, so
    a folder of accidental mini-screenshots used to end up in one big group.
    Those files are still found as exact copies.
    """
    if not PERCEPTUAL_AVAILABLE:
        return None
    try:
        with Image.open(filepath) as img:
            width, height = img.size
            pixels = width * height
            if min(width, height) < MIN_SIMILAR_SIDE:
                return None
            # JPEG draft mode decodes at a fraction of the size; phash shrinks
            # to 64x64 anyway, so this is a large speedup for no accuracy loss.
            img.draft("RGB", (256, 256))
            # Phones often store rotation as an EXIF flag while messengers bake it
            # into the pixels; without this the two copies never match.
            img = ImageOps.exif_transpose(img).convert("RGB")
            if np.asarray(img.convert("L").resize((64, 64))).std() < MIN_DETAIL_STD:
                return None
            return str(imagehash.phash(img, hash_size=HASH_SIZE)), pixels
    except Exception:
        return None


def _image_size(filepath):
    with Image.open(filepath) as img:
        return img.size


def _to_srgb(img, icc_profile):
    """Phones save in wider colour spaces; the same colour then has other numbers."""
    if not icc_profile or img.mode not in ("RGB", "RGBA"):
        return img
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        return ImageCms.profileToProfile(img, source, ImageCms.createProfile("sRGB"), outputMode=img.mode)
    except (ImageCms.PyCMSError, OSError, ValueError):
        return img  # damaged profile: compare the plain values


def _compare_pixels(filepath, size=None):
    """
    Load an image for pixel comparison: oriented, sRGB, scaled, slightly blurred.
    Four channels — transparency is part of the picture.
    """
    with Image.open(filepath) as img:
        if img.format in ANIMATED_FORMATS and getattr(img, "n_frames", 1) > 1:
            raise ValueError("only the first frame would be compared")
        icc_profile = img.info.get("icc_profile")
        img.draft("RGB", (VERIFY_CAP, VERIFY_CAP))
        img = _to_srgb(ImageOps.exif_transpose(img), icc_profile).convert("RGBA")
        # Colours hidden under full transparency are not visible, so they do not count.
        visible = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        visible.putalpha(img.getchannel("A"))
        img = visible
        if size is None:
            scale = min(1.0, VERIFY_CAP / max(img.size))
            size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        return np.asarray(
            img.resize(size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(VERIFY_BLUR)), dtype=np.int16
        ), size


def looks_identical(path_a, path_b):
    """
    True when two images differ only the way re-encoding and resizing differ.

    The perceptual hash describes coarse brightness patterns, so it cannot see
    a thin line painted into a picture or a changed word in a screenshot. This
    compares the pixels themselves, blurred so that compression noise drops
    out, and counts how much of the image is strongly different. Measured on
    public sample images: re-encoded, resized and re-compressed copies score
    0.000 %, a painted stroke 0.27 %, a changed line of text 0.011-0.025 %.

    A second check catches edits that are weak everywhere (brighter, recoloured,
    black and white): the colour shift that 90 % of all tiles stay below.
    Measured on 34 photos: at most 3.4 for copies, 9 and more for brightness
    +12 %, contrast +15 % or changed colours.

    Animations never count as identical; their exact copies are found by hash.
    """
    try:
        # Compare at the resolution of the smaller image — the detail the
        # lower-quality copy actually carries.
        (_, longest, small), (_, _, large) = sorted(
            (w * h, max(w, h), str(p)) for p in (path_a, path_b) for w, h in [_image_size(p)])
        a, size = _compare_pixels(small)
        b, _ = _compare_pixels(large, size)
    except Exception:
        return False
    if a.shape != b.shape:
        return False
    difference = a - b
    level = VERIFY_FINE_LEVEL if longest >= VERIFY_FINE_SIDE else VERIFY_LEVEL
    strong = float((np.abs(difference).max(axis=2) > level).mean() * 100)
    return strong <= VERIFY_MAX_PERCENT and _tile_shift(difference) <= VERIFY_TILE_SHIFT


def _tile_shift(difference):
    rows = np.arange(0, difference.shape[0], VERIFY_TILE)
    cols = np.arange(0, difference.shape[1], VERIFY_TILE)
    sums = np.add.reduceat(np.add.reduceat(difference.astype(np.float64), rows, axis=0), cols, axis=1)
    heights = np.diff(np.append(rows, difference.shape[0]))
    widths = np.diff(np.append(cols, difference.shape[1]))
    means = sums / (heights[:, None] * widths[None, :])[:, :, None]
    return float(np.percentile(np.abs(means).max(axis=2), 90))


def format_size(size_bytes):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} PB"


# ─── Similarity levels ────────────────────────────────────────────────────

def max_distance_for(threshold_percent):
    effective = min(threshold_percent, IDENTICAL_SIMILARITY)
    return int((1.0 - effective / 100) * HASH_BITS)


# What each slider range finds, measured on ~1,300 real phone photos
# (same photo re-encoded / resized, pairs shot <=2 s apart, seconds, minutes,
# hours and days apart). Shown to the user under the slider.
LEVEL_DESCRIPTIONS = [
    (97, "Nur dasselbe Bild in anderer Größe oder Qualität (verkleinert, per WhatsApp verschickt, "
         "stärker komprimiert). Vorgeschlagen zum Behalten wird die höchste Auflösung, bei Gleichstand die "
         "älteste Datei. Jeder Treffer wird zusätzlich "
         "Pixel für Pixel geprüft: hineingemalte Striche, geänderter Text, andere Helligkeit oder Farben und "
         "eine andere Kopfhaltung fallen dabei auf und werden nicht vorgeschlagen."),
    (93, "Zusätzlich leicht bearbeitete Fassungen (heller oder dunkler) und einzelne fast identische "
         "Serienfotos aus derselben Sekunde."),
    (88, "Zusätzlich Serienfotos mit kleinen Unterschieden wie geschlossene Augen oder leicht gedrehter Kopf "
         "(etwa 4 von 10 solcher Serienbilder). Bitte in der Vorschau genau ansehen."),
    (80, "Findet die meisten Serienfotos (etwa 6 von 10) und vereinzelt Fotos, die einige Sekunden "
         "auseinander liegen. Hier ist Prüfen in der Vorschau Pflicht."),
]
LEVEL_FOOTNOTE = ("Unter 97 % entfällt die Pixelprüfung, dann können auch leicht veränderte Bilder dabei sein. "
                  "Nie gefunden (gemessen bis 70 %): Bilder, die Minuten, Stunden oder Tage auseinander liegen. "
                  "Nicht erkannt: zugeschnittene Bilder und Bilder mit Rand. Sehr kleine (unter 32 Pixel) und "
                  "einfarbige Bilder werden nur auf exakte Kopien geprüft.")


def describe_level(threshold_percent):
    for minimum, text in LEVEL_DESCRIPTIONS:
        if threshold_percent >= minimum:
            return text
    return LEVEL_DESCRIPTIONS[-1][1]


# ─── Scan ─────────────────────────────────────────────────────────────────

class _Cache:
    """Hash cache keyed by path, invalidated when size or mtime change."""

    def __init__(self, entries):
        self.entries = entries

    def get(self, path, stats):
        size, mtime = stats
        entry = self.entries.get(path)
        if entry is not None and entry.get("size") == size and entry.get("mtime") == mtime:
            return entry
        entry = {"size": size, "mtime": mtime}
        self.entries[path] = entry
        return entry


class _Scan:
    def __init__(self, scan_path, output_path, stop_event, emit, resume_data, persist):
        self.scan_path = scan_path
        self.output_path = output_path
        self.stop_event = stop_event
        self.emit = emit
        self.persist = persist
        # Entries are keyed by full path and checked against size and date, so
        # they stay valid when a parent or subfolder is scanned next.
        self.cache = _Cache((resume_data or {}).get("file_hashes") or {})
        self.last_save = time.monotonic()

    def stopped(self):
        if not self.stop_event.is_set():
            return False
        if self.persist:
            self.save_partial()
            self.emit(("log", "Zwischenstand gespeichert."))
            self.emit(("stopped", None))
        else:
            self.emit(("stopped", {"file_hashes": self.cache.entries}))
        return True

    def save_partial(self):
        storage.save_progress({
            "scan_path": self.scan_path,
            "output_path": self.output_path,
            "file_hashes": self.cache.entries,
            "scan_complete": False,
            "last_updated": datetime.now().isoformat(timespec="seconds"),
        })
        self.last_save = time.monotonic()

    def autosave(self):
        if self.persist and time.monotonic() - self.last_save > AUTOSAVE_SECONDS:
            self.save_partial()

    def current_entries(self, stats):
        """
        The cache without files that no longer exist, so it does not collect
        every path ever seen. This scan just listed its own folder; elsewhere
        only files that are certainly gone are dropped, not those on a drive
        that happens to be unplugged.
        """
        root = os.path.join(norm(self.scan_path), "")
        kept = {k: v for k, v in self.cache.entries.items() if k in stats or not norm(k).startswith(root)}
        gone = storage.missing_files(k for k in kept if k not in stats)
        return {k: v for k, v in kept.items() if k not in gone}

    def fill_cache(self, files, stats, key, compute, label):
        """
        Compute ``key`` for every file whose cache entry lacks it.

        Runs on a thread pool: on a network drive nearly all of the time is spent
        waiting for the NAS, and hashing releases the GIL, so several files in
        flight at once are many times faster than one after another. Results are
        written back on this thread only. Returns False when cancelled.
        """
        total = len(files)
        todo = [fp for fp in files if key not in self.cache.get(str(fp), stats[str(fp)])]
        done = total - len(todo)
        self.emit(("progress", done, total, label))
        with ThreadPoolExecutor(max_workers=IO_WORKERS) as pool:
            for start in range(0, len(todo), IO_WORKERS * 4):
                if self.stopped():
                    return False
                batch = todo[start:start + IO_WORKERS * 4]
                for fp, values in zip(batch, pool.map(_safe(compute), batch)):
                    if values is None:
                        self.emit(("log", f"WARNUNG: Nicht lesbar: {fp}"))
                    else:
                        self.cache.entries[str(fp)].update(values)
                done += len(batch)
                self.emit(("progress", done, total, label))
                self.emit(("current_file", str(batch[-1])))
                self.autosave()
        return not self.stopped()


def _safe(compute):
    def run(fp):
        try:
            return compute(fp)
        except Exception:
            return None
    return run


def _as_entry(key, value):
    return {key: value} if value else None


def _dots(number):
    return f"{number:,}".replace(",", ".")


def _walk(root, output_path, emit):
    """
    Yield (path, size, mtime) for every supported file below ``root``.

    Size and date come from the directory listing itself (os.scandir). Asking
    for them per file costs one network round trip each: measured on a NAS
    share, 1,974 files took 272 s that way versus 8 s from the listing.
    """
    stack = [root]
    while stack:
        directory = stack.pop()
        if is_within(directory, output_path):
            continue
        try:
            with os.scandir(directory) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            emit(("log", f"WARNUNG: Ordner nicht lesbar: {directory}"))
            continue
        subdirs = []
        for entry in entries:
            try:
                # Links and junctions lead to files that are already reachable
                # elsewhere; following them would report a file as its own duplicate.
                if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                    emit(("log", f"Verknüpfung übersprungen: {entry.path}"))
                    continue
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append(entry.path)
                elif os.path.splitext(entry.name)[1].lower() in EXTENSIONS:
                    st = entry.stat(follow_symlinks=False)
                    yield Path(entry.path), st.st_size, int(st.st_mtime)
            except OSError:
                emit(("log", f"WARNUNG: Nicht lesbar: {entry.path}"))
        stack.extend(reversed(subdirs))


def _file_record(path, stats, **extra):
    record = {"path": str(path), "size": stats[0], "mtime": stats[1]}
    record.update(extra)
    return record


def scan(scan_path, output_path, stop_event, emit, resume_data=None, similarity_threshold=None, *, persist=True,
         protected_path=None):
    """
    Run a full scan. Emits ("done", summary) on success.

    Files under ``protected_path`` are never proposed for moving (see
    ``protect_groups``).

    With ``persist=False`` nothing is written to disk. To resume or speed up a
    later scan, pass ``{"file_hashes": summary["file_hashes"]}`` as ``resume_data``;
    a cancelled scan hands the same dict out with ("stopped", ...).
    """
    s = _Scan(scan_path, output_path, stop_event, emit, resume_data, persist)

    # ── Phase 1: collect files with size and date ────────────────────────
    emit(("status", "Phase 1: Dateien werden gesammelt..."))
    all_files = []
    stats = {}
    size_map = defaultdict(list)
    for fp, size, mtime in _walk(scan_path, output_path, emit):
        all_files.append(fp)
        stats[str(fp)] = (size, mtime)
        # Empty files all hash alike but are not copies of one another.
        if size > 0:
            size_map[size].append(fp)
        if len(all_files) % 500 == 0:
            if s.stopped():
                return
            emit(("current_file", str(fp.parent)))
            emit(("progress", 0, 0, f"{_dots(len(all_files))} Dateien gefunden"))
    if s.stopped():
        return
    total = len(all_files)
    emit(("log", f"{_dots(total)} Dateien gefunden."))

    candidates = [fp for files in size_map.values() if len(files) >= 2 for fp in files]

    # ── Phase 2 + 3: partial, then full hash ─────────────────────────────
    def hash_phase(files, key, func, label):
        if not s.fill_cache(files, stats, key, lambda fp: _as_entry(key, func(fp)), label):
            return None
        groups = defaultdict(list)
        for fp in files:
            value = s.cache.entries[str(fp)].get(key)
            if value:
                groups[(stats[str(fp)][0], value)].append(fp)
        return [fp for group in groups.values() if len(group) >= 2 for fp in group]

    emit(("status", "Phase 2: Dateianfänge vergleichen..."))
    partial_matches = hash_phase(candidates, "partial_hash", partial_hash, "Teil-Prüfsumme")
    if partial_matches is None:
        return

    emit(("status", "Phase 3: Dateien vollständig vergleichen..."))
    full_matches = hash_phase(partial_matches, "full_hash", full_hash, "Prüfsumme")
    if full_matches is None:
        return
    by_hash = defaultdict(list)
    for fp in full_matches:
        by_hash[s.cache.entries[str(fp)]["full_hash"]].append(fp)
    full_groups = list(by_hash.values())

    # ── Exact duplicates ─────────────────────────────────────────────────
    exact_groups = []
    exact_dupe_paths = set()
    saved_bytes = 0
    for files in full_groups:
        # Oldest file is the original; on a tie the shorter path (less nested).
        files.sort(key=lambda f: (stats[str(f)][1], len(str(f)), str(f)))
        original, dupes = files[0], files[1:]
        group = {
            "type": "exact",
            "hash": s.cache.entries[str(original)]["full_hash"],
            "original": _file_record(original, stats[str(original)]),
            "duplicates": [_file_record(d, stats[str(d)]) for d in dupes],
        }
        for d in dupes:
            exact_dupe_paths.add(str(d))
            saved_bytes += stats[str(d)][0]
        exact_groups.append(group)
    total_dupes = len(exact_dupe_paths)
    emit(("log", f"{total_dupes:,} exakte Duplikate gefunden.".replace(",", ".")))

    # ── Phase 4: visual similarity ───────────────────────────────────────
    similar_groups = []
    total_similar = 0
    if similarity_threshold is not None and PERCEPTUAL_AVAILABLE:
        emit(("status", "Phase 4: Ähnliche Bilder suchen..."))
        max_distance = max_distance_for(similarity_threshold)
        images = [
            fp for fp in all_files
            if fp.suffix.lower() in IMAGE_EXTENSIONS
            and str(fp) in stats and stats[str(fp)][0] > 0
            and str(fp) not in exact_dupe_paths
        ]
        emit(("log", f"{len(images):,} Bilder werden auf Ähnlichkeit geprüft (Schwelle {similarity_threshold} %).".replace(",", ".")))

        def compute(fp):
            info = perceptual_info(fp)
            # Undecodable images are cached as such, so they are not retried every scan.
            return {PHASH_KEY: info[0], "pixels": info[1]} if info else {PHASH_KEY: None, "pixels": 0}

        if not s.fill_cache(images, stats, PHASH_KEY, compute, "Ähnlichkeit"):
            return
        hashed = []  # (path, phash, pixels)
        for fp in images:
            entry = s.cache.entries[str(fp)]
            if entry.get(PHASH_KEY):
                hashed.append((fp, entry[PHASH_KEY], entry["pixels"]))

        emit(("status", "Phase 4: Bilder werden verglichen..."))
        emit(("progress", 0, 1, "Vergleichen"))
        # Highest resolution wins; on a tie the OLDEST file, because an edited
        # copy (a stroke painted in) is newer and can even be the larger file.
        priority = [(-px, stats[str(fp)][1], -stats[str(fp)][0], str(fp)) for fp, _, px in hashed]
        clusters = cluster_similar([h for _, h, _ in hashed], priority, max_distance)

        # At the "same photo" level the hash alone is not enough: confirm pixel
        # by pixel, so a painted stroke or a changed word is never proposed.
        verify = similarity_threshold >= IDENTICAL_SIMILARITY
        rejected = 0
        if verify and clusters:
            emit(("status", "Phase 4: Treffer werden Pixel für Pixel geprüft..."))
            pairs = [(hashed[c][0], hashed[m][0]) for c, ms in clusters for m in ms]
            keep = {}
            with ThreadPoolExecutor(max_workers=IO_WORKERS) as pool:
                for start in range(0, len(pairs), IO_WORKERS * 4):
                    if s.stopped():
                        return
                    batch = pairs[start:start + IO_WORKERS * 4]
                    for pair, ok in zip(batch, pool.map(lambda p: looks_identical(*p), batch)):
                        keep[pair] = ok
                    emit(("progress", start + len(batch), len(pairs), "Pixelprüfung"))
            checked = clusters
            clusters = []
            for center, members in checked:
                confirmed = [m for m in members if keep.get((hashed[center][0], hashed[m][0]))]
                rejected += len(members) - len(confirmed)
                if confirmed:
                    clusters.append((center, confirmed))

        for center, members in clusters:
            best = hashed[center]
            group = {
                "type": "similar",
                "original": _file_record(best[0], stats[str(best[0])], pixels=best[2]),
                "duplicates": [
                    _file_record(hashed[m][0], stats[str(hashed[m][0])], pixels=hashed[m][2])
                    for m in members
                ],
            }
            for m in members:
                saved_bytes += stats[str(hashed[m][0])][0]
            total_similar += len(members)
            similar_groups.append(group)
        emit(("log", f"{_dots(total_similar)} ähnliche Bilder in {_dots(len(similar_groups))} Gruppen gefunden."))
        if rejected:
            emit(("log", f"{_dots(rejected)} Treffer verworfen: bei der Pixelprüfung doch nicht gleich."))

    if protected_path:
        exact_groups = protect_groups(exact_groups, protected_path)
        similar_groups = protect_groups(similar_groups, protected_path)
        total_dupes = sum(len(g["duplicates"]) for g in exact_groups)
        total_similar = sum(len(g["duplicates"]) for g in similar_groups)
        saved_bytes = sum(d["size"] for g in exact_groups + similar_groups for d in g["duplicates"])
        emit(("log", f"Geschützter Ordner bleibt unangetastet: {protected_path}"))

    file_hashes = s.current_entries(stats)
    if persist:
        write_report(scan_path, output_path, exact_groups, similar_groups, total_dupes, total_similar, saved_bytes)
        storage.save_progress({
            "scan_path": scan_path,
            "output_path": output_path,
            "file_hashes": file_hashes,
            "duplicate_groups": exact_groups,
            "similar_groups": similar_groups,
            "total_dupes": total_dupes,
            "total_similar": total_similar,
            "saved_bytes": saved_bytes,
            "similarity_threshold": similarity_threshold,
            "scan_complete": True,
            "last_updated": datetime.now().isoformat(timespec="seconds"),
        })

    emit(("done", {
        "duplicates": total_dupes,
        "similar": total_similar,
        "saved_bytes": saved_bytes,
        "groups": exact_groups,
        "similar_groups": similar_groups,
        "file_hashes": file_hashes,
    }))


def write_report(scan_path, output_path, exact_groups, similar_groups, total_dupes, total_similar, saved_bytes):
    lines = [
        f"DupeFinder Bericht — {datetime.now().strftime('%d.%m.%Y %H:%M')}",
        f"Such-Ordner:       {scan_path}",
        f"Aussortiert-Ordner: {output_path}",
        "=" * 60, "",
        "EXAKTE DUPLIKATE (Byte für Byte identisch)",
        "-" * 40, "",
    ]
    for g in exact_groups:
        lines.append(f"  Behalten:    {g['original']['path']}")
        lines.extend(f"  Geschützt:   {k['path']}" for k in g.get("also_keep", []))
        lines.extend(f"  Duplikat:    {d['path']}" for d in g["duplicates"])
        lines.append("")
    if similar_groups:
        lines += ["", "ÄHNLICHE BILDER", "-" * 40, ""]
        for g in similar_groups:
            lines.append(f"  Vorschlag:   {g['original']['path']}")
            lines.extend(f"  Geschützt:   {k['path']}" for k in g.get("also_keep", []))
            lines.extend(f"  Ähnlich:     {d['path']}" for d in g["duplicates"])
            lines.append("")
    lines += [
        "=" * 60,
        f"Gesamt: {total_dupes + total_similar} Duplikate ({total_dupes} exakt, {total_similar} ähnlich), "
        f"{format_size(saved_bytes)} freizugeben.",
    ]
    try:
        storage.report_file().write_text("\n".join(lines), encoding="utf-8")
    except OSError:
        pass


def normalize_group(group):
    """Accept groups saved by the pre-1.0 script, where 'original' was a plain path."""
    original = group.get("original")
    if isinstance(original, str):
        group["original"] = {"path": original}
    group.setdefault("type", "exact")
    return group
