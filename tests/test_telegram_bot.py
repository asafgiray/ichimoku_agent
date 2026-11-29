"""
tests/test_telegram_bot.py — Faz 5, Adım 5.5: bot (sahte Telegram + sahte piyasa + geçici defter)

Çalıştır:  python tests/test_telegram_bot.py   (Telegram'a hiçbir şey gönderilmez)
"""
import sys
import tempfile
import logging
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from defter import Defter                                   # noqa: E402
from telegram_bot import Bot, sayi                          # noqa: E402
from test_aylik import KISISEL, P, SahtePiyasa              # noqa: E402

BEN, YABANCI = 111, 999
logging.disable(logging.WARNING)


class SahteAPI:
    def __init__(self, guncellemeler=None):
        self.giden, self.kuyruk = [], list(guncellemeler or [])

    def gonder(self, chat_id, metin):
        self.giden.append((chat_id, metin))

    def guncellemeler(self, offset, timeout=50):
        g = [x for x in self.kuyruk if offset is None or x["update_id"] >= offset]
        self.kuyruk = []
        return g


class Saat:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def kur(ad, saat, yetkili=BEN, piyasa=None, **bas):
    dizin = Path(tempfile.mkdtemp())
    with Defter(dizin / "d.sqlite") as d:
        d.baslangic("2026-11-29", **bas)
    api = SahteAPI()
    bot = Bot(api, yetkili, dizin / "d.sqlite", dizin / "durum.json", piyasa or SahtePiyasa(),
              lambda: KISISEL, P, saat)
    return bot, api, dizin / "d.sqlite"


def msg(metin, kimden=BEN):
    return {"from": {"id": kimden}, "chat": {"id": kimden}, "text": metin}


def test_sayi():
    assert sayi("16000") == 16000 and sayi("0,468") == 0.468 and sayi("670.1") == 670.1 and sayi("-8000") == -8000
    for kotu in ("16.000,50", "1,234,5"):
        try:
            sayi(kotu)
            raise AssertionError(kotu)
        except ValueError:
            pass
    print("✓ 1) sayılar: 0,468 = 0.468; binlik ayırıcılı belirsiz girişler reddedilir")


def test_yetki_ve_kimim():
    bot, api, _ = kur("y", Saat(datetime(2026, 12, 1, 9)), yetkili=None, tampon_tl=20_000)
    assert "111" in bot.isle(msg("/kimim"))
    assert bot.isle(msg("/durum")) is None, "kimlik tanımsızken başka komut çalışmaz"
    bot2, api2, _ = kur("y2", Saat(datetime(2026, 12, 1, 9)), tampon_tl=20_000)
    assert bot2.isle(msg("/durum", YABANCI)) is None and api2.giden == []
    assert bot2.isle(msg("/kimim", YABANCI)) is None, "kimlik tanımlıysa /kimim de yabancıya kapalı"
    print("✓ 2) yetki: yabancılar yok sayılır; /kimim yalnız kurulumda çalışır")


def test_maas_evet_akisi():
    saat = Saat(datetime(2026, 12, 1, 9))
    bot, api, yol = kur("m", saat, tampon_tl=20_000)
    c = bot.isle(msg("/maas"))
    assert "16.500 TL" in c and "/evet" in c
    with Defter(yol) as d:
        assert d.bakiye()["tampon_tl"] == 20_000, "onaydan önce kayıt yok"
    c = bot.isle(msg("/evet"))
    assert "Kaydedildi" in c
    with Defter(yol) as d:
        assert d.bakiye()["tampon_tl"] == 36_500
    assert "zaten kaydedilmiş" in bot.isle(msg("/maas"))
    assert "Onay bekleyen işlem yok" in bot.isle(msg("/evet"))
    print("✓ 3) /maas planı gösterir, /evet ile kaydeder (36.500 TL); ikinci /maas kaydetmez")


def test_hayir_ve_sure_asimi():
    saat = Saat(datetime(2026, 12, 1, 9))
    bot, api, yol = kur("h", saat, tampon_tl=20_000)
    bot.isle(msg("/maas ek=2000"))
    assert "Vazgeçildi" in bot.isle(msg("/hayir"))
    bot.isle(msg("/maas"))
    saat.t += timedelta(minutes=31)
    assert "süresi doldu" in bot.isle(msg("/evet"))
    with Defter(yol) as d:
        assert d.bakiye()["tampon_tl"] == 20_000
    print("✓ 4) /hayir vazgeçer; 30 dakikadan eski onay geçersiz — hiçbiri deftere yazmaz")


def test_aldim_ve_hatali_giris():
    saat = Saat(datetime(2027, 3, 10, 18))
    bot, api, yol = kur("a", saat, bekleyen_tl=20_000)
    assert "Kullanım" in bot.isle(msg("/aldim 16000 316"))
    bot.isle(msg("/aldim 16000 314,2 0,468 670,1"))               # 0,468 × 670,1 + 1,5 = 315,1 $ > 314,2 $
    assert "Yapılmadı" in bot.isle(msg("/evet")), "alınan dolardan fazla harcama reddedilmeli"
    c = bot.isle(msg("/aldim 16000 316 0,468 670,1"))
    assert "artan" in c
    assert "Kaydedildi" in bot.isle(msg("/evet"))
    with Defter(yol) as d:
        b = d.bakiye()
        assert abs(b["cekirdek_adet"] - 0.468) < 1e-9 and abs(b["bekleyen_tl"] - 4_000) < 1e-9
    assert "Yapılmadı" in bot.isle(msg("/maas yanlis"))
    print("✓ 5) /aldim: alınan dolardan fazla harcama reddedildi; doğru girişte virgüllü ondalıkla kaydedildi")


def test_gunluk_hatirlatmalar():
    saat = Saat(datetime(2026, 12, 1, 18))
    bot, api, _ = kur("g", saat, tampon_tl=20_000)
    m = bot.gunluk_kontrol()
    assert any("Maaş günü" in x for x in m) and any("Tampon" in x for x in m)
    assert bot.gunluk_kontrol() == [], "aynı gün ikinci kontrol tekrar bildirmez"
    saat.t = datetime(2026, 12, 30, 18)
    assert any("Ay sonu" in x for x in bot.gunluk_kontrol())
    print("✓ 6) günlük kontrol: maaş günü + tampon uyarısı (ayda bir), ay sonu fon hatırlatması; tekrar yok")


def test_dusus_bildirimi_ve_sifirlama():
    saat = Saat(datetime(2027, 4, 10, 18))
    piy = SahtePiyasa(fiyat=700.0, zirve=700.0)
    bot, api, yol = kur("d", saat, piyasa=piy, bekleyen_tl=40_000, tampon_tl=500_000)
    with Defter(yol) as d:
        d.alim_kaydet("2027-03-10", 30_000, 590.0, 0.84, 700.0, 1.5)

    def dusus_mesajlari():
        return [x for x in bot.gunluk_kontrol() if "zirveden" in x]
    piy.f = 590.0
    m = dusus_mesajlari()
    assert len(m) == 1 and "15% eşiği" in m[0] and "satılmaz" in m[0]
    assert dusus_mesajlari() == []
    piy.f = 520.0
    assert "25% eşiği" in dusus_mesajlari()[0]
    piy.f = 600.0
    assert dusus_mesajlari() == [], "toparlanma sürerken (zirveye %10'dan uzak) yeniden bildirim yok"
    piy.f = 650.0
    dusus_mesajlari()
    piy.f = 590.0
    assert len(dusus_mesajlari()) == 1, "zirveye yaklaşıp sıfırlandıktan sonra yeni düşüş bildirilir"
    print("✓ 7) düşüş: %15 ve %25 birer kez, 'satılmaz' notuyla; zirveye %10 yaklaşınca sıfırlanır")


def test_dinle_ayni_mesaji_iki_kez_islemez():
    saat = Saat(datetime(2026, 12, 1, 9))
    bot, api, yol = kur("l", saat, tampon_tl=20_000)
    api.kuyruk = [{"update_id": 5, "message": msg("/maas")}, {"update_id": 6, "message": msg("/evet")}]
    bot.dinle(tur_sayisi=1)
    api.kuyruk = [{"update_id": 6, "message": msg("/evet")}]      # Telegram aynı güncellemeyi yeniden yollarsa
    bot.dinle(tur_sayisi=1)
    with Defter(yol) as d:
        assert d.bakiye()["tampon_tl"] == 36_500
    assert bot.durum()["son_update"] == 7
    print("✓ 8) dinleme döngüsü: güncelleme kimliği kaydedilir; aynı mesaj iki kez işlenmez")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm Telegram botu testleri geçti.")
