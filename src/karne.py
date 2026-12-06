"""
karne.py — Faz 6, Adım 6.4: tavsiyelerin CANLI karnesi (kayıt -> sonraki gerçekleşen getiri)

Soru: "Bot AL dediğinde sonra gerçekten iyi gitti mi?"  Kayıtlar tavsiye_kaydi'ndan (silinmez, sonradan
değiştirilmez); ölçüm yalnız kayıttan SONRA gerçekleşen fiyatla yapılır -> look-ahead yok.

HİSSE (kıyas: SPY)
  Kayıt (sembol, veri günü d, etiket). Ufuk h seans: getiri = kapanış(d+h)/kapanış(d) − 1,
  fazla = getiri − SPY'ın aynı dönemdeki getirisi.  İsabet: AL'da fazla > 0, SAT'ta fazla < 0.
  Örtüşme: her gün bütün S&P 500 kaydedildiği için ardışık günlerin h-günlük getirileri örtüşür
  (bağımsız değildir). Bu yüzden her ufukta veri günleri h seans arayla seçilir (d0, d0+h, d0+2h ...).
  Aynı gün içindeki hisseler yine birbiriyle ilişkilidir (piyasa); SPY'a göre ölçmek bunu azaltır ama
  yok etmez -> güven aralığı iyimser kalır; raporda belirtilir.

FON (kıyas: para piyasası fonlarının medyanı)
  Kayıt günü d'den >= 30 gün sonraki ilk TEFAS anlık tablosundaki 1 aylık getiri (g1a) yaklaşık olarak
  (d, d+30] dönemini ölçer. fazla = g1a(fon) − medyan g1a(para piyasası).  Fon tavsiyeleri de günlük
  kaydedildiği için 30 gün arayla seçilir.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

UFUKLAR = ((5, "1 hafta"), (20, "1 ay"))
MIN_ANLAMLI = 30


def _ozet(df: pd.DataFrame) -> pd.DataFrame:
    """df: etiket, fazla -> etiket başına n, ortalama, standart hata, isabet."""
    satir = []
    for etiket in ("AL", "TUT", "SAT"):
        x = df.loc[df["etiket"] == etiket, "fazla"].dropna()
        if x.empty:
            continue
        isabet = (x > 0).mean() if etiket == "AL" else (x < 0).mean() if etiket == "SAT" else np.nan
        se = x.std(ddof=1) / np.sqrt(len(x)) if len(x) > 1 else np.nan
        satir.append({"etiket": etiket, "n": len(x), "ort": x.mean(), "se": se, "isabet": isabet})
    return pd.DataFrame(satir)


def hisse_karne(kayit: pd.DataFrame, panel: pd.DataFrame, h: int) -> tuple[pd.DataFrame, int]:
    """kayit: sembol, veri_gunu (str), etiket.  panel: sembol, date, close (SPY dahil).
    Dönüş: (etiket özeti, ölçülebilen gün sayısı)."""
    if kayit.empty:
        return _ozet(pd.DataFrame(columns=["etiket", "fazla"])), 0
    p = panel[["sembol", "date", "close"]].copy()
    p["date"] = pd.to_datetime(p["date"])
    genis = p.pivot_table(index="date", columns="sembol", values="close").sort_index()
    if "SPY" not in genis:
        return _ozet(pd.DataFrame(columns=["etiket", "fazla"])), 0
    seanslar = genis.index
    ileri = genis.shift(-h) / genis - 1                        # d'deki satır: d -> d+h getirisi (d+h yoksa NaN)
    ileri = ileri.sub(ileri["SPY"], axis=0)
    k = kayit.copy()
    k["date"] = pd.to_datetime(k["veri_gunu"])
    k = k[k["date"].isin(seanslar)]
    olculebilir = sorted(d for d in k["date"].unique() if seanslar.get_loc(d) + h < len(seanslar))
    if not olculebilir:
        return _ozet(pd.DataFrame(columns=["etiket", "fazla"])), 0
    # örtüşmesin: ilk ölçülebilir günden başlayarak h seans arayla
    secili, son = [], None
    for d in olculebilir:
        i = seanslar.get_loc(d)
        if son is None or i - son >= h:
            secili.append(d)
            son = i
    k = k[k["date"].isin(secili)]
    k = k[k["sembol"].isin(ileri.columns)]
    k["fazla"] = [ileri.at[d, s] for d, s in zip(k["date"], k["sembol"])]
    return _ozet(k), len(secili)


def fon_karne(kayit: pd.DataFrame, anliklar: dict[str, pd.DataFrame], ppf_maskesi, gun: int = 30
              ) -> tuple[pd.DataFrame, int]:
    """kayit: sembol (fon kodu), veri_gunu, etiket.  anliklar: {'YYYY-AA-GG': TEFAS tablosu (kod, g1a, ...)}.
    ppf_maskesi(df) -> para piyasası fonlarını seçen boolean seri."""
    if kayit.empty or not anliklar:
        return _ozet(pd.DataFrame(columns=["etiket", "fazla"])), 0
    tarihler = sorted(pd.Timestamp(t) for t in anliklar)
    gunler = sorted(pd.to_datetime(kayit["veri_gunu"]).unique())
    secili, son = [], None
    for d in gunler:
        if son is None or (d - son).days >= gun:
            secili.append(d)
            son = d
    parcalar, olcum = [], 0
    for d in secili:
        sonra = [t for t in tarihler if (t - d).days >= gun]
        if not sonra:
            continue
        t = sonra[0]
        if (t - d).days > gun + 10:                            # çok geç anlık: 1 aylık getiri artık d'yi ölçmez
            continue
        a = anliklar[t.date().isoformat()]
        ppf = a.loc[ppf_maskesi(a), "g1a"].median()
        g1a = a.set_index("kod")["g1a"]
        k = kayit[pd.to_datetime(kayit["veri_gunu"]) == d]
        k = k[k["sembol"].isin(g1a.index)].copy()
        k["fazla"] = (g1a.reindex(k["sembol"]).to_numpy() - ppf) / 100
        parcalar.append(k)
        olcum += 1
    if not parcalar:
        return _ozet(pd.DataFrame(columns=["etiket", "fazla"])), 0
    return _ozet(pd.concat(parcalar)), olcum
