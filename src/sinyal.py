"""
sinyal.py — Faz 2, Adım 4: Saf Ichimoku taban çizgisi sinyalleri (ADR-019)

Kullanıcı onayı (2026-11-29): giriş = C (sanyaku), çıkış = A (Kijun), ölçüm = A (iki katman).

GİRİŞ — "sanyaku kōten": TETİK TK kesişmesidir, diğer ikisi o gün sağlanması gereken koşuldur.
    tetik : tk_kesisme(t) = tenkan(t) > kijun(t) VE tenkan(t-1) <= kijun(t-1)
    koşul : kapanış(t) > bulut_ust(t)               (fiyat bulutun üstünde)
    koşul : kapanış(t) > chikou_ref_kapanis(t)      (chikou, 25 bar önceki fiyatın üstünde)
    giris(t) = tetik VE iki koşul
    -> TK kesişmesi bulutun altında olur, fiyat SONRA buluta çıkarsa sinyal YOK (katı tanım).
       Gevşek varyant ("üç koşulun ilk birlikte sağlandığı gün") sayım için raporlanır ama
       kullanılmaz; kullanılırsa bir deneme turu sayılır (ADR-017).
    t-1 günü göstergeler hesaplanamıyorsa (NaN, ısınma) kesişme SAYILMAZ.

ÇIKIŞ:
    kijun_cikis(t) = kapanış < kijun      -> ertesi açılışta sat (iz süren stop)
    stop_mesafesi(t) = stop_atr_carpani x ATR(t)
        -> başlangıç stop'u = giriş fiyatı - stop_mesafesi (giriş = t+1 açılışı, ADR-003)
        -> %1 risk kuralında pozisyon büyüklüğü bu mesafeyle hesaplanır.

Bu modül işlem SİMÜLE ETMEZ (dolum, stop tetiklenmesi, maliyet): o Faz 3'ün işi.
Burada yalnızca her (kimlik, gün) için kuralların doğru/yanlış değeri üretilir.
"""
from __future__ import annotations

import pandas as pd

VARSAYILAN = {"giris": "sanyaku", "cikis": "kijun", "stop_atr_carpani": 2.0}
GEREKLI = ["kimlik", "date", "close", "tenkan", "kijun", "bulut_ust", "chikou_ref_kapanis", "atr"]


def parametreler() -> dict:
    import tomllib
    from pathlib import Path
    yol = Path(__file__).resolve().parent.parent / "config" / "proje_ayarlari.toml"
    with open(yol, "rb") as f:
        return {**VARSAYILAN, **tomllib.load(f).get("sinyal", {})}


def sinyaller(panel: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    Ichimoku + destek sütunları eklenmiş panel -> sinyal sütunları eklenmiş kopya.
    Panel (kimlik, date) sıralı olmalı; kimlikler arası geçişte önceki gün bilgisi taşınmaz.
    """
    eksik = [k for k in GEREKLI if k not in panel]
    if eksik:
        raise ValueError(f"sinyaller(): eksik sütun {eksik} (önce ichimoku_panel + destek_panel)")
    if p["giris"] != "sanyaku" or p["cikis"] != "kijun":
        raise ValueError("Şimdilik yalnızca ADR-019 tabanı (sanyaku / kijun) tanımlı")

    s = panel.sort_values(["kimlik", "date"]).reset_index(drop=True).copy()
    girdi = ["close", "tenkan", "kijun", "bulut_ust", "chikou_ref_kapanis"]
    s["sinyal_gecerli"] = s[girdi].notna().all(axis=1)

    s["tk_ustu"] = s["tenkan"] > s["kijun"]
    s["bulut_ustu"] = s["close"] > s["bulut_ust"]
    s["chikou_ustu"] = s["close"] > s["chikou_ref_kapanis"]
    s["sanyaku"] = s["tk_ustu"] & s["bulut_ustu"] & s["chikou_ustu"] & s["sinyal_gecerli"]

    g = s.groupby("kimlik", sort=False)
    onceki_gecerli = g["sinyal_gecerli"].shift(1) == True          # noqa: E712
    onceki_tk = g["tk_ustu"].shift(1) == True                       # noqa: E712
    onceki_sanyaku = g["sanyaku"].shift(1) == True                  # noqa: E712
    s["tk_kesisme"] = s["tk_ustu"] & ~onceki_tk & onceki_gecerli & s["sinyal_gecerli"]
    s["giris"] = s["tk_kesisme"] & s["bulut_ustu"] & s["chikou_ustu"]
    # Yalnızca raporlama için (kullanılmaz): üç koşulun ilk birlikte sağlandığı gün
    s["sanyaku_gecis"] = s["sanyaku"] & ~onceki_sanyaku & onceki_gecerli

    s["kijun_cikis"] = (s["close"] < s["kijun"]) & s["kijun"].notna()
    s["stop_mesafesi"] = p["stop_atr_carpani"] * s["atr"]
    return s


def hazirla(fiyat: pd.DataFrame, spy: pd.DataFrame | None = None) -> pd.DataFrame:
    """Fiyat paneli -> Ichimoku + destek + sinyal (tek çağrıda, ayarlar toml'dan)."""
    import ichimoku
    import destek
    ich = ichimoku.ichimoku_panel(fiyat, ichimoku.parametreler())
    des = destek.destek_panel(fiyat, spy, destek.parametreler())
    anahtar = ["kimlik", "date"]
    ek = [c for c in des.columns if c not in ich.columns]
    return sinyaller(ich.merge(des[anahtar + ek], on=anahtar, how="left"), parametreler())


if __name__ == "__main__":
    # Betimsel sayım: kaç sinyal var? (PERFORMANS DEĞİL — getiri/kazanç hesaplanmaz)
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from veri_kalite import fiyat_verisi_yukle
    from evren_olustur import gunluk_evren

    f = fiyat_verisi_yukle()
    s = hazirla(f[f["kimlik"] != "SPY@guncel"], f[f["kimlik"] == "SPY@guncel"])
    ev = gunluk_evren().assign(evrende=True)
    s = s.merge(ev, on=["date", "kimlik"], how="left")
    s["evrende"] = s["evrende"].fillna(False).astype(bool)

    gir = s[s["giris"] & s["evrende"]]
    yil = gir["date"].dt.year.value_counts().sort_index()
    print(f"EVREN İÇİ GİRİŞ SİNYALLERİ (sanyaku, TK tetikli): {len(gir):,}  |  "
          f"{gir['kimlik'].nunique()} farklı hisse  |  "
          f"{gir['date'].min().date()} -> {gir['date'].max().date()}")
    print(f"  Karşılaştırma (yalnız sayım, kullanılmıyor): tüm TK kesişmeleri "
          f"{int((s['tk_kesisme'] & s['evrende']).sum()):,} | gevşek sanyaku geçişi "
          f"{int((s['sanyaku_gecis'] & s['evrende']).sum()):,}")
    print(f"  Hisse başına yılda ortalama: "
          f"{len(gir) / gir['kimlik'].nunique() / (len(yil) or 1):.2f}")
    print("  Yıllara göre:", ", ".join(f"{y}: {n}" for y, n in yil.items()))
    gun = gir.groupby("date").size().reindex(s.loc[s["evrende"], "date"].unique(), fill_value=0)
    print(f"  Günde ortalama {gun.mean():.2f} sinyal | sinyalsiz gün oranı %{100 * (gun == 0).mean():.0f} "
          f"| en yoğun gün {gun.idxmax().date()} ({gun.max()} sinyal)")
    print(f"  Stop mesafesi (2xATR) / kapanış: medyan %{100 * (gir['stop_mesafesi'] / gir['close']).median():.1f}")
