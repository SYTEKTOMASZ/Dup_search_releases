import argparse
import csv
import fnmatch
import os
import sys
from collections import Counter
from datetime import datetime

import baza
import config
import grupowanie as g
import wersje
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass


def czas_iso(timestamp):
    return datetime.fromtimestamp(timestamp).isoformat(timespec="seconds")


def roznica_sekund(a, b):
    try:
        return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds())
    except (TypeError, ValueError):
        return 10 ** 9


def ignorowany(nazwa, wzorce):
    n = nazwa.lower()
    for w in wzorce:
        if fnmatch.fnmatchcase(n, w.lower()):
            return w
    return None


def przejdz(korzen, bledy):
    """Returns (folder_wzgl, nazwa, stat) for every file. Does not follow symlinks."""
    stos = [""]
    while stos:
        rel = stos.pop()
        katalog = os.path.join(korzen, rel) if rel else korzen
        try:
            with os.scandir(katalog) as it:
                wpisy = list(it)
        except OSError as e:
            bledy.append((katalog, str(e)))
            continue
        for w in wpisy:
            try:
                if w.is_dir(follow_symlinks=False):
                    stos.append(os.path.join(rel, w.name) if rel else w.name)
                elif w.is_file(follow_symlinks=False):
                    yield rel, w.name, w.stat()
            except OSError as e:
                bledy.append((os.path.join(katalog, w.name), str(e)))


def skanuj_zrodlo(c, cfg, z, ostroznie, zmiany, ignorowane):
    wzorce = cfg["ignoruj_wzorce"]
    zdjecia = {e.lower() for e in cfg["rozszerzenia_zdjec"]}
    istniejace = {r["sciezka_wzgl"]: r for r in c.execute(
        "SELECT id, sciezka_wzgl, rozmiar, data_mod FROM pliki WHERE zrodlo_id = ?", (z["id"],))}
    istniejace_inne = {r["sciezka_wzgl"]: r for r in c.execute(
        "SELECT id, sciezka_wzgl, rozmiar, data_mod FROM inne WHERE zrodlo_id = ?", (z["id"],))}

    bledy, widziane, widziane_inne = [], set(), set()
    nowe, nowe_inne = [], []
    licznik = Counter()
    nowe_wg_rozszerzenia = Counter()

    for folder, nazwa, st in przejdz(z["sciezka"], bledy):
        rel = os.path.join(folder, nazwa) if folder else nazwa
        wzorzec = ignorowany(nazwa, wzorce)
        if wzorzec:
            ignorowane.append((z["id"], rel, st.st_size, wzorzec))
            licznik["ignorowane"] += 1
            continue
        ext = os.path.splitext(nazwa)[1].lower()
        mod = czas_iso(st.st_mtime)
        utw = czas_iso(getattr(st, "st_birthtime", st.st_ctime))
        if ext in zdjecia:
            widziane.add(rel)
            r = istniejace.get(rel)
            if r is None:
                nowe.append((z["id"], rel, folder, nazwa, ext, st.st_size, mod, utw))
                nowe_wg_rozszerzenia[ext] += 1
                zmiany.append(("nowy", z["id"], rel, st.st_size))
            elif r["rozmiar"] != st.st_size:
                c.execute("UPDATE pliki SET rozmiar=?, data_mod=?, data_utw=?, hash=NULL "
                          "WHERE id=?", (st.st_size, mod, utw, r["id"]))
                c.execute("DELETE FROM exif WHERE plik_id = ?", (r["id"],))
                licznik["zmienione"] += 1
                zmiany.append(("zmieniony rozmiar", z["id"], rel, st.st_size))
            elif roznica_sekund(r["data_mod"], mod) > 2:
                if ostroznie:
                    c.execute("UPDATE pliki SET data_mod=?, hash=NULL WHERE id=?", (mod, r["id"]))
                    c.execute("DELETE FROM exif WHERE plik_id = ?", (r["id"],))
                else:
                    c.execute("UPDATE pliki SET data_mod=? WHERE id=?", (mod, r["id"]))
                licznik["tylko_data"] += 1
                zmiany.append(("zmieniona data", z["id"], rel, st.st_size))
        else:
            widziane_inne.add(rel)
            r = istniejace_inne.get(rel)
            if r is None:
                nowe_inne.append((z["id"], rel, folder, nazwa, ext, st.st_size, mod))
                zmiany.append(("nowy (inne)", z["id"], rel, st.st_size))
            elif r["rozmiar"] != st.st_size or roznica_sekund(r["data_mod"], mod) > 2:
                c.execute("UPDATE inne SET rozmiar=?, data_mod=? WHERE id=?",
                          (st.st_size, mod, r["id"]))
                licznik["zmienione_inne"] += 1
                zmiany.append(("zmieniony (inne)", z["id"], rel, st.st_size))

    c.executemany(
        "INSERT INTO pliki (zrodlo_id, sciezka_wzgl, folder_wzgl, nazwa, rozszerzenie, "
        "rozmiar, data_mod, data_utw) VALUES (?,?,?,?,?,?,?,?)", nowe)
    c.executemany(
        "INSERT INTO inne (zrodlo_id, sciezka_wzgl, folder_wzgl, nazwa, rozszerzenie, "
        "rozmiar, data_mod) VALUES (?,?,?,?,?,?,?)", nowe_inne)
    c.commit()

    brak = [r for rel, r in istniejace.items() if rel not in widziane]
    brak_inne = [r for rel, r in istniejace_inne.items() if rel not in widziane_inne]
    for r in brak + brak_inne:
        zmiany.append(("brak na dysku", z["id"], r["sciezka_wzgl"], r["rozmiar"]))
    licznik["nowe"], licznik["nowe_inne"] = len(nowe), len(nowe_inne)
    licznik["brak"], licznik["brak_inne"] = len(brak), len(brak_inne)
    licznik["bledy"] = len(bledy)
    return licznik, nowe_wg_rozszerzenia, bledy


def main():
    parser = argparse.ArgumentParser(description=t("Skanowanie folderów źródłowych"))
    parser.add_argument("--zestaw")
    parser.add_argument("--zrodlo", type=int, help=t("tylko folder o tym numerze"))
    parser.add_argument("--bez-migawki", action="store_true",
                        help=t("nie zapisuj kopii bazy przed skanem"))
    parser.add_argument("--ostroznie", action="store_true",
                        help=t("plik ze zmienioną datą (ten sam rozmiar) liczy hash od nowa"))
    a = parser.parse_args()
    if getattr(baza, "WERSJA_SCHEMATU", 1) < 2:
        g.blad("Plik baza.py ma starą wersję (bez tabeli 'inne'). Podmień baza.py na najnowszy\n  i uruchom ponownie. Stare wersje plików pokaże menu, opcja 10.")
    nazwa = g.wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    problemy = [t for p, t in config.sprawdz(cfg) if p == "BŁĄD"]
    if problemy:
        g.blad("Ustawienia zestawu są błędne:\n    " + "\n    ".join(problemy))
    if not a.bez_migawki:
        migawka = wersje.zrob_migawke(nazwa, "przed_skanem", cfg.get("wersje_bazy_max", 30))
        if migawka:
            wypisz(f"  Zapisano poprzednią wersję bazy: {os.path.basename(migawka)}")
    c = baza.polacz(config.sciezka_bazy(nazwa))

    zrodla = [z for z in cfg["zrodla"]
              if z.get("wlaczony", True) and (a.zrodlo is None or z["id"] == a.zrodlo)]
    if not zrodla:
        g.blad("Brak folderów źródłowych do przeskanowania.")

    wypisz("=" * 74)
    wypisz(f" SKAN, zestaw: {nazwa}")
    wypisz("=" * 74)
    zmiany, ignorowane, wszystko = [], [], Counter()
    for z in zrodla:
        wypisz(f"\n  Folder {z['id']} ({z['etykieta']}): {z['sciezka']}")
        if not os.path.isdir(z["sciezka"]):
            wypisz("    NIEDOSTĘPNY, pominięto (pliki z bazy nie są oznaczane jako brakujące).")
            wszystko["niedostepne"] += 1
            continue
        licznik, wg_ext, bledy = skanuj_zrodlo(c, cfg, z, a.ostroznie, zmiany, ignorowane)
        wypisz(f"    nowe zdjęcia: {licznik['nowe']}, zmienione (rozmiar): {licznik['zmienione']}, "
              f"zmieniona tylko data: {licznik['tylko_data']}, brakujące: {licznik['brak']}")
        wypisz(f"    pliki spoza listy zdjęć: nowe {licznik['nowe_inne']}, "
              f"brakujące {licznik['brak_inne']}; ignorowane: {licznik['ignorowane']}")
        if wg_ext:
            wypisz("    nowe wg rozszerzeń:", ", ".join(f"{e} {n}" for e, n in wg_ext.most_common()))
        for sciezka, blad in bledy[:5]:
            wypisz(f"    BŁĄD odczytu: {sciezka}: {blad}")
        wszystko.update(licznik)

    raporty = config.katalog_raportow(nazwa)
    os.makedirs(raporty, exist_ok=True)
    with open(os.path.join(raporty, "skan_zmiany.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["rodzaj", "zrodlo_id", "sciezka_wzgl", "rozmiar"])
        w.writerows(zmiany)
    with open(os.path.join(raporty, "ignorowane.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["zrodlo_id", "sciezka_wzgl", "rozmiar", "wzorzec"])
        w.writerows(ignorowane)

    wypisz("\n" + "=" * 74)
    wypisz(" SKAN ZAKOŃCZONY")
    wypisz("=" * 74)
    wypisz(f"  Nowe zdjęcia: {wszystko['nowe']}, zmienione: {wszystko['zmienione']}, "
          f"brakujące na dysku: {wszystko['brak']}")
    wypisz(f"  Pliki spoza listy zdjęć: nowe {wszystko['nowe_inne']}; ignorowane: "
          f"{wszystko['ignorowane']}")
    if wszystko["tylko_data"]:
        wypisz(f"  Plików ze zmienioną tylko datą modyfikacji: {wszystko['tylko_data']} "
              "(hashe zostają; użyj --ostroznie, aby policzyć je od nowa).")
    if wszystko["brak"]:
        wypisz("  Brakujące pliki zostają w bazie. Lista: raporty\\skan_zmiany.csv")
    if wszystko["nowe"] or wszystko["zmienione"]:
        wypisz("  Następne kroki: hashe, EXIF, grupowanie, raporty.")
    else:
        wypisz("  Baza zdjęć jest aktualna.")
    wypisz(f"  Raporty: {raporty}")


if __name__ == "__main__":
    main()
