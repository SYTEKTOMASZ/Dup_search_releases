import argparse
import json
import os
import subprocess
import sys
import tempfile

import baza
import config
import grupowanie as g
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

PACZKA = 200
POLA = [
    "-DateTimeOriginal", "-CreateDate", "-SubSecTimeOriginal",
    "-Make", "-Model", "-SerialNumber",
    "-ShutterCount", "-ImageNumber", "-ImageUniqueID",
    "-OriginalRawFileName", "-RawDataUniqueID",
    "-ExposureTime", "-ISO", "-FNumber", "-FocalLength",
]


def tekst(wartosc):
    return None if wartosc is None else str(wartosc)


def odczytaj(exe, sciezki):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                     encoding="utf-8") as f:
        f.write("\n".join(sciezki))
        plik_args = f.name
    try:
        wynik = subprocess.run(
            [exe, "-j", "-n", "-charset", "filename=utf8", *POLA, "-@", plik_args],
            capture_output=True)
    finally:
        os.remove(plik_args)
    if not wynik.stdout.strip():
        wypisz("  ExifTool nic nie zwrócił:", wynik.stderr.decode("utf-8", "replace")[:300])
        return {}
    dane = json.loads(wynik.stdout.decode("utf-8", "replace"))
    return {os.path.normcase(os.path.normpath(d["SourceFile"])): d for d in dane}


def main():
    parser = argparse.ArgumentParser(description=t("Odczyt EXIF"))
    parser.add_argument("--zestaw")
    a = parser.parse_args()
    nazwa = g.wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    c = baza.polacz(config.sciezka_bazy(nazwa))
    exe = config.exiftool_sciezka(cfg)
    if not exe:
        g.blad("Nie znaleziono ExifTool. Skopiuj exiftool.exe i folder exiftool_files "
               "do folderu programu albo wpisz ścieżkę w ustawieniach.")

    # one file from each content (copies have identical EXIF) and files without a hash
    wiersze = c.execute("""
        SELECT id, zrodlo_id, sciezka_wzgl FROM pliki
        WHERE id NOT IN (SELECT plik_id FROM exif)
          AND (hash IS NULL OR id IN (SELECT MIN(id) FROM pliki
                                      WHERE hash IS NOT NULL GROUP BY hash))
        ORDER BY id""").fetchall()
    dostepne = {z["id"]: z["sciezka"] for z in cfg["zrodla"] if os.path.isdir(z["sciezka"])}
    do_zrobienia = [w for w in wiersze if w["zrodlo_id"] in dostepne]

    wypisz("=" * 74)
    wypisz(f" EXIF, zestaw: {nazwa}")
    wypisz("=" * 74)
    wypisz(f"  Plików do odczytu: {len(do_zrobienia)}")
    if len(wiersze) - len(do_zrobienia):
        wypisz(f"  Pominięto {len(wiersze) - len(do_zrobienia)} plików z niedostępnych folderów.")
    if not do_zrobienia:
        wypisz("  Nic do zrobienia.")
        return

    bez_odpowiedzi = 0
    try:
        for start in range(0, len(do_zrobienia), PACZKA):
            paczka = do_zrobienia[start:start + PACZKA]
            sciezki = [os.path.join(dostepne[w["zrodlo_id"]], w["sciezka_wzgl"]) for w in paczka]
            wyniki = odczytaj(exe, sciezki)
            for w, sciezka in zip(paczka, sciezki):
                d = wyniki.get(os.path.normcase(os.path.normpath(sciezka)))
                if d is None:
                    bez_odpowiedzi += 1
                    d = {}
                data = d.get("DateTimeOriginal") or d.get("CreateDate")
                c.execute(
                    "INSERT OR REPLACE INTO exif (plik_id, data, subsek, marka, model, "
                    "numer_seryjny, licznik_migawki, numer_zdjecia, unikalne_id, "
                    "oryg_nazwa_raw, raw_uid, czas_ekspozycji, iso, przyslona, ogniskowa) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (w["id"], tekst(data), tekst(d.get("SubSecTimeOriginal")),
                     tekst(d.get("Make")), tekst(d.get("Model")),
                     tekst(d.get("SerialNumber")), tekst(d.get("ShutterCount")),
                     tekst(d.get("ImageNumber")), tekst(d.get("ImageUniqueID")),
                     tekst(d.get("OriginalRawFileName")), tekst(d.get("RawDataUniqueID")),
                     tekst(d.get("ExposureTime")), tekst(d.get("ISO")),
                     tekst(d.get("FNumber")), tekst(d.get("FocalLength"))))
            c.commit()
            wypisz(f"  Zrobiono: {min(start + PACZKA, len(do_zrobienia))} z {len(do_zrobienia)}")
    except KeyboardInterrupt:
        c.commit()
        wypisz("\n  Przerwano (Ctrl+C). Uruchom ponownie, wznowi pracę.")
        sys.exit(1)
    wypisz(f"\n  Gotowe. Plików bez odpowiedzi od ExifTool: {bez_odpowiedzi}.")
    wypisz("  Następne kroki: grupowanie, raporty.")


if __name__ == "__main__":
    main()
