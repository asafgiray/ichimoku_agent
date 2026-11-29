"""
teshis.py — Faz 3: Bir deneme turunun işlemlerini parçalara ayırıp NEDEN kazandığını/kaybettiğini gösterir.

Yalnızca ÖRNEKLEM İÇİ dosyalarla kullanılır (kasa kapalıyken OOS dosyası zaten yoktur).
Kullanım:
    python src/teshis.py                 -> data/backtest/islemler_tur1_IS.parquet
    python src/teshis.py --etiket tur2   -> data/backtest/islemler_tur2_IS.parquet
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def teshis(t: pd.DataFrame) -> None:
    k = t[t["durum"] == "kapandi"].copy()
    k["brut_R"] = k["brut_getiri"] / k["stop_yuzde"]
    k["maliyet_R"] = k["brut_R"] - k["R"]
    pd.set_option("display.width", 160)

    def tablo(grup, baslik):
        g = k.groupby(grup, observed=True).agg(
            islem=("R", "size"), brut_R=("brut_R", "mean"), net_R=("R", "mean"),
            kazanma=("R", lambda x: (x > 0).mean()), medyan_gun=("tutma_gun", "median"))
        print(f"\n{baslik}\n{g.round(3).to_string()}")

    print(f"İşlem {len(k):,} | brüt kazanma %{100 * (k['brut_getiri'] > 0).mean():.1f} | "
          f"net kazanma %{100 * (k['R'] > 0).mean():.1f} | maliyet medyanı {k['maliyet_R'].median():.3f} R")
    tablo("cikis_nedeni", "ÇIKIŞ NEDENİNE GÖRE")
    k["tutma"] = pd.cut(k["tutma_gun"], [0, 3, 7, 14, 30, 60, 10_000],
                        labels=["1-3", "4-7", "8-14", "15-30", "31-60", "60+"])
    tablo("tutma", "TUTMA SÜRESİNE GÖRE (gün)")
    k["stop_dilim"] = pd.qcut(k["stop_yuzde"], 4, labels=["dar", "orta-dar", "orta-geniş", "geniş"])
    tablo("stop_dilim", "STOP GENİŞLİĞİNE GÖRE (çeyrekler)")
    k["yil"] = pd.to_datetime(k["sinyal_tarihi"]).dt.year
    tablo("yil", "YILA GÖRE")
    sirali = k["brut_R"].sort_values(ascending=False)
    ust = max(1, int(len(k) * 0.05))
    pay = (f"brüt R'nin %{100 * sirali.head(ust).sum() / sirali.sum():.0f}'ini getiriyor" if sirali.sum() > 0
           else f"toplam {sirali.head(ust).sum():+.0f} R (toplam brüt R negatif: {sirali.sum():+.0f} R)")
    print(f"\nKUYRUK: en iyi %5 ({ust} işlem) {pay}"
          f" | R>3: {(k['R'] > 3).sum()} | en iyi {k['R'].max():.1f} R | en kötü {k['R'].min():.1f} R")
    atl = t[t["durum"] == "kucuk_pozisyon"]
    if len(atl):
        print(f"Atlanan (stop çok geniş): {len(atl)} sinyal, stop medyanı %{100 * atl['stop_yuzde'].median():.1f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--etiket", default="tur1")
    a = ap.parse_args()
    yol = Path(__file__).resolve().parent.parent / "data" / "backtest" / f"islemler_{a.etiket}_IS.parquet"
    teshis(pd.read_parquet(yol))
