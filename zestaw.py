import os
import re
import subprocess
import sys

import baza
import config
import wersje
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ZABRONIONE_W_NAZWIE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Order of steps during a full set update.
KROKI_POTOKU = ["skan.py", "hashe.py", "exif.py", "grupowanie.py", "raporty.py"]
OPISY_KROKOW = {
    "skan.py": "skan folderów (nowe, zmienione i brakujące pliki)",
    "hashe.py": "hashe plików o powtarzającym się rozmiarze",
    "exif.py": "odczyt EXIF",
    "grupowanie.py": "grupowanie w zdjęcia i numery ID",
    "raporty.py": "raporty CSV z nowymi nazwami",
}


def poprawna_nazwa(nazwa):
    return (bool(nazwa) and nazwa == nazwa.strip() and not nazwa.endswith(".")
            and not ZABRONIONE_W_NAZWIE.search(nazwa))


def domyslny_efekt(root, nazwa):
    dysk = os.path.splitdrive(os.path.abspath(root))[0]
    return os.path.join(dysk + os.sep, f"Efekt_{nazwa}")


def etykieta_folderu(sciezka):
    return os.path.basename(sciezka.rstrip("\\/")) or sciezka


def blad_ustawien(cfg):
    return [t for poziom, t in config.sprawdz(cfg) if poziom == "BŁĄD"]


def utworz_zestaw(nazwa, root, efekt=None, tmp=None):
    """Creates the set folder with config and an empty database. Raises ValueError on error."""
    if not poprawna_nazwa(nazwa):
        raise ValueError("Nazwa zestawu jest pusta albo zawiera znaki niedozwolone w nazwach folderów.")
    if os.path.exists(config.katalog_zestawu(nazwa)):
        raise ValueError(f"Zestaw '{nazwa}' już istnieje.")
    if not os.path.isabs(root):
        raise ValueError("Folder ze zdjęciami musi mieć ścieżkę bezwzględną (na przykład E:\\Foto).")
    if not os.path.isdir(root):
        raise ValueError(f"Folder ze zdjęciami nie istnieje: {root}")
    efekt = efekt or domyslny_efekt(root, nazwa)
    tmp = tmp or config.domyslny_tmp(efekt)

    cfg = config.nowy_config(nazwa)
    cfg["zrodla"] = [{"id": 1, "etykieta": etykieta_folderu(root), "sciezka": root,
                      "glowny": True, "wlaczony": True}]
    cfg["efekt"], cfg["tmp"] = efekt, tmp
    problemy = blad_ustawien(cfg)
    if problemy:
        raise ValueError("; ".join(problemy))

    config.utworz_katalogi(nazwa)
    c = baza.utworz(config.sciezka_bazy(nazwa))
    c.execute("INSERT INTO zrodla VALUES (1, ?)", (cfg["zrodla"][0]["etykieta"],))
    c.commit()
    c.close()
    config.zapisz(cfg, kopia=False)
    return cfg


def dodaj_zrodlo(nazwa, sciezka, etykieta=None):
    """Adds an additional source folder. Returns its number. ValueError on error."""
    cfg = config.wczytaj(nazwa)
    if not os.path.isabs(sciezka):
        raise ValueError("Ścieżka musi być bezwzględna (na przykład E:\\Foto).")
    if not os.path.isdir(sciezka):
        raise ValueError(f"Folder nie istnieje: {sciezka}")
    numer = max([z["id"] for z in cfg["zrodla"]] + [0]) + 1
    etykieta = etykieta or etykieta_folderu(sciezka)
    if any(z["etykieta"] == etykieta for z in cfg["zrodla"]):
        etykieta = f"{etykieta}_{numer}"
    cfg["zrodla"].append({"id": numer, "etykieta": etykieta, "sciezka": sciezka,
                          "glowny": False, "wlaczony": True})
    problemy = blad_ustawien(cfg)
    if problemy:
        raise ValueError("; ".join(problemy))
    c = baza.polacz(config.sciezka_bazy(nazwa))
    c.execute("INSERT INTO zrodla VALUES (?, ?)", (numer, etykieta))
    c.commit()
    c.close()
    config.zapisz(cfg)
    return numer


def uruchom_krok(skrypt, nazwa, *args):
    wypisz(f"\n  --- {skrypt} {' '.join(args)}")
    try:
        return subprocess.run([sys.executable, os.path.join(config.KATALOG_PROGRAMU, skrypt),
                               "--zestaw", nazwa, *args]).returncode
    except KeyboardInterrupt:
        wypisz("\n  Przerwano (Ctrl+C).")
        return 1


def uruchom_potok(nazwa, kroki=None, zrodlo=None):
    """Runs the steps one by one and stops at the first error. If the database
    already exists, saves its previous version and shows what changed at the end."""
    if getattr(baza, "WERSJA_SCHEMATU", 1) < 2:
        wypisz("\n  Plik baza.py ma starą wersję (bez tabeli 'inne'). Podmień baza.py na najnowszy\n  i uruchom ponownie. Stare wersje plików pokaże menu, opcja 10.")
        return False
    try:
        limit = config.wczytaj(nazwa).get("wersje_bazy_max", 30)
    except (OSError, ValueError):
        limit = 30
    migawka = wersje.zrob_migawke(nazwa, "przed_aktualizacja", limit)
    if migawka:
        wypisz(f"\n  Zapisano poprzednią wersję bazy: {os.path.basename(migawka)}")
    for skrypt in kroki or KROKI_POTOKU:
        args = []
        if skrypt == "skan.py":
            args = ["--bez-migawki"] + (["--zrodlo", str(zrodlo)] if zrodlo else [])
        elif skrypt == "grupowanie.py":
            args = ["--bez-migawki"]
        if uruchom_krok(skrypt, nazwa, *args) != 0:
            wypisz(f"\n  {skrypt} zakończył się błędem. Dalsze kroki wstrzymano.")
            return False
    wypisz("\n  Wszystkie kroki zakończone.")
    if migawka:
        wersje.porownaj(nazwa, migawka)
    return True


# ------------------------------------------------------------------ creators

def _pytaj(pytanie, domyslna=""):
    napis = f"  {t(pytanie)}" + (f"\n    [Enter = {domyslna}]" if domyslna else "")
    try:
        odp = input(napis + ": ").strip().strip('"').strip("'")
    except EOFError:
        return ""
    return odp or domyslna


def _tak_nie(pytanie):
    try:
        return input(tl(f"  {pytanie} [t/N]: ", f"  {t(pytanie)} [y/N]: ")).strip().lower() in (
            "t", "tak", "y", "yes")
    except EOFError:
        return False


def czysta(s):
    return s.rstrip("\\/") if len(s) > 3 else s


def zestawy_z_folderem(sciezka):
    """Names of sets that already use this folder (or a part of it) as a source."""
    wynik = []
    for nazwa in config.lista_zestawow():
        try:
            cfg = config.wczytaj(nazwa)
        except (OSError, ValueError):
            continue
        for z in cfg["zrodla"]:
            if config.wewnatrz(sciezka, z["sciezka"]) or config.wewnatrz(z["sciezka"], sciezka):
                wynik.append(nazwa)
                break
    return wynik


def kreator_zestawu():
    """Interactive creation of a new set. Returns the name or None."""
    wypisz("\n  NOWY ZESTAW ZDJĘĆ")
    wypisz("  Każdy zestaw ma własną bazę i ustawienia. Pustą nazwą anulujesz.\n")
    nazwa = _pytaj("Nazwa zestawu (na przykład Nepal)")
    if not nazwa:
        return None
    root = czysta(_pytaj("Folder główny ze zdjęciami (zostanie przeskanowany razem z podfolderami)"))
    if not root:
        return None
    zajete = zestawy_z_folderem(root)
    if zajete:
        wypisz(f"\n  UWAGA: ten folder jest już źródłem zestawu: {', '.join(zajete)}.")
        wypisz("  Nowy zestaw przeliczy go od zera (hashe trwają godziny) i będzie niezależny od tamtego.")
        if not _tak_nie("Utworzyć mimo to?"):
            return None
    efekt_domyslny = domyslny_efekt(root, nazwa)
    efekt = czysta(_pytaj("Folder wynikowy (tu powstaną kopie po eksporcie)", efekt_domyslny))
    tmp = czysta(_pytaj("Folder tmp do oglądania spornych zdjęć", config.domyslny_tmp(efekt)))
    try:
        utworz_zestaw(nazwa, root, efekt, tmp)
    except ValueError as e:
        wypisz(f"\n  Nie utworzono zestawu: {e}")
        return None
    wypisz(f"\n  Utworzono zestaw '{nazwa}' w {config.katalog_zestawu(nazwa)}")
    wypisz("  Kolejne kroki: " + ", ".join(OPISY_KROKOW[k] for k in KROKI_POTOKU) + ".")
    if _tak_nie("Uruchomić je teraz po kolei?"):
        uruchom_potok(nazwa)
    return nazwa


def kreator_dodania_zrodla(nazwa):
    """Adds a source folder and proposes an update. Returns the number or None."""
    wypisz("\n  DODAWANIE FOLDERU ZE ZDJĘCIAMI")
    sciezka = czysta(_pytaj("Ścieżka folderu (Enter = anuluj)"))
    if not sciezka or sciezka == "0":
        return None
    zajete = [n for n in zestawy_z_folderem(sciezka) if n != nazwa]
    if zajete:
        wypisz(f"\n  UWAGA: ten folder jest już źródłem zestawu: {', '.join(zajete)}.")
        if not _tak_nie("Dodać mimo to?"):
            return None
    etykieta = _pytaj("Etykieta folderu (używana w nazwach i raportach)", etykieta_folderu(sciezka))
    try:
        numer = dodaj_zrodlo(nazwa, sciezka, etykieta)
    except ValueError as e:
        wypisz(f"\n  Nie dodano folderu: {e}")
        return None
    wypisz(f"\n  Dodano folder {numer} ({etykieta}).")
    wypisz("  Teraz trzeba przeskanować go i uzupełnić bazę (skan, hashe, EXIF, grupowanie, raporty).")
    wypisz("  Zdjęcia identyczne z istniejącymi dołączą do ich numerów, a oryginałem zostanie plik")
    wypisz("  z folderu głównego. Numery dotychczasowych zdjęć się nie zmienią.")
    if _tak_nie("Uruchomić aktualizację teraz?"):
        uruchom_potok(nazwa, zrodlo=numer)
    return numer


# ------------------------------------------------------------------- CLI

def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        description=t("Zestawy i potok aktualizacji Dup_search"))
    parser.add_argument("--zestaw", help=t("nazwa zestawu"))
    parser.add_argument("--potok", action="store_true",
                        help=t("uruchom pełny potok: skan, hashe, EXIF, grupowanie, raporty"))
    parser.add_argument("--zrodlo", type=int, default=None,
                        help=t("numer folderu źródłowego (tylko dla skanu w potoku)"))
    a = parser.parse_args(argv)
    nazwa = a.zestaw
    if not nazwa:
        wypisz("Brak nazwy zestawu. Użyj --zestaw <nazwa>.")
        return 2
    if not os.path.exists(config.sciezka_configu(nazwa)):
        wypisz(f"Zestaw '{nazwa}' nie istnieje.")
        return 2
    if a.potok:
        return 0 if uruchom_potok(nazwa, zrodlo=a.zrodlo) else 1
    wypisz("Nic nie wybrano. Dostępna opcja: --potok.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
