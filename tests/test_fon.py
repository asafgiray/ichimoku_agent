"""
tests/test_fon.py — Faz 6, Adım 6.1b: fon verisi, puanlama, günlük kararlılık, bot komutları

Çalıştır:  python tests/test_fon.py   (TEFAS'a bağlanmaz; sahte liste kullanır)
"""
import logging
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from fon_analiz import PPF, puanla, sinif, tara          # noqa: E402
from fon_veri import FonVeri, FonVeriHatasi, normallestir   # noqa: E402
from tavsiye_kaydi import TavsiyeKaydi                  # noqa: E402

logging.disable(logging.CRITICAL)


def satir(kod, kat, g3a, g6a, g1y, risk="4", g1a=1.0):
    return {"fonKodu": kod, "fonUnvan": f"{kod} TEST FONU", "fonTurAciklama": kat, "tefasDurum": True,
            "getiri1a": g1a, "getiri3a": g3a, "getiri6a": g6a, "getiri1y": g1y, "getiriyb": g1y,
            "getiri3y": None, "getiri5y": None, "getiriOrani": None, "riskDegeri": risk}


def ornek_liste(kayma=0.0):
    ppf = [satir(f"P{i}", "Para Piyasası Şemsiye Fonu", 9 + i * 0.1, 18 + i * 0.1, 40 + i * 0.1, "1") for i in range(5)]
    altin = [satir(f"A{i}", "Kıymetli Madenler Şemsiye Fonu", g, g * 2, g * 4 + kayma, "6")
             for i, g in enumerate([-12, -5, 2, 8, 15, 20, 25, 30])]
    yeni = [satir("YNI", "Kıymetli Madenler Şemsiye Fonu", 5, None, None, "6")]
    kucuk = [satir(f"K{i}", "Fon Sepeti Şemsiye Fonu", 30, 60, 120, "5") for i in range(2)]
    return ppf + altin + yeni + kucuk


def test_normallestir():
    df = normallestir(ornek_liste() + [{"fonKodu": " a0 ", "fonTurAciklama": None}])
    assert {"kod", "kategori", "risk", "g3a", "g6a", "g1y"} <= set(df.columns)
    assert df["kod"].is_unique and df.loc[df["kod"] == "P0", "risk"].iloc[0] == 1
    assert str(df["g1y"].dtype).startswith("float")
    print("✓ 1) TEFAS alanları (sonda 6.1a'daki gerçek adlar) doğru eşleniyor; tekrarlı kod tekilleşiyor")


def test_puanlama_elle():
    p = puanla(normallestir(ornek_liste())).set_index("kod")
    # PPF medyanları: 3a 9.2, 6a 18.2, 1y 40.2
    a7 = p.loc["A7"]          # 3a 30, 6a 60, 1y 120: kategoride en üst + risksizin üstünde -> +6
    assert a7["skor"] == 6 and a7["etiket"] == "AL", a7[["skor", "etiket"]]
    a0 = p.loc["A0"]          # -12, -24, -48: en alt + risksizin altında -> -6
    assert a0["skor"] == -6 and a0["etiket"] == "SAT"
    assert p.loc["YNI", "etiket"] == "TUT" and p.loc["YNI", "kisa_gecmis"]
    assert p.loc["K0", "sira_g3a"] == 0, "5'ten az fonlu kategoride sıra bileşeni yok"
    assert (p.loc[[f"P{i}" for i in range(5)], [f"ppf_{g}" for g in ("g3a", "g6a", "g1y")]] == 0).all().all()
    print("✓ 2) fon-v0 elle aynı: en güçlü altın fonu +6 AL, en zayıfı −6 SAT, yeni fon TUT, PPF'ye eşik uygulanmıyor")


def test_gunluk_kararlilik_veri():
    dizin = Path(tempfile.mkdtemp())
    cagri = []

    def getir():
        cagri.append(1)
        return ornek_liste(kayma=len(cagri) * 100.0)      # her çağrıda kaynak DEĞİŞİYOR
    fv = FonVeri(dizin, getir, bugun=lambda: date(2026, 12, 7))
    g1, d1 = fv.anlik()
    g2, d2 = fv.anlik()
    g3, d3 = fv.anlik()
    assert len(cagri) == 1 and g1 == g2 == g3 == "2026-12-07"
    assert d1.equals(d2) and d2.equals(d3)
    print("✓ 3) aynı gün 3 sorgu: TEFAS'a 1 istek, kaynak değişse bile 3 aynı tablo")


def test_ag_yokken_son_gun():
    dizin = Path(tempfile.mkdtemp())
    FonVeri(dizin, ornek_liste, bugun=lambda: date(2026, 12, 7)).anlik()

    def bozuk():
        raise FonVeriHatasi("ağ yok")
    g, df = FonVeri(dizin, bozuk, bugun=lambda: date(2026, 12, 8)).anlik()
    assert g == "2026-12-07" and len(df)
    try:
        FonVeri(Path(tempfile.mkdtemp()), bozuk).anlik()
        raise AssertionError("hata bekleniyordu")
    except FonVeriHatasi:
        pass
    print("✓ 4) TEFAS'a ulaşılamazsa son kaydedilen gün (tarihi görünür); hiç veri yoksa açık hata")


def test_tavsiye_kaydi_bir_kez():
    k = TavsiyeKaydi(Path(tempfile.mkdtemp()) / "t.sqlite", simdi=lambda: datetime(2026, 12, 7, 9, 5))
    sayac = []

    def hesapla(etiket):
        def f():
            sayac.append(1)
            return {"etiket": etiket, "skor": 4.0, "ayrinti": {}}
        return f
    a = k.al_ya_da_hesapla("fon", "a7", "2026-12-07", "fon-v0", hesapla("AL"))
    b = k.al_ya_da_hesapla("fon", "A7", "2026-12-07", "fon-v0", hesapla("SAT"))   # farklı sonuç denemesi
    assert a["etiket"] == b["etiket"] == "AL" and len(sayac) == 1 and b["hesaplanma"].endswith("09:05:00")
    c = k.al_ya_da_hesapla("fon", "A7", "2026-12-08", "fon-v0", hesapla("TUT"))
    assert c["etiket"] == "TUT" and len(k.gecmis("fon", "A7")) == 2
    print("✓ 5) tavsiye kaydı: aynı gün ikinci hesaplama YAPILMAZ (kayıttaki AL döner); yeni gün yeni kayıt")


def test_bot_komutlari_uc_sorgu():
    from telegram_bot import Bot
    import fon_komutlari as fk

    class API:
        def __init__(self):
            self.giden = []

        def gonder(self, c, m):
            self.giden.append(m)

    class Saat:
        t = datetime(2026, 12, 7, 9, 5)

        def __call__(self):
            return self.t
    dizin = Path(tempfile.mkdtemp())
    saat = Saat()
    cagri = []

    def getir():
        cagri.append(1)
        return ornek_liste(kayma=len(cagri) * 100.0)
    bot = Bot(API(), 111, dizin / "durum.json", piyasa=object(), komutlar=fk.KOMUTLAR, gorevler=fk.GOREVLER,
              simdi=saat)
    fiyat_cagri = []

    def fiyat_getir(kod):
        fiyat_cagri.append(kod)
        return [{"tarih": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "fiyat": 1 + i * 0.01} for i in range(300)]
    bot.fon_veri = FonVeri(dizin / "anlik", getir, bugun=lambda: saat.t.date(), fiyat_getir=fiyat_getir)
    bot.tavsiye_kaydi = TavsiyeKaydi(dizin / "t.sqlite", simdi=saat)
    m = {"from": {"id": 111}, "chat": {"id": 111}}
    cevaplar = []
    for saat.t in (datetime(2026, 12, 7, 9, 5), datetime(2026, 12, 7, 13, 0), datetime(2026, 12, 7, 21, 30)):
        cevaplar.append(bot.isle({**m, "text": "/fon a7"}))
    assert cevaplar[0] == cevaplar[1] == cevaplar[2] and len(cagri) == 1
    assert fiyat_cagri == ["A7"], "fiyat geçmişi günde bir kez çekilir"
    assert "Oynaklık" in cevaplar[0] and "yükselen" in cevaplar[0]
    assert "<b>A7 · AL</b>" in cevaplar[0] and "skor +6/6" in cevaplar[0] and "ilk hesaplama 09:05" in cevaplar[0]
    t = bot.isle({**m, "text": "/fon_tara altın"})
    assert "A7" in t and "AL" in t
    assert "eşleşen fon yok" in bot.isle({**m, "text": "/fon_tara uzay"})
    assert "bulunamadı" in bot.isle({**m, "text": "/fon ZZZ"})
    saat.t = datetime(2026, 12, 7, 18, 30)
    bot.zamanli_isler()
    assert len(bot.tavsiye_kaydi.gecmis("fon", "A0")) == 1, "günlük görev bütün fonların tavsiyesini kaydeder"
    print("✓ 6) bot: /fon aynı gün 09:05, 13:00, 21:30 -> üç AYNI cevap; /fon_tara filtreli; günlük görev karne izi bırakıyor")


def test_tara_metni():
    p = puanla(normallestir(ornek_liste()))
    t = tara(p, "para")
    assert "'para'" in t and "AL 0" in t and "Sınıflar" not in t
    assert "nakit park yeri" in t
    print("✓ 7) /fon_tara metni: sayım (AL/TUT/SAT), en yüksek skorlular; para piyasası notu")


def test_genis_kategori_sinifa_ayrilir():
    """Gerçek veride görülen hata: 'Serbest' içindeki para piyasası fonu +6 AL alıyordu."""
    assert sinif("Serbest Şemsiye Fonu", "ATA PORTFÖY PARA PİYASASI SERBEST (TL) FON") == PPF
    assert sinif("Serbest Şemsiye Fonu", "X PORTFÖY HİSSE SENEDİ SERBEST FON") == "Hisse"
    assert sinif("Değişken Şemsiye Fonu", "A1 CAPİTAL PORTFÖY DEĞİŞKEN FON") == "Değişken"
    assert sinif("Serbest Şemsiye Fonu", "Y PORTFÖY EUROBOND SERBEST FON") == "Döviz/Eurobond"
    # fon-v0.2: gerçek veride görülen yanlış eşleşmeler
    assert sinif("Serbest Şemsiye Fonu", "AK PORTFÖY ALTINCI SERBEST(DÖVİZ) FON") == "Döviz/Eurobond"
    assert sinif("Serbest Şemsiye Fonu", "İSTANBUL PORTFÖY ALTINCI SERBEST FON") == "Serbest"
    assert sinif("Kıymetli Madenler Şemsiye Fonu", "PHİLLİP PORTFÖY ALTIN FONU") == "Kıymetli maden"
    assert sinif("Katılım Şemsiye Fonu", "NUROL PORTFÖY ALTIN KATILIM FONU") == "Kıymetli maden"
    assert sinif("Serbest Şemsiye Fonu", "NUROL PORTFÖY MUTLAK GETİRİ HEDEFLİ SERBEST HİSSE FON") == "Mutlak getiri"
    assert sinif("Serbest Şemsiye Fonu", "NUROL PORTFÖY İSTATİSTİKSEL ARBİTRAJ HİSSE SENEDİ SERBEST") == "Mutlak getiri"
    assert sinif("Hisse Senedi Şemsiye Fonu", "AK PORTFÖY SAĞLIK SEKTÖRÜ YABANCI HİSSE SENEDİ FONU") == "Yabancı hisse"
    assert sinif("Hisse Senedi Şemsiye Fonu", "PARDUS PORTFÖY BİRİNCİ HİSSE SENEDİ FONU") == "Hisse"
    serbest = [satir(f"S{i}", "Serbest Şemsiye Fonu", g, g * 2, g * 4, "6") for i, g in enumerate([-3, 0, 2, 4, 6])]
    for r in serbest:
        r["fonUnvan"] = f"{r['fonKodu']} HİSSE SENEDİ SERBEST FON"
    sppf = satir("SPP", "Serbest Şemsiye Fonu", 9.9, 20.0, 45.0, "1")
    sppf["fonUnvan"] = "SPP PORTFÖY PARA PİYASASI SERBEST (TL) FON"
    disari = satir("DIS", "Serbest Şemsiye Fonu", 99, 99, 99, "7")
    disari["tefasDurum"] = False
    p = puanla(normallestir(ornek_liste() + serbest + [sppf, disari])).set_index("kod")
    assert p.loc["SPP", "sinif"] == PPF and p.loc["SPP", "etiket"] == "TUT", p.loc["SPP", ["sinif", "skor", "etiket"]]
    assert "DIS" not in p.index, "TEFAS'ta işlem görmeyen fon dışarıda"
    assert p.loc["S4", "sinif"] == "Hisse" and p.loc["S0", "etiket"] == "SAT"
    arb = satir("ARB", "Serbest Şemsiye Fonu", 5, 10, 20, "3")
    arb["fonUnvan"] = "ARB PORTFÖY İSTATİSTİKSEL ARBİTRAJ HİSSE SENEDİ SERBEST FON"
    p2 = puanla(normallestir(ornek_liste() + serbest + [arb]))
    t = tara(p2, "hisse")
    assert "S4" in t and "ARB" not in t and "sınıf: Hisse" in t, "'hisse' filtresi önce sınıfa bakar"
    assert "ARB" in tara(p2, "arbitraj"), "sınıf adı tutmayan kelime fon adında aranır"
    print("✓ 8) sınıflar: serbest para piyasası TUT; 'ALTINCI' altın değil; mutlak getiri ve yabancı hisse ayrı; "
          "TEFAS dışı fonlar hariç; /fon_tara önce sınıfa bakar")


def test_fiyat_olculeri_ve_hata():
    import pandas as pd
    from fon_analiz import fiyat_olculeri, rapor
    f = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=4), "fiyat": [100.0, 110.0, 99.0, 121.0]})
    o = fiyat_olculeri(f)
    assert abs(o["maks_dusus"] + 10.0) < 1e-9 and abs(o["zirve_uzaklik"]) < 1e-9
    assert o["ort50_ustu"] is None, "50 günden kısa geçmişte trend iddia edilmez"
    dizin = Path(tempfile.mkdtemp())

    def bozuk(kod):
        raise FonVeriHatasi("bağlantı kesildi")
    fv = FonVeri(dizin / "anlik", ornek_liste, bugun=lambda: date(2026, 12, 7), fiyat_getir=bozuk)
    assert fv.fiyat_gecmisi("A7") is None
    p = puanla(normallestir(ornek_liste())).set_index("kod", drop=False)
    m = rapor(p.loc["A7"], "2026-12-07", {"etiket": "AL", "skor": 6, "hesaplanma": ""}, None)
    assert "alınamadı" in m and "· AL</b>" in m
    sic = p.loc["A7"].copy()
    sic["g1a"] = 63.3
    sic["kategori"] = "Serbest Şemsiye Fonu"
    m2 = rapor(sic, "2026-12-07", {"etiket": "AL", "skor": 6, "hesaplanma": ""}, None)
    assert "olağandışı yükseliş (+%63)" in m2 and "üst %1" in m2 and "nitelikli yatırımcı" in m2
    print("✓ 9) fiyat ölçüleri elle aynı (maks. düşüş −%10); TEFAS fiyatı vermezse rapor yine tavsiye verir; "
          "aylık +%30 üstü sıçramada uyarı")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm fon testleri geçti.")
