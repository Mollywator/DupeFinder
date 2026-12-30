# DupeFinder

**Version: 1.5.0**

Finds duplicate photos and videos in a folder tree and moves them aside — fully
offline, the program never deletes anything.

- **Exact duplicates** (byte-identical copies) via size → 64 KB partial hash → full SHA-256.
- **Similar images** (resized, recompressed, sent via WhatsApp) via perceptual hashing.
  Every group, exact copies included, is shown with thumbnails for review before anything moves.
- **Safe by design:** the program never deletes. Duplicates are *moved* into a separate folder,
  mirroring the original structure; deleting means removing that folder by hand. Every move run
  is journaled and can be undone.
- **Protected folder:** files in one chosen subfolder (your sorted archive) are never moved. Of exact
  copies, the one in that folder is kept and the stray copy elsewhere is moved instead.
- Scans can be cancelled and resumed; hashes are cached between runs, also across folders.
- At **100 %** every hit is additionally verified pixel by pixel, so a painted stroke, changed
  text or different brightness and colours are not proposed; tiny and single-colour images are left
  out of the similarity scan.
- Similarity levels are calibrated on real photos: **100 %** finds the same photo in any size or
  quality; lower levels add edited copies and burst shots. The UI explains each level.
- Links and junctions are never followed, so a file can never be reported as its own duplicate.
- Network drives: file stats come from the directory listing and hashing runs in parallel.

## Anleitung (Deutsch)

1. `DupeFinder.exe` aus dem neuesten [Release](../../releases/latest) herunterladen und starten.
   Beim ersten Start kann Windows SmartScreen warnen („Weitere Informationen“ → „Trotzdem ausführen“),
   weil das Programm nicht signiert ist. Ob der Download echt ist, lässt sich vorher prüfen: In PowerShell
   `Get-FileHash DupeFinder.exe` ausführen und das Ergebnis mit der Datei `DupeFinder.exe.sha256` im
   Release vergleichen (Groß- und Kleinschreibung ist egal). Stimmt es nicht überein, nicht starten.
2. **Hier suchen:** den Bilder-Ordner wählen. **Aussortieren nach:** einen Ordner für die Duplikate.
   **Nie verschieben** (freiwillig): einen Unterordner wie das sortierte Fotoarchiv, aus dem nie etwas
   verschoben wird. Liegt eine exakte Kopie dort, bleibt sie, und die andere Kopie wird aussortiert.
3. **Suche starten.** Große Sammlungen dauern beim ersten Mal länger; Abbrechen ist jederzeit möglich,
   beim nächsten Start geht es dort weiter.
4. **Duplikate aussortieren.** Jede Gruppe wird vorher mit Vorschau angezeigt — auch identische Kopien. Nur Angehaktes wird verschoben; „Einfach alle nehmen“ übernimmt alle Vorschläge auf einmal.
5. Danach öffnet das Programm den Aussortiert-Ordner. Löschen heißt: diesen Ordner selbst löschen.
   Bis dahin macht **Letztes Aussortieren rückgängig** alles wieder wie vorher.

## Development

```bash
python -m pip install -c constraints-release.txt -e ".[dev]"
python -m pytest -q
```

The GUI tests keep their windows hidden and unable to take focus, so they can run while the PC is
in use. Set `DUPEFINDER_SHOW_WINDOWS=1` to watch them.

```bash
start.bat
```

```bash
pwsh ./build.ps1
```

`build.ps1` produces `dist/DupeFinder.exe` (PyInstaller, one file, no Python needed).

### Layout

| Path | Purpose |
|---|---|
| `src/dupefinder/scanner.py` | File collection, hashing phases, pixel verification, report |
| `src/dupefinder/similarity.py` | Fast, exact grouping of perceptual hashes |
| `src/dupefinder/mover.py` | Move with journal and undo (no delete by design) |
| `src/dupefinder/review.py` | Thumbnail review window for every group |
| `src/dupefinder/gui.py` | Main window (German UI) |
| `src/dupefinder/storage.py` | State in `DupeFinder-Daten` next to the exe (atomic writes) |
| `src/dupefinder/placement.py` | First start: moves the exe into its own subfolder if its folder holds other files |
| `tests/` | pytest suite, including GUI smoke tests |
| `constraints-release.txt` | Exact dependency versions of the release build |

### State on disk

All runtime data lives in one folder, `DupeFinder-Daten`, right next to the exe (or next to
`DupeFinder.pyw` when run from source; override with `DUPEFINDER_HOME`). Nothing is written anywhere
else — delete everything except the exe to reset completely. On the first start the exe moves itself
into a `DupeFinder` subfolder if its folder contains other files. Contents:
`progress.json` (hash cache + last results), `bericht.txt` (report), `settings.json`,
`journale/*.jsonl` (one journal per move run).

### Using DupeFinder as a library

`pip install dupefinder` (from this repository) installs the core without the UI; `dupefinder[gui]` adds
the app. Importing `scanner`, `similarity` or `mover` changes no global Pillow limit and imports no
tkinter. (It does register the HEIC decoder with Pillow.) Stable entry points:

| Function | Purpose |
|---|---|
| `scanner.scan(scan_path, output_path, stop_event, emit, resume_data=None, similarity_threshold=None, *, persist=True)` | Full scan; results arrive as `("done", summary)`. `persist=False` writes nothing; pass `{"file_hashes": summary["file_hashes"]}` as `resume_data` next time |
| `scanner.protect_groups(groups, protected_path)` | Keep files under one folder out of the move lists (also `scan(..., protected_path=...)`) |
| `scanner.cluster_similar(hex_hashes, priority, max_distance)` | Star grouping of perceptual hashes |
| `similarity.near_pairs(words, max_distance)` | All pairs within a Hamming distance, for any multiple of 64 bits |
| `scanner.perceptual_info(path)`, `scanner.looks_identical(a, b)` | Hash of one image; pixel check of two |
| `scanner.allow_large_images()` | Opt in to images beyond Pillow's decompression-bomb limit |
| `mover.move_duplicates(...)`, `mover.open_journals()`, `mover.pending_files(journal)`, `mover.undo(journal, emit)` | Journaled move and undo |

`mover` always writes its journal: set `DUPEFINDER_HOME` or call `storage.set_app_dir(path)` to choose where.

### Releasing

Bump `__version__` in `src/dupefinder/__init__.py`, commit, then tag `vX.Y.Z` and push the tag.
CI runs the tests, builds the exe with the versions pinned in `constraints-release.txt` and attaches it
to a GitHub release together with its SHA-256 checksum.

Decision on code signing: checksums only for now. A certificate costs money every year, requires an
identity check, and a new one still triggers SmartScreen until it has built up reputation.

## License

[MIT](LICENSE)
