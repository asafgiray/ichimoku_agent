"""
tests/test_backtest_kisa.py — Faz 6, Adım 6.6: kısa vadeli aile motoru (elle hesap, sıralama kuralları, look-ahead)

Çalıştır:  python tests/test_backtest_kisa.py   (sentetik veri; gerçek veri gerekmez)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from backtest_kisa import (VARSAYILAN, calistir, gostergeler, islem_yolu, kabul, pf,   # noqa: E402
                           rsi)

K = 0.001
MR = VARSAYILAN["ortalamaya_donus"]
BO = VARSAYILAN["zirve_kirilimi"]


def diziler(o, h, lo, c, atr, sma5=None):
    n = len(c)
    return {"date": pd.bdate_range("2020-01-01", periods=n).to_numpy("datetime64[ns]"),
            "open": np.array(o, float), "high": np.array(h, float), "low": np.array(lo, float),
            "close": np.array(c, float), "atr": np.full(n, atr, float),
            "sma5": np.array(sma5 if sma5 is not None else [np.inf] * n, float)}


def test_gostergeler():
    c = pd.Series(np.r_[np.linspace(100, 150, 260), [140, 130]])
    g = gostergeler(pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c}), BO)
    assert abs(g["sma200"].iloc[-1] - c.tail(200).mean()) < 1e-9 and abs(g["sma5"].iloc[-1] - c.tail(5).mean()) < 1e-9
    assert g["rsi2"].iloc[-1] < 10, "iki sert düşüş -> RSI(2) çok düşük"
    assert g["zirve"].iloc[259] == c.iloc[258], "zirve = ÖNCEKİ 252 kapanışın en yükseği (bugün hariç)"
    assert g["kirilim"].iloc[259] and not g["taze"].iloc[259], "her gün yeni zirve: kırılım var ama taze değil"
    c2 = pd.Series(np.r_[np.full(255, 100.0), np.full(30, 99.0), [101.0]])
    g2 = gostergeler(pd.DataFrame({"open": c2, "high": c2, "low": c2, "close": c2}), BO)
    assert g2["kirilim"].iloc[-1] and g2["taze"].iloc[-1], "30 gün sonra ilk kırılım = taze"
    r = rsi(pd.Series([10.0, 11, 10, 12, 11, 13]), 2)
    kaz, kay = 0.5, 0.5
    for d in [2, -1, 2]:
        kaz, kay = (kaz + max(d, 0)) / 2, (kay + max(-d, 0)) / 2
    assert abs(r.iloc[-1] - (100 - 100 / (1 + kaz / kay))) < 1e-9
    print("✓ 1) göstergeler elle aynı: SMA200/SMA5, RSI(2) Wilder, zirve bugünü içermez, 'taze' kırılım")


def test_ortalamaya_donus_yollari():
    # t=0 sinyal; e=1 giriş açılış 100; ATR 2 -> zarar-kes 96
    a = diziler(o=[0, 100, 101, 103], h=[0, 102, 103, 104], lo=[0, 99, 100, 102], c=[0, 101, 102, 103], atr=2,
                sma5=[0, 101.5, 101.0, 0])
    r = islem_yolu(a, 0, 3, "ortalamaya_donus", MR, K)
    assert r["neden"] == "hedef_sma5" and r["cikis_i"] == 3 and r["cikis"] == 103, r
    assert abs(r["getiri"] - (103 * (1 - K)) / (100 * (1 + K)) + 1) < 1e-12 and abs(r["stop_yuzde"] - 0.04) < 1e-12
    a = diziler(o=[0, 100, 97], h=[0, 101, 98], lo=[0, 95.5, 96], c=[0, 97, 97], atr=2)
    r = islem_yolu(a, 0, 2, "ortalamaya_donus", MR, K)
    assert r["neden"] == "stop" and r["cikis"] == 96 and r["cikis_i"] == 1, "gün içi zarar-kes: stop fiyatından"
    a = diziler(o=[0, 100, 95], h=[0, 101, 96], lo=[0, 99, 94], c=[0, 99, 95], atr=2)
    r = islem_yolu(a, 0, 2, "ortalamaya_donus", MR, K)
    assert r["neden"] == "stop_gap" and r["cikis"] == 95, "açılış zarar-kesin altında: açılıştan"
    n = 14
    a = diziler(o=[0] + [100] * n, h=[0] + [101] * n, lo=[0] + [99] * n, c=[0] + [100] * n, atr=2)
    r = islem_yolu(a, 0, n, "ortalamaya_donus", MR, K)
    assert r["neden"] == "zaman" and r["gun"] == 10 and r["cikis_i"] == 10, "en geç 10. seans kapanışı"
    r = islem_yolu(a, 0, 5, "ortalamaya_donus", MR, K)
    assert r["neden"] == "pencere_sonu" and r["cikis_i"] == 5
    stopsuz = {**MR, "stop_atr": 0.0}
    a = diziler(o=[0, 100, 95, 92, 96], h=[0, 101, 96, 93, 98], lo=[0, 94, 90, 88, 95], c=[0, 96, 92, 93, 97], atr=2,
                sma5=[0, 99, 98, 96, 96.5])
    r = islem_yolu(a, 0, 4, "ortalamaya_donus", stopsuz, K)
    assert r["neden"] == "pencere_sonu" and r["cikis_i"] == 4, "zarar-kes YOK: -2 ATR'nin altı satış sebebi değil"
    a = diziler(o=[0, 100, 95, 92, 96, 99], h=[0, 101, 96, 93, 98, 99], lo=[0, 94, 90, 88, 95, 98],
                c=[0, 96, 92, 93, 97, 99], atr=2, sma5=[0, 99, 98, 96, 96.5, 97])
    r = islem_yolu(a, 0, 5, "ortalamaya_donus", stopsuz, K)
    assert r["neden"] == "hedef_sma5" and r["cikis"] == 99 and abs(r["stop_yuzde"] - 0.04) < 1e-12
    print("✓ 2) ortalamaya dönüş: SMA5 üstü kapanış -> ertesi açılış; gün içi / boşluklu zarar-kes; 10 seans; pencere sonu; zarar-kes YOK ayarı")


def test_kirilim_yollari():
    # giriş 100, ATR 2: zarar-kes 96, ara adım 104, hedef 108
    a = diziler(o=[0, 100, 103, 106], h=[0, 102, 105, 109], lo=[0, 99, 101, 105], c=[0, 101, 104, 107], atr=2)
    r = islem_yolu(a, 0, 3, "zirve_kirilimi", BO, K)
    assert r["neden"] == "hedef" and r["cikis"] == 108 and r["cikis_i"] == 3
    a = diziler(o=[0, 100, 103, 101], h=[0, 102, 104.5, 101], lo=[0, 99, 101, 99.5], c=[0, 101, 102, 100], atr=2)
    r = islem_yolu(a, 0, 3, "zirve_kirilimi", BO, K)
    assert r["neden"] == "basabas" and r["cikis"] == 100, "+2 ATR görüldü -> zarar-kes giriş fiyatına çekildi"
    a = diziler(o=[0, 100, 103], h=[0, 104.5, 104], lo=[0, 99.5, 99.8], c=[0, 103, 100], atr=2)
    r = islem_yolu(a, 0, 2, "zirve_kirilimi", BO, K)
    assert r["neden"] == "basabas" and r["cikis_i"] == 2, "ara adım ertesi günden itibaren geçerli"
    a = diziler(o=[0, 100], h=[0, 109], lo=[0, 95], c=[0, 100], atr=2)
    r = islem_yolu(a, 0, 1, "zirve_kirilimi", BO, K)
    assert r["neden"] == "stop", "aynı gün hem zarar-kes hem hedef -> zarar-kes (temkinli)"
    a = diziler(o=[0, 100, 110], h=[0, 101, 111], lo=[0, 99, 109], c=[0, 100, 110], atr=2)
    r = islem_yolu(a, 0, 2, "zirve_kirilimi", BO, K)
    assert r["neden"] == "hedef_gap" and r["cikis"] == 110, "açılış hedefin üstünde: açılıştan"
    print("✓ 3) zirve kırılımı: hedef +4 ATR, +2 ATR'de zarar-kes girişe (ertesi gün), aynı gün ikisi -> zarar-kes, "
          "boşluklu hedef")


def _panel(n_hisse=12, n=420, tohum=0):
    rng = np.random.default_rng(tohum)
    tarih = pd.bdate_range("2016-01-04", periods=n)
    satir = []
    for k in [f"K{i}" for i in range(n_hisse)] + ["SPY@guncel"]:
        c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
        o = c * np.exp(rng.normal(0, 0.005, n))
        satir.append(pd.DataFrame({"kimlik": k, "date": tarih, "open": o, "high": np.maximum(o, c) * 1.01,
                                   "low": np.minimum(o, c) * 0.99, "close": c}))
    f = pd.concat(satir, ignore_index=True)
    eg = f[f["kimlik"] != "SPY@guncel"][["date", "kimlik"]]
    temiz = pd.DataFrame({"kimlik": [f"K{i}" for i in range(n_hisse)], "kullan_bas": tarih[0], "kullan_son": tarih[-1],
                          "durum": "temiz"})
    return f, eg, temiz


def test_panel_tek_islem_ve_rastgele():
    f, eg, temiz = _panel()
    t = calistir(f, eg, temiz, "ortalamaya_donus", MR, K, tohum=1)
    assert len(t) > 50
    for _, g in t.groupby("kimlik"):
        g = g.sort_values("giris_tarihi")
        assert (g["giris_tarihi"].to_numpy()[1:] > g["cikis_tarihi"].to_numpy()[:-1]).all(), "açık işlem varken yeni giriş yok"
    assert (t["rastgele_kimlik"] != t["kimlik"]).all() and t["rastgele_getiri"].notna().mean() > 0.95
    r = t.iloc[5]
    rf = f[f["kimlik"] == r["rastgele_kimlik"]].set_index("date")
    acilista = r["neden"] in {"hedef_sma5", "stop_gap", "hedef_gap"}
    bek = (rf.at[r["cikis_tarihi"], "open" if acilista else "close"] * (1 - K)) / (rf.at[r["giris_tarihi"], "open"] * (1 + K)) - 1
    assert abs(r["rastgele_getiri"] - bek) < 1e-12, "rastgele hisse AYNI giriş/çıkış günlerinde"
    t2 = calistir(f, eg, temiz, "ortalamaya_donus", MR, K, tohum=1)
    pd.testing.assert_frame_equal(t, t2)
    print(f"✓ 4) panel: {len(t)} işlem, hissede tek açık işlem, rastgele kıyas aynı günlerde ve tekrarlanabilir")


def test_look_ahead_yok():
    f, eg, temiz = _panel(tohum=3)
    kesim = pd.Timestamp(sorted(f["date"].unique())[300])
    t1 = calistir(f[f["date"] <= kesim], eg[eg["date"] <= kesim], temiz, "zirve_kirilimi", BO, K)
    bozuk = f.copy()
    m = bozuk["date"] > kesim
    for k in ("open", "high", "low", "close"):
        bozuk.loc[m, k] *= 3.0
    t2 = calistir(bozuk[bozuk["date"] <= kesim], eg[eg["date"] <= kesim], temiz, "zirve_kirilimi", BO, K)
    pd.testing.assert_frame_equal(t1, t2)
    print("✓ 5) look-ahead yok: kesimden sonraki fiyatlar 3 katına çıksa da IS işlemleri aynı (veri kesiliyor)")


def test_kabul_ve_rastgele_veri():
    t = pd.DataFrame({"getiri": [0.02, -0.01, 0.03, -0.01] * 50, "rastgele_getiri": [0.0] * 200,
                      "yil": np.repeat([2016, 2017, 2018, 2019, 2020, 2021, 2022, 2022], 25),
                      "ay": [f"20{16 + i // 30}-{1 + i % 12:02d}" for i in range(200)]})
    assert abs(pf(t["getiri"]) - (0.05 / 0.02)) < 1e-12
    k = kabul(t, 1.5, 1000, 5)
    assert k["pf"][1] and k["beklenti"][1] and k["rastgele"][1] and not k["islem"][1]
    f, eg, temiz = _panel(n_hisse=30, n=700, tohum=11)
    tr = calistir(f, eg, temiz, "ortalamaya_donus", MR, K, tohum=2)
    tr["yil"] = pd.to_datetime(tr["giris_tarihi"]).dt.year
    kr = kabul(tr, 1.5, 1000, 2)
    assert not kr["rastgele"][1], "rastgele yürüyüşte seçim becerisi 'kanıtlanmamalı'"
    print(f"✓ 6) kabul aritmetiği elle aynı; rastgele yürüyüş verisinde 'rastgeleden iyi' ölçütü GEÇMEZ "
          f"(fark {100 * kr['rastgele'][0][0]:+.2f}%)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_") and callable(fn):
            fn()
    print("Tüm kısa vadeli motor testleri geçti.")
