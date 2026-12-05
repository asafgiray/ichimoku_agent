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

    def belge_gonder(self, chat_id, yol, aciklama=""):
        self.giden.append((chat_id, f"[belge] {Path(yol).name}"))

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


def test_zamanli_kontrol_ve_yedek():
    saat = Saat(datetime(2026, 12, 5, 17, 0))              # cumartesi
    bot, api, yol = kur("z", saat, tampon_tl=20_000)
    assert bot.zamanli_isler() == []
    saat.t = datetime(2026, 12, 5, 18, 30)
    assert bot.zamanli_isler() == ["kontrol"] and bot.zamanli_isler() == []
    saat.t = datetime(2026, 12, 6, 20, 15)                  # pazar akşamı
    assert bot.zamanli_isler() == ["kontrol", "yedek"] and bot.zamanli_isler() == []
    yedek = yol.parent / "yedek" / "defter_2026-12-06.sqlite"
    with Defter(yedek) as d:
        assert d.bakiye()["tampon_tl"] == 20_000
    assert any("[belge] defter_2026-12-06.sqlite" in m for _, m in api.giden)
    print("✓ 9) zamanlı işler: 18:00 sonrası günde bir kontrol; pazar 20:00 sonrası yedek + Telegram'a dosya")


def test_yedek_rotasyon():
    from yedek import yedek_al
    dizin = Path(tempfile.mkdtemp())
    with Defter(dizin / "d.sqlite") as d:
        d.baslangic("2026-11-29", tampon_tl=1)
    for i in range(15):
        yedek_al(dizin / "d.sqlite", dizin / "y", tut=12, gun=datetime(2027, 1, 1 + i).date())
    kalan = sorted(p.name for p in (dizin / "y").glob("*.sqlite"))
    assert len(kalan) == 12 and kalan[0] == "defter_2027-01-04.sqlite"
    print("✓ 10) yedek: en yeni 12 kopya saklanır, eskiler silinir")


def test_belge_gonder_multipart():
    import email
    import urllib.request
    from telegram_bot import TelegramAPI
    dosya = Path(tempfile.mkdtemp()) / "defter_x.sqlite"
    dosya.write_bytes(b"\x00SQLite\xffveri")
    yakalanan = {}

    class Cevap:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return b"{}"
    eski = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=0: (yakalanan.update(req=req), Cevap())[1]
    try:
        TelegramAPI("TOKEN").belge_gonder(111, dosya, "yedek")
    finally:
        urllib.request.urlopen = eski
    req = yakalanan["req"]
    assert req.full_url.endswith("/sendDocument")
    mesaj = email.message_from_bytes(b"Content-Type: " + req.headers["Content-type"].encode() + b"\r\n\r\n" + req.data)
    parcalar = {p.get_param("name", header="content-disposition"): p for p in mesaj.get_payload()}
    assert parcalar["chat_id"].get_payload() == "111" and parcalar["caption"].get_payload() == "yedek"
    assert parcalar["document"].get_payload(decode=True) == dosya.read_bytes()
    print("✓ 11) Telegram'a dosya gönderimi: multipart gövdesi doğru (chat_id, açıklama, ikili dosya)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm Telegram botu testleri geçti.")
