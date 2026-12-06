"""
tests/test_hisse.py — Faz 6, Adım 6.2: hisse verisi, göstergeler, hisse-v0, günlük kararlılık, izleme listesi

Çalıştır:  python tests/test_hisse.py   (Alpaca'ya bağlanmaz; sentetik veri kullanır)
"""
import logging
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hisse_analiz import gostergeler, momentum_dagilimi, puanla, rsi, yuzdelik   # noqa: E402
from hisse_veri import HisseVeri, veri_kesimi                                     # noqa: E402
from tavsiye_kaydi import TavsiyeKaydi                                            # noqa: E402

logging.disable(logging.CRITICAL)

# Ağ bekçisi: testler internetsiz çalışmalı. Gerçek bir HTTP isteği denenirse kaydedilir ve en sonda test düşer
# (sunucuda TEFAS'a ulaşılabildiği için bu hata PC'de görünmüyordu).
import urllib.request  # noqa: E402
AG_ISTEKLERI = []


def _ag_yasak(istek, *a, **k):
    AG_ISTEKLERI.append(getattr(istek, "full_url", istek))
    raise OSError("testte ağ erişimi yasak")


urllib.request.urlopen = _ag_yasak
SON_GUN = "2026-12-08"            # sentetik verinin son barı (Salı) -> seans içi "yarım" bar


def seri(sembol, egim, n=300, son=SON_GUN, gurultu=0.004, tohum=0):
    rng = np.random.default_rng(tohum)
    tarih = pd.bdate_range(end=son, periods=n)
    c = 100 * np.exp(np.cumsum(egim + gurultu * rng.standard_normal(n)))
    return pd.DataFrame({"sembol": sembol, "date": tarih, "open": c, "high": c * 1.01, "low": c * 0.99,
                         "close": c, "volume": 1e6})


def evren(n_hisse=20):
    parca = [seri(f"H{i:02d}", -0.003 + 0.006 * i / (n_hisse - 1), tohum=i) for i in range(n_hisse)]
    parca.append(seri("SPY", 0.0006, tohum=99))
    parca.append(seri("KISA", 0.002, n=120, tohum=7))         # S&P dışı, kısa geçmiş
    parca.append(seri("ESKI", 0.001, son="2026-10-01", tohum=8))   # listede ama artık işlem görmüyor
    return pd.concat(parca, ignore_index=True)


VERI = evren()
UYE_CSV = "date,tickers\n2026-08-18,\"" + ",".join([f"H{i:02d}" for i in range(20)] + ["ESKI"] +
                                                   [f"Z{i:03d}" for i in range(400)]) + "\"\n"


def sahte_kaynak(veri=VERI):
    cagri = []

    def bar_getir(semboller, bas, bit):
        cagri.append(tuple(semboller))
        d = veri[veri["sembol"].isin(semboller) & (veri["date"] >= pd.Timestamp(bas))
                 & (veri["date"] <= pd.Timestamp(bit.date()))]
        return d.copy()
    return bar_getir, cagri


def test_veri_kesimi():
    # kış (TSİ = ET + 8)
    assert veri_kesimi(datetime(2026, 12, 8, 9, 5)) == date(2026, 12, 7)
    assert veri_kesimi(datetime(2026, 12, 8, 21, 30)) == date(2026, 12, 7)     # seans açık
    assert veri_kesimi(datetime(2026, 12, 9, 1, 15)) == date(2026, 12, 7)      # 17:15 ET, henüz değil
    assert veri_kesimi(datetime(2026, 12, 9, 1, 45)) == date(2026, 12, 8)      # 17:45 ET
    # yaz (TSİ = ET + 7)
    assert veri_kesimi(datetime(2026, 7, 15, 0, 15)) == date(2026, 7, 13)
    assert veri_kesimi(datetime(2026, 7, 15, 0, 45)) == date(2026, 7, 14)
    print("✓ 1) veri kesimi: ABD kapanışı yerleşince (17:30 ET = TSİ 00:30 yaz / 01:30 kış) yeni gün; "
          "Türkiye'de bir takvim günü içinde veri günü değişmez")


def test_rsi_elle():
    c = pd.Series([10.0, 11, 10, 12, 11, 13])
    # n=2 Wilder: ilk ort. kazanç (1+0)/2=0,5 kayıp (0+1)/2=0,5; sonra (önceki*1 + x)/2
    r = rsi(c, 2)
    kaz, kay = 0.5, 0.5
    for d in [2, -1, 2]:
        kaz, kay = (kaz + max(d, 0)) / 2, (kay + max(-d, 0)) / 2
    assert abs(r.iloc[-1] - (100 - 100 / (1 + kaz / kay))) < 1e-9, (r.iloc[-1], kaz, kay)
    assert pd.isna(r.iloc[1])
    yalniz_artis = rsi(pd.Series(np.arange(1.0, 40.0)))
    assert yalniz_artis.iloc[-1] == 100.0
    print("✓ 2) RSI(Wilder) elle hesapla aynı; hiç düşüş yoksa 100")


def test_puanlama():
    spy = VERI[VERI["sembol"] == "SPY"]
    dag = momentum_dagilimi(VERI[VERI["sembol"].str.startswith("H") | (VERI["sembol"] == "SPY")])
    assert len(dag) == 20 and "SPY" not in dag.index
    ust = gostergeler(VERI[VERI["sembol"] == "H19"], spy)
    alt = gostergeler(VERI[VERI["sembol"] == "H00"], spy)
    my_ust, my_alt = yuzdelik(ust["mom"], dag), yuzdelik(alt["mom"], dag)
    assert my_ust >= 0.9 and my_alt <= 0.1, (my_ust, my_alt)
    e1, s1, b1 = puanla(ust, my_ust)
    e2, s2, b2 = puanla(alt, my_alt)
    assert (e1, s1) == ("AL", 5), b1
    assert (e2, s2) == ("SAT", -5), b2
    kisa = gostergeler(VERI[VERI["sembol"] == "KISA"], spy)
    e3, s3, _ = puanla(kisa, yuzdelik(kisa["mom"], dag))
    assert e3 == "TUT" and np.isnan(kisa["sma200"]), "200 seanstan kısa geçmiş -> TUT"
    # elle: momentum 12-1
    c = VERI[VERI["sembol"] == "H19"]["close"].reset_index(drop=True)
    assert abs(ust["mom"] - (c.iloc[-22] / c.iloc[-253] - 1)) < 1e-12
    print("✓ 3) hisse-v0: güçlü yükselen hisse +5 AL, düşen −5 SAT, kısa geçmiş TUT; 12-1 momentum elle aynı")


def _bot(dizin, saat, bar_getir, metin_cagri=None):
    from telegram_bot import Bot
    import fon_komutlari as fk
    import hisse_komutlari as hk

    class API:
        def gonder(self, c, m):
            pass

    def metin(url):
        if metin_cagri is not None:
            metin_cagri.append(url)
        return UYE_CSV
    bot = Bot(API(), 111, dizin / "durum.json", piyasa=object(), komutlar={**hk.KOMUTLAR, **fk.KOMUTLAR},
              gorevler={"gunluk": hk.GOREVLER["gunluk"]}, simdi=saat)
    bot.hisse_veri = HisseVeri(dizin / "hisse", bar_getir, metin, lambda: "url", simdi=saat, bekleme_sn=0,
                               anlik_getir=lambda s: {})
    bot.tavsiye_kaydi = TavsiyeKaydi(dizin / "t.sqlite", simdi=saat)
    bot.izleme_yolu = dizin / "izleme.json"
    # Fon kaynağı da sahte: test ASLA gerçek TEFAS'a bağlanmaz ve gerçek data/ klasörüne yazmaz
    from fon_veri import FonVeri
    from test_fon import ornek_liste
    bot.fon_veri = FonVeri(dizin / "fon" / "anlik", lambda: ornek_liste(), bugun=lambda: saat().date(),
                           fiyat_getir=lambda k: [])
    # Haber kaynağı da sahte (Alpaca News / Claude'a bağlanmaz); haber yok -> özet çağrısı da yok
    from haber import VARSAYILAN as HABER_AYAR, HaberAnaliz
    bot.haber_analiz = HaberAnaliz(dizin / "t.sqlite", lambda s, b, e: [], lambda *a: ("{}", 0, 0),
                                   anahtar_var=lambda: True, simdi=saat, ayar=HABER_AYAR)
    return bot


class Saat:
    t = datetime(2026, 12, 8, 9, 5)

    def __call__(self):
        return self.t


M = {"from": {"id": 111}, "chat": {"id": 111}}


def test_gun_ici_kararlilik():
    dizin, saat = Path(tempfile.mkdtemp()), Saat()
    bar_getir, cagri = sahte_kaynak()
    liste_cagri = []
    bot = _bot(dizin, saat, bar_getir, liste_cagri)
    cevap, istek_sayisi = [], []
    for saat.t in (datetime(2026, 12, 8, 9, 5), datetime(2026, 12, 8, 13, 0), datetime(2026, 12, 8, 21, 30)):
        cevap.append(bot.isle({**M, "text": "/analiz h19"}))
        istek_sayisi.append(len(cagri))
    assert cevap[0] == cevap[1] == cevap[2], "aynı gün üç sorgu aynı cevap"
    assert "07.12 kapanışı" in cevap[0], "seans içi yarım bar (12-08) kullanılmaz"
    assert "<b>H19 · AL</b>" in cevap[0] and "skor +5/5" in cevap[0] and "ilk hesaplama 09:05" in cevap[0]
    panel_cagrisi = len(cagri)
    assert istek_sayisi == [5, 5, 5] and len(liste_cagri) == 1, "panel (421 sembol = 5 grup) ve liste günde bir kez"
    # bot yeniden başlasa bile (yeni nesne) aynı gün aynı cevap: disk önbelleği + kayıt
    bot2 = _bot(dizin, saat, bar_getir)
    assert bot2.isle({**M, "text": "/analiz H19"}) == cevap[0] and len(cagri) == panel_cagrisi
    # ABD kapanışı yerleşti -> yeni veri günü, yeni (etiketli) kayıt
    saat.t = datetime(2026, 12, 9, 1, 45)
    yeni = bot.isle({**M, "text": "/analiz H19"})
    assert "08.12 kapanışı" in yeni and len(bot.tavsiye_kaydi.gecmis("hisse", "H19")) == 2
    print("✓ 4) /analiz 09:05, 13:00, 21:30 -> üç AYNI cevap, panel bir kez çekildi; yeniden başlatmada da aynı; "
          "ABD kapanışı yerleşince yeni veri günü")


def test_tek_sembol_ve_hatalar():
    dizin, saat = Path(tempfile.mkdtemp()), Saat()
    bar_getir, cagri = sahte_kaynak()
    bot = _bot(dizin, saat, bar_getir)
    k = bot.isle({**M, "text": "/analiz KISA"})
    assert "S&amp;P 500 dışı" in k and "<b>KISA · TUT</b>" in k and "geçmiş yetersiz" in k
    assert "bulunamadı" in bot.isle({**M, "text": "/analiz YOKK"})
    assert "Kullanım" in bot.isle({**M, "text": "/analiz"})
    assert "Kullanım" in bot.isle({**M, "text": "/analiz a;b"})
    s = bot.isle({**M, "text": "/analiz H00"})
    assert "<b>H00 · SAT</b>" in s and "Zarar-kes" not in s
    a = bot.isle({**M, "text": "/analiz H19"})
    assert "Zarar-kes:" in a and "Kijun" in a
    assert "lehte: uzun trend, orta trend, ichimoku, trend gücü, momentum" in a
    assert "<b>Neden?</b>" in s and "❌ Uzun trend" in s and "skor −5/5" in s
    # gösterge metni: fiyat kijun'un altındaysa "altına inerse" denmez
    from hisse_analiz import rapor
    g = gostergeler(VERI[VERI["sembol"] == "H10"], VERI[VERI["sembol"] == "SPY"])
    g.update(kapanis=g["kijun"] * 0.9, spy_sma200_ustu=False)
    m = rapor("H10", g, 0.5, {"etiket": "TUT", "skor": 0, "hesaplanma": ""}, True)
    assert "fiyat zaten bunun altında" in m and "altına inerse" not in m
    uy = m.index("<b>Dikkat</b>")
    assert m.index("Piyasa geneli") > uy > m.index("Neden?"), "piyasa uyarısı gerekçe bölümünde değil"
    # /analiz bir TEFAS fon koduna -> fon raporu
    f = bot.isle({**M, "text": "/analiz A7"})
    assert "TEFAS fonu" in f and "fon-v0.2" in f and "<b>A7 · AL</b>" in f, f
    print("✓ 5) S&P dışı sembol tek başına çekilir; bilinmeyen sembol net mesaj; SAT'ta zarar-kes yok; "
          "'Anlamı' lehte/aleyhte bileşenleri sayar; kijun cümlesi fiyata göre; uyarılar ayrı bölümde; "
          "/analiz FONKODU -> fon raporu")


def test_ag_hatasi_bayat():
    dizin, saat = Path(tempfile.mkdtemp()), Saat()
    bar_getir, _ = sahte_kaynak()
    bot = _bot(dizin, saat, bar_getir)
    ilk = bot.isle({**M, "text": "/analiz H19"})

    def bozuk(*a):
        raise ConnectionError("yok")
    saat.t = datetime(2026, 12, 9, 9, 0)
    bot2 = _bot(dizin, saat, bozuk)
    m = bot2.isle({**M, "text": "/analiz H19"})
    assert "Güncel veri alınamadı" in m and "07.12 kapanışı" in m and "· AL</b>" in m
    assert ilk.split("\n")[0] == m.split("\n")[0], "aynı veri günü -> aynı kayıt (başlık ve skor aynı)"
    bos = _bot(Path(tempfile.mkdtemp()), saat, bozuk)
    assert "Yapılmadı" in bos.isle({**M, "text": "/analiz H19"})
    print("✓ 6) Alpaca'ya ulaşılamazsa son panel kullanılır ve ⚠ ile işaretlenir; hiç veri yoksa açık hata")


def test_izleme_listesi_ve_gunluk_gorev():
    dizin, saat = Path(tempfile.mkdtemp()), Saat()
    bar_getir, _ = sahte_kaynak()
    bot = _bot(dizin, saat, bar_getir)
    assert "boş" in bot.isle({**M, "text": "/liste"})
    assert "eklendi" in bot.isle({**M, "text": "/ekle h19"})
    assert "zaten" in bot.isle({**M, "text": "/ekle H19"})
    assert "eklendi" in bot.isle({**M, "text": "/ekle KISA"})
    assert "eklenmedi" in bot.isle({**M, "text": "/ekle YOKK"})
    assert "eklendi" in bot.isle({**M, "text": "/ekle fon a7"})
    assert "bulunamadı" in bot.isle({**M, "text": "/ekle fon QQQ"})
    liste = bot.isle({**M, "text": "/liste"})
    assert "🟢 <b>H19</b> AL +5" in liste and "🟡 <b>KISA</b> TUT" in liste and "🟢 <b>A7</b> AL +6" in liste, liste
    assert "çıkarıldı" in bot.isle({**M, "text": "/cikar KISA"})
    assert "yok" in bot.isle({**M, "text": "/cikar KISA"})
    assert "KISA" not in bot.isle({**M, "text": "/liste"})
    saat.t = datetime(2026, 12, 8, 18, 30)
    bot.zamanli_isler()
    import sqlite3
    with sqlite3.connect(bot.tavsiye_kaydi.yol) as db:
        n = db.execute("SELECT COUNT(*) FROM tavsiyeler WHERE tur='hisse' AND veri_gunu='2026-12-07' AND sembol LIKE 'H%'").fetchone()[0]
        h19 = db.execute("SELECT etiket, skor FROM tavsiyeler WHERE tur='hisse' AND sembol='H19'").fetchall()
    assert n == 20, n
    assert h19 == [("AL", 5.0)], "günlük görev, /analiz'in yazdığı kaydı değiştirmez"
    with sqlite3.connect(bot.tavsiye_kaydi.yol) as db:
        eski = db.execute("SELECT COUNT(*) FROM tavsiyeler WHERE sembol='ESKI'").fetchone()[0]
    assert eski == 0, "işlem görmeyen hisse günlük kayda girmez"
    e = bot.isle({**M, "text": "/analiz ESKI"})
    assert "Son işlem verisi 01.10.2026" in e and "işlem görmüyor olabilir" in e
    print("✓ 7) izleme listesi: /ekle /cikar /liste (hisse + fon), geçersiz sembol eklenmez; "
          "günlük görev S&P 500'ün tamamını karne için kaydediyor; işlem görmeyen hisse kayda girmez ve uyarılır")


def test_hatali_sembol_grubu_bozmaz():
    dizin, saat = Path(tempfile.mkdtemp()), Saat()
    bar_getir, cagri = sahte_kaynak()

    def secici(semboller, bas, bit):
        if "Z007" in semboller:
            raise ValueError("invalid symbol: Z007")
        return bar_getir(semboller, bas, bit)
    bot = _bot(dizin, saat, secici)
    assert "<b>H19 · AL</b>" in bot.isle({**M, "text": "/analiz H19"})
    assert "H19" in set(bot.hisse_veri.panel()[1]["sembol"])
    print("✓ 8) API tek bir hatalı sembol yüzünden grubu reddederse grup bölünür; diğer semboller gelir")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    for ad, f in list(globals().items()):
        if ad.startswith("test_") and callable(f):
            f()
    assert not AG_ISTEKLERI, f"Test gerçek ağa çıkmaya çalıştı: {AG_ISTEKLERI}"
    print("✓ 9) hiçbir test gerçek ağa (TEFAS, GitHub) çıkmadı")
    print("Tüm hisse testleri geçti.")
