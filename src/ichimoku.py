"""
ichimoku.py — Faz 2, Adım 1: look-ahead içermeyen Ichimoku Kinko Hyo

Altın kural: Bir satırdaki (tarih t) HER değer, t gününün kapanışında bilinen
bilgiyle hesaplanır. Grafikteki "ileri/geri kaydırmalar" çizim içindir; tabloda
geleceği bugüne taşıyan negatif kaydırma (shift(-26)) ASLA kullanılmaz.

Standart tanımlar (n = bar sayısı; 9/26/52; kaydırma k = 25, ADR-018 — aşağıda "26" yazan
yerlerde k okunmalı; TradingView "26" der ama 25 bar kaydırır):
    orta(n)        = (son n barın en yüksek high'ı + en düşük low'u) / 2
    tenkan         = orta(9)
    kijun          = orta(26)
    senkou_a_ileri = (tenkan + kijun) / 2      -> BUGÜN hesaplanır, grafikte 26 bar İLERİYE çizilir
    senkou_b_ileri = orta(52)                  -> aynı şekilde 26 bar ileriye
    bulut_a/b      = senkou_*_ileri.shift(26)  -> BUGÜNÜN hizasında görünen bulut (26 bar önce hesaplanmış)
    chikou         = bugünün kapanışı; grafikte 26 bar GERİYE çizilir.
                     Karşılaştırma bugün yapılır: kapanış(t) vs kapanış(t-26) ve
                     kapanış(t) vs t-26 hizasındaki bulut (= senkou_*_ileri.shift(52)).

Sütunlar (hepsi t anında bilinir):
    tenkan, kijun
    senkou_a_ileri, senkou_b_ileri        : 'gelecek bulut' (t+26'da çizilecek)
    bulut_a, bulut_b, bulut_ust, bulut_alt: fiyatın bugün karşısındaki bulut
    chikou_ref_kapanis                    : kapanış(t-26) — chikou'nun karşılaştırıldığı fiyat
    chikou_bulut_ust, chikou_bulut_alt    : chikou'nun çizildiği yerdeki (t-26) bulut

Isınma (ilk geçerli bar, 0'dan sayarak; k=25): tenkan 8, kijun 25, bulut_b 76,
chikou bulutu 101 (k=26 ile 77 ve 103). Önceki barlar NaN'dır; sinyal kuralları NaN'ı "sinyal yok" sayar.
"""
from __future__ import annotations

import pandas as pd

# kaydirma=25: TradingView sözleşmesi ("26. gün" bugünü 1 sayar -> 25 bar). ADR-018.
VARSAYILAN = {"tenkan": 9, "kijun": 26, "senkou_b": 52, "kaydirma": 25}
SUTUNLAR = ["tenkan", "kijun", "senkou_a_ileri", "senkou_b_ileri", "bulut_a", "bulut_b",
            "bulut_ust", "bulut_alt", "chikou_ref_kapanis", "chikou_bulut_ust", "chikou_bulut_alt"]


def parametreler() -> dict:
    """config/proje_ayarlari.toml [ichimoku] bölümü; yoksa standart 9/26/52/26."""
    import tomllib
    from pathlib import Path
    yol = Path(__file__).resolve().parent.parent / "config" / "proje_ayarlari.toml"
    with open(yol, "rb") as f:
        return {**VARSAYILAN, **tomllib.load(f).get("ichimoku", {})}


def isinma_barlari(p: dict = VARSAYILAN) -> dict:
    """Her sütunun ilk geçerli bar indeksi (0 tabanlı). Testler ve evren ısınması için."""
    b = p["senkou_b"] - 1 + p["kaydirma"]
    return {"tenkan": p["tenkan"] - 1, "kijun": p["kijun"] - 1,
            "senkou_b_ileri": p["senkou_b"] - 1, "bulut_b": b,
            "chikou_ref_kapanis": p["kaydirma"], "chikou_bulut": b + p["kaydirma"]}


def ichimoku(df: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    TEK bir kimliğin tarihe göre sıralı barları (high, low, close) -> Ichimoku sütunları.
    Pencereler bar (seans) sayısıyla tanımlıdır; veri setimizde eksik seans yok (Faz 1).
    """
    if "date" in df and not df["date"].is_monotonic_increasing:
        raise ValueError("ichimoku(): barlar tarihe göre sıralı olmalı")
    h, l, c, k = df["high"], df["low"], df["close"], p["kaydirma"]

    def orta(n: int) -> pd.Series:
        # min_periods=n: pencere dolmadan değer üretme (eksik pencereyle sahte seviye olmasın)
        return (h.rolling(n, min_periods=n).max() + l.rolling(n, min_periods=n).min()) / 2

    o = pd.DataFrame(index=df.index)
    o["tenkan"] = orta(p["tenkan"])
    o["kijun"] = orta(p["kijun"])
    o["senkou_a_ileri"] = (o["tenkan"] + o["kijun"]) / 2
    o["senkou_b_ileri"] = orta(p["senkou_b"])
    o["bulut_a"] = o["senkou_a_ileri"].shift(k)         # pozitif kaydırma = geçmişten bugüne
    o["bulut_b"] = o["senkou_b_ileri"].shift(k)
    o["bulut_ust"] = o[["bulut_a", "bulut_b"]].max(axis=1, skipna=False)
    o["bulut_alt"] = o[["bulut_a", "bulut_b"]].min(axis=1, skipna=False)
    o["chikou_ref_kapanis"] = c.shift(k)
    o["chikou_bulut_ust"] = o["bulut_ust"].shift(k)
    o["chikou_bulut_alt"] = o["bulut_alt"].shift(k)
    return o


def ichimoku_panel(fiyat: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    Çok kimlikli tablo (kimlik, date, high, low, close, ...) -> aynı satırlara Ichimoku eklenir.
    Her kimlik AYRI hesaplanır: bir hissenin son barı diğerinin ilk barına karışmaz.
    """
    f = fiyat.sort_values(["kimlik", "date"]).reset_index(drop=True)
    parcalar = [ichimoku(g, p) for _, g in f.groupby("kimlik", sort=False)]
    return pd.concat([f, pd.concat(parcalar)], axis=1)


def tradingview_karsilastir(f: pd.DataFrame, tarih: pd.Timestamp, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    Tek kimliğin HAM barları için, verilen tarihte TradingView 'Ichimoku Cloud' göstergesinin
    veri penceresinde görünen değerleri iki kaydırma sözleşmesiyle hesaplar.
    TradingView varsayılanı: bulutu (displacement - 1) = 25 bar ileri, chikou'yu 25 bar geri çizer.
    'Lagging Span' satırı GRAFİK değeridir (o tarihten SONRAKİ kapanış): sinyalde kullanılmaz.
    """
    f = f.sort_values("date").reset_index(drop=True)
    konum = f.index[f["date"] == tarih]
    if len(konum) == 0:
        raise ValueError(f"{tarih.date()} bu seride yok")
    i = konum[0]
    satirlar = {}
    for k in (26, 25):
        o = ichimoku(f, {**p, "kaydirma": k})
        gelecek = f["close"].shift(-k)          # SADECE grafik karşılaştırması için
        satirlar[f"kaydirma={k}"] = {
            # TradingView'in LEJANT değerleri kaydırmasızdır (o bar için hesaplanan değer):
            "Lejant: Conversion Line": o.loc[i, "tenkan"],
            "Lejant: Base Line": o.loc[i, "kijun"],
            "Lejant: Lagging Span (= kapanış)": f.loc[i, "close"],
            "Lejant: Leading Span A (senkou_a_ileri)": o.loc[i, "senkou_a_ileri"],
            "Lejant: Leading Span B (senkou_b_ileri)": o.loc[i, "senkou_b_ileri"],
            # GRAFİKTE o mumun hizasında ÇİZİLEN bulut ve chikou (kaydırmaya bağlı):
            "Grafik: bulut üst çizgisi A (bulut_a)": o.loc[i, "bulut_a"],
            "Grafik: bulut çizgisi B (bulut_b)": o.loc[i, "bulut_b"],
            "Grafik: chikou (gelecek kapanış)": gelecek.loc[i]}
    return pd.DataFrame(satirlar)


if __name__ == "__main__":
    import argparse
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))

    ap = argparse.ArgumentParser(description="Ichimoku hesabı ve TradingView karşılaştırması")
    ap.add_argument("kimlik", nargs="?", default="AAPL@guncel")
    ap.add_argument("--tarih", help="TradingView ile karşılaştırılacak gün (YYYY-AA-GG)")
    a = ap.parse_args()
    prm = parametreler()

    if a.tarih:
        # TradingView hisselerde varsayılan olarak temettü düzeltmesi YAPMAZ -> ham fiyatla karşılaştır
        kok = Path(__file__).resolve().parent.parent
        ham = pd.read_parquet(kok / "data" / "fiyat" / "gunluk_raw.parquet",
                              columns=["kimlik", "date", "high", "low", "close"])
        ham = ham[ham["kimlik"].astype(str) == a.kimlik]
        if ham.empty:
            sys.exit(f"{a.kimlik} bulunamadı (kimlik biçimi: AAPL@guncel)")
        t = tradingview_karsilastir(ham, pd.Timestamp(a.tarih), prm)
        print(f"{a.kimlik} {a.tarih} — HAM fiyat, TradingView veri penceresiyle karşılaştır:\n")
        print(t.round(2).to_string())
        print("\nLejant satırları iki sütunda aynıdır; kaydırmayı grafik satırları ayırt eder."
              "\nTradingView varsayılanı kaydirma=25 sütununa denk gelir (ADR-018).")
        sys.exit(0)

    from veri_kalite import fiyat_verisi_yukle   # düzeltilmiş + fiyat_carpani uygulanmış
    f = fiyat_verisi_yukle()
    f = f[f["kimlik"] == a.kimlik]
    if f.empty:
        sys.exit(f"{a.kimlik} bulunamadı (kimlik biçimi: AAPL@guncel)")
    s = ichimoku_panel(f, prm)
    pd.set_option("display.width", 200)
    print(f"{a.kimlik}: {len(s)} bar. İlk geçerli bulut: "
          f"{s.loc[s['bulut_b'].notna(), 'date'].iloc[0].date()}, "
          f"ilk geçerli chikou bulutu: {s.loc[s['chikou_bulut_ust'].notna(), 'date'].iloc[0].date()}")
    son = s[["date", "close", "tenkan", "kijun", "bulut_a", "bulut_b", "chikou_ref_kapanis"]].tail(5)
    print(son.round({c: 2 for c in son.columns if c != "date"}).to_string(index=False))
