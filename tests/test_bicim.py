"""
tests/test_bicim.py — Faz 6: Telegram mesaj biçimi (HTML) — bütün komut çıktıları geçerli mi, telefona sığıyor mu

Çalıştır:  python tests/test_bicim.py   (internetsiz)
"""
import json
import logging
import sys
import tempfile
import urllib.error
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bicim import duz, esc, gecerli_mi, parcala   # noqa: E402

logging.disable(logging.CRITICAL)


def test_dogrulayici():
    assert gecerli_mi("<b>x</b> <i>y</i> <pre>a</pre>")[0]
    assert not gecerli_mi("<b>x")[0] and not gecerli_mi("AT&T")[0] and not gecerli_mi("a < b")[0]
    assert not gecerli_mi("<u>x</u>")[0] and not gecerli_mi("<pre>" + "x" * 40 + "</pre>")[0]
    assert gecerli_mi(esc("AT&T <kötü> başlık"))[0]
    assert duz("<b>A &amp; B</b>") == "A & B"
    print("✓ 1) doğrulayıcı: kaçırılmamış &, <, >, izinsiz/dengesiz etiket ve telefona sığmayan tablo yakalanır")


def test_parcalama():
    uzun = "\n\n".join(f"Paragraf {i}\n" + "x" * 900 for i in range(10))
    p = parcala(uzun, 3800)
    assert all(len(x) <= 3800 for x in p) and "\n\n".join(p) == uzun
    tek = "satır\n" * 1500
    assert all(len(x) <= 3800 for x in parcala(tek, 3800))
    print("✓ 2) uzun mesaj paragraf sınırından bölünür (Telegram 4096 sınırı), içerik kaybolmaz")


def test_telegram_html_ve_yedek():
    from telegram_bot import TelegramAPI
    api = TelegramAPI("sahte")
    giden = []

    def istek(metod, veri, z=70):
        giden.append(veri)
        if veri.get("parse_mode") == "HTML" and "BOZUK" in veri["text"]:
            raise urllib.error.HTTPError("u", 400, "Bad Request", {}, None)
        return {}
    api._istek = istek
    api.gonder(1, "<b>iyi</b>")
    assert giden[-1]["parse_mode"] == "HTML" and giden[-1]["link_preview_options"]["is_disabled"]
    api.gonder(1, "<b>BOZUK</b> AT&T")
    assert "parse_mode" not in giden[-1] and giden[-1]["text"] == "BOZUK AT&T"
    print("✓ 3) mesajlar HTML gider, bağlantı önizlemesi kapalı; Telegram reddederse düz metin olarak yeniden gönderilir")


def test_butun_komutlar_gecerli_html():
    import test_hisse as th
    from fon_veri import FonVeri
    from haber import VARSAYILAN, HaberAnaliz
    from test_fon import ornek_liste
    dizin, saat = Path(tempfile.mkdtemp()), th.Saat()
    bar_getir, _ = th.sahte_kaynak()
    bot = th._bot(dizin, saat, bar_getir)
    import rapor_komutlari
    bot.komutlar.update(rapor_komutlari.KOMUTLAR)

    def liste():
        L = ornek_liste()
        for r in L:
            if r["fonKodu"] == "A5":
                r["fonUnvan"] = "AT&T <TEST> PORTFÖY ALTIN FONU (KIYMETLİ MADEN)"
        return L
    bot.fon_veri = FonVeri(dizin / "anlik2", liste, bugun=lambda: saat.t.date(), fiyat_getir=lambda k: [
        {"tarih": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "fiyat": 1 + i * 0.01} for i in range(300)])
    haberler = [{"id": 1, "tarih": "2026-12-05T14:00:00+00:00", "baslik": "AT&T <b>kırık</b> başlık",
                 "ozet": "", "kaynak": "x&y", "url": "https://a.b/?q=1&r=2", "semboller": ["H19"]}]
    cevap = json.dumps({"ton": "karışık", "ozet": "Gelirler <arttı> & maliyetler de.", "onemli": ["05.12 — A&B"]})
    bot.haber_analiz = HaberAnaliz(dizin / "h.sqlite", lambda s, b, e: haberler, lambda *a: (cevap, 1, 1),
                                   anahtar_var=lambda: True, simdi=saat, ayar=VARSAYILAN)
    komutlar = ["/yardim", "/analiz H19", "/analiz H00", "/analiz KISA", "/analiz A5", "/analiz YOKK", "/analiz",
                "/haber H19", "/fon A5", "/fon A7", "/fon P0", "/fon YNI", "/fon ZZZ", "/fon_tara", "/fon_tara para",
                "/fon_tara altın", "/fon_tara uzay", "/ekle H19", "/ekle fon A5", "/ekle fon QQQ", "/liste",
                "/cikar H19", "/bilinmeyen", "/tara", "/karne"]
    for k in komutlar:
        m = bot.isle({**th.M, "text": k})
        ok, neden = gecerli_mi(m)
        assert ok, f"{k}: {neden}\n{m}"
    a5 = bot.isle({**th.M, "text": "/fon A5"})
    assert "AT&amp;T &lt;TEST&gt;" in a5
    h = bot.isle({**th.M, "text": "/haber H19"})
    assert "AT&amp;T &lt;b&gt;kırık" in h and 'href="https://a.b/?q=1&amp;r=2"' in h
    print(f"✓ 4) {len(komutlar)} komut çıktısının hepsi geçerli Telegram HTML; dış metindeki &, <, > kaçırılıyor; "
          "tablolar telefona sığıyor (≤32 karakter)")


if __name__ == "__main__":
    for ad, f in list(globals().items()):
        if ad.startswith("test_") and callable(f):
            f()
    print("Tüm biçim testleri geçti.")
