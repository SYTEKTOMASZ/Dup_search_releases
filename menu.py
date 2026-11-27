import argparse
import os
import platform
import random
import re
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import datetime

import baza
import config
import jezyk
import wersje
import zestaw
from jezyk import t, tl, wypisz

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

# Markers used to identify the current versions of program files.
WERSJE_PLIKOW = {
    "baza.py": "CREATE TABLE IF NOT EXISTS inne", "config.py": "eksport_max_poziom",
    "nazwy.py": "zloz_nazwe_inne", "tmp.py": "wyjmij_podglad",
    "grupowanie.py": "bez_migawki", "decyzje.py": "zdecydowane_pary",
    "raporty.py": "wersje[(r[", "eksport.py": "eksport_pomin_poziomy",
    "kontrola_laczen.py": "def main", "migracja.py": "ignorowany",
    "menu.py": "menu_zestawow", "skan.py": "bez_migawki", "hashe.py": "weryfikuj",
    "exif.py": "def odczytaj", "zestaw.py": "zrob_migawke", "wersje.py": "def porownaj",
    "towarzyszace.py": "def main",
    "gui.py": "class Aplikacja",
}

# Constants stored in code: description, file, line pattern.
STALE_W_KODZIE = [
    ("Wartości domyślne nowego zestawu", "config.py", r"^DOMYSLNE\s*="),
    ("Lista rozszerzeń RAW (dopasowanie po nazwie)", "grupowanie.py", r"^RAWEXT\s*="),
    ("Pola EXIF porównywane przy grupowaniu", "grupowanie.py", r"^POROWNYWANE\s*="),
    ("Reguły poziomów dowodów P2-P5", "grupowanie.py", r"^def porownaj"),
    ("Wybór oryginału (ranking, folder główny, nazwa)", "grupowanie.py", r"^def wybierz_oryginal"),
    ("Znaki zabronione w nazwach", "nazwy.py", r"^ZABRONIONE\s*="),
    ("Limit długości ścieżki i nazwy", "nazwy.py", r"^LIMIT_SCIEZKI\s*="),
    ("Foldery poziomów duplikatów", "nazwy.py", r"^PODFOLDERY_POZIOMOW\s*="),
    ("Formaty z podglądem JPG w tmp", "tmp.py", r"^PODGLAD_Z_PLIKU\s*="),
    ("Metody eksportu", "eksport.py", r"^METODY\s*="),
    ("Schemat bazy danych", "baza.py", r"^SCHEMAT\s*="),
]


# ----------------------------------------------------------------- helpers

def linia(znak="-"):
    wypisz(znak * 74)


def pauza():
    try:
        input(t("\n  Enter - wróć "))
    except EOFError:
        pass


def pytaj_liczbe(pytanie, dozwolone, enter_zero=False):
    """enter_zero: an empty Enter counts as 0 (only for 'no change' questions)."""
    while True:
        try:
            odp = input(f"  {t(pytanie)}: ").strip()
        except EOFError:
            return 0
        if odp == "" and enter_zero and 0 in dozwolone:
            return 0
        if odp.isdigit() and int(odp) in dozwolone:
            return int(odp)
        wypisz(f"    Wpisz jedną z liczb: {', '.join(str(x) for x in sorted(dozwolone))}")


def czysta_sciezka(tekst):
    s = tekst.strip().strip('"').strip("'")
    if s == "0":
        return ""  # 0 cancels, as in the menu
    if len(s) > 3:
        s = s.rstrip("\\/")
    return s


def gb(b):
    return f"{(b or 0) / 1e9:.1f} GB"


def uruchom(skrypt, *args):
    wypisz()
    linia("=")
    wypisz(f"  Uruchamiam: {skrypt} {' '.join(args)}")
    linia("=")
    try:
        kod = subprocess.run([sys.executable, os.path.join(config.KATALOG_PROGRAMU, skrypt),
                              *args]).returncode
    except KeyboardInterrupt:
        wypisz("\n  Przerwano (Ctrl+C).")
        return
    linia("=")
    wypisz("  Zakończono pomyślnie." if kod == 0 else f"  Skrypt zakończył się błędem (kod {kod}).")


def zapytaj_baze(c, sql, domyslnie=0):
    try:
        wiersz = c.execute(sql).fetchone()
        return wiersz[0] if wiersz and wiersz[0] is not None else domyslnie
    except sqlite3.Error:
        return domyslnie


# ------------------------------------------------------------------------ state

def stare_wersje_plikow():
    """Program files in which the current version marker is missing."""
    stare = []
    for plik, znacznik in WERSJE_PLIKOW.items():
        try:
            with open(os.path.join(config.KATALOG_PROGRAMU, plik), encoding="utf-8") as f:
                if znacznik not in f.read():
                    stare.append(plik)
        except OSError:
            stare.append(plik + " (brak)")
    return stare


def pokaz_stan(nazwa, cfg, c):
    pliki = zapytaj_baze(c, "SELECT COUNT(*) FROM pliki")
    z_hashem = zapytaj_baze(c, "SELECT COUNT(hash) FROM pliki")
    exif = zapytaj_baze(c, "SELECT COUNT(*) FROM exif")
    zdjec = zapytaj_baze(c, "SELECT COUNT(*) FROM zdjecia WHERE status IN ('ok','konflikt')")
    konfliktow = zapytaj_baze(c, "SELECT COUNT(*) FROM zdjecia WHERE status='konflikt'")
    decyzji = zapytaj_baze(c, "SELECT COUNT(*) FROM decyzje")
    od = int(zapytaj_baze(c, "SELECT wartosc FROM meta WHERE klucz='decyzje_zastosowane_do'", 0))
    nowe = zapytaj_baze(c, f"SELECT COUNT(*) FROM decyzje WHERE id > {od}")
    p5 = zapytaj_baze(c, "SELECT COUNT(*) FROM przypisania WHERE poziom = 5")
    w_eksporcie = zapytaj_baze(c, "SELECT COUNT(*) FROM eksport")
    inne = zapytaj_baze(c, "SELECT COUNT(*) FROM inne")
    hashe_do = zapytaj_baze(c, "SELECT COUNT(*) FROM pliki WHERE hash IS NULL AND rozmiar IN "
                               "(SELECT rozmiar FROM pliki GROUP BY rozmiar HAVING COUNT(*) > 1)")
    exif_do = zapytaj_baze(c, "SELECT COUNT(*) FROM pliki WHERE id NOT IN (SELECT plik_id FROM exif) "
                              "AND (hash IS NULL OR id IN (SELECT MIN(id) FROM pliki "
                              "WHERE hash IS NOT NULL GROUP BY hash))")
    nieprzypisane = zapytaj_baze(c, "SELECT COUNT(*) FROM pliki WHERE id NOT IN "
                                    "(SELECT plik_id FROM przypisania)")
    data_eksportu = zapytaj_baze(c, "SELECT MAX(data) FROM eksport", "")
    data_grup = zapytaj_baze(c, "SELECT wartosc FROM meta WHERE klucz='grupowanie_data'", "")

    wypisz(tl(f"  Pliki w bazie: {pliki}, z hashem: {z_hashem}, wpisy EXIF: {exif}"
          + (f", spoza listy zdjęć: {inne}" if inne else ""),
          f"  Files in database: {pliki}, with hash: {z_hashem}, EXIF entries: {exif}"
          + (f", outside the photo list: {inne}" if inne else "")))
    if hashe_do or exif_do or nieprzypisane:
        wypisz(tl(f"  Do zaktualizowania: hashe {hashe_do}, EXIF {exif_do}, pliki bez zdjęcia "
              f"{nieprzypisane}   (opcja Aktualizacja bazy)",
              f"  To update: hashes {hashe_do}, EXIF {exif_do}, files without photo "
              f"{nieprzypisane}   (option Database update)"))
    wypisz(f"  Zdjęcia (ID): {zdjec}, konflikty: {konfliktow}, niepotwierdzone P5 (pliki): {p5}")
    wypisz(f"  Ostatnie grupowanie: {data_grup or tl('nie wykonano', 'not run')}")
    zapisane = wersje.lista_wersji(nazwa)
    if zapisane:
        wypisz(tl(f"  Zapisane wersje bazy: {len(zapisane)} (ostatnia "
              f"{datetime.fromtimestamp(zapisane[0][2]):%Y-%m-%d %H:%M})",
              f"  Saved database versions: {len(zapisane)} (latest "
              f"{datetime.fromtimestamp(zapisane[0][2]):%Y-%m-%d %H:%M})"))
    wypisz(tl(f"  Decyzje: {decyzji}, niezastosowane: {nowe}"
          + ("   (uruchom grupowanie)" if nowe else ""),
          f"  Decisions: {decyzji}, not applied: {nowe}"
          + ("   (run grouping)" if nowe else "")))
    if w_eksporcie:
        wypisz(tl(f"  Eksport: {w_eksporcie} z {pliki + inne} plików ({data_eksportu}), "
              f"metoda: {cfg['metoda_eksportu']}",
              f"  Export: {w_eksporcie} of {pliki + inne} files ({data_eksportu}), "
              f"method: {t(cfg['metoda_eksportu'])}"))
    else:
        wypisz(tl(f"  Eksport: jeszcze nie wykonano, metoda: {cfg['metoda_eksportu']}",
              f"  Export: not run yet, method: {t(cfg['metoda_eksportu'])}"))
    stare = stare_wersje_plikow()
    if stare:
        wypisz(tl(f"  [UWAGA] Pliki programu w starej wersji lub brakujące: {', '.join(stare)} "
              "(szczegóły: opcja 10)",
              f"  [WARNING] Program files outdated or missing: {', '.join(stare)} "
              "(details: option 10)"))
    for poziom, tekst in config.sprawdz(cfg):
        wypisz(f"  [{t(poziom)}] {t(tekst)}")


# --------------------------------------------------------------------- previews

def podglad_pliki(c):
    n, b = c.execute("SELECT COUNT(*), COALESCE(SUM(rozmiar),0) FROM pliki").fetchone()
    wypisz(f"  Plików: {n}, razem {gb(b)}")
    for e, k, s in c.execute("SELECT rozszerzenie, COUNT(*), SUM(rozmiar) FROM pliki "
                             "GROUP BY rozszerzenie ORDER BY 2 DESC"):
        wypisz(f"    {e:8} {k:7} plików {gb(s):>10}")
    zh, uh = c.execute("SELECT COUNT(hash), COUNT(DISTINCT hash) FROM pliki").fetchone()
    wypisz(f"  Z hashem: {zh}, różnych zawartości wśród nich: {uh}")


def podglad_zdjecia(c):
    wypisz("  Pliki wg roli i poziomu (liczba, rozmiar):")
    nazwy = {0: "oryginał", 1: "P1 identyczne", 2: "P2 ten sam RAW", 3: "P3 numery aparatu",
             4: "P4 czas lub ręczne", 5: "P5 do sprawdzenia", None: "konflikt"}
    for poziom, k, s in c.execute(
            "SELECT a.poziom, COUNT(*), SUM(p.rozmiar) FROM przypisania a "
            "JOIN pliki p ON p.id = a.plik_id GROUP BY a.poziom ORDER BY a.poziom"):
        wypisz(f"    {nazwy.get(poziom, poziom):20} {k:7} {gb(s):>10}")
    wypisz("  Dowody (pliki, które nie są oryginałami):")
    for d, k in c.execute("SELECT dowod, COUNT(*) FROM przypisania WHERE poziom > 1 "
                          "GROUP BY dowod ORDER BY 2 DESC"):
        wypisz(f"    {d:20} {k}")


def podglad_grupy(c):
    zawartosci = Counter()
    for (n,) in c.execute("SELECT COUNT(DISTINCT COALESCE(p.hash, 'id' || p.id)) "
                          "FROM przypisania a JOIN pliki p ON p.id = a.plik_id "
                          "GROUP BY a.zdjecie_id"):
        zawartosci[n] += 1
    wypisz("  Ile różnych zawartości ma jedno zdjęcie:")
    for k in sorted(zawartosci):
        wypisz(f"    {k:3} -> {zawartosci[k]} zdjęć")
    wypisz("  Największe zdjęcia wg liczby plików:")
    for zid, n, nazwa in c.execute(
            "SELECT a.zdjecie_id, COUNT(*), p.nazwa FROM przypisania a "
            "JOIN zdjecia z ON z.id = a.zdjecie_id JOIN pliki p ON p.id = z.oryginal_plik_id "
            "GROUP BY a.zdjecie_id ORDER BY 2 DESC LIMIT 5"):
        wypisz(f"    zdjęcie {zid:06d}: {n} plików, oryginał {nazwa}")
    odzysk = zapytaj_baze(c, "SELECT SUM(p.rozmiar) FROM przypisania a "
                             "JOIN pliki p ON p.id = a.plik_id WHERE a.poziom = 1")
    wypisz(f"  Dokładne kopie (P1) zajmują razem {gb(odzysk)}.")


def podglad_decyzje(c):
    for typ, k in c.execute("SELECT typ, COUNT(*) FROM decyzje GROUP BY typ"):
        wypisz(f"    {typ:10} {k}")
    if not zapytaj_baze(c, "SELECT COUNT(*) FROM decyzje"):
        wypisz("    brak decyzji")


def podglad_eksport(c, cfg):
    n = zapytaj_baze(c, "SELECT COUNT(*) FROM eksport")
    if not n:
        wypisz("  Eksport jeszcze nie został wykonany.")
        return
    wypisz(f"  Rekordów eksportu: {n}, ostatnia zmiana: {zapytaj_baze(c, 'SELECT MAX(data) FROM eksport', '')}")
    for rola, k in c.execute("SELECT rola, COUNT(*) FROM eksport GROUP BY rola"):
        wypisz(f"    {rola:5} {k}")
    wypisz(f"  Folder wynikowy: {cfg['efekt']}")
    brak = 0
    for (sciezka,) in c.execute("SELECT sciezka_docelowa FROM eksport ORDER BY RANDOM() LIMIT 300"):
        if not os.path.exists(sciezka):
            brak += 1
    wypisz(f"  Próbka 300 plików: brakuje na dysku {brak}. Pełną kontrolę robi eksport.py --kontrola.")


def menu_podgladow(cfg, c):
    pozycje = [("Pliki i rozszerzenia", lambda: podglad_pliki(c)),
               ("Zdjęcia, poziomy i dowody", lambda: podglad_zdjecia(c)),
               ("Rozkład wielkości zdjęć", lambda: podglad_grupy(c)),
               ("Zapisane decyzje", lambda: podglad_decyzje(c)),
               ("Stan eksportu", lambda: podglad_eksport(c, cfg))]
    while True:
        wypisz()
        linia("=")
        wypisz(" PODGLĄD WYNIKÓW")
        linia("=")
        for i, (opis, _) in enumerate(pozycje, 1):
            wypisz(f"   {i}. {t(opis)}")
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), set(range(len(pozycje) + 1)))
        if o == 0:
            return
        wypisz()
        try:
            pozycje[o - 1][1]()
        except sqlite3.Error as e:
            wypisz(tl(f"  Brak danych (uruchom wcześniejsze kroki): {e}",
                      f"  No data (run earlier steps): {e}"))
        pauza()


# -------------------------------------------------------------------- settings

def sprawdz_zrodlo(cfg, c, zrodlo):
    """Compares a sample of files from the database with the disk after a path change."""
    if not os.path.isdir(zrodlo["sciezka"]):
        wypisz(tl("  Folder jest niedostępny, nie sprawdzono plików.",
                  "  The folder is unavailable, files were not checked."))
        return
    wiersze = c.execute("SELECT sciezka_wzgl, rozmiar FROM pliki WHERE zrodlo_id = ?",
                        (zrodlo["id"],)).fetchall()
    if not wiersze:
        return
    probka = random.sample(wiersze, min(300, len(wiersze)))
    jest = zgodne = 0
    for w in probka:
        p = os.path.join(zrodlo["sciezka"], w["sciezka_wzgl"])
        if os.path.exists(p):
            jest += 1
            zgodne += os.path.getsize(p) == w["rozmiar"]
    wypisz(f"  Próbka {len(probka)} plików: znaleziono {jest}, zgodny rozmiar {zgodne}.")
    if jest < len(probka):
        wypisz("  UWAGA: część plików z bazy nie leży pod tą ścieżką.")


def zapisz_zmiane(cfg, stare):
    problemy = [t for p, t in config.sprawdz(cfg) if p == "BŁĄD"]
    if problemy:
        wypisz(tl("\n  Ta zmiana powoduje błędy:", "\n  This change causes errors:"))
        for problem in problemy:
            wypisz("    -", t(problem))
        wypisz("    1 = " + tl("cofnij zmianę", "revert the change"))
        wypisz("    2 = " + tl("zachowaj mimo błędów", "keep despite errors"))
        if pytaj_liczbe(t("Wybór"), {1, 2}) == 1:
            cfg.clear()
            cfg.update(stare)
            wypisz(tl("  Cofnięto.", "  Reverted."))
            return False
    config.zapisz(cfg)
    wypisz(tl("  Zapisano (kopia poprzedniego configu w folderze 'kopie').",
              "  Saved (a copy of the previous config is in the 'kopie' folder)."))
    return True


def zmien_sciezke(cfg, klucz, opis, ostrzezenie=""):
    wypisz(tl(f"\n  {opis}\n  Obecnie: {cfg[klucz]}",
              f"\n  {t(opis)}\n  Currently: {cfg[klucz]}"))
    if ostrzezenie:
        wypisz(f"  Uwaga: {ostrzezenie}")
    nowa = czysta_sciezka(input(t("  Nowa ścieżka (Enter lub 0 = bez zmian): ")))
    if not nowa:
        return
    stare = json_kopia(cfg)
    cfg[klucz] = nowa
    zapisz_zmiane(cfg, stare)


def json_kopia(cfg):
    import json
    return json.loads(json.dumps(cfg))


def ustawienia_zrodel(cfg, c):
    while True:
        wypisz()
        linia("=")
        wypisz(t(" FOLDERY ZE ZDJĘCIAMI"))
        linia("=")
        for z in cfg["zrodla"]:
            dostepny = tl("dostępny", "available") if os.path.isdir(z["sciezka"]) else tl("NIEDOSTĘPNY", "UNAVAILABLE")
            znacznik = tl(" (główny)", " (main)") if z.get("glowny") else ""
            wl = "" if z.get("wlaczony", True) else tl(" [wyłączony]", " [off]")
            wypisz(tl(f"   {z['id']}. {z['etykieta']}{znacznik}{wl}: {z['sciezka']}  [{dostepny}]",
                      f"   {z['id']}. {z['etykieta']}{znacznik}{wl}: {z['sciezka']}  [{dostepny}]"))
        wypisz(t("\n   1. Zmień ścieżkę folderu (na przykład po przeniesieniu zdjęć na inny dysk)"))
        wypisz(t("   2. Włącz lub wyłącz folder"))
        wypisz(t("   3. Dodaj folder źródłowy"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), {0, 1, 2, 3})
        if o == 0:
            return
        if o == 3:
            nazwa_zestawu = cfg["nazwa"]
            zestaw.kreator_dodania_zrodla(nazwa_zestawu)
            cfg.clear()
            cfg.update(config.wczytaj(nazwa_zestawu))
            pauza()
            continue
        numery = {z["id"] for z in cfg["zrodla"]}
        nr = pytaj_liczbe(t("Numer folderu (0 lub Enter = anuluj)"), numery | {0}, enter_zero=True)
        if nr == 0:
            continue
        zrodlo = next(z for z in cfg["zrodla"] if z["id"] == nr)
        stare = json_kopia(cfg)
        if o == 1:
            nowa = czysta_sciezka(input(t("  Nowa ścieżka (Enter lub 0 = bez zmian): ")))
            if not nowa:
                continue
            zrodlo["sciezka"] = nowa
            if zapisz_zmiane(cfg, stare):
                sprawdz_zrodlo(cfg, c, zrodlo)
        else:
            if zrodlo.get("glowny"):
                wypisz(tl("  Folderu głównego nie można wyłączyć.",
                          "  The main folder cannot be disabled."))
            else:
                zrodlo["wlaczony"] = not zrodlo.get("wlaczony", True)
                zapisz_zmiane(cfg, stare)
        pauza()


def menu_ustawien(nazwa, cfg, c):
    while True:
        wypisz()
        linia("=")
        wypisz(tl(f" USTAWIENIA, zestaw: {nazwa}", f" SETTINGS, set: {nazwa}"))
        linia("=")
        wypisz(tl(f"   Plik konfiguracji: {config.sciezka_configu(nazwa)}",
                  f"   Config file: {config.sciezka_configu(nazwa)}"))
        wypisz(tl(f"   1. Foldery ze zdjęciami ({len(cfg['zrodla'])})",
                  f"   1. Photo folders ({len(cfg['zrodla'])})"))
        wypisz(tl(f"   2. Folder wynikowy (efekt):  {cfg['efekt']}",
                  f"   2. Output folder (effect):  {cfg['efekt']}"))
        wypisz(tl(f"   3. Folder tmp:               {cfg['tmp']}",
                  f"   3. Tmp folder:               {cfg['tmp']}"))
        exif_status = tl("znaleziono", "found") if config.exiftool_sciezka(cfg) else tl("NIE ZNALEZIONO", "NOT FOUND")
        wypisz(tl(f"   4. ExifTool:                 {cfg['exiftool']}  [{exif_status}]",
                  f"   4. ExifTool:                 {cfg['exiftool']}  [{exif_status}]"))
        wypisz(tl(f"   5. Metoda eksportu:          {t(cfg['metoda_eksportu'])}",
                  f"   5. Export method:          {t(cfg['metoda_eksportu'])}"))
        p5_val = tl("tak", "yes") if cfg.get("p5_do_folderu", True) else tl("nie", "no")
        wypisz(tl(f"   6. P5 do folderu p5:         {p5_val}",
                  f"   6. P5 into p5 folder:         {p5_val}"))
        czysc_val = tl("tak", "yes") if cfg["czyszczenie_tmp"] else tl("nie", "no")
        wypisz(tl(f"   7. Tryb tmp:                 {cfg['tryb_tmp']}, czyszczenie: {czysc_val}",
                  f"   7. Tmp mode:                 {cfg['tryb_tmp']}, clearing: {czysc_val}"))
        max_poziom = cfg.get('eksport_max_poziom', 5)
        pomin = cfg.get('eksport_pomin_poziomy') or []
        pomin_txt = f", pomijam {', '.join('P' + str(p) for p in pomin)}" if pomin else ""
        inne_val = tl("tak", "yes") if cfg.get('eksport_inne', True) else tl("nie", "no")
        wypisz(tl(f"   8. Zakres eksportu:          duplikaty do P{max_poziom}{pomin_txt}, inne: {inne_val}",
                  f"   8. Export range:          duplicates up to P{max_poziom}{pomin_txt}, other: {inne_val}"))
        tow = cfg.get("rozszerzenia_towarzyszace") or []
        tow_txt = tl("brak (ignorowane jak inne)", "none (ignored like others)") if not tow else ", ".join(tow)
        wypisz(tl(f"   9. Pliki towarzyszace:       {tow_txt}",
                  f"   9. Companion files:       {tow_txt}"))
        styl_val = tl("z numerem ID (domyslnie)", "with ID number (default)") if cfg.get("eksport_styl_nazw","id")=="id" else tl("oryginalna nazwa", "original name")
        wypisz(tl(f"   10. Styl nazw w eksporcie:    {styl_val}",
                  f"   10. Name style in export:    {styl_val}"))
        zmiana_val = tl("tak", "yes") if cfg.get("towarzyszace_zmiana_nazwy", True) else tl("nie", "no")
        wypisz(tl(f"   11. Zmiana nazw towarzyszacych: {zmiana_val}",
                  f"   11. Companion name change: {zmiana_val}"))
        prefiks_val = tl("numer ID (domyslnie)", "ID number (default)") if cfg.get("eksport_duplikaty_prefiks","id")=="id" else tl("nazwa oryginalu", "original name")
        wypisz(tl(f"   12. Prefiks duplikatow:       {prefiks_val}",
                  f"   12. Duplicate prefix:       {prefiks_val}"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), set(range(13)))
        if o == 0:
            return
        stare = json_kopia(cfg)
        if o == 1:
            ustawienia_zrodel(cfg, c)
            continue
        if o == 2:
            zmien_sciezke(cfg, "efekt", tl("Folder wynikowy", "Output folder"),
                          tl("po zmianie następny eksport przeniesie istniejące pliki "
                             "w nowe miejsce.",
                             "after change the next export will move existing files "
                             "to the new location."))
        elif o == 3:
            zmien_sciezke(cfg, "tmp", tl("Folder tmp do oglądania spornych grup"),
                          "Tmp folder for viewing disputed groups")
        elif o == 4:
            zmien_sciezke(cfg, "exiftool", tl("Ścieżka do exiftool.exe"),
                          "Path to exiftool.exe")
        elif o == 5:
            wypisz(tl("    1 = kopiowanie (domyślne)", "    1 = copy (default)"))
            wypisz(tl("    2 = przenoszenie (usuwa pliki ze źródeł)", "    2 = move (removes files from sources)"))
            wypisz(tl("    3 = twarde dowiązania (ten sam dysk NTFS)", "    3 = hard links (same NTFS drive)"))
            m = pytaj_liczbe(tl("Wybór (0 lub Enter = bez zmian)", "Choice (0 or Enter = no change)"), {0, 1, 2, 3}, enter_zero=True)
            if m:
                cfg["metoda_eksportu"] = ("kopiowanie", "przenoszenie", "dowiazania")[m - 1]
                zapisz_zmiane(cfg, stare)
        elif o == 6:
            cfg["p5_do_folderu"] = not cfg.get("p5_do_folderu", True)
            p5_val2 = tl("tak", "yes") if cfg['p5_do_folderu'] else tl("nie", "no")
            wypisz(tl(f"  P5 do folderu p5: {p5_val2}. Zmiana działa po ponownym grupowaniu.",
                      f"  P5 into p5 folder: {p5_val2}. Change takes effect after re-grouping."))
            zapisz_zmiane(cfg, stare)
        elif o == 7:
            uruchom("decyzje.py", "--zestaw", nazwa)
            cfg.clear()
            cfg.update(config.wczytaj(nazwa))
        elif o == 8:
            menu_zakresu(nazwa, cfg, c)
            continue
        elif o == 10:
            wypisz("    1 = z numerem ID (domyslnie)")
            wypisz("    2 = oryginalna nazwa pliku (bez numeru ID)")
            n = pytaj_liczbe("Wybór (0 lub Enter = bez zmian)", {0, 1, 2}, enter_zero=True)
            if n:
                cfg["eksport_styl_nazw"] = "id" if n == 1 else "oryginal"
                zapisz_zmiane(cfg, stare)
            pauza()
            continue
        elif o == 11:
            cfg["towarzyszace_zmiana_nazwy"] = not cfg.get("towarzyszace_zmiana_nazwy", True)
            wypisz("  Zmiana nazw plikow towarzyszacych: " + ("tak" if cfg["towarzyszace_zmiana_nazwy"] else "nie"))
            zapisz_zmiane(cfg, stare)
            pauza()
            continue
        elif o == 12:
            wypisz(tl("    1 = numer ID zdjecia (domyslnie)", "    1 = photo ID number (default)"))
            wypisz(tl("    2 = oryginalna nazwa pliku oryginalu", "    2 = original file name of the original"))
            n = pytaj_liczbe(tl("Wybór (0 lub Enter = bez zmian)", "Choice (0 or Enter = no change)"), {0, 1, 2}, enter_zero=True)
            if n:
                cfg["eksport_duplikaty_prefiks"] = "id" if n == 1 else "nazwa_oryginalu"
                zapisz_zmiane(cfg, stare)
            pauza()
            continue
        elif o == 9:
            while True:
                tow = cfg.get("rozszerzenia_towarzyszace") or []
                wypisz()
                linia("=")
                wypisz(tl(" PLIKI TOWARZYSZACE (sidecary)", " COMPANION FILES (sidecars)"))
                linia("=")
                wypisz(tl("  Obecne rozszerzenia: " + (", ".join(tow) if tow else "brak"),
                          "  Current extensions: " + (", ".join(tow) if tow else "none")))
                wypisz(tl("  Puste = ignorowane jak inne pliki (dawne zachowanie).",
                          "  Empty = ignored like other files (previous behaviour)."))
                wypisz()
                wypisz(tl("   1. Dodaj rozszerzenie (np. .xmp)", "   1. Add an extension (e.g. .xmp)"))
                wypisz(tl("   2. Usun rozszerzenie", "   2. Remove an extension"))
                wypisz(tl("   3. Wylacz (wyczysc liste)", "   3. Disable (clear the list)"))
                wypisz(tl("   4. Pokaz dopasowania plikow towarzyszacych (do ktorego zdjecia)",
                          "   4. Show companion file matches (which photo)"))
                wypisz(t("   0. Wroć"))
                oo = pytaj_liczbe(t("Wybór"), {0, 1, 2, 3, 4})
                if oo == 0:
                    break
                stare2 = json_kopia(cfg)
                if oo == 1:
                    ext = input(t("  Rozszerzenie (z kropka, np. .xmp): ")).strip().lower()
                    if ext and not ext.startswith("."):
                        ext = "." + ext
                    if ext and ext not in tow:
                        tow = tow + [ext]
                        cfg["rozszerzenia_towarzyszace"] = tow
                        zapisz_zmiane(cfg, stare2)
                elif oo == 2:
                    if not tow:
                        continue
                    for i, e in enumerate(tow, 1):
                        wypisz(f"   {i}. {e}")
                    nr = pytaj_liczbe(t("Numer do usuniecia (0 = anuluj)"), set(range(len(tow) + 1)), enter_zero=True)
                    if nr:
                        tow = [e for i, e in enumerate(tow, 1) if i != nr]
                        cfg["rozszerzenia_towarzyszace"] = tow
                        zapisz_zmiane(cfg, stare2)
                elif oo == 4:
                    import subprocess as _sp
                    _sp.run([sys.executable, os.path.join(config.KATALOG_PROGRAMU, "towarzyszace.py"), "--zestaw", nazwa])
                    pauza()
                    continue
                else:
                    cfg["rozszerzenia_towarzyszace"] = []
                    zapisz_zmiane(cfg, stare2)
            cfg.clear()
            cfg.update(config.wczytaj(nazwa))
            continue
        pauza()


# ------------------------------------------------------------------- export scope

OPISY_POZIOMOW = {1: "P1 dokładne kopie", 2: "P2 ten sam RAW", 3: "P3 numery aparatu",
                  4: "P4 czas lub ręczne potwierdzenie", 5: "P5 do sprawdzenia"}


def menu_zakresu(nazwa, cfg, c):
    while True:
        rozmiary = {p: (k, s) for p, k, s in c.execute(
            "SELECT a.poziom, COUNT(*), SUM(p.rozmiar) FROM przypisania a "
            "JOIN pliki p ON p.id = a.plik_id WHERE a.poziom BETWEEN 1 AND 5 "
            "GROUP BY a.poziom")}
        k_inne, s_inne = c.execute("SELECT COUNT(*), COALESCE(SUM(rozmiar),0) FROM inne").fetchone()
        duplikaty = config.poziomy_duplikatow(cfg)
        pomin = set(cfg.get("eksport_pomin_poziomy") or [])
        wypisz()
        linia("=")
        wypisz(tl(" ZAKRES EKSPORTU", " EXPORT RANGE"))
        linia("=")
        wypisz(tl("  D = duplikat (folder duplikaty\\pN), U = unikat (folder unikaty),",
                  "  D = duplicate (folder duplikaty\\pN), U = unique (folder unikaty),"))
        wypisz(tl("  X = nie kopiuj wcale. Zmiana stanu jednego poziomu przelacza cyklicznie.\n",
                  "  X = do not copy at all. Changing one level cycles through the states.\n"))
        for p in range(1, 6):
            k, s = rozmiary.get(p, (0, 0))
            if p in pomin:
                stan = "X"
            elif p in duplikaty:
                stan = "D"
            else:
                stan = "U"
            wypisz(f"    {t(OPISY_POZIOMOW[p]):36} {k:7} plikow {gb(s):>10}   [{stan}]")
        wypisz(f"    {'Pliki spoza listy zdjec (inne)':36} {k_inne:7} plikow {gb(s_inne):>10}   "
              f"{'kopiuj' if cfg.get('eksport_inne', True) else '[NIE KOPIUJE]'}")
        wypisz(tl("\n   1. Przelacz stan poziomu (D/U/X)",
                  "\n   1. Cycle the level state (D/U/X)"))
        wypisz(tl("   2. Ustaw wszystkie poziomy jako duplikaty (D)",
                  "   2. Set all levels as duplicates (D)"))
        wypisz(tl("   3. Tylko dokładne kopie (P1) jako duplikaty, reszta unikaty",
                  "   3. Only exact copies (P1) as duplicates, the rest unique"))
        wypisz(tl("   4. Wlacz lub wylacz kopiowanie plikow spoza listy zdjec (inne)",
                  "   4. Enable or disable copying files outside the photo list (other)"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), {0, 1, 2, 3, 4})
        if o == 0:
            return
        stare = json_kopia(cfg)
        if o == 1:
            n = pytaj_liczbe("Numer poziomu 1-5 (0 lub Enter = wróć)", set(range(6)), enter_zero=True)
            if n:
                nowy_dup = set(config.poziomy_duplikatow(cfg))
                nowy_pomin = set(cfg.get("eksport_pomin_poziomy") or [])
                if n in nowy_pomin:
                    nowy_pomin.discard(n)
                    nowy_dup.add(n)
                elif n in nowy_dup:
                    nowy_dup.discard(n)
                else:
                    nowy_pomin.add(n)
                cfg["eksport_duplikaty_poziomy"] = sorted(nowy_dup)
                cfg["eksport_pomin_poziomy"] = sorted(nowy_pomin)
                cfg["eksport_max_poziom"] = max(nowy_dup) if nowy_dup else 0
                zapisz_zmiane(cfg, stare)
        elif o == 2:
            cfg["eksport_duplikaty_poziomy"] = [1, 2, 3, 4, 5]
            cfg["eksport_pomin_poziomy"] = []
            cfg["eksport_max_poziom"] = 5
            zapisz_zmiane(cfg, stare)
        elif o == 3:
            cfg["eksport_duplikaty_poziomy"] = [1]
            cfg["eksport_pomin_poziomy"] = []
            cfg["eksport_max_poziom"] = 1
            zapisz_zmiane(cfg, stare)
        else:
            cfg["eksport_inne"] = not cfg.get("eksport_inne", True)
            zapisz_zmiane(cfg, stare)
        wypisz(tl("  Plan eksportu (menu Eksport, opcja 1) pokaze, co sie zmieni. Nic nie jest kasowane.",
                  "  The export plan (Export menu, option 1) shows what will change. Nothing is deleted."))
        pauza()


# ------------------------------------------------------------------------- hashes

def wybierz_numer_folderu(cfg, wszystkie=False):
    for z in cfg["zrodla"]:
        wypisz(f"   {z['id']}. {z['etykieta']}: {z['sciezka']}")
    dozwolone = {z["id"] for z in cfg["zrodla"]} | {0}
    tekst = tl("Numer folderu (0 = wszystkie)", "Folder number (0 = all)") if wszystkie else tl("Numer folderu (0 lub Enter = anuluj)", "Folder number (0 or Enter = cancel)")
    return pytaj_liczbe(tekst, dozwolone, enter_zero=not wszystkie)


def menu_hashy(nazwa):
    cfg = config.wczytaj(nazwa)
    while True:
        wypisz()
        linia("=")
        wypisz(tl(" HASHE", " HASHES"))
        linia("=")
        wypisz(tl("   1. Policz brakujące hashe (pliki o powtarzającym się rozmiarze)",
                  "   1. Compute missing hashes (files with a repeated size)"))
        wypisz(tl("   2. Policz hashe wszystkich plików, także o unikalnym rozmiarze",
                  "   2. Compute hashes of all files, including unique sizes"))
        wypisz(tl("   3. Policz od nowa hashe jednego folderu źródłowego",
                  "   3. Recompute hashes of one source folder"))
        wypisz(tl("   4. Sprawdź zapisane hashe (czyta pliki, nic nie zmienia, wykrywa uszkodzenia)",
                  "   4. Verify saved hashes (reads files, changes nothing, detects damage)"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), set(range(5)))
        if o == 0:
            return
        if o == 1:
            uruchom("hashe.py", "--zestaw", nazwa)
        elif o == 2:
            uruchom("hashe.py", "--zestaw", nazwa, "--wszystkie")
        elif o == 3:
            wypisz()
            nr = wybierz_numer_folderu(cfg)
            if not nr:
                continue
            uruchom("hashe.py", "--zestaw", nazwa, "--zrodlo", str(nr), "--od-nowa")
        else:
            wypisz()
            nr = wybierz_numer_folderu(cfg, wszystkie=True)
            args = ["--weryfikuj"] + (["--zrodlo", str(nr)] if nr else [])
            uruchom("hashe.py", "--zestaw", nazwa, *args)
        pauza()


# ------------------------------------------------------------------ sets and databases

def wybierz_wersje(nazwa):
    lista = wersje.pokaz_liste(nazwa)
    if not lista:
        return None
    nr = pytaj_liczbe("Numer wersji (0 lub Enter = anuluj)", set(range(len(lista) + 1)), enter_zero=True)
    return lista[nr - 1][0] if nr else None


def menu_zestawow(nazwa):
    """Returns the name of the newly selected or created set, or None."""
    while True:
        cfg = config.wczytaj(nazwa)
        baza_sciezka = config.sciezka_bazy(nazwa)
        wypisz()
        linia("=")
        wypisz(tl(f" ZESTAWY I BAZY, aktywny zestaw: {nazwa}", f" SETS AND DATABASES, active set: {nazwa}"))
        linia("=")
        wypisz(tl(f"  Zestawy: {', '.join(config.lista_zestawow())}",
                  f"  Sets: {', '.join(config.lista_zestawow())}"))
        if os.path.exists(baza_sciezka):
            wypisz(tl(f"  Baza: {baza_sciezka} ({os.path.getsize(baza_sciezka) / 1e6:.1f} MB)",
                      f"  Database: {baza_sciezka} ({os.path.getsize(baza_sciezka) / 1e6:.1f} MB)"))
        else:
            wypisz(tl("  Baza: jeszcze nie istnieje", "  Database: does not exist yet"))
        wypisz(tl("\n   1. Utwórz nowy zestaw (podajesz ścieżki, program tworzy config i bazę)",
                  "\n   1. Create a new set (you provide paths, the program creates config and database)"))
        wypisz(tl("   2. Przełącz na inny zestaw", "   2. Switch to another set"))
        wypisz(tl("   3. Zbuduj lub zaktualizuj bazę tego zestawu (z zapisem poprzedniej wersji",
                  "   3. Build or update this set's database (saving the previous version"))
        wypisz(tl("      i porównaniem, co się zmieniło)",
                  "      and comparing what changed)"))
        wypisz(tl("   4. Zapisz teraz wersję bazy", "   4. Save a database version now"))
        wypisz(tl("   5. Pokaż zapisane wersje bazy", "   5. Show saved database versions"))
        wypisz(tl("   6. Porównaj bieżącą bazę z zapisaną wersją", "   6. Compare the current database with a saved version"))
        wypisz(tl("   7. Przywróć zapisaną wersję bazy", "   7. Restore a saved database version"))
        wypisz(tl("   8. Szczegóły zestawu", "   8. Set details"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), set(range(9)))
        if o == 0:
            return None
        if o == 1:
            nowa = zestaw.kreator_zestawu()
            if nowa:
                return nowa
        elif o == 2:
            nowa = wybierz_zestaw()
            if nowa:
                return nowa
        elif o == 3:
            wypisz(tl("\n  Skan, hashe, EXIF, grupowanie i raporty po kolei. Jeśli baza już istnieje,",
                      "\n  Scan, hashes, EXIF, grouping and reports in sequence. If the database exists,"))
            wypisz(tl("  jej poprzednia wersja zostanie zapisana, a na końcu zobaczysz zmiany.",
                      "  its previous version will be saved and you will see the changes at the end."))
            if pytaj_liczbe(tl("1 = uruchom, 0 = anuluj", "1 = run, 0 = cancel"), {0, 1}, enter_zero=True):
                zestaw.uruchom_potok(nazwa)
            pauza()
        elif o == 4:
            sciezka = wersje.zrob_migawke(nazwa, "reczna", cfg.get("wersje_bazy_max", 30))
            wypisz(tl(f"  Zapisano: {sciezka}" if sciezka else "  Baza jest pusta, nic nie zapisano.",
                      f"  Saved: {sciezka}" if sciezka else "  Database is empty, nothing saved."))
            pauza()
        elif o == 5:
            wersje.pokaz_liste(nazwa)
            pauza()
        elif o == 6:
            stara = wybierz_wersje(nazwa)
            if stara:
                wersje.porownaj(nazwa, stara)
            pauza()
        elif o == 7:
            stara = wybierz_wersje(nazwa)
            if stara:
                wersje.przywroc(nazwa, stara)
            pauza()
        else:
            wypisz(tl(f"\n  Plik konfiguracji: {config.sciezka_configu(nazwa)}",
                      f"\n  Config file: {config.sciezka_configu(nazwa)}"))
            wypisz(tl(f"  Folder wynikowy:   {cfg['efekt']}",
                      f"  Output folder:   {cfg['efekt']}"))
            wypisz(tl(f"  Folder tmp:        {cfg['tmp']}",
                      f"  Tmp folder:        {cfg['tmp']}"))
            c = baza.polacz(baza_sciezka)
            for z in cfg["zrodla"]:
                n = zapytaj_baze(c, f"SELECT COUNT(*) FROM pliki WHERE zrodlo_id = {z['id']}")
                dostepny = tl("dostępny", "available") if os.path.isdir(z["sciezka"]) else tl("NIEDOSTĘPNY", "UNAVAILABLE")
                wypisz(tl(f"  Folder {z['id']} ({z['etykieta']}): {z['sciezka']}  "
                          f"[{dostepny}, plików w bazie: {n}]",
                          f"  Folder {z['id']} ({z['etykieta']}): {z['sciezka']}  "
                          f"[{dostepny}, files in database: {n}]"))
            c.close()
            pauza()


# ----------------------------------------------------------- where things are, environment

def znajdz_linie(plik, wzorzec):
    sciezka = os.path.join(config.KATALOG_PROGRAMU, plik)
    if not os.path.exists(sciezka):
        return None
    with open(sciezka, encoding="utf-8") as f:
        for i, tekst in enumerate(f, 1):
            if re.search(wzorzec, tekst):
                return i
    return None


def gdzie_co_jest(nazwa, cfg):
    wypisz()
    linia("=")
    wypisz(" GDZIE CO JEST")
    linia("=")
    wypisz(f"  Ustawienia zestawu leżą w pliku: {config.sciezka_configu(nazwa)}")
    wypisz("  Zmieniasz je z menu (opcja Ustawienia) albo ręcznie w tym pliku.\n")
    for klucz in ("efekt", "tmp", "exiftool", "metoda_eksportu", "tryb_tmp",
                  "czyszczenie_tmp", "najnizszy_poziom_auto", "p5_do_folderu"):
        wypisz(f"    {klucz:22} = {cfg.get(klucz)}")
    for z in cfg["zrodla"]:
        wypisz(f"    zrodlo {z['id']:<15} = {z['sciezka']}")
    wypisz(f"    {'ranking_formatow':22} = {cfg['ranking_formatow']}")
    wypisz(f"    {'ignoruj_wzorce':22} = {cfg['ignoruj_wzorce']}")
    wypisz(f"    {'rozszerzenia_zdjec':22} = {cfg['rozszerzenia_zdjec']}")
    wypisz(f"    {'rozszerzenia_towarzyszace':22} = {cfg.get('rozszerzenia_towarzyszace')}")
    wypisz(f"\n  Baza danych:        {config.sciezka_bazy(nazwa)}")
    wypisz(f"  Raporty:            {config.katalog_raportow(nazwa)}")
    wypisz(f"  Foldery programu:   {config.KATALOG_PROGRAMU}")
    wypisz("\n  Stałe zapisane w kodzie (zmiana wymaga edycji pliku):")
    for opis, plik, wzorzec in STALE_W_KODZIE:
        nr = znajdz_linie(plik, wzorzec)
        wypisz(tl(f"    {plik:16} linia {nr if nr else '?':<5} {opis}",
                  f"    {plik:16} line {nr if nr else '?':<5} {t(opis)}"))


def srodowisko(nazwa, cfg, c):
    wypisz()
    linia("=")
    wypisz(tl(" SPRAWDZENIE ŚRODOWISKA", " ENVIRONMENT CHECK"))
    linia("=")
    wypisz(f"  Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, "
          f"{platform.platform()}")
    exe = config.exiftool_sciezka(cfg)
    if exe:
        try:
            wersja = subprocess.run([exe, "-ver"], capture_output=True, text=True).stdout.strip()
        except OSError:
            wersja = tl("nie uruchamia się", "does not start")
        wypisz(tl(f"  ExifTool: {exe} (wersja {wersja})",
                  f"  ExifTool: {exe} (version {wersja})"))
    else:
        wypisz(tl("  ExifTool: NIE ZNALEZIONO", "  ExifTool: NOT FOUND"))
    for z in cfg["zrodla"]:
        dost = tl("dostępny", "available") if os.path.isdir(z["sciezka"]) else tl("NIEDOSTĘPNY", "UNAVAILABLE")
        wypisz(tl(f"  Folder {z['id']}: {z['sciezka']}  [{dost}]",
                  f"  Folder {z['id']}: {z['sciezka']}  [{dost}]"))
    efekt_rodzic = cfg["efekt"]
    while efekt_rodzic and not os.path.exists(efekt_rodzic):
        nowy = os.path.dirname(efekt_rodzic)
        if nowy == efekt_rodzic:
            break
        efekt_rodzic = nowy
    if efekt_rodzic and os.path.exists(efekt_rodzic):
        wypisz(tl(f"  Wolne miejsce przy folderze wynikowym: {gb(shutil.disk_usage(efekt_rodzic).free)}",
                  f"  Free space next to output folder: {gb(shutil.disk_usage(efekt_rodzic).free)}"))
    try:
        wynik = c.execute("PRAGMA quick_check").fetchone()[0]
        wypisz(tl(f"  Baza: wersja schematu {baza.wersja(c)}, kontrola spójności: {wynik}",
                  f"  Database: schema version {baza.wersja(c)}, consistency check: {wynik}"))
    except sqlite3.Error as e:
        wypisz(tl(f"  Baza: BŁĄD {e}", f"  Database: ERROR {e}"))
    wypisz(tl("  Ustawienia:", "  Settings:"))
    wyniki = config.sprawdz(cfg)
    if not wyniki:
        wypisz(tl("    wszystko w porządku", "    everything is fine"))
    for poziom, tekst in wyniki:
        wypisz(f"    [{t(poziom)}] {t(tekst)}")
    wypisz(tl("  Pliki programu:", "  Program files:"))
    for plik, znacznik in WERSJE_PLIKOW.items():
        sciezka = os.path.join(config.KATALOG_PROGRAMU, plik)
        if not os.path.exists(sciezka):
            wypisz(tl(f"    [BRAK]         {plik}", f"    [MISSING]      {plik}"))
            continue
        with open(sciezka, encoding="utf-8") as f:
            tekst = f.read()
        pierwsza = next((l.strip() for l in tekst.splitlines() if l.strip()), "")
        if pierwsza.lower() in ("python", "py", "```", "```python"):
            wypisz(tl(f"    [BŁĄD]         {plik}: w pierwszej linijce jest etykieta kodu",
                      f"    [ERROR]        {plik}: the first line is a code fence"))
        elif znacznik not in tekst:
            wypisz(tl(f"    [STARA WERSJA] {plik}", f"    [OLD VERSION]  {plik}"))
        else:
            wypisz(tl(f"    [OK]           {plik} ({len(tekst.splitlines())} linii)",
                      f"    [OK]           {plik} ({len(tekst.splitlines())} lines)"))


# ------------------------------------------------------------------ export menu

def menu_eksportu(nazwa, cfg):
    while True:
        wypisz()
        linia("=")
        wypisz(tl(f" EKSPORT, metoda: {t(cfg['metoda_eksportu'])}, folder: {cfg['efekt']}",
                  f" EXPORT, method: {t(cfg['metoda_eksportu'])}, folder: {cfg['efekt']}"))
        linia("=")
        wypisz(tl("   1. Pokaż plan (nic nie zmienia)", "   1. Show the plan (changes nothing)"))
        wypisz(tl("   2. Wykonaj eksport", "   2. Run the export"))
        wypisz(tl("   3. Sprawdź kompletność eksportu", "   3. Check export completeness"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), {0, 1, 2, 3})
        if o == 0:
            return
        if o == 1:
            uruchom("eksport.py", "--zestaw", nazwa, "--tylko-plan")
        elif o == 2:
            uruchom("eksport.py", "--zestaw", nazwa)
        else:
            uruchom("eksport.py", "--zestaw", nazwa, "--kontrola")
        pauza()


# ------------------------------------------------------------------------- main

def menu_aktualizacji(nazwa):
    while True:
        wypisz()
        linia("=")
        wypisz(tl(" AKTUALIZACJA BAZY", " DATABASE UPDATE"))
        linia("=")
        wypisz(tl("   1. Skan folderów (nowe, zmienione i brakujące pliki)",
                  "   1. Scan folders (new, changed and missing files)"))
        wypisz(tl("   2. Hashe (policz, od nowa, sprawdź zapisane)",
                  "   2. Hashes (compute, recompute, verify saved)"))
        wypisz(tl("   3. EXIF", "   3. EXIF"))
        wypisz(tl("   4. Wszystko po kolei: skan, hashe, EXIF, grupowanie, raporty",
                  "   4. Run everything: scan, hashes, EXIF, grouping, reports"))
        wypisz(tl("   5. Skan ostrożny (hash od nowa także dla plików ze zmienioną datą)",
                  "   5. Cautious scan (recompute hashes also for files with a changed date)"))
        wypisz(t("   0. Wróć"))
        o = pytaj_liczbe(t("Wybór"), set(range(6)))
        if o == 0:
            return
        if o == 1:
            uruchom("skan.py", "--zestaw", nazwa)
        elif o == 2:
            menu_hashy(nazwa)
            continue
        elif o == 3:
            uruchom("exif.py", "--zestaw", nazwa)
        elif o == 4:
            zestaw.uruchom_potok(nazwa)
        else:
            uruchom("skan.py", "--zestaw", nazwa, "--ostroznie")
        pauza()


def wybierz_zestaw():
    """Returns the name of the selected or newly created set. None = cancelled."""
    while True:
        zestawy = config.lista_zestawow()
        wypisz()
        if not zestawy:
            wypisz(tl("  Nie ma jeszcze żadnego zestawu.",
                      "  There is no set yet."))
            wypisz(tl("  Starą bazę z folderu v1 przeniesiesz poleceniem: py migracja.py",
                      "  You can migrate an old database from the v1 folder with: py migracja.py"))
        for i, z in enumerate(zestawy, 1):
            wypisz(f"   {i}. {z}")
        nowy = len(zestawy) + 1
        wypisz(tl(f"   {nowy}. Utwórz nowy zestaw", f"   {nowy}. Create a new set"))
        wypisz(t("   0. Wróć lub wyjdź"))
        o = pytaj_liczbe(t("Numer"), set(range(nowy + 1)))
        if o == 0:
            return None
        if o == nowy:
            nazwa = zestaw.kreator_zestawu()
            if nazwa:
                return nazwa
            continue
        return zestawy[o - 1]


def zmien_jezyk():
    """Changes the interface language and saves it in ustawienia.json."""
    wypisz(tl("  Wybierz jezyk:", "  Select language:"))
    wypisz("   1. polski")
    wypisz("   2. English")
    o = pytaj_liczbe(tl("Wybor", "Choice"), {0, 1, 2}, enter_zero=True)
    if o == 0:
        return
    nowy = "pl" if o == 1 else "en"
    config.zapisz_jezyk(nowy)
    jezyk.ustaw(nowy)
    wypisz(tl("  Jezyk zmieniony na polski.", "  Language changed to English."))


def main():
    jezyk.ustaw(config.wczytaj_jezyk())
    parser = argparse.ArgumentParser(description=t("Menu główne"))
    parser.add_argument("--zestaw")
    arg = parser.parse_args().zestaw
    zestawy = config.lista_zestawow()
    if arg:
        nazwa = arg
    elif len(zestawy) == 1:
        nazwa = zestawy[0]
    else:
        nazwa = wybierz_zestaw()
        if nazwa is None:
            return
    while True:
        cfg = config.wczytaj(nazwa)
        c = baza.polacz(config.sciezka_bazy(nazwa))
        wypisz()
        linia("#")
        wypisz(tl(f" SZUKANIE DUPLIKATÓW ZDJĘĆ, zestaw: {nazwa}",
                  f" PHOTO DUPLICATE FINDER, set: {nazwa}"))
        linia("#")
        pokaz_stan(nazwa, cfg, c)
        wypisz(tl("\n   1. Podgląd wyników (liczby, poziomy, rozkłady)",
                  "\n   1. Preview results (numbers, levels, distributions)"))
        wypisz(tl("   2. Aktualizacja bazy (skan, hashe, EXIF)", "   2. Database update (scan, hashes, EXIF)"))
        wypisz(tl("   3. Grupowanie (przelicz zdjęcia i numery ID)", "   3. Grouping (recompute photos and ID numbers)"))
        wypisz(tl("   4. Raporty CSV (katalog i lista do sprawdzenia)", "   4. CSV reports (catalog and review list)"))
        wypisz(tl("   5. Ręczne decyzje (P5, konflikty, oryginał)", "   5. Manual decisions (P5, conflicts, original)"))
        wypisz(tl("   6. Eksport", "   6. Export"))
        wypisz(tl("   7. Kontrola połączeń (czy łączenia są wiarygodne)", "   7. Link check (are the links reliable)"))
        wypisz(tl("   8. Foldery i ustawienia", "   8. Folders and settings"))
        wypisz(tl("   9. Gdzie co jest", "   9. Where things are"))
        wypisz(tl("  10. Sprawdź środowisko i wersje plików", "  10. Check environment and file versions"))
        wypisz(tl("  11. Zestawy i bazy (nowy zestaw, wersje bazy, porównanie)",
                  "  11. Sets and databases (new set, database versions, comparison)"))
        wypisz(tl("  12. Język interfejsu", "  12. Interface language"))
        wypisz(t("   0. Wyjście"))
        o = pytaj_liczbe(t("Wybór"), set(range(13)))
        if o == 0:
            return
        elif o == 1:
            menu_podgladow(cfg, c)
        elif o == 2:
            c.close()
            menu_aktualizacji(nazwa)
        elif o == 3:
            wypisz(tl("\n  Przelicza grupy zgodnie z decyzjami. Numery ID zostają bez zmian.",
                      "\n  Recomputes groups according to decisions. ID numbers stay unchanged."))
            c.close()
            uruchom("grupowanie.py", "--zestaw", nazwa)
            pauza()
        elif o == 4:
            wypisz(tl("\n  Zamknij pliki CSV w Excelu, zanim je nadpiszesz.",
                      "\n  Close CSV files in Excel before overwriting them."))
            c.close()
            uruchom("raporty.py", "--zestaw", nazwa)
            pauza()
        elif o == 5:
            c.close()
            uruchom("decyzje.py", "--zestaw", nazwa)
        elif o == 6:
            menu_eksportu(nazwa, cfg)
        elif o == 7:
            c.close()
            uruchom("kontrola_laczen.py", "--zestaw", nazwa)
            pauza()
        elif o == 8:
            menu_ustawien(nazwa, cfg, c)
        elif o == 9:
            gdzie_co_jest(nazwa, cfg)
            pauza()
        elif o == 10:
            srodowisko(nazwa, cfg, c)
            pauza()
        elif o == 11:
            c.close()
            nowa = menu_zestawow(nazwa)
            if nowa:
                nazwa = nowa
            continue
        elif o == 12:
            c.close()
            zmien_jezyk()
            continue
        try:
            c.close()
        except sqlite3.Error:
            pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        wypisz(tl("\nPrzerwano.", "\nInterrupted."))
