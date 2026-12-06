"""
bicim.py — Faz 6: Telegram mesaj biçimi (HTML) yardımcıları

Telegram'a giden bütün komut cevapları HTML'dir (parse_mode=HTML): <b>, <i>, <pre>.
Kural: dışarıdan gelen her metin (fon unvanı, haber başlığı, hata mesajı) esc() ile kaçırılır;
'<', '>' ve '&' kaçırılmazsa Telegram mesajı reddeder (TelegramAPI bu durumda düz metne düşer).

Telefon ekranı için: <pre> blokları en fazla ~32 karakter genişlikte tutulur (kaymasın),
düz satırlar kısa tutulur, bölümler boş satırla ayrılır.
"""
from __future__ import annotations

import html
import re

import pandas as pd

EMOJI = {"AL": "🟢", "TUT": "🟡", "SAT": "🔴"}
PRE_GENISLIK = 32


def esc(x) -> str:
    return html.escape(str(x), quote=False)


def b(x) -> str:
    return f"<b>{esc(x)}</b>"


def i(x) -> str:
    return f"<i>{esc(x)}</i>"


def pre(satirlar: list[str]) -> str:
    return "<pre>" + esc("\n".join(s.rstrip() for s in satirlar)) + "</pre>"


def isaret(p: float) -> str:
    """Skor bileşeni işareti: ✅ lehte, ❌ aleyhte, ➖ nötr."""
    return "✅" if p > 0 else "❌" if p < 0 else "➖"


def skor(x: float) -> str:
    return f"{int(x):+d}".replace("-", "−")


def baslik(etiket: str, ad: str, puan: float, en_fazla: int) -> str:
    return f"{EMOJI.get(etiket, '⚪')} <b>{esc(ad)} · {etiket}</b>   skor {skor(puan)}/{en_fazla}"


def yuzde(x, ondalik: int = 1, isaretli: bool = True) -> str:
    """0,123 -> '+%12,3' (oran) — Türkçe biçim, eksi için gerçek eksi işareti."""
    if x is None or pd.isna(x):
        return "—"
    v = abs(x) * 100
    s = f"%{v:.{ondalik}f}".replace(".", ",")
    return (("−" if x < 0 else "+") + s) if isaretli else s


def sayi(x, ondalik: int = 2) -> str:
    if x is None or pd.isna(x):
        return "—"
    return f"{x:,.{ondalik}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def tablo_sayi(x) -> str:
    """Getiri tablosu hücresi (yüzde puanı, ör. 23.7): 5 karakteri aşmaz; |x| >= 100 ise ondalıksız."""
    if x is None or pd.isna(x):
        return "—"
    s = f"{x:+.0f}" if abs(x) >= 99.95 else f"{x:+.1f}"
    return s.replace(".", ",").replace("-", "−")


def duz(metin: str) -> str:
    """HTML'i düz metne çevirir (Telegram HTML'i reddederse yedek gönderim, log)."""
    return html.unescape(re.sub(r"</?(b|i|pre|code|a)( [^>]*)?>", "", metin))


def parcala(metin: str, sinir: int = 3800) -> list[str]:
    """Uzun mesajı Telegram sınırının (4096) altında, paragraf sınırlarından böler (<pre> içi bölünmez:
    <pre> bloklarında boş satır yoktur)."""
    if len(metin) <= sinir:
        return [metin]
    parca, simdiki = [], ""
    for p in metin.split("\n\n"):
        aday = (simdiki + "\n\n" + p) if simdiki else p
        if len(aday) <= sinir:
            simdiki = aday
            continue
        if simdiki:
            parca.append(simdiki)
        while len(p) > sinir:                      # tek paragraf bile uzunsa satırdan böl
            kes = p.rfind("\n", 0, sinir)
            kes = kes if kes > 0 else sinir
            parca.append(p[:kes])
            p = p[kes:].lstrip("\n")
        simdiki = p
    if simdiki:
        parca.append(simdiki)
    return parca


IZINLI_ETIKET = {"b", "i", "pre", "a"}


def gecerli_mi(metin: str) -> tuple[bool, str]:
    """Telegram HTML kurallarına uygunluk (testler için): yalnız izinli etiketler, kapanışlar dengeli,
    etiket dışında çıplak '<', '>' ya da varlık olmayan '&' yok, <pre> satırları telefona sığar."""
    yigin = []
    for m in re.finditer(r"<(/?)([a-zA-Z]+)([^>]*)>", metin):
        kapanis, ad = m.group(1) == "/", m.group(2).lower()
        if ad not in IZINLI_ETIKET:
            return False, f"izinsiz etiket <{ad}>"
        if kapanis:
            if not yigin or yigin.pop() != ad:
                return False, f"dengesiz </{ad}>"
        else:
            yigin.append(ad)
    if yigin:
        return False, f"kapanmamış <{yigin[-1]}>"
    kalan = re.sub(r"<(/?)([a-zA-Z]+)([^>]*)>", "", metin)
    if "<" in kalan or ">" in kalan:
        return False, "kaçırılmamış < ya da >"
    if re.search(r"&(?!(amp|lt|gt|quot|#\d+);)", kalan):
        return False, "kaçırılmamış &"
    for blok in re.findall(r"<pre>(.*?)</pre>", metin, re.S):
        for satir in html.unescape(blok).split("\n"):
            if len(satir) > PRE_GENISLIK:
                return False, f"<pre> satırı {len(satir)} > {PRE_GENISLIK}: {satir!r}"
    return True, ""
