import argparse
import csv
import os
import sys
from collections import Counter, defaultdict

import baza
import config
import grupowanie as g
import nazwy
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass


def blad(tekst):
    wypisz("\n  BŁĄD:", tekst)
    sys.exit(1)


def etykieta_poziomu(rola, poziom):
    if rola == "org":
        return ""
    return "U" if rola == "unikat" else f"P{poziom}"


def zaplanuj(cfg, c):
    """Plan of names and target locations for all files with assignments.
    Returns (entries, shortened, collisions). Used by reports and export."""
    efekt = cfg["efekt"]
    wiersze = c.execute("""
        SELECT p.id, p.zrodlo_id, p.sciezka_wzgl, p.folder_wzgl, p.nazwa,
               p.rozszerzenie, p.rozmiar, p.hash,
               a.zdjecie_id, a.poziom, a.dowod, a.przez_plik_id,
               z.oryginal_plik_id, s.etykieta, e.data, p.data_mod
        FROM pliki p
        JOIN przypisania a ON a.plik_id = p.id
        JOIN zdjecia z ON z.id = a.zdjecie_id
        JOIN zrodla s ON s.id = p.zrodlo_id
        LEFT JOIN exif e ON e.plik_id = p.id
        ORDER BY a.zdjecie_id, p.id""").fetchall()
    if not wiersze:
        blad("Brak przypisań. Uruchom najpierw grupowanie.py.")
    n_plikow = c.execute("SELECT COUNT(*) FROM pliki").fetchone()[0]
    if n_plikow != len(wiersze):
        blad(f"Baza ma {n_plikow} plików, a przypisań jest {len(wiersze)}. "
             "Uruchom ponownie grupowanie.py.")

    # --- roles: original, duplicate or unique
    duplikaty = config.poziomy_duplikatow(cfg)
    glowne = {z["id"] for z in cfg["zrodla"] if z.get("glowny")}
    role = {}
    wersje = defaultdict(list)
    for r in wiersze:
        if r["id"] == r["oryginal_plik_id"]:
            role[r["id"]] = ("org", None)
            continue
        poz = min(max(r["poziom"] or 1, 1), 5)
        if poz not in duplikaty:
            wersje[(r["zdjecie_id"], r["hash"] or f"id{r['id']}")].append(r)
        else:
            role[r["id"]] = ("dup", poz)
    for lista in wersje.values():
        # one content = one unique, its exact copies stay in p1
        wzor = min(lista, key=lambda r: (0 if r["zrodlo_id"] in glowne else 1, r["zrodlo_id"],
                                         len(r["nazwa"]), r["data_mod"] or "", r["nazwa"],
                                         r["sciezka_wzgl"]))
        for r in lista:
            role[r["id"]] = ("unikat", None) if r is wzor else ("dup", 1)

    # map: original id -> its row (needed for duplicate prefix)
    oryginaly = {r["id"]: r for r in wiersze if r["id"] == r["oryginal_plik_id"]}

    # --- name plan
    uzyte, wpisy = set(), []
    skroconych = kolizji = 0
    for r in sorted(wiersze, key=lambda r: (r["zdjecie_id"],
                                            0 if r["id"] == r["oryginal_plik_id"] else 1,
                                            r["id"])):
        rola, poziom = role[r["id"]]
        if rola == "org":
            podfolder = "oryginaly"
            prefiks = f"{r['zdjecie_id']:06d}_org"
        elif rola == "unikat":
            podfolder = "unikaty"
            prefiks = f"{r['zdjecie_id']:06d}_unikat"
        else:
            podfolder = os.path.join("duplikaty", nazwy.PODFOLDERY_POZIOMOW[poziom])
            if cfg.get("eksport_duplikaty_prefiks") == "nazwa_oryginalu":
                orig = oryginaly.get(r["oryginal_plik_id"])
                stem = nazwy.czysc(os.path.splitext(orig["nazwa"])[0]) if orig else f"{r['zdjecie_id']:06d}"
                prefiks = f"{stem}_dup{poziom}"
            else:
                prefiks = f"{r['zdjecie_id']:06d}_dup{poziom}"
        styl = cfg.get("eksport_styl_nazw", "id")
        if styl == "oryginal":
            nowa, skrocona = nazwy.zloz_nazwe_oryginal(
                r["nazwa"], nazwy.limit_nazwy(efekt, podfolder))
        else:
            folder = nazwy.nazwa_folderu(r["folder_wzgl"], r["etykieta"])
            nowa, skrocona = nazwy.zloz_nazwe(
                prefiks, folder, r["nazwa"], nazwy.limit_nazwy(efekt, podfolder))
        nowa, kolizja = nazwy.unikalna(podfolder, nowa, uzyte)
        skroconych += skrocona
        kolizji += kolizja
        wpisy.append({
            "r": r, "rola": rola, "poziom": poziom, "podfolder": podfolder,
            "nowa": nowa, "skrocona": skrocona,
            "org_path": config.sciezka_pliku(cfg, r["zrodlo_id"], r["sciezka_wzgl"]),
            "new_path": os.path.join(efekt, podfolder, nowa),
        })
    return wpisy, skroconych, kolizji


def main():
    parser = argparse.ArgumentParser(description=t("Raporty z nowymi numerami i nazwami"))
    parser.add_argument("--zestaw")
    a = parser.parse_args()
    nazwa = g.wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    efekt = cfg["efekt"]
    if not efekt:
        blad("W ustawieniach nie ma folderu 'efekt'.")

    c = baza.polacz(config.sciezka_bazy(nazwa))
    wpisy, skroconych, kolizji = zaplanuj(cfg, c)

    raporty = config.katalog_raportow(nazwa)
    os.makedirs(raporty, exist_ok=True)

    # --- catalog of all files
    sciezka_katalogu = os.path.join(raporty, "katalog.csv")
    with open(sciezka_katalogu, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["zdjecie_id", "rola", "poziom", "rodzaj", "dowod", "plik_id",
                    "przez_plik_id", "zrodlo_id", "rozszerzenie", "rozmiar", "hash",
                    "nazwa_pliku", "org_path", "podfolder", "new_name", "new_path",
                    "skrocona"])
        for w in wpisy:
            r = w["r"]
            rodzaj = ("oryginal" if w["rola"] == "org"
                      else "wersja jako unikat" if w["rola"] == "unikat"
                      else "dokladna kopia" if w["poziom"] == 1 else "inna wersja")
            z.writerow([f"{r['zdjecie_id']:06d}", w["rola"],
                        etykieta_poziomu(w["rola"], w["poziom"]), rodzaj,
                        r["dowod"], r["id"], r["przez_plik_id"] or "", r["zrodlo_id"],
                        r["rozszerzenie"], r["rozmiar"], r["hash"] or "", r["nazwa"],
                        w["org_path"], w["podfolder"], w["nowa"], w["new_path"],
                        "tak" if w["skrocona"] else ""])

    # --- list of photos with several different contents
    zdjecia = defaultdict(lambda: defaultdict(list))
    for w in wpisy:
        r = w["r"]
        zdjecia[r["zdjecie_id"]][r["hash"] or f"id{r['id']}"].append(w)
    sciezka_listy = os.path.join(raporty, "lista_do_sprawdzenia.csv")
    zdjec_z_wersjami = wierszy_listy = 0
    with open(sciezka_listy, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["numer", "rola", "poziom", "dowod", "rozszerzenie", "rozmiar",
                    "ile_identycznych_plikow", "nazwa_pliku", "org_path",
                    "new_name", "new_path"])
        for zid in sorted(zdjecia):
            jednostki = zdjecia[zid]
            if len(jednostki) < 2:
                continue
            zdjec_z_wersjami += 1
            kolejnosc = sorted(
                jednostki.values(),
                key=lambda lista: (0 if any(w["rola"] == "org" for w in lista) else 1,
                                   min((w["poziom"] or 0) for w in lista),
                                   lista[0]["r"]["rozszerzenie"] or ""))
            for lista in kolejnosc:
                lista.sort(key=lambda w: (0 if w["rola"] == "org" else 1, w["r"]["id"]))
                w = lista[0]
                r = w["r"]
                z.writerow([f"{zid:06d}", w["rola"],
                            etykieta_poziomu(w["rola"], w["poziom"]), r["dowod"],
                            r["rozszerzenie"], r["rozmiar"], len(lista), r["nazwa"],
                            w["org_path"], w["nowa"], w["new_path"]])
                wierszy_listy += 1

    # --- photos without EXIF date (only if any)
    bez_daty = [w for w in wpisy if w["rola"] == "org" and not w["r"]["data"]]
    sciezka_bez = os.path.join(raporty, "bez_daty.csv")
    if bez_daty:
        with open(sciezka_bez, "w", newline="", encoding="utf-8-sig") as f:
            z = csv.writer(f, delimiter=";")
            z.writerow(["numer", "nazwa_pliku", "org_path", "new_path"])
            for w in bez_daty:
                z.writerow([f"{w['r']['zdjecie_id']:06d}", w["r"]["nazwa"],
                            w["org_path"], w["new_path"]])
    elif os.path.exists(sciezka_bez):
        os.remove(sciezka_bez)

    licznik = Counter()
    for w in wpisy:
        licznik[w["rola"] if w["rola"] != "dup" else f"P{w['poziom']}"] += 1
    najdluzsza = max(len(w["new_path"]) for w in wpisy)

    wypisz("=" * 74)
    wypisz(f" RAPORTY, zestaw: {nazwa}")
    wypisz("=" * 74)
    wypisz(f"  Folder wynikowy w planie:    {efekt}")
    wypisz(f"  Plików w katalogu:           {len(wpisy)}")
    wypisz(f"  Zdjęć (numerów ID):          {len({w['r']['zdjecie_id'] for w in wpisy})}")
    for klucz in ("org", "unikat", "P1", "P2", "P3", "P4", "P5"):
        if licznik[klucz]:
            wypisz(f"    {klucz:4} {licznik[klucz]}")
    wypisz(f"  Zdjęć z kilkoma zawartościami: {zdjec_z_wersjami} "
          f"({wierszy_listy} wierszy w liście do sprawdzenia)")
    wypisz(f"  Nazw skróconych (za długie): {skroconych}")
    wypisz(f"  Zbiegów nazw (dopisano _2):  {kolizji}")
    wypisz(f"  Najdłuższa ścieżka docelowa: {najdluzsza} znaków")
    wypisz(f"  Zdjęć bez daty EXIF:         {len(bez_daty)}")
    wypisz(f"  Raporty w:                   {raporty}")


if __name__ == "__main__":
    main()