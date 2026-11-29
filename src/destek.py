"""
destek.py — Faz 2, Adım 3: Destek göstergeleri (ADR-017)

Her gösterge Ichimoku ile aynı kurala uyar: t satırındaki değer yalnızca t kapanışına kadar
bilinen veriyle hesaplanır (yalnızca pozitif kaydırma; rolling pencere bugünü dahil eder).

Göstergeler ve GÖREVLERİ (ADR-017: filtreler tek tek, ders kitabı parametreleriyle):
    atr            ATR(14), Wilder/RMA           -> stop mesafesi + pozisyon büyüklüğü (zorunlu, filtre değil)
    arti_di, eksi_di, adx  DMI/ADX(14,14)        -> trend gücü filtresi adayı
    hacim_orani    hacim / önceki 20 günün ort.  -> kırılım teyidi adayı (BUGÜN ortalamaya dahil DEĞİL)
    sma200         200 günlük basit ortalama     -> hisse trend bağlamı
    rg_63          63 günlük göreceli güç vs SPY -> zayıf hisseleri eleme adayı
    spy_*          piyasa rejimi (SPY > SMA200, SPY > bulut, SPY tenkan > kijun)

TradingView uyumu (Pine yerleşik tanımları):
    ta.rma  : ilk değer = ilk n değerin basit ortalaması, sonra (önceki*(n-1) + x) / n
    ta.atr  : rma(ta.tr(true), n)  -> ilk barın TR'si high-low
    DMI/ADX : trur = rma(ta.tr, n) -> ilk barın TR'si YOK (na); ADX = 100*rma(|+DI - -DI| / toplam, n)

Not: RMA'nın hafızası uzundur; ilk değerler tohum (seed) seçimine bağlıdır. 14'lük RMA'da
etki her barda 13/14 oranında söner (100 bar sonra ~%0,06). Isınma bitiminde ADX'in
TradingView'den ~0,5 puana kadar sapabilmesi bu yüzdendir; zamanla sıfıra iner.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

VARSAYILAN = {"atr": 14, "dmi": 14, "adx_yumusatma": 14, "hacim_ort": 20,
              "sma_uzun": 200, "rg_pencere": 63}
SUTUNLAR = ["atr", "arti_di", "eksi_di", "adx", "hacim_orani", "sma200", "rg_63"]


def parametreler() -> dict:
    """config/proje_ayarlari.toml [destek] bölümü; yoksa ders kitabı değerleri."""
    import tomllib
    from pathlib import Path
    yol = Path(__file__).resolve().parent.parent / "config" / "proje_ayarlari.toml"
    with open(yol, "rb") as f:
        return {**VARSAYILAN, **tomllib.load(f).get("destek", {})}


# ----------------------------------------------------------------------------- temel yapı taşları
def rma(x: pd.Series, n: int) -> pd.Series:
    """
    Wilder ortalaması (TradingView ta.rma). Baştaki NaN'lar atlanır; ilk n GEÇERLİ değerin
    basit ortalaması tohumdur, sonrası özyinelemeli. Ortada NaN varsa sonuç NaN olmaz
    (önceki değer taşınır) — veri setimizde ortada NaN yok.
    """
    x = pd.Series(x, dtype=float)
    gecerli = x.notna()
    if gecerli.sum() < n:
        return pd.Series(np.nan, index=x.index)
    ilk = np.flatnonzero(gecerli.to_numpy())[0]
    tohum_yeri = ilk + n - 1
    y = x.copy()
    y.iloc[:tohum_yeri] = np.nan
    y.iloc[tohum_yeri] = x.iloc[ilk:tohum_yeri + 1].mean()
    return y.ewm(alpha=1 / n, adjust=False, ignore_na=True).mean().where(
        np.arange(len(x)) >= tohum_yeri)


def gercek_aralik(h: pd.Series, l: pd.Series, c: pd.Series, ilk_bar_hl: bool) -> pd.Series:
    """True Range. ilk_bar_hl=True: ilk bar high-low (ta.tr(true)); False: ilk bar NaN (ta.tr)."""
    onceki = c.shift(1)
    tr = pd.concat([h - l, (h - onceki).abs(), (l - onceki).abs()], axis=1).max(axis=1, skipna=False)
    if ilk_bar_hl:
        tr = tr.fillna(h - l)
    return tr


# ----------------------------------------------------------------------------- tek hisse
def destek(df: pd.DataFrame, p: dict = VARSAYILAN, spy_kapanis: pd.Series | None = None) -> pd.DataFrame:
    """
    TEK kimliğin tarihe göre sıralı barları (date, high, low, close, volume) -> destek sütunları.
    spy_kapanis: tarih indeksli SPY kapanışı (göreceli güç için); yoksa rg_63 NaN.
    """
    if "date" in df and not df["date"].is_monotonic_increasing:
        raise ValueError("destek(): barlar tarihe göre sıralı olmalı")
    h, l, c, v = df["high"], df["low"], df["close"], df["volume"]
    o = pd.DataFrame(index=df.index)

    o["atr"] = rma(gercek_aralik(h, l, c, ilk_bar_hl=True), p["atr"])

    # DMI / ADX — TradingView yerleşik "DMI" betiğinin birebir karşılığı
    yukari = h.diff()
    asagi = -l.diff()
    arti_dm = pd.Series(np.where((yukari > asagi) & (yukari > 0), yukari, 0.0), index=df.index).where(yukari.notna())
    eksi_dm = pd.Series(np.where((asagi > yukari) & (asagi > 0), asagi, 0.0), index=df.index).where(asagi.notna())
    trur = rma(gercek_aralik(h, l, c, ilk_bar_hl=False), p["dmi"])
    o["arti_di"] = (100 * rma(arti_dm, p["dmi"]) / trur).ffill()     # Pine fixnan
    o["eksi_di"] = (100 * rma(eksi_dm, p["dmi"]) / trur).ffill()
    toplam = o["arti_di"] + o["eksi_di"]
    o["adx"] = 100 * rma((o["arti_di"] - o["eksi_di"]).abs() / toplam.replace(0, 1), p["adx_yumusatma"])

    # Hacim oranı: bugünkü hacim / ÖNCEKİ n günün ortalaması (bugün ortalamayı şişirmesin)
    n = p["hacim_ort"]
    o["hacim_orani"] = v / v.shift(1).rolling(n, min_periods=n).mean()

    o["sma200"] = c.rolling(p["sma_uzun"], min_periods=p["sma_uzun"]).mean()

    # Göreceli güç: hissenin k günlük getirisi / SPY'nin k günlük getirisi - 1
    k = p["rg_pencere"]
    if spy_kapanis is not None and "date" in df:
        spy = df["date"].map(spy_kapanis)
        o["rg_63"] = (c / c.shift(k)) / (spy / spy.shift(k)) - 1
    else:
        o["rg_63"] = np.nan
    return o


# ----------------------------------------------------------------------------- piyasa rejimi
def piyasa_rejimi(spy: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    SPY barlarından tarih indeksli rejim tablosu. Değerler t kapanışında bilinir.
    NaN (ısınma) bilinçli olarak False'a çevrilmez: 'bilinmiyor' ile 'ayı piyasası' farklıdır.
    """
    from ichimoku import ichimoku, parametreler
    spy = spy.sort_values("date").reset_index(drop=True)
    ich = ichimoku(spy, parametreler())
    sma = spy["close"].rolling(p["sma_uzun"], min_periods=p["sma_uzun"]).mean()
    r = pd.DataFrame({"date": spy["date"], "spy_kapanis": spy["close"]})
    r["spy_sma200_ustu"] = (spy["close"] > sma).where(sma.notna())
    r["spy_bulut_ustu"] = (spy["close"] > ich["bulut_ust"]).where(ich["bulut_ust"].notna())
    r["spy_tk_pozitif"] = (ich["tenkan"] > ich["kijun"]).where(ich["kijun"].notna())
    return r.set_index("date")


# ----------------------------------------------------------------------------- panel
def destek_panel(fiyat: pd.DataFrame, spy: pd.DataFrame | None = None,
                 p: dict = VARSAYILAN) -> pd.DataFrame:
    """Çok kimlikli tablo -> destek sütunları + (spy verilirse) rejim sütunları eklenmiş tablo."""
    f = fiyat.sort_values(["kimlik", "date"]).reset_index(drop=True)
    spy_kap = None if spy is None else spy.set_index("date")["close"]
    parcalar = [destek(g, p, spy_kap) for _, g in f.groupby("kimlik", sort=False)]
    out = pd.concat([f, pd.concat(parcalar)], axis=1)
    if spy is not None:
        out = out.merge(piyasa_rejimi(spy, p).drop(columns="spy_kapanis"),
                        left_on="date", right_index=True, how="left")
    return out


if __name__ == "__main__":
    import argparse
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    kok = Path(__file__).resolve().parent.parent

    ap = argparse.ArgumentParser(description="Destek göstergeleri ve TradingView karşılaştırması")
    ap.add_argument("kimlik", nargs="?", default="AAPL@guncel")
    ap.add_argument("--tarih", default=None, help="Gösterilecek gün (YYYY-AA-GG); yoksa son 5 gün")
    a = ap.parse_args()

    # TradingView karşılaştırması için HAM fiyat (ADJ kapalı varsayılanı)
    ham = pd.read_parquet(kok / "data" / "fiyat" / "gunluk_raw.parquet",
                          columns=["kimlik", "date", "high", "low", "close", "volume"])
    ham["kimlik"] = ham["kimlik"].astype(str)
    hisse = ham[ham["kimlik"] == a.kimlik]
    spy = ham[ham["kimlik"] == "SPY@guncel"]
    if hisse.empty:
        sys.exit(f"{a.kimlik} bulunamadı (kimlik biçimi: AAPL@guncel)")
    s = destek_panel(hisse, spy, parametreler())
    s = s[s["date"] == pd.Timestamp(a.tarih)] if a.tarih else s.tail(5)
    pd.set_option("display.width", 200)
    print(f"{a.kimlik} — HAM fiyatla (TradingView: ATR 14 RMA; ADX/DMI 14,14):\n")
    sec = s[["date", "close", "atr", "arti_di", "eksi_di", "adx", "hacim_orani", "sma200", "rg_63",
             "spy_sma200_ustu", "spy_bulut_ustu"]]
    sayisal = sec.select_dtypes("number").columns
    print(sec.round({c: 2 for c in sayisal}).to_string(index=False))
