"""
tests/test_sinyal.py — Faz 2, Adım 4 testleri (veri/internet gerektirmez)

Çalıştır:  python tests/test_sinyal.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from sinyal import hazirla, sinyaller   # noqa: E402


def tablo(satirlar, kimlik="X@g"):
    """satirlar: (close, tenkan, kijun, bulut_ust, chikou_ref) demetleri; atr = 1."""
    d = pd.DataFrame(satirlar, columns=["close", "tenkan", "kijun", "bulut_ust", "chikou_ref_kapanis"])
    d.insert(0, "date", pd.bdate_range("2020-01-01", periods=len(d)))
    d.insert(0, "kimlik", kimlik)
    d["atr"] = 1.0
    return d


def test_tk_tetik_ve_kosullar():
    s = sinyaller(tablo([
        (10, 9, 10, 11, 9),     # 0: tk altında
        (12, 11, 10, 11, 9),    # 1: TK kesişmesi + bulut üstü + chikou üstü -> GİRİŞ
        (13, 12, 10, 11, 9),    # 2: hâlâ hepsi doğru ama yeni kesişme yok -> giriş YOK
        (10.5, 12, 10, 11, 9),  # 3: bulut altına indi
        (12, 12, 10, 11, 9),    # 4: buluta geri döndü, TK zaten üstte -> giriş YOK (katı tanım)
        (12, 9, 10, 11, 9),     # 5: TK aşağı kesti
        (12, 11, 10, 11, 13),   # 6: TK yukarı kesti ama chikou koşulu yok -> giriş YOK
    ]))
    assert list(s["giris"]) == [False, True, False, False, False, False, False], list(s["giris"])
    assert list(s["tk_kesisme"]) == [False, True, False, False, False, False, True]
    # Gevşek varyant 4. günü de sayardı (yalnız raporlama)
    assert list(s["sanyaku_gecis"]) == [False, True, False, False, True, False, False]
    print("OK  giriş = TK kesişmesi günü + bulut üstü + chikou üstü (katı tanım)")


def test_kesisme_bulut_altinda_olursa_sinyal_yok():
    s = sinyaller(tablo([
        (10, 9, 10, 11, 9),     # tk altında, bulut altında
        (10.5, 11, 10, 11, 9),  # TK kesişti ama fiyat bulutun altında -> giriş YOK
        (12, 11.5, 10, 11, 9),  # fiyat buluta çıktı, kesişme dün oldu -> giriş YOK
    ]))
    assert not s["giris"].any()
    print("OK  TK kesişmesi bulutun altında olup fiyat sonra çıkarsa sinyal yok")


def test_isinma_sinyal_uretmez():
    # Önceki gün NaN (ısınma) iken bugün sanyaku -> sinyal sayılmaz
    s = sinyaller(tablo([(12, np.nan, 10, 11, 9), (12, 11, 10, 11, 9), (13, 12, 10, 11, 9)]))
    assert not s["giris"].any()
    print("OK  ısınmadan çıkılan ilk gün 'yeni sinyal' sayılmıyor")


def test_kimlikler_arasi_gecis():
    a = tablo([(12, 11, 10, 11, 9)] * 3, "A@g")            # A hep sanyaku
    b = tablo([(10, 9, 10, 11, 9), (12, 11, 10, 11, 9)], "B@g")
    s = sinyaller(pd.concat([b, a]))
    assert not s[s["kimlik"] == "A@g"]["giris"].any()       # A'nın ilk günü önceki kimlikten etkilenmez
    assert list(s[s["kimlik"] == "B@g"]["giris"]) == [False, True]
    print("OK  kimlikler arası geçişte önceki gün bilgisi taşınmıyor")


def test_kijun_cikis_ve_stop():
    s = sinyaller(tablo([(12, 11, 10, 11, 9), (9.5, 11, 10, 11, 9)]))
    assert list(s["kijun_cikis"]) == [False, True]
    assert (s["stop_mesafesi"] == 2.0).all()
    print("OK  kijun çıkışı (kapanış < kijun) ve stop mesafesi = 2 x ATR")


def test_gelecek_bilgisi_yok_uctan_uca():
    r = np.random.default_rng(3)
    n = 600
    c = 100 * np.exp(np.cumsum(r.normal(0.0005, 0.02, n)))
    f = pd.DataFrame({"kimlik": "R@g", "date": pd.bdate_range("2017-01-02", periods=n),
                      "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6})
    once = hazirla(f)
    assert once["giris"].sum() > 0, "testin anlamlı olması için en az bir sinyal gerekli"
    for T in (200, 350, 500):
        bozuk = f.copy()
        bozuk.loc[T + 1:, ["high", "low", "close"]] *= r.uniform(0.5, 1.5, (n - T - 1, 1))
        sonra = hazirla(bozuk)
        for k in ("giris", "kijun_cikis", "stop_mesafesi", "sanyaku"):
            pd.testing.assert_series_equal(once.loc[:T, k], sonra.loc[:T, k])
    print(f"OK  uçtan uca (Ichimoku + ATR + sinyal) gelecek bilgisi yok ({int(once['giris'].sum())} sinyalle)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTÜM TESTLER GEÇTİ")
