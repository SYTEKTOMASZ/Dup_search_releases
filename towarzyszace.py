import argparse
import csv
import os
import sys

import baza
import config
import grupowanie as g

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass


def main():
    parser = argparse.ArgumentParser(description="Diagnostyka plików towarzyszących (sidecarów)")
    parser.add_argument("--zestaw")
    parser.add_argument("--csv", action="store_true", help="zapisz listę do raporty\\towarzyszace.csv")
    parser.add_argument("--wszystkie", action="store_true", help="pokaż wszystkie pliki z 'inne'")
    a = parser.parse_args()

    nazwa = g.wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    c = baza.polacz(config.sciezka_bazy(nazwa))
    towarz = {e.lower() for e in (cfg.get("rozszerzenia_towarzyszace") or [])}

    # set of (source, folder, name stem) of photos
    fotostemy = {}
    for r in c.execute("SELECT zrodlo_id, folder_wzgl, nazwa, sciezka_wzgl FROM pliki"):
        fotostemy.setdefault((r["zrodlo_id"], r["folder_wzgl"],
                             os.path.splitext(r["nazwa"])[0].lower()), []).append(r)

    wiersze = []
    for r in c.execute("SELECT zrodlo_id, folder_wzgl, nazwa, sciezka_wzgl, rozmiar FROM inne ORDER BY id"):
        stem = os.path.splitext(r["nazwa"])[0].lower()
        ext = os.path.splitext(r["nazwa"])[1].lower()
        dopasowania = fotostemy.get((r["zrodlo_id"], r["folder_wzgl"], stem), [])
        czy_tow = ext in towarz
        wiersze.append({
            "inne": config.sciezka_pliku(cfg, r["zrodlo_id"], r["sciezka_wzgl"]),
            "nazwa": r["nazwa"],
            "ext": ext,
            "czy_towarzyszacy": czy_tow,
            "dopasowania": dopasowania,
        })

    # filtering
    if not a.wszystkie:
        wiersze = [w for w in wiersze if w["czy_towarzyszacy"] or w["dopasowania"]]

    print("=" * 74)
    print(f" PLIKI TOWARZYSZĄCE, zestaw: {nazwa}")
    print("=" * 74)
    print(f"  Rozszerzenia towarzyszące: {', '.join(sorted(towarz)) if towarz else 'brak'}")
    print(f"  Dopasowań do zdjęć: {sum(1 for w in wiersze if w['dopasowania'])}")
    print(f"  Bez dopasowania:     {sum(1 for w in wiersze if not w['dopasowania'])}")
    print()

    for w in wiersze:
        status = "TOW" if w["czy_towarzyszacy"] else "inne"
        if w["dopasowania"]:
            for d in w["dopasowania"]:
                print(f"  [{status}] {w['inne']}")
                print(f"         -> zdjęcie: {config.sciezka_pliku(cfg, d['zrodlo_id'], d['sciezka_wzgl'])}")
        else:
            print(f"  [{status}] {w['inne']}   (brak dopasowania do zdjęcia)")

    if a.csv:
        raporty = config.katalog_raportow(nazwa)
        os.makedirs(raporty, exist_ok=True)
        sciezka = os.path.join(raporty, "towarzyszace.csv")
        with open(sciezka, "w", newline="", encoding="utf-8-sig") as f:
            z = csv.writer(f, delimiter=";")
            z.writerow(["plik_towarzyszacy", "rozszerzenie", "na_liscie_towarzyszacych",
                        "dopasowane_zdjecie"])
            for w in wiersze:
                if w["dopasowania"]:
                    for d in w["dopasowania"]:
                        z.writerow([w["inne"], w["ext"], "tak" if w["czy_towarzyszacy"] else "nie",
                                    config.sciezka_pliku(cfg, d["zrodlo_id"], d["sciezka_wzgl"])])
                else:
                    z.writerow([w["inne"], w["ext"], "tak" if w["czy_towarzyszacy"] else "nie", ""])
        print(f"\n  Zapisano: {sciezka}")


if __name__ == "__main__":
    main()