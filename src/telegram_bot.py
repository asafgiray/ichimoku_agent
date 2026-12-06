"""
telegram_bot.py — Analiz ve tavsiye botu: Telegram altyapısı + zamanlayıcı (Faz 6)

Bu dosya YALNIZ altyapıdır: yetki, komut yönlendirme, saatlik/günlük/haftalık görev zamanlayıcısı.
Analiz modülleri (hisse /analiz, fon /fon_analiz, tarama raporları) Faz 6 adımlarında KOMUTLAR ve
GOREVLER sözlüklerine kaydolur; bu dosyayı değiştirmeleri gerekmez.

GÜVENLİK
  * Token yalnız .env'de: TELEGRAM_BOT_TOKEN. Asla loglanmaz, mesajlanmaz.
  * Bot YALNIZ .env'deki TELEGRAM_KULLANICI_ID'ye cevap verir; başkalarını sessizce yok sayar (loglar).
  * Kimlik henüz girilmediyse yalnız /kimim çalışır.

ZAMANLAYICI (bot süreci içinde; ayrı cron yok, dosya yarışı yok)
  saatlik : her saat başından sonra bir kez
  sabah   : pazartesi–cumartesi SABAH_SAAT'ten sonra bir kez
  gunluk  : her gün GUNLUK_SAAT'ten sonra bir kez
  haftalik: her HAFTALIK_GUN, HAFTALIK_SAAT'ten sonra bir kez
  Görevler Bot(..., gorevler={"gunluk": [fn, ...]}) ile verilir; fn(bot) -> list[str] (gönderilecek mesajlar).

Kullanım:
  python src/telegram_bot.py              # sürekli dinle (VPS'te systemd servisi)
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bicim import duz, esc, parcala                             # noqa: E402
from piyasa import Piyasa, PiyasaHatasi                        # noqa: E402

KOK = Path(__file__).resolve().parent.parent
DURUM_DOSYA = KOK / "data" / "bot_durum.json"
GUNLUK_SAAT = 18                       # TSİ; karne kayıtları (yedek; asıl kayıt sabah görevinde)
SABAH_SAAT = (9, 30)                   # TSİ; pazartesi–cumartesi sabah özeti (pazar: haftalık rapor)
HAFTALIK_GUN, HAFTALIK_SAAT = 6, 20    # pazar 20:00
log = logging.getLogger("bot")

Komut = Callable[["Bot", list[str]], str]
Gorev = Callable[["Bot"], list[str]]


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
        """HTML mesaj (bicim.py). Uzunsa paragraf sınırından bölünür (sınır 4096). Telegram HTML'i
        reddederse (400: kaçırılmamış karakter) aynı parça düz metin olarak yeniden gönderilir."""
        import urllib.error
        for parca in parcala(metin):
            try:
                self._istek("sendMessage", {"chat_id": chat_id, "text": parca, "parse_mode": "HTML",
                                            "link_preview_options": {"is_disabled": True}}, 30)
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                log.warning("HTML reddedildi, düz metin gönderiliyor: %s", e.read()[:200])
                self._istek("sendMessage", {"chat_id": chat_id, "text": duz(parca),
                                            "link_preview_options": {"is_disabled": True}}, 30)

    def belge_gonder(self, chat_id: int, yol: Path, aciklama: str = "") -> None:
        """Dosya gönderir (multipart/form-data, harici kütüphane yok) — ör. haftalık rapor dosyası."""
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


# ----------------------------------------------------------------------------- temel komutlar
def k_yardim(bot: "Bot", arg: list[str]) -> str:
    satirlar = ["<b>Komutlar</b>"] + [f"{ad} — {esc(aciklama)}" for ad, (_, aciklama) in sorted(bot.komutlar.items())]
    return "\n".join(satirlar)


def k_durum(bot: "Bot", arg: list[str]) -> str:
    d = bot.durum()
    s = [f"Bot çalışıyor. Başlangıç: {bot.baslangic:%Y-%m-%d %H:%M}"]
    for tur in ("saatlik", "sabah", "gunluk", "haftalik"):
        n = len(bot.gorevler.get(tur, []))
        s.append(f"  {tur}: {n} görev | son çalışma: {d.get('son_' + tur, '—')}")
    try:
        k = bot.piyasa.kur()
        f = bot.piyasa.fiyat("VOO")
        s.append(f"  Veri: USD/TRY {k.deger:.4f} [{k.tarih}{', BAYAT' if k.bayat else ''}] | "
                 f"VOO {f.deger:.2f} $ [{f.tarih}{', BAYAT' if f.bayat else ''}]")
    except PiyasaHatasi as e:
        s.append(f"  ⚠ Piyasa verisi alınamadı: {esc(e)}")
    return "\n".join(s)


TEMEL_KOMUTLAR: dict[str, tuple[Komut, str]] = {
    "/yardim": (k_yardim, "komut listesi"),
    "/durum": (k_durum, "bot ve veri durumu"),
}


# ----------------------------------------------------------------------------- bot
class Bot:
    def __init__(self, api, yetkili_id: int | None, durum_yolu: Path = DURUM_DOSYA, piyasa=None,
                 komutlar: dict[str, tuple[Komut, str]] | None = None,
                 gorevler: dict[str, list[Gorev]] | None = None,
                 simdi: Callable[[], datetime] = datetime.now):
        self.api, self.yetkili, self.durum_yolu = api, yetkili_id, Path(durum_yolu)
        self.piyasa = piyasa or Piyasa()
        self.komutlar = {**TEMEL_KOMUTLAR, **(komutlar or {})}
        self.gorevler = {"saatlik": [], "sabah": [], "gunluk": [], "haftalik": [], **(gorevler or {})}
        self.simdi = simdi
        self.baslangic = simdi()

    # -- kalıcı durum
    def durum(self) -> dict:
        if self.durum_yolu.exists():
            return json.loads(self.durum_yolu.read_text(encoding="utf-8"))
        return {"son_update": None}

    def durum_yaz(self, d: dict) -> None:
        self.durum_yolu.parent.mkdir(parents=True, exist_ok=True)
        self.durum_yolu.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    def gonder(self, metin: str) -> None:
        if self.yetkili is not None:
            self.api.gonder(self.yetkili, metin)

    # -- mesaj işleme
    def isle(self, mesaj: dict) -> str | None:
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
        if komut == "/start":
            komut = "/yardim"
        if komut not in self.komutlar:
            cevap = "Bilinmeyen komut. /yardim"
        else:
            try:
                cevap = self.komutlar[komut][0](self, arg)
            except (ValueError, PiyasaHatasi) as e:
                cevap = f"Yapılmadı: {esc(e)}"
            except Exception as e:                                # bot asla çökmesin
                log.exception("komut hatası")
                cevap = f"Beklenmeyen hata: {type(e).__name__}. Ayrıntı logs/bot.log'da."
        self.gonder(cevap)
        return cevap

    # -- zamanlayıcı
    def _vade(self, tur: str, simdi: datetime) -> str | None:
        """Bu türün şu anki dönem anahtarı (vadesi gelmediyse None)."""
        if tur == "saatlik":
            return f"{simdi:%Y-%m-%d %H}"
        if tur == "sabah":
            return (f"{simdi:%Y-%m-%d}" if simdi.weekday() != 6 and (simdi.hour, simdi.minute) >= SABAH_SAAT
                    else None)
        if tur == "gunluk":
            return f"{simdi:%Y-%m-%d}" if simdi.hour >= GUNLUK_SAAT else None
        if tur == "haftalik":
            return f"{simdi:%G-W%V}" if (simdi.weekday() == HAFTALIK_GUN and simdi.hour >= HAFTALIK_SAAT) else None
        return None

    def zamanli_isler(self) -> list[str]:
        simdi = self.simdi()
        yapilan = []
        for tur in ("saatlik", "sabah", "gunluk", "haftalik"):
            if not self.gorevler.get(tur):
                continue                                          # görevi olmayan tür işaretlenmez
            anahtar = self._vade(tur, simdi)
            d = self.durum()
            if anahtar is None or d.get("son_" + tur) == anahtar:
                continue
            d["son_" + tur] = anahtar                             # önce işaretle: hata olsa da tekrar tekrar denemez
            self.durum_yaz(d)
            for gorev in self.gorevler.get(tur, []):
                try:
                    for m in gorev(self) or []:
                        self.gonder(m)
                except Exception:
                    log.exception("%s görev hatası: %s", tur, getattr(gorev, "__name__", gorev))
            yapilan.append(tur)
        return yapilan

    # -- dinleme döngüsü
    def dinle(self, tur_sayisi: int | None = None) -> None:
        n = 0
        while tur_sayisi is None or n < tur_sayisi:
            n += 1
            try:
                for g in self.api.guncellemeler(self.durum().get("son_update")):
                    d = self.durum()
                    d["son_update"] = g["update_id"] + 1
                    self.durum_yaz(d)                             # önce işaretle: aynı mesaj iki kez işlenmez
                    if "message" in g:
                        self.isle(g["message"])
                self.zamanli_isler()
            except Exception:
                log.exception("döngü hatası; 30 sn sonra yeniden")
                time.sleep(30)


def main() -> None:
    from dotenv import load_dotenv
    (KOK / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=KOK / "logs" / "bot.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(KOK / ".env")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(".env'de TELEGRAM_BOT_TOKEN yok (BotFather'dan al).")
    kid = os.getenv("TELEGRAM_KULLANICI_ID", "").strip()
    import fon_komutlari
    import hisse_komutlari
    import rapor_komutlari
    komutlar, gorevler = {}, {}
    for m in (hisse_komutlari, fon_komutlari, rapor_komutlari):
        komutlar.update(m.KOMUTLAR)
        for tur, liste in m.GOREVLER.items():
            gorevler.setdefault(tur, []).extend(liste)
    bot = Bot(TelegramAPI(token), int(kid) if kid else None, komutlar=komutlar, gorevler=gorevler)
    print("Bot dinliyor (durdurmak için Ctrl+C)." + ("" if kid else " Kimlik tanımsız: Telegram'dan /kimim yaz."))
    bot.dinle()


if __name__ == "__main__":
    main()
