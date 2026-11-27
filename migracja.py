import argparse
import csv
import fnmatch
import os
import random
import sqlite3
import sys
from datetime import datetime

import baza
import config
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

KOLUMNY_EXIF = ("plik_id data subsek marka model numer_seryjny licznik_migawki "
                "numer_zdjecia unikalne_id oryg_nazwa_raw raw_uid czas_ekspozycji "
                "iso przyslona ogniskowa").split()


def pytaj(pytanie, domyslna, bez_pytan):
    if bez_pytan:
        return domyslna
    odp = input(tl(f"  {pytanie}\n    [Enter = {domyslna}]: ",
                   f"  {t(pytanie)}\n    [Enter = {domyslna}]: ")).strip().strip('"')
    return odp or domyslna


def ignorowany(nazwa, wzorce):
    n = nazwa.lower()
    for w in wzorce:
        if fnmatch.fnmatchcase(n, w.lower()):
            return w
    return None


def domyslny_efekt(root):
    dysk = os.path.splitdrive(os.path.abspath(root))[0]
    return os.path.join(dysk + os.sep, "Efekt")


def domyslna_stara():
    v1 = os.path.join(os.path.dirname(config.KATALOG_PROGRAMU), "v1")
    for nazwa in ("zdjecia_przed_migracja.db", "zdjecia.db"):
        kandydat = os.path.join(v1, nazwa)
        if os.path.exists(kandydat):
            return kandydat
    return os.path.join(v1, "zdjecia_przed_migracja.db")


def blad(tekst):
    wypisz("\n  BŁĄD:", tekst)
    sys.exit(1)


def wczytaj_stare(sciezka):
    if not os.path.exists(sciezka):
        blad(f"Nie znaleziono starej bazy: {sciezka}")
    c = sqlite3.connect(sciezka)
    tabele = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "pliki" not in tabele:
        blad("W starej bazie nie ma tabeli 'pliki'.")
    kol = [r[1] for r in c.execute("PRAGMA table_info(pliki)")]
    for wymagana in ("id", "nazwa", "folder", "sciezka", "rozszerzenie", "rozmiar"):
        if wymagana not in kol:
            blad(f"W starej tabeli 'pliki' brakuje kolumny '{wymagana}'.")

    def kolumna(nazwa):
        return nazwa if nazwa in kol else "NULL"

    pliki = c.execute(
        "SELECT id, nazwa, folder, sciezka, rozszerzenie, rozmiar, "
        f"{kolumna('data_modyfikacji')}, {kolumna('data_utworzenia')}, {kolumna('hash')} "
        "FROM pliki ORDER BY id").fetchall()

    exif = []
    if "exif" in tabele:
        kol_exif = [r[1] for r in c.execute("PRAGMA table_info(exif)")]
        wspolne = [k for k in KOLUMNY_EXIF if k in kol_exif]
        if "plik_id" in wspolne:
            exif = [dict(zip(wspolne, w)) for w in
                    c.execute(f"SELECT {', '.join(wspolne)} FROM exif")]
    c.close()
    return pliki, exif, "hash" in kol


def wzgledna(sciezka, root):
    try:
        r = os.path.relpath(sciezka, root)
    except ValueError:
        return None
    if r.split(os.sep)[0] == os.pardir:
        return None
    return r


def main():
    parser = argparse.ArgumentParser(description=t("Migracja starej bazy do nowego zestawu"))
    parser.add_argument("--zestaw")
    parser.add_argument("--stara")
    parser.add_argument("--zrodlo")
    parser.add_argument("--efekt")
    parser.add_argument("--tmp")
    parser.add_argument("--bez-pytan", action="store_true")
    a = parser.parse_args()
    bp = a.bez_pytan

    wypisz("=" * 74)
    wypisz(" MIGRACJA STAREJ BAZY DO NOWEGO ZESTAWU")
    wypisz("=" * 74)
    wypisz(" Stara baza jest tylko czytana. Pliki ze zdjęciami nie są dotykane.\n")

    nazwa = a.zestaw or pytaj("Nazwa zestawu", "Nepal", bp)
    if os.path.exists(config.sciezka_bazy(nazwa)):
        blad(f"Zestaw '{nazwa}' już ma bazę: {config.sciezka_bazy(nazwa)}\n"
             "  Zmień nazwę zestawu albo usuń lub przenieś istniejący folder.")

    stara = a.stara or pytaj("Plik starej bazy", domyslna_stara(), bp)
    pliki, exif, ma_hash = wczytaj_stare(stara)
    wypisz(f"\n  Stara baza: {len(pliki)} plików, {len(exif)} wpisów EXIF, "
          f"kolumna hash: {'tak' if ma_hash else 'nie'}")

    wzorce = config.DOMYSLNE["ignoruj_wzorce"]
    zostaja, pominiete = [], []
    for w in pliki:
        wzorzec = ignorowany(w[1], wzorce)
        (pominiete if wzorzec else zostaja).append((w, wzorzec))
    zostaja = [w for w, _ in zostaja]
    wypisz(f"  Do pominięcia (wzorce {wzorce}): {len(pominiete)}")
    if not zostaja:
        blad("Po odfiltrowaniu nie zostały żadne pliki.")

    try:
        wspolny = os.path.commonpath([w[2] for w in zostaja])
    except ValueError:
        wspolny = ""
        wypisz("  Pliki leżą na różnych dyskach. Wpisz folder główny ręcznie.")
    root = a.zrodlo or pytaj("Folder główny ze zdjęciami (wspólny dla wszystkich plików)",
                             wspolny or "C:\\", bp)
    root = root.rstrip("\\/") if len(root) > 3 else root

    efekt = a.efekt or pytaj("Folder wynikowy (Efekt)", domyslny_efekt(root), bp)
    tmp = a.tmp or pytaj("Folder tmp", config.domyslny_tmp(efekt), bp)

    # --- building the new database in a temporary file
    config.utworz_katalogi(nazwa)
    docelowa = config.sciezka_bazy(nazwa)
    tymczasowa = docelowa + ".tmp"
    if os.path.exists(tymczasowa):
        os.remove(tymczasowa)

    wiersze, poza = [], []
    for (id_, nz, folder, sciezka, ext, rozmiar, dmod, dutw, h) in zostaja:
        rel = wzgledna(sciezka, root)
        rel_folder = wzgledna(folder, root)
        if rel is None or rel_folder is None:
            poza.append(sciezka)
            continue
        wiersze.append((id_, 1, rel, "" if rel_folder == "." else rel_folder,
                        nz, ext, rozmiar, dmod, dutw, h))
    if poza:
        blad(f"{len(poza)} plików leży poza folderem głównym {root}, np. {poza[0]}")

    nowa = baza.utworz(tymczasowa)
    try:
        nowa.execute("INSERT INTO zrodla VALUES (1, ?)", (os.path.basename(root) or root,))
        nowa.executemany(
            "INSERT INTO pliki (id, zrodlo_id, sciezka_wzgl, folder_wzgl, nazwa, "
            "rozszerzenie, rozmiar, data_mod, data_utw, hash) VALUES (?,?,?,?,?,?,?,?,?,?)",
            wiersze)
        id_zostajacych = {w[0] for w in zostaja}
        exif_zostaje = [e for e in exif if e["plik_id"] in id_zostajacych]
        for e in exif_zostaje:
            kol = list(e.keys())
            nowa.execute(
                f"INSERT INTO exif ({', '.join(kol)}) VALUES ({', '.join('?' * len(kol))})",
                [e[k] for k in kol])
        nowa.execute("INSERT OR REPLACE INTO meta VALUES ('migrowano_z', ?)", (stara,))
        nowa.execute("INSERT OR REPLACE INTO meta VALUES ('migracja_data', ?)",
                     (datetime.now().isoformat(timespec="seconds"),))
        nowa.commit()

        # --- consistency check
        problemy = []
        n_nowe = nowa.execute("SELECT COUNT(*) FROM pliki").fetchone()[0]
        if n_nowe != len(zostaja):
            problemy.append(f"liczba plików: {n_nowe} zamiast {len(zostaja)}")
        h_nowe = nowa.execute("SELECT COUNT(hash) FROM pliki").fetchone()[0]
        h_stare = sum(1 for w in zostaja if w[8])
        if h_nowe != h_stare:
            problemy.append(f"liczba hashy: {h_nowe} zamiast {h_stare}")
        e_nowe = nowa.execute("SELECT COUNT(*) FROM exif").fetchone()[0]
        if e_nowe != len(exif_zostaje):
            problemy.append(f"liczba wpisów EXIF: {e_nowe} zamiast {len(exif_zostaje)}")
        r_nowe = nowa.execute("SELECT COALESCE(SUM(rozmiar),0) FROM pliki").fetchone()[0]
        r_stare = sum(w[5] or 0 for w in zostaja)
        if r_nowe != r_stare:
            problemy.append(f"suma rozmiarów: {r_nowe} zamiast {r_stare}")
        sieroty = nowa.execute(
            "SELECT COUNT(*) FROM exif WHERE plik_id NOT IN (SELECT id FROM pliki)").fetchone()[0]
        if sieroty:
            problemy.append(f"wpisy EXIF bez pliku: {sieroty}")
    except sqlite3.Error as e:
        nowa.close()
        os.remove(tymczasowa)
        blad(f"Błąd bazy podczas migracji: {e}")
    nowa.close()

    if problemy:
        os.remove(tymczasowa)
        blad("Kontrola zgodności nie przeszła, nic nie zapisano:\n    " + "\n    ".join(problemy))
    os.replace(tymczasowa, docelowa)

    # --- configuration
    cfg = config.nowy_config(nazwa)
    cfg["zrodla"] = [{"id": 1, "etykieta": os.path.basename(root) or root,
                      "sciezka": root, "glowny": True, "wlaczony": True}]
    cfg["efekt"] = efekt
    cfg["tmp"] = tmp
    config.zapisz(cfg, kopia=False)

    # --- report of skipped files
    raport = os.path.join(config.katalog_raportow(nazwa), "ignorowane.csv")
    with open(raport, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["stara_sciezka", "rozmiar", "wzorzec"])
        for w, wzorzec in pominiete:
            z.writerow([w[3], w[5], wzorzec])

    # --- sample: whether files exist on disk
    if os.path.isdir(root):
        probka = random.sample(wiersze, min(500, len(wiersze)))
        brak = sum(1 for w in probka if not os.path.exists(os.path.join(root, w[2])))
        sprawdzenie = f"w próbce {len(probka)} plików brakuje na dysku: {brak}"
    else:
        sprawdzenie = "folder główny jest niedostępny, pominięto sprawdzenie plików na dysku"

    wypisz("\n" + "=" * 74)
    wypisz(" MIGRACJA ZAKOŃCZONA")
    wypisz("=" * 74)
    wypisz(f"  Pliki:           {n_nowe} (stara baza: {len(pliki)}, pominięte: {len(pominiete)})")
    wypisz(f"  Hashe:           {h_nowe}")
    wypisz(f"  Wpisy EXIF:      {e_nowe}")
    wypisz(f"  Rozmiar razem:   {r_nowe / 1e9:.1f} GB")
    wypisz(f"  Kontrola dysku:  {sprawdzenie}")
    wypisz(f"  Baza:            {docelowa}")
    wypisz(f"  Konfiguracja:    {config.sciezka_configu(nazwa)}")
    wypisz(f"  Raport:          {raport}")
    wypisz("\n  Sprawdzenie ustawień:")
    wyniki = config.sprawdz(cfg)
    if not wyniki:
        wypisz("    wszystko w porządku")
    for poziom, tekst in wyniki:
        wypisz(f"    [{poziom}] {tekst}")


if __name__ == "__main__":
    main()
