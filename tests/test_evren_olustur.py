"""
tests/test_evren_olustur.py — Faz 1, Adım 5 sentetik testleri (internet/veri gerektirmez)

Çalıştır:  python tests/test_evren_olustur.py
Her test, kuralın BİR maddesini bilinen cevabı olan uydurma veriyle sınar.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from evren_olustur import evren_olustur, gunluk_evren   # noqa: E402

SEANSLAR = pd.bdate_range("2020-01-01", "2020-06-30")
AYAR = {"likidite_penceresi_gun": 20, "min_gecmis_orani": 0.8, "baslangic": "2020-01-01",
        "min_fiyat_usd": 10, "min_medyan_dolar_hacim_usd": 1_000_000, "max_hisse": 3,
        "tek_hisse_sinifi": True, "hisse_sinifi_gruplari": [["GOOGL", "GOOG"]]}


def seri(kimlik, fiyat, hacim, bas=None):
    gun = SEANSLAR if bas is None else SEANSLAR[SEANSLAR >= bas]
    f = np.full(len(gun), fiyat, float) if np.isscalar(fiyat) else np.asarray(fiyat, float)
    return pd.DataFrame({"kimlik": kimlik, "date": gun, "close": f, "volume": float(hacim)})


def temiz_satir(kimlik, symbol, bas="2020-01-01", son="2020-06-30", durum="temiz"):
    return {"kimlik": kimlik, "symbol": symbol, "kullan_bas": pd.Timestamp(bas),
            "kullan_son": pd.Timestamp(son), "durum": durum}


def calistir(raw_list, temiz_list, ayar=AYAR):
    raw = pd.concat(raw_list, ignore_index=True)
    return evren_olustur(raw, pd.DataFrame(temiz_list), ayar)


def test_fiyat_ve_likidite():
    ev, _ = calistir(
        [seri("A@g", 50, 100_000), seri("UCUZ@g", 5, 10_000_000), seri("SIG@g", 50, 1_000)],
        [temiz_satir("A@g", "A"), temiz_satir("UCUZ@g", "UCUZ"), temiz_satir("SIG@g", "SIG")])
    mart = set(ev[ev["ay"] == "2020-03"]["kimlik"])
    assert mart == {"A@g"}, mart            # UCUZ fiyattan, SIG likiditeden elenir
    print("OK  fiyat (<10$) ve likidite (<1M$) filtresi")


def test_look_ahead_yok():
    # B'nin fiyatı tam ayın İLK seansında (gecerli_bas) 5$ -> 50$ sıçrıyor.
    # Karar önceki kapanışla (5$) verilmeli -> Nisan'da seçilMEmeli. Kod yanlışlıkla
    # gecerli_bas verisini kullansaydı 50$ görür ve seçerdi: test bu hatayı yakalar.
    ilk_nisan = SEANSLAR[SEANSLAR.month == 4][0]
    f = np.where(SEANSLAR >= ilk_nisan, 50.0, 5.0)
    ev, _ = calistir([seri("B@g", f, 1_000_000)], [temiz_satir("B@g", "B")])
    assert "B@g" not in set(ev[ev["ay"] == "2020-04"]["kimlik"]), "gecerli_bas verisi kullanılmış!"
    assert "B@g" in set(ev[ev["ay"] == "2020-05"]["kimlik"])
    assert (ev["karar_tarihi"] < ev["gecerli_bas"]).all()
    print("OK  look-ahead yok: karar, ayın ilk seansından ÖNCEKİ kapanışla veriliyor")


def test_fiyat_karar_gunu():
    # Fiyat Mart'ın son seansında 9$'a düşüyor -> Nisan'da elenir, Mayıs'ta 12$ ile döner
    f = np.full(len(SEANSLAR), 20.0)
    son_mart = SEANSLAR[SEANSLAR.month == 3][-1]
    f[SEANSLAR == son_mart] = 9.0
    f[SEANSLAR >= SEANSLAR[SEANSLAR.month == 4][-1]] = 12.0
    ev, _ = calistir([seri("C@g", f, 1_000_000)], [temiz_satir("C@g", "C")])
    aylar = set(ev[ev["kimlik"] == "C@g"]["ay"])
    assert "2020-04" not in aylar and "2020-05" in aylar, aylar
    print("OK  fiyat filtresi karar günü HAM kapanışına bakıyor")


def test_sinif_tekillestirme_ve_siralama():
    ev, _ = calistir(
        [seri("GOOGL@g", 100, 50_000), seri("GOOG@g", 100, 40_000),
         seri("X@g", 100, 30_000), seri("Y@g", 100, 20_000), seri("Z@g", 100, 10_000)],
        [temiz_satir(k + "@g", k) for k in ("GOOGL", "GOOG", "X", "Y", "Z")])
    m = ev[ev["ay"] == "2020-03"].sort_values("sira")
    assert list(m["symbol"]) == ["GOOGL", "X", "Y"], list(m["symbol"])   # GOOG düştü, max 3
    print("OK  hisse sınıfı tekilleştirme (GOOG düştü) + en likit max_hisse")


def test_yetersiz_gecmis_ve_pencere():
    # D 2020-03-20'de başlıyor: Nisan kararında 20 seansın 80%'i (16) yok -> elenir
    # E'nin kullanım penceresi Mayıs ortasında bitiyor (endeksten çıkış)
    ev, _ = calistir(
        [seri("D@g", 50, 1_000_000, bas="2020-03-20"), seri("E@g", 50, 1_000_000)],
        [temiz_satir("D@g", "D", bas="2020-03-20"), temiz_satir("E@g", "E", son="2020-05-15")])
    assert "D@g" not in set(ev[ev["ay"] == "2020-04"]["kimlik"])
    assert "D@g" in set(ev[ev["ay"] == "2020-05"]["kimlik"])
    assert "E@g" in set(ev[ev["ay"] == "2020-05"]["kimlik"])
    assert "E@g" not in set(ev[ev["ay"] == "2020-06"]["kimlik"])
    g = gunluk_evren(ev, pd.DataFrame([temiz_satir("D@g", "D", bas="2020-03-20"),
                                       temiz_satir("E@g", "E", son="2020-05-15")]), SEANSLAR)
    e_gunleri = g[g["kimlik"] == "E@g"]["date"]
    assert e_gunleri.max() == pd.Timestamp("2020-05-15"), e_gunleri.max()
    print("OK  yetersiz geçmiş elenir; ay ortası çıkış günlük evrende o gün biter")


def test_kullanilamaz_durum():
    ev, _ = calistir([seri("K@g", 50, 1_000_000)], [temiz_satir("K@g", "K", durum="kullanilamaz")])
    assert ev.empty or "K@g" not in set(ev["kimlik"])
    print("OK  'kullanilamaz' durumundaki dönem evrene girmez")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTÜM TESTLER GEÇTİ")
