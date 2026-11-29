"""
karsilastir.py — Faz 3: Deneme turlarını ÖRNEKLEM İÇİ sonuçlarla yan yana koyar.

Kullanım:
    python src/karsilastir.py tur1 tur2          -> tur2'yi tur1'e göre değerlendirir
Kabul kuralı (Faz 3 Adım 2'de önceden yazıldı):
    1) beklenti (R) artmalı, 2) %90 GA alt sınırı yukarı kaymalı,
    3) 7 yılın en az 5'inde yıllık beklenti iyileşmeli (tek yılın düzelmesi yetmez).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest import blok_bootstrap, ozet   # noqa: E402

KOK = Path(__file__).resolve().parent.parent
MIN_YIL_IYILESME = 5


def yukle(etiket: str) -> pd.DataFrame:
    yol = KOK / "data" / "backtest" / f"islemler_{etiket}_IS.parquet"
    if not yol.exists():
        sys.exit(f"{yol.relative_to(KOK)} yok. Önce: python src/backtest.py --tur {etiket}")
    return pd.read_parquet(yol)


def yillik(t: pd.DataFrame) -> pd.Series:
    k = t[t["durum"] == "kapandi"]
    return k.groupby(pd.to_datetime(k["sinyal_tarihi"]).dt.year)["R"].mean()


def main(etiketler: list[str]) -> None:
    satirlar, yillar = {}, {}
    for e in etiketler:
        t = yukle(e)
        o = ozet(t)
        alt, ust = blok_bootstrap(t)
        satirlar[e] = {"işlem": o["islem"], "kazanma %": 100 * o["kazanma_orani"],
                       "PF": o["profit_factor"], "beklenti R": o["beklenti_R"],
                       "GA alt": alt, "GA üst": ust, "brüt R": o["brut_beklenti_R"],
                       "ort kazanç R": o["ort_kazanc_R"], "ort kayıp R": o["ort_kayip_R"],
                       "medyan gün": o["medyan_tutma_gun"]}
        yillar[e] = yillik(t)
    pd.set_option("display.width", 160)
    print("ÖRNEKLEM İÇİ KARŞILAŞTIRMA (kasa kapalı)\n")
    print(pd.DataFrame(satirlar).round(3).to_string())
    y = pd.DataFrame(yillar)
    print("\nYILLIK BEKLENTİ (R)\n" + y.round(3).to_string())

    ref = etiketler[0]
    for e in etiketler[1:]:
        r, s = satirlar[ref], satirlar[e]
        iyi_yil = int((y[e] > y[ref]).sum())
        k1 = s["beklenti R"] > r["beklenti R"]
        k2 = s["GA alt"] > r["GA alt"]
        k3 = iyi_yil >= MIN_YIL_IYILESME
        print(f"\n{e} vs {ref}: beklenti {r['beklenti R']:+.3f} -> {s['beklenti R']:+.3f} [{'✓' if k1 else '✗'}] | "
              f"GA alt {r['GA alt']:+.3f} -> {s['GA alt']:+.3f} [{'✓' if k2 else '✗'}] | "
              f"iyileşen yıl {iyi_yil}/{len(y)} [{'✓' if k3 else '✗'}]")
        print(f"  KABUL KURALI: {'GEÇTİ -> değişiklik kalır' if (k1 and k2 and k3) else 'GEÇMEDİ -> değişiklik geri alınır'}")
        print(f"  Başarı kriterleri (ADR-023): PF {s['PF']:.2f} (>=1,5 {'✓' if s['PF'] >= 1.5 else '✗'}) | "
              f"net beklenti {'>0 ✓' if s['beklenti R'] > 0 else '<=0 ✗'} | "
              f"işlem {int(s['işlem'])} (IS) | WR %{s['kazanma %']:.1f} (izlenir)")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("Kullanım: python src/karsilastir.py tur1 tur2 [tur3 ...]")
    main(sys.argv[1:])
