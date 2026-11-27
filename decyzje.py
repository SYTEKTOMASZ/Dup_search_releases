import argparse
import csv
import os
import subprocess
import sys
from datetime import datetime

import baza
import config
import grupowanie as g
import tmp
import jezyk
from jezyk import t, tl, wypisz

jezyk.ustaw(config.wczytaj_jezyk())

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass


# ----------------------------------------------------------------- helpers

def linia(znak="-"):
    wypisz(znak * 74)


def pytaj_liczbe(pytanie, dozwolone):
    while True:
        odp = input(f"  {t(pytanie)}: ").strip()
        if odp.isdigit() and int(odp) in dozwolone:
            return int(odp)
        wypisz(f"    Wpisz jedną z liczb: {', '.join(str(x) for x in sorted(dozwolone))}")


def rozmiar_txt(b):
    b = b or 0
    return f"{b / 1e6:.1f} MB" if b >= 1e6 else f"{b / 1e3:.0f} kB"


def zapisz_decyzje(c, typ, plik_id, wartosc, zdjecie_id):
    c.execute("INSERT INTO decyzje (zdjecie_id, plik_id, typ, wartosc, data) "
              "VALUES (?,?,?,?,?)",
              (zdjecie_id, plik_id, typ, str(wartosc),
               datetime.now().isoformat(timespec="seconds")))
    c.commit()


def jednostki_zdjecia(c, zid):
    """Different contents of a photo. Original first, then by level."""
    wiersze = c.execute("""
        SELECT p.id, p.zrodlo_id, p.sciezka_wzgl, p.nazwa, p.rozszerzenie, p.rozmiar,
               p.hash, a.poziom, a.dowod, a.przez_plik_id, z.oryginal_plik_id,
               e.data, e.model, e.licznik_migawki, e.oryg_nazwa_raw
        FROM przypisania a
        JOIN pliki p ON p.id = a.plik_id
        JOIN zdjecia z ON z.id = a.zdjecie_id
        LEFT JOIN exif e ON e.plik_id = p.id
        WHERE a.zdjecie_id = ? ORDER BY p.id""", (zid,)).fetchall()
    jedn = {}
    for r in wiersze:
        klucz = r["hash"] or f"id{r['id']}"
        j = jedn.setdefault(klucz, {"key": klucz, "pliki": [], "org": False,
                                    "poziom": None, "dowod": "", "pierwszy": r})
        j["pliki"].append(r)
        if r["id"] == r["oryginal_plik_id"]:
            j["org"] = True
        elif j["poziom"] is None:
            j["poziom"], j["dowod"] = r["poziom"], r["dowod"]
    lista = sorted(jedn.values(), key=lambda j: (0 if j["org"] else 1,
                                                  j["poziom"] or 9, j["key"]))
    for nr, j in enumerate(lista, 1):
        j["nr"] = nr
        j["rep"] = next((p for p in j["pliki"] if p["id"] == p["oryginal_plik_id"]),
                        j["pliki"][0])
    return lista


def etykieta_jednostki(j):
    if j["org"]:
        return "ORYGINAŁ"
    return f"P{j['poziom']} {j['dowod']}"


def opis_jednostki(j):
    r = j["rep"]
    szczegoly = " | ".join(x for x in (
        (r["rozszerzenie"] or "").lstrip("."), rozmiar_txt(r["rozmiar"]), r["data"],
        r["model"], f"migawka {r['licznik_migawki']}" if r["licznik_migawki"] else "",
        f"RAW z DNG: {r['oryg_nazwa_raw']}" if r["oryg_nazwa_raw"] else "") if x)
    return f"{r['nazwa']}  ({szczegoly})"


def pokaz_zdjecie(cfg, zid, jednostki, oznacz=()):
    wypisz(f"\n  Zdjęcie {zid:06d}: {len(jednostki)} różnych zawartości")
    for j in jednostki:
        znak = " <== oceniany" if j["nr"] in oznacz else ""
        kopie = f", identycznych plików: {len(j['pliki'])}" if len(j["pliki"]) > 1 else ""
        wypisz(f"   {j['nr']}. [{etykieta_jednostki(j)}] {opis_jednostki(j)}{kopie}{znak}")
        wypisz(f"        folder: {j['rep']['sciezka_wzgl']}")


def przygotuj_tmp(cfg, zid, jednostki, naglowek=""):
    pozycje = []
    for j in jednostki:
        r = j["rep"]
        pozycje.append({"nr": j["nr"], "nazwa": r["nazwa"],
                        "sciezka": config.sciezka_pliku(cfg, r["zrodlo_id"], r["sciezka_wzgl"]),
                        "opis": f"[{etykieta_jednostki(j)}] {opis_jednostki(j)}"})
    folder = tmp.przygotuj(cfg, zid, pozycje, naglowek)
    if folder:
        wypisz(f"\n  Podgląd w folderze: {folder}")
        wypisz(f"  Aby otworzyć w Eksploratorze: explorer \"{folder}\"")
    return folder


def sprzatnij_tmp(cfg, zid):
    if cfg.get("czyszczenie_tmp"):
        tmp.wyczysc(cfg, zid)


# ------------------------------------------------- unconfirmed P5 connections

def zdecydowane_pary(c):
    """Pairs of contents for which a decision (merge or split) has been saved."""
    klucze = {r["id"]: (r["hash"] or f"id{r['id']}")
              for r in c.execute("SELECT id, hash FROM pliki")}
    pary = set()
    for r in c.execute("SELECT plik_id, wartosc FROM decyzje "
                       "WHERE typ IN ('polacz', 'rozdziel')"):
        try:
            pary.add(frozenset((klucze[r["plik_id"]], klucze[int(r["wartosc"])])))
        except (KeyError, TypeError, ValueError):
            continue
    return pary


def niezastosowane(c):
    """How many decisions were saved since the last grouping."""
    r = c.execute("SELECT wartosc FROM meta WHERE klucz='decyzje_zastosowane_do'").fetchone()
    od = int(r[0]) if r else 0
    return c.execute("SELECT COUNT(*) FROM decyzje WHERE id > ?", (od,)).fetchone()[0]


def kolejka_p5(c):
    wiersze = c.execute("""
        SELECT a.plik_id, a.zdjecie_id, a.przez_plik_id, p.hash
        FROM przypisania a
        JOIN przypisania b ON b.plik_id = a.przez_plik_id
        JOIN pliki p ON p.id = a.plik_id
        WHERE a.poziom = 5 AND b.poziom < 5
        ORDER BY a.zdjecie_id, a.plik_id""").fetchall()
    zdecydowane = zdecydowane_pary(c)
    klucze = {r["id"]: (r["hash"] or f"id{r['id']}")
              for r in c.execute("SELECT id, hash FROM pliki")}
    widziane, wynik = set(), []
    for r in wiersze:
        klucz = klucze[r["plik_id"]]
        if klucz in widziane:
            continue
        widziane.add(klucz)
        if frozenset((klucz, klucze[r["przez_plik_id"]])) in zdecydowane:
            continue
        wynik.append(r)
    return wynik


def rozstrzygaj_p5(cfg, c):
    kolejka = kolejka_p5(c)
    wypisz(f"\n  Do rozstrzygnięcia niepotwierdzonych połączeń (P5): {len(kolejka)}")
    zapisano = 0
    for i, r in enumerate(kolejka, 1):
        zid = r["zdjecie_id"]
        jedn = jednostki_zdjecia(c, zid)
        nr_a = next(j["nr"] for j in jedn if any(p["id"] == r["plik_id"] for p in j["pliki"]))
        nr_b = next(j["nr"] for j in jedn if any(p["id"] == r["przez_plik_id"] for p in j["pliki"]))
        linia("=")
        wypisz(f"  Pytanie {i} z {len(kolejka)}")
        pokaz_zdjecie(cfg, zid, jedn, oznacz=(nr_a, nr_b))
        przygotuj_tmp(cfg, zid, jedn)
        wypisz(f"\n  Czy zawartości {nr_a} i {nr_b} to to samo zdjęcie?")
        wypisz("    1 = tak, to samo zdjęcie")
        wypisz("    2 = nie, to różne zdjęcia")
        wypisz("    3 = pomiń")
        wypisz("    0 = zakończ")
        o = pytaj_liczbe("Wybór", {0, 1, 2, 3})
        sprzatnij_tmp(cfg, zid)
        if o == 0:
            break
        if o in (1, 2):
            zapisz_decyzje(c, "polacz" if o == 1 else "rozdziel",
                           r["plik_id"], r["przez_plik_id"], zid)
            zapisano += 1
    wypisz(f"\n  Zapisano decyzji: {zapisano}.")
    return zapisano


# --------------------------------------------------------------------- conflicts

def rozstrzygaj_konflikty(cfg, c, nazwa):
    sciezka = os.path.join(config.katalog_raportow(nazwa), "konflikty.csv")
    if not os.path.exists(sciezka):
        wypisz("\n  Brak pliku konflikty.csv. Uruchom najpierw grupowanie.")
        return
    konflikty = {}
    with open(sciezka, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            konflikty.setdefault(int(r["zdjecie_id"]), r)
    aktualne = {z for (z,) in c.execute("SELECT id FROM zdjecia WHERE status='konflikt'")}
    kolejka = [(z, r) for z, r in sorted(konflikty.items()) if z in aktualne]
    wypisz(f"\n  Do rozstrzygnięcia konfliktów: {len(kolejka)}")
    zapisano = 0
    for i, (zid, r) in enumerate(kolejka, 1):
        plik_id = int(r["plik_id"])
        kandydaci = [int(x) for x in r["kandydaci_zdjecia_id"].split()]
        linia("=")
        wypisz(f"  Konflikt {i} z {len(kolejka)}: plik pasuje równie dobrze do kilku zdjęć")
        jedn_k = jednostki_zdjecia(c, zid)
        pokaz_zdjecie(cfg, zid, jedn_k)
        pozycje, oryginaly = [], {}
        for j in jedn_k:
            rr = j["rep"]
            pozycje.append({"nr": 0, "nazwa": rr["nazwa"],
                            "sciezka": config.sciezka_pliku(cfg, rr["zrodlo_id"], rr["sciezka_wzgl"]),
                            "opis": f"PLIK W KONFLIKCIE {opis_jednostki(j)}"})
            break
        wypisz("\n  Kandydaci:")
        for nr, kid in enumerate(kandydaci, 1):
            jk = jednostki_zdjecia(c, kid)
            org = next(j for j in jk if j["org"])
            oryginaly[nr] = (kid, org["rep"]["id"])
            wypisz(f"   {nr}. zdjęcie {kid:06d}: {opis_jednostki(org)}")
            rr = org["rep"]
            pozycje.append({"nr": nr, "nazwa": rr["nazwa"],
                            "sciezka": config.sciezka_pliku(cfg, rr["zrodlo_id"], rr["sciezka_wzgl"]),
                            "opis": f"KANDYDAT {kid:06d} {opis_jednostki(org)}"})
        folder = tmp.przygotuj(cfg, zid, pozycje, f"Konflikt, zdjęcie {zid:06d}")
        if folder:
            wypisz(f"\n  Podgląd w folderze: {folder} (plik w konflikcie ma numer 0)")
        n = len(kandydaci)
        wypisz(f"\n  Z którym zdjęciem połączyć plik? (1-{n})")
        wypisz(f"    {n + 1} = żadne, zostaw osobno")
        wypisz(f"    {n + 2} = pomiń")
        wypisz("    0 = zakończ")
        o = pytaj_liczbe("Wybór", set(range(0, n + 3)))
        sprzatnij_tmp(cfg, zid)
        if o == 0:
            break
        if 1 <= o <= n:
            zapisz_decyzje(c, "polacz", plik_id, oryginaly[o][1], zid)
            zapisano += 1
        elif o == n + 1:
            for _, org_id in oryginaly.values():
                zapisz_decyzje(c, "rozdziel", plik_id, org_id, zid)
            zapisano += 1
    wypisz(f"\n  Zapisano decyzji: {zapisano}.")
    return zapisano


# ----------------------------------------------------------------- changing original

def zmien_oryginal(cfg, c):
    zid = pytaj_liczbe("Numer zdjęcia (0 = anuluj)",
                       {0} | {z for (z,) in c.execute(
                           "SELECT id FROM zdjecia WHERE status IN ('ok','konflikt')")})
    if zid == 0:
        return 0
    jedn = jednostki_zdjecia(c, zid)
    pokaz_zdjecie(cfg, zid, jedn)
    przygotuj_tmp(cfg, zid, jedn)
    wypisz("\n  Która zawartość ma być oryginałem? (0 = anuluj)")
    o = pytaj_liczbe("Numer", {0} | {j["nr"] for j in jedn})
    sprzatnij_tmp(cfg, zid)
    if o == 0:
        return 0
    wybrana = next(j for j in jedn if j["nr"] == o)
    if wybrana["org"]:
        wypisz("  Ta zawartość już jest oryginałem.")
        return 0
    plik = min(wybrana["pliki"], key=lambda p: (len(p["nazwa"]), p["id"]))
    zapisz_decyzje(c, "oryginal", plik["id"], "", zid)
    wypisz(f"  Zapisano. Oryginałem będzie {plik['nazwa']}.")
    return 1


# ---------------------------------------------------------------- list of decisions

def lista_decyzji(c):
    while True:
        wiersze = c.execute("""
            SELECT d.id, d.typ, d.plik_id, d.wartosc, d.data, p.nazwa AS nazwa_a,
                   q.nazwa AS nazwa_b
            FROM decyzje d LEFT JOIN pliki p ON p.id = d.plik_id
            LEFT JOIN pliki q ON CAST(q.id AS TEXT) = d.wartosc
            ORDER BY d.id""").fetchall()
        wypisz(f"\n  Zapisane decyzje: {len(wiersze)}")
        for r in wiersze:
            drugi = f" + {r['nazwa_b']}" if r["typ"] in ("polacz", "rozdziel") else ""
            wypisz(f"   {r['id']:4}  {r['typ']:9} {r['nazwa_a']}{drugi}   ({r['data']})")
        if not wiersze:
            return
        o = pytaj_liczbe("Numer decyzji do usunięcia (0 = wróć)",
                         {0} | {r["id"] for r in wiersze})
        if o == 0:
            return
        c.execute("DELETE FROM decyzje WHERE id = ?", (o,))
        c.commit()
        wypisz("  Usunięto. Zastosuj zmianę opcją 5.")


# ---------------------------------------------------------------------- settings

def ustaw_tmp(cfg):
    wypisz(f"\n  Folder tmp: {cfg['tmp']}")
    wypisz(f"  Tryb: {cfg['tryb_tmp']} ({tmp.OPISY_TRYBOW[cfg['tryb_tmp']]})")
    wypisz(f"  Czyszczenie po każdej grupie: {'tak' if cfg['czyszczenie_tmp'] else 'nie'}")
    for k, opis in tmp.OPISY_TRYBOW.items():
        wypisz(f"    {k} = {opis}")
    nowy = pytaj_liczbe("Nowy tryb (0 = bez zmian)", {0, 1, 2, 3, 4})
    if nowy:
        cfg["tryb_tmp"] = nowy
    wypisz("    1 = czyść folder grupy po rozstrzygnięciu")
    wypisz("    2 = nie czyść")
    cz = pytaj_liczbe("Czyszczenie (0 = bez zmian)", {0, 1, 2})
    if cz:
        cfg["czyszczenie_tmp"] = cz == 1
    config.zapisz(cfg)
    wypisz("  Zapisano ustawienia (kopia poprzedniego configu w folderze 'kopie').")


def zastosuj(nazwa):
    wypisz("\n  Uruchamiam grupowanie, potem raporty...\n")
    for skrypt in ("grupowanie.py", "raporty.py"):
        kod = subprocess.run([sys.executable,
                              os.path.join(config.KATALOG_PROGRAMU, skrypt),
                              "--zestaw", nazwa]).returncode
        if kod != 0:
            wypisz(f"\n  {skrypt} zakończył się błędem (kod {kod}).")
            return


# ------------------------------------------------------------------------- menu

def main():
    parser = argparse.ArgumentParser(description=t("Ręczne decyzje o zdjęciach"))
    parser.add_argument("--zestaw")
    a = parser.parse_args()
    nazwa = g.wybierz_zestaw(a.zestaw)
    while True:
        cfg = config.wczytaj(nazwa)
        c = baza.polacz(config.sciezka_bazy(nazwa))
        if baza.wersja(c) is None:
            g.blad("Baza nie ma poprawnego schematu.")
        if c.execute("SELECT COUNT(*) FROM przypisania").fetchone()[0] == 0:
            g.blad("Brak przypisań. Uruchom najpierw grupowanie.py.")
        p5 = len(kolejka_p5(c))
        konf = c.execute("SELECT COUNT(*) FROM zdjecia WHERE status='konflikt'").fetchone()[0]
        n_dec = c.execute("SELECT COUNT(*) FROM decyzje").fetchone()[0]
        n_nowe = niezastosowane(c)
        wypisz()
        linia("#")
        wypisz(f" RĘCZNE DECYZJE, zestaw: {nazwa}")
        linia("#")
        wypisz(f"  Niepotwierdzone połączenia P5: {p5}   Konflikty: {konf}   "
              f"Zapisane decyzje: {n_dec}")
        wypisz(f"  Niezastosowane decyzje: {n_nowe}"
              + ("   (zastosuj opcją 5)" if n_nowe else ""))
        wypisz(f"  Tryb tmp: {cfg['tryb_tmp']} ({tmp.OPISY_TRYBOW[cfg['tryb_tmp']]})")
        wypisz("\n   1. Rozstrzygaj niepotwierdzone połączenia (P5)")
        wypisz("   2. Rozstrzygaj konflikty")
        wypisz("   3. Zmień oryginał w wybranym zdjęciu")
        wypisz("   4. Pokaż lub usuń zapisane decyzje")
        wypisz("   5. Zastosuj decyzje (grupowanie i raporty)")
        wypisz("   6. Ustawienia folderu tmp")
        wypisz("   0. Wyjście")
        o = pytaj_liczbe("Wybór", {0, 1, 2, 3, 4, 5, 6})
        if o == 0:
            return
        zapisano = 0
        if o == 1:
            zapisano = rozstrzygaj_p5(cfg, c) or 0
        elif o == 2:
            zapisano = rozstrzygaj_konflikty(cfg, c, nazwa) or 0
        elif o == 3:
            zapisano = zmien_oryginal(cfg, c) or 0
        if zapisano:
            wypisz("\n  Decyzje działają dopiero po zastosowaniu (grupowanie i raporty).")
            wypisz("    1 = zastosuj teraz")
            wypisz("    2 = później (opcja 5 w menu)")
            if pytaj_liczbe("Wybór", {1, 2}) == 1:
                c.close()
                zastosuj(nazwa)
        elif o == 4:
            lista_decyzji(c)
        elif o == 5:
            c.close()
            zastosuj(nazwa)
        elif o == 6:
            ustaw_tmp(cfg)
        c.close()


if __name__ == "__main__":
    main()