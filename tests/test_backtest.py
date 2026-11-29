"""
tests/test_backtest.py — Faz 3, Adım 1: işlem simülatörü testleri (elle hesaplanan senaryolar)

Çalıştır:  python tests/test_backtest.py
Bar: (açılış, yüksek, düşük, kapanış, kijun, giriş_sinyali). stop_mesafesi = 4 (aksi belirtilmedikçe).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from backtest import VARSAYILAN, ozet, simule_et   # noqa: E402

P = {**VARSAYILAN, "oos_son": "2030-12-31"}         # test verisi 'açık' sayılmasın diye
KAY = 0.001


def panel(barlar, kimlik="X@g", bas="2020-01-01", sm=4.0, evrende=True):
    d = pd.DataFrame(barlar, columns=["open", "high", "low", "close", "kijun", "giris"])
    d.insert(0, "date", pd.bdate_range(bas, periods=len(d)))
    d.insert(0, "kimlik", kimlik)
    d["stop_mesafesi"] = sm
    d["evrende"] = evrende
    return d


def temiz(kimlik="X@g", bas="2019-01-01", son="2030-12-31"):
    return pd.DataFrame([{"kimlik": kimlik, "kullan_bas": pd.Timestamp(bas),
                          "kullan_son": pd.Timestamp(son), "durum": "temiz"}])


def beklenen_R(giris, cikis, stop_yuzde=0.04, poz=None):
    poz = poz or min(9 / stop_yuzde, 315)
    net = poz * (cikis * (1 - KAY) / (giris * (1 + KAY)) - 1) - 3
    return net / (poz * stop_yuzde)


N = (100, 101, 99, 100, 95, False)          # nötr bar: stop'a değmez, kijun altına inmez


def test_kijun_cikisi_ertesi_acilis():
    t = simule_et(panel([
        (100, 101, 99, 100, 95, True),       # t: sinyal
        (100, 103, 99, 102, 97, False),      # e: giriş 100, stop 96
        (102, 102, 96.5, 97, 98, False),     # kapanış < kijun -> ertesi açılış
        (95, 96, 94, 95, 98, False),         # 95'ten çık (açılış stop altında da olsa: kijun çıkışı)
        N]), temiz(), P)
    r = t.iloc[0]
    assert r["cikis_nedeni"] == "kijun" and r["cikis_fiyat"] == 95 and r["tutma_gun"] == 3
    assert abs(r["R"] - beklenen_R(100, 95)) < 1e-12
    print("OK  Kijun çıkışı: kapanış < kijun -> ertesi açılış; R elle hesapla aynı")


def test_stop_gun_ici_ve_gap():
    t = simule_et(panel([(100, 101, 99, 100, 95, True), (100, 101, 99, 100, 95, False),
                         (99, 100, 95, 97, 95, False), N]), temiz(), P)
    assert t.iloc[0]["cikis_nedeni"] == "stop" and t.iloc[0]["cikis_fiyat"] == 96
    assert abs(t.iloc[0]["R"] - beklenen_R(100, 96)) < 1e-12
    t = simule_et(panel([(100, 101, 99, 100, 95, True), (100, 101, 99, 100, 95, False),
                         (93, 94, 92, 93, 95, False), N]), temiz(), P)
    assert t.iloc[0]["cikis_nedeni"] == "stop_gap" and t.iloc[0]["cikis_fiyat"] == 93
    print("OK  stop: gün içi 96'dan; açılış stop altındaysa (gap) açılıştan (93)")


def test_giris_gunu_stop_ve_ayni_gun_oncelik():
    t = simule_et(panel([(100, 101, 99, 100, 95, True), (100, 100, 95, 95.5, 97, False), N]), temiz(), P)
    r = t.iloc[0]
    assert r["cikis_nedeni"] == "stop" and r["tutma_gun"] == 1      # giriş günü stop + kijun altı -> stop
    print("OK  giriş günü stop olabilir; aynı gün stop ve Kijun -> stop önce")


def test_kucuk_pozisyon_ve_evren_disi():
    t = simule_et(panel([(100, 101, 99, 100, 95, True), N, N], sm=10.0), temiz(), P)
    assert list(t["durum"]) == ["kucuk_pozisyon"]                   # 9 / %10 = 90 $ < 150 $
    t = simule_et(panel([(100, 101, 99, 100, 95, True), N, N], evrende=False), temiz(), P)
    assert t.empty
    print("OK  stop çok geniş (pozisyon < 150 $) atlanır; evren dışı sinyal işlem açmaz")


def test_pozisyon_ust_siniri():
    t = simule_et(panel([(100, 101, 99, 100, 95, True), (100, 101, 99, 100, 95, False),
                         (100, 100, 98.5, 99, 99.5, False), (99, 99, 98.5, 99, 95, False), N], sm=2.0), temiz(), P)
    r = t.iloc[0]
    assert r["pozisyon_usd"] == 315                                  # 9 / %2 = 450 -> 315 $ tavan
    assert abs(r["R"] - beklenen_R(100, 99, 0.02, 315)) < 1e-12      # risk = 315 x %2 = 6,3 $
    print("OK  pozisyon tavanı 315 $ (%35); R gerçek riske (6,3 $) göre")


def test_cakisan_sinyal_atlanir_cikis_gunu_alinir():
    t = simule_et(panel([
        (100, 101, 99, 100, 95, True),       # 0: sinyal A
        (100, 101, 99, 100, 95, False),      # 1: giriş A
        (100, 101, 99, 100, 95, True),       # 2: sinyal B -> A açık, ATLANIR
        (100, 101, 99, 94.5, 95, False),     # 3: kapanış < kijun
        (95, 101, 94.5, 100, 95, True),      # 4: A açılışta çıkar; aynı gün sinyal C -> ALINIR
        N, N]), temiz(), P)
    k = t[t["durum"] == "kapandi"]
    assert len(k) == 2 and list(k["sinyal_tarihi"].dt.day) == [1, 7]     # 2020-01-01 (0) ve 01-07 (4)
    print("OK  açık işlem varken yeni sinyal atlanır; çıkış günündeki sinyal alınır")


def test_pencere_sonu_ve_veri_sonu_ve_acik():
    b = [(100, 101, 99, 100, 95, True)] + [N] * 5
    t = simule_et(panel(b), temiz(son="2020-01-03"), P)          # pencere 3. barda biter
    r = t.iloc[0]
    assert r["cikis_nedeni"] == "pencere_sonu" and str(r["cikis_tarihi"].date()) == "2020-01-03"
    t = simule_et(panel(b), temiz(), P)                          # veri erken biter (2020)
    assert t.iloc[0]["cikis_nedeni"] == "veri_sonu"
    t = simule_et(panel(b), temiz(), {**P, "oos_son": "2020-01-08"})   # veri sonu = backtest sonu
    assert t.iloc[0]["durum"] == "acik"
    assert ozet(t)["islem"] == 0
    print("OK  pencere sonu kapanıştan çıkış; erken biten seri 'veri_sonu'; dönem sonu 'açık' (sayılmaz)")


def test_kapanis_stop_tipi():
    b = [(100, 101, 99, 100, 95, True), (100, 101, 99, 100, 95, False),
         (99, 100, 94, 97, 95, False),       # gün içi 94'e indi ama kapanış 97 > 96 -> devam
         (97, 98, 95, 95.5, 95, False),      # kapanış 95,5 <= 96 -> ertesi açılış
         (95, 96, 94, 95, 95, False), N]
    t = simule_et(panel(b), temiz(), {**P, "stop_tipi": "kapanis"})
    r = t.iloc[0]
    assert r["cikis_nedeni"] == "stop_kapanis" and r["cikis_fiyat"] == 95
    t = simule_et(panel(b), temiz(), P)
    assert t.iloc[0]["cikis_nedeni"] == "stop" and t.iloc[0]["cikis_fiyat"] == 96
    print("OK  stop_tipi='kapanis' kapanışa bakar, ertesi açılışta çıkar; 'gun_ici' ile farkı doğru")


def test_donem_etiketi_ve_gelecek_bagimsizligi():
    b = [(100, 101, 99, 100, 95, True), (100, 101, 99, 100, 95, False),
         (100, 101, 99, 94, 95, False), (95, 96, 94, 95, 95, False)] + [N] * 6
    t1 = simule_et(panel(b, bas="2022-12-30"), temiz(), P)
    assert t1.iloc[0]["donem"] == "IS"
    assert simule_et(panel(b, bas="2023-01-02"), temiz(), P).iloc[0]["donem"] == "OOS"
    # Çıkıştan SONRAKİ barları bozmak işlemi değiştirmemeli
    b2 = b[:4] + [(1, 2, 0.5, 1, 50, True)] * 6
    t2 = simule_et(panel(b2, bas="2022-12-30"), temiz(), P)
    pd.testing.assert_series_equal(t1.iloc[0].drop("sinyal_tarihi"), t2.iloc[0].drop("sinyal_tarihi"),
                                   check_names=False)
    print("OK  IS/OOS etiketi sinyal tarihine göre; çıkıştan sonraki veri işlemi etkilemiyor")


def test_filtreler():
    b = [(100, 101, 99, 100, 95, True), N, N, N]
    for rejim, beklenen in ((False, 0), (True, 1), (np.nan, 1)):     # NaN = bilinmiyor -> izin
        pn = panel(b)
        pn["spy_sma200_ustu"] = rejim
        t = simule_et(pn, temiz(), {**P, "filtreler": ["rejim_sma200"]})
        assert len(t) == beklenen, (rejim, len(t))
    for adx, beklenen in ((15.0, 0), (25.0, 1), (np.nan, 0)):        # ADX yoksa işlem yok
        pn = panel(b)
        pn["adx"] = adx
        assert len(simule_et(pn, temiz(), {**P, "filtreler": ["adx20"]})) == beklenen
    pn = panel(b)
    pn["spy_sma200_ustu"] = False
    t = simule_et(pn, temiz(), {**P, "filtreler": ["rejim_sma200"]})
    assert t.attrs["filtrenin_eledigi"] == 1
    print("OK  filtreler: rejim (NaN -> izin), ADX > 20 (NaN -> yok); elenen sinyal sayılıyor")


def test_bulut_cikisi():
    b = [(100, 101, 99, 100, 95, True), (100, 103, 99, 102, 99, False),
         (102, 102, 97, 98, 99, False),      # kijun altı ama bulut (97) üstü -> 'bulut' çıkışta devam
         (98, 99, 96.5, 96.8, 99, False),    # bulut_alt 97 altında kapanış -> ertesi açılış
         (96, 97, 95.5, 96, 99, False), N]
    pn = panel(b)
    pn["bulut_alt"] = 97.0
    t = simule_et(pn, temiz(), {**P, "cikis": "bulut"})
    r = t.iloc[0]
    assert r["cikis_nedeni"] == "bulut" and r["cikis_fiyat"] == 96 and r["tutma_gun"] == 4
    assert simule_et(pn, temiz(), P).iloc[0]["cikis_nedeni"] == "kijun"
    print("OK  'bulut' çıkışı: kapanış < bulut_alt -> ertesi açılış; Kijun kırılması tek başına çıkarmıyor")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTÜM TESTLER GEÇTİ")
