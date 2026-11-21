import json
import os
import shutil
from datetime import datetime

# Program and dataset folders. Datasets are located next to the program folder.
KATALOG_PROGRAMU = os.path.dirname(os.path.abspath(__file__))
KATALOG_ZESTAWOW = os.path.join(os.path.dirname(KATALOG_PROGRAMU), "zestawy")

METODY_EKSPORTU = ("kopiowanie", "przenoszenie", "dowiazania")

DOMYSLNE = {
    "nazwa": "",
    # list of source folders: id, label, path, main, enabled
    "zrodla": [],
    "efekt": "",
    "tmp": "",
    # 1 no copying, 2 files, 3 JPG previews, 4 files and previews
    "tryb_tmp": 1,
    "czyszczenie_tmp": False,
    "exiftool": "exiftool.exe",
    "metoda_eksportu": "kopiowanie",
    "najnizszy_poziom_auto": 4,
    # True: unconfirmed P5 matches go to the p5 folder until a decision is made
    "p5_do_folderu": True,
    # export range: files from levels up to this number are duplicates (folder pN),
    # files from higher levels are exported as unique (separate versions)
    "eksport_max_poziom": 5,
    # which levels are treated as duplicates (folder pN). The remaining (non-skipped)
    # levels go to 'unikaty'. Empty list = all levels as unique.
    "eksport_duplikaty_poziomy": [1, 2, 3, 4, 5],
    # duplicate levels that are not copied at all (for example [1])
    "eksport_pomin_poziomy": [],
    "eksport_inne": True,
    "wersje_bazy_max": 30,
    "ranking_formatow": [
        [".nef", ".arw", ".rw2", ".cr2", ".cr3", ".orf", ".raf"],
        [".dng"],
        [".tif", ".tiff"],
        [".jpg", ".jpeg"],
    ],
    "ignoruj_wzorce": ["._*", ".DS_Store", "Thumbs.db", "desktop.ini"],
    # files with these extensions are photos, the rest go to the 'inne' table
    "rozszerzenia_zdjec": [".jpg", ".jpeg", ".tif", ".tiff", ".dng", ".nef", ".arw",
                           ".rw2", ".cr2", ".cr3", ".orf", ".raf", ".png", ".heic"],
    # extensions of accompanying files (XMP sidecars and similar) that should
    # travel together with the photo of the same base name, instead of going to 'inne'
    "rozszerzenia_towarzyszace": [".xmp", ".psd", ".psb"],
    # file naming style in export: "id" (ID number, as before) or "oryginal"
    # (original file name preserved, without ID number)
    "eksport_styl_nazw": "id",
    # duplicate name prefix: "id" (photo ID number, default) or
    # "nazwa_oryginalu" (original file name of the original instead of the ID number)
    "eksport_duplikaty_prefiks": "id",
    # whether accompanying files are renamed together with the photo (True) or
    # keep their original name, sitting next to the photo (False)
    "towarzyszace_zmiana_nazwy": True,
}


# ------------------------------------------------------------ dataset paths

def katalog_zestawu(nazwa):
    return os.path.join(KATALOG_ZESTAWOW, nazwa)


def sciezka_configu(nazwa):
    return os.path.join(katalog_zestawu(nazwa), "config.json")


def sciezka_bazy(nazwa):
    return os.path.join(katalog_zestawu(nazwa), "zdjecia.db")


def katalog_raportow(nazwa):
    return os.path.join(katalog_zestawu(nazwa), "raporty")


def lista_zestawow():
    if not os.path.isdir(KATALOG_ZESTAWOW):
        return []
    return sorted(d for d in os.listdir(KATALOG_ZESTAWOW)
                  if os.path.exists(sciezka_configu(d)))


def utworz_katalogi(nazwa):
    for podfolder in ("", "raporty", "plany", "kopie"):
        os.makedirs(os.path.join(katalog_zestawu(nazwa), podfolder), exist_ok=True)


# ------------------------------------------------------- reading and writing config

def nowy_config(nazwa):
    cfg = json.loads(json.dumps(DOMYSLNE))
    cfg["nazwa"] = nazwa
    return cfg


def wczytaj(nazwa):
    with open(sciezka_configu(nazwa), encoding="utf-8") as f:
        wczytany = json.load(f)
    cfg = nowy_config(nazwa)
    cfg.update(wczytany)
    return cfg


def zapisz(cfg, kopia=True):
    """Saves config.json. The previous version goes to the 'kopie' folder."""
    nazwa = cfg["nazwa"]
    utworz_katalogi(nazwa)
    plik = sciezka_configu(nazwa)
    if kopia and os.path.exists(plik):
        cel = os.path.join(katalog_zestawu(nazwa), "kopie",
                           datetime.now().strftime("config_%Y%m%d_%H%M%S.json"))
        shutil.copy2(plik, cel)
    with open(plik, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------- helper paths

def _norm(sciezka):
    return os.path.normcase(os.path.abspath(sciezka))


def wewnatrz(sciezka, katalog):
    """True when sciezka lies inside katalog or equals it."""
    a, b = _norm(sciezka), _norm(katalog)
    try:
        return os.path.commonpath([a, b]) == b
    except ValueError:  # different drives
        return False


def domyslny_tmp(efekt):
    efekt = os.path.abspath(efekt.rstrip("\\/"))
    return os.path.join(os.path.dirname(efekt), "tmp")


def zrodlo_glowne(cfg):
    for z in cfg["zrodla"]:
        if z.get("glowny"):
            return z
    return None


def sciezka_zrodla(cfg, zrodlo_id):
    for z in cfg["zrodla"]:
        if z["id"] == zrodlo_id:
            return z["sciezka"]
    return None


def sciezka_pliku(cfg, zrodlo_id, sciezka_wzgl):
    return os.path.join(sciezka_zrodla(cfg, zrodlo_id), sciezka_wzgl)


def poziomy_duplikatow(cfg):
    """Set of levels (1-5) treated as duplicates (folder pN)."""
    wartosc = cfg.get("eksport_duplikaty_poziomy")
    if wartosc is None:
        maks = min(max(int(cfg.get("eksport_max_poziom", 5)), 1), 5)
        return set(range(1, maks + 1))
    return {int(p) for p in wartosc if str(p).isdigit() and 1 <= int(p) <= 5}


def exiftool_sciezka(cfg):
    """Returns the path to ExifTool or None if not found."""
    wartosc = cfg.get("exiftool") or "exiftool.exe"
    if os.path.isabs(wartosc):
        return wartosc if os.path.exists(wartosc) else None
    obok_programu = os.path.join(KATALOG_PROGRAMU, wartosc)
    if os.path.exists(obok_programu):
        return obok_programu
    return shutil.which(wartosc)


# ------------------------------------------------------------------- validation

def sprawdz(cfg):
    """Returns a list of (level, message). Level: 'BŁĄD' or 'UWAGA'."""
    wyniki = []

    def blad(t):
        wyniki.append(("BŁĄD", t))

    def uwaga(t):
        wyniki.append(("UWAGA", t))

    zrodla = cfg["zrodla"]
    if not zrodla:
        blad("Brak folderów źródłowych.")
    if sum(1 for z in zrodla if z.get("glowny")) != 1:
        blad("Musi być dokładnie jeden folder główny.")
    numery = [z["id"] for z in zrodla]
    if len(numery) != len(set(numery)):
        blad("Numery folderów źródłowych się powtarzają.")

    for z in zrodla:
        if not os.path.isabs(z["sciezka"]):
            blad(f"Ścieżka folderu źródłowego {z['id']} nie jest bezwzględna: "
                 f"{z['sciezka']} (musi zaczynać się od litery dysku, na przykład E:\\...).")
    for z in zrodla:
        if z.get("wlaczony", True) and not os.path.isdir(z["sciezka"]):
            uwaga(f"Folder źródłowy {z['id']} ({z['etykieta']}) nie jest dostępny: "
                  f"{z['sciezka']} (dysk odłączony?).")

    for i, a in enumerate(zrodla):
        for b in zrodla[i + 1:]:
            if wewnatrz(a["sciezka"], b["sciezka"]) or wewnatrz(b["sciezka"], a["sciezka"]):
                blad(f"Foldery źródłowe {a['id']} i {b['id']} zawierają się nawzajem.")

    for nazwa_klucza in ("efekt", "tmp"):
        sciezka = cfg.get(nazwa_klucza)
        if not sciezka:
            uwaga(f"Nie ustawiono folderu '{nazwa_klucza}'.")
            continue
        if not os.path.isabs(sciezka):
            blad(f"Folder '{nazwa_klucza}' nie ma ścieżki bezwzględnej: {sciezka} "
                 "(musi zaczynać się od litery dysku, na przykład E:\\...).")
            continue
        for z in zrodla:
            if wewnatrz(sciezka, z["sciezka"]):
                blad(f"Folder '{nazwa_klucza}' leży wewnątrz folderu źródłowego {z['id']}.")
            if wewnatrz(z["sciezka"], sciezka):
                blad(f"Folder źródłowy {z['id']} leży wewnątrz folderu '{nazwa_klucza}'.")

    if cfg.get("efekt") and cfg.get("tmp"):
        if wewnatrz(cfg["tmp"], cfg["efekt"]) or wewnatrz(cfg["efekt"], cfg["tmp"]):
            blad("Foldery 'efekt' i 'tmp' nie mogą się zawierać nawzajem.")

    if cfg.get("metoda_eksportu") not in METODY_EKSPORTU:
        blad(f"Nieznana metoda eksportu: {cfg.get('metoda_eksportu')}.")
    if cfg.get("tryb_tmp") not in (1, 2, 3, 4):
        blad("Tryb tmp musi mieć wartość 1, 2, 3 albo 4.")
    if exiftool_sciezka(cfg) is None:
        uwaga("Nie znaleziono ExifTool. Skopiuj exiftool.exe i folder exiftool_files "
              "do folderu programu albo wpisz ścieżkę w ustawieniach.")
    return wyniki
