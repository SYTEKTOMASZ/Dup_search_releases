import argparse
import random
import sys
from collections import Counter, defaultdict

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


def main():
    parser = argparse.ArgumentParser(description=t("Kontrola połączeń z grupowania"))
    parser.add_argument("--zestaw")
    parser.add_argument("--probka", type=int, default=12)
    a = parser.parse_args()
    nazwa = g.wybierz_zestaw(a.zestaw)
    c = baza.polacz(config.sciezka_bazy(nazwa))

    jednostki = g.wczytaj_jednostki(c)
    po_pliku = {f["id"]: j for j in jednostki for f in j["pliki"]}
    wiersze = c.execute(
        "SELECT plik_id, zdjecie_id, przez_plik_id FROM przypisania "
        "WHERE poziom >= 2 AND przez_plik_id IS NOT NULL").fetchall()

    # one entry per unit (copies share the same entry)
    widziane = {}
    for r in wiersze:
        klucz = po_pliku[r["plik_id"]]["key"]
        widziane.setdefault(klucz, r)

    wg_dowodu = Counter()
    bez_nazwy = []
    for klucz, r in widziane.items():
        u = po_pliku[r["plik_id"]]
        rodzic = po_pliku[r["przez_plik_id"]]
        w = g.porownaj(u, rodzic)
        if w is None:
            continue
        wg_dowodu[w[2]] += 1
        if w[2] in ("licznik_migawki", "numer_zdjecia") and g.sprawdz_nazwy(u, rodzic) == "nie":
            bez_nazwy.append((r["zdjecie_id"], u, rodzic))

    wypisz("=" * 74)
    wypisz(f" KONTROLA POŁĄCZEŃ, zestaw: {nazwa}")
    wypisz("=" * 74)
    wypisz("  Połączenia (jednostki, bezpośredni dowód do rodzica) wg rodzaju dowodu:")
    for d, n in wg_dowodu.most_common():
        wypisz(f"    {d:18} {n}")
    zdjec = len({z for z, _, _ in bez_nazwy})
    wypisz("\n  Połączenia przez numery aparatu, przy których nazwa RAW NIE pasuje")
    wypisz(f"  (stara reguła by je odrzuciła): {len(bez_nazwy)} jednostek w {zdjec} zdjęciach")

    if bez_nazwy:
        wypisz("\n  Próbka do obejrzenia:")
        for zid, u, rodzic in random.sample(bez_nazwy, min(a.probka, len(bez_nazwy))):
            wypisz(f"    zdjęcie {zid:06d} | {u['data']} | {u['model']} | migawka {u['migawka'] or '-'}")
            wypisz(f"       plik:    {u['pliki'][0]['nazwa']}")
            wypisz(f"       rodzic:  {rodzic['pliki'][0]['nazwa']}"
                  f"   (nazwa RAW w DNG: {u['oryg'] or rodzic['oryg'] or '-'})")

    # largest groups: suspiciously large ones may indicate overly bold merging
    zdjecia = defaultdict(set)
    pliki_w_zdjeciu = Counter()
    for r in c.execute("SELECT plik_id, zdjecie_id FROM przypisania"):
        zdjecia[r["zdjecie_id"]].add(po_pliku[r["plik_id"]]["key"])
        pliki_w_zdjeciu[r["zdjecie_id"]] += 1
    rozklad = Counter(len(v) for v in zdjecia.values())
    wypisz("\n  Ile różnych zawartości ma jedno zdjęcie:")
    for k in sorted(rozklad):
        wypisz(f"    {k:3} -> {rozklad[k]} zdjęć")
    najwieksze = sorted(zdjecia, key=lambda z: -len(zdjecia[z]))[:5]
    wypisz("\n  Największe zdjęcia (liczba różnych zawartości, liczba plików):")
    for z in najwieksze:
        przyklad = c.execute(
            "SELECT p.nazwa FROM pliki p JOIN zdjecia z ON z.oryginal_plik_id = p.id "
            "WHERE z.id = ?", (z,)).fetchone()
        wypisz(f"    zdjęcie {z:06d}: {len(zdjecia[z])} zawartości, "
              f"{pliki_w_zdjeciu[z]} plików, oryginał: {przyklad[0] if przyklad else '-'}")


if __name__ == "__main__":
    main()
