import argparse
import csv
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations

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

LICZBOWE = {"czas", "iso", "przyslona", "ogniskowa"}
POROWNYWANE = ["subsek", "seryjny", "czas", "iso", "przyslona",
               "ogniskowa", "migawka", "nr_zdj"]
RAWEXT = {".rw2", ".nef", ".arw", ".cr2", ".cr3", ".orf", ".raf"}


# ------------------------------------------------------------- evidence

def baza_nazwy(nazwa):
    """'_1050670 2.RW2' -> '_1050670' (without copy suffixes)."""
    trzon = os.path.splitext(nazwa)[0].lower()
    return re.sub(r"(\s+\d+)+$", "", trzon)


def rowne(pole, x, y):
    if pole in LICZBOWE:
        try:
            fx, fy = float(x), float(y)
            return abs(fx - fy) <= 0.02 * max(abs(fx), abs(fy))
        except ValueError:
            pass
    return str(x) == str(y)


def sprawdz_nazwy(a, b):
    """'tak', 'nie' or None (cannot be assessed by name)."""
    for x, y in ((a, b), (b, a)):
        if x["raw_uid"] and not y["raw_uid"] and y["ext"] in RAWEXT and x["oryg"]:
            trzon, ext = os.path.splitext(x["oryg"])
            if ext.lower() == y["ext"] and trzon.lower() in y["bazy"]:
                return "tak"
            return "nie"
    if (not a["raw_uid"] and not b["raw_uid"]
            and a["ext"] in RAWEXT and a["ext"] == b["ext"]):
        return "tak" if a["bazy"] & b["bazy"] else "nie"
    return None


def porownaj(a, b):
    """None = veto (different photos). Otherwise (level, subordinate, evidence).
    Level 2 = same RAW, 3 = camera numbers or RAW name, 4 = fraction of a
    second, 5 = date and model only (candidate for manual review)."""
    if a["raw_uid"] and b["raw_uid"]:
        return (2, 0, "raw_uid") if a["raw_uid"] == b["raw_uid"] else None
    for p in POROWNYWANE:
        if a[p] != "" and b[p] != "" and not rowne(p, a[p], b[p]):
            return None
    if a["migawka"] and b["migawka"]:
        return (3, 0, "licznik_migawki")
    if a["nr_zdj"] and b["nr_zdj"]:
        return (3, 0, "numer_zdjecia")
    w = sprawdz_nazwy(a, b)
    if w == "tak":
        return (3, 1, "nazwa_raw")
    if w == "nie":
        return None
    if a["subsek"] and b["subsek"]:
        return (4, 0, "ulamek_sekundy")
    return (5, 0, "data_model")


# ------------------------------------------------------- loading data

def t(x):
    return "" if x is None else str(x)


def wczytaj_jednostki(c):
    """Unit = content: files with the same hash or a single file."""
    wiersze = c.execute("""
        SELECT p.id, p.zrodlo_id, p.sciezka_wzgl, p.nazwa, p.rozszerzenie,
               p.data_mod, p.hash,
               e.data, e.subsek, e.model, e.numer_seryjny, e.czas_ekspozycji,
               e.iso, e.przyslona, e.ogniskowa, e.licznik_migawki,
               e.numer_zdjecia, e.raw_uid, e.oryg_nazwa_raw
        FROM pliki p LEFT JOIN exif e ON e.plik_id = p.id
        ORDER BY p.id""").fetchall()
    jednostki = {}
    for r in wiersze:
        klucz = r["hash"] or f"id{r['id']}"
        plik = {"id": r["id"], "zrodlo_id": r["zrodlo_id"], "nazwa": r["nazwa"],
                "ext": (r["rozszerzenie"] or "").lower(),
                "data_mod": r["data_mod"] or "", "sciezka": r["sciezka_wzgl"]}
        j = jednostki.get(klucz)
        if j is None:
            j = {"key": klucz, "rep": r["id"], "pliki": [],
                 "ext": plik["ext"], "data": t(r["data"]), "model": t(r["model"]),
                 "subsek": t(r["subsek"]), "seryjny": t(r["numer_seryjny"]),
                 "czas": t(r["czas_ekspozycji"]), "iso": t(r["iso"]),
                 "przyslona": t(r["przyslona"]), "ogniskowa": t(r["ogniskowa"]),
                 "migawka": t(r["licznik_migawki"]), "nr_zdj": t(r["numer_zdjecia"]),
                 "raw_uid": t(r["raw_uid"]), "oryg": t(r["oryg_nazwa_raw"])}
            jednostki[klucz] = j
        j["pliki"].append(plik)
    for j in jednostki.values():
        j["bazy"] = {baza_nazwy(f["nazwa"]) for f in j["pliki"]}
    return list(jednostki.values())


# ------------------------------------------------------ grouping in basket

def analizuj_koszyk(jedn, maks_poziom, weta=frozenset()):
    """Returns (clusters, edges, conflicts, P5 pairs, conflict candidates).
    Everything in indices of the 'jedn' list."""
    n = len(jedn)
    dow = {}
    for i, j in combinations(range(n), 2):
        dow[(i, j)] = porownaj(jedn[i], jedn[j])
        if frozenset((jedn[i]["key"], jedn[j]["key"])) in weta:
            dow[(i, j)] = None  # manual decision: different photos

    def d(i, j):
        return dow[(i, j)] if i < j else dow[(j, i)]

    krawedzie = []
    for (i, j), w in dow.items():
        if w is not None and w[0] <= maks_poziom:
            krawedzie.append((w[0], w[1], i, j, w[2]))

    # A unit with equally strong evidence for two mutually exclusive frames
    # does not get an assignment.
    sasiedzi = defaultdict(list)
    for lvl, sub, i, j, _ in krawedzie:
        sasiedzi[i].append((lvl, sub, j))
        sasiedzi[j].append((lvl, sub, i))
    konflikty, kandydaci = set(), {}
    for u, lista in sasiedzi.items():
        najlepszy = min((l, s) for l, s, _ in lista)
        najlepsi = [v for l, s, v in lista if (l, s) == najlepszy]
        if any(d(a, b) is None for a, b in combinations(najlepsi, 2)):
            konflikty.add(u)
            kandydaci[u] = najlepsi

    rodzic = list(range(n))
    czlonkowie = {i: [i] for i in range(n)}

    def znajdz(x):
        while rodzic[x] != x:
            rodzic[x] = rodzic[rodzic[x]]
            x = rodzic[x]
        return x

    przyjete = []
    for lvl, sub, i, j, nazwa in sorted(krawedzie):
        if i in konflikty or j in konflikty:
            continue
        ri, rj = znajdz(i), znajdz(j)
        if ri == rj:
            continue
        if any(d(a, b) is None for a in czlonkowie[ri] for b in czlonkowie[rj]):
            continue
        rodzic[rj] = ri
        czlonkowie[ri].extend(czlonkowie.pop(rj))
        przyjete.append((i, j, lvl, nazwa))

    klastry = list(czlonkowie.values())
    p5 = [(i, j) for (i, j), w in dow.items()
          if w is not None and w[0] == 5 and znajdz(i) != znajdz(j)]
    return klastry, przyjete, konflikty, p5, kandydaci


def zbuduj_klastry(jednostki, maks_poziom, weta=frozenset(), polacz=()):
    koszyki = defaultdict(list)
    bez_daty = []
    for j in jednostki:
        if j["data"]:
            koszyki[(j["data"], j["model"])].append(j)
        else:
            bez_daty.append(j)

    klastry, p5_pary = [], []
    for jedn in koszyki.values():
        if len(jedn) == 1:
            klastry.append({"jednostki": jedn, "krawedzie": [], "konflikt": False})
            continue
        kl, kr, konf, p5, kand = analizuj_koszyk(jedn, maks_poziom, weta)
        krawedzie_klastra = defaultdict(list)
        indeks_klastra = {}
        for k, czlonkowie in enumerate(kl):
            for i in czlonkowie:
                indeks_klastra[i] = k
        for i, j, lvl, nazwa in kr:
            krawedzie_klastra[indeks_klastra[i]].append((jedn[i], jedn[j], lvl, nazwa))
        for k, czlonkowie in enumerate(kl):
            je_konflikt = len(czlonkowie) == 1 and czlonkowie[0] in konf
            klaster = {"jednostki": [jedn[i] for i in czlonkowie],
                       "krawedzie": krawedzie_klastra.get(k, []),
                       "konflikt": je_konflikt}
            if je_konflikt:
                klaster["kandydaci"] = [jedn[v] for v in kand[czlonkowie[0]]]
            klastry.append(klaster)
        p5_pary.extend((jedn[i], jedn[j]) for i, j in p5)
    for j in bez_daty:
        klastry.append({"jednostki": [j], "krawedzie": [], "konflikt": False})

    # manual merges (take precedence over veto and lack of evidence)
    for klucz_a, klucz_b in polacz:
        ia = ib = None
        for i, k in enumerate(klastry):
            klucze = {j["key"] for j in k["jednostki"]}
            if klucz_a in klucze:
                ia = i
            if klucz_b in klucze:
                ib = i
        if ia is None or ib is None:
            continue
        ka, kb = klastry[ia], klastry[ib]
        ua = next(j for j in ka["jednostki"] if j["key"] == klucz_a)
        ub = next(j for j in kb["jednostki"] if j["key"] == klucz_b)
        if ia == ib:
            ka["krawedzie"].append((ua, ub, 4, "reczne"))
            continue
        ka["jednostki"].extend(kb["jednostki"])
        ka["krawedzie"].extend(kb["krawedzie"])
        ka["krawedzie"].append((ua, ub, 4, "reczne"))
        ka["konflikt"] = False
        ka.pop("kandydaci", None)
        del klastry[ib]

    for k in klastry:
        k["pliki_id"] = [f["id"] for j in k["jednostki"] for f in j["pliki"]]
        k["pliki_set"] = set(k["pliki_id"])
    klastry.sort(key=lambda k: min(k["pliki_id"]))
    return klastry, p5_pary


# --------------------------------------------------------------- ID numbers

def przydziel_id(klastry, stare_przyp, stare_zdj):
    """Preserves numbers from the previous run. Returns
    (id for cluster, merged {old: target}, empty [old id])."""
    licz = defaultdict(Counter)
    for k, kl in enumerate(klastry):
        for f in kl["pliki_id"]:
            x = stare_przyp.get(f)
            if x is not None:
                licz[x][k] += 1
    wlasciciel = {}
    for x, cn in licz.items():
        najw = max(cn.values())
        kandydaci = [k for k, v in cn.items() if v == najw]
        stary_oryg = stare_zdj[x]["oryginal_plik_id"] if x in stare_zdj else None
        z_orygin = [k for k in kandydaci if stary_oryg in klastry[k]["pliki_set"]]
        wlasciciel[x] = min(z_orygin or kandydaci)
    przyznane = defaultdict(list)
    for x, k in wlasciciel.items():
        przyznane[k].append(x)

    nastepny = (max(stare_zdj) + 1) if stare_zdj else 1
    idy, scalone = {}, {}
    for k in range(len(klastry)):
        if k in przyznane:
            ids = sorted(przyznane[k])
            idy[k] = ids[0]
            for x in ids[1:]:
                scalone[x] = ids[0]
        else:
            idy[k] = nastepny
            nastepny += 1
    uzyte = set(idy.values()) | set(scalone)
    puste = [x for x, z in stare_zdj.items()
             if x not in uzyte and z["scalone_do"] is None and z["status"] != "puste"]
    return idy, scalone, puste


# ------------------------------------------------------ choosing the original

def klucz_pliku(f, glowne):
    return (0 if f["zrodlo_id"] in glowne else 1, f["zrodlo_id"],
            len(f["nazwa"]), f["data_mod"], f["nazwa"], f["sciezka"])


def wybierz_oryginal(klaster, ranking, glowne, plik_decyzji=None):
    klasy = {}
    for i, grupa in enumerate(ranking):
        for ext in grupa:
            klasy[ext.lower()] = i
    najlepsze = []
    for j in klaster["jednostki"]:
        f = min(j["pliki"], key=lambda x: klucz_pliku(x, glowne))
        najlepsze.append(((klasy.get(f["ext"], len(ranking)),
                           klucz_pliku(f, glowne)), j, f))
    if plik_decyzji is not None:
        for _, j, _ in najlepsze:
            for f in j["pliki"]:
                if f["id"] == plik_decyzji:
                    return j, f
    _, j, f = min(najlepsze, key=lambda x: x[0])
    return j, f


def policz_poziomy(klaster, oryg_j):
    """Unit level = weakest link on the path to the original."""
    # first the tree of strongest edges (Kruskal), so that cycles and
    # manual confirmations do not disturb the weakest link on the path
    rodzic = {}

    def znajdz(x):
        rodzic.setdefault(x, x)
        while rodzic[x] != x:
            rodzic[x] = rodzic[rodzic[x]]
            x = rodzic[x]
        return x

    drzewo = []
    for a, b, lvl, nazwa in sorted(klaster["krawedzie"], key=lambda e: e[2]):
        ra, rb = znajdz(a["key"]), znajdz(b["key"])
        if ra != rb:
            rodzic[rb] = ra
            drzewo.append((a, b, lvl, nazwa))
    sasiedzi = defaultdict(list)
    for a, b, lvl, nazwa in drzewo:
        sasiedzi[a["key"]].append((b, lvl, nazwa, a))
        sasiedzi[b["key"]].append((a, lvl, nazwa, b))
    wynik = {oryg_j["key"]: (1, "hash", None)}
    kolejka = [oryg_j]
    while kolejka:
        u = kolejka.pop(0)
        poz_u, dow_u, _ = wynik[u["key"]]
        for v, lvl, nazwa, rodzic in sasiedzi[u["key"]]:
            if v["key"] in wynik:
                continue
            if lvl >= poz_u:
                wynik[v["key"]] = (lvl, nazwa, u["rep"])
            else:
                wynik[v["key"]] = (poz_u, dow_u, u["rep"])
            kolejka.append(v)
    return wynik


# ------------------------------------------------------------------- main

def blad(tekst):
    wypisz("\n  BŁĄD:", tekst)
    sys.exit(1)


def wybierz_zestaw(arg):
    if arg:
        return arg
    zestawy = config.lista_zestawow()
    if not zestawy:
        blad("Nie znaleziono żadnego zestawu. Uruchom najpierw migracja.py.")
    if len(zestawy) == 1:
        return zestawy[0]
    for i, z in enumerate(zestawy, 1):
        wypisz(f"  {i}. {z}")
    o = input(t("  Numer zestawu: ")).strip()
    return zestawy[int(o) - 1]


def main():
    parser = argparse.ArgumentParser(description=t("Grupowanie plików w zdjęcia"))
    parser.add_argument("--zestaw")
    parser.add_argument("--bez-migawki", action="store_true",
                        help=t("nie zapisuj kopii bazy przed grupowaniem"))
    a = parser.parse_args()
    nazwa = wybierz_zestaw(a.zestaw)
    cfg = config.wczytaj(nazwa)
    glowne = {z["id"] for z in cfg["zrodla"] if z.get("glowny")}
    # P5 (date and model only) goes to the p5 folder until a manual decision
    maks_poziom = 5 if cfg.get("p5_do_folderu", True) else cfg["najnizszy_poziom_auto"]

    wypisz("=" * 74)
    wypisz(f" GRUPOWANIE ZDJĘĆ, zestaw: {nazwa}")
    wypisz("=" * 74)

    if not a.bez_migawki:
        migawka = wersje.zrob_migawke(nazwa, "przed_grupowaniem", cfg.get("wersje_bazy_max", 30))
        if migawka:
            wypisz(f"  Zapisano poprzednią wersję bazy: {os.path.basename(migawka)}")
    c = baza.polacz(config.sciezka_bazy(nazwa))
    if baza.wersja(c) is None:
        blad("Baza nie ma poprawnego schematu.")
    jednostki = wczytaj_jednostki(c)
    n_plikow = sum(len(j["pliki"]) for j in jednostki)
    wypisz(f"  Plików: {n_plikow}, różnych zawartości: {len(jednostki)}")
    if not jednostki:
        blad("Baza nie zawiera plików.")

    klucz_pliku_j = {f["id"]: j["key"] for j in jednostki for f in j["pliki"]}
    pary_decyzji, orig_decyzje, nieaktualne = {}, [], 0
    max_decyzji = c.execute("SELECT COALESCE(MAX(id), 0) FROM decyzje").fetchone()[0]
    for r in c.execute("SELECT typ, plik_id, wartosc FROM decyzje WHERE id <= ? "
                       "ORDER BY id", (max_decyzji,)):
        if r["typ"] == "oryginal":
            if r["plik_id"] in klucz_pliku_j:
                orig_decyzje.append(r["plik_id"])
            else:
                nieaktualne += 1
        elif r["typ"] in ("polacz", "rozdziel"):
            try:
                ka = klucz_pliku_j.get(r["plik_id"])
                kb = klucz_pliku_j.get(int(r["wartosc"]))
            except (TypeError, ValueError):
                ka = kb = None
            if ka is None or kb is None or ka == kb:
                nieaktualne += 1
            else:
                pary_decyzji[frozenset((ka, kb))] = r["typ"]  # later decision wins
    weta = frozenset(p for p, typ in pary_decyzji.items() if typ == "rozdziel")
    polacz = [tuple(p) for p, typ in pary_decyzji.items() if typ == "polacz"]
    klastry, p5_pary = zbuduj_klastry(jednostki, maks_poziom, weta, polacz)

    stare_przyp = {r["plik_id"]: r["zdjecie_id"]
                   for r in c.execute("SELECT plik_id, zdjecie_id FROM przypisania")}
    stare_zdj = {r["id"]: r for r in c.execute("SELECT * FROM zdjecia")}
    idy, scalone, puste = przydziel_id(klastry, stare_przyp, stare_zdj)

    teraz = datetime.now().isoformat(timespec="seconds")
    wiersze_zdj, wiersze_przyp = [], []
    licznik_poziomow = Counter()
    id_jednostki = {}
    grupy_wielu = 0
    for k, kl in enumerate(klastry):
        zid = idy[k]
        decyzja = next((p for p in reversed(orig_decyzje)
                        if p in kl["pliki_set"]), None)
        oryg_j, oryg_f = wybierz_oryginal(kl, cfg["ranking_formatow"], glowne,
                                          decyzja)
        status = "konflikt" if kl["konflikt"] else "ok"
        wiersze_zdj.append((zid, oryg_f["id"], status, teraz))
        for j in kl["jednostki"]:
            id_jednostki[j["key"]] = zid
        if len(kl["jednostki"]) > 1:
            grupy_wielu += 1
        poziomy = policz_poziomy(kl, oryg_j)
        for j in kl["jednostki"]:
            poz, dowod, przez = poziomy.get(j["key"], (None, None, None))
            for f in j["pliki"]:
                if kl["konflikt"] and f["id"] != oryg_f["id"]:
                    wiersze_przyp.append((f["id"], zid, 1, "hash", oryg_f["id"],
                                          "konflikt"))
                    licznik_poziomow["konflikt (kopie)"] += 1
                elif kl["konflikt"]:
                    wiersze_przyp.append((f["id"], zid, None, "konflikt", None,
                                          "konflikt"))
                    licznik_poziomow["konflikt"] += 1
                elif f["id"] == oryg_f["id"]:
                    wiersze_przyp.append((f["id"], zid, 0, "oryginal", None,
                                          "przypisany"))
                    licznik_poziomow["oryginal"] += 1
                elif j["key"] == oryg_j["key"]:
                    wiersze_przyp.append((f["id"], zid, 1, "hash", oryg_f["id"],
                                          "przypisany"))
                    licznik_poziomow["P1"] += 1
                else:
                    wiersze_przyp.append((f["id"], zid, poz, dowod, przez,
                                          "przypisany"))
                    licznik_poziomow[f"P{poz}"] += 1

    # --- saving to the database in one transaction
    stare_ids = set(stare_zdj)
    nowe = sum(1 for z in wiersze_zdj if z[0] not in stare_ids)
    try:
        c.execute("DELETE FROM przypisania")
        for zid, oryg_id, status, czas in wiersze_zdj:
            c.execute(
                "INSERT INTO zdjecia (id, oryginal_plik_id, status, utworzono) "
                "VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "oryginal_plik_id=excluded.oryginal_plik_id, "
                "status=excluded.status, scalone_do=NULL",
                (zid, oryg_id, status, czas))
        for stary, docelowy in scalone.items():
            c.execute("UPDATE zdjecia SET status='scalone', scalone_do=?, "
                      "oryginal_plik_id=NULL WHERE id=?", (docelowy, stary))
        for stary in puste:
            c.execute("UPDATE zdjecia SET status='puste', oryginal_plik_id=NULL "
                      "WHERE id=?", (stary,))
        c.executemany(
            "INSERT INTO przypisania (plik_id, zdjecie_id, poziom, dowod, "
            "przez_plik_id, status) VALUES (?,?,?,?,?,?)", wiersze_przyp)
        c.execute("INSERT OR REPLACE INTO meta VALUES ('grupowanie_data', ?)", (teraz,))
        c.execute("INSERT OR REPLACE INTO meta VALUES ('decyzje_zastosowane_do', ?)",
                  (str(max_decyzji),))
        c.commit()
    except Exception as e:
        c.rollback()
        blad(f"Zapis do bazy nie powiódł się, nic nie zmieniono: {e}")

    # --- reports
    raporty = config.katalog_raportow(nazwa)
    os.makedirs(raporty, exist_ok=True)
    sciezka_konf = os.path.join(raporty, "konflikty.csv")
    with open(sciezka_konf, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["zdjecie_id", "plik_id", "zrodlo", "sciezka_wzgl",
                    "kandydaci_zdjecia_id"])
        for k, kl in enumerate(klastry):
            if kl["konflikt"]:
                kand = sorted({id_jednostki[v["key"]] for v in kl["kandydaci"]})
                for j in kl["jednostki"]:
                    for pl in j["pliki"]:
                        z.writerow([f"{idy[k]:06d}", pl["id"], pl["zrodlo_id"],
                                    pl["sciezka"], " ".join(f"{x:06d}" for x in kand)])
    sciezka_p5 = os.path.join(raporty, "kandydaci_p5.csv")
    pary = set()
    for a_j, b_j in p5_pary:
        za, zb = id_jednostki[a_j["key"]], id_jednostki[b_j["key"]]
        if za != zb:
            pary.add((min(za, zb), max(za, zb)))
    with open(sciezka_p5, "w", newline="", encoding="utf-8-sig") as f:
        z = csv.writer(f, delimiter=";")
        z.writerow(["zdjecie_a", "zdjecie_b"])
        for za, zb in sorted(pary):
            z.writerow([f"{za:06d}", f"{zb:06d}"])

    n_zdjec = len(klastry)
    n_konfliktow = sum(1 for kl in klastry if kl["konflikt"])
    wypisz("\n" + "=" * 74)
    wypisz(" GRUPOWANIE ZAKOŃCZONE")
    wypisz("=" * 74)
    wypisz(f"  Zdjęć (numerów ID):               {n_zdjec}")
    wypisz(f"    z kilkoma różnymi zawartościami: {grupy_wielu}")
    wypisz(f"    w konflikcie:                    {n_konfliktow}")
    wypisz(f"  Numery: nowe {nowe}, zachowane {n_zdjec - nowe}, "
          f"scalone {len(scalone)}, puste {len(puste)}")
    wypisz("  Pliki wg roli i poziomu:")
    for klucz in ("oryginal", "P1", "P2", "P3", "P4", "P5", "konflikt", "konflikt (kopie)"):
        if licznik_poziomow[klucz]:
            wypisz(f"    {klucz:18} {licznik_poziomow[klucz]}")
    wypisz(f"    {'razem':18} {sum(licznik_poziomow.values())}")
    wypisz(f"  Niepołączone pary P5 (wykluczone wetem): {len(pary)}")
    wypisz(f"  Ręczne decyzje: łączenia {len(polacz)}, rozdzielenia {len(weta)}, "
          f"oryginały {len(orig_decyzje)}, nieaktualne {nieaktualne}")
    wypisz(f"  Raporty: {sciezka_konf}")
    wypisz(f"           {sciezka_p5}")


if __name__ == "__main__":
    main()