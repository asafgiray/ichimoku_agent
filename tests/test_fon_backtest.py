"""
tests/test_fon_backtest.py — Faz 6, Adım 6.5: fon geçmiş indirme + aylık fon testi (look-ahead, elle hesap)

Çalıştır:  python tests/test_fon_backtest.py   (internetsiz; sentetik veri)
"""
import logging
import sys
import tempfile
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fon_backtest import basarili, calistir, donem_getirisi, genis_panel, ozet, sinyal_tablosu  # noqa
from fon_veri import FonVeriHatasi   # noqa: E402

logging.disable(logging.CRITICAL)
AG = []
urllib.request.urlopen = lambda *a, **k: AG.append(a) or (_ for _ in ()).throw(OSError("ağ yasak"))

TARIH = pd.bdate_range("2021-12-01", "2024-03-29")


def sentetik():
    """Hisse sınıfı 10 fon (H0 en zayıf ... H9 en güçlü, kalıcı eğim), para piyasası 5 fon (sabit küçük getiri),
    1 fon veri hatası (tek günlük x3 sıçrama)."""
    n = len(TARIH)
    satir, meta = [], []
    for i in range(10):
        f = 100 * np.exp(np.cumsum(np.full(n, -0.0008 + 0.0003 * i)))
        satir.append(pd.DataFrame({"kod": f"H{i}", "date": TARIH, "fiyat": f}))
        meta.append({"kod": f"H{i}", "unvan": f"H{i} PORTFÖY HİSSE SENEDİ FONU", "kategori": "Hisse Senedi Şemsiye Fonu",
                     "risk": 6, "tefas": True})
    for i in range(5):
        f = 100 * np.exp(np.cumsum(np.full(n, 0.0004 + 0.00001 * i)))
        satir.append(pd.DataFrame({"kod": f"P{i}", "date": TARIH, "fiyat": f}))
        meta.append({"kod": f"P{i}", "unvan": f"P{i} PORTFÖY PARA PİYASASI FONU", "kategori": "Para Piyasası Şemsiye Fonu",
                     "risk": 1, "tefas": True})
    bozuk = np.full(n, 100.0)
    bozuk[300] = 300.0
    satir.append(pd.DataFrame({"kod": "BOZ", "date": TARIH, "fiyat": bozuk}))
    meta.append({"kod": "BOZ", "unvan": "BOZ PORTFÖY HİSSE SENEDİ FONU", "kategori": "Hisse Senedi Şemsiye Fonu",
                 "risk": 6, "tefas": True})
    return pd.concat(satir, ignore_index=True), pd.DataFrame(meta)


def test_indirme_devam_ve_durma():
    import fon_gecmis as fg
    from fon_veri import FonVeri
    from test_fon import ornek_liste
    dizin = Path(tempfile.mkdtemp())
    fv = FonVeri(dizin / "anlik", lambda: ornek_liste(), fiyat_getir=lambda k: [])
    istek = []

    def getir(kod, ay):
        istek.append(kod)
        assert ay == 60
        if kod == "A1":
            return []
        return [{"tarih": "2024-01-02", "fiyat": 1.0}, {"tarih": "2024-01-03", "fiyat": 1.1}]
    s = fg.indir(dizin / "g", getir, fv, bekle=lambda x: None, yaz=lambda *a: None)
    toplam = len(pd.read_parquet(dizin / "g" / "_meta.parquet"))
    assert s["tamam"] == toplam - 1 and s["bos"] == 1 and (dizin / "g" / "A1.bos").exists()
    n = len(istek)
    fg.indir(dizin / "g", getir, fv, bekle=lambda x: None, yaz=lambda *a: None)
    assert len(istek) == n, "kaldığı yerden devam: inenler yeniden istenmez"

    def hep_hata(kod, ay):
        raise FonVeriHatasi("bağlantı kapandı")
    dizin2 = Path(tempfile.mkdtemp())
    s2 = fg.indir(dizin2, hep_hata, fv, bekle=lambda x: None, yaz=lambda *a: None)
    assert s2["hata"] == 5, "art arda 5 hatada durur (TEFAS'ı zorlamayız)"
    p = fg.panel_olustur(dizin / "g", dizin / "panel.parquet")
    assert p["kod"].nunique() == toplam - 1
    print("✓ 1) indirme: 5 yıllık istek, boş fon işaretlenir, kaldığı yerden devam eder, art arda 5 hatada durur; "
          "panel birleştirilir")


def test_donem_getirisi_ve_kalite():
    uzun, meta = sentetik()
    g, sic = genis_panel(uzun)
    assert list(sic.columns[sic.any()]) == ["BOZ"], "günlük ±%40 sıçrama işaretlenir"
    from fon_backtest import _sicrama_var
    sic_gun = TARIH[300]
    for s, beklenen in ((sic_gun - pd.Timedelta(days=1), False), (sic_gun, True),
                        (sic_gun + pd.DateOffset(months=12), True), (sic_gun + pd.DateOffset(months=14), False)):
        assert bool(_sicrama_var(sic, s - pd.DateOffset(months=13), s)["BOZ"]) is beklenen, s
    assert not _sicrama_var(sic, TARIH[0], TARIH[-1]).drop("BOZ").any()
    s = pd.Timestamp("2023-06-30")
    r = donem_getirisi(g, s, 3)
    taban = g.index[g.index <= s - pd.DateOffset(months=3)][-1]
    assert abs(r["H5"] - (g.at[s, "H5"] / g.at[taban, "H5"] - 1) * 100) < 1e-9
    assert donem_getirisi(g, pd.Timestamp("2022-06-30"), 12).isna().all(), "1 yıllık taban yoksa getiri yok"
    print("✓ 2) dönem getirisi elle aynı (takvim ayı, taban yoksa NaN); sıçramalı fon yalnız sıçramadan sonraki "
          "13 ayın sinyallerinde dışlanır (öncesinde değil -> look-ahead yok)")


def test_look_ahead_yok():
    uzun, meta = sentetik()
    g, _ = genis_panel(uzun)
    s = pd.Timestamp("2023-06-30")
    once = sinyal_tablosu(g, meta, s)
    bozuk = g.copy()
    bozuk.loc[bozuk.index > s] *= np.random.default_rng(1).uniform(0.5, 2.0, size=bozuk.loc[bozuk.index > s].shape)
    sonra = sinyal_tablosu(bozuk, meta, s)
    pd.testing.assert_frame_equal(once, sonra)
    print("✓ 3) look-ahead yok: s'den sonraki fiyatlar değişse de s'deki sinyal tablosu aynı")


def test_aylik_getiri_elle():
    uzun, meta = sentetik()
    ay = calistir(uzun, meta, "2022-12-01", "2023-11-30", gecikme=2)
    assert len(ay) == 12 and (ay["n_al"] > 0).all()
    g, _ = genis_panel(uzun)
    r = ay.iloc[3]
    from fon_analiz import puanla
    s = pd.Timestamp(r["sinyal"])
    p = puanla(sinyal_tablosu(g, meta, s))
    al = sorted(p.loc[(p["etiket"] == "AL") & (p["sinif"] != "Para piyasası"), "kod"])
    assert al and set(al) <= {"H7", "H8", "H9"}, al
    a, b = pd.Timestamp(r["alim"]), pd.Timestamp(r["satim"])
    assert g.index.get_loc(a) == g.index.get_loc(s) + 2, "alım = sinyal + 2 işlem günü"
    port = np.mean([g.at[b, k] / g.at[a, k] - 1 for k in al])
    ppf = np.median([g.at[b, f"P{i}"] / g.at[a, f"P{i}"] - 1 for i in range(5)])
    assert abs(r["port"] - port) < 1e-12 and abs(r["ppf"] - ppf) < 1e-12
    o = ozet(ay)
    assert o["fazla_ppf_yillik"] > 3 and o["t"] > 2 and basarili(o)
    assert abs(o["fazla_ppf_yillik"] - ay["fazla_ppf"].mean() * 1200) < 1e-9
    print("✓ 4) aylık test elle aynı: AL = kalıcı güçlü fonlar, alım sinyal+2 gün, portföy ve PPF medyanı, "
          "yıllık fazla getiri ve t; güçlü sentetik eğilimde ölçüt GEÇER")


def test_rastgele_veride_gecmez():
    rng = np.random.default_rng(7)
    uzun, meta = sentetik()
    uzun = uzun[uzun["kod"] != "BOZ"].copy()
    for k in uzun["kod"].unique():
        m = uzun["kod"] == k
        if k.startswith("H"):
            uzun.loc[m, "fiyat"] = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, m.sum())))
    ay = calistir(uzun, meta, "2022-12-01", "2024-01-31")
    o = ozet(ay)
    assert not basarili(o), o
    print(f"✓ 5) kalıcılığı olmayan rastgele veride ölçüt GEÇMEZ (t = {o['t']:.2f}) — test kendini kandırmıyor")


def test_sinif_rotasyonu_elle():
    from fon_backtest import calistir_rotasyon
    uzun, meta = sentetik()
    uzun = uzun[uzun["kod"] != "BOZ"]
    n = len(TARIH)
    ek, em = [], []
    for ad, kat, unvan, egim in (("G", "Kıymetli Madenler Şemsiye Fonu", "ALTIN FONU", 0.002),
                                 ("D", "Borçlanma Araçları Şemsiye Fonu", "EUROBOND FONU", -0.001)):
        for i in range(5):
            ek.append(pd.DataFrame({"kod": f"{ad}{i}", "date": TARIH,
                                    "fiyat": 100 * np.exp(np.cumsum(np.full(n, egim + 0.00002 * i)))}))
            em.append({"kod": f"{ad}{i}", "unvan": f"{ad}{i} PORTFÖY {unvan}", "kategori": kat, "risk": 4, "tefas": True})
    uzun = pd.concat([uzun, *ek], ignore_index=True)
    meta = pd.concat([meta, pd.DataFrame(em)], ignore_index=True)
    siniflar = ["Hisse", "Kıymetli maden", "Döviz/Eurobond"]
    ay = calistir_rotasyon(uzun, meta, "2022-12-01", "2023-11-30", siniflar)
    assert len(ay) == 12
    assert all("Kıymetli maden" in x and "Döviz/Eurobond" not in x for x in ay["siniflar"]), list(ay["siniflar"])
    g, _ = genis_panel(uzun)
    r = ay.iloc[2]
    a, b = pd.Timestamp(r["alim"]), pd.Timestamp(r["satim"])
    sepet = {p: np.mean([g.at[b, f"{p}{i}"] / g.at[a, f"{p}{i}"] - 1 for i in range(rng)])
             for p, rng in (("G", 5), ("D", 5), ("H", 10))}
    secili = [{"Kıymetli maden": "G", "Hisse": "H", "Döviz/Eurobond": "D"}[x] for x in r["siniflar"].split(", ")]
    assert abs(r["port"] - np.mean([sepet[p] for p in secili])) < 1e-12
    assert abs(r["sinif_bench"] - np.mean(list(sepet.values()))) < 1e-12, "kıyas: 3 sınıfın eşit ağırlıklı sepeti"
    # look-ahead: s sonrası fiyatlar bozulunca seçim değişmez
    s = pd.Timestamp(r["sinyal"])
    bozuk = uzun.copy()
    m = bozuk["date"] > s
    bozuk.loc[m, "fiyat"] *= np.random.default_rng(3).uniform(0.3, 3.0, m.sum())   # gelecekte dev sıçramalar
    ay2 = calistir_rotasyon(bozuk, meta, str(s.date()), str(s.date()), siniflar)
    assert ay2.iloc[0]["siniflar"] == r["siniflar"]
    print("✓ 7) sınıf rotasyonu elle aynı: yükselen sınıf seçilir, düşen seçilmez; getiri = sınıf sepeti; "
          "kıyas = hep yatırımda sepeti; s sonrası fiyat seçimi değiştirmez")


if __name__ == "__main__":
    for ad, f in list(globals().items()):
        if ad.startswith("test_") and callable(f):
            f()
    assert not AG, f"Test gerçek ağa çıkmaya çalıştı: {AG}"
    print("✓ 8) hiçbir test gerçek ağa çıkmadı")
    print("Tüm fon araştırma testleri geçti.")
