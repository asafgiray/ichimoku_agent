"""
hisse_analiz.py — Faz 6, Adım 6.2: hisse göstergeleri, tavsiye kuralı hisse-v0 ve rapor

KURAL hisse-v0 (2026-12-06; TEST EDİLMEDİ — karnede canlı ölçülür, docs/faz6_tasarim.md)
  Beş bileşen, her biri +1 / 0 / −1 (veri yoksa 0):
    1 Uzun trend   : kapanış > SMA200 -> +1, altında -> −1
    2 Orta trend   : SMA50 > SMA200 -> +1, altında -> −1
    3 Ichimoku     : kapanış bulutun üstünde -> +1, altında -> −1, içinde -> 0
    4 Trend gücü   : ADX(14) >= 20 ve +DI > −DI -> +1; ADX >= 20 ve −DI > +DI -> −1; ADX < 20 -> 0
    5 Momentum     : 12-1 momentum, güncel S&P 500 içinde yüzdelik >= %70 -> +1, <= %30 -> −1
  Skor −5..+5.  AL: skor >= +3 · SAT: skor <= −3 · aksi TUT.  200 seanstan kısa geçmiş -> TUT.
  Bileşenlerin hepsi ders kitabı tanımları ve parametreleridir (Ichimoku 9/26/52/25, ADX 14,
  12-1 momentum 252/21); optimize EDİLMEZ. Değişiklik = yeni kural sürümü (hisse-v1 ...).

BİLGİ (skora girmez): RSI(14), ATR(14) ile zarar-kes önerisi, 52 hafta zirvesine uzaklık, son 20 gün,
yıllık oynaklık, hacim oranı, SPY'a göre 63 günlük göreceli güç, piyasa rejimi (SPY > SMA200).

Look-ahead yok: tüm değerler son tamamlanmış seansın kapanışında bilinir (ichimoku.py, destek.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from destek import VARSAYILAN as DESTEK_P, destek, rma
from ichimoku import VARSAYILAN as ICH_P, ichimoku

KURAL = "hisse-v0"
AL_ESIK, SAT_ESIK = 3, -3
MOM_BAKIS, MOM_ATLA = 252, 21
MOM_UST, MOM_ALT = 0.70, 0.30
ADX_ESIK = 20


def _f(x) -> float:
    return float(x) if x is not None and pd.notna(x) else np.nan


def rsi(c: pd.Series, n: int = 14) -> pd.Series:
    """Wilder RSI (TradingView ta.rsi): rma(kazanç)/rma(kayıp)."""
    d = c.diff()
    kazanc, kayip = rma(d.clip(lower=0), n), rma((-d).clip(lower=0), n)
    return pd.Series(np.where(kayip == 0, 100.0, 100 - 100 / (1 + kazanc / kayip.replace(0, np.nan))),
                     index=c.index).where(kazanc.notna())


def momentum_12_1(c: pd.Series) -> float:
    if len(c) <= MOM_BAKIS:
        return np.nan
    return float(c.iloc[-1 - MOM_ATLA] / c.iloc[-1 - MOM_BAKIS] - 1)


def momentum_dagilimi(panel: pd.DataFrame) -> pd.Series:
    """Panel (S&P 500 + SPY) -> sembol başına 12-1 momentum (SPY hariç)."""
    p = panel[panel["sembol"] != "SPY"]
    return p.groupby("sembol", sort=False)["close"].apply(lambda c: momentum_12_1(c.reset_index(drop=True))).dropna()


def yuzdelik(deger: float, dagilim: pd.Series) -> float:
    """Değerin dağılımdaki yüzdelik konumu (0..1); 1 = en güçlü."""
    if pd.isna(deger) or dagilim.empty:
        return np.nan
    return float((dagilim < deger).mean() + 0.5 * (dagilim == deger).mean())


def gostergeler(df: pd.DataFrame, spy: pd.DataFrame | None = None) -> dict:
    """Tek sembolün barları (date sıralı) -> son seansın gösterge değerleri."""
    df = df.sort_values("date").reset_index(drop=True)
    c = df["close"].astype(float)
    ich = ichimoku(df, ICH_P)
    spy_kap = None if spy is None else spy.set_index("date")["close"]
    ds = destek(df, DESTEK_P, spy_kap)
    son = len(df) - 1
    r = c.pct_change()
    g = {
        "tarih": pd.Timestamp(df["date"].iloc[-1]).date().isoformat(), "bar": len(df),
        "kapanis": _f(c.iloc[-1]),
        "sma50": _f(c.rolling(50, min_periods=50).mean().iloc[-1]),
        "sma200": _f(ds["sma200"].iloc[-1]),
        "tenkan": _f(ich["tenkan"].iloc[-1]), "kijun": _f(ich["kijun"].iloc[-1]),
        "bulut_ust": _f(ich["bulut_ust"].iloc[-1]), "bulut_alt": _f(ich["bulut_alt"].iloc[-1]),
        "adx": _f(ds["adx"].iloc[-1]), "arti_di": _f(ds["arti_di"].iloc[-1]), "eksi_di": _f(ds["eksi_di"].iloc[-1]),
        "atr": _f(ds["atr"].iloc[-1]), "hacim_orani": _f(ds["hacim_orani"].iloc[-1]),
        "rg_63": _f(ds["rg_63"].iloc[-1]),
        "rsi": _f(rsi(c).iloc[-1]),
        "mom": momentum_12_1(c),
        "d20": _f(c.iloc[-1] / c.iloc[-21] - 1) if son >= 20 else np.nan,
        "zirve52": _f(c.iloc[-1] / c.tail(252).max() - 1),
        "vol": _f(r.tail(252).std() * np.sqrt(252)) if len(r) > 60 else np.nan,
    }
    if spy is not None and len(spy) >= 200:
        sc = spy.sort_values("date")["close"]
        g["spy_sma200_ustu"] = bool(sc.iloc[-1] > sc.tail(200).mean())
    else:
        g["spy_sma200_ustu"] = None
    return g


def puanla(g: dict, mom_yuzde: float) -> tuple[str, int, list[tuple[str, int, str]]]:
    """Göstergeler + momentum yüzdeliği -> (etiket, skor, [(bileşen, puan, açıklama)])."""
    k, s50, s200 = g["kapanis"], g["sma50"], g["sma200"]
    b: list[tuple[str, int, str]] = []
    if pd.isna(s200):
        b.append(("Uzun trend", 0, "200 günlük ortalama için geçmiş yetersiz"))
        b.append(("Orta trend", 0, "200 günlük ortalama için geçmiş yetersiz"))
    else:
        b.append(("Uzun trend", 1 if k > s200 else -1,
                  f"fiyat 200g ortalamanın {'üstünde' if k > s200 else 'altında'} ({_yz(k / s200 - 1)})"))
        b.append(("Orta trend", 1 if s50 > s200 else -1,
                  "50g ortalama 200g'nin " + ("üstünde (yükselen eğilim)" if s50 > s200 else "altında (düşen eğilim)")))
    if pd.isna(g["bulut_ust"]):
        b.append(("Ichimoku", 0, "bulut için geçmiş yetersiz"))
    elif k > g["bulut_ust"]:
        b.append(("Ichimoku", 1, "fiyat bulutun üstünde"))
    elif k < g["bulut_alt"]:
        b.append(("Ichimoku", -1, "fiyat bulutun altında"))
    else:
        b.append(("Ichimoku", 0, "fiyat bulutun içinde (kararsız bölge)"))
    if pd.isna(g["adx"]):
        b.append(("Trend gücü", 0, "ADX hesaplanamadı"))
    elif g["adx"] < ADX_ESIK:
        b.append(("Trend gücü", 0, f"ADX {g['adx']:.0f} < {ADX_ESIK}: belirgin trend yok"))
    else:
        yukari = g["arti_di"] > g["eksi_di"]
        b.append(("Trend gücü", 1 if yukari else -1,
                  f"ADX {g['adx']:.0f}, {'alıcılar (+DI)' if yukari else 'satıcılar (−DI)'} baskın"))
    if pd.isna(mom_yuzde):
        b.append(("Momentum", 0, "12-1 momentum için 1 yıllık geçmiş yok"))
    else:
        p = 1 if mom_yuzde >= MOM_UST else -1 if mom_yuzde <= MOM_ALT else 0
        b.append(("Momentum", p, f"12-1 getirisi {_yz(g['mom'])} → S&P 500'de {_dilim(mom_yuzde)}"))
    skor = int(sum(x[1] for x in b))
    if pd.isna(s200):
        etiket = "TUT"
    else:
        etiket = "AL" if skor >= AL_ESIK else "SAT" if skor <= SAT_ESIK else "TUT"
    return etiket, skor, b


# ----------------------------------------------------------------------------- metin
def _yz(x: float, ondalik: int = 1) -> str:
    if pd.isna(x):
        return "—"
    return f"{'+' if x >= 0 else '−'}%{abs(x) * 100:.{ondalik}f}".replace(".", ",")


def _sayi(x: float, ondalik: int = 2) -> str:
    return "—" if pd.isna(x) else f"{x:,.{ondalik}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dilim(y: float) -> str:
    return f"üst %{max(1, round(100 * (1 - y)))}" if y >= 0.5 else f"alt %{max(1, round(100 * y))}"


def _isaret(p: int) -> str:
    return f"{p:+d}".replace("-", "−")


def _anlam(etiket: str, bilesen: list[tuple[str, int, str]]) -> str:
    """Hangi bileşenlerin lehte / aleyhte olduğunu olduğu gibi söyler (abartmadan)."""
    arti = [ad.lower() for ad, p, _ in bilesen if p > 0]
    eksi = [ad.lower() for ad, p, _ in bilesen if p < 0]
    lehte = f"lehte: {', '.join(arti)}" if arti else "lehte gösterge yok"
    aleyhte = f"aleyhte: {', '.join(eksi)}" if eksi else "aleyhte gösterge yok"
    bas = {"AL": "alım koşulları oluşmuş", "SAT": "aşağı yönlü tablo: elindeyse çıkmayı düşün, yeni alım için uygun değil",
           "TUT": "göstergeler karışık: elindeyse tutmaya devam, yeni alım için daha net sinyal beklemek daha iyi"}[etiket]
    return f"{bas} ({lehte}; {aleyhte})"


def rapor(sembol: str, g: dict, mom_yuzde: float, kayit: dict, uye: bool, bayat: bool = False) -> str:
    etiket, skor = kayit["etiket"], int(kayit["skor"])
    _, _, bilesen = puanla(g, mom_yuzde)
    ilk = str(kayit.get("hesaplanma", ""))[11:16]
    k = g["kapanis"]
    out = [f"{sembol} · {'S&P 500 üyesi' if uye else 'S&P 500 dışı (momentum S&P 500 dağılımına göre)'}",
           f"TAVSİYE: {etiket} (skor {_isaret(skor)} / ±5) · kural {KURAL} · veri {g['tarih']} kapanışı"
           + (f" · ilk hesaplama {ilk}" if ilk else "")]
    if bayat:
        out.append("  ⚠ Güncel veri alınamadı; son kaydedilen veriyle hesaplandı.")
    bulut = ("—" if pd.isna(g["bulut_ust"]) else
             f"{_sayi(g['bulut_alt'])}–{_sayi(g['bulut_ust'])} $")
    out += ["Göstergeler:",
            f"  Kapanış {_sayi(k)} $ · SMA50 {_sayi(g['sma50'])} · SMA200 {_sayi(g['sma200'])}",
            f"  Ichimoku: bulut {bulut} · tenkan {_sayi(g['tenkan'])} · kijun {_sayi(g['kijun'])}",
            f"  ADX {_sayi(g['adx'], 0)} (+DI {_sayi(g['arti_di'], 0)} / −DI {_sayi(g['eksi_di'], 0)}) · "
            f"RSI {_sayi(g['rsi'], 0)} · ATR {_sayi(g['atr'])} $ ({_yz(g['atr'] / k).lstrip('+')})",
            f"  52 hafta zirvesine {_yz(g['zirve52'])} · son 20 seans {_yz(g['d20'])} · "
            f"yıllık oynaklık %{_sayi(g['vol'] * 100, 0)} · hacim ortalamanın {_sayi(g['hacim_orani'], 1)} katı",
            f"  SPY'a göre 3 aylık göreceli güç {_yz(g['rg_63'])}",
            "Gerekçe (skor):"]
    for ad, p, acik in bilesen:
        out.append(f"  {ad}: {acik} ({_isaret(p)})")
    uyari = []
    if pd.notna(g["rsi"]) and g["rsi"] >= 75:
        uyari.append(f"RSI {g['rsi']:.0f} → aşırı alım bölgesi; kısa vadeli geri çekilme olasılığı yüksek. "
                     "Alacaksan tek seferde değil, parça parça.")
    if pd.notna(g["rsi"]) and g["rsi"] <= 30:
        uyari.append(f"RSI {g['rsi']:.0f} → aşırı satım; tepki yükselişi gelebilir ama trend dönmeden "
                     "dip avcılığı risklidir.")
    if pd.notna(g["d20"]) and g["d20"] >= 0.25:
        uyari.append(f"Son 20 seansta olağandışı yükseliş ({_yz(g['d20'], 0)}); sıçramaların ardından sert "
                     "geri çekilmeler sık görülür.")
    if pd.notna(g["d20"]) and g["d20"] <= -0.15:
        uyari.append(f"Son 20 seansta sert düşüş ({_yz(g['d20'], 0)}).")
    if pd.notna(g["sma50"]) and k / g["sma50"] - 1 >= 0.15:
        uyari.append(f"Fiyat 50g ortalamanın {_yz(k / g['sma50'] - 1, 0)} üstünde; ortalamaya dönüş riski.")
    if g.get("spy_sma200_ustu") is False:
        uyari.append("Piyasa geneli: SPY 200g ortalamanın altında (düşüş eğilimi) → AL sinyalleri daha sık "
                     "başarısız olur; alımlarda tutarı küçük tut.")
    if uyari:
        out.append("Uyarılar:")
        out += [f"  • {u}" for u in uyari]
    if etiket != "SAT" and pd.notna(g["atr"]):
        stop = k - 2 * g["atr"]
        out.append(f"Zarar-kes önerisi: {_sayi(stop)} $ (kapanış − 2×ATR, {_yz(stop / k - 1)}).")
        if pd.notna(g["kijun"]):
            out.append(f"  Kijun {_sayi(g['kijun'])} $: " +
                       ("günlük kapanış bunun altına inerse trend zayıflıyor demektir." if k >= g["kijun"] else
                        "fiyat zaten bunun altında → kısa vadeli trend zayıf; yeniden üstüne çıkması beklenmeli."))
    out.append(f"Anlamı: {_anlam(etiket, bilesen)}.")
    out.append(f"Kural {KURAL} henüz test edilmedi; isabeti karnede canlı ölçülüyor.")
    return "\n".join(out)
