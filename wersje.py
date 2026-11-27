import argparse
import csv
import os
import re
import shutil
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

WZORZEC_MIGAWKI = re.compile(r"^zdjecia_\d{8}_\d{6}_.+\.db$")
DOMYSLNIE_MAX_MIGAWEK = 30


def katalog_kopii(nazwa):
    return os.path.join(config.katalog_zestawu(nazwa), "kopie")


def lista_wersji(nazwa):
    """Saved database versions, newest first: (path, size, time)."""
    folder = katalog_kopii(nazwa)
    if not os.path.isdir(folder):
        return []
    wynik = []
    for plik in os.listdir(folder):
        if plik.endswith(".db"):
            sciezka = os.path.join(folder, plik)
            wynik.append((sciezka, os.path.getsize(sciezka), os.path.getmtime(sciezka)))
    return sorted(wynik, key=lambda w: -w[2])


def zrob_migawke(nazwa, powod="reczna", max_migawek=DOMYSLNIE_MAX_MIGAWEK):
    """Saves a copy of the database and config in the 'kopie' folder. Returns the path or None,
    when the database is empty. Oldest automatic snapshots above the limit are removed."""
    sciezka = config.sciezka_bazy(nazwa)
    if not os.path.exists(sciezka):
        return None
    zrodlo = sqlite3.connect(sciezka)
    try:
        n = zrodlo.execute("SELECT COUNT(*) FROM pliki").fetchone()[0]
    except sqlite3.Error:
        n = 0
    if n == 0:
        zrodlo.close()
        return None
    folder = katalog_kopii(nazwa)
    os.makedirs(folder, exist_ok=True)
    znacznik = datetime.now().strftime("%Y%m%d_%H%M%S")
    cel = os.path.join(folder, f"zdjecia_{znacznik}_{powod}.db")
    kopia = sqlite3.connect(cel)
    zrodlo.backup(kopia)
    kopia.close()
    zrodlo.close()
    if os.path.exists(config.sciezka_configu(nazwa)):
        shutil.copy2(config.sciezka_configu(nazwa), cel[:-3] + ".config.json")
    stare = sorted(p for p in os.listdir(folder) if WZORZEC_MIGAWKI.match(p))
    for plik in stare[:max(0, len(stare) - max_migawek)]:
        for p in (plik, plik[:-3] + ".config.json"):
            try:
                os.remove(os.path.join(folder, p))
            except OSError:
                pass
    return cel


def liczby(c):
    def q(sql):
        try:
            r = c.execute(sql).fetchone()
            return r[0] if r and r[0] is not None else 0
        except sqlite3.Error:
            return 0
    wynik = {
        "pliki zdjęć": q("SELECT COUNT(*) FROM pliki"),
        "pliki spoza listy zdjęć": q("SELECT COUNT(*) FROM inne"),
        "pliki z hashem": q("SELECT COUNT(hash) FROM pliki"),
        "wpisy EXIF": q("SELECT COUNT(*) FROM exif"),
        "zdjęcia (ID)": q("SELECT COUNT(*) FROM zdjecia WHERE status IN ('ok','konflikt')"),
        "konflikty": q("SELECT COUNT(*) FROM zdjecia WHERE status='konflikt'"),
        "decyzje ręczne": q("SELECT COUNT(*) FROM decyzje"),
        "pliki w eksporcie": q("SELECT COUNT(*) FROM eksport"),
    }
    for poziom, nazwa in ((0, "oryginały"), (1, "P1 identyczne"), (2, "P2 ten sam RAW"),
                          (3, "P3 numery aparatu"), (4, "P4 czas lub ręczne"),
                          (5, "P5 do sprawdzenia")):
        wynik[nazwa] = q(f"SELECT COUNT(*) FROM przypisania WHERE poziom = {poziom}")
    return wynik


def porownaj(nazwa, stara, zapisz_csv=True):
    """Compares the current database with an older version. Prints a summary and saves CSV."""
    biezaca = baza.polacz(config.sciezka_bazy(nazwa))
    stary = sqlite3.connect(stara)
    liczby_przed, liczby_po = liczby(stary), liczby(biezaca)
    stary.close()

    wypisz("\n" + "=" * 74)
    wypisz(" ZMIANY W BAZIE OD POPRZEDNIEJ WERSJI")
    wypisz("=" * 74)
    wypisz(f"  Poprzednia wersja: {os.path.basename(stara)}")
    wypisz(f"  {'':28} {'przed':>9} {'po':>9} {'różnica':>9}")
    for klucz in liczby_po:
        przed, po = liczby_przed.get(klucz, 0), liczby_po[klucz]
        if przed or po:
            wypisz(f"  {klucz:28} {przed:9} {po:9} {po - przed:+9}")

    biezaca.execute("ATTACH DATABASE ? AS stara", (stara,))
    wiersze_csv = []

    def zbierz(rodzaj, sql, mapuj):
        try:
            for r in biezaca.execute(sql):
                wiersze_csv.append([rodzaj] + list(mapuj(r)))
        except sqlite3.Error:
            pass

    zbierz("nowy plik", """SELECT n.id, n.zrodlo_id, n.sciezka_wzgl, n.rozmiar FROM main.pliki n
        LEFT JOIN stara.pliki s ON s.zrodlo_id = n.zrodlo_id AND s.sciezka_wzgl = n.sciezka_wzgl
        WHERE s.id IS NULL""", lambda r: ("", r[0], f"{r[1]}:{r[2]}", f"rozmiar {r[3]}"))
    zbierz("plik zniknął z bazy", """SELECT s.id, s.zrodlo_id, s.sciezka_wzgl FROM stara.pliki s
        LEFT JOIN main.pliki n ON s.zrodlo_id = n.zrodlo_id AND s.sciezka_wzgl = n.sciezka_wzgl
        WHERE n.id IS NULL""", lambda r: ("", r[0], f"{r[1]}:{r[2]}", ""))
    zbierz("zmieniony rozmiar", """SELECT n.id, n.zrodlo_id, n.sciezka_wzgl, s.rozmiar, n.rozmiar
        FROM main.pliki n JOIN stara.pliki s ON s.zrodlo_id = n.zrodlo_id
        AND s.sciezka_wzgl = n.sciezka_wzgl WHERE s.rozmiar != n.rozmiar""",
           lambda r: ("", r[0], f"{r[1]}:{r[2]}", f"{r[3]} -> {r[4]}"))
    zbierz("zmieniony hash", """SELECT n.id, n.zrodlo_id, n.sciezka_wzgl FROM main.pliki n
        JOIN stara.pliki s ON s.zrodlo_id = n.zrodlo_id AND s.sciezka_wzgl = n.sciezka_wzgl
        WHERE s.hash IS NOT NULL AND n.hash IS NOT NULL AND s.hash != n.hash""",
           lambda r: ("", r[0], f"{r[1]}:{r[2]}", ""))
    zbierz("nowe zdjęcie (ID)", """SELECT z.id, p.nazwa FROM main.zdjecia z
        LEFT JOIN main.pliki p ON p.id = z.oryginal_plik_id
        WHERE z.status IN ('ok','konflikt') AND z.id NOT IN (SELECT id FROM stara.zdjecia)""",
           lambda r: (f"{r[0]:06d}", "", r[1], ""))
    zbierz("scalone zdjęcie", """SELECT z.id, z.scalone_do FROM main.zdjecia z
        JOIN stara.zdjecia s ON s.id = z.id WHERE z.status = 'scalone' AND s.status != 'scalone'""",
           lambda r: (f"{r[0]:06d}", "", f"scalone do {r[1]:06d}", ""))
    zbierz("zmiana oryginału", """SELECT z.id, po.nazwa, pn.nazwa FROM main.zdjecia z
        JOIN stara.zdjecia s ON s.id = z.id
        JOIN main.pliki pn ON pn.id = z.oryginal_plik_id
        JOIN stara.pliki po ON po.id = s.oryginal_plik_id
        WHERE z.status IN ('ok','konflikt') AND s.status IN ('ok','konflikt')
        AND z.oryginal_plik_id != s.oryginal_plik_id""",
           lambda r: (f"{r[0]:06d}", "", r[2], f"było: {r[1]}"))
    zbierz("zmiana poziomu lub zdjęcia", """SELECT a.zdjecie_id, a.plik_id, p.nazwa, s.poziom, a.poziom,
        s.zdjecie_id FROM main.przypisania a JOIN stara.przypisania s ON s.plik_id = a.plik_id
        JOIN main.pliki p ON p.id = a.plik_id
        WHERE a.poziom IS NOT s.poziom OR a.zdjecie_id != s.zdjecie_id""",
           lambda r: (f"{r[0]:06d}", r[1], r[2], f"poziom {r[3]} -> {r[4]}, zdjęcie {r[5]:06d} -> {r[0]:06d}"))
    biezaca.execute("DETACH DATABASE stara")
    biezaca.close()

    licznik = {}
    for w in wiersze_csv:
        licznik[w[0]] = licznik.get(w[0], 0) + 1
    wypisz("\n  Zmiany szczegółowo:")
    if not licznik:
        wypisz("    brak zmian")
    for rodzaj, n in sorted(licznik.items(), key=lambda x: -x[1]):
        wypisz(f"    {rodzaj:30} {n}")
    sciezka_csv = None
    if zapisz_csv and wiersze_csv:
        os.makedirs(config.katalog_raportow(nazwa), exist_ok=True)
        sciezka_csv = os.path.join(config.katalog_raportow(nazwa),
                                   datetime.now().strftime("zmiany_%Y%m%d_%H%M%S.csv"))
        with open(sciezka_csv, "w", newline="", encoding="utf-8-sig") as f:
            z = csv.writer(f, delimiter=";")
            z.writerow(["rodzaj", "zdjecie_id", "plik_id", "sciezka_lub_nazwa", "szczegol"])
            z.writerows(wiersze_csv)
        wypisz(f"\n  Pełna lista: {sciezka_csv}")
    return licznik


def pokaz_liste(nazwa):
    wersje = lista_wersji(nazwa)
    wypisz(f"\n  Zapisane wersje bazy zestawu {nazwa}: {len(wersje)}")
    for i, (sciezka, rozmiar, czas) in enumerate(wersje, 1):
        wypisz(f"   {i:3}. {datetime.fromtimestamp(czas):%Y-%m-%d %H:%M:%S}  "
              f"{rozmiar / 1e6:7.1f} MB  {os.path.basename(sciezka)}")
    return wersje


def przywroc(nazwa, wersja, potwierdzone=False):
    if not os.path.exists(wersja):
        wypisz("  Nie ma takiego pliku.")
        return False
    if not potwierdzone:
        if input(t("  Wpisz TAK, aby zastąpić bieżącą bazę wybraną wersją: ")).strip().upper() not in ("TAK", "YES"):
            wypisz("  Anulowano.")
            return False
    migawka = zrob_migawke(nazwa, "przed_przywroceniem")
    cel = config.sciezka_bazy(nazwa)
    tymczasowy = cel + ".przywracanie"
    shutil.copy2(wersja, tymczasowy)
    os.replace(tymczasowy, cel)
    wypisz(f"  Przywrócono. Poprzedni stan zapisano jako {os.path.basename(migawka) if migawka else '(baza była pusta)'}.")
    return True


def main():
    parser = argparse.ArgumentParser(description=t("Wersje bazy zestawu"))
    parser.add_argument("--zestaw")
    parser.add_argument("--lista", action="store_true")
    parser.add_argument("--migawka", nargs="?", const="reczna")
    parser.add_argument("--porownaj", nargs="?", const="ostatnia")
    parser.add_argument("--przywroc")
    parser.add_argument("--tak", action="store_true", help=t("bez pytania o potwierdzenie"))
    a = parser.parse_args()
    zestawy = config.lista_zestawow()
    nazwa = a.zestaw or (zestawy[0] if len(zestawy) == 1 else None)
    if not nazwa:
        wypisz("  Podaj --zestaw.")
        sys.exit(1)
    if a.lista:
        pokaz_liste(nazwa)
    elif a.migawka:
        sciezka = zrob_migawke(nazwa, a.migawka)
        wypisz(f"  Zapisano: {sciezka}" if sciezka else "  Baza jest pusta, nic nie zapisano.")
    elif a.porownaj:
        wersje = lista_wersji(nazwa)
        if a.porownaj == "ostatnia":
            if not wersje:
                wypisz("  Brak zapisanych wersji do porównania.")
                sys.exit(1)
            stara = wersje[0][0]
        else:
            stara = a.porownaj
        porownaj(nazwa, stara)
    elif a.przywroc:
        przywroc(nazwa, a.przywroc, a.tak)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
