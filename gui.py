"""Graphical interface (Tkinter) for Dup_search.

Run:  py gui.py
Requires only the Python standard library.
"""

import os
import platform
import queue
import random
import shutil
import sqlite3
import subprocess
import sys
import threading
import tkinter as tk
from collections import Counter
from datetime import datetime
from tkinter import ttk, scrolledtext, messagebox, filedialog, simpledialog

import baza
import config
import jezyk
import menu
import wersje
import zestaw
from jezyk import t, tl

PROGRAM = config.KATALOG_PROGRAMU


class Aplikacja(tk.Tk):
    def __init__(self):
        jezyk.ustaw(config.wczytaj_jezyk())
        super().__init__()
        self.title(t("Dup_search - szukanie duplikatow zdjec"))
        self.geometry("980x720")

        self.zestaw_var = tk.StringVar()
        self.zestawy = config.lista_zestawow()
        self.zestaw_var.set(self.zestawy[0] if self.zestawy else "")

        self.kolejka = queue.Queue()
        self.watek = None

        self._zbuduj()
        self.zestaw_var.trace_add("write", lambda *a: self._na_zmiane_zestaw())
        self.after(100, self._odswiez_log)

    # ------------------------- window construction -------------------------
    def _przebuduj(self):
        """Rebuild the window after a language change."""
        for widget in self.winfo_children():
            widget.destroy()
        self._zbuduj()

    def _zbuduj(self):
        gora = ttk.Frame(self)
        gora.pack(fill="x", padx=8, pady=6)
        ttk.Label(gora, text=t("Zestaw:")).pack(side="left")
        self.combo = ttk.Combobox(gora, textvariable=self.zestaw_var,
                                  values=self.zestawy, state="readonly", width=20)
        self.combo.pack(side="left", padx=6)
        ttk.Button(gora, text=t("Odswiez"), command=self._odswiez_zestawy).pack(side="left")
        ttk.Button(gora, text=t("Zestawy (konsola)"), command=lambda: self._uruchom_konsola("menu.py", None)).pack(side="left", padx=6)
        ttk.Button(gora, text=t("Nowy zestaw"), command=self._nowy_zestaw).pack(side="left", padx=6)
        ttk.Button(gora, text=t("Dodaj folder"), command=self._dodaj_folder).pack(side="left", padx=6)
        ttk.Button(gora, text=t("Szczegoly"), command=self._szczegoly_zestawu).pack(side="left", padx=6)
        ttk.Button(gora, text=t("Wersje bazy"), command=self._wersje_bazy).pack(side="left", padx=6)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=6)

        self._zakladka_glowna()
        self._zakladka_podglad()
        self._zakladka_ustawienia()
        self._zakladka_zakres()

        # log
        ramka_log = ttk.LabelFrame(self, text=t("Wynik / log"))
        ramka_log.pack(fill="both", expand=True, padx=8, pady=6)
        self.log = scrolledtext.ScrolledText(ramka_log, height=14, state="disabled")
        self.log.pack(fill="both", expand=True)

        dol = ttk.Frame(self)
        dol.pack(fill="x", padx=8, pady=6)
        self.pasek = ttk.Label(dol, text=t("Gotowe."))
        self.pasek.pack(side="left")
        ttk.Button(dol, text=t("Wyczysc log"), command=self._wyczysc_log).pack(side="right")

    def _zakladka_glowna(self):
        ramka = ttk.Frame(self.notebook)
        self.notebook.add(ramka, text=t("Glowna"))

        grupy = [
            ("Aktualizacja bazy", [
                ("Skan", ["skan.py", "--zestaw", self._zestaw]),
                ("Skan ostrozny", ["skan.py", "--zestaw", self._zestaw, "--ostroznie"]),
                ("Hashe (brakujace)", ["hashe.py", "--zestaw", self._zestaw]),
                ("Hashe (wszystkie)", ["hashe.py", "--zestaw", self._zestaw, "--wszystkie"]),
                ("Hashe od nowa (folder)", None),
                ("Hashe weryfikuj", None),
                ("EXIF", ["exif.py", "--zestaw", self._zestaw]),
                ("Wszystko po kolei", None),
            ]),
            ("Grupowanie i raporty", [
                ("Grupowanie", ["grupowanie.py", "--zestaw", self._zestaw]),
                ("Raporty CSV", ["raporty.py", "--zestaw", self._zestaw]),
                ("Kontrola polaczen", ["kontrola_laczen.py", "--zestaw", self._zestaw]),
            ]),
            ("Eksport", [
                ("Plan", ["eksport.py", "--zestaw", self._zestaw, "--tylko-plan"]),
                ("Wykonaj", None),
                ("Kontrola", ["eksport.py", "--zestaw", self._zestaw, "--kontrola"]),
            ]),
            ("Inne", [
                ("Decyzje (konsola)", None),
                ("Diagnostyka towarzyszacych", ["towarzyszace.py", "--zestaw", self._zestaw]),
                ("Sprawdz srodowisko", None),
                ("Gdzie co jest", None),
            ]),
        ]

        for tytul, pozycje in grupy:
            rf = ttk.LabelFrame(ramka, text=t(tytul))
            rf.pack(fill="x", padx=6, pady=4)
            for i, (nazwa, args) in enumerate(pozycje):
                if args is None:
                    if nazwa == "Wszystko po kolei":
                        cmd = self._uruchom_potok
                    elif nazwa == "Hashe od nowa (folder)":
                        cmd = self._hashe_od_nowa
                    elif nazwa == "Hashe weryfikuj":
                        cmd = self._hashe_weryfikuj
                    elif nazwa == "Wykonaj":
                        cmd = self._eksport_wykonaj
                    elif nazwa == "Decyzje (konsola)":
                        cmd = lambda: self._uruchom_konsola("decyzje.py", self._zestaw())
                    elif nazwa == "Sprawdz srodowisko":
                        cmd = self._sprawdz_srodowisko
                    elif nazwa == "Gdzie co jest":
                        cmd = self._gdzie_co_jest
                    else:
                        cmd = lambda: None
                else:
                    a = list(args)
                    cmd = (lambda a=a: self._uruchom(a))
                ttk.Button(rf, text=t(nazwa), command=cmd).grid(
                    row=i // 4, column=i % 4, sticky="w", padx=4, pady=4)

    def _zakladka_podglad(self):
        ramka = ttk.Frame(self.notebook)
        self.notebook.add(ramka, text=t("Podglad"))

        gora = ttk.Frame(ramka)
        gora.pack(fill="x", padx=6, pady=6)
        ttk.Label(gora, text=t("Rodzaj podgladu:")).pack(side="left")
        self.podglad_rodzaj = tk.StringVar(value=t("Stan ogolny"))
        combo = ttk.Combobox(gora, textvariable=self.podglad_rodzaj, state="readonly", width=26,
                             values=[t(x) for x in ("Stan ogolny", "Pliki i rozszerzenia",
                                                    "Zdjecia i poziomy", "Rozklad wielkosci",
                                                    "Decyzje", "Stan eksportu")])
        combo.pack(side="left", padx=6)
        combo.bind("<<ComboboxSelected>>", lambda e: self._odswiez_podglad())
        ttk.Button(gora, text=t("Odswiez podglad"), command=self._odswiez_podglad).pack(side="left", padx=6)

        self.podglad_text = scrolledtext.ScrolledText(ramka, height=20, state="disabled")
        self.podglad_text.pack(fill="both", expand=True, padx=6, pady=6)
        self._odswiez_podglad(cicho=True)

    def _zakladka_ustawienia(self):
        ramka = ttk.Frame(self.notebook)
        self.notebook.add(ramka, text=t("Ustawienia"))
        try:
            cfg = config.wczytaj(self._zestaw())
        except Exception as e:
            ttk.Label(ramka, text=t(f"Blad odczytu configu: {e}")).pack()
            return

        ttk.Label(ramka, text=t("Folder wynikowy (efekt):")).grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.efekt_var = tk.StringVar(value=cfg.get("efekt", ""))
        ttk.Entry(ramka, textvariable=self.efekt_var, width=60).grid(row=0, column=1, padx=6, pady=4)

        ttk.Label(ramka, text=t("Folder tmp:")).grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.tmp_var = tk.StringVar(value=cfg.get("tmp", ""))
        ttk.Entry(ramka, textvariable=self.tmp_var, width=60).grid(row=1, column=1, padx=6, pady=4)

        ttk.Label(ramka, text=t("Metoda eksportu:")).grid(row=2, column=0, sticky="w", padx=6, pady=4)
        self.metoda_var = tk.StringVar(value=cfg.get("metoda_eksportu", "kopiowanie"))
        ttk.Combobox(ramka, textvariable=self.metoda_var,
                     values=["kopiowanie", "przenoszenie", "dowiazania"], state="readonly").grid(row=2, column=1, sticky="w", padx=6, pady=4)

        ttk.Label(ramka, text=t("Styl nazw:")).grid(row=3, column=0, sticky="w", padx=6, pady=4)
        self.styl_var = tk.StringVar(value=cfg.get("eksport_styl_nazw", "id"))
        ttk.Combobox(ramka, textvariable=self.styl_var, values=["id", "oryginal"], state="readonly").grid(row=3, column=1, sticky="w", padx=6, pady=4)

        ttk.Label(ramka, text=t("Prefiks duplikatow:")).grid(row=4, column=0, sticky="w", padx=6, pady=4)
        self.prefiks_var = tk.StringVar(value=cfg.get("eksport_duplikaty_prefiks", "id"))
        ttk.Combobox(ramka, textvariable=self.prefiks_var, values=["id", "nazwa_oryginalu"], state="readonly").grid(row=4, column=1, sticky="w", padx=6, pady=4)

        self.tow_var = tk.BooleanVar(value=bool(cfg.get("rozszerzenia_towarzyszace")))
        ttk.Checkbutton(ramka, text=t("Pliki towarzyszace wlaczone"), variable=self.tow_var).grid(row=5, column=0, columnspan=2, sticky="w", padx=6, pady=4)

        ttk.Label(ramka, text=t("Rozszerzenia towarzyszace (oddziel przecinkami):")).grid(row=6, column=0, sticky="w", padx=6, pady=4)
        self.tow_ext_var = tk.StringVar(value=", ".join(cfg.get("rozszerzenia_towarzyszace") or []))
        ttk.Entry(ramka, textvariable=self.tow_ext_var, width=60).grid(row=6, column=1, padx=6, pady=4)

        ttk.Label(ramka, text=t("Zmiana nazw towarzyszacych:")).grid(row=7, column=0, sticky="w", padx=6, pady=4)
        self.tow_zmiana_var = tk.BooleanVar(value=bool(cfg.get("towarzyszace_zmiana_nazwy", True)))
        ttk.Checkbutton(ramka, text=t("tak"), variable=self.tow_zmiana_var).grid(row=7, column=1, sticky="w", padx=6, pady=4)

        ttk.Label(ramka, text=t("ExifTool:")).grid(row=8, column=0, sticky="w", padx=6, pady=4)
        self.exiftool_var = tk.StringVar(value=cfg.get("exiftool", "exiftool.exe"))
        ttk.Entry(ramka, textvariable=self.exiftool_var, width=60).grid(row=8, column=1, padx=6, pady=4)

        ttk.Label(ramka, text=t("Tryb tmp (1-4):")).grid(row=9, column=0, sticky="w", padx=6, pady=4)
        self.tryb_tmp_var = tk.StringVar(value=str(cfg.get("tryb_tmp", 1)))
        ttk.Combobox(ramka, textvariable=self.tryb_tmp_var, values=["1", "2", "3", "4"], state="readonly").grid(row=9, column=1, sticky="w", padx=6, pady=4)

        self.czysc_tmp_var = tk.BooleanVar(value=bool(cfg.get("czyszczenie_tmp", False)))
        ttk.Checkbutton(ramka, text=t("Czysc tmp po decyzji"), variable=self.czysc_tmp_var).grid(row=10, column=0, columnspan=2, sticky="w", padx=6, pady=4)

        self.p5_var = tk.BooleanVar(value=bool(cfg.get("p5_do_folderu", True)))
        ttk.Checkbutton(ramka, text=t("P5 do folderu p5"), variable=self.p5_var).grid(row=11, column=0, columnspan=2, sticky="w", padx=6, pady=4)

        ttk.Button(ramka, text=t("Zarzadzaj folderami zrodlowymi"), command=self._zarzadzaj_folderami).grid(row=12, column=0, columnspan=2, pady=4)

        ttk.Label(ramka, text=t("Jezyk:")).grid(row=13, column=0, sticky="w", padx=6, pady=4)
        self.jezyk_var = tk.StringVar(value=jezyk.NAZWY_JEZYKOW[jezyk.JEZYK])
        ttk.Combobox(ramka, textvariable=self.jezyk_var,
                     values=[jezyk.NAZWY_JEZYKOW["pl"], jezyk.NAZWY_JEZYKOW["en"]],
                     state="readonly").grid(row=13, column=1, sticky="w", padx=6, pady=4)

        ttk.Button(ramka, text=t("Zapisz ustawienia"), command=self._zapisz_ustawienia).grid(row=14, column=0, columnspan=2, pady=10)

    def _zakladka_zakres(self):
        ramka = ttk.Frame(self.notebook)
        self.notebook.add(ramka, text=t("Zakres eksportu"))
        try:
            cfg = config.wczytaj(self._zestaw())
        except Exception as e:
            ttk.Label(ramka, text=t(f"Blad: {e}")).pack()
            return
        duplikaty = config.poziomy_duplikatow(cfg)
        pomin = set(cfg.get("eksport_pomin_poziomy") or [])
        ttk.Label(ramka, text=t("Stan kazdego poziomu: D = duplikat, U = unikat, X = nie kopiuj")).pack(anchor="w", padx=6, pady=4)
        self.zakres_vars = {}
        for p in range(1, 6):
            if p in pomin:
                stan = "X"
            elif p in duplikaty:
                stan = "D"
            else:
                stan = "U"
            f = ttk.Frame(ramka)
            f.pack(fill="x", padx=6, pady=2)
            ttk.Label(f, text=t(f"P{p}")).pack(side="left", padx=4)
            v = tk.StringVar(value=stan)
            self.zakres_vars[p] = v
            ttk.Combobox(f, textvariable=v, values=["D", "U", "X"], state="readonly", width=5).pack(side="left", padx=4)
        self.inne_var = tk.BooleanVar(value=cfg.get("eksport_inne", True))
        ttk.Checkbutton(ramka, text=t("Kopiuj pliki spoza listy zdjec (inne)"),
                        variable=self.inne_var).pack(anchor="w", padx=6, pady=4)
        ttk.Button(ramka, text=t("Zapisz zakres"), command=self._zapisz_zakres).pack(pady=10)

    # ------------------------- helpers -------------------------
    def _zestaw(self):
        return self.zestaw_var.get()

    def _odswiez_zestawy(self):
        self.zestawy = config.lista_zestawow()
        self.combo["values"] = self.zestawy

    def _log(self, tekst):
        self.log.config(state="normal")
        self.log.insert("end", tekst + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _wyczysc_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    def _pasek(self, tekst):
        self.pasek.config(text=tekst)

    def _uruchom(self, args):
        if self.watek and self.watek.is_alive():
            messagebox.showwarning(t("Zajete"), t("Poczekaj na zakonczenie poprzedniej operacji."))
            return
        a = [str(x) if not callable(x) else x() for x in args]
        self._log(f">>> {' '.join(a)}")
        self._pasek(t("Pracuje..."))

        def worker():
            try:
                p = subprocess.Popen([sys.executable] + a, cwd=PROGRAM,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                for line in p.stdout:
                    self.kolejka.put(line.rstrip())
                p.wait()
                self.kolejka.put(tl(f"--- zakonczono (kod {p.returncode}) ---",
                                    f"--- finished (code {p.returncode}) ---"))
            except Exception as e:
                self.kolejka.put(tl(f"BLAD: {e}", f"ERROR: {e}"))
            finally:
                self.kolejka.put(None)

        self.watek = threading.Thread(target=worker, daemon=True)
        self.watek.start()

    def _odswiez_log(self):
        try:
            while True:
                line = self.kolejka.get_nowait()
                if line is None:
                    self._pasek(t("Gotowe."))
                    self.watek = None
                else:
                    self._log(line)
        except queue.Empty:
            pass
        self.after(100, self._odswiez_log)

    def _uruchom_potok(self):
        nazwa = self._zestaw()
        if not nazwa:
            messagebox.showwarning(t("Uwaga"), t("Wybierz najpierw zestaw."))
            return
        self._uruchom(["zestaw.py", "--zestaw", nazwa, "--potok"])

    def _uruchom_konsola(self, skrypt, zestaw, extra=None):
        extra = extra or []
        args = [sys.executable, os.path.join(PROGRAM, skrypt)]
        if zestaw:
            args += ["--zestaw", zestaw]
        args += extra
        subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_CONSOLE)

    def _zapisz_ustawienia(self):
        try:
            cfg = config.wczytaj(self._zestaw())
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        cfg["efekt"] = self.efekt_var.get()
        cfg["tmp"] = self.tmp_var.get()
        cfg["metoda_eksportu"] = self.metoda_var.get()
        cfg["eksport_styl_nazw"] = self.styl_var.get()
        cfg["eksport_duplikaty_prefiks"] = self.prefiks_var.get()
        cfg["rozszerzenia_towarzyszace"] = [x.strip() for x in self.tow_ext_var.get().split(",") if x.strip()] if self.tow_var.get() else []
        cfg["towarzyszace_zmiana_nazwy"] = bool(self.tow_zmiana_var.get())
        cfg["exiftool"] = self.exiftool_var.get()
        cfg["tryb_tmp"] = int(self.tryb_tmp_var.get())
        cfg["czyszczenie_tmp"] = bool(self.czysc_tmp_var.get())
        cfg["p5_do_folderu"] = bool(self.p5_var.get())
        problemy = [t for poziom, t in config.sprawdz(cfg) if poziom == "BŁĄD"]
        if problemy:
            messagebox.showerror(t("Blad"), t("Ustawienia sa bledne:\n    ") + "\n    ".join(t(p) for p in problemy))
            return
        config.zapisz(cfg)
        nowy_jezyk = "pl" if self.jezyk_var.get() == jezyk.NAZWY_JEZYKOW["pl"] else "en"
        if nowy_jezyk != jezyk.JEZYK:
            config.zapisz_jezyk(nowy_jezyk)
            jezyk.ustaw(nowy_jezyk)
            self._przebuduj()
            messagebox.showinfo(t("OK"), t("Jezyk zostal zmieniony."))
        else:
            messagebox.showinfo(t("OK"), t("Zapisano ustawienia."))

    def _zapisz_zakres(self):
        try:
            cfg = config.wczytaj(self._zestaw())
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        dup = set()
        pomin = set()
        for p, v in self.zakres_vars.items():
            stan = v.get()
            if stan == "D":
                dup.add(p)
            elif stan == "X":
                pomin.add(p)
        cfg["eksport_duplikaty_poziomy"] = sorted(dup)
        cfg["eksport_pomin_poziomy"] = sorted(pomin)
        cfg["eksport_max_poziom"] = max(dup) if dup else 0
        cfg["eksport_inne"] = bool(self.inne_var.get())
        config.zapisz(cfg)
        messagebox.showinfo(t("OK"), t("Zapisano zakres."))

    # ------------------------- refreshing on set change -------------------------

    def _na_zmiane_zestaw(self):
        """On change of the set in the combobox, loads its config and refreshes the fields."""
        if not hasattr(self, "efekt_var"):
            return
        nazwa = self._zestaw()
        if not nazwa:
            return
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            messagebox.showerror(t("Blad"), tl(f"Nie mozna wczytac configu zestawu {nazwa}: {e}",
                            f"Cannot load the set config {nazwa}: {e}"))
            return
        self._ustaw_pola_ustawien(cfg)
        self._ustaw_pola_zakresu(cfg)
        self._odswiez_podglad(cicho=True)

    def _ustaw_pola_ustawien(self, cfg):
        self.efekt_var.set(cfg.get("efekt", ""))
        self.tmp_var.set(cfg.get("tmp", ""))
        self.metoda_var.set(cfg.get("metoda_eksportu", "kopiowanie"))
        self.styl_var.set(cfg.get("eksport_styl_nazw", "id"))
        self.prefiks_var.set(cfg.get("eksport_duplikaty_prefiks", "id"))
        self.tow_var.set(bool(cfg.get("rozszerzenia_towarzyszace")))
        self.tow_ext_var.set(", ".join(cfg.get("rozszerzenia_towarzyszace") or []))
        self.tow_zmiana_var.set(bool(cfg.get("towarzyszace_zmiana_nazwy", True)))
        self.exiftool_var.set(cfg.get("exiftool", "exiftool.exe"))
        self.tryb_tmp_var.set(str(cfg.get("tryb_tmp", 1)))
        self.czysc_tmp_var.set(bool(cfg.get("czyszczenie_tmp", False)))
        self.p5_var.set(bool(cfg.get("p5_do_folderu", True)))

    def _ustaw_pola_zakresu(self, cfg):
        if not hasattr(self, "zakres_vars") or not hasattr(self, "inne_var"):
            return
        duplikaty = config.poziomy_duplikatow(cfg)
        pomin = set(cfg.get("eksport_pomin_poziomy") or [])
        for p, v in self.zakres_vars.items():
            if p in pomin:
                stan = "X"
            elif p in duplikaty:
                stan = "D"
            else:
                stan = "U"
            v.set(stan)
        self.inne_var.set(bool(cfg.get("eksport_inne", True)))

    def _nowy_zestaw(self):
        okno = tk.Toplevel(self)
        okno.title(t("Nowy zestaw"))
        okno.geometry("520x320")
        pola = {}
        def rzad(row, etykieta, domyslna=""):
            ttk.Label(okno, text=t(etykieta)).grid(row=row, column=0, sticky="w", padx=6, pady=4)
            v = tk.StringVar(value=domyslna)
            ttk.Entry(okno, textvariable=v, width=52).grid(row=row, column=1, padx=6, pady=4)
            pola[etykieta] = v
            return v

        rzad(0, "Nazwa zestawu")
        v_root = rzad(1, "Folder ze zdjeciami")
        v_efekt = rzad(2, "Folder wynikowy")
        v_tmp = rzad(3, "Folder tmp")
        ttk.Button(okno, text=t("Przegladaj zdjecia"), command=lambda: v_root.set(filedialog.askdirectory() or v_root.get())).grid(row=1, column=2, padx=4)
        ttk.Button(okno, text=t("Przegladaj wynikowy"), command=lambda: v_efekt.set(filedialog.askdirectory() or v_efekt.get())).grid(row=2, column=2, padx=4)
        ttk.Button(okno, text=t("Przegladaj tmp"), command=lambda: v_tmp.set(filedialog.askdirectory() or v_tmp.get())).grid(row=3, column=2, padx=4)

        def utworz():
            nazwa = pola["Nazwa zestawu"].get().strip()
            root = v_root.get().strip()
            efekt = v_efekt.get().strip() or None
            tmp = v_tmp.get().strip() or None
            if root:
                zajete = zestaw.zestawy_z_folderem(root)
                if zajete:
                    if not messagebox.askyesno(
                            t("Uwaga"),
                            tl(f"Ten folder jest juz zrodlem zestawu: {', '.join(zajete)}.\n"
                               "Utworzyc nowy, niezalezny zestaw mimo to?",
                               f"This folder is already a source of set: {', '.join(zajete)}.\n"
                               "Create a new independent set anyway?")):
                        return
            try:
                zestaw.utworz_zestaw(nazwa, root, efekt, tmp)
            except Exception as e:
                messagebox.showerror(t("Blad"), str(e))
                return
            messagebox.showinfo(t("OK"), tl(f"Utworzono zestaw {nazwa}", f"Created set {nazwa}"))
            okno.destroy()
            self._odswiez_zestawy()
            self.zestaw_var.set(nazwa)

        ttk.Button(okno, text=t("Utworz"), command=utworz).grid(row=5, column=0, columnspan=3, pady=12)

    def _dodaj_folder(self):
        nazwa = self._zestaw()
        if not nazwa:
            return
        sciezka = filedialog.askdirectory(title=t("Folder ze zdjeciami"))
        if not sciezka:
            return
        zajete = [n for n in zestaw.zestawy_z_folderem(sciezka) if n != nazwa]
        if zajete:
            if not messagebox.askyesno(t("Uwaga"), tl(f"Ten folder jest juz zrodlem zestawu: {', '.join(zajete)}.\nDodac mimo to?",
                               f"This folder is already a source of set: {', '.join(zajete)}.\nAdd anyway?")):
                return
        domyslna = zestaw.etykieta_folderu(sciezka)
        etykieta = simpledialog.askstring(t("Etykieta folderu"), t("Etykieta (uzywana w nazwach i raportach):"),
                                          initialvalue=domyslna, parent=self)
        if etykieta is None:
            return
        etykieta = etykieta.strip() or domyslna
        try:
            numer = zestaw.dodaj_zrodlo(nazwa, sciezka, etykieta)
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        if messagebox.askyesno(t("OK"), tl(f"Dodano folder {numer}. Uruchomic aktualizacje teraz?",
                               f"Folder {numer} added. Run the update now?")):
            self._uruchom_konsola("menu.py", nazwa)
        self._odswiez_zestawy()

    # ------------------------- preview -------------------------

    def _odswiez_podglad(self, cicho=False):
        try:
            nazwa = self._zestaw()
            if not nazwa:
                return
            cfg = config.wczytaj(nazwa)
            sciezka = config.sciezka_bazy(nazwa)
            if not os.path.exists(sciezka):
                linie = [f"Zestaw: {nazwa}", "Baza jeszcze nie istnieje. Uruchom skan i potok."]
            else:
                c = baza.polacz(sciezka)
                try:
                    linie = self._podglad_linie(c, cfg, nazwa)
                finally:
                    c.close()
            self.podglad_text.config(state="normal")
            self.podglad_text.delete("1.0", "end")
            self.podglad_text.insert("end", "\n".join(linie))
            self.podglad_text.config(state="disabled")
        except Exception as e:
            if cicho:
                self._log(tl(f"Podglad: {e}", f"Preview: {e}"))
            else:
                messagebox.showerror(t("Blad"), str(e))

    def _podglad_linie(self, c, cfg, nazwa):
        pliki = c.execute("SELECT COUNT(*) FROM pliki").fetchone()[0]
        z_hashem = c.execute("SELECT COUNT(hash) FROM pliki").fetchone()[0]
        exif = c.execute("SELECT COUNT(*) FROM exif").fetchone()[0]
        zdjec = c.execute("SELECT COUNT(*) FROM zdjecia WHERE status IN ('ok','konflikt')").fetchone()[0]
        konf = c.execute("SELECT COUNT(*) FROM zdjecia WHERE status='konflikt'").fetchone()[0]
        dec = c.execute("SELECT COUNT(*) FROM decyzje").fetchone()[0]
        eks = c.execute("SELECT COUNT(*) FROM eksport").fetchone()[0]
        inne = c.execute("SELECT COUNT(*) FROM inne").fetchone()[0]
        p5 = c.execute("SELECT COUNT(*) FROM przypisania WHERE poziom = 5").fetchone()[0]
        od_wiersz = c.execute("SELECT wartosc FROM meta WHERE klucz='decyzje_zastosowane_do'").fetchone()
        od = int(od_wiersz[0]) if od_wiersz and od_wiersz[0] else 0
        nowe_dec = c.execute("SELECT COUNT(*) FROM decyzje WHERE id > ?", (od,)).fetchone()[0]
        data_grup_wiersz = c.execute("SELECT wartosc FROM meta WHERE klucz='grupowanie_data'").fetchone()
        data_grup = data_grup_wiersz[0] if data_grup_wiersz else ""

        linie = []
        linie.append(tl(f"Zestaw: {nazwa}", f"Set: {nazwa}"))
        linie.append(tl(
            f"Pliki w bazie: {pliki}, z hashem: {z_hashem}, EXIF: {exif}, spoza listy zdjec: {inne}",
            f"Files in database: {pliki}, with hash: {z_hashem}, EXIF: {exif}, outside the photo list: {inne}"))
        linie.append(tl(
            f"Zdjecia (ID): {zdjec}, konflikty: {konf}, niepotwierdzone P5 (pliki): {p5}",
            f"Photos (ID): {zdjec}, conflicts: {konf}, unconfirmed P5 (files): {p5}"))
        linie.append(tl(f"Decyzje: {dec}, niezastosowane: {nowe_dec}",
                        f"Decisions: {dec}, not applied: {nowe_dec}"))
        linie.append(tl(f"Ostatnie grupowanie: {data_grup or 'nie wykonano'}",
                        f"Last grouping: {data_grup or 'not run'}"))
        linie.append(tl(f"Eksport: {eks} rekordow", f"Export: {eks} records"))
        zapisane = wersje.lista_wersji(nazwa)
        if zapisane:
            ostatnia = datetime.fromtimestamp(zapisane[0][2]).strftime("%Y-%m-%d %H:%M")
            linie.append(tl(f"Zapisane wersje bazy: {len(zapisane)} (ostatnia {ostatnia})",
                            f"Saved database versions: {len(zapisane)} (latest {ostatnia})"))
        stare = menu.stare_wersje_plikow()
        if stare:
            linie.append(tl(f"[UWAGA] Stare wersje plikow: {', '.join(stare)}",
                            f"[WARNING] Old file versions: {', '.join(stare)}"))
        for poziom, tekst in config.sprawdz(cfg):
            linie.append(f"[{t(poziom)}] {t(tekst)}")

        rodzaj = self.podglad_rodzaj.get() if hasattr(self, "podglad_rodzaj") else t("Stan ogolny")
        if rodzaj == t("Pliki i rozszerzenia"):
            linie += self._podglad_pliki(c)
        elif rodzaj == t("Zdjecia i poziomy"):
            linie += self._podglad_zdjecia(c)
        elif rodzaj == t("Rozklad wielkosci"):
            linie += self._podglad_grupy(c)
        elif rodzaj == t("Decyzje"):
            linie += self._podglad_decyzje(c)
        elif rodzaj == t("Stan eksportu"):
            linie += self._podglad_eksport(c, cfg)
        return linie

    def _podglad_pliki(self, c):
        linie = []
        n, b = c.execute("SELECT COUNT(*), COALESCE(SUM(rozmiar),0) FROM pliki").fetchone()
        linie.append(tl(f"\nPliki: {n}, razem {(b or 0) / 1e9:.1f} GB",
                        f"\nFiles: {n}, total {(b or 0) / 1e9:.1f} GB"))
        for e, k, s in c.execute("SELECT rozszerzenie, COUNT(*), SUM(rozmiar) FROM pliki "
                                 "GROUP BY rozszerzenie ORDER BY 2 DESC"):
            linie.append(tl(f"  {e or '':8} {k:7} plikow {(s or 0) / 1e9:>10.1f} GB",
                            f"  {e or '':8} {k:7} files  {(s or 0) / 1e9:>10.1f} GB"))
        zh, uh = c.execute("SELECT COUNT(hash), COUNT(DISTINCT hash) FROM pliki").fetchone()
        linie.append(tl(f"Z hashem: {zh}, roznych zawartosci wsrod nich: {uh}",
                        f"With hash: {zh}, different contents among them: {uh}"))
        return linie

    def _podglad_zdjecia(self, c):
        linie = [tl("\nPliki wg roli i poziomu:", "\nFiles by role and level:")]
        nazwy = {0: tl("oryginal", "original"), 1: tl("P1 identyczne", "P1 identical"),
                 2: tl("P2 ten sam RAW", "P2 same RAW"), 3: tl("P3 numery aparatu", "P3 camera numbers"),
                 4: tl("P4 czas lub reczne", "P4 time or manual"),
                 5: tl("P5 do sprawdzenia", "P5 to review"), None: tl("konflikt", "conflict")}
        for poziom, k, s in c.execute(
                "SELECT a.poziom, COUNT(*), SUM(p.rozmiar) FROM przypisania a "
                "JOIN pliki p ON p.id = a.plik_id GROUP BY a.poziom ORDER BY a.poziom"):
            linie.append(f"  {nazwy.get(poziom, poziom):20} {k:7} {(s or 0) / 1e9:>10.1f} GB")
        linie.append(tl("Dowody (pliki, ktore nie sa oryginalami):",
                        "Evidence (files that are not originals):"))
        for d, k in c.execute("SELECT dowod, COUNT(*) FROM przypisania WHERE poziom > 1 "
                              "GROUP BY dowod ORDER BY 2 DESC"):
            linie.append(f"  {d or '':20} {k}")
        return linie

    def _podglad_grupy(self, c):
        linie = [tl("\nIle roznych zawartosci ma jedno zdjecie:",
                    "\nHow many different contents one photo has:")]
        zawartosci = Counter()
        for (n,) in c.execute("SELECT COUNT(DISTINCT COALESCE(p.hash, 'id' || p.id)) "
                              "FROM przypisania a JOIN pliki p ON p.id = a.plik_id "
                              "GROUP BY a.zdjecie_id"):
            zawartosci[n] += 1
        for k in sorted(zawartosci):
            linie.append(tl(f"  {k:3} -> {zawartosci[k]} zdjec",
                            f"  {k:3} -> {zawartosci[k]} photos"))
        linie.append(tl("Najwieksze zdjecia wg liczby plikow:",
                        "Largest photos by file count:"))
        for zid, n, nazwa in c.execute(
                "SELECT a.zdjecie_id, COUNT(*), p.nazwa FROM przypisania a "
                "JOIN zdjecia z ON z.id = a.zdjecie_id JOIN pliki p ON p.id = z.oryginal_plik_id "
                "GROUP BY a.zdjecie_id ORDER BY 2 DESC LIMIT 5"):
            linie.append(tl(f"  zdjecie {zid:06d}: {n} plikow, oryginal {nazwa}",
                            f"  photo {zid:06d}: {n} files, original {nazwa}"))
        odzysk = c.execute("SELECT SUM(p.rozmiar) FROM przypisania a "
                           "JOIN pliki p ON p.id = a.plik_id WHERE a.poziom = 1").fetchone()[0]
        linie.append(tl(f"Dokladne kopie (P1) zajmuja razem {(odzysk or 0) / 1e9:.1f} GB.",
                        f"Exact copies (P1) take {(odzysk or 0) / 1e9:.1f} GB in total."))
        return linie

    def _podglad_decyzje(self, c):
        linie = [tl("\nZapisane decyzje:", "\nSaved decisions:")]
        jest = False
        for typ, k in c.execute("SELECT typ, COUNT(*) FROM decyzje GROUP BY typ"):
            linie.append(f"  {typ:10} {k}")
            jest = True
        if not jest:
            linie.append(tl("  brak decyzji", "  no decisions"))
        return linie

    def _podglad_eksport(self, c, cfg):
        linie = []
        n = c.execute("SELECT COUNT(*) FROM eksport").fetchone()[0]
        if not n:
            linie.append(tl("\nEksport jeszcze nie zostal wykonany.",
                            "\nExport has not been run yet."))
            return linie
        ostatnia = c.execute("SELECT MAX(data) FROM eksport").fetchone()[0]
        linie.append(tl(f"\nRekordow eksportu: {n}, ostatnia zmiana: {ostatnia or ''}",
                        f"\nExport records: {n}, last change: {ostatnia or ''}"))
        for rola, k in c.execute("SELECT rola, COUNT(*) FROM eksport GROUP BY rola"):
            linie.append(f"  {rola or '':5} {k}")
        linie.append(tl(f"Folder wynikowy: {cfg.get('efekt')}",
                        f"Output folder: {cfg.get('efekt')}"))
        brak = 0
        for (sciezka,) in c.execute("SELECT sciezka_docelowa FROM eksport ORDER BY RANDOM() LIMIT 300"):
            if not os.path.exists(sciezka):
                brak += 1
        linie.append(tl(f"Probka 300 plikow: brakuje na dysku {brak}. Pelna kontrole robi eksport.py --kontrola.",
                        f"Sample of 300 files: {brak} missing on disk. The full check is done by eksport.py --kontrola."))
        return linie

    # ------------------------- diagnostics -------------------------

    def _sprawdz_srodowisko(self):
        linie = [f"Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, {platform.platform()}"]
        nazwa = self._zestaw()
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            linie.append(tl(f"Blad configu: {e}", f"Config error: {e}"))
            self._log("\n".join(linie))
            return
        exe = config.exiftool_sciezka(cfg)
        if exe:
            try:
                wersja = subprocess.run([exe, "-ver"], capture_output=True, text=True).stdout.strip()
            except OSError:
                wersja = tl("nie uruchamia sie", "does not start")
            linie.append(tl(f"ExifTool: {exe} (wersja {wersja})",
                            f"ExifTool: {exe} (version {wersja})"))
        else:
            linie.append(tl("ExifTool: NIE ZNALEZIONO", "ExifTool: NOT FOUND"))
        for z in cfg["zrodla"]:
            dost = tl("dostepny", "available") if os.path.isdir(z["sciezka"]) else tl("NIEDOSTEPNY", "UNAVAILABLE")
            linie.append(tl(f"Folder {z['id']}: {z['sciezka']} [{dost}]",
                            f"Folder {z['id']}: {z['sciezka']} [{dost}]"))
        rodzic = cfg.get("efekt") or ""
        while rodzic and not os.path.exists(rodzic):
            nowy = os.path.dirname(rodzic)
            if nowy == rodzic:
                break
            rodzic = nowy
        if rodzic and os.path.exists(rodzic):
            linie.append(tl(f"Wolne miejsce przy folderze wynikowym: {shutil.disk_usage(rodzic).free / 1e9:.1f} GB",
                            f"Free space next to the output folder: {shutil.disk_usage(rodzic).free / 1e9:.1f} GB"))
        sciezka = config.sciezka_bazy(nazwa)
        if os.path.exists(sciezka):
            c = baza.polacz(sciezka)
            try:
                wynik = c.execute("PRAGMA quick_check").fetchone()[0]
                linie.append(tl(f"Baza: wersja schematu {baza.wersja(c)}, kontrola spojnosci: {wynik}",
                                f"Database: schema version {baza.wersja(c)}, consistency check: {wynik}"))
            except sqlite3.Error as e:
                linie.append(tl(f"Baza: BLAD {e}", f"Database: ERROR {e}"))
            finally:
                c.close()
        else:
            linie.append(tl("Baza: jeszcze nie istnieje", "Database: does not exist yet"))
        linie.append(tl("Ustawienia:", "Settings:"))
        wyniki = config.sprawdz(cfg)
        if not wyniki:
            linie.append(tl("  wszystko w porzadku", "  everything is fine"))
        for poziom, tekst in wyniki:
            linie.append(f"  [{t(poziom)}] {t(tekst)}")
        linie.append(tl("Pliki programu:", "Program files:"))
        for plik, znacznik in menu.WERSJE_PLIKOW.items():
            p = os.path.join(PROGRAM, plik)
            if not os.path.exists(p):
                linie.append(tl(f"  [BRAK]         {plik}", f"  [MISSING]      {plik}"))
                continue
            with open(p, encoding="utf-8") as f:
                tekst = f.read()
            pierwsza = next((l.strip() for l in tekst.splitlines() if l.strip()), "")
            if pierwsza.lower() in ("python", "py", "```", "```python"):
                linie.append(tl(f"  [BLAD]         {plik}: w pierwszej linijce jest etykieta kodu",
                                f"  [ERROR]        {plik}: the first line is a code fence"))
            elif znacznik not in tekst:
                linie.append(tl(f"  [STARA WERSJA] {plik}", f"  [OLD VERSION]  {plik}"))
            else:
                linie.append(tl(f"  [OK]           {plik} ({len(tekst.splitlines())} linii)",
                                f"  [OK]           {plik} ({len(tekst.splitlines())} lines)"))
        self._log("\n".join(linie))

    def _gdzie_co_jest(self):
        nazwa = self._zestaw()
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        linie = [tl(f"Ustawienia zestawu: {config.sciezka_configu(nazwa)}",
                    f"Set settings: {config.sciezka_configu(nazwa)}")]
        for klucz in ("efekt", "tmp", "exiftool", "metoda_eksportu", "tryb_tmp",
                      "czyszczenie_tmp", "najnizszy_poziom_auto", "p5_do_folderu"):
            linie.append(f"  {klucz:22} = {cfg.get(klucz)}")
        for z in cfg["zrodla"]:
            linie.append(tl(f"  zrodlo {z['id']:<15} = {z['sciezka']}",
                            f"  source {z['id']:<15} = {z['sciezka']}"))
        linie.append(f"  {'ranking_formatow':22} = {cfg['ranking_formatow']}")
        linie.append(f"  {'ignoruj_wzorce':22} = {cfg['ignoruj_wzorce']}")
        linie.append(f"  {'rozszerzenia_zdjec':22} = {cfg['rozszerzenia_zdjec']}")
        linie.append(f"  {'rozszerzenia_towarzyszace':22} = {cfg.get('rozszerzenia_towarzyszace')}")
        linie.append(tl(f"Baza: {config.sciezka_bazy(nazwa)}", f"Database: {config.sciezka_bazy(nazwa)}"))
        linie.append(tl(f"Raporty: {config.katalog_raportow(nazwa)}", f"Reports: {config.katalog_raportow(nazwa)}"))
        linie.append(tl(f"Program: {PROGRAM}", f"Program: {PROGRAM}"))
        linie.append(tl("Stale w kodzie (zmiana wymaga edycji pliku):",
                        "Constants stored in code (changing them requires editing the file):"))
        for opis, plik, wzorzec in menu.STALE_W_KODZIE:
            nr = menu.znajdz_linie(plik, wzorzec)
            linie.append(tl(f"  {plik:16} linia {nr if nr else '?':<5} {t(opis)}",
                            f"  {plik:16} line {nr if nr else '?':<5} {t(opis)}"))
        self._log("\n".join(linie))

    def _szczegoly_zestawu(self):
        nazwa = self._zestaw()
        if not nazwa:
            return
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        linie = [tl(f"Zestaw: {nazwa}", f"Set: {nazwa}"),
                 tl(f"Config: {config.sciezka_configu(nazwa)}", f"Config: {config.sciezka_configu(nazwa)}"),
                 tl(f"Baza: {config.sciezka_bazy(nazwa)}", f"Database: {config.sciezka_bazy(nazwa)}"),
                 tl(f"Folder wynikowy: {cfg.get('efekt')}", f"Output folder: {cfg.get('efekt')}"),
                 tl(f"Folder tmp: {cfg.get('tmp')}", f"Tmp folder: {cfg.get('tmp')}"),
                 tl("Foldery zrodlowe:", "Source folders:")]
        sciezka = config.sciezka_bazy(nazwa)
        if os.path.exists(sciezka):
            c = baza.polacz(sciezka)
            try:
                for z in cfg["zrodla"]:
                    n = c.execute("SELECT COUNT(*) FROM pliki WHERE zrodlo_id = ?",
                                  (z["id"],)).fetchone()[0]
                    dost = tl("dostepny", "available") if os.path.isdir(z["sciezka"]) else tl("NIEDOSTEPNY", "UNAVAILABLE")
                    linie.append(tl(f"  {z['id']}. {z['etykieta']}: {z['sciezka']} "
                                    f"[{dost}, plikow w bazie: {n}]",
                                    f"  {z['id']}. {z['etykieta']}: {z['sciezka']} "
                                    f"[{dost}, files in database: {n}]"))
            finally:
                c.close()
        else:
            for z in cfg["zrodla"]:
                dost = tl("dostepny", "available") if os.path.isdir(z["sciezka"]) else tl("NIEDOSTEPNY", "UNAVAILABLE")
                linie.append(tl(f"  {z['id']}. {z['etykieta']}: {z['sciezka']} [{dost}, brak bazy]",
                                f"  {z['id']}. {z['etykieta']}: {z['sciezka']} [{dost}, no database]"))

        okno = tk.Toplevel(self)
        okno.title(t(f"Szczegoly zestawu {nazwa}"))
        okno.geometry("780x420")
        tekst = scrolledtext.ScrolledText(okno, state="normal")
        tekst.pack(fill="both", expand=True, padx=6, pady=6)
        tekst.insert("end", "\n".join(linie))
        tekst.config(state="disabled")

    # ------------------------- source folders -------------------------

    def _zarzadzaj_folderami(self):
        nazwa = self._zestaw()
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        okno = tk.Toplevel(self)
        okno.title(t("Foldery zrodlowe"))
        okno.geometry("620x320")
        lista = tk.Listbox(okno, width=80)
        lista.pack(fill="both", expand=True, padx=6, pady=6)

        def odswiez():
            lista.delete(0, "end")
            cfg2 = config.wczytaj(nazwa)
            for z in cfg2["zrodla"]:
                dost = "OK" if os.path.isdir(z["sciezka"]) else tl("BRAK", "MISSING")
                wl = "" if z.get("wlaczony", True) else tl(" [wyl]", " [off]")
                gl = tl(" (glowny)", " (main)") if z.get("glowny") else ""
                lista.insert("end", f"{z['id']}. {z['etykieta']}{gl}{wl}: {z['sciezka']} [{dost}]")

        def zmien_sciezke():
            sel = lista.curselection()
            if not sel:
                return
            idx = sel[0]
            cfg2 = config.wczytaj(nazwa)
            z = cfg2["zrodla"][idx]
            nowa = filedialog.askdirectory(title=t("Nowa sciezka"))
            if not nowa:
                return
            z["sciezka"] = nowa
            try:
                config.zapisz(cfg2)
                messagebox.showinfo(t("OK"), t("Zapisano sciezke."))
            except Exception as e:
                messagebox.showerror(t("Blad"), str(e))
            # check sample of files under the new path
            try:
                c = baza.polacz(config.sciezka_bazy(nazwa))
                try:
                    self._sprawdz_probke(cfg2, c, z)
                finally:
                    c.close()
            except Exception:
                pass
            odswiez()

        def przelacz():
            sel = lista.curselection()
            if not sel:
                return
            idx = sel[0]
            cfg2 = config.wczytaj(nazwa)
            z = cfg2["zrodla"][idx]
            if z.get("glowny"):
                messagebox.showwarning(t("Uwaga"), t("Nie mozna wylaczyc folderu glownego."))
                return
            z["wlaczony"] = not z.get("wlaczony", True)
            try:
                config.zapisz(cfg2)
            except Exception as e:
                messagebox.showerror(t("Blad"), str(e))
            odswiez()

        def dodaj():
            sciezka = filedialog.askdirectory(title=t("Folder ze zdjeciami"))
            if not sciezka:
                return
            zajete = [n for n in zestaw.zestawy_z_folderem(sciezka) if n != nazwa]
            if zajete:
                if not messagebox.askyesno(t("Uwaga"), tl(f"Ten folder jest juz zrodlem zestawu: {', '.join(zajete)}.\nDodac mimo to?",
                               f"This folder is already a source of set: {', '.join(zajete)}.\nAdd anyway?")):
                    return
            domyslna = zestaw.etykieta_folderu(sciezka)
            etykieta = simpledialog.askstring(t("Etykieta folderu"), t("Etykieta (uzywana w nazwach i raportach):"),
                                              initialvalue=domyslna, parent=okno)
            if etykieta is None:
                return
            etykieta = etykieta.strip() or domyslna
            try:
                zestaw.dodaj_zrodlo(nazwa, sciezka, etykieta)
                messagebox.showinfo(t("OK"), t("Dodano folder."))
            except Exception as e:
                messagebox.showerror(t("Blad"), str(e))
            odswiez()

        btns = ttk.Frame(okno)
        btns.pack(fill="x", padx=6, pady=6)
        ttk.Button(btns, text=t("Zmien sciezke"), command=zmien_sciezke).pack(side="left", padx=4)
        ttk.Button(btns, text=t("Wlacz/wylacz"), command=przelacz).pack(side="left", padx=4)
        ttk.Button(btns, text=t("Dodaj folder"), command=dodaj).pack(side="left", padx=4)
        ttk.Button(btns, text=t("Odswiez"), command=odswiez).pack(side="left", padx=4)
        odswiez()

    def _sprawdz_probke(self, cfg, c, zrodlo):
        if not os.path.isdir(zrodlo["sciezka"]):
            self._log(t("Folder jest niedostepny, nie sprawdzono plikow."))
            return
        wiersze = c.execute("SELECT sciezka_wzgl, rozmiar FROM pliki WHERE zrodlo_id = ?",
                            (zrodlo["id"],)).fetchall()
        if not wiersze:
            return
        probka = random.sample(wiersze, min(300, len(wiersze)))
        jest = zgodne = 0
        for w in probka:
            p = os.path.join(zrodlo["sciezka"], w["sciezka_wzgl"])
            if os.path.exists(p):
                jest += 1
                zgodne += os.path.getsize(p) == w["rozmiar"]
        self._log(tl(f"Probka {len(probka)} plikow: znaleziono {jest}, zgodny rozmiar {zgodne}.",
                     f"Sample of {len(probka)} files: found {jest}, matching size {zgodne}."))
        if jest < len(probka):
            self._log(t("UWAGA: czesc plikow z bazy nie lezy pod ta sciezka."))

    # ------------------------- database versions -------------------------

    def _wersje_bazy(self):
        nazwa = self._zestaw()
        if not nazwa:
            messagebox.showwarning(t("Uwaga"), t("Wybierz najpierw zestaw."))
            return
        okno = tk.Toplevel(self)
        okno.title(t("Wersje bazy"))
        okno.geometry("460x300")
        ttk.Button(okno, text=t("Zapisz wersje teraz"), command=lambda: self._uruchom(["wersje.py", "--zestaw", nazwa, "--migawka", "reczna"])).pack(pady=4)
        ttk.Button(okno, text=t("Pokaz liste"), command=lambda: self._uruchom(["wersje.py", "--zestaw", nazwa, "--lista"])).pack(pady=4)

        def porownaj():
            plik = filedialog.askopenfilename(title=t("Wybierz wersje bazy"), filetypes=[(t("baza"), "*.db")])
            if plik:
                self._uruchom(["wersje.py", "--zestaw", nazwa, "--porownaj", plik])

        def przywroc():
            plik = filedialog.askopenfilename(title=t("Wybierz wersje bazy"), filetypes=[(t("baza"), "*.db")])
            if plik:
                if not messagebox.askyesno(
                        t("Przywroc"),
                        tl("Zastapic biezaca baze wybrana wersja?\n"
                           "Biezacy stan zostanie najpierw zapisany jako migawka.",
                           "Replace the current database with the selected version?\n"
                           "The current state will first be saved as a snapshot.")):
                    return
                self._uruchom(["wersje.py", "--zestaw", nazwa, "--przywroc", plik, "--tak"])

        ttk.Button(okno, text=t("Porownaj z wybrana"), command=porownaj).pack(pady=4)
        ttk.Button(okno, text=t("Przywroc wybrana"), command=przywroc).pack(pady=4)
        ttk.Button(okno, text=t("Szczegoly zestawu"), command=self._szczegoly_zestawu).pack(pady=4)

    # ------------------------- hashes and export -------------------------

    def _wybierz_folder(self, tytul, wszystkie=False):
        nazwa = self._zestaw()
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return None
        opcje = {}
        if wszystkie:
            opcje[t("0. wszystkie foldery")] = 0
        for z in cfg["zrodla"]:
            opcje[f"{z['id']}. {z['etykieta']}: {z['sciezka']}"] = z["id"]
        if not opcje:
            return None
        okno = tk.Toplevel(self)
        okno.title(t(tytul))
        okno.geometry("640x160")
        okno.grab_set()
        ttk.Label(okno, text=t("Folder zrodlowy:")).pack(anchor="w", padx=8, pady=6)
        var = tk.StringVar(value=next(iter(opcje)))
        ttk.Combobox(okno, textvariable=var, values=list(opcje), state="readonly", width=80).pack(fill="x", padx=8, pady=6)
        wynik = {"nr": None}

        def ok():
            wynik["nr"] = opcje.get(var.get())
            okno.destroy()

        ramka = ttk.Frame(okno)
        ramka.pack(pady=8)
        ttk.Button(ramka, text=t("OK"), command=ok).pack(side="left", padx=4)
        ttk.Button(ramka, text=t("Anuluj"), command=okno.destroy).pack(side="left", padx=4)
        okno.wait_window()
        return wynik["nr"]

    def _hashe_od_nowa(self):
        nazwa = self._zestaw()
        if not nazwa:
            return
        nr = self._wybierz_folder("Hashe od nowa")
        if nr is None:
            return
        if not messagebox.askyesno(
                t("Hashe od nowa"),
                tl(f"Usunac zapisane hashe folderu {nr} i policzyc je od nowa?\n"
                   "Operacja moze trwac dlugo.",
                   f"Delete saved hashes for folder {nr} and recompute them?\n"
                   "This may take a long time.")):
            return
        self._uruchom(["hashe.py", "--zestaw", nazwa, "--zrodlo", str(nr), "--od-nowa", "--tak"])

    def _hashe_weryfikuj(self):
        nazwa = self._zestaw()
        if not nazwa:
            return
        nr = self._wybierz_folder("Hashe weryfikuj", wszystkie=True)
        if nr is None:
            return
        args = ["hashe.py", "--zestaw", nazwa, "--weryfikuj"]
        if nr:
            args += ["--zrodlo", str(nr)]
        self._uruchom(args)

    def _eksport_wykonaj(self):
        nazwa = self._zestaw()
        if not nazwa:
            return
        try:
            cfg = config.wczytaj(nazwa)
        except Exception as e:
            messagebox.showerror(t("Blad"), str(e))
            return
        metoda = cfg.get("metoda_eksportu", "kopiowanie")
        if metoda == "przenoszenie":
            pytanie = tl(
                "UWAGA: przenoszenie USUNIE pliki z folderow zrodlowych.\n"
                "Baza nadal bedzie je opisywac jako zrodlo.\n\nKontynuowac?",
                "WARNING: moving DELETES files from source folders.\n"
                "The database will still describe them as the source.\n\nContinue?")
        else:
            pytanie = tl(
                f"Wykonac eksport metoda '{metoda}' do folderu:\n{cfg.get('efekt')}?",
                f"Run the export using method '{t(metoda)}' to folder:\n{cfg.get('efekt')}?")
        if not messagebox.askyesno(t("Eksport"), pytanie):
            return
        self._uruchom(["eksport.py", "--zestaw", nazwa, "--tak"])


if __name__ == "__main__":
    Aplikacja().mainloop()
