"""
tests/test_destek.py — Faz 2, Adım 3 testleri (veri/internet gerektirmez)

Çalıştır:  python tests/test_destek.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from destek import SUTUNLAR, destek, destek_panel, piyasa_rejimi, rma   # noqa: E402


def rastgele(n=500, kimlik="R@g", tohum=0):
    r = np.random.default_rng(tohum)
    c = 100 * np.exp(np.cumsum(r.normal(0, 0.02, n)))
    return pd.DataFrame({"kimlik": kimlik, "date": pd.bdate_range("2018-01-01", periods=n),
                         "high": c * (1 + r.uniform(0, 0.02, n)), "low": c * (1 - r.uniform(0, 0.02, n)),
                         "close": c, "volume": r.uniform(1e6, 2e6, n)})


def rma_pine(x, n):
    """TradingView ta.rma'nın kelimesi kelimesine döngü karşılığı (referans)."""
    out, onceki, birikim = [], np.nan, []
    for v in x:
        if np.isnan(v):
            out.append(onceki)            # Pine: na girişte önceki değer korunur (baştaysa na)
            continue
        if np.isnan(onceki):
            birikim.append(v)
            if len(birikim) == n:
                onceki = sum(birikim) / n
            out.append(onceki)
        else:
            onceki = (onceki * (n - 1) + v) / n
            out.append(onceki)
    return np.array(out)


def test_rma_pine_ile_ayni():
    x = rastgele()["close"].to_numpy().copy()
    x[:5] = np.nan                         # baştaki NaN'lar atlanmalı
    ref = rma_pine(x, 14)
    bizim = rma(pd.Series(x), 14).to_numpy()
    ok = ~np.isnan(ref)
    assert np.array_equal(ok, ~np.isnan(bizim)), "geçerlilik başlangıcı farklı"
    assert np.allclose(bizim[ok], ref[ok], rtol=0, atol=1e-10)
    print("OK  rma(): TradingView ta.rma döngü tanımıyla birebir (tohum = ilk 14 değerin ortalaması)")


def test_atr_sabit_aralik():
    n = 100
    c = np.full(n, 50.0)
    df = pd.DataFrame({"date": pd.bdate_range("2020-01-01", periods=n), "high": c + 1, "low": c - 1,
                       "close": c, "volume": 1e6})
    o = destek(df)
    assert o["atr"].first_valid_index() == 13
    assert np.allclose(o["atr"].dropna(), 2.0)
    print("OK  ATR: sabit 2$ aralıkta 2,00; ilk değer 14. barda")


def test_adx_guclu_trend():
    i = np.arange(150, dtype=float)
    # Her gün 1$ yukarı, kapanış tepede: +DM = 1, TR = 1 -> +DI = 100, -DI = 0
    df = pd.DataFrame({"date": pd.bdate_range("2020-01-01", periods=150), "high": i + 1, "low": i,
                       "close": i + 1, "volume": 1e6})
    o = destek(df)
    assert abs(o["arti_di"].iloc[-1] - 100) < 1e-9 and o["eksi_di"].iloc[-1] == 0
    assert abs(o["adx"].iloc[-1] - 100) < 1e-9
    assert o["adx"].first_valid_index() == 27        # DM 1. bardan, +DI 14., ADX 27. barda
    print("OK  ADX: kesintisiz yükselişte +DI=100, -DI=0, ADX=100; ilk ADX 27. barda")


def test_hacim_orani_bugunu_katmaz():
    df = rastgele(60)
    df["volume"] = 1e6
    df.loc[40, "volume"] = 3e6
    o = destek(df)
    assert abs(o.loc[40, "hacim_orani"] - 3.0) < 1e-12        # 3M / önceki 20 günün 1M ortalaması
    assert abs(o.loc[41, "hacim_orani"] - 1e6 / 1.1e6) < 1e-12        # ertesi gün ortalama 1,1M
    assert o["hacim_orani"].first_valid_index() == 20
    print("OK  hacim oranı: hacim patlaması günü 3,0x (bugün ortalamaya katılmıyor)")


def test_gelecek_bilgisi_yok():
    df, spy = rastgele(tohum=1), rastgele(kimlik="SPY@g", tohum=9)
    once = destek_panel(df, spy)
    for T in (150, 300, 450):
        bozuk_df, bozuk_spy = df.copy(), spy.copy()
        r = np.random.default_rng(T)
        for b in (bozuk_df, bozuk_spy):
            b.loc[T + 1:, ["high", "low", "close", "volume"]] *= r.uniform(0.5, 1.5, (len(b) - T - 1, 1))
        sonra = destek_panel(bozuk_df, bozuk_spy)
        pd.testing.assert_frame_equal(once.loc[:T], sonra.loc[:T])
    print("OK  gelecek bilgisi yok: T sonrası (hisse ve SPY) bozulunca T ve öncesi aynı")


def test_panel_ve_rejim():
    a, b, spy = rastgele(kimlik="A@g", tohum=1), rastgele(kimlik="B@g", tohum=2), rastgele(kimlik="SPY@g", tohum=3)
    panel = destek_panel(pd.concat([b, a]), spy)
    spy_kap = spy.set_index("date")["close"]
    for kim, tek in (("A@g", a), ("B@g", b)):
        p = panel[panel["kimlik"] == kim].reset_index(drop=True)[SUTUNLAR]
        pd.testing.assert_frame_equal(p, destek(tek.reset_index(drop=True), spy_kapanis=spy_kap))
    r = piyasa_rejimi(spy)
    assert r["spy_sma200_ustu"].iloc[:199].isna().all() and r["spy_sma200_ustu"].iloc[199:].notna().all()
    # Hisse = SPY ise göreceli güç 0 olmalı
    ayni = destek(spy.reset_index(drop=True), spy_kapanis=spy_kap)
    assert np.allclose(ayni["rg_63"].dropna(), 0)
    print("OK  panel ayrımı, rejim ısınması (200. bar) ve göreceli güç (SPY'ye karşı SPY = 0)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTÜM TESTLER GEÇTİ")
