"""
telegram_bot.py — Faz 5, Adım 5.5: Telegram bildirim + komutlar (docs/faz5_tasarim.md §4)

GÜVENLİK
  * Token yalnız .env'de: TELEGRAM_BOT_TOKEN. Asla loglanmaz, mesajlanmaz.
  * Bot YALNIZ .env'deki TELEGRAM_KULLANICI_ID'ye cevap verir; başkalarını sessizce yok sayar (loglar).
  * Kimlik henüz girilmediyse yalnız /kimim çalışır (kimliğini öğrenmen için).
  * Deftere yazan her komut önce PLAN gösterir; kayıt yalnız /evet ile (30 dk içinde). /hayir iptal eder.

KOMUTLAR
  /durum                         rapor
  /maas  [ek=5000] [birikim=-8000] [tutar=68000]
  /fon <bakiye>                  TL fonun gerçek bakiyesi
  /oneri                         çekirdek alım önerisi
  /aldim <tl> <usd> <adet> <fiyat> [komisyon]
  /iptal <no> <neden>
  /evet  /hayir  /yardim  /kimim
  Sayılar: binlik ayırıcı KULLANMA. Ondalık için nokta ya da virgül olur (0,468 = 0.468).

GÜNLÜK KONTROL (bot açıkken her gün 18:00'den sonra bir kez kendiliğinden; elle: --kontrol)
  ayın 1-5'i, maaş kaydı yoksa -> maaş hatırlatması (ayda bir)
  ayın son 2 günü             -> fon bakiyesi hatırlatması (ayda bir)
  alım koşulu oluştuysa       -> alım önerisi (bekleyen tutar değiştikçe)
  çekirdek zirveden %15/25/35 -> bilgilendirme (her eşik bir kez; toparlanınca sıfırlanır) — SATIŞ ÖNERİSİ YOK
  tampon < 1 ay               -> uyarı (ayda bir)
  kur/fiyat bayat             -> uyarı (günde bir)

Kullanım:
  python src/telegram_bot.py              # sürekli dinle (VPS'te servis olarak); günlük kontrol ve
                                          # pazar akşamı yedek kendiliğinden
  python src/telegram_bot.py --kontrol    # günlük kontrolü bir kez çalıştır ve bildir
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aylik import maas_kaydedildi_mi, maas_kaydet, maas_plani, maas_plani_metni, oneri_metni, rapor_metni, tl  # noqa: E402
from defter import DEFTER_DOSYA, Defter, DefterHatasi          # noqa: E402
from kovalar import alim_onerisi, dusus_seviyesi, kisisel_yukle, parametreler, tampon_gideri   # noqa: E402
from piyasa import Piyasa, PiyasaHatasi                        # noqa: E402

KOK = Path(__file__).resolve().parent.parent
DURUM_DOSYA = KOK / "data" / "bot_durum.json"
ONAY_SURESI = timedelta(minutes=30)
KONTROL_SAATI = 18          # günlük kontrol (TSİ); bot açıksa bu saatten sonra günde bir kez
YEDEK_GUNU, YEDEK_SAATI = 6, 20   # pazar 20:00'den sonra haftada bir yedek + Telegram'a gönderim
log = logging.getLogger("bot")

YARDIM = """Komutlar:
/durum — rapor
/maas [ek=5000] [birikim=-8000] [tutar=68000] — maaş günü planı
/fon <bakiye> — TL fonun gerçek bakiyesi
/oneri — çekirdek alım önerisi
/aldim <tl> <usd> <adet> <fiyat> [komisyon] — Midas alımını kaydet
/iptal <no> <neden> — kaydı ters kayıtla geri al
/evet — bekleyen işlemi kaydet · /hayir — vazgeç
Sayılarda binlik ayırıcı kullanma; ondalık için nokta ya da virgül olur."""


def sayi(s: str) -> float:
    """'16000', '0,468', '670.1', '-8000' -> float. Binlik ayırıcı desteklenmez (belirsizlik olmasın)."""
    s = s.strip().replace(" ", "")
    if s.count(",") + s.count(".") > 1:
        raise ValueError(f"'{s}': binlik ayırıcı kullanma (ör. 16000 ya da 0,468)")
    return float(s.replace(",", "."))


# ----------------------------------------------------------------------------- Telegram API
class TelegramAPI:
    def __init__(self, token: str):
        self._url = f"https://api.telegram.org/bot{token}/"

    def _istek(self, metod: str, veri: dict, zaman_asimi: int = 70) -> dict:
        import urllib.request
        req = urllib.request.Request(self._url + metod, data=json.dumps(veri).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=zaman_asimi) as r:
            return json.loads(r.read().decode())

    def guncellemeler(self, offset: int | None, timeout: int = 50) -> list[dict]:
        v = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            v["offset"] = offset
        return self._istek("getUpdates", v, timeout + 20).get("result", [])

    def gonder(self, chat_id: int, metin: str) -> None:
        for i in range(0, len(metin), 3900):                     # Telegram sınırı 4096
            self._istek("sendMessage", {"chat_id": chat_id, "text": metin[i:i + 3900]}, 30)

    def belge_gonder(self, chat_id: int, yol: Path, aciklama: str = "") -> None:
        """Dosya gönderir (multipart/form-data, harici kütüphane yok)."""
        import urllib.request
        import uuid
        sinir = uuid.uuid4().hex
        govde = b""
        for ad, deger in (("chat_id", str(chat_id)), ("caption", aciklama)):
            govde += (f"--{sinir}\r\nContent-Disposition: form-data; name=\"{ad}\"\r\n\r\n{deger}\r\n").encode()
        govde += (f"--{sinir}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{yol.name}\"\r\n"
                  "Content-Type: application/octet-stream\r\n\r\n").encode() + yol.read_bytes() + f"\r\n--{sinir}--\r\n".encode()
        req = urllib.request.Request(self._url + "sendDocument", data=govde,
                                     headers={"Content-Type": f"multipart/form-data; boundary={sinir}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()


# ----------------------------------------------------------------------------- bot
class Bot:
    def __init__(self, api, yetkili_id: int | None, defter_yolu: Path = DEFTER_DOSYA,
                 durum_yolu: Path = DURUM_DOSYA, piyasa=None, kisisel_fn: Callable[[], dict] = kisisel_yukle,
                 p: dict | None = None, simdi: Callable[[], datetime] = datetime.now):
        self.api, self.yetkili = api, yetkili_id
        self.defter_yolu, self.durum_yolu = Path(defter_yolu), Path(durum_yolu)
        self.piyasa = piyasa or Piyasa()
        self.kisisel_fn, self.p, self.simdi = kisisel_fn, p or parametreler(), simdi

    # -- kalıcı durum
    def durum(self) -> dict:
        if self.durum_yolu.exists():
            return json.loads(self.durum_yolu.read_text(encoding="utf-8"))
        return {"son_update": None, "bekleyen": None, "bildirilen": {}}

    def durum_yaz(self, d: dict) -> None:
        self.durum_yolu.parent.mkdir(parents=True, exist_ok=True)
        self.durum_yolu.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    def gonder(self, metin: str) -> None:
        if self.yetkili is not None:
            self.api.gonder(self.yetkili, metin)

    # -- mesaj işleme
    def isle(self, mesaj: dict) -> str | None:
        """Tek mesajı işler; gönderilen cevabı döndürür (test için)."""
        kimden = mesaj.get("from", {}).get("id")
        chat = mesaj.get("chat", {}).get("id")
        metin = (mesaj.get("text") or "").strip()
        if not metin.startswith("/"):
            return None
        komut, *arg = metin.split()
        komut = komut.split("@")[0].lower()
        if komut == "/kimim" and self.yetkili is None:
            cevap = (f"Kullanıcı kimliğin: {kimden}\n.env dosyasına TELEGRAM_KULLANICI_ID={kimden} "
                     "satırını ekleyip botu yeniden başlat.")
            self.api.gonder(chat, cevap)
            return cevap
        if self.yetkili is None or kimden != self.yetkili:
            log.warning("Yetkisiz mesaj yok sayıldı: kullanıcı %s", kimden)
            return None
        try:
            cevap = self._komut(komut, arg)
        except (DefterHatasi, ValueError, PiyasaHatasi) as e:
            cevap = f"Yapılmadı: {e}"
        except Exception as e:                                    # bot asla çökmesin
            log.exception("komut hatası")
            cevap = f"Beklenmeyen hata: {type(e).__name__}. Ayrıntı logs/bot.log'da."
        self.gonder(cevap)
        return cevap

    def _bekleyen_yaz(self, tur: str, veri: dict, plan_metni: str) -> str:
        d = self.durum()
        d["bekleyen"] = {"tur": tur, "veri": veri, "zaman": self.simdi().isoformat()}
        self.durum_yaz(d)
        return plan_metni + "\n\nKaydetmek için /evet · vazgeçmek için /hayir (30 dk geçerli)"

    def _komut(self, komut: str, arg: list[str]) -> str:
        bugun = self.simdi().date()
        ay = f"{bugun:%Y-%m}"
        kis = self.kisisel_fn()
        with Defter(self.defter_yolu) as d:
            if komut in ("/yardim", "/start"):
                return YARDIM
            if komut in ("/durum", "/rapor"):
                return rapor_metni(d, self.piyasa, kis, self.p, bugun)
            if komut == "/oneri":
                return oneri_metni(d, self.piyasa, self.p, bugun)[0]
            if komut == "/maas":
                o = {}
                for a in arg:
                    if "=" not in a:
                        raise ValueError(f"'{a}': ek=…, birikim=… ya da tutar=… biçiminde yaz")
                    k, v = a.split("=", 1)
                    if k not in ("ek", "birikim", "tutar"):
                        raise ValueError(f"Bilinmeyen seçenek: {k}")
                    o[k] = sayi(v)
                m = maas_plani(d, kis, self.p, ay, o.get("tutar"), o.get("ek", 0.0), o.get("birikim"))
                metin = maas_plani_metni(m, self.p)
                if maas_kaydedildi_mi(d, ay):
                    return metin + f"\n\n{ay} maaşı zaten kaydedilmiş; kayıt yapılmayacak."
                return self._bekleyen_yaz("maas", {"ay": ay, **o}, metin)
            if komut == "/fon":
                if len(arg) != 1:
                    raise ValueError("Kullanım: /fon <bakiye>")
                yeni = sayi(arg[0])
                b = d.bakiye()
                fark = yeni - b["tampon_tl"] - b["bekleyen_tl"]
                metin = (f"Defterde fon {tl(b['tampon_tl'] + b['bekleyen_tl'])} | gerçek {tl(yeni)} | "
                         f"fark (getiri) {tl(fark)}")
                if abs(fark) < 0.005:
                    return metin + "\nFark yok, kayıt gerekmiyor."
                return self._bekleyen_yaz("fon", {"bakiye": yeni}, metin)
            if komut == "/aldim":
                if len(arg) not in (4, 5):
                    raise ValueError("Kullanım: /aldim <tl> <usd> <adet> <fiyat> [komisyon]")
                t_, u, a_, f = (sayi(x) for x in arg[:4])
                kom = sayi(arg[4]) if len(arg) == 5 else self.p["komisyon_usd"]
                metin = (f"ALIM: {t_:,.2f} TL → {u:,.2f} $ (kur {t_ / u:.4f}); {a_} × {f} $ + {kom} $ komisyon "
                         f"= {a_ * f + kom:,.2f} $; artan {u - a_ * f - kom:,.2f} $")
                return self._bekleyen_yaz("aldim", {"tl": t_, "usd": u, "adet": a_, "fiyat": f, "kom": kom}, metin)
            if komut == "/iptal":
                if len(arg) < 2:
                    raise ValueError("Kullanım: /iptal <no> <neden>")
                return self._bekleyen_yaz("iptal", {"no": int(arg[0]), "neden": " ".join(arg[1:])},
                                          f"İşlem #{arg[0]} ters kayıtla iptal edilecek.")
            if komut == "/hayir":
                durum = self.durum()
                durum["bekleyen"] = None
                self.durum_yaz(durum)
                return "Vazgeçildi; hiçbir şey kaydedilmedi."
            if komut == "/evet":
                return self._onayla(d, kis, bugun)
        return "Bilinmeyen komut. /yardim"

    def _onayla(self, d: Defter, kis: dict, bugun: date) -> str:
        durum = self.durum()
        b = durum.get("bekleyen")
        durum["bekleyen"] = None
        self.durum_yaz(durum)
        if not b:
            return "Onay bekleyen işlem yok."
        if self.simdi() - datetime.fromisoformat(b["zaman"]) > ONAY_SURESI:
            return "Bekleyen işlemin süresi doldu (30 dk). Komutu yeniden gönder."
        v, t = b["veri"], bugun.isoformat()
        if b["tur"] == "maas":                                   # plan onay anında yeniden hesaplanır
            m = maas_plani(d, kis, self.p, v["ay"], v.get("tutar"), v.get("ek", 0.0), v.get("birikim"))
            no = maas_kaydet(d, m, t)
            sonraki = oneri_metni(d, self.piyasa, self.p, bugun)[0]
            return f"Kaydedildi (işlem #{no}). Tampon: {tl(d.bakiye()['tampon_tl'])}\n\n{sonraki}"
        if b["tur"] == "fon":
            no = d.fon_guncelle(t, v["bakiye"])
            return f"Kaydedildi (işlem #{no})." if no else "Fark kalmamış; kayıt gerekmedi."
        if b["tur"] == "aldim":
            no = d.alim_kaydet(t, v["tl"], v["usd"], v["adet"], v["fiyat"], v["kom"])
            return f"Kaydedildi (işlem #{no}). Çekirdek: {d.bakiye()['cekirdek_adet']:.6f} {self.p['cekirdek_etf']}"
        if b["tur"] == "iptal":
            return f"İptal edildi (ters kayıt #{d.iptal(v['no'], v['neden'])})."
        return "Bilinmeyen bekleyen işlem."

    # -- günlük kontrol
    def gunluk_kontrol(self) -> list[str]:
        simdi = self.simdi()
        bugun, ay = simdi.date(), f"{simdi:%Y-%m}"
        durum = self.durum()
        bil = durum.setdefault("bildirilen", {})
        mesajlar = []
        kis = self.kisisel_fn()
        with Defter(self.defter_yolu) as d:
            b = d.bakiye()
            if bugun.day <= 5 and not maas_kaydedildi_mi(d, ay) and bil.get("maas_hatirlatma") != ay:
                mesajlar.append(f"Maaş günü ({ay}). Maaş yattıysa planı görmek için /maas")
                bil["maas_hatirlatma"] = ay
            if (bugun + timedelta(days=2)).month != bugun.month and bil.get("fon_hatirlatma") != ay:
                mesajlar.append("Ay sonu: TL fonun güncel bakiyesini gir → /fon <bakiye>")
                bil["fon_hatirlatma"] = ay
            G = tampon_gideri(ay, kis, self.p)
            if G > 0 and b["tampon_tl"] < self.p["tampon_kritik_ay"] * G and bil.get("tampon_kritik") != ay:
                mesajlar.append(f"⚠ Tampon {tl(b['tampon_tl'])} = {b['tampon_tl'] / G:.1f} ay; 1 aylık giderin altında.")
                bil["tampon_kritik"] = ay
            try:
                k, f = self.piyasa.kur(), self.piyasa.fiyat(self.p["cekirdek_etf"])
            except PiyasaHatasi as e:
                k = f = None
                if bil.get("veri_hatasi") != str(bugun):
                    mesajlar.append(f"⚠ Piyasa verisi alınamadı: {e}")
                    bil["veri_hatasi"] = str(bugun)
            if k and f:
                if (k.bayat or f.bayat) and bil.get("bayat") != str(bugun):
                    mesajlar.append(f"⚠ Veri bayat: kur {k.tarih}, {self.p['cekirdek_etf']} {f.tarih}. İnterneti/anahtarları kontrol et.")
                    bil["bayat"] = str(bugun)
                o = alim_onerisi(b["bekleyen_tl"], k.deger, f.deger, bugun.month, self.p)
                if o and bil.get("oneri_bekleyen") != round(b["bekleyen_tl"], 2):
                    mesajlar.append(oneri_metni(d, self.piyasa, self.p, bugun)[0])
                    bil["oneri_bekleyen"] = round(b["bekleyen_tl"], 2)
                h = d.hareketler()
                alim = h[(h["kova"] == "cekirdek") & (h["tur"] == "alim")]
                if len(alim):
                    z = self.piyasa.zirve(self.p["cekirdek_etf"], date.fromisoformat(alim["tarih"].min()))
                    sv = dusus_seviyesi(z, f.deger, self.p) if z else 0
                    if sv > bil.get("dusus", 0):
                        mesajlar.append(
                            f"{self.p['cekirdek_etf']} zirveden %{100 * (f.deger / z - 1):.1f} ({sv}% eşiği). "
                            "Bu bir bilgilendirme: plan değişmedi, çekirdek satılmaz; birikim kuralı aynen sürer.")
                    if sv > bil.get("dusus", 0):
                        bil["dusus"] = sv
                    elif z and f.deger / z > 0.90:                # zirveye %10 yaklaşınca sıfırla (gidip gelme
                        bil["dusus"] = 0                          # durumunda aynı eşik tekrar tekrar bildirilmez)
        self.durum_yaz(durum)
        for m in mesajlar:
            self.gonder(m)
        return mesajlar

    # -- zamanlı işler (bot süreci içinde: ayrı zamanlayıcı ve dosya yarışı yok)
    def zamanli_isler(self) -> list[str]:
        simdi = self.simdi()
        bugun = str(simdi.date())
        yapilan = []
        d = self.durum()
        if simdi.hour >= KONTROL_SAATI and d.get("son_kontrol") != bugun:
            d["son_kontrol"] = bugun
            self.durum_yaz(d)
            self.gunluk_kontrol()
            yapilan.append("kontrol")
        d = self.durum()
        if simdi.weekday() == YEDEK_GUNU and simdi.hour >= YEDEK_SAATI and d.get("son_yedek") != bugun:
            from yedek import yedek_al
            d["son_yedek"] = bugun
            self.durum_yaz(d)
            yol = yedek_al(self.defter_yolu, self.defter_yolu.parent / "yedek", gun=simdi.date())
            if self.yetkili is not None and hasattr(self.api, "belge_gonder"):
                self.api.belge_gonder(self.yetkili, yol, f"Haftalık defter yedeği {bugun}. Saklaman yeterli.")
            yapilan.append("yedek")
        return yapilan

    # -- dinleme döngüsü
    def dinle(self, tur_sayisi: int | None = None) -> None:
        n = 0
        while tur_sayisi is None or n < tur_sayisi:
            n += 1
            durum = self.durum()
            try:
                for g in self.api.guncellemeler(durum.get("son_update")):
                    durum = self.durum()
                    durum["son_update"] = g["update_id"] + 1
                    self.durum_yaz(durum)                         # önce işaretle: aynı mesaj iki kez işlenmez
                    if "message" in g:
                        self.isle(g["message"])
                self.zamanli_isler()
            except Exception:
                log.exception("güncelleme alınamadı; 30 sn sonra yeniden")
                time.sleep(30)


def main() -> None:
    import argparse
    from dotenv import load_dotenv
    ap = argparse.ArgumentParser(description="Telegram botu (Faz 5)")
    ap.add_argument("--kontrol", action="store_true", help="günlük kontrolü bir kez çalıştır")
    a = ap.parse_args()
    (KOK / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=KOK / "logs" / "bot.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(KOK / ".env")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(".env'de TELEGRAM_BOT_TOKEN yok (BotFather'dan al).")
    kid = os.getenv("TELEGRAM_KULLANICI_ID", "").strip()
    yetkili = int(kid) if kid else None
    if not DEFTER_DOSYA.exists():
        raise SystemExit("Defter yok. Önce: python src/aylik.py kurulum")
    bot = Bot(TelegramAPI(token), yetkili)
    if a.kontrol:
        if yetkili is None:
            raise SystemExit("TELEGRAM_KULLANICI_ID yok: önce botu dinleme modunda açıp /kimim yaz.")
        for m in bot.gunluk_kontrol():
            print("gönderildi:", m.splitlines()[0])
        return
    print("Bot dinliyor (durdurmak için Ctrl+C)." +
          ("" if yetkili else " Kimlik tanımsız: Telegram'dan /kimim yaz."))
    bot.dinle()


if __name__ == "__main__":
    main()
