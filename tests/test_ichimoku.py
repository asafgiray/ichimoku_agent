"""
tests/test_ichimoku.py — Faz 2, Adım 1 testleri (veri/internet gerektirmez)

Çalıştır:  python tests/test_ichimoku.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from ichimoku import (SUTUNLAR, VARSAYILAN, ichimoku, ichimoku_panel,   # noqa: E402
                      isinma_barlari, tradingview_karsilastir)

P26 = {**VARSAYILAN, "kaydirma": 26}   # elle hesap örnekleri 26 bar kaydırmayla yazıldı


def dogrusal(n=200, kimlik="L@g"):
    """high = low = close = bar numarası -> her değer elle hesaplanabilir."""
    i = np.arange(n, dtype=float)
    return pd.DataFrame({"kimlik": kimlik, "date": pd.bdate_range("2020-01-01", periods=n),
                         "high": i, "low": i, "close": i})


def rastgele(n=400, kimlik="R@g", tohum=0):
    r = np.random.default_rng(tohum)
    c = 100 * np.exp(np.cumsum(r.normal(0, 0.02, n)))
    return pd.DataFrame({"kimlik": kimlik, "date": pd.bdate_range("2018-01-01", periods=n),
                         "high": c * (1 + r.uniform(0, 0.02, n)),
                         "low": c * (1 - r.uniform(0, 0.02, n)), "close": c})


def test_elle_hesap():
    # t bar numarası iken: tenkan = (t + t-8)/2 = t-4 ; kijun = t-12.5
    # senkou_a_ileri = t-8.25 ; senkou_b_ileri = t-25.5
    # bulut_a(t) = (t-26)-8.25 = t-34.25 ; bulut_b(t) = t-51.5
    # chikou bulutu(t) = bulut(t-26): ust = t-60.25 (A), alt = t-77.5 (B)
    o = ichimoku(dogrusal(), P26)
    t = 150
    beklenen = {"tenkan": t - 4, "kijun": t - 12.5, "senkou_a_ileri": t - 8.25,
                "senkou_b_ileri": t - 25.5, "bulut_a": t - 34.25, "bulut_b": t - 51.5,
                "bulut_ust": t - 34.25, "bulut_alt": t - 51.5, "chikou_ref_kapanis": t - 26,
                "chikou_bulut_ust": t - 60.25, "chikou_bulut_alt": t - 77.5}
    for k, v in beklenen.items():
        assert abs(o.loc[t, k] - v) < 1e-12, (k, o.loc[t, k], v)
    print("OK  elle hesaplanan değerlerle birebir aynı (11 sütun)")


def test_isinma():
    for p, bulut, chikou in ((P26, 77, 103), (VARSAYILAN, 76, 101)):
        o = ichimoku(dogrusal(), p)
        ilk = {k: o[k].first_valid_index() for k in SUTUNLAR}
        beklenen = isinma_barlari(p)
        assert ilk["tenkan"] == beklenen["tenkan"] == 8
        assert ilk["kijun"] == beklenen["kijun"] == 25
        assert ilk["bulut_b"] == beklenen["bulut_b"] == bulut
        assert ilk["chikou_bulut_ust"] == beklenen["chikou_bulut"] == chikou
    assert VARSAYILAN["kaydirma"] == 25, "ADR-018: varsayılan TradingView sözleşmesi"
    print("OK  ısınma: k=25 -> bulut 76, chikou bulutu 101 | k=26 -> 77, 103")


def test_gelecek_bilgisi_yok():
    # En güçlü test: T'den sonraki barları rastgele değiştir -> T ve öncesi DEĞİŞMEMELİ.
    # Biri shift(-26) gibi gelecekten veri çekseydi bu test kırılırdı.
    df = rastgele()
    once = ichimoku(df)
    for T in (120, 250, 350):
        bozuk = df.copy()
        r = np.random.default_rng(T)
        bozuk.loc[T + 1:, ["high", "low", "close"]] *= r.uniform(0.5, 1.5, (len(df) - T - 1, 1))
        sonra = ichimoku(bozuk)
        pd.testing.assert_frame_equal(once.loc[:T], sonra.loc[:T])
    # Kesilmiş seri ile tam seri, ortak satırlarda aynı olmalı
    pd.testing.assert_frame_equal(once.loc[:200], ichimoku(df.loc[:200]))
    print("OK  gelecek bilgisi yok: T sonrasını bozmak T ve öncesini değiştirmiyor")


def test_panel_kimlik_ayrimi():
    a, b = rastgele(kimlik="A@g", tohum=1), rastgele(kimlik="B@g", tohum=2)
    panel = ichimoku_panel(pd.concat([b, a]))                 # karışık sırayla ver
    for kim, tek in (("A@g", a), ("B@g", b)):
        p = panel[panel["kimlik"] == kim].reset_index(drop=True)[SUTUNLAR]
        pd.testing.assert_frame_equal(p, ichimoku(tek.reset_index(drop=True)))
    # B'nin ilk 8 barında tenkan NaN olmalı (A'nın son barları sızmamalı)
    pb = panel[panel["kimlik"] == "B@g"]
    assert pb["tenkan"].iloc[:8].isna().all()
    print("OK  panel: her kimlik ayrı hesaplanıyor, seriler arası sızıntı yok")


def test_bulut_ust_alt():
    o = ichimoku(rastgele()).dropna()
    assert (o["bulut_ust"] >= o["bulut_alt"]).all()
    assert ((o["bulut_ust"] == o[["bulut_a", "bulut_b"]].max(axis=1))).all()
    print("OK  bulut_ust >= bulut_alt ve doğru bileşenden geliyor")


def test_tradingview_sozlesmesi():
    # TradingView bulutu 25 bar ileri çizer: t=150'de bulut_a = (150-25) - 8.25 = 116.75
    df = dogrusal()
    t = tradingview_karsilastir(df, df["date"].iloc[150])
    assert t.loc["Grafik: bulut üst çizgisi A (bulut_a)", "kaydirma=26"] == 150 - 34.25
    assert t.loc["Grafik: bulut üst çizgisi A (bulut_a)", "kaydirma=25"] == 150 - 33.25
    assert t.loc["Grafik: chikou (gelecek kapanış)", "kaydirma=25"] == 175
    # Lejant kaydırmasız: senkou_a_ileri = t - 8.25, iki sütunda aynı
    assert (t.loc["Lejant: Leading Span A (senkou_a_ileri)"] == 150 - 8.25).all()
    print("OK  TradingView karşılaştırması: 25 ve 26 bar sözleşmeleri doğru ayrışıyor")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTÜM TESTLER GEÇTİ")
