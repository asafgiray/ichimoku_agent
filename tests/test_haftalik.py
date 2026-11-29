"""
tests/test_haftalik.py — Tur 5 (haftalık Ichimoku) testleri

Çalıştır:  python tests/test_haftalik.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from backtest import VARSAYILAN, simule_et   # noqa: E402
from haftalik import haftalik_barlar, hazirla_haftalik   # noqa: E402


def gunluk(gunler, kimlik="X@g", tohum=0):
    r = np.random.default_rng(tohum)
    c = 100 * np.exp(np.cumsum(r.normal(0.001, 0.02, len(gunler))))
    o = c * np.exp(r.normal(0, 0.005, len(gunler)))
    return pd.DataFrame({"kimlik": kimlik, "date": pd.DatetimeIndex(gunler), "open": o,
                         "high": np.maximum(o, c) * 1.01, "low": np.minimum(o, c) * 0.99,
                         "close": c, "volume": 1e6})


def test_haftalik_bar_ve_tatil():
    gun = pd.bdate_range("2024-03-25", "2024-04-05").drop(pd.Timestamp("2024-03-29"))   # Good Friday
    f = gunluk(gun)
    h = haftalik_barlar(f)
    assert list(h["date"].dt.strftime("%m-%d")) == ["03-28", "04-05"]      # tatil haftası Perşembe biter
    ilk = f[f["date"] <= "2024-03-28"]
    r = h.iloc[0]
    assert r["open"] == ilk["open"].iloc[0] and r["close"] == ilk["close"].iloc[-1]
    assert r["high"] == ilk["high"].max() and r["low"] == ilk["low"].min() and r["volume"] == 4e6
    assert h["tamam"].all()
    print("OK  haftalık bar: OHLCV doğru; tatil haftası Perşembe kapanışında tamamlanıyor")


def test_eksik_son_hafta():
    f = gunluk(pd.bdate_range("2024-04-01", "2024-04-10"))          # son hafta Çarşamba'da bitiyor
    h = haftalik_barlar(f)
    assert list(h["tamam"]) == [True, False]
    print("OK  verinin son haftası eksikse bar 'tamamlanmamış' (sinyal üretmez)")


def test_sinyaller_yalnizca_hafta_sonunda_ve_gelecek_bagimsiz():
    gun = pd.bdate_range("2017-01-02", "2022-12-30")
    f = gunluk(gun, tohum=4)
    once = hazirla_haftalik(f)
    assert once["giris"].sum() > 0, "testin anlamı için en az bir haftalık sinyal gerekli"
    hafta_sonu = once.groupby(once["date"].dt.to_period("W-FRI"))["date"].transform("max") == once["date"]
    assert not (once["giris"] & ~hafta_sonu).any()
    assert not (once["cikis_sinyali_hazir"] & ~hafta_sonu).any()
    # Bir hafta sonundan (W) sonraki günleri boz -> W ve öncesi aynı kalmalı
    r = np.random.default_rng(1)
    for W in ("2019-06-28", "2021-03-26"):
        bozuk = f.copy()
        ileri = bozuk["date"] > W
        bozuk.loc[ileri, ["open", "high", "low", "close"]] *= r.uniform(0.5, 1.5, (ileri.sum(), 1))
        sonra = hazirla_haftalik(bozuk)
        k = once["date"] <= W
        for sutun in ("giris", "stop_mesafesi", "cikis_sinyali_hazir"):
            pd.testing.assert_series_equal(once.loc[k, sutun], sonra.loc[k, sutun])
    print(f"OK  haftalık sinyaller yalnız hafta son gününde; gelecek bilgisi yok ({int(once['giris'].sum())} sinyal)")


def test_simulator_haftalik_cikisla():
    gun = pd.bdate_range("2017-01-02", "2022-12-30")
    s = hazirla_haftalik(gunluk(gun, tohum=4))
    s["evrende"] = True
    temiz = pd.DataFrame([{"kimlik": "X@g", "kullan_bas": pd.Timestamp("2017-01-02"),
                           "kullan_son": pd.Timestamp("2022-12-30"), "durum": "temiz"}])
    t = simule_et(s, temiz, {**VARSAYILAN, "cikis": "haftalik_kijun", "oos_son": "2030-01-01"})
    k = t[t["durum"] == "kapandi"]
    assert len(k) > 0 and set(k["cikis_nedeni"]) <= {"haftalik_kijun", "stop", "stop_gap", "veri_sonu"}
    # haftalık Kijun çıkışı: çıkış günü bir haftanın İLK seansı olmalı (hafta sonu sinyali -> ertesi seans)
    hk = k[k["cikis_nedeni"] == "haftalik_kijun"]
    ilk_seans = s.groupby(s["date"].dt.to_period("W-FRI"))["date"].min()
    assert hk["cikis_tarihi"].isin(set(ilk_seans)).all()
    print(f"OK  simülatör haftalık çıkışla çalışıyor ({len(k)} işlem; Kijun çıkışları hafta başı açılışında)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTÜM TESTLER GEÇTİ")
