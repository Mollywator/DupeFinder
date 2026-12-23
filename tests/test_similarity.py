"""Similarity behaviour at the "same image" level (100 %) versus looser levels."""

import time

import numpy as np
import pytest
from PIL import Image, ImageCms, ImageDraw, ImageEnhance

from conftest import make_photo
from dupefinder import scanner, similarity


def run(root, out, stop, events, threshold):
    scanner.scan(str(root), str(out), stop, events, None, threshold)
    return events.last("done")


def save_copy(src, dest, size=None, quality=70):
    with Image.open(src) as img:
        if size:
            img = img.resize(size)
        img.save(dest, quality=quality)
    return dest


def test_quality_copy_is_still_found_at_100(tmp_path, stop, events):
    root = tmp_path / "Bilder"
    original = make_photo(root / "original.png", 3, size=(1200, 900))
    save_copy(original, root / "whatsapp.jpg", size=(600, 450))

    done = run(root, tmp_path / "out", stop, events, 100)
    assert done["similar"] == 1
    assert done["similar_groups"][0]["original"]["path"] == str(original)


def test_painted_stroke_is_not_proposed_at_100(tmp_path, stop, events):
    root = tmp_path / "Bilder"
    original = make_photo(root / "original.png", 4, size=(1200, 900))
    with Image.open(original) as img:
        edited = img.copy()
    ImageDraw.Draw(edited).line([(700, 100), (760, 600)], fill=(30, 120, 255), width=5)
    edited.save(root / "bemalt.png")

    assert run(root, tmp_path / "out", stop, events, 100)["similar"] == 0
    events.clear()
    # At a looser level it is meant to show up — there it is a "similar" image.
    assert run(root, tmp_path / "out", stop, events, 90)["similar"] == 1


def test_changed_text_in_a_screenshot_is_not_proposed_at_100(tmp_path, stop, events):
    root = tmp_path / "Bilder"
    root.mkdir(parents=True)
    for name, status in (("screenshot_a.png", "Status OK"), ("screenshot_b.png", "Status FEHLER")):
        img = Image.new("RGB", (900, 600), (22, 44, 55))
        d = ImageDraw.Draw(img)
        for row in range(10):
            y = 40 + row * 50
            d.rectangle([20, y, 700, y + 40], fill=(30, 60, 70) if row % 2 else (40, 70, 80))
            d.text((30, y + 12), f"Eintrag {row}  {status if row == 4 else 'Status OK'}", fill=(220, 220, 220))
        img.save(root / name)

    assert run(root, tmp_path / "out", stop, events, 100)["similar"] == 0


def test_tiny_and_flat_images_are_not_compared(tmp_path, stop, events):
    root = tmp_path / "Bilder"
    root.mkdir(parents=True)
    Image.new("RGB", (8, 45), (12, 12, 12)).save(root / "mini_a.png")
    Image.new("RGB", (1, 1), (0, 0, 0)).save(root / "mini_b.png")
    Image.new("RGB", (193, 12), (200, 200, 200)).save(root / "mini_c.png")
    Image.new("RGB", (243, 166), (0, 0, 0)).save(root / "schwarz.png")
    Image.new("RGB", (400, 300), (5, 5, 5)).save(root / "fast_schwarz.png")

    done = run(root, tmp_path / "out", stop, events, 100)
    assert done["similar"] == 0
    assert done["duplicates"] == 0


def test_verification_metric_separates_reencoding_from_edits(tmp_path):
    photo = make_photo(tmp_path / "foto.png", 5, size=(1000, 750))
    copy = save_copy(photo, tmp_path / "kopie.jpg", size=(500, 375), quality=55)
    with Image.open(photo) as img:
        edited = img.copy()
    ImageDraw.Draw(edited).line([(500, 80), (560, 500)], fill=(255, 60, 60), width=4)
    edited.save(tmp_path / "bemalt.png")

    assert scanner.looks_identical(photo, copy) is True
    assert scanner.looks_identical(photo, tmp_path / "bemalt.png") is False


def test_unreadable_file_never_counts_as_identical(tmp_path):
    photo = make_photo(tmp_path / "foto.png", 6)
    broken = tmp_path / "kaputt.png"
    broken.write_bytes(b"not an image")
    assert scanner.looks_identical(photo, broken) is False


def test_same_resolution_keeps_the_older_file(tmp_path, stop, events):
    """An edited copy is newer and can be the larger file — the original must win."""
    import os

    root = tmp_path / "Bilder"
    original = make_photo(root / "original.png", 8, size=(800, 600))
    with Image.open(original) as img:
        edited = img.copy()
    ImageDraw.Draw(edited).line([(400, 60), (430, 400)], fill=(30, 120, 255), width=3)
    edited.save(root / "bemalt.png")
    os.utime(original, (1_000_000, 1_000_000))
    os.utime(root / "bemalt.png", (2_000_000, 2_000_000))
    assert (root / "bemalt.png").stat().st_size > original.stat().st_size

    done = run(root, tmp_path / "out", stop, events, 90)
    assert done["similar"] == 1
    group = done["similar_groups"][0]
    assert group["original"]["path"] == str(original)
    assert [d["path"] for d in group["duplicates"]] == [str(root / "bemalt.png")]


# ─── 100 % means the same picture ─────────────────────────────────────────

def edited(path, dest, change):
    with Image.open(path) as img:
        change(img.convert("RGB")).save(dest)
    return dest


@pytest.mark.parametrize("name, change", [
    ("brighter", lambda i: ImageEnhance.Brightness(i).enhance(1.15)),
    ("darker", lambda i: ImageEnhance.Brightness(i).enhance(0.85)),
    ("contrast", lambda i: ImageEnhance.Contrast(i).enhance(1.25)),
    ("pale", lambda i: ImageEnhance.Color(i).enhance(0.6)),
    ("black_and_white", lambda i: i.convert("L").convert("RGB")),
])
def test_global_edits_are_not_identical(tmp_path, name, change):
    photo = make_photo(tmp_path / "foto.png", 5, size=(1200, 900))
    assert scanner.looks_identical(photo, edited(photo, tmp_path / f"{name}.png", change)) is False


@pytest.mark.parametrize("size, quality", [((1200, 900), 40), ((800, 600), 60), ((400, 300), 70)])
def test_copies_stay_identical(tmp_path, size, quality):
    for seed in range(5):
        photo = make_photo(tmp_path / f"{seed}.png", seed, size=(1200, 900))
        copy = save_copy(photo, tmp_path / f"{seed}.jpg", size=size, quality=quality)
        assert scanner.looks_identical(photo, copy) is True
        assert scanner.looks_identical(copy, photo) is True


def test_faint_stroke_is_not_identical_in_large_copies(tmp_path):
    photo = tmp_path / "foto.png"
    Image.radial_gradient("L").resize((1600, 1200)).convert("RGB").save(photo)

    def stroke(img):
        ImageDraw.Draw(img).line([(700, 300), (900, 900)], fill=(100, 100, 100), width=12)
        return img

    assert scanner.looks_identical(photo, edited(photo, tmp_path / "strich.png", stroke)) is False


def test_animation_never_counts_as_identical(tmp_path):
    photo = make_photo(tmp_path / "a.png", 1, size=(300, 200))
    with Image.open(photo) as first:
        frames = [first.convert("P"), Image.new("P", first.size)]
        frames[0].save(tmp_path / "still.gif")
        frames[0].save(tmp_path / "anim.gif", save_all=True, append_images=frames[1:])
    assert scanner.looks_identical(tmp_path / "still.gif", tmp_path / "still.gif") is True
    assert scanner.looks_identical(tmp_path / "still.gif", tmp_path / "anim.gif") is False


def test_transparency_is_part_of_the_picture(tmp_path):
    photo = make_photo(tmp_path / "a.png", 1)
    with Image.open(photo) as img:
        img = img.convert("RGBA")
        img.save(tmp_path / "opaque.png")
        img.paste((255, 255, 255, 0), (0, 0, 320, 480))
        img.save(tmp_path / "half.png")
        img.putalpha(255)
        img.save(tmp_path / "white.png")
    assert scanner.looks_identical(photo, tmp_path / "opaque.png") is True
    assert scanner.looks_identical(tmp_path / "white.png", tmp_path / "half.png") is False


def test_same_photo_in_another_colour_space_is_identical(tmp_path):
    """A profile with red and blue swapped stands in for a phone's wide colour space."""
    photo = make_photo(tmp_path / "a.png", 1)
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    swapped = profile.replace(b"rXYZ", b"?XYZ", 1).replace(b"bXYZ", b"rXYZ", 1).replace(b"?XYZ", b"bXYZ", 1)
    with Image.open(photo) as img:
        r, g, b = img.convert("RGB").split()
        Image.merge("RGB", (b, g, r)).save(tmp_path / "b.png", icc_profile=swapped)
        Image.merge("RGB", (b, g, r)).save(tmp_path / "c.png")
    assert scanner.looks_identical(photo, tmp_path / "b.png") is True
    assert scanner.looks_identical(photo, tmp_path / "c.png") is False


# ─── Fast grouping gives the same groups ──────────────────────────────────

def random_hashes(rng, n, bits=256, copies=0, flips=0, crowded=False):
    words = rng.integers(0, 2 ** 64, (n, bits // 64), dtype=np.uint64)
    if crowded:  # real libraries: many hashes share their coarse part
        words[:, 0] = rng.integers(0, 3, n, dtype=np.uint64)
    for k in range(copies):
        source, target = rng.integers(0, n, 2)
        words[target] = words[source]
        for bit in rng.integers(0, bits, rng.integers(0, flips + 1)):
            words[target, bit // 64] ^= np.uint64(1) << np.uint64(bit % 64)
    return words


def as_hex(words):
    return ["".join(f"{int(w):016x}" for w in row) for row in words]


@pytest.mark.parametrize("distance", [0, 7, 12, 25, 31, 38, 51])
@pytest.mark.parametrize("crowded", [False, True])
def test_fast_grouping_equals_the_definition(distance, crowded):
    rng = np.random.default_rng(distance)
    words = random_hashes(rng, 1500, copies=1200, flips=distance + 3, crowded=crowded)
    priority = rng.integers(0, 50, len(words)).tolist()  # with ties
    order = sorted(range(len(words)), key=lambda k: priority[k])
    expected = similarity._cluster_plain(words, order, priority, distance)
    assert expected
    assert similarity.cluster_similar(as_hex(words), priority, distance) == expected


@pytest.mark.parametrize("bits, distance", [(64, 3), (64, 7), (64, 12), (256, 7), (256, 20), (256, 51)])
def test_near_pairs_finds_every_pair(bits, distance):
    words = random_hashes(np.random.default_rng(bits + distance), 3000, bits, copies=1500, flips=distance + 2)
    expected = {(i, int(j)) for i in range(len(words))
                for j in np.nonzero(similarity._distances(words, i) <= distance)[0] if j > i}
    found = {p for i, j in similarity.near_pairs(words, distance) for p in zip(i.tolist(), j.tolist())}
    assert expected and found == expected
    for pairs in (similarity._direct_pairs(words, distance),):
        assert {p for i, j in pairs for p in zip(i.tolist(), j.tolist())} == expected


def test_masses_of_lookalikes_fall_back(monkeypatch):
    monkeypatch.setattr(similarity, "_MAX_PAIRS", 1000)
    groups = similarity.cluster_similar(["ab" * 32] * 800, list(range(800)), 7)
    assert groups == [(0, list(range(1, 800)))]


def test_100k_photos_are_grouped_quickly():
    words = random_hashes(np.random.default_rng(1), 100_000, copies=5000, flips=5)
    hashes = as_hex(words)
    start = time.perf_counter()
    assert len(similarity.cluster_similar(hashes, list(range(len(hashes))), 7)) > 4000
    assert time.perf_counter() - start < 30  # typically under a second; minutes before
