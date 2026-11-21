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
import wersje
import zestaw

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
    print(znak * 74)


def pauza():
    try:
        input("\n  Enter - wróć ")
    except EOFError:
        pass


def pytaj_liczbe(pytanie, dozwolone, enter_zero=False):
    """enter_zero: an empty Enter counts as 0 (only for 'no change' questions)."""
    while True:
        try:
            odp = input(f"  {pytanie}: ").strip()
        except EOFError:
            return 0
        if odp == "" and enter_zero and 0 in dozwolone:
            return 0
        if odp.isdigit() and int(odp) in dozwolone:
            return int(odp)
        print(f"    Wpisz jedną z liczb: {', '.join(str(x) for x in sorted(dozwolone))}")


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
    print()
    linia("=")
    print(f"  Uruchamiam: {skrypt} {' '.join(args)}")
    linia("=")
    try:
        kod = subprocess.run([sys.executable, os.path.join(config.KATALOG_PROGRAMU, skrypt),
                              *args]).returncode
    except KeyboardInterrupt:
        print("\n  Przerwano (Ctrl+C).")
        return
    linia("=")
    print("  Zakończono pomyślnie." if kod == 0 else f"  Skrypt zakończył się błędem (kod {kod}).")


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

    print(f"  Pliki w bazie: {pliki}, z hashem: {z_hashem}, wpisy EXIF: {exif}"
          + (f", spoza listy zdjęć: {inne}" if inne else ""))
    if hashe_do or exif_do or nieprzypisane:
        print(f"  Do zaktualizowania: hashe {hashe_do}, EXIF {exif_do}, pliki bez zdjęcia "
              f"{nieprzypisane}   (opcja Aktualizacja bazy)")
    print(f"  Zdjęcia (ID): {zdjec}, konflikty: {konfliktow}, niepotwierdzone P5 (pliki): {p5}")
    print(f"  Ostatnie grupowanie: {data_grup or 'nie wykonano'}")
    zapisane = wersje.lista_wersji(nazwa)
    if zapisane:
        print(f"  Zapisane wersje bazy: {len(zapisane)} (ostatnia "
              f"{datetime.fromtimestamp(zapisane[0][2]):%Y-%m-%d %H:%M})")
    print(f"  Decyzje: {decyzji}, niezastosowane: {nowe}"
          + ("   (uruchom grupowanie)" if nowe else ""))
    if w_eksporcie:
        print(f"  Eksport: {w_eksporcie} z {pliki + inne} plików ({data_eksportu}), "
              f"metoda: {cfg['metoda_eksportu']}")
    else:
        print(f"  Eksport: jeszcze nie wykonano, metoda: {cfg['metoda_eksportu']}")
    stare = stare_wersje_plikow()
    if stare:
        print(f"  [UWAGA] Pliki programu w starej wersji lub brakujące: {', '.join(stare)} "
              "(szczegóły: opcja 10)")
    for poziom, tekst in config.sprawdz(cfg):
        print(f"  [{poziom}] {tekst}")


# --------------------------------------------------------------------- previews

def podglad_pliki(c):
    n, b = c.execute("SELECT COUNT(*), COALESCE(SUM(rozmiar),0) FROM pliki").fetchone()
    print(f"  Plików: {n}, razem {gb(b)}")
    for e, k, s in c.execute("SELECT rozszerzenie, COUNT(*), SUM(rozmiar) FROM pliki "
                             "GROUP BY rozszerzenie ORDER BY 2 DESC"):
        print(f"    {e:8} {k:7} plików {gb(s):>10}")
    zh, uh = c.execute("SELECT COUNT(hash), COUNT(DISTINCT hash) FROM pliki").fetchone()
    print(f"  Z hashem: {zh}, różnych zawartości wśród nich: {uh}")


def podglad_zdjecia(c):
    print("  Pliki wg roli i poziomu (liczba, rozmiar):")
    nazwy = {0: "oryginał", 1: "P1 identyczne", 2: "P2 ten sam RAW", 3: "P3 numery aparatu",
             4: "P4 czas lub ręczne", 5: "P5 do sprawdzenia", None: "konflikt"}
    for poziom, k, s in c.execute(
            "SELECT a.poziom, COUNT(*), SUM(p.rozmiar) FROM przypisania a "
            "JOIN pliki p ON p.id = a.plik_id GROUP BY a.poziom ORDER BY a.poziom"):
        print(f"    {nazwy.get(poziom, poziom):20} {k:7} {gb(s):>10}")
    print("  Dowody (pliki, które nie są oryginałami):")
    for d, k in c.execute("SELECT dowod, COUNT(*) FROM przypisania WHERE poziom > 1 "
                          "GROUP BY dowod ORDER BY 2 DESC"):
        print(f"    {d:20} {k}")


def podglad_grupy(c):
    zawartosci = Counter()
    for (n,) in c.execute("SELECT COUNT(DISTINCT COALESCE(p.hash, 'id' || p.id)) "
                          "FROM przypisania a JOIN pliki p ON p.id = a.plik_id "
                          "GROUP BY a.zdjecie_id"):
        zawartosci[n] += 1
    print("  Ile różnych zawartości ma jedno zdjęcie:")
    for k in sorted(zawartosci):
        print(f"    {k:3} -> {zawartosci[k]} zdjęć")
    print("  Największe zdjęcia wg liczby plików:")
    for zid, n, nazwa in c.execute(
            "SELECT a.zdjecie_id, COUNT(*), p.nazwa FROM przypisania a "
            "JOIN zdjecia z ON z.id = a.zdjecie_id JOIN pliki p ON p.id = z.oryginal_plik_id "
            "GROUP BY a.zdjecie_id ORDER BY 2 DESC LIMIT 5"):
        print(f"    zdjęcie {zid:06d}: {n} plików, oryginał {nazwa}")
    odzysk = zapytaj_baze(c, "SELECT SUM(p.rozmiar) FROM przypisania a "
                             "JOIN pliki p ON p.id = a.plik_id WHERE a.poziom = 1")
    print(f"  Dokładne kopie (P1) zajmują razem {gb(odzysk)}.")


def podglad_decyzje(c):
    for typ, k in c.execute("SELECT typ, COUNT(*) FROM decyzje GROUP BY typ"):
        print(f"    {typ:10} {k}")
    if not zapytaj_baze(c, "SELECT COUNT(*) FROM decyzje"):
        print("    brak decyzji")


def podglad_eksport(c, cfg):
    n = zapytaj_baze(c, "SELECT COUNT(*) FROM eksport")
    if not n:
        print("  Eksport jeszcze nie został wykonany.")
        return
    print(f"  Rekordów eksportu: {n}, ostatnia zmiana: {zapytaj_baze(c, 'SELECT MAX(data) FROM eksport', '')}")
    for rola, k in c.execute("SELECT rola, COUNT(*) FROM eksport GROUP BY rola"):
        print(f"    {rola:5} {k}")
    print(f"  Folder wynikowy: {cfg['efekt']}")
    brak = 0
    for (sciezka,) in c.execute("SELECT sciezka_docelowa FROM eksport ORDER BY RANDOM() LIMIT 300"):
        if not os.path.exists(sciezka):
            brak += 1
    print(f"  Próbka 300 plików: brakuje na dysku {brak}. Pełną kontrolę robi eksport.py --kontrola.")


def menu_podgladow(cfg, c):
    pozycje = [("Pliki i rozszerzenia", lambda: podglad_pliki(c)),
               ("Zdjęcia, poziomy i dowody", lambda: podglad_zdjecia(c)),
               ("Rozkład wielkości zdjęć", lambda: podglad_grupy(c)),
               ("Zapisane decyzje", lambda: podglad_decyzje(c)),
               ("Stan eksportu", lambda: podglad_eksport(c, cfg))]
    while True:
        print()
        linia("=")
        print(" PODGLĄD WYNIKÓW")
        linia("=")
        for i, (opis, _) in enumerate(pozycje, 1):
            print(f"   {i}. {opis}")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", set(range(len(pozycje) + 1)))
        if o == 0:
            return
        print()
        try:
            pozycje[o - 1][1]()
        except sqlite3.Error as e:
            print(f"  Brak danych (uruchom wcześniejsze kroki): {e}")
        pauza()


# -------------------------------------------------------------------- settings

def sprawdz_zrodlo(cfg, c, zrodlo):
    """Compares a sample of files from the database with the disk after a path change."""
    if not os.path.isdir(zrodlo["sciezka"]):
        print("  Folder jest niedostępny, nie sprawdzono plików.")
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
    print(f"  Próbka {len(probka)} plików: znaleziono {jest}, zgodny rozmiar {zgodne}.")
    if jest < len(probka):
        print("  UWAGA: część plików z bazy nie leży pod tą ścieżką.")


def zapisz_zmiane(cfg, stare):
    problemy = [t for p, t in config.sprawdz(cfg) if p == "BŁĄD"]
    if problemy:
        print("\n  Ta zmiana powoduje błędy:")
        for t in problemy:
            print("    -", t)
        print("    1 = cofnij zmianę")
        print("    2 = zachowaj mimo błędów")
        if pytaj_liczbe("Wybór", {1, 2}) == 1:
            cfg.clear()
            cfg.update(stare)
            print("  Cofnięto.")
            return False
    config.zapisz(cfg)
    print("  Zapisano (kopia poprzedniego configu w folderze 'kopie').")
    return True


def zmien_sciezke(cfg, klucz, opis, ostrzezenie=""):
    print(f"\n  {opis}\n  Obecnie: {cfg[klucz]}")
    if ostrzezenie:
        print(f"  Uwaga: {ostrzezenie}")
    nowa = czysta_sciezka(input("  Nowa ścieżka (Enter lub 0 = bez zmian): "))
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
        print()
        linia("=")
        print(" FOLDERY ZE ZDJĘCIAMI")
        linia("=")
        for z in cfg["zrodla"]:
            dostepny = "dostępny" if os.path.isdir(z["sciezka"]) else "NIEDOSTĘPNY"
            znacznik = " (główny)" if z.get("glowny") else ""
            wl = "" if z.get("wlaczony", True) else " [wyłączony]"
            print(f"   {z['id']}. {z['etykieta']}{znacznik}{wl}: {z['sciezka']}  [{dostepny}]")
        print("\n   1. Zmień ścieżkę folderu (na przykład po przeniesieniu zdjęć na inny dysk)")
        print("   2. Włącz lub wyłącz folder")
        print("   3. Dodaj folder źródłowy")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", {0, 1, 2, 3})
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
        nr = pytaj_liczbe("Numer folderu (0 lub Enter = anuluj)", numery | {0}, enter_zero=True)
        if nr == 0:
            continue
        zrodlo = next(z for z in cfg["zrodla"] if z["id"] == nr)
        stare = json_kopia(cfg)
        if o == 1:
            nowa = czysta_sciezka(input("  Nowa ścieżka (Enter lub 0 = bez zmian): "))
            if not nowa:
                continue
            zrodlo["sciezka"] = nowa
            if zapisz_zmiane(cfg, stare):
                sprawdz_zrodlo(cfg, c, zrodlo)
        else:
            if zrodlo.get("glowny"):
                print("  Folderu głównego nie można wyłączyć.")
            else:
                zrodlo["wlaczony"] = not zrodlo.get("wlaczony", True)
                zapisz_zmiane(cfg, stare)
        pauza()


def menu_ustawien(nazwa, cfg, c):
    while True:
        print()
        linia("=")
        print(f" USTAWIENIA, zestaw: {nazwa}")
        linia("=")
        print(f"   Plik konfiguracji: {config.sciezka_configu(nazwa)}")
        print(f"   1. Foldery ze zdjęciami ({len(cfg['zrodla'])})")
        print(f"   2. Folder wynikowy (efekt):  {cfg['efekt']}")
        print(f"   3. Folder tmp:               {cfg['tmp']}")
        print(f"   4. ExifTool:                 {cfg['exiftool']}"
              f"  [{'znaleziono' if config.exiftool_sciezka(cfg) else 'NIE ZNALEZIONO'}]")
        print(f"   5. Metoda eksportu:          {cfg['metoda_eksportu']}")
        print(f"   6. P5 do folderu p5:         {'tak' if cfg.get('p5_do_folderu', True) else 'nie'}")
        print(f"   7. Tryb tmp:                 {cfg['tryb_tmp']}, czyszczenie: "
              f"{'tak' if cfg['czyszczenie_tmp'] else 'nie'}")
        print(f"   8. Zakres eksportu:          duplikaty do P{cfg.get('eksport_max_poziom', 5)}"
              + (f", pomijam {', '.join('P' + str(p) for p in cfg['eksport_pomin_poziomy'])}"
                 if cfg.get('eksport_pomin_poziomy') else "")
              + f", inne: {'tak' if cfg.get('eksport_inne', True) else 'nie'}")
        tow = cfg.get("rozszerzenia_towarzyszace") or []
        print("   9. Pliki towarzyszace:       " + (", ".join(tow) if tow else "brak (ignorowane jak inne)"))
        print("   10. Styl nazw w eksporcie:    " + ("z numerem ID (domyslnie)" if cfg.get("eksport_styl_nazw","id")=="id" else "oryginalna nazwa"))
        print("   11. Zmiana nazw towarzyszacych: " + ("tak" if cfg.get("towarzyszace_zmiana_nazwy", True) else "nie"))
        print("   12. Prefiks duplikatow:       " + ("numer ID (domyslnie)" if cfg.get("eksport_duplikaty_prefiks","id")=="id" else "nazwa oryginalu"))
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", set(range(13)))
        if o == 0:
            return
        stare = json_kopia(cfg)
        if o == 1:
            ustawienia_zrodel(cfg, c)
            continue
        if o == 2:
            zmien_sciezke(cfg, "efekt", "Folder wynikowy",
                          "po zmianie następny eksport przeniesie istniejące pliki "
                          "w nowe miejsce.")
        elif o == 3:
            zmien_sciezke(cfg, "tmp", "Folder tmp do oglądania spornych grup")
        elif o == 4:
            zmien_sciezke(cfg, "exiftool", "Ścieżka do exiftool.exe")
        elif o == 5:
            print("    1 = kopiowanie (domyślne)")
            print("    2 = przenoszenie (usuwa pliki ze źródeł)")
            print("    3 = twarde dowiązania (ten sam dysk NTFS)")
            m = pytaj_liczbe("Wybór (0 lub Enter = bez zmian)", {0, 1, 2, 3}, enter_zero=True)
            if m:
                cfg["metoda_eksportu"] = ("kopiowanie", "przenoszenie", "dowiazania")[m - 1]
                zapisz_zmiane(cfg, stare)
        elif o == 6:
            cfg["p5_do_folderu"] = not cfg.get("p5_do_folderu", True)
            print(f"  P5 do folderu p5: {'tak' if cfg['p5_do_folderu'] else 'nie'}. "
                  "Zmiana działa po ponownym grupowaniu.")
            zapisz_zmiane(cfg, stare)
        elif o == 7:
            uruchom("decyzje.py", "--zestaw", nazwa)
            cfg.clear()
            cfg.update(config.wczytaj(nazwa))
        elif o == 8:
            menu_zakresu(nazwa, cfg, c)
            continue
        elif o == 10:
            print("    1 = z numerem ID (domyslnie)")
            print("    2 = oryginalna nazwa pliku (bez numeru ID)")
            n = pytaj_liczbe("Wybór (0 lub Enter = bez zmian)", {0, 1, 2}, enter_zero=True)
            if n:
                cfg["eksport_styl_nazw"] = "id" if n == 1 else "oryginal"
                zapisz_zmiane(cfg, stare)
            pauza()
            continue
        elif o == 11:
            cfg["towarzyszace_zmiana_nazwy"] = not cfg.get("towarzyszace_zmiana_nazwy", True)
            print("  Zmiana nazw plikow towarzyszacych: " + ("tak" if cfg["towarzyszace_zmiana_nazwy"] else "nie"))
            zapisz_zmiane(cfg, stare)
            pauza()
            continue
        elif o == 12:
            print("    1 = numer ID zdjecia (domyslnie)")
            print("    2 = oryginalna nazwa pliku oryginalu")
            n = pytaj_liczbe("Wybór (0 lub Enter = bez zmian)", {0, 1, 2}, enter_zero=True)
            if n:
                cfg["eksport_duplikaty_prefiks"] = "id" if n == 1 else "nazwa_oryginalu"
                zapisz_zmiane(cfg, stare)
            pauza()
            continue
        elif o == 9:
            while True:
                tow = cfg.get("rozszerzenia_towarzyszace") or []
                print()
                linia("=")
                print(" PLIKI TOWARZYSZACE (sidecary)")
                linia("=")
                print("  Obecne rozszerzenia: " + (", ".join(tow) if tow else "brak"))
                print("  Puste = ignorowane jak inne pliki (dawne zachowanie).")
                print()
                print("   1. Dodaj rozszerzenie (np. .xmp)")
                print("   2. Usun rozszerzenie")
                print("   3. Wylacz (wyczysc liste)")
                print("   4. Pokaz dopasowania plikow towarzyszacych (do ktorego zdjecia)")
                print("   0. Wroć")
                oo = pytaj_liczbe("Wybór", {0, 1, 2, 3, 4})
                if oo == 0:
                    break
                stare2 = json_kopia(cfg)
                if oo == 1:
                    ext = input("  Rozszerzenie (z kropka, np. .xmp): ").strip().lower()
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
                        print(f"   {i}. {e}")
                    nr = pytaj_liczbe("Numer do usuniecia (0 = anuluj)", set(range(len(tow) + 1)), enter_zero=True)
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
        print()
        linia("=")
        print(" ZAKRES EKSPORTU")
        linia("=")
        print("  D = duplikat (folder duplikaty\\pN), U = unikat (folder unikaty),")
        print("  X = nie kopiuj wcale. Zmiana stanu jednego poziomu przelacza cyklicznie.\n")
        for p in range(1, 6):
            k, s = rozmiary.get(p, (0, 0))
            if p in pomin:
                stan = "X"
            elif p in duplikaty:
                stan = "D"
            else:
                stan = "U"
            print(f"    {OPISY_POZIOMOW[p]:36} {k:7} plikow {gb(s):>10}   [{stan}]")
        print(f"    {'Pliki spoza listy zdjec (inne)':36} {k_inne:7} plikow {gb(s_inne):>10}   "
              f"{'kopiuj' if cfg.get('eksport_inne', True) else '[NIE KOPIUJE]'}")
        print("\n   1. Przelacz stan poziomu (D/U/X)")
        print("   2. Ustaw wszystkie poziomy jako duplikaty (D)")
        print("   3. Tylko dokładne kopie (P1) jako duplikaty, reszta unikaty")
        print("   4. Wlacz lub wylacz kopiowanie plikow spoza listy zdjec (inne)")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", {0, 1, 2, 3, 4})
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
        print("  Plan eksportu (menu Eksport, opcja 1) pokaze, co sie zmieni. Nic nie jest kasowane.")
        pauza()


# ------------------------------------------------------------------------- hashes

def wybierz_numer_folderu(cfg, wszystkie=False):
    for z in cfg["zrodla"]:
        print(f"   {z['id']}. {z['etykieta']}: {z['sciezka']}")
    dozwolone = {z["id"] for z in cfg["zrodla"]} | {0}
    tekst = "Numer folderu (0 = wszystkie)" if wszystkie else "Numer folderu (0 lub Enter = anuluj)"
    return pytaj_liczbe(tekst, dozwolone, enter_zero=not wszystkie)


def menu_hashy(nazwa):
    cfg = config.wczytaj(nazwa)
    while True:
        print()
        linia("=")
        print(" HASHE")
        linia("=")
        print("   1. Policz brakujące hashe (pliki o powtarzającym się rozmiarze)")
        print("   2. Policz hashe wszystkich plików, także o unikalnym rozmiarze")
        print("   3. Policz od nowa hashe jednego folderu źródłowego")
        print("   4. Sprawdź zapisane hashe (czyta pliki, nic nie zmienia, wykrywa uszkodzenia)")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", set(range(5)))
        if o == 0:
            return
        if o == 1:
            uruchom("hashe.py", "--zestaw", nazwa)
        elif o == 2:
            uruchom("hashe.py", "--zestaw", nazwa, "--wszystkie")
        elif o == 3:
            print()
            nr = wybierz_numer_folderu(cfg)
            if not nr:
                continue
            uruchom("hashe.py", "--zestaw", nazwa, "--zrodlo", str(nr), "--od-nowa")
        else:
            print()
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
        print()
        linia("=")
        print(f" ZESTAWY I BAZY, aktywny zestaw: {nazwa}")
        linia("=")
        print(f"  Zestawy: {', '.join(config.lista_zestawow())}")
        print(f"  Baza: {baza_sciezka} "
              f"({os.path.getsize(baza_sciezka) / 1e6:.1f} MB)" if os.path.exists(baza_sciezka)
              else "  Baza: jeszcze nie istnieje")
        print("\n   1. Utwórz nowy zestaw (podajesz ścieżki, program tworzy config i bazę)")
        print("   2. Przełącz na inny zestaw")
        print("   3. Zbuduj lub zaktualizuj bazę tego zestawu (z zapisem poprzedniej wersji")
        print("      i porównaniem, co się zmieniło)")
        print("   4. Zapisz teraz wersję bazy")
        print("   5. Pokaż zapisane wersje bazy")
        print("   6. Porównaj bieżącą bazę z zapisaną wersją")
        print("   7. Przywróć zapisaną wersję bazy")
        print("   8. Szczegóły zestawu")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", set(range(9)))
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
            print("\n  Skan, hashe, EXIF, grupowanie i raporty po kolei. Jeśli baza już istnieje,")
            print("  jej poprzednia wersja zostanie zapisana, a na końcu zobaczysz zmiany.")
            if pytaj_liczbe("1 = uruchom, 0 = anuluj", {0, 1}, enter_zero=True):
                zestaw.uruchom_potok(nazwa)
            pauza()
        elif o == 4:
            sciezka = wersje.zrob_migawke(nazwa, "reczna", cfg.get("wersje_bazy_max", 30))
            print(f"  Zapisano: {sciezka}" if sciezka else "  Baza jest pusta, nic nie zapisano.")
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
            print(f"\n  Plik konfiguracji: {config.sciezka_configu(nazwa)}")
            print(f"  Folder wynikowy:   {cfg['efekt']}")
            print(f"  Folder tmp:        {cfg['tmp']}")
            c = baza.polacz(baza_sciezka)
            for z in cfg["zrodla"]:
                n = zapytaj_baze(c, f"SELECT COUNT(*) FROM pliki WHERE zrodlo_id = {z['id']}")
                dostepny = "dostępny" if os.path.isdir(z["sciezka"]) else "NIEDOSTĘPNY"
                print(f"  Folder {z['id']} ({z['etykieta']}): {z['sciezka']}  "
                      f"[{dostepny}, plików w bazie: {n}]")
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
    print()
    linia("=")
    print(" GDZIE CO JEST")
    linia("=")
    print(f"  Ustawienia zestawu leżą w pliku: {config.sciezka_configu(nazwa)}")
    print("  Zmieniasz je z menu (opcja Ustawienia) albo ręcznie w tym pliku.\n")
    for klucz in ("efekt", "tmp", "exiftool", "metoda_eksportu", "tryb_tmp",
                  "czyszczenie_tmp", "najnizszy_poziom_auto", "p5_do_folderu"):
        print(f"    {klucz:22} = {cfg.get(klucz)}")
    for z in cfg["zrodla"]:
        print(f"    zrodlo {z['id']:<15} = {z['sciezka']}")
    print(f"    {'ranking_formatow':22} = {cfg['ranking_formatow']}")
    print(f"    {'ignoruj_wzorce':22} = {cfg['ignoruj_wzorce']}")
    print(f"    {'rozszerzenia_zdjec':22} = {cfg['rozszerzenia_zdjec']}")
    print(f"    {'rozszerzenia_towarzyszace':22} = {cfg.get('rozszerzenia_towarzyszace')}")
    print(f"\n  Baza danych:        {config.sciezka_bazy(nazwa)}")
    print(f"  Raporty:            {config.katalog_raportow(nazwa)}")
    print(f"  Foldery programu:   {config.KATALOG_PROGRAMU}")
    print("\n  Stałe zapisane w kodzie (zmiana wymaga edycji pliku):")
    for opis, plik, wzorzec in STALE_W_KODZIE:
        nr = znajdz_linie(plik, wzorzec)
        print(f"    {plik:16} linia {nr if nr else '?':<5} {opis}")


def srodowisko(nazwa, cfg, c):
    print()
    linia("=")
    print(" SPRAWDZENIE ŚRODOWISKA")
    linia("=")
    print(f"  Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, "
          f"{platform.platform()}")
    exe = config.exiftool_sciezka(cfg)
    if exe:
        try:
            wersja = subprocess.run([exe, "-ver"], capture_output=True, text=True).stdout.strip()
        except OSError:
            wersja = "nie uruchamia się"
        print(f"  ExifTool: {exe} (wersja {wersja})")
    else:
        print("  ExifTool: NIE ZNALEZIONO")
    for z in cfg["zrodla"]:
        print(f"  Folder {z['id']}: {z['sciezka']}  "
              f"[{'dostępny' if os.path.isdir(z['sciezka']) else 'NIEDOSTĘPNY'}]")
    efekt_rodzic = cfg["efekt"]
    while efekt_rodzic and not os.path.exists(efekt_rodzic):
        nowy = os.path.dirname(efekt_rodzic)
        if nowy == efekt_rodzic:
            break
        efekt_rodzic = nowy
    if efekt_rodzic and os.path.exists(efekt_rodzic):
        print(f"  Wolne miejsce przy folderze wynikowym: {gb(shutil.disk_usage(efekt_rodzic).free)}")
    try:
        wynik = c.execute("PRAGMA quick_check").fetchone()[0]
        print(f"  Baza: wersja schematu {baza.wersja(c)}, kontrola spójności: {wynik}")
    except sqlite3.Error as e:
        print(f"  Baza: BŁĄD {e}")
    print("  Ustawienia:")
    wyniki = config.sprawdz(cfg)
    if not wyniki:
        print("    wszystko w porządku")
    for poziom, tekst in wyniki:
        print(f"    [{poziom}] {tekst}")
    print("  Pliki programu:")
    for plik, znacznik in WERSJE_PLIKOW.items():
        sciezka = os.path.join(config.KATALOG_PROGRAMU, plik)
        if not os.path.exists(sciezka):
            print(f"    [BRAK]         {plik}")
            continue
        with open(sciezka, encoding="utf-8") as f:
            tekst = f.read()
        pierwsza = next((l.strip() for l in tekst.splitlines() if l.strip()), "")
        if pierwsza.lower() in ("python", "py", "```", "```python"):
            print(f"    [BŁĄD]         {plik}: w pierwszej linijce jest etykieta kodu")
        elif znacznik not in tekst:
            print(f"    [STARA WERSJA] {plik}")
        else:
            print(f"    [OK]           {plik} ({len(tekst.splitlines())} linii)")


# ------------------------------------------------------------------ export menu

def menu_eksportu(nazwa, cfg):
    while True:
        print()
        linia("=")
        print(f" EKSPORT, metoda: {cfg['metoda_eksportu']}, folder: {cfg['efekt']}")
        linia("=")
        print("   1. Pokaż plan (nic nie zmienia)")
        print("   2. Wykonaj eksport")
        print("   3. Sprawdź kompletność eksportu")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", {0, 1, 2, 3})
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
        print()
        linia("=")
        print(" AKTUALIZACJA BAZY")
        linia("=")
        print("   1. Skan folderów (nowe, zmienione i brakujące pliki)")
        print("   2. Hashe (policz, od nowa, sprawdź zapisane)")
        print("   3. EXIF")
        print("   4. Wszystko po kolei: skan, hashe, EXIF, grupowanie, raporty")
        print("   5. Skan ostrożny (hash od nowa także dla plików ze zmienioną datą)")
        print("   0. Wróć")
        o = pytaj_liczbe("Wybór", set(range(6)))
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
        print()
        if not zestawy:
            print("  Nie ma jeszcze żadnego zestawu.")
            print("  Starą bazę z folderu v1 przeniesiesz poleceniem: py migracja.py")
        for i, z in enumerate(zestawy, 1):
            print(f"   {i}. {z}")
        nowy = len(zestawy) + 1
        print(f"   {nowy}. Utwórz nowy zestaw")
        print("   0. Wróć lub wyjdź")
        o = pytaj_liczbe("Numer", set(range(nowy + 1)))
        if o == 0:
            return None
        if o == nowy:
            nazwa = zestaw.kreator_zestawu()
            if nazwa:
                return nazwa
            continue
        return zestawy[o - 1]


def main():
    parser = argparse.ArgumentParser(description="Menu główne")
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
        print()
        linia("#")
        print(f" SZUKANIE DUPLIKATÓW ZDJĘĆ, zestaw: {nazwa}")
        linia("#")
        pokaz_stan(nazwa, cfg, c)
        print("\n   1. Podgląd wyników (liczby, poziomy, rozkłady)")
        print("   2. Aktualizacja bazy (skan, hashe, EXIF)")
        print("   3. Grupowanie (przelicz zdjęcia i numery ID)")
        print("   4. Raporty CSV (katalog i lista do sprawdzenia)")
        print("   5. Ręczne decyzje (P5, konflikty, oryginał)")
        print("   6. Eksport")
        print("   7. Kontrola połączeń (czy łączenia są wiarygodne)")
        print("   8. Foldery i ustawienia")
        print("   9. Gdzie co jest")
        print("  10. Sprawdź środowisko i wersje plików")
        print("  11. Zestawy i bazy (nowy zestaw, wersje bazy, porównanie)")
        print("   0. Wyjście")
        o = pytaj_liczbe("Wybór", set(range(12)))
        if o == 0:
            return
        elif o == 1:
            menu_podgladow(cfg, c)
        elif o == 2:
            c.close()
            menu_aktualizacji(nazwa)
        elif o == 3:
            print("\n  Przelicza grupy zgodnie z decyzjami. Numery ID zostają bez zmian.")
            c.close()
            uruchom("grupowanie.py", "--zestaw", nazwa)
            pauza()
        elif o == 4:
            print("\n  Zamknij pliki CSV w Excelu, zanim je nadpiszesz.")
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
        try:
            c.close()
        except sqlite3.Error:
            pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nPrzerwano.")
