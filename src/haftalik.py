"""
haftalik.py — Faz 3, Tur 5: Haftalık Ichimoku (ADR-019 kuralları, haftalık barlarda)

Haftalık bar (her kimlik için ayrı):
    hafta       = takvim haftası (Pazartesi–Cuma); tatiller yüzünden 3-4 seanslık haftalar olabilir
    date        = haftanın SON İŞLEM GÜNÜ (bar o günün kapanışında tamamlanır ve bilinir)
    open/close  = haftanın ilk açılışı / son kapanışı;  high/low = haftanın en yüksek/en düşüğü
    volume      = haftalık toplam
    Veri setinin son haftası eksikse (ör. Çarşamba'da bitiyorsa) o bar 'tamamlanmamış' sayılır
    ve sinyal üretmez.

Sinyal -> günlük işlem eşlemesi (simülatör günlük barlarla dolum/stop yapar):
    giris          : haftalık sanyaku (TK kesişmesi + bulut üstü + chikou), haftanın son günü
    stop_mesafesi  : stop_atr_carpani x haftalık ATR(14)  (Tur 5: 1,0 -> günlük ~2,2 ATR; Tur 1'in
                     2 x günlük ATR stop mesafesiyle aynı mertebede: pozisyon büyüklükleri karşılaştırılabilir)
    cikis_sinyali  : haftalık kapanış < haftalık Kijun, haftanın son günü -> ertesi seans açılışı
    Dolum, gün içi stop ve maliyetler günlük barlarla Tur 1'deki gibi.

Look-ahead: haftalık değerler yalnızca haftanın son günü satırına yazılır; hafta ortasındaki
günlerde haftalık bilgi YOKTUR (o hafta henüz bitmemiştir).
"""
from __future__ import annotations

import pandas as pd


def haftalik_barlar(fiyat: pd.DataFrame) -> pd.DataFrame:
    """Günlük (kimlik, date, open, high, low, close, volume) -> haftalık barlar + 'tamam' bayrağı."""
    f = fiyat.sort_values(["kimlik", "date"]).copy()
    f["hafta"] = f["date"].dt.to_period("W-FRI")
    h = (f.groupby(["kimlik", "hafta"], sort=False)
         .agg(date=("date", "last"), open=("open", "first"), high=("high", "max"),
              low=("low", "min"), close=("close", "last"), volume=("volume", "sum"),
              seans=("date", "size"))
         .reset_index())
    # Tamamlanmış hafta: o takvim haftasının piyasa genelindeki son seansı bu barın son günü
    takvim_son = f.groupby("hafta")["date"].max()
    son_veri_gunu = f["date"].max()
    haftanin_son_seansi = h["hafta"].map(takvim_son)
    son_hafta = h["hafta"] == f["hafta"].max()
    # Son takvim haftası: ancak Cuma (veya haftanın beklenen son günü) verisi varsa tamamdır
    son_hafta_tamam = son_veri_gunu.dayofweek == 4
    h["tamam"] = (h["date"] == haftanin_son_seansi) & (~son_hafta | son_hafta_tamam)
    return h.drop(columns="hafta")


def hazirla_haftalik(fiyat: pd.DataFrame, stop_atr_carpani: float = 1.0) -> pd.DataFrame:
    """
    Günlük fiyat paneli -> simülatöre hazır GÜNLÜK panel; giriş/çıkış/stop haftalık sinyallerden.
    Dönüş sütunları: günlük OHLC + giris, stop_mesafesi, cikis_sinyali_hazir.
    """
    import destek
    import ichimoku
    from sinyal import sinyaller

    h = haftalik_barlar(fiyat)
    ich = ichimoku.ichimoku_panel(h, ichimoku.parametreler())
    des = destek.destek_panel(h, None, destek.parametreler())
    hp = ich.merge(des[["kimlik", "date", "atr"]], on=["kimlik", "date"], how="left")
    hs = sinyaller(hp, {"giris": "sanyaku", "cikis": "kijun", "stop_atr_carpani": stop_atr_carpani})
    hs["giris"] &= hs["tamam"]
    hs["cikis_sinyali_hazir"] = hs["kijun_cikis"] & hs["tamam"]

    g = fiyat.sort_values(["kimlik", "date"]).reset_index(drop=True)
    g = g.merge(hs[["kimlik", "date", "giris", "stop_mesafesi", "cikis_sinyali_hazir"]],
                on=["kimlik", "date"], how="left")
    g["giris"] = g["giris"].fillna(False).astype(bool)
    g["cikis_sinyali_hazir"] = g["cikis_sinyali_hazir"].fillna(False).astype(bool)
    return g
