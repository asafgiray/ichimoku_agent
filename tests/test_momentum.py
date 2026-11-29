"""
tests/test_momentum.py — Plan B: 12-1 momentum, işlem yolları, portföy ve kasa kesimi testleri

Çalıştır:  python tests/test_momentum.py
Sentetik dünya: 2020 iş günleri; ay takvimi karar = önceki ayın son seansı, geçerli = ayın ilk seansı.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from backtest_momentum import SPY, egri_ozeti, kur, portfoy, sinyal_duzeyi   # noqa: E402
from momentum import (VARSAYILAN, IslemMotoru, aylik_siralar, momentum_12_1,   # noqa: E402
                      kapali_aylar, net_sonuc, oynaklik, sinyal_islemleri)

GUN = pd.bdate_range("2020-01-01", "2020-12-31")
P = {**VARSAYILAN, "rastgele_cekilis": 3}


def takvim(gunler=GUN):
    s = pd.Series(gunler)
    ay = s.dt.to_period("M")
    ilk, son = s.groupby(ay).first(), s.groupby(ay).last()
    t = pd.DataFrame({"ay": [str(a) for a in ilk.index[1:]], "karar_tarihi": son.values[:-1],
                      "gecerli_bas": ilk.values[1:]})
    return t


T = takvim()


def seri(kimlik, kapanis, acilis=None, dusuk=None, gunler=GUN):
    c = np.asarray(kapanis, float)
    o = c.copy() if acilis is None else np.asarray(acilis, float)
    lo = np.minimum(o, c) if dusuk is None else np.asarray(dusuk, float)
    return pd.DataFrame({"kimlik": kimlik, "date": gunler[:len(c)], "open": o, "high": np.maximum(o, c),
                         "low": lo, "close": c})


def pencere(kimlik, bas="2019-01-01", son="2030-12-31"):
    return pd.DataFrame([{"kimlik": kimlik, "kullan_bas": pd.Timestamp(bas), "kullan_son": pd.Timestamp(son),
                          "durum": "temiz"}])


def siralar_el(kayit):
    """kayit: {ay: {kimlik: sira}} -> siralar tablosu."""
    r = []
    for ay, d in kayit.items():
        tk = T[T["ay"] == ay].iloc[0]
        for k, s in d.items():
            r.append({"ay": ay, "karar_tarihi": tk["karar_tarihi"], "gecerli_bas": tk["gecerli_bas"],
                      "kimlik": k, "mom": 1.0 / s, "sira": s})
    return pd.DataFrame(r)


def gun(ay):
    return pd.Timestamp(T.loc[T["ay"] == ay, "gecerli_bas"].iloc[0])


def i_of(tarih):
    return int(GUN.get_loc(pd.Timestamp(tarih)))


# ----------------------------------------------------------------------------- 1) momentum
def test_momentum_elle():
    n = 300
    c = np.arange(1, n + 1, dtype=float)           # kapanış(t) = t + 1
    f = seri("A", c, gunler=pd.bdate_range("2019-01-01", periods=n))
    m = momentum_12_1(f)
    assert m.iloc[:252].isna().all(), "252. bardan önce momentum olmamalı"
    assert abs(m.iloc[252] - (c[231] / c[0] - 1)) < 1e-12          # 232/1 - 1
    assert abs(m.iloc[299] - (c[278] / c[47] - 1)) < 1e-12          # 279/48 - 1
    print("✓ 1) 12-1 momentum elle hesapla aynı; ilk geçerli bar 252")


def test_gelecek_bozma():
    gunler = pd.bdate_range("2019-01-01", "2020-12-31")
    rng = np.random.default_rng(1)
    f = pd.concat([seri(k, 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, len(gunler))), gunler=gunler)
                   for k in ("A", "B", "C")], ignore_index=True)
    tk = takvim(gunler)
    ev = tk.merge(pd.DataFrame({"kimlik": ["A", "B", "C"]}), how="cross")
    kes = pd.Timestamp("2020-06-30")
    s1 = aylik_siralar(f, ev)
    f2 = f.copy()
    f2.loc[f2["date"] > kes, "close"] *= rng.uniform(0.2, 5, (f2["date"] > kes).sum())
    s2 = aylik_siralar(f2, ev)
    a = s1[s1["karar_tarihi"] <= kes].reset_index(drop=True)
    b = s2[s2["karar_tarihi"] <= kes].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)
    assert len(a) > 0
    print("✓ 2) gelecek bozulunca geçmiş momentum ve sıralar değişmiyor (look-ahead yok)")


def test_siralama_evren():
    gunler = pd.bdate_range("2019-01-01", "2020-12-31")
    n = len(gunler)
    f = pd.concat([seri("GUCLU", np.linspace(50, 200, n), gunler=gunler),
                   seri("ORTA", np.linspace(100, 130, n), gunler=gunler),
                   seri("ZAYIF", np.linspace(200, 80, n), gunler=gunler),
                   seri("YENI", np.linspace(10, 90, 150), gunler=gunler[-150:]),    # geçmişi kısa
                   seri("DISARI", np.linspace(10, 900, n), gunler=gunler)], ignore_index=True)
    tk = takvim(gunler)
    tk = tk[tk["ay"] == "2020-10"]
    ev = tk.merge(pd.DataFrame({"kimlik": ["GUCLU", "ORTA", "ZAYIF", "YENI"]}), how="cross")  # DISARI evrende değil
    s = aylik_siralar(f, ev)
    assert list(s.sort_values("sira")["kimlik"]) == ["GUCLU", "ORTA", "ZAYIF"], s
    assert list(s["sira"].sort_values()) == [1, 2, 3]
    print("✓ 3) sıralama büyükten küçüğe; evren dışı ve 253 bardan kısa geçmiş sıralanmıyor")


# ----------------------------------------------------------------------------- 2) işlem yolları
def motor_kur(fiyatlar, siralar, pencereler=None, kesim=False):
    f = pd.concat(fiyatlar, ignore_index=True)
    pen = pencereler if pencereler is not None else pd.concat([pencere(k) for k in f["kimlik"].unique()])
    return IslemMotoru(f, siralar, pen, P, takvim=T, donem_kesim=kesim)


def test_tampon():
    c = np.full(len(GUN), 100.0)
    c[i_of(gun("2020-05")):] = 120.0               # mayıs açılışından itibaren 120
    s = siralar_el({"2020-03": {"A": 25}, "2020-04": {"A": 45}, "2020-05": {"A": 70}})
    t = motor_kur([seri("A", c)], s).yol("A", "2020-03")
    assert t["giris_tarihi"] == gun("2020-03") and t["giris_fiyat"] == 100
    assert t["cikis_nedeni"] == "tampon", t
    assert t["cikis_tarihi"] == gun("2020-05"), "sıra > 60 olan ayın karar gününden sonraki ilk seans"
    assert t["cikis_fiyat"] == 120 and abs(t["brut_getiri"] - 0.2) < 1e-12
    print("✓ 4) tampon: 25 -> 45 tutulur, 70 -> karar ertesi açılışta çıkış (+%20)")


def test_siralanmamis_cikis():
    s = siralar_el({"2020-03": {"A": 5}})              # nisanda sıralanmamış (evren dışı / mom yok)
    t = motor_kur([seri("A", np.full(len(GUN), 100.0))], s).yol("A", "2020-03")
    assert t["cikis_nedeni"] == "tampon" and t["cikis_tarihi"] == gun("2020-04")
    print("✓ 5) sonraki ay sıralanmayan hisse tampon kuralıyla çıkar")


def test_stop_gun_ici_ve_gap():
    s = siralar_el({"2020-03": {"A": 1, "B": 1}, "2020-04": {"A": 1, "B": 1}, "2020-05": {"A": 1, "B": 1}})
    e = i_of(gun("2020-03"))
    c = np.full(len(GUN), 100.0)
    lo = c.copy()
    lo[e + 5] = 84.0                                   # gün içi 84 -> stop 85'ten
    o_b = c.copy()
    o_b[e + 7] = 80.0                                  # açılış 80 (gap) -> açılıştan
    m = motor_kur([seri("A", c, dusuk=lo), seri("B", c, acilis=o_b, dusuk=np.minimum(o_b, c))], s)
    a, b = m.yol("A", "2020-03"), m.yol("B", "2020-03")
    assert a["cikis_nedeni"] == "stop" and abs(a["cikis_fiyat"] - 85) < 1e-9 and a["cikis_i"] == e + 5
    assert b["cikis_nedeni"] == "stop_gap" and b["cikis_fiyat"] == 80 and b["cikis_i"] == e + 7
    print("✓ 6) felaket stop: gün içi 85'ten, gap açılışı 80'den")


def test_pencere_ve_donem_sonu():
    s = siralar_el({a: {"A": 1} for a in T["ay"]})
    c = np.linspace(100, 110, len(GUN))
    son = GUN[i_of(gun("2020-06")) + 9]
    m = motor_kur([seri("A", c)], s, pencereler=pencere("A", son=str(son.date())))
    t = m.yol("A", "2020-03")
    assert t["cikis_nedeni"] == "pencere_sonu" and t["cikis_tarihi"] == son and t["cikis_fiyat"] == c[i_of(son)]
    kesik = seri("A", c[: i_of("2020-08-31") + 1])
    t2 = motor_kur([kesik], s[s["karar_tarihi"] <= "2020-08-31"], kesim=True).yol("A", "2020-03")
    assert t2["cikis_nedeni"] == "donem_sonu" and t2["cikis_tarihi"] == pd.Timestamp("2020-08-31")
    print("✓ 7) pencere sonu kapanıştan; dönem kesiminde açık işlem 'donem_sonu' ile kapanır")


def test_sinyal_tekrar_yok_ve_yeniden_giris():
    s = siralar_el({"2020-03": {"A": 3}, "2020-04": {"A": 3}, "2020-05": {"A": 3}, "2020-06": {"A": 3},
                    "2020-07": {"A": 90}})
    e = i_of(gun("2020-04"))
    lo = np.full(len(GUN), 100.0)
    lo[e + 3] = 80.0                                  # nisan ortasında stop
    t = sinyal_islemleri(motor_kur([seri("A", np.full(len(GUN), 100.0), dusuk=lo)], s), s)
    assert list(t["ay"]) == ["2020-03", "2020-05"], t[["ay", "cikis_nedeni"]]
    assert list(t["cikis_nedeni"]) == ["stop", "tampon"]
    assert t.iloc[1]["cikis_tarihi"] == gun("2020-07")
    print("✓ 8) elde varken yeni işlem yok; stop sonrası ertesi ay yeniden giriş")


def test_net_sonuc():
    t = pd.DataFrame({"giris_fiyat": [100.0], "cikis_fiyat": [110.0]})
    r = net_sonuc(t, 300, 1.5, 0.10, 0.15).iloc[0]
    beklenen = 300 * (110 * 0.999 / (100 * 1.001) - 1) - 3
    assert abs(r["net_kar_usd"] - beklenen) < 1e-9 and abs(r["R"] - beklenen / 45) < 1e-9
    print(f"✓ 9) net sonuç elle aynı: +%10 brüt -> {r['net_kar_usd']:+.2f} $ = {r['R']:+.3f} R")


# ----------------------------------------------------------------------------- 3) portföy
def test_portfoy_slot_ve_stop_nakit():
    c = np.full(len(GUN), 100.0)
    e = i_of(gun("2020-03"))
    lo = c.copy()
    lo[e + 4] = 80.0                                   # B mart ortasında stop
    s = siralar_el({"2020-03": {"A": 1, "B": 2, "C": 3, "D": 4},
                    "2020-04": {"A": 1, "C": 3, "D": 4, "B": 50},   # B stop sonrası sıra 50: aday değil
                    "2020-05": {"A": 1, "C": 3, "D": 4, "B": 50}})
    f = [seri(k, c) for k in "ACD"] + [seri("B", c, dusuk=lo), seri(SPY, c)]
    m = motor_kur(f, s)
    oz, pis = portfoy(m, s, P, {"komisyon": 0.0, "kayma": 0.0})
    mart = pis[pis["giris_tarihi"] == gun("2020-03")]
    assert sorted(mart["kimlik"]) == ["A", "B", "C"], "en iyi 3 sıra"
    assert np.allclose(mart["tutar"], 300)
    nisan = pis[pis["giris_tarihi"] == gun("2020-04")]
    assert list(nisan["kimlik"]) == ["D"], "stop olan slot ertesi ay, elde olmayan ve sırası <= 30 olan en iyiyle dolar"
    assert abs(nisan["tutar"].iloc[0] - 255) < 1e-9, "hedef = (nakit 255 + 600) / 3 = 285 -> nakit 255 ile sınırlı"
    stop_gunu = GUN[e + 4]
    assert abs(oz.loc[stop_gunu] - 855) < 1e-9 and abs(oz.loc[gun("2020-04") - pd.Timedelta(days=1):].iloc[0] - 855) < 1e-9
    assert abs(oz.iloc[-1] - 855) < 1e-9 and abs(oz.iloc[0] - 900) < 1e-9
    print("✓ 10) portföy: en iyi 3 slot, stop -> nakit ertesi aya kadar bekler, özsermaye 900 -> 855")


def test_kasa_kesimi_sizinti_yok():
    """IS sonuçları kesimden sonraki fiyatlardan HİÇ etkilenmemeli (ADR-027)."""
    gunler = pd.bdate_range("2019-01-01", "2020-12-31")
    rng = np.random.default_rng(7)
    ks = [f"H{i}" for i in range(12)]
    f = pd.concat([seri(k, 50 * np.cumprod(1 + rng.normal(0.0008, 0.02, len(gunler))), gunler=gunler)
                   for k in ks + [SPY]], ignore_index=True)
    f["low"] = f["close"] * 0.99
    tk = takvim(gunler)
    ev = tk.merge(pd.DataFrame({"kimlik": ks}), how="cross")
    tem = pd.concat([pencere(k) for k in ks])
    p = {**P, "giris_sira": 3, "cikis_sira": 6}
    kes = pd.Timestamp("2020-08-31")
    mal = {"komisyon": 1.5, "kayma": 0.1}

    def calis(fiyat):
        m, s, e = kur(fiyat, ev, tem, p, kesim=kes)
        return sinyal_duzeyi(m, s, e, p, mal), portfoy(m, s, p, mal)[0]
    t1, o1 = calis(f)
    f2 = f.copy()
    sonra = f2["date"] > kes
    for col in ("open", "low", "close"):
        f2.loc[sonra, col] *= 0.3                     # kasa döneminde çöküş
    t2, o2 = calis(f2)
    pd.testing.assert_frame_equal(t1, t2)
    pd.testing.assert_series_equal(o1, o2)
    assert len(t1) > 0 and (t1["cikis_tarihi"] <= kes).all()
    assert "donem_sonu" in set(t1["cikis_nedeni"])
    print(f"✓ 11) kasa kesimi: {len(t1)} IS işlemi, kesim sonrası çöküşten etkilenmiyor; açıklar 'donem_sonu'")


def test_dusus_donemi():
    oz = pd.Series([100, 80, 90, 84, 100, 120, 100, 130], index=pd.bdate_range("2020-01-01", periods=8), dtype=float)
    e = egri_ozeti(oz)
    assert e["dd15_olay"] == 2, "eşik çevresinde salınım (80 -> 90 -> 84) tek dönem sayılmalı"
    assert abs(e["max_dd"] + 0.20) < 1e-12
    print("✓ 12) %15 düşüş işareti dönem başına bir kez sayılıyor; maks. DD -%20")


# ----------------------------------------------------------------------------- 4) Tur 7: oynaklık ayarı
def test_oynaklik_elle():
    rng = np.random.default_rng(3)
    n = 300
    c = 100 * np.cumprod(1 + rng.normal(0, 0.02, n))
    f = seri("A", c, gunler=pd.bdate_range("2019-01-01", periods=n))
    v = oynaklik(f)
    r = c[1:] / c[:-1] - 1                              # r[j-1] = getiri(j)
    assert v.iloc[:252].isna().all(), "252. bardan önce oynaklık olmamalı"
    for t in (252, 299):
        el = np.std(r[t - 251 - 1: t - 21], ddof=1)    # getiri(t-251) .. getiri(t-21)
        assert abs(v.iloc[t] - el) < 1e-12, (t, v.iloc[t], el)
    f2 = f.copy()
    f2.loc[270:, "close"] *= 3                          # gelecek bozulur
    assert np.allclose(oynaklik(f2).iloc[:270].dropna(), v.iloc[:270].dropna())
    print("✓ 13) oynaklık elle aynı (231 getiri, t-251..t-21); ilk geçerli bar 252; look-ahead yok")


def test_oynaklik_siralamayi_degistirir():
    gunler = pd.bdate_range("2019-01-01", "2020-12-31")
    n = len(gunler)
    rng = np.random.default_rng(5)
    trend = np.linspace(0, 1, n)
    sakin = 100 * np.exp(0.6 * trend + rng.normal(0, 0.003, n))          # +%82, düşük oynaklık
    oynak = 100 * np.exp(0.8 * trend + np.cumsum(rng.normal(0, 0.03, n)) * 0.3)
    f = pd.concat([seri("SAKIN", sakin, gunler=gunler), seri("OYNAK", oynak, gunler=gunler)], ignore_index=True)
    tk = takvim(gunler)
    ev = tk[tk["ay"] == "2020-10"].merge(pd.DataFrame({"kimlik": ["SAKIN", "OYNAK"]}), how="cross")
    s1 = aylik_siralar(f, ev, P).set_index("kimlik")
    s2 = aylik_siralar(f, ev, {**P, "skor": "mom_vol"}).set_index("kimlik")
    assert s2.loc["SAKIN", "vol"] < s2.loc["OYNAK", "vol"]
    assert s2.loc["SAKIN", "sira"] == 1, "oynaklık ayarında sakin hisse öne geçmeli"
    assert (s1["skor"] == s1["mom"]).all() and s1["vol"].isna().all(), "skor='mom' Tur 6 ile aynı kalmalı"
    print(f"✓ 14) skor=mom_vol: sakin hisse 1. (Tur 6 sırası: SAKIN {s1.loc['SAKIN', 'sira']}, "
          f"OYNAK {s1.loc['OYNAK', 'sira']}); skor=mom Tur 6 ile birebir")


# ----------------------------------------------------------------------------- 5) Tur 8: rejim filtresi
def test_rejim_aylari():
    gunler = pd.bdate_range("2019-01-01", "2020-12-31")
    n = len(gunler)
    c = np.r_[np.linspace(100, 150, n - 200), np.linspace(150, 90, 200)]   # son 200 seans düşüş
    spy = seri(SPY, c, gunler=gunler)
    tk = takvim(gunler)
    k = kapali_aylar(spy, tk, {**P, "rejim": "spy_sma200"})
    s = spy.set_index("date")["close"]
    sma = s.rolling(200).mean()
    el = {r.ay for r in tk.itertuples() if pd.notna(sma[r.karar_tarihi]) and s[r.karar_tarihi] <= sma[r.karar_tarihi]}
    assert k == el and len(k) > 0
    assert all(a > "2019-11" for a in k), "SMA200 yokken (2019 ilk 199 bar) filtre uygulanmaz"
    assert kapali_aylar(spy, tk, P) == set(), "rejim='yok' hiçbir ayı kapatmaz"
    spy2 = spy.copy()
    son_karar = tk.loc[tk["ay"] == "2020-06", "karar_tarihi"].iloc[0]
    spy2.loc[spy2["date"] > son_karar, "close"] *= 10
    assert {a for a in kapali_aylar(spy2, tk, {**P, "rejim": "spy_sma200"}) if a <= "2020-06"} == \
        {a for a in k if a <= "2020-06"}, "gelecek SPY fiyatı geçmiş kararı değiştirmemeli"
    print(f"✓ 15) rejim: SPY <= SMA200 olan {len(k)} ay kapalı; SMA200 yokken açık; look-ahead yok")


def test_rejim_giris_keser_cikisi_kesmez():
    s = siralar_el({"2020-03": {"A": 5, "B": 6}, "2020-04": {"A": 5, "B": 6}, "2020-05": {"A": 90, "B": 6},
                    "2020-06": {"B": 90}})
    f = [seri("A", np.full(len(GUN), 100.0)), seri("B", np.full(len(GUN), 100.0)), seri(SPY, np.full(len(GUN), 100.0))]
    m = motor_kur(f, s)
    m.giris_kapali = {"2020-04", "2020-05"}
    t = sinyal_islemleri(m, s)
    assert list(t["ay"]) == ["2020-03", "2020-03"]
    a = t.set_index("kimlik")
    assert a.loc["A", "cikis_tarihi"] == gun("2020-05"), "kapalı ayda da tampon çıkışı çalışmalı"
    oz, pis = portfoy(m, s, P, {"komisyon": 0.0, "kayma": 0.0})
    assert set(pis["ay"]) == {"2020-03"}, "kapalı aylarda portföy yeni slot doldurmaz"
    print("✓ 16) rejim kapalıyken yeni giriş yok, eldeki işlem tamponla çıkmaya devam ediyor")


# ----------------------------------------------------------------------------- 6) Tur 9: stop yok
def test_stop_yok():
    s = siralar_el({"2020-03": {"A": 1}, "2020-04": {"A": 1}, "2020-05": {"A": 90}})
    e = i_of(gun("2020-03"))
    c = np.full(len(GUN), 100.0)
    c[e + 3: e + 10] = 50.0                              # -%50 çöküş, sonra toparlanma
    o = c.copy()
    f = pd.concat([seri("A", c, acilis=o)], ignore_index=True)
    stoplu = IslemMotoru(f, s, pencere("A"), P, takvim=T).yol("A", "2020-03")
    stopsuz = IslemMotoru(f, s, pencere("A"), {**P, "felaket_stop": 0.0}, takvim=T).yol("A", "2020-03")
    assert stoplu["cikis_nedeni"] == "stop_gap" and stoplu["cikis_fiyat"] == 50
    assert stopsuz["cikis_nedeni"] == "tampon" and stopsuz["cikis_tarihi"] == gun("2020-05")
    assert stopsuz["cikis_fiyat"] == 100
    r = net_sonuc(pd.DataFrame([stopsuz]), 300, 0, 0, felaket_stop=0.0)
    assert r["stop_yuzde"].iloc[0] == 0.15 and np.isfinite(r["R"].iloc[0]), "R referansı %15 (bilgi)"
    print("✓ 17) felaket_stop=0: -%50 çöküşte stop yok, tamponla çıkış; R referansı %15")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm momentum testleri geçti.")
