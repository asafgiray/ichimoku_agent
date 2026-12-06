"""
tests/test_telegram_bot.py — bot altyapısı (sahte Telegram + sahte piyasa; hiçbir şey gönderilmez)

Çalıştır:  python tests/test_telegram_bot.py
"""
import logging
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from piyasa import Deger, PiyasaHatasi                       # noqa: E402
from telegram_bot import Bot                                  # noqa: E402

BEN, YABANCI = 111, 999
logging.disable(logging.CRITICAL)


class SahteAPI:
    def __init__(self):
        self.giden, self.kuyruk = [], []

    def gonder(self, chat_id, metin):
        self.giden.append((chat_id, metin))

    def guncellemeler(self, offset, timeout=50):
        g = [x for x in self.kuyruk if offset is None or x["update_id"] >= offset]
        self.kuyruk = []
        return g


class SahtePiyasa:
    def __init__(self, hata=False):
        self.hata = hata

    def kur(self, tarih=None):
        if self.hata:
            raise PiyasaHatasi("ağ yok")
        return Deger(date(2026, 12, 4), 50.8999, "test")

    def fiyat(self, sembol):
        return Deger(date(2026, 12, 4), 669.37, "test")


class Saat:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def kur(saat, yetkili=BEN, piyasa=None, **kw):
    api = SahteAPI()
    bot = Bot(api, yetkili, Path(tempfile.mkdtemp()) / "durum.json", piyasa or SahtePiyasa(), simdi=saat, **kw)
    return bot, api


def msg(metin, kimden=BEN):
    return {"from": {"id": kimden}, "chat": {"id": kimden}, "text": metin}


def test_yetki_ve_kimim():
    bot, _ = kur(Saat(datetime(2026, 12, 6, 12)), yetkili=None)
    assert "111" in bot.isle(msg("/kimim"))
    assert bot.isle(msg("/durum")) is None, "kimlik tanımsızken başka komut çalışmaz"
    bot2, api2 = kur(Saat(datetime(2026, 12, 6, 12)))
    assert bot2.isle(msg("/durum", YABANCI)) is None and api2.giden == []
    assert bot2.isle(msg("/kimim", YABANCI)) is None
    print("✓ 1) yetki: yabancılar yok sayılır; /kimim yalnız kurulumda çalışır")


def test_temel_komutlar():
    bot, _ = kur(Saat(datetime(2026, 12, 6, 12)))
    y = bot.isle(msg("/yardim"))
    assert "/durum" in y and "/yardim" in y and bot.isle(msg("/start")) == y
    d = bot.isle(msg("/durum"))
    assert "USD/TRY 50.8999" in d and "VOO 669.37" in d
    assert "Bilinmeyen komut" in bot.isle(msg("/maas"))
    bot2, _ = kur(Saat(datetime(2026, 12, 6, 12)), piyasa=SahtePiyasa(hata=True))
    assert "Piyasa verisi alınamadı" in bot2.isle(msg("/durum"))
    print("✓ 2) /yardim, /durum çalışıyor; kaldırılan komutlar (ör. /maas) 'bilinmeyen'; ağ hatası çökertmez")


def test_eklenti_komut_ve_hata_izolasyonu():
    def k_deneme(bot, arg):
        return "deneme " + " ".join(arg)

    def k_bozuk(bot, arg):
        raise RuntimeError("iç hata")
    bot, _ = kur(Saat(datetime(2026, 12, 6, 12)), komutlar={"/deneme": (k_deneme, "test"), "/bozuk": (k_bozuk, "x")})
    assert bot.isle(msg("/deneme NVDA")) == "deneme NVDA"
    assert "/deneme — test" in bot.isle(msg("/yardim"))
    assert "Beklenmeyen hata: RuntimeError" in bot.isle(msg("/bozuk"))
    print("✓ 3) analiz modülleri komut olarak eklenebiliyor; bir komutun hatası botu düşürmüyor")


def test_zamanlayici():
    calisan = []

    def g(ad):
        def gorev(bot):
            calisan.append(ad)
            return [f"{ad} raporu"]
        return gorev

    def bozuk(bot):
        raise ValueError("veri yok")
    saat = Saat(datetime(2026, 12, 5, 17, 10))                   # cumartesi
    bot, api = kur(saat, gorevler={"saatlik": [g("s")], "gunluk": [bozuk, g("g")], "haftalik": [g("h")]})
    assert bot.zamanli_isler() == ["saatlik"] and bot.zamanli_isler() == []
    saat.t = datetime(2026, 12, 5, 18, 5)
    assert bot.zamanli_isler() == ["saatlik", "gunluk"], "bozuk görev diğerlerini engellememeli"
    saat.t = datetime(2026, 12, 5, 18, 50)
    assert bot.zamanli_isler() == []
    saat.t = datetime(2026, 12, 6, 20, 1)                        # pazar 20:01
    assert bot.zamanli_isler() == ["saatlik", "gunluk", "haftalik"]
    assert calisan == ["s", "s", "g", "s", "g", "h"]
    assert [m for _, m in api.giden] == ["s raporu", "s raporu", "g raporu", "s raporu", "g raporu", "h raporu"]
    print("✓ 4) zamanlayıcı: saatlik her saat, günlük 18:00 sonrası, haftalık pazar 20:00 sonrası birer kez")


def test_dinle_ayni_mesaji_iki_kez_islemez():
    bot, api = kur(Saat(datetime(2026, 12, 6, 9)))
    api.kuyruk = [{"update_id": 5, "message": msg("/yardim")}]
    bot.dinle(tur_sayisi=1)
    api.kuyruk = [{"update_id": 5, "message": msg("/yardim")}]   # Telegram aynı güncellemeyi yeniden yollarsa
    bot.dinle(tur_sayisi=1)
    assert sum("Komutlar" in m for _, m in api.giden) == 1 and bot.durum()["son_update"] == 6
    print("✓ 5) dinleme döngüsü: aynı güncelleme iki kez işlenmez")


def test_belge_gonder_multipart():
    import email
    import urllib.request
    from telegram_bot import TelegramAPI
    dosya = Path(tempfile.mkdtemp()) / "rapor.csv"
    dosya.write_bytes(b"kod,getiri\nABC,0.12\n")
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
        TelegramAPI("TOKEN").belge_gonder(111, dosya, "haftalık rapor")
    finally:
        urllib.request.urlopen = eski
    req = yakalanan["req"]
    mesaj = email.message_from_bytes(b"Content-Type: " + req.headers["Content-type"].encode() + b"\r\n\r\n" + req.data)
    parca = {p.get_param("name", header="content-disposition"): p for p in mesaj.get_payload()}
    assert parca["chat_id"].get_payload() == "111" and parca["document"].get_payload(decode=True) == dosya.read_bytes()
    print("✓ 6) Telegram'a dosya gönderimi (multipart) doğru")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm bot altyapısı testleri geçti.")
