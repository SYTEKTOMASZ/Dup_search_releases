import sqlite3

WERSJA_SCHEMATU = 2

SCHEMAT = """
CREATE TABLE IF NOT EXISTS meta (
    klucz TEXT PRIMARY KEY,
    wartosc TEXT
);

-- Source folder numbers. Absolute paths are in config.json.
CREATE TABLE IF NOT EXISTS zrodla (
    id INTEGER PRIMARY KEY,
    etykieta TEXT NOT NULL
);

-- Every scanned file. Path is relative to the source folder.
CREATE TABLE IF NOT EXISTS pliki (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zrodlo_id INTEGER NOT NULL REFERENCES zrodla(id),
    sciezka_wzgl TEXT NOT NULL,
    folder_wzgl TEXT NOT NULL,
    nazwa TEXT NOT NULL,
    rozszerzenie TEXT,
    rozmiar INTEGER,
    data_mod TEXT,
    data_utw TEXT,
    hash TEXT,
    UNIQUE (zrodlo_id, sciezka_wzgl)
);
CREATE INDEX IF NOT EXISTS idx_pliki_rozmiar ON pliki(rozmiar);
CREATE INDEX IF NOT EXISTS idx_pliki_hash ON pliki(hash);

-- Files outside the photo extension list (videos, auxiliary files). No ID numbers.
CREATE TABLE IF NOT EXISTS inne (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zrodlo_id INTEGER NOT NULL REFERENCES zrodla(id),
    sciezka_wzgl TEXT NOT NULL,
    folder_wzgl TEXT NOT NULL,
    nazwa TEXT NOT NULL,
    rozszerzenie TEXT,
    rozmiar INTEGER,
    data_mod TEXT,
    UNIQUE (zrodlo_id, sciezka_wzgl)
);

CREATE TABLE IF NOT EXISTS exif (
    plik_id INTEGER PRIMARY KEY REFERENCES pliki(id),
    data TEXT,
    subsek TEXT,
    marka TEXT,
    model TEXT,
    numer_seryjny TEXT,
    licznik_migawki TEXT,
    numer_zdjecia TEXT,
    unikalne_id TEXT,
    oryg_nazwa_raw TEXT,
    raw_uid TEXT,
    czas_ekspozycji TEXT,
    iso TEXT,
    przyslona TEXT,
    ogniskowa TEXT
);

-- One photo (one frame). The id number is permanent and is the ID number in names.
CREATE TABLE IF NOT EXISTS zdjecia (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    oryginal_plik_id INTEGER REFERENCES pliki(id),
    status TEXT NOT NULL DEFAULT 'ok',
    scalone_do INTEGER REFERENCES zdjecia(id),
    utworzono TEXT
);

-- Which file belongs to which photo and why.
CREATE TABLE IF NOT EXISTS przypisania (
    plik_id INTEGER PRIMARY KEY REFERENCES pliki(id),
    zdjecie_id INTEGER NOT NULL REFERENCES zdjecia(id),
    poziom INTEGER,
    dowod TEXT,
    przez_plik_id INTEGER REFERENCES pliki(id),
    status TEXT NOT NULL DEFAULT 'przypisany'
);

-- Manual decisions. They take precedence over the algorithm.
CREATE TABLE IF NOT EXISTS decyzje (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zdjecie_id INTEGER,
    plik_id INTEGER,
    typ TEXT NOT NULL,
    wartosc TEXT,
    data TEXT
);

-- State of the last export (for comparison on the next one).
CREATE TABLE IF NOT EXISTS eksport (
    plik_id INTEGER PRIMARY KEY REFERENCES pliki(id),
    sciezka_docelowa TEXT,
    zdjecie_id INTEGER,
    rola TEXT,
    poziom INTEGER,
    data TEXT
);

CREATE TABLE IF NOT EXISTS zatwierdzenia (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT,
    opis TEXT
);
"""


def utworz(sciezka):
    """Creates a new database with the schema and returns a connection."""
    polaczenie = sqlite3.connect(sciezka)
    polaczenie.executescript(SCHEMAT)
    polaczenie.execute("INSERT OR REPLACE INTO meta VALUES ('wersja_schematu', ?)",
                       (str(WERSJA_SCHEMATU),))
    polaczenie.commit()
    return polaczenie


def polacz(sciezka):
    """Opens an existing database and completes the schema with newer tables."""
    polaczenie = sqlite3.connect(sciezka)
    polaczenie.row_factory = sqlite3.Row
    polaczenie.executescript(SCHEMAT)  # same CREATE ... IF NOT EXISTS
    if wersja(polaczenie) != WERSJA_SCHEMATU:
        polaczenie.execute("INSERT OR REPLACE INTO meta VALUES ('wersja_schematu', ?)",
                           (str(WERSJA_SCHEMATU),))
        polaczenie.commit()
    return polaczenie


def wersja(polaczenie):
    try:
        wiersz = polaczenie.execute(
            "SELECT wartosc FROM meta WHERE klucz='wersja_schematu'").fetchone()
        return int(wiersz[0]) if wiersz else None
    except sqlite3.Error:
        return None
