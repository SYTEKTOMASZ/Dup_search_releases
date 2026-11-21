import os
import shutil
import subprocess
import tempfile

import config

PODGLAD_Z_PLIKU = {".nef", ".arw", ".rw2", ".cr2", ".cr3", ".orf", ".raf", ".dng"}
TAGI_PODGLADU = ["PreviewImage", "JpgFromRaw", "OtherImage", "ThumbnailImage"]

OPISY_TRYBOW = {
    1: "bez kopiowania (tylko opis w konsoli)",
    2: "pliki w oryginalnej postaci",
    3: "podglądy JPG z RAW-ów (JPG i TIF kopiowane bez zmian)",
    4: "pliki i podglądy JPG",
}


def folder_grupy(cfg, numer):
    return os.path.join(cfg["tmp"], f"grupa_{numer:06d}")


def wyczysc(cfg, numer):
    """Removes only the folder of this group in tmp."""
    folder = folder_grupy(cfg, numer)
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)


def wyjmij_podglad(cfg, zrodlo, cel):
    """Extracts the embedded JPG from a RAW file using ExifTool. True on success."""
    exe = config.exiftool_sciezka(cfg)
    if not exe:
        return False
    for tag in TAGI_PODGLADU:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8") as f:
            f.write(f"-b\n-{tag}\n{zrodlo}\n")
            plik_args = f.name
        try:
            wynik = subprocess.run(
                [exe, "-charset", "filename=utf8", "-@", plik_args],
                capture_output=True)
        finally:
            os.remove(plik_args)
        if wynik.stdout[:2] == b"\xff\xd8" and len(wynik.stdout) > 1000:
            with open(cel, "wb") as f:
                f.write(wynik.stdout)
            return True
    return False


def przygotuj(cfg, numer, pozycje, naglowek=""):
    """pozycje: list of dicts {nr, sciezka, nazwa, opis}. Files get numbers
    at the start of their name (1_, 2_...). Returns the folder or None (mode 1 and no tmp).
    Files are copied, never linked, so editing in tmp does not change the original."""
    tryb = cfg.get("tryb_tmp", 1)
    if tryb == 1 or not cfg.get("tmp"):
        return None
    folder = folder_grupy(cfg, numer)
    wyczysc(cfg, numer)
    os.makedirs(folder, exist_ok=True)

    opis = [naglowek or f"Zdjęcie {numer:06d}", ""]
    for p in pozycje:
        zrodlo, nr = p["sciezka"], p["nr"]
        ext = os.path.splitext(zrodlo)[1].lower()
        wpis = f"{nr}. {p['opis']}\n   źródło: {zrodlo}"
        if not os.path.exists(zrodlo):
            opis.append(wpis + "\n   BRAK PLIKU (dysk niedostępny?)")
            continue
        notatki = []
        surowy = ext in PODGLAD_Z_PLIKU
        if tryb in (2, 4) or (tryb == 3 and not surowy):
            try:
                shutil.copy2(zrodlo, os.path.join(folder, f"{nr}_{p['nazwa']}"))
                notatki.append("skopiowano plik")
            except OSError as e:
                notatki.append(f"błąd kopiowania: {e}")
        if tryb in (3, 4) and surowy:
            baza_nazwy = os.path.splitext(p["nazwa"])[0]
            cel = os.path.join(folder, f"{nr}_podglad_{baza_nazwy}.jpg")
            if wyjmij_podglad(cfg, zrodlo, cel):
                notatki.append("wyjęto podgląd JPG")
            else:
                notatki.append("brak podglądu w pliku lub ExifTool niedostępny")
                if tryb == 3:
                    try:
                        shutil.copy2(zrodlo, os.path.join(folder, f"{nr}_{p['nazwa']}"))
                        notatki.append("skopiowano plik zamiast podglądu")
                    except OSError as e:
                        notatki.append(f"błąd kopiowania: {e}")
        opis.append(wpis + "\n   " + "; ".join(notatki))
    with open(os.path.join(folder, "opis.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(opis) + "\n")
    return folder
