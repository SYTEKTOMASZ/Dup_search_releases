# Dup_search

Wersja: 0.1.0 (beta)

Program w Pythonie porządkujący duże zbiory zdjęć. Wykrywa, które pliki przedstawiają ten sam kadr (nawet w różnych formatach, kopiach i nazwach), nadaje każdemu kadrowi trwały numer ID (6 cyfr), wybiera najlepszy plik jako oryginał i klasyfikuje resztę jako duplikaty według pewności dopasowania. Wynik trafia do osobnego folderu z nowymi nazwami. Pliki źródłowe nigdy nie są kasowane ani modyfikowane.

## Wymagania

- Windows 10/11, konsola `cmd`
- Python 3.10+ (uruchamiany jako `py`)
- SQLite 3.40+ (wbudowany w Pythona)
- ExifTool 13.x — plik `exiftool.exe` obok folderu `exiftool_files/` (pobierz z https://exiftool.org i rozpakuj do folderu programu)

## Struktura

```
menu.py            menu glowne
baza.py            schemat SQLite (wersja 2), polacz, utworz, wersja
config.py          odczyt/zapis/kontrola config.json
nazwy.py           nazwy plikow wynikowych, filtrowanie, kolizje
skan.py            skan folderow zrodlowych (przyrostowy)
hashe.py           SHA-256 (domyslnie tylko powtarzajace sie rozmiary)
exif.py            EXIF przez ExifTool
grupowanie.py      dowody, klastry, numery ID, wybor oryginalu, decyzje
raporty.py         plan nazw i raporty CSV
eksport.py         wykonanie planu: kopiowanie/przenoszenie/dowiazania
decyzje.py         reczne decyzje (P5, konflikty, oryginal)
tmp.py             folder tmp do ogladania spornych grup
wersje.py          migawki bazy, porownanie, przywracanie
zestaw.py          tworzenie zestawu, dodawanie folderow, potok krokow
kontrola_laczen.py diagnostyka polaczen
migracja.py        jednorazowa migracja starej bazy z v1
gui.py             interfejs graficzny (Tkinter)
tests/test_eksport.py  testy syntetyczne eksportu
```

## Szybki start

Graficznie:
```
py gui.py
```

Konsolowo:
```
py menu.py
```

Menu wybiera się numerami, `0` to powrót. Gdy jest dokładnie jeden zestaw, wybiera się sam. Bez zestawów oferuje utworzenie nowego.

Pełna aktualizacja zestawu to potok: `skan.py` -> `hashe.py` -> `exif.py` -> `grupowanie.py` -> `raporty.py`, uruchamiany z menu (11 -> 3 lub 2 -> 4). Przed startem zapisuje migawkę bazy, po zakończeniu pokazuje porównanie zmian.

## Konfiguracja

Każdy zestaw ma folder `zestawy/<nazwa>/` z `config.json` i `zdjecia.db`. Ścieżki bezwzględne są tylko w `config.json`, baza trzyma ścieżki względne. `config.sprawdz(cfg)` zwraca listę błędów i uwag; eksport, skan i potok odmawiają pracy przy błędach.

Kluczowe ustawienia: folder wynikowy `efekt`, folder `tmp`, metoda eksportu (`kopiowanie`/`przenoszenie`/`dowiazania`), zakres duplikatów (`eksport_max_poziom`), czy P5 trafia do folderu (`p5_do_folderu`), ranking formatów (RAW > DNG > TIF > JPG).

## Poziomy dowodów

| Poziom | Folder | Znaczenie |
|---|---|---|
| 0 | `oryginaly` | oryginał |
| P1 | `p1_identyczne` | identyczny hash (pliki naprawdę zbędne) |
| P2 | `p2_ten_sam_raw` | ten sam `RawDataUniqueID` |
| P3 | `p3_numery_aparatu` | zgodny licznik migawki/numer zdjęcia |
| P4 | `p4_czas_i_parametry` | ułamek sekundy lub potwierdzenie ręczne |
| P5 | `p5_do_sprawdzenia` | sama data i model, niepotwierdzone |

Tylko P1 to pliki naprawdę zbędne. P2-P5 to inne wersje tego samego zdjęcia.

## Testy

```
py -m pyflakes *.py
py -m compileall .
py tests\test_eksport.py
```

Testy syntetyczne eksportu (kopiowanie, przenoszenie, zmiana stylu nazw, pliki towarzyszące) leżą w `tests/test_eksport.py`. 

## Uwagi

- Pliki towarzyszące (sidecary XMP oraz pliki robocze Photoshopa `.psd`/`.psb`) o tej samej nazwie bazowej co zdjęcie jadą razem ze zdjęciem, a nie do folderu `inne`. Rozszerzenia sterowane kluczem `rozszerzenia_towarzyszace` w `config.json` (domyślnie `.xmp`, `.psd`, `.psb`).
- Nazwy duplikatów: domyślnie `ID_dupN_...`; można wybrać, żeby prefiks był oryginalną nazwą pliku oryginału (menu: Foldery i ustawienia → 12). Styl nazw (z ID / oryginalna nazwa) i zmiana nazw towarzyszących ustawiane w tym samym menu (10, 11).
- Diagnostyka plików towarzyszących: `py towarzyszace.py --zestaw <nazwa>` (lub menu: Foldery i ustawienia → 9 → 4) pokazuje, do którego zdjęcia pasuje każdy sidecar i które nie mają dopasowania.
- Zakres eksportu: menu Foldery i ustawienia → 8 pokazuje tabelę D/U/X dla każdego poziomu (D = duplikat, U = unikat, X = nie kopiuj) z presetami.
- Folder `v1/` zawiera stare skrypty — nie używać.
- Program nie kasuje plików źródłowych. Przenoszenie przy eksporcie wymaga wpisania `PRZENIES`.
- Eksport niczego nie usuwa w folderze wynikowym; pliki spoza planu są tylko liczone jako "osierocone".

## Licencje i komponenty zewnętrzne

Program Dup_search korzysta z zewnętrznego narzędzia ExifTool (autor Phil Harvey, https://exiftool.org) do odczytu metadanych EXIF. ExifTool jest oprogramowaniem wolnym (licencja Perl: Artistic License / GNU GPL) i może być redystrybuowany. W paczce znajduje się kopia ExifTool (exiftool.exe + folder exiftool_files/); jej pliki, w tym LICENSE i windows_exiftool.txt, nie wolno usuwać ani modyfikować. Szczegóły: plik THIRD_PARTY.txt.

ExifTool można też pobrać samodzielnie z https://exiftool.org i rozpakować do folderu programu.

## Licencja

Dup_search jest darmowy do użytku osobistego i niekomercyjnego. Użycie
komercyjne, redystrybucja i modyfikacja wymagają uprzedniej pisemnej zgody
autora. Szczegóły w pliku `LICENSE`. Komponenty stron trzecich (ExifTool,
Strawberry Perl) zachowują własne licencje (zobacz `THIRD_PARTY.txt`).

## Historia pracy

Projekt rozwijany od 2026. Szczegóły architektury w kodzie i komentarzach.