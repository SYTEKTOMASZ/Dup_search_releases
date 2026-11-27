import argparse
import csv
import hashlib
import os
import sys
import time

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

BLOK = 4 * 1024 * 1024


def hash_pliku(sciezka):
    h = hashlib.sha256()
    with open(sciezka, "rb") as f:
        while True:
            blok = f.read(BLOK)
            if not blok:
                break
            h.update(blok)
    return h.hexdigest()


def gb(b):
    return f"{b / 1e9:.1f} GB"


def czas_txt(sekundy):
    sekundy = int(sekundy)
    if sekundy < 90:
        return f"{sekundy} s"
    if sekundy < 5400:
        return f"{sekundy // 60} min"
    return f"{sekundy // 3600} h {(sekundy % 3600) // 60} min"


class Postep:
    """Every 30 seconds prints file count, GB, speed and estimated time."""

    def __init__(self, razem_plikow, razem_bajtow):
        self.n, self.razem = razem_plikow, razem_bajtow
        self.start = self.ostatni = time.time()
        self.bajty = 0

    def krok(self, i, bajty_pliku):
        self.bajty += bajty_pliku or 0
        if time.time() - self.ostatni > 30 or i == self.n:
            self.ostatni = time.time()
            tempo = self.bajty / max(self.ostatni - self.start, 1)
            pozostalo = (self.razem - self.bajty) / tempo if tempo else 0
            wypisz(f"  {i} z {self.n} plików, {gb(self.bajty)} z {gb(self.razem)}, "
                  f"{tempo / 1e6:.0f} MB/s, pozostało ok. {czas_txt(pozostalo)}")


def weryfikuj(c, nazwa, dostepne, zakres, parametry):
    """Recomputes hashes from scratch and compares with stored ones. Changes nothing in the database."""
    wiersze = [w for w in c.execute(
        "SELECT id, zrodlo_id, sciezka_wzgl, rozmiar, hash FROM pliki WHERE hash IS NOT NULL"
        + zakres + " ORDER BY zrodlo_id, sciezka_wzgl", parametry)
        if w["zrodlo_id"] in dostepne]
    razem = sum(w["rozmiar"] or 0 for w in wiersze)
    wypisz(f"  Plików do sprawdzenia: {len(wiersze)} ({gb(razem)})")
    postep = Postep(len(wiersze), razem)
    problemy, zgodne = [], 0
    try:
        for i, w in enumerate(wiersze, 1):
            sciezka = os.path.join(dostepne[w["zrodlo_id"]], w["sciezka_wzgl"])
            try:
                nowy = hash_pliku(sciezka)
            except OSError as e:
                problemy.append(("blad odczytu", w, "", str(e)))
            else:
                if nowy == w["hash"]:
                    zgodne += 1
                else:
                    problemy.append(("HASH SIE ZMIENIL", w, nowy, ""))
            postep.krok(i, w["rozmiar"])
    except KeyboardInterrupt:
        wypisz("\n  Przerwano (Ctrl+C). Wyniki częściowe poniżej.")
    sciezka_csv = os.path.join(config.katalog_raportow(nazwa), "weryfikacja_hashy.csv")
    os.makedirs(os.path.dirname(sciezka_csv), exist_ok=True)
    with open(sciezka_csv, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["status", "plik_id", "zrodlo_id", "sciezka_wzgl", "hash_zapisany",
                    "hash_nowy", "komunikat"])
        for status, w, nowy, kom in problemy:
            z.writerow([status, w["id"], w["zrodlo_id"], w["sciezka_wzgl"], w["hash"], nowy, kom])
    niezgodne = sum(1 for p in problemy if p[0] == "HASH SIE ZMIENIL")
    wypisz(f"\n  Zgodne: {zgodne}, ZMIENIONE: {niezgodne}, błędy odczytu: {len(problemy) - niezgodne}")
    if problemy:
        wypisz(f"  Lista: {sciezka_csv}")
        wypisz("  Zmieniony hash przy tym samym rozmiarze i dacie może oznaczać uszkodzenie pliku.")


def main():
    parser = argparse.ArgumentParser(description=t("Hashe plików"))
    parser.add_argument("--zestaw")
    parser.add_argument("--zrodlo", type=int, help=t("tylko folder o tym numerze"))
    parser.add_argument("--wszystkie", action="store_true",
                        help=t("także pliki o unikalnym rozmiarze (domyślnie tylko powtarzające się rozmiary)"))
    parser.add_argument("--od-nowa", action="store_true",
                        help=t("najpierw usuń zapisane hashe w zakresie i policz je od nowa"))
    parser.add_argument("--weryfikuj", action="store_true",
                        help=t("policz hashe ponownie i porównaj z zapisanymi (bez zmian w bazie)"))
    parser.add_argument("--tak", action="store_true", help=t("bez pytania o potwierdzenie"))
    a = parser.parse_args()
    nazwa = g.wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    c = baza.polacz(config.sciezka_bazy(nazwa))
    zakres, parametry = ("", ()) if a.zrodlo is None else (" AND zrodlo_id = ?", (a.zrodlo,))
    dostepne = {z["id"]: z["sciezka"] for z in cfg["zrodla"] if os.path.isdir(z["sciezka"])}

    wypisz("=" * 74)
    wypisz(f" HASHE, zestaw: {nazwa}" + (f", folder {a.zrodlo}" if a.zrodlo else ""))
    wypisz("=" * 74)
    if a.weryfikuj:
        weryfikuj(c, nazwa, dostepne, zakres, parametry)
        return

    if a.od_nowa:
        ile = c.execute("SELECT COUNT(*) FROM pliki WHERE hash IS NOT NULL" + zakres,
                        parametry).fetchone()[0]
        wypisz(f"  Usunę zapisane hashe ({ile} plików) i policzę je od nowa.")
        if not a.tak and input(t("  Wpisz TAK, aby kontynuować: ")).strip().upper() not in ("TAK", "YES"):
            wypisz("  Anulowano.")
            return
        c.execute("UPDATE pliki SET hash = NULL WHERE 1 = 1" + zakres, parametry)
        c.commit()

    warunek = "" if a.wszystkie else (
        " AND rozmiar IN (SELECT rozmiar FROM pliki GROUP BY rozmiar HAVING COUNT(*) > 1)")
    wiersze = c.execute(
        "SELECT id, zrodlo_id, sciezka_wzgl, rozmiar FROM pliki WHERE hash IS NULL"
        + zakres + warunek + " ORDER BY zrodlo_id, sciezka_wzgl", parametry).fetchall()
    do_zrobienia = [w for w in wiersze if w["zrodlo_id"] in dostepne]
    niedostepne = len(wiersze) - len(do_zrobienia)
    razem = sum(w["rozmiar"] or 0 for w in do_zrobienia)
    wypisz(f"  Plików do zahashowania: {len(do_zrobienia)} ({gb(razem)})"
          + ("  [wszystkie, także o unikalnym rozmiarze]" if a.wszystkie else ""))
    if niedostepne:
        wypisz(f"  Pominięto {niedostepne} plików z niedostępnych folderów.")
    if not do_zrobienia:
        wypisz("  Nic do zrobienia.")
        return

    postep, zrobione, bledy = Postep(len(do_zrobienia), razem), 0, 0
    try:
        for i, w in enumerate(do_zrobienia, 1):
            sciezka = os.path.join(dostepne[w["zrodlo_id"]], w["sciezka_wzgl"])
            try:
                if os.path.getsize(sciezka) != w["rozmiar"]:
                    wypisz(f"  Plik zmienił rozmiar od skanu, pominięto: {sciezka}")
                    bledy += 1
                    continue
                wynik = hash_pliku(sciezka)
            except OSError as e:
                wypisz(f"  Błąd odczytu: {sciezka}: {e}")
                bledy += 1
                continue
            c.execute("UPDATE pliki SET hash = ? WHERE id = ?", (wynik, w["id"]))
            zrobione += 1
            if i % 100 == 0:
                c.commit()
            postep.krok(i, w["rozmiar"])
    except KeyboardInterrupt:
        c.commit()
        wypisz("\n  Przerwano (Ctrl+C). Uruchom ponownie, wznowi pracę.")
        sys.exit(1)
    c.commit()
    wypisz(f"\n  Gotowe. Zahashowano: {zrobione}, błędów: {bledy}.")
    if zrobione:
        wypisz("  Następne kroki: EXIF, grupowanie, raporty.")


if __name__ == "__main__":
    main()
