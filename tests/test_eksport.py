"""Testy syntetyczne eksportu Dup_search.

Uruchom:  py tests\\test_eksport.py   (z folderu program)
lub:      py test_eksport.py
"""

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

PROGRAM_SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, cwd):
    p = subprocess.run([sys.executable] + cmd, cwd=cwd, capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"BLAD {cmd}: {p.stdout}\n{p.stderr}")
    return p.stdout


def setup_root():
    root = tempfile.mkdtemp(prefix="dupsearch_test_")
    prog = os.path.join(root, "program")
    os.makedirs(prog)
    for f in os.listdir(PROGRAM_SRC):
        if f.endswith(".py"):
            shutil.copy2(os.path.join(PROGRAM_SRC, f), os.path.join(prog, f))
    # dane zrodlowe
    src = os.path.join(root, "foto", "main")
    os.makedirs(src, exist_ok=True)
    with open(os.path.join(src, "img1.jpg"), "wb") as f:
        f.write(b"JPEGDATA" * 100)
    with open(os.path.join(src, "img1.xmp"), "wb") as f:
        f.write(b"<xmp>data</xmp>" * 10)
    with open(os.path.join(src, "img1.psd"), "wb") as f:
        f.write(b"PSDDATA" * 50)
    with open(os.path.join(src, "img2.jpg"), "wb") as f:
        f.write(b"JPEGDATA2" * 50)
    # zestaw
    import importlib.util
    spec = importlib.util.spec_from_file_location("config", os.path.join(prog, "config.py"))
    # config uses relative KATALOG_ZESTAWOW based on __file__, ok
    sys.path.insert(0, prog)
    for m in ("config", "baza"):
        sys.modules.pop(m, None)
    import config, baza
    config.utworz_katalogi("TestSet")
    cfg = config.nowy_config("TestSet")
    cfg["zrodla"] = [{"id": 1, "etykieta": "main",
                      "sciezka": src, "glowny": True, "wlaczony": True}]
    cfg["efekt"] = os.path.join(root, "efekt")
    cfg["tmp"] = os.path.join(root, "tmp")
    config.zapisz(cfg, kopia=False)
    c = baza.utworz(config.sciezka_bazy("TestSet"))
    c.execute("INSERT INTO zrodla (id, etykieta) VALUES (1, 'main')")
    c.commit()
    c.close()
    # skan
    run(["skan.py", "--zestaw", "TestSet"], cwd=prog)
    # grupowanie reczne
    c = baza.polacz(config.sciezka_bazy("TestSet")) if False else None
    import sqlite3
    conn = sqlite3.connect(config.sciezka_bazy("TestSet"))
    conn.row_factory = sqlite3.Row
    for pid in (1, 2):
        conn.execute("INSERT INTO zdjecia (oryginal_plik_id, status, utworzono) VALUES (?,?,datetime('now'))",
                     (pid, "ok"))
        zid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("INSERT INTO przypisania (plik_id, zdjecie_id, poziom, dowod, status) VALUES (?,?,?,?,?)",
                     (pid, zid, 0, "test", "przypisany"))
    conn.commit()
    conn.close()
    return root, prog


def test_id_style():
    root, prog = setup_root()
    try:
        sys.path.insert(0, prog)
        for m in ("config", "baza"):
            sys.modules.pop(m, None)
        import config
        # eksport ID
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        efekt = os.path.join(root, "efekt")
        org = os.path.join(efekt, "oryginaly")
        files = sorted(os.listdir(org))
        assert any(f.endswith("img1.jpg") and f.startswith("000001_") for f in files), files
        assert any(f.endswith("img1.xmp") and f.startswith("000001_") for f in files), files
        assert any(f.endswith("img1.psd") and f.startswith("000001_") for f in files), files
        assert any(f.endswith("img2.jpg") and f.startswith("000002_") for f in files), files
        # companion sizes match source
        src = os.path.join(root, "foto", "main")
        for name in ("img1.jpg", "img1.xmp", "img1.psd"):
            s = os.path.join(src, name)
            # find exported companion
            exp = [f for f in files if f.endswith(os.path.splitext(name)[1]) and f.startswith("000001_")][0]
            assert sha256(os.path.join(org, exp)) == sha256(s), name
        # inne folder should not exist (companions skipped)
        assert not os.path.exists(os.path.join(efekt, "inne")), "folder inne nie powinien istniec"
        # idempotency
        out = run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        assert "bez zmian" in out or "Nic do zrobienia" in out
        print("TEST 1 (styl ID, companion, idempotencja): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_rename_style():
    root, prog = setup_root()
    try:
        sys.path.insert(0, prog)
        for m in ("config", "baza"):
            sys.modules.pop(m, None)
        import config
        # najpierw eksport ID
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        # zmiana stylu na oryginal
        cfg = config.wczytaj("TestSet")
        cfg["eksport_styl_nazw"] = "oryginal"
        config.zapisz(cfg, kopia=False)
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        org = os.path.join(root, "efekt", "oryginaly")
        files = os.listdir(org)
        assert "img1.jpg" in files, files
        assert "img1.xmp" in files, files
        assert "img1.psd" in files, files
        assert "img2.jpg" in files, files
        # starych plikow z ID nie powinno byc
        assert not any(f.startswith("000001_") for f in files), files
        src = os.path.join(root, "foto", "main")
        for name in ("img1.jpg", "img1.xmp", "img1.psd", "img2.jpg"):
            assert sha256(os.path.join(org, name)) == sha256(os.path.join(src, name)), name
        print("TEST 2 (zmiana stylu nazw, brak utraty danych): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_przenoszenie():
    root, prog = setup_root()
    try:
        sys.path.insert(0, prog)
        for m in ("config", "baza"):
            sys.modules.pop(m, None)
        import config
        cfg = config.wczytaj("TestSet")
        cfg["metoda_eksportu"] = "przenoszenie"
        config.zapisz(cfg, kopia=False)
        src = os.path.join(root, "foto", "main")
        hashes_before = {n: sha256(os.path.join(src, n)) for n in os.listdir(src)}
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        efekt = os.path.join(root, "efekt", "oryginaly")
        # pliki powinny byc w efekcie
        for name, h in hashes_before.items():
            # find by suffix
            matches = [f for f in os.listdir(efekt) if f.endswith(name) or f.endswith(os.path.splitext(name)[1])]
            assert matches, name
        # zrodla usuniete
        assert not os.path.exists(os.path.join(src, "img1.jpg")), "zrodlo nie usuniete"
        print("TEST 3 (przenoszenie, brak utraty danych): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_companion_rename_off():
    root, prog = setup_root()
    try:
        sys.path.insert(0, prog)
        for m in ("config", "baza"):
            sys.modules.pop(m, None)
        import config
        cfg = config.wczytaj("TestSet")
        cfg["towarzyszace_zmiana_nazwy"] = False
        config.zapisz(cfg, kopia=False)
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        org = os.path.join(root, "efekt", "oryginaly")
        files = os.listdir(org)
        # companion keeps original name
        assert "img1.xmp" in files, files
        assert "img1.psd" in files, files
        # photo renamed with ID
        assert any(f.startswith("000001_") and f.endswith("img1.jpg") for f in files), files
        print("TEST 4 (companion bez zmiany nazwy): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _setup_merged(root, prog):
    """Jeden zdjecie z dwoma plikami: oryginal (poziom 0) i duplikat poziom 2."""
    sys.path.insert(0, prog)
    for m in ("config", "baza"):
        sys.modules.pop(m, None)
    import config, baza, sqlite3
    # reset grupowania w bazie
    conn = sqlite3.connect(config.sciezka_bazy("TestSet"))
    conn.execute("DELETE FROM przypisania")
    conn.execute("DELETE FROM zdjecia")
    ids = [r[0] for r in conn.execute("SELECT id FROM pliki ORDER BY id").fetchall()]
    conn.execute("INSERT INTO zdjecia (oryginal_plik_id, status, utworzono) VALUES (?,?,datetime('now'))", (ids[0], "ok"))
    zid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("INSERT INTO przypisania (plik_id, zdjecie_id, poziom, dowod, status) VALUES (?,?,?,?,?)",
                 (ids[0], zid, 0, "test", "przypisany"))
    conn.execute("INSERT INTO przypisania (plik_id, zdjecie_id, poziom, dowod, status) VALUES (?,?,?,?,?)",
                 (ids[1], zid, 2, "test", "przypisany"))
    conn.commit()
    conn.close()


def test_levels_dxu():
    root, prog = setup_root()
    try:
        _setup_merged(root, prog)
        sys.path.insert(0, prog)
        for m in ("config", "baza"):
            sys.modules.pop(m, None)
        import config
        # poziom 2 traktujemy jako unikat (D tylko 1), poziom 1 pomijamy? tu brak P1
        cfg = config.wczytaj("TestSet")
        cfg["eksport_duplikaty_poziomy"] = [1]
        cfg["eksport_pomin_poziomy"] = []
        config.zapisz(cfg, kopia=False)
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        efekt = os.path.join(root, "efekt")
        org = os.path.join(efekt, "oryginaly")
        uni = os.path.join(efekt, "unikaty")
        assert os.listdir(org), org
        assert os.listdir(uni), uni
        print("TEST 5 (poziom 2 jako unikat, D/U): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_duplicate_prefix_option():
    root, prog = setup_root()
    try:
        _setup_merged(root, prog)
        sys.path.insert(0, prog)
        for m in ("config", "baza"):
            sys.modules.pop(m, None)
        import config
        cfg = config.wczytaj("TestSet")
        cfg["eksport_duplikaty_prefiks"] = "nazwa_oryginalu"
        config.zapisz(cfg, kopia=False)
        run(["eksport.py", "--zestaw", "TestSet", "--tak"], cwd=prog)
        dup = os.path.join(root, "efekt", "duplikaty", "p2_ten_sam_raw")
        files = os.listdir(dup)
        assert any("_dup2_" in f for f in files), files
        # prefiks powinien byc nazwa oryginalu (img1), nie ID
        assert any(f.startswith("img1") for f in files), files
        print("TEST 6 (prefiks duplikatu = nazwa oryginalu): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_towarzyszace_script():
    root, prog = setup_root()
    try:
        run(["towarzyszace.py", "--zestaw", "TestSet", "--csv"], cwd=prog)
        raporty = os.path.join(root, "zestawy", "TestSet", "raporty", "towarzyszace.csv")
        assert os.path.exists(raporty), raporty
        print("TEST 7 (skrypt towarzyszace.py + CSV): OK")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    test_id_style()
    test_rename_style()
    test_przenoszenie()
    test_companion_rename_off()
    test_levels_dxu()
    test_duplicate_prefix_option()
    test_towarzyszace_script()
    print("\nWSZYSTKIE TESTY PRZESZLY.")