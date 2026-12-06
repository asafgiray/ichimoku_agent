"""
tests/test_rapor.py — Faz 6, Adım 6.4: karne, /tara, sabah özeti, seans içi uyarı, haftalık rapor

Çalıştır:  python tests/test_rapor.py   (internetsiz; sentetik veri)
"""
import json
import logging
import sqlite3
import sys
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bicim import gecerli_mi                     # noqa: E402
from karne import fon_karne, hisse_karne          # noqa: E402

logging.disable(logging.CRITICAL)
AG = []
urllib.request.urlopen = lambda *a, **k: AG.append(a) or (_ for _ in ()).throw(OSError("ağ yasak"))


def test_hisse_karne_elle():
    tarih = pd.bdate_range("2026-01-05", periods=30)
    panel = pd.concat([
        pd.DataFrame({"sembol": "SPY", "date": tarih, "close": 100.0}),
        pd.DataFrame({"sembol": "X", "date": tarih, "close": 100 * 1.01 ** np.arange(30)}),
        pd.DataFrame({"sembol": "Y", "date": tarih, "close": 100 * 0.99 ** np.arange(30)})])
    kayit = pd.DataFrame([{"sembol": s, "veri_gunu": d.date().isoformat(), "etiket": e}
                          for d in tarih[:12] for s, e in (("X", "AL"), ("Y", "SAT"))])
    oz, n = hisse_karne(kayit, panel, 5)
    assert n == 3, "12 kayıt günü, 5 seans arayla: 0., 5., 10. gün (örtüşme yok)"
    al = oz.set_index("etiket").loc["AL"]
    assert al["n"] == 3 and abs(al["ort"] - (1.01 ** 5 - 1)) < 1e-12 and al["isabet"] == 1.0
    sat = oz.set_index("etiket").loc["SAT"]
    assert abs(sat["ort"] - (0.99 ** 5 - 1)) < 1e-12 and sat["isabet"] == 1.0
    oz20, n20 = hisse_karne(kayit, panel, 20)
    assert n20 == 1, "20 seans ufkunda yalnız ilk günler ölçülebilir; bir gün seçilir"
    bos, n0 = hisse_karne(kayit[kayit["veri_gunu"] > tarih[26].date().isoformat()], panel, 5)
    assert bos.empty and n0 == 0, "henüz vadesi gelmeyen kayıt ölçülmez (look-ahead yok)"
    print("✓ 1) hisse karnesi elle aynı: SPY'a göre fazla getiri, isabet; örtüşmeyen günler; vadesi gelmeyen ölçülmez")


def test_fon_karne_elle():
    def tablo(g1a_fon, g1a_ppf):
        return pd.DataFrame({"kod": ["F1", "F2", "P1", "P2", "P3"], "g1a": [g1a_fon, -2.0, *g1a_ppf],
                             "sinif": ["Hisse", "Hisse", "Para piyasası", "Para piyasası", "Para piyasası"]})
    anlik = {"2026-01-05": tablo(0, [3, 3, 3]), "2026-02-04": tablo(10.0, [2.5, 3.0, 3.5]),
             "2026-03-20": tablo(0, [3, 3, 3])}
    kayit = pd.DataFrame([{"sembol": "F1", "veri_gunu": "2026-01-05", "etiket": "AL"},
                          {"sembol": "F2", "veri_gunu": "2026-01-05", "etiket": "SAT"},
                          {"sembol": "F1", "veri_gunu": "2026-01-06", "etiket": "AL"}])
    oz, n = fon_karne(kayit, anlik, lambda d: d["sinif"] == "Para piyasası")
    o = oz.set_index("etiket")
    assert n == 1 and o.loc["AL", "n"] == 1, "30 gün içindeki ikinci kayıt örtüştüğü için alınmaz"
    assert abs(o.loc["AL", "ort"] - 0.07) < 1e-12 and abs(o.loc["SAT", "ort"] + 0.05) < 1e-12
    assert o.loc["SAT", "isabet"] == 1.0
    print("✓ 2) fon karnesi elle aynı: 30 gün sonraki 1 aylık getiri − para piyasası medyanı; örtüşme yok")


# ----------------------------------------------------------------------------- bot düzeyi
def kur():
    import test_hisse as th
    dizin, saat = Path(tempfile.mkdtemp()), th.Saat()
    bar_getir, _ = th.sahte_kaynak()
    bot = th._bot(dizin, saat, bar_getir)
    import hisse_komutlari as hk
    import rapor_komutlari as rk
    bot.komutlar.update(rk.KOMUTLAR)
    bot.gorevler = {"saatlik": rk.GOREVLER["saatlik"], "sabah": rk.GOREVLER["sabah"], "gunluk": [],
                    "haftalik": rk.GOREVLER["haftalik"]}
    hk.izleme_yaz({"hisse": ["H19", "H00"], "fon": ["A7"]}, bot.izleme_yolu)
    return bot, saat, th


def _ekle(bot, tur, sembol, gun, etiket, skor=0.0):
    with sqlite3.connect(bot.tavsiye_kaydi.yol) as db:
        db.execute("INSERT OR REPLACE INTO tavsiyeler VALUES (?,?,?,?,?,?,?,?)",
                   (tur, sembol, gun, "hisse-v0" if tur == "hisse" else "fon-v0.2", etiket, skor,
                    json.dumps({"mom_yuzde": 0.5}), "2026-12-01T09:00:00"))


def test_tara():
    bot, saat, th = kur()
    m = bot.isle({**th.M, "text": "/tara"})
    assert "S&amp;P 500 taraması" in m and "Önceki gün kaydı yok" in m and "En güçlü AL" in m and "H19" in m
    assert gecerli_mi(m)[0], gecerli_mi(m)
    import rapor_komutlari as rk
    rk.TAM_GUN_ESIK["hisse"] = 2                     # sentetik evren küçük (20 hisse)
    _ekle(bot, "hisse", "H05", "2026-12-05", "SAT")   # tek kayıtlı gün (ör. işlemden kalkan hissenin son günü)
    m = bot.isle({**th.M, "text": "/tara"})
    assert "Önceki gün kaydı yok" in m, "tek tük kayıtlı gün 'önceki gün' sayılmaz"
    _ekle(bot, "hisse", "H19", "2026-12-04", "TUT")
    _ekle(bot, "hisse", "H00", "2026-12-04", "TUT")
    m = bot.isle({**th.M, "text": "/tara"})
    yeni_al = m[m.index("Yeni AL"):m.index("Yeni SAT")]
    yeni_sat = m[m.index("Yeni SAT"):m.index("En güçlü")]
    assert "H19" in yeni_al and "H00" in yeni_sat and "04.12 kapanışına göre" in m
    assert gecerli_mi(m)[0]
    rk.TAM_GUN_ESIK["hisse"] = 200
    print("✓ 3) /tara: AL/TUT/SAT sayımı, önceki TAM kayıt gününe göre yeni AL ve yeni SAT, en güçlü AL'lar")


def test_sabah_ozeti():
    bot, saat, th = kur()
    _ekle(bot, "hisse", "H19", "2026-12-04", "TUT")
    _ekle(bot, "fon", "A7", "2026-12-07", "SAT")
    giden = []

    class API:
        def gonder(self, c, m):
            giden.append(m)
    bot.api = API()
    saat.t = datetime(2026, 12, 8, 9, 35)              # salı
    assert "sabah" in bot.zamanli_isler() and len(giden) == 1
    ilk = giden[0]
    assert "<b>S&amp;P 500</b> <i>(07.12 kapanışı)</i>" in ilk and "🟢 AL" in ilk and gecerli_mi(ilk)[0]
    assert bot.zamanli_isler() == [] and len(giden) == 1, "sabah özeti günde bir kez"
    from rapor_komutlari import g_sabah
    saat.t = datetime(2026, 12, 8, 9, 40)
    m = g_sabah(bot)[0]
    assert "Sabah özeti" in m and "08.12 Sal" in m
    assert "🔄 🟢 <b>H19</b> TUT → <b>AL</b>" in m, m
    assert "🔄 🟢 <b>A7</b> SAT → <b>AL</b>" in m and "🔴 <b>H00</b> SAT" in m
    assert "Yeni ABD kapanışı yok" in m, "aynı veri günü ikinci kez: S&P listesi tekrarlanmaz"
    assert gecerli_mi(m)[0], gecerli_mi(m)
    saat.t = datetime(2026, 12, 13, 9, 35)             # pazar: sabah özeti yok
    assert bot._vade("sabah", saat.t) is None
    print("✓ 4) sabah özeti (pzt–cmt 09:30): izleme listesi, 🔄 tavsiyesi değişenler, S&P 500 özeti; "
          "aynı ABD verisi tekrarlanmaz; pazar yok")


def test_seans_uyari():
    bot, saat, th = kur()
    from rapor_komutlari import g_seans_uyari
    fiyat = {"H19": 0.94, "H00": 1.02}
    zaman = {"H19": "2026-12-08T15:30:00+00:00", "H00": "2026-12-08T15:30:00+00:00"}
    bot.hisse_veri.anlik_getir = lambda ss: {s: {"fiyat": 100 * fiyat[s], "zaman": zaman[s], "onceki_kapanis": 100.0}
                                             for s in ss}
    saat.t = datetime(2026, 12, 8, 13, 0)              # 05:00 NY: seans kapalı
    assert g_seans_uyari(bot) == []
    saat.t = datetime(2026, 12, 8, 18, 40)             # 10:40 NY
    m = g_seans_uyari(bot)
    assert len(m) == 1 and "🔻 <b>H19</b> −%6,0" in m[0] and "H00" not in m[0] and "Tavsiye:" in m[0]
    assert gecerli_mi(m[0])[0]
    assert g_seans_uyari(bot) == [], "aynı seviye aynı gün bir kez"
    fiyat["H19"] = 0.885
    m = g_seans_uyari(bot)
    assert len(m) == 1 and "−%11,5" in m[0], "yeni seviye (−%10) yeniden uyarır"
    zaman["H00"] = "2026-12-07T20:00:00+00:00"
    fiyat["H00"] = 1.2
    assert g_seans_uyari(bot) == [], "bugün işlem yoksa (tatil, eski fiyat) uyarı yok"
    saat.t = datetime(2026, 12, 9, 18, 40)
    zaman.update({s: "2026-12-09T15:30:00+00:00" for s in zaman})
    fiyat["H19"] = 0.94
    assert len(g_seans_uyari(bot)) == 1, "ertesi gün seviyeler sıfırlanır"
    print("✓ 5) seans uyarısı: yalnız ABD seansında; ±%5 adımlarında bir kez; tatilde eski fiyatla uyarı yok; "
          "tavsiye kapanışa göre kalır")


def test_karne_ve_haftalik():
    bot, saat, th = kur()
    m = bot.isle({**th.M, "text": "/karne"})
    assert "Henüz kayıt yok" in m
    import rapor_komutlari as rk
    rk.TAM_GUN_ESIK["hisse"] = 2                     # sentetik evren küçük
    panel = th.VERI
    gunler = sorted(panel[panel["sembol"] == "SPY"]["date"])[-80:-30]
    for d in gunler:
        g = pd.Timestamp(d).date().isoformat()
        _ekle(bot, "hisse", "H19", g, "AL", 5)
        _ekle(bot, "hisse", "H00", g, "SAT", -5)
    m = bot.isle({**th.M, "text": "/karne"})
    assert "1 hafta sonra" in m and "1 ay sonra" in m and "<pre>" in m and "AL" in m, m
    assert gecerli_mi(m)[0], gecerli_mi(m)
    from rapor_komutlari import g_haftalik
    h = g_haftalik(bot)
    assert len(h) == 2 and "Haftalık fon raporu" in h[1] and "Kıymetli maden" in h[1]
    assert all(gecerli_mi(x)[0] for x in h), [gecerli_mi(x) for x in h]
    rk.TAM_GUN_ESIK["hisse"] = 200
    print("✓ 6) /karne: kayıt yokken açıklama, kayıt varken 1 hafta / 1 ay tabloları; haftalık rapor = karne + "
          "fon sınıf liderleri")


if __name__ == "__main__":
    for ad, f in list(globals().items()):
        if ad.startswith("test_") and callable(f):
            f()
    assert not AG, f"Test gerçek ağa çıkmaya çalıştı: {AG}"
    print("✓ 7) hiçbir test gerçek ağa çıkmadı")
    print("Tüm rapor testleri geçti.")
