"""
fon_komutlari.py — Faz 6, Adım 6.1b: /fon ve /fon_tara komutları + günlük fon görevi

Kararlılık: tablo günde bir kez çekilir (fon_veri), puanlar aynı tablodan hesaplanır, tek fon
tavsiyesi tavsiye_kaydi'na (tür, kod, veri günü, kural) başına bir kez yazılır.
"""
from __future__ import annotations

import json
import sqlite3

import pandas as pd

from bicim import esc, i
from fon_analiz import KURAL, puanla, rapor, tara
from fon_veri import FonVeri, FonVeriHatasi
from tavsiye_kaydi import TavsiyeKaydi


def _kaynak(bot):
    if not hasattr(bot, "fon_veri"):
        bot.fon_veri = FonVeri()
    if not hasattr(bot, "tavsiye_kaydi"):
        bot.tavsiye_kaydi = TavsiyeKaydi(simdi=bot.simdi)
    return bot.fon_veri, bot.tavsiye_kaydi


def _puanli(bot) -> tuple[str, pd.DataFrame]:
    fv, _ = _kaynak(bot)
    gun = bot.simdi().date()
    onbellek = getattr(bot, "_fon_puan", None)
    if onbellek and onbellek[0] == gun:
        return onbellek[1], onbellek[2]
    try:
        veri_gunu, df = fv.anlik(gun)
    except FonVeriHatasi as e:
        raise ValueError(str(e)) from e
    p = puanla(df)
    bot._fon_puan = (gun, veri_gunu, p)
    return veri_gunu, p


def k_fon(bot, arg: list[str]) -> str:
    if len(arg) != 1:
        raise ValueError("Kullanım: /fon KOD  (ör. /fon AU1)")
    kod = arg[0].upper()
    veri_gunu, p = _puanli(bot)
    satir = p[p["kod"] == kod]
    if satir.empty:
        benzer = p[p["kod"].str.startswith(kod[:2])]["kod"].head(8).tolist()
        return f"{esc(kod)} bulunamadı." + (f" Benzer kodlar: {esc(', '.join(benzer))}" if benzer else "")
    s = satir.iloc[0]
    _, kayit = _kaynak(bot)
    t = kayit.al_ya_da_hesapla("fon", kod, veri_gunu, KURAL, lambda: {
        "etiket": s["etiket"], "skor": float(s["skor"]),
        "ayrinti": {k: (None if pd.isna(s[k]) else float(s[k])) for k in ("g1a", "g3a", "g6a", "g1y", "gyb")}})
    fv, _ = _kaynak(bot)
    return rapor(s, veri_gunu, t, fv.fiyat_gecmisi(kod, bot.simdi().date()))


def k_fon_tara(bot, arg: list[str]) -> str:
    veri_gunu, p = _puanli(bot)
    return tara(p, " ".join(arg) if arg else None) + "\n" + i(f"TEFAS verisi {veri_gunu[8:10]}.{veri_gunu[5:7]}")


def g_fon_gunluk(bot) -> list[str]:
    """Günlük: tabloyu çek, bütün fonların tavsiyesini (yoksa) kaydet -> karne için iz."""
    veri_gunu, p = _puanli(bot)
    _, kayit = _kaynak(bot)
    zaman = bot.simdi().isoformat(timespec="seconds")
    satirlar = [("fon", r.kod, veri_gunu, KURAL, r.etiket, float(r.skor),
                 json.dumps({"g1a": None if pd.isna(r.g1a) else float(r.g1a)}), zaman) for r in p.itertuples()]
    with sqlite3.connect(kayit.yol) as db:
        db.executemany("INSERT OR IGNORE INTO tavsiyeler VALUES (?,?,?,?,?,?,?,?)", satirlar)
    return []


KOMUTLAR = {
    "/fon": (k_fon, "fon analizi ve tavsiye: /fon KOD"),
    "/fon_tara": (k_fon_tara, "en güçlü fonlar: /fon_tara [altın | hisse | para | borçlanma ...]"),
}
GOREVLER = {"gunluk": [g_fon_gunluk]}
