import argparse
import csv
import os
import shutil
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime

import baza
import config
import grupowanie as g
import nazwy
import raporty
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

METODY = ("kopiowanie", "przenoszenie", "dowiazania")
TMP_PRZENOSZENIA = "_przenoszenie_tmp"


# ------------------------------------------------------------- helpers

def dl(sciezka):
    """Prefix \\\\?\\ for very long paths on Windows."""
    if os.name == "nt" and len(sciezka) > 240 and not sciezka.startswith("\\\\?\\"):
        return "\\\\?\\" + os.path.abspath(sciezka)
    return sciezka


def rozmiar_pliku(sciezka):
    try:
        return os.path.getsize(dl(sciezka))
    except OSError:
        return None


def istnieje(sciezka):
    return os.path.exists(dl(sciezka))


def gb(b):
    return f"{(b or 0) / 1e9:.1f} GB"


def czas_txt(sekundy):
    sekundy = int(sekundy)
    if sekundy < 90:
        return f"{sekundy} s"
    if sekundy < 5400:
        return f"{sekundy // 60} min"
    return f"{sekundy // 3600} h {(sekundy % 3600) // 60} min"


def norm(sciezka):
    return os.path.normcase(os.path.abspath(sciezka))


def istniejacy_rodzic(sciezka):
    p = os.path.abspath(sciezka)
    while p and not os.path.exists(p):
        nowy = os.path.dirname(p)
        if nowy == p:
            break
        p = nowy
    return p


# ------------------------------------------------------ accompanying files

def rozszerzenia_towarzyszace(cfg):
    return {e.lower() for e in (cfg.get("rozszerzenia_towarzyszace") or [])}


def znajdz_towarzyszace(cfg, c, r):
    """Files from the 'inne' table with the same base name as the photo (accompanying XMP sidecars)."""
    towarz = rozszerzenia_towarzyszace(cfg)
    if not towarz:
        return []
    stem = os.path.splitext(r["nazwa"])[0].lower()
    wynik = []
    for row in c.execute(
            "SELECT sciezka_wzgl, nazwa, zrodlo_id FROM inne "
            "WHERE zrodlo_id = ? AND folder_wzgl = ?", (r["zrodlo_id"], r["folder_wzgl"])):
        if os.path.splitext(row["nazwa"])[0].lower() != stem:
            continue
        if os.path.splitext(row["nazwa"])[1].lower() not in towarz:
            continue
        wynik.append(config.sciezka_pliku(cfg, row["zrodlo_id"], row["sciezka_wzgl"]))
    return wynik


def utworz_towarzyszace(w, metoda, remove_zrodlo=False):
    """Copies accompanying files next to the target photo file."""
    for src in w.get("towarzyszace", []):
        if not istnieje(src):
            continue
        ext = os.path.splitext(src)[1]
        if w.get("zmiana_nazwy_towarzyszacych", True):
            cel = os.path.splitext(w["new_path"])[0] + ext
        else:
            cel = os.path.join(os.path.dirname(w["new_path"]), os.path.basename(src))
        roz_src = rozmiar_pliku(src)
        if not (istnieje(cel) and rozmiar_pliku(cel) == roz_src):
            os.makedirs(dl(os.path.dirname(cel)), exist_ok=True)
            czesciowy = cel + ".part"
            try:
                shutil.copy2(dl(src), dl(czesciowy))
                if rozmiar_pliku(czesciowy) != roz_src:
                    os.remove(dl(czesciowy))
                    raise OSError("rozmiar po kopiowaniu się nie zgadza")
                os.replace(dl(czesciowy), dl(cel))
            except OSError:
                try:
                    if istnieje(czesciowy):
                        os.remove(dl(czesciowy))
                except OSError:
                    pass
                continue
        if remove_zrodlo and metoda == "przenoszenie":
            try:
                os.remove(dl(src))
            except OSError:
                pass


# ------------------------------------------------------ files outside the photo database

def zaplanuj_inne(cfg, c):
    """Entries for the 'inne' table (videos, auxiliary files) in the efekt\\inne folder.
    Name is <folder>_<name>, without a number. The identifier in the eksport table is
    negative (-id), so it does not collide with photo files."""
    efekt, uzyte, wpisy = cfg["efekt"], set(), []
    etykiety = {r["id"]: r["etykieta"] for r in c.execute("SELECT id, etykieta FROM zrodla")}
    limit = nazwy.limit_nazwy(efekt, "inne")
    # set of (source, folder, base name) of photos, to which sidecars may belong
    fotostemy = {(r["zrodlo_id"], r["folder_wzgl"],
                 os.path.splitext(r["nazwa"])[0].lower())
                 for r in c.execute("SELECT zrodlo_id, folder_wzgl, nazwa FROM pliki")}
    towarz = rozszerzenia_towarzyszace(cfg)
    for r in c.execute("SELECT * FROM inne ORDER BY id"):
        # accompanying files (e.g. XMP) belonging to a photo are skipped here,
        # because they travel together with the photo, not to the 'inne' folder
        if (os.path.splitext(r["nazwa"])[1].lower() in towarz
                and (r["zrodlo_id"], r["folder_wzgl"],
                     os.path.splitext(r["nazwa"])[0].lower()) in fotostemy):
            continue
        folder = nazwy.nazwa_folderu(r["folder_wzgl"], etykiety.get(r["zrodlo_id"], ""))
        nowa, skrocona = nazwy.zloz_nazwe_inne(folder, r["nazwa"], limit)
        nowa, _ = nazwy.unikalna("inne", nowa, uzyte)
        wpisy.append({
            "r": {"id": -r["id"], "zrodlo_id": r["zrodlo_id"], "rozmiar": r["rozmiar"],
                  "zdjecie_id": None, "nazwa": r["nazwa"], "sciezka_wzgl": r["sciezka_wzgl"]},
            "rola": "inne", "poziom": None, "podfolder": "inne", "nowa": nowa,
            "skrocona": skrocona,
            "org_path": config.sciezka_pliku(cfg, r["zrodlo_id"], r["sciezka_wzgl"]),
            "new_path": os.path.join(efekt, "inne", nowa)})
    return wpisy


# ------------------------------------------------------ file classification

def wczytaj_stary_eksport(c):
    return {r["plik_id"]: r for r in c.execute("SELECT * FROM eksport")}


def klasyfikuj(wpisy, stary):
    """Splits plan entries into action groups. Changes nothing on disk."""
    plan_ids = {w["r"]["id"] for w in wpisy}
    # old paths that will be freed after moving files within efekt
    zwalniane = set()
    for w in wpisy:
        rec = stary.get(w["r"]["id"])
        if rec and norm(rec["sciezka_docelowa"]) != norm(w["new_path"]):
            zwalniane.add(norm(rec["sciezka_docelowa"]))

    wynik = {"bez_zmian": [], "nowe": [], "odtworzyc": [], "przenies": [],
             "przejac": [], "konflikty": [], "brak_zrodla": [], "zmienione": []}
    for w in wpisy:
        r = w["r"]
        rec = stary.get(r["id"])
        nowa, rozmiar = w["new_path"], r["rozmiar"]
        istn = istnieje(nowa) and norm(nowa) not in zwalniane
        if istn:
            if rec and norm(rec["sciezka_docelowa"]) == norm(nowa):
                if rozmiar_pliku(nowa) == rozmiar:
                    wynik["bez_zmian"].append(w)
                    continue
                w["powod"] = "plik w efekcie ma zły rozmiar"
                wynik["odtworzyc"].append(w)
                continue
            if rozmiar_pliku(nowa) == rozmiar:
                wynik["przejac"].append(w)
            else:
                w["powod"] = "w miejscu docelowym leży inny plik"
                wynik["konflikty"].append(w)
            continue
        # destination free (or will be freed)
        if (rec and norm(rec["sciezka_docelowa"]) != norm(nowa)
                and istnieje(rec["sciezka_docelowa"])
                and rozmiar_pliku(rec["sciezka_docelowa"]) == rozmiar):
            w["stara_sciezka"] = rec["sciezka_docelowa"]
            wynik["przenies"].append(w)
            continue
        rozm_zrodla = rozmiar_pliku(w["org_path"])
        if rozm_zrodla is None:
            w["powod"] = "brak pliku źródłowego (dysk niedostępny?)"
            wynik["brak_zrodla"].append(w)
        elif rozm_zrodla != rozmiar:
            w["powod"] = "plik źródłowy zmienił rozmiar od czasu skanowania"
            wynik["zmienione"].append(w)
        else:
            wynik["odtworzyc" if rec else "nowe"].append(w)
    osierocone = [rec for pid, rec in stary.items() if pid not in plan_ids]
    return wynik, osierocone


# --------------------------------------------------------------- execution

def zapisz_rekordy(c, wpisy, teraz):
    c.executemany(
        "INSERT OR REPLACE INTO eksport (plik_id, sciezka_docelowa, zdjecie_id, "
        "rola, poziom, data) VALUES (?,?,?,?,?,?)",
        [(w["r"]["id"], w["new_path"], w["r"]["zdjecie_id"], w["rola"],
          w["poziom"], teraz) for w in wpisy])
    c.commit()


def utworz_plik(w, metoda):
    """Creates the target file using the chosen method. Raises an exception on error."""
    zrodlo, cel = w["org_path"], w["new_path"]
    os.makedirs(dl(os.path.dirname(cel)), exist_ok=True)
    if metoda == "dowiazania":
        if istnieje(cel):
            os.remove(dl(cel))
        os.link(dl(zrodlo), dl(cel))
        return
    czesciowy = cel + ".part"
    shutil.copy2(dl(zrodlo), dl(czesciowy))
    if rozmiar_pliku(czesciowy) != w["r"]["rozmiar"]:
        os.remove(dl(czesciowy))
        raise OSError("rozmiar po kopiowaniu się nie zgadza")
    os.replace(dl(czesciowy), dl(cel))
    if metoda == "przenoszenie":
        os.remove(dl(zrodlo))
    utworz_towarzyszace(w, metoda, remove_zrodlo=True)


def przenies_w_efekcie(lista, efekt):
    """Moves files within efekt in two phases, so that name swaps
    (A->B and B->A) do not overwrite any file."""
    tmp_katalog = os.path.join(efekt, TMP_PRZENOSZENIA)
    os.makedirs(dl(tmp_katalog), exist_ok=True)
    tymczasowe = []
    for i, w in enumerate(lista):
        t = os.path.join(tmp_katalog, f"{i:07d}")
        os.replace(dl(w["stara_sciezka"]), dl(t))
        tymczasowe.append((w, t))
    for w, t in tymczasowe:
        os.makedirs(dl(os.path.dirname(w["new_path"])), exist_ok=True)
        os.replace(dl(t), dl(w["new_path"]))
    try:
        os.rmdir(dl(tmp_katalog))
    except OSError:
        pass


def posprzataj_czesciowe(wpisy):
    for w in wpisy:
        czesciowy = w["new_path"] + ".part"
        if istnieje(czesciowy):
            try:
                os.remove(dl(czesciowy))
            except OSError:
                pass


# ------------------------------------------------------------------- plan

def pokaz_plan(wynik, osierocone, metoda, efekt):
    wypisz("\n" + "=" * 74)
    wypisz(f" PLAN EKSPORTU, metoda: {metoda}")
    wypisz("=" * 74)
    wypisz(f"  Folder wynikowy: {efekt}")
    opisy = [("bez_zmian", "bez zmian (są już w efekcie)"),
             ("nowe", "do utworzenia"),
             ("odtworzyc", "do odtworzenia (brak lub zły rozmiar)"),
             ("przenies", "do przeniesienia w efekcie (zmiana nazwy lub folderu)"),
             ("przejac", "istniejące w efekcie, do wpisania w stan eksportu"),
             ("konflikty", "KONFLIKTY (miejsce zajęte przez inny plik), pominięte"),
             ("brak_zrodla", "BRAK PLIKU ŹRÓDŁOWEGO, pominięte"),
             ("zmienione", "ZMIENIONY PLIK ŹRÓDŁOWY, pominięte")]
    for klucz, opis in opisy:
        lista = wynik[klucz]
        if lista:
            wypisz(f"  {len(lista):7} plików  {gb(sum(w['r']['rozmiar'] or 0 for w in lista)):>10}  {opis}")
    if osierocone:
        wypisz(f"  {len(osierocone):7} plików w efekcie nie ma już w planie "
              "(zostają bez zmian, nic nie jest kasowane)")
    do_zrobienia = wynik["nowe"] + wynik["odtworzyc"]
    if do_zrobienia:
        wypisz("\n  Do utworzenia wg folderów:")
        licz, rozm = Counter(), Counter()
        for w in do_zrobienia:
            licz[w["podfolder"]] += 1
            rozm[w["podfolder"]] += w["r"]["rozmiar"] or 0
        for p in sorted(licz):
            wypisz(f"    {p:40} {licz[p]:6} plików {gb(rozm[p]):>10}")
    towarzyszace = sum(len(w.get("towarzyszace", [])) for w in
                       (wynik["bez_zmian"] + wynik["nowe"] + wynik["odtworzyc"] +
                        wynik["przenies"] + wynik["przejac"]))
    if towarzyszace:
        wypisz(f"\\n  Plików towarzyszących (np. XMP) do skopiowania: {towarzyszace}")
    zmiana_roli = sum(1 for w in wynik["przenies"])
    if zmiana_roli:
        wypisz(f"\n  Zmiany względem poprzedniego eksportu: {zmiana_roli} plików zmieni "
              "nazwę lub folder (na przykład po zmianie oryginału).")


def sprawdz_miejsce(wynik, metoda, efekt):
    do_zrobienia = wynik["nowe"] + wynik["odtworzyc"]
    if not do_zrobienia or metoda == "dowiazania":
        return True, ""
    if metoda == "kopiowanie":
        potrzeba = sum(w["r"]["rozmiar"] or 0 for w in do_zrobienia)
    else:
        potrzeba = max(w["r"]["rozmiar"] or 0 for w in do_zrobienia)
    wolne = shutil.disk_usage(istniejacy_rodzic(efekt)).free
    opis = f"Potrzeba {gb(potrzeba)}, wolne {gb(wolne)}."
    return wolne >= potrzeba * 1.02 + 1e9, opis


def sprawdz_dowiazania(wynik, efekt):
    do_zrobienia = wynik["nowe"] + wynik["odtworzyc"]
    if not do_zrobienia:
        return True
    dev_efekt = os.stat(istniejacy_rodzic(efekt)).st_dev
    for w in do_zrobienia[:200]:
        rodzic = istniejacy_rodzic(w["org_path"])
        if os.stat(rodzic).st_dev != dev_efekt:
            return False
    return True


# ---------------------------------------------------------------- verification

def zweryfikuj(wpisy):
    brak, zly = [], []
    for w in wpisy:
        r = rozmiar_pliku(w["new_path"])
        if r is None:
            brak.append(w)
        elif r != w["r"]["rozmiar"]:
            zly.append(w)
    return brak, zly


def zapisz_bledy(nazwa, bledy):
    if not bledy:
        return None
    sciezka = os.path.join(config.katalog_raportow(nazwa),
                           datetime.now().strftime("eksport_bledy_%Y%m%d_%H%M%S.csv"))
    with open(sciezka, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["status", "zdjecie_id", "plik_id", "org_path", "new_path", "komunikat"])
        for status, w, komunikat in bledy:
            z.writerow([status, f"{w['r']['zdjecie_id']:06d}" if w["r"]["zdjecie_id"] else "",
                        w["r"]["id"],
                        w["org_path"], w["new_path"], komunikat])
    return sciezka


# ------------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=t("Eksport zdjęć do folderu wynikowego"))
    parser.add_argument("--zestaw")
    parser.add_argument("--metoda", choices=METODY)
    parser.add_argument("--tylko-plan", action="store_true")
    parser.add_argument("--kontrola", action="store_true",
                        help=t("tylko sprawdź, czy eksport jest kompletny"))
    parser.add_argument("--tak", action="store_true", help=t("bez pytania o potwierdzenie"))
    a = parser.parse_args()

    nazwa = g.wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    metoda = a.metoda or cfg.get("metoda_eksportu", "kopiowanie")
    efekt = cfg["efekt"]
    if not efekt:
        g.blad("W ustawieniach nie ma folderu 'efekt'.")
    problemy = [t for poziom, t in config.sprawdz(cfg) if poziom == "BŁĄD"]
    if problemy:
        g.blad("Ustawienia zestawu są błędne:\n    " + "\n    ".join(problemy))

    c = baza.polacz(config.sciezka_bazy(nazwa))
    if c.execute("SELECT COUNT(*) FROM przypisania").fetchone()[0] == 0:
        g.blad("Brak przypisań. Uruchom najpierw grupowanie.py.")
    wpisy, skroconych, kolizji = raporty.zaplanuj(cfg, c)
    pomin = set(cfg.get("eksport_pomin_poziomy") or [])
    if pomin:
        wpisy = [w for w in wpisy if not (w["rola"] == "dup" and w["poziom"] in pomin)]
    # accompanying files (XMP sidecars) travel together with the photo
    zmiana_tow = bool(cfg.get("towarzyszace_zmiana_nazwy", True))
    for w in wpisy:
        w["towarzyszace"] = znajdz_towarzyszace(cfg, c, w["r"])
        w["zmiana_nazwy_towarzyszacych"] = zmiana_tow
    if cfg.get("eksport_inne", True):
        wpisy = wpisy + zaplanuj_inne(cfg, c)
    for w in wpisy:
        w.setdefault("towarzyszace", [])
        w.setdefault("zmiana_nazwy_towarzyszacych", zmiana_tow)

    if a.kontrola:
        brak, zly = zweryfikuj(wpisy)
        wypisz("=" * 74)
        wypisz(f" KONTROLA EKSPORTU, zestaw: {nazwa}")
        wypisz("=" * 74)
        if not wczytaj_stary_eksport(c):
            wypisz("  Eksport jeszcze nie został wykonany, więc brakuje wszystkich plików.")
        wypisz(f"  Plików w planie:     {len(wpisy)}")
        wypisz(f"  Brakujących:         {len(brak)}")
        wypisz(f"  Ze złym rozmiarem:   {len(zly)}")
        for w in (brak + zly)[:10]:
            wypisz("    ", w["new_path"])
        return

    stary = wczytaj_stary_eksport(c)
    wynik, osierocone = klasyfikuj(wpisy, stary)
    wypisz("=" * 74)
    wypisz(f" EKSPORT, zestaw: {nazwa}")
    wypisz("=" * 74)
    wypisz(f"  Plików w planie: {len(wpisy)}, zdjęć: "
          f"{len({w['r']['zdjecie_id'] for w in wpisy if w['r']['zdjecie_id']})}, nazw skróconych: {skroconych}, "
          f"zbiegów nazw: {kolizji}")
    maks = cfg.get("eksport_max_poziom", 5)
    wypisz(f"  Zakres: duplikaty do P{maks}"
          + (", wyższe poziomy jako unikaty" if maks < 5 else "")
          + (f"; nie kopiuję poziomów: {', '.join('P' + str(p) for p in sorted(pomin))}" if pomin else "")
          + f"; pliki spoza listy zdjęć: {'tak' if cfg.get('eksport_inne', True) else 'nie'}")
    pokaz_plan(wynik, osierocone, metoda, efekt)

    ok_miejsce, opis_miejsca = sprawdz_miejsce(wynik, metoda, efekt)
    if opis_miejsca:
        wypisz(f"\n  Miejsce na dysku: {opis_miejsca}")
    if not ok_miejsce:
        g.blad("Za mało wolnego miejsca w folderze wynikowym.")
    if metoda == "dowiazania" and not sprawdz_dowiazania(wynik, efekt):
        g.blad("Twarde dowiązania wymagają, żeby źródło i folder wynikowy były "
               "na tym samym dysku NTFS.")

    do_zrobienia = wynik["nowe"] + wynik["odtworzyc"]
    do_wykonania = len(do_zrobienia) + len(wynik["przenies"]) + len(wynik["przejac"])
    if do_wykonania == 0:
        wypisz("\n  Nic do zrobienia. Folder wynikowy jest zgodny z planem.")
        brak, zly = zweryfikuj(wpisy)
        wypisz(f"  Kontrola: brakujących {len(brak)}, ze złym rozmiarem {len(zly)}.")
        return
    if a.tylko_plan:
        wypisz("\n  Tryb tylko plan: nic nie zmieniono.")
        return

    if metoda == "przenoszenie":
        wypisz("\n  UWAGA: przenoszenie USUWA pliki z folderów źródłowych. Baza nadal "
              "opisuje je jako źródło, więc podglądy i raporty z ich ścieżek przestaną "
              "działać.")
        haslo = "PRZENIES"
    else:
        haslo = "TAK"
    if not a.tak:
        haslo = tl("TAK", "YES") if haslo == "TAK" else haslo
        odp = input(tl(f"\n  Wpisz {haslo}, aby wykonać (Enter = zakończ bez zmian): ",
                       f"\n  Type {haslo} to run (Enter = finish without changes): ")).strip()
        if odp != haslo:
            wypisz("  Anulowano. Nic nie zmieniono.")
            return

    # --- database backup before export
    kopia = os.path.join(config.katalog_zestawu(nazwa), "kopie",
                         datetime.now().strftime("zdjecia_przed_eksportem_%Y%m%d_%H%M%S.db"))
    os.makedirs(os.path.dirname(kopia), exist_ok=True)
    cel_kopii = sqlite3.connect(kopia)
    c.backup(cel_kopii)
    cel_kopii.close()
    wypisz(f"\n  Kopia bazy: {kopia}")

    teraz = datetime.now().isoformat(timespec="seconds")
    bledy = [("konflikt", w, w["powod"]) for w in wynik["konflikty"]]
    bledy += [("brak_zrodla", w, w["powod"]) for w in wynik["brak_zrodla"]]
    bledy += [("zmieniony", w, w["powod"]) for w in wynik["zmienione"]]

    partia, zrobione = [], 0
    try:
        os.makedirs(dl(efekt), exist_ok=True)
        posprzataj_czesciowe(do_zrobienia)
        if wynik["przenies"]:
            wypisz(f"  Przenoszę w obrębie efektu: {len(wynik['przenies'])} plików...")
            przenies_w_efekcie(wynik["przenies"], efekt)
            zapisz_rekordy(c, wynik["przenies"], teraz)
            for w in wynik["przenies"]:
                for src in w.get("towarzyszace", []):
                    stara = os.path.splitext(w["stara_sciezka"])[0] + os.path.splitext(src)[1]
                    if istnieje(stara):
                        try:
                            os.remove(dl(stara))
                        except OSError:
                            pass
                utworz_towarzyszace(w, metoda, remove_zrodlo=False)
        if wynik["przejac"]:
            zapisz_rekordy(c, wynik["przejac"], teraz)
            for w in wynik["przejac"]:
                utworz_towarzyszace(w, metoda, remove_zrodlo=False)

        start, bajty = time.time(), 0
        calosc = sum(w["r"]["rozmiar"] or 0 for w in do_zrobienia)
        ostatni = start
        for i, w in enumerate(do_zrobienia, 1):
            try:
                utworz_plik(w, metoda)
                partia.append(w)
                zrobione += 1
                bajty += w["r"]["rozmiar"] or 0
            except OSError as e:
                bledy.append(("blad", w, str(e)))
            if len(partia) >= 100 or i == len(do_zrobienia):
                zapisz_rekordy(c, partia, teraz)
                partia = []
            if time.time() - ostatni > 30 or i == len(do_zrobienia):
                ostatni = time.time()
                tempo = bajty / max(ostatni - start, 1)
                pozostalo = (calosc - bajty) / tempo if tempo else 0
                wypisz(f"  {i} z {len(do_zrobienia)} plików, {gb(bajty)} z {gb(calosc)}, "
                      f"{tempo / 1e6:.0f} MB/s, pozostało ok. {czas_txt(pozostalo)}")
        if partia:
            zapisz_rekordy(c, partia, teraz)
    except KeyboardInterrupt:
        wypisz("\n  Przerwano (Ctrl+C). Uruchom eksport ponownie, wznowi pracę.")
        posprzataj_czesciowe(do_zrobienia)
        if partia:
            zapisz_rekordy(c, partia, teraz)
        sys.exit(1)

    zapisz_rekordy(c, wynik["bez_zmian"], teraz)
    for w in wynik["bez_zmian"]:
        utworz_towarzyszace(w, metoda, remove_zrodlo=False)

    brak, zly = zweryfikuj(wpisy)
    wykluczone = {id(w) for _, w, _ in bledy}
    for w in brak:
        if id(w) not in wykluczone:
            bledy.append(("brak_po_eksporcie", w, "pliku nie ma w folderze wynikowym"))
    for w in zly:
        if id(w) not in wykluczone:
            bledy.append(("zly_rozmiar", w, "zły rozmiar po eksporcie"))
    sciezka_bledow = zapisz_bledy(nazwa, bledy)

    wypisz("\n" + "=" * 74)
    wypisz(" EKSPORT ZAKOŃCZONY")
    wypisz("=" * 74)
    wypisz(f"  Utworzono: {zrobione}, przeniesiono w efekcie: {len(wynik['przenies'])}, "
          f"bez zmian: {len(wynik['bez_zmian'])}")
    wypisz(f"  Kontrola: brakujących {len(brak)}, ze złym rozmiarem {len(zly)}, "
          f"problemów razem {len(bledy)}")
    if sciezka_bledow:
        wypisz(f"  Lista problemów: {sciezka_bledow}")
    if not bledy:
        wypisz("  Wszystkie pliki z planu są w folderze wynikowym.")


if __name__ == "__main__":
    main()
