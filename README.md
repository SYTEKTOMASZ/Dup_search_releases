# Dup_search

Version: 0.1.0 (beta)

Python program that organizes large photo collections. It detects which files show the same frame (even across different formats, copies and names), assigns each frame a permanent 6-digit ID, picks the best file as the original and classifies the rest as duplicates by match confidence. The result goes into a separate folder with new names. Source files are never deleted or modified.

Polish version: see [README_PL.md](README_PL.md).

## Requirements

- Windows 10/11, `cmd` console
- Python 3.10+ (run as `py`)
- SQLite 3.40+ (built into Python)
- ExifTool 13.x — `exiftool.exe` next to the `exiftool_files/` folder (download from https://exiftool.org and unpack into the program folder)

## Structure

```
menu.py            main menu
baza.py            SQLite schema (version 2), connect, create, version
config.py          read/write/check config.json
nazwy.py           output file names, filtering, collisions
skan.py            scan source folders (incremental)
hashe.py           SHA-256 (by default only duplicate sizes)
exif.py            EXIF via ExifTool
grupowanie.py      evidence, clusters, IDs, original selection, decisions
raporty.py         name plan and CSV reports
eksport.py         execute plan: copy/move/symlinks
decyzje.py         manual decisions (P5, conflicts, original)
tmp.py             tmp folder for reviewing disputed groups
wersje.py          DB snapshots, compare, restore
zestaw.py          create set, add folders, pipeline steps
kontrola_laczen.py link diagnostics
migracja.py        one-time migration of old v1 database
gui.py             graphical interface (Tkinter)
tests/test_eksport.py  synthetic export tests
```

## Quick start

GUI:
```
py gui.py
```

Console:
```
py menu.py
```

Menus are operated by numbers, `0` goes back. With exactly one set it is selected automatically. With no sets the program offers to create a new one.

A full set update is the pipeline: `skan.py` -> `hashe.py` -> `exif.py` -> `grupowanie.py` -> `raporty.py`, run from the menu (11 -> 3 or 2 -> 4). Before starting it saves a DB snapshot; after finishing it shows a comparison of changes.

## Configuration

Each set has a folder `zestawy/<name>/` with `config.json` and `zdjecia.db`. Absolute paths exist only in `config.json`; the DB stores relative paths. `config.sprawdz(cfg)` returns a list of errors and warnings; export, scan and the pipeline refuse to work when there are errors.

Key settings: output folder `efekt`, `tmp` folder, export method (`kopiowanie`/`przenoszenie`/`dowiazania`), duplicate range (`eksport_max_poziom`), whether P5 goes to a folder (`p5_do_folderu`), format ranking (RAW > DNG > TIF > JPG).

## Evidence levels

| Level | Folder | Meaning |
|---|---|---|
| 0 | `oryginaly` | original |
| P1 | `p1_identyczne` | identical hash (truly redundant files) |
| P2 | `p2_ten_sam_raw` | same `RawDataUniqueID` |
| P3 | `p3_numery_aparatu` | matching shutter counter / photo number |
| P4 | `p4_czas_i_parametry` | fraction of a second or manual confirmation |
| P5 | `p5_do_sprawdzenia` | same date and model, unconfirmed |

Only P1 files are truly redundant. P2-P5 are other versions of the same photo.

## Tests

```
py -m pyflakes *.py
py -m compileall .
py tests\test_eksport.py
```

Synthetic export tests (copy, move, name style change, companion files) are in `tests/test_eksport.py`.

## Notes

- Companion files (XMP sidecars and Photoshop working files `.psd`/`.psb`) with the same base name as a photo travel together with that photo, not into the `inne` folder. Extensions are controlled by the `rozszerzenia_towarzyszace` key in `config.json` (default `.xmp`, `.psd`, `.psb`).
- Duplicate names: by default `ID_dupN_...`; you can choose the prefix to be the original file name of the original (menu: Folders and settings -> 12). Name style (with ID / original name) and companion name changes are set in the same menu (10, 11).
- Companion file diagnostics: `py towarzyszace.py --zestaw <name>` (or menu: Folders and settings -> 9 -> 4) shows which photo each sidecar matches and which have no match.
- Export range: menu Folders and settings -> 8 shows a D/U/X table for each level (D = duplicate, U = unique, X = do not copy) with presets.
- The `v1/` folder holds old scripts — do not use.
- The program never deletes source files. Moving during export requires typing `PRZENIES`.
- Export never deletes anything in the output folder; files outside the plan are only counted as "orphaned".

## Licenses and third-party components

Dup_search uses the external tool ExifTool (author Phil Harvey, https://exiftool.org) to read EXIF metadata. ExifTool is free software (Perl license: Artistic License / GNU GPL) and may be redistributed. The package contains a copy of ExifTool (exiftool.exe + exiftool_files/); its files, including LICENSE and windows_exiftool.txt, must not be removed or modified. Details: THIRD_PARTY.txt.

ExifTool can also be downloaded separately from https://exiftool.org and unpacked into the program folder.

## License

Dup_search is free for personal, non-commercial use. Commercial use,
redistribution and modification require prior written permission from the
author. See the `LICENSE` file. Third-party components (ExifTool,
Strawberry Perl) keep their own licenses (see `THIRD_PARTY.txt`).

## Work history

Project developed since 2026. Architecture details are in the code and comments.
