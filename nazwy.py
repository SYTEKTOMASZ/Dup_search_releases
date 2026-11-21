import hashlib
import os
import re

# Characters forbidden in Windows file names and control characters.
ZABRONIONE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
LIMIT_SCIEZKI = 240    # margin below 260
LIMIT_ELEMENTU = 255

PODFOLDERY_POZIOMOW = {
    1: "p1_identyczne",
    2: "p2_ten_sam_raw",
    3: "p3_numery_aparatu",
    4: "p4_czas_i_parametry",
    5: "p5_do_sprawdzenia",
}


def czysc(tekst):
    """Replaces forbidden characters with '_' and removes trailing dots and spaces."""
    wynik = ZABRONIONE.sub("_", tekst).rstrip(" .")
    return wynik or "_"


def nazwa_folderu(folder_wzgl, etykieta_zrodla):
    """Last segment of the relative path. For a file in the root, the source label."""
    czlony = [c for c in re.split(r"[\\/]", folder_wzgl or "") if c]
    return czlony[-1] if czlony else etykieta_zrodla


def zloz_nazwe(prefiks, folder, nazwa, limit):
    """Builds '<prefiks>_<folder>_<nazwa>'. Returns (name, was_shortened).
    On exceeding the limit, shortens the folder first, then the file name.
    Prefix and extension are kept, and a short suffix (~a3f9) is appended
    to the file name to avoid collisions."""
    folder_c, nazwa_c = czysc(folder), czysc(nazwa)
    pelna = f"{prefiks}_{folder_c}_{nazwa_c}"
    if len(pelna) <= limit:
        return pelna, False

    baza, rozszerzenie = os.path.splitext(nazwa_c)
    skrot = "~" + hashlib.sha1(f"{folder}/{nazwa}".encode("utf-8")).hexdigest()[:4]
    stale = len(prefiks) + 2 + len(skrot) + len(rozszerzenie)
    nadmiar = stale + len(folder_c) + len(baza) - limit

    ciecie_folderu = min(nadmiar, max(0, len(folder_c) - 12))
    if ciecie_folderu > 0:
        folder_c = folder_c[:len(folder_c) - ciecie_folderu]
        nadmiar -= ciecie_folderu
    if nadmiar > 0:
        baza = baza[:max(1, len(baza) - nadmiar)]
    folder_c = folder_c.rstrip(" .") or "_"
    baza = baza.rstrip(" .") or "_"
    return f"{prefiks}_{folder_c}_{baza}{skrot}{rozszerzenie}", True


def zloz_nazwe_oryginal(nazwa, limit):
    """Preserves the original file name (without ID number and folder). Returns (name, was_shortened)."""
    nazwa_c = czysc(nazwa)
    if len(nazwa_c) <= limit:
        return nazwa_c, False
    baza, rozszerzenie = os.path.splitext(nazwa_c)
    baza = baza[:max(1, limit - len(rozszerzenie))]
    baza = baza.rstrip(" .") or "_"
    return baza + rozszerzenie, True


def zloz_nazwe_inne(folder, nazwa, limit):
    """Name '<folder>_<nazwa>' for files outside the photo database (without ID number)."""
    wynik, skrocona = zloz_nazwe("X", folder, nazwa, limit + 2)
    return wynik[2:], skrocona


def limit_nazwy(efekt, podfolder):
    """How many characters a file name may have in a given target folder."""
    katalog = os.path.join(efekt, podfolder)
    dostepne = LIMIT_SCIEZKI - len(katalog) - 1
    return min(LIMIT_ELEMENTU, max(dostepne, 40))


def unikalna(podfolder, nazwa, uzyte):
    """Appends _2, _3 ... on name collisions (case-insensitive).
    Returns (name, was_changed)."""
    baza, rozszerzenie = os.path.splitext(nazwa)
    kandydat, k = nazwa, 1
    while (podfolder.lower(), kandydat.lower()) in uzyte:
        k += 1
        kandydat = f"{baza}_{k}{rozszerzenie}"
    uzyte.add((podfolder.lower(), kandydat.lower()))
    return kandydat, k > 1
