"""
evren_olustur.py — Faz 1, Adım 5: Aylık işlem evreni (ADR-010, ADR-016)

Her ayın İLK işlem günü (gecerli_bas) için o ay işlem yapılabilecek hisseler seçilir.
Karar, bir önceki seansın (karar_tarihi) kapanışına kadar olan veriyle verilir:
    karar_tarihi = önceki ayın son seansı   (o akşam liste hazırlanır)
    gecerli_bas  = ayın ilk seansı          (ertesi sabah kullanılmaya başlar)

Filtreler (sırayla, hepsi sadece GEÇMİŞ veriyle):
    1) Uygun dönem : gecerli_bas günü temiz_donemler.csv'de kullanım penceresi içinde
                     (= o gün S&P 500 üyesi + veri temiz + Ichimoku ısınması bitmiş)
    2) Fiyat       : karar_tarihi HAM kapanışı >= min_fiyat_usd
    3) Likidite    : son N seansın medyan (ham kapanış x hacim) >= min_medyan_dolar_hacim_usd
    4) Hisse sınıfı: aynı şirketin iki sınıfı (GOOG/GOOGL...) varsa likit olanı kalır
    5) İlk max_hisse: medyan dolar hacmine göre sıralanıp en likit N tanesi

Çıktılar:
    data/evren/aylik_evren.parquet  -> ay, karar_tarihi, gecerli_bas, gecerli_son, kimlik,
                                       symbol, kapanis_ham, medyan_dolar_hacim, sira
    data/evren/aylik_rapor.csv      -> her ay her filtrede kaç hisse kaldı (huni)

Backtest için:
    from evren_olustur import gunluk_evren
    g = gunluk_evren()   # (date, kimlik) çiftleri: o gün evrende VE kullanım penceresinde

Kullanım:
    python src/evren_olustur.py
"""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evren import EvrenTarihcesi, tarihceyi_indir   # noqa: E402

PROJE_KOKU = Path(__file__).resolve().parent.parent
FIYAT = PROJE_KOKU / "data" / "fiyat"
EVREN = PROJE_KOKU / "data" / "evren"
TEMIZ_DOSYA = EVREN / "temiz_donemler.csv"
EVREN_DOSYA = EVREN / "aylik_evren.parquet"
RAPOR_DOSYA = EVREN / "aylik_rapor.csv"
UYGUN_DURUMLAR = ("temiz", "inceleme")   # inceleme = gerçek büyük hareket var; SİLİNMEZ

# Aynı şirketin farklı hisse sınıfları (ADR-016). Ayarlarda yoksa bu varsayılan kullanılır.
VARSAYILAN_SINIF_GRUPLARI = [["GOOGL", "GOOG"], ["FOXA", "FOX"], ["NWSA", "NWS"],
                             ["DISCA", "DISCK"], ["UAA", "UA"]]


def ayarlari_yukle() -> dict:
    with open(PROJE_KOKU / "config" / "proje_ayarlari.toml", "rb") as f:
        ev = tomllib.load(f)["evren"]
    ev.setdefault("min_gecmis_orani", 0.8)
    ev.setdefault("tek_hisse_sinifi", True)
    ev.setdefault("hisse_sinifi_gruplari", VARSAYILAN_SINIF_GRUPLARI)
    return ev


# ----------------------------------------------------------------------------- hesap
def likidite_hesapla(raw: pd.DataFrame, pencere: int, min_bar: int) -> pd.DataFrame:
    """
    Her kimlik için her gün: son `pencere` seansın medyan dolar hacmi.
    rolling() pencereyi O GÜN DAHİL geriye doğru alır -> karar_tarihi satırı,
    karar_tarihi kapanışına kadarki bilgiyi içerir (geleceğe bakmaz).
    """
    raw = raw.sort_values(["kimlik", "date"]).copy()
    raw["dolar_hacim"] = raw["close"] * raw["volume"]
    g = raw.groupby("kimlik", sort=False)["dolar_hacim"]
    raw["medyan_dolar_hacim"] = g.transform(
        lambda s: s.rolling(pencere, min_periods=min_bar).median())
    return raw[["kimlik", "date", "close", "medyan_dolar_hacim"]]


def ay_takvimi(seanslar: pd.DatetimeIndex) -> pd.DataFrame:
    """Her ay: karar_tarihi (önceki seans), gecerli_bas (ilk seans), gecerli_son (son seans)."""
    s = pd.Series(seanslar, index=seanslar)
    ay = s.dt.to_period("M")
    t = pd.DataFrame({"gecerli_bas": s.groupby(ay).min(), "gecerli_son": s.groupby(ay).max()})
    konum = seanslar.get_indexer(t["gecerli_bas"])
    t = t[konum > 0]                                 # önceki seansı olmayan ilk ay atlanır
    t["karar_tarihi"] = seanslar[konum[konum > 0] - 1]
    t.index = t.index.astype(str)
    t.index.name = "ay"
    return t.reset_index()


def sinif_tekillestir(aday: pd.DataFrame, gruplar: list[list[str]]) -> pd.DataFrame:
    """Aynı gruptaki sınıflardan medyan dolar hacmi en yüksek olanı bırakır."""
    harita = {sembol: i for i, grup in enumerate(gruplar) for sembol in grup}
    aday = aday.copy()
    aday["_grup"] = aday["symbol"].map(harita)
    tekli = aday[aday["_grup"].isna()]
    gruplu = (aday[aday["_grup"].notna()]
              .sort_values("medyan_dolar_hacim", ascending=False)
              .drop_duplicates("_grup"))
    return pd.concat([tekli, gruplu]).drop(columns="_grup")


def evren_olustur(raw: pd.DataFrame, temiz: pd.DataFrame, ayar: dict,
                  uye_sayisi=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Saf fonksiyon (dosya okumaz): test edilebilsin diye ayrı tutuldu."""
    pencere = ayar["likidite_penceresi_gun"]
    likidite = likidite_hesapla(raw, pencere, int(pencere * ayar["min_gecmis_orani"]))
    seanslar = pd.DatetimeIndex(sorted(raw["date"].unique()))
    takvim = ay_takvimi(seanslar)
    takvim = takvim[takvim["gecerli_bas"] >= pd.Timestamp(ayar["baslangic"])]

    uygun = temiz[temiz["durum"].isin(UYGUN_DURUMLAR)]
    secimler, rapor = [], []
    for _, ay in takvim.iterrows():
        # 1) gecerli_bas günü kullanım penceresinde olanlar
        pen = uygun[(uygun["kullan_bas"] <= ay["gecerli_bas"]) &
                    (uygun["kullan_son"] >= ay["gecerli_bas"])][["kimlik", "symbol"]]
        pen = pen.drop_duplicates("kimlik")
        # karar_tarihi verisiyle birleştir (o gün bar yoksa eleme sebebi "veri_yok")
        gun = likidite[likidite["date"] == ay["karar_tarihi"]]
        aday = pen.merge(gun, on="kimlik", how="left")
        n_pen = len(aday)
        aday = aday[aday["close"].notna()]
        n_veri = len(aday)
        # 2) fiyat
        aday = aday[aday["close"] >= ayar["min_fiyat_usd"]]
        n_fiyat = len(aday)
        # 3) likidite (yetersiz geçmiş -> NaN -> elenir)
        aday = aday[aday["medyan_dolar_hacim"] >= ayar["min_medyan_dolar_hacim_usd"]]
        n_lik = len(aday)
        # 4) hisse sınıfı
        if ayar["tek_hisse_sinifi"]:
            aday = sinif_tekillestir(aday, ayar["hisse_sinifi_gruplari"])
        n_sinif = len(aday)
        # 5) en likit N
        aday = (aday.sort_values("medyan_dolar_hacim", ascending=False)
                .head(ayar["max_hisse"]).reset_index(drop=True))
        aday["sira"] = aday.index + 1
        for k in ("ay", "karar_tarihi", "gecerli_bas", "gecerli_son"):
            aday[k] = ay[k]
        secimler.append(aday.rename(columns={"close": "kapanis_ham"}))
        rapor.append({"ay": ay["ay"], "karar_tarihi": ay["karar_tarihi"].date(),
                      "endeks_uye": uye_sayisi(ay["gecerli_bas"]) if uye_sayisi else None,
                      "uygun_donem": n_pen, "veri_var": n_veri, "fiyat_gecen": n_fiyat,
                      "likidite_gecen": n_lik, "sinif_sonrasi": n_sinif,
                      "secilen": len(aday),
                      "esik_dolar_hacim": aday["medyan_dolar_hacim"].min() if len(aday) else None})

    rapor = pd.DataFrame(rapor)
    # Baştaki boş aylar (Ichimoku ısınması henüz bitmemiş) rapordan atılır
    dolu = rapor.index[rapor["secilen"] > 0]
    rapor = rapor.loc[dolu.min():].reset_index(drop=True) if len(dolu) else rapor.iloc[0:0]

    sutunlar = ["ay", "karar_tarihi", "gecerli_bas", "gecerli_son", "kimlik", "symbol",
                "kapanis_ham", "medyan_dolar_hacim", "sira"]
    evren = pd.concat(secimler, ignore_index=True)[sutunlar]
    return evren, rapor


# ----------------------------------------------------------------------------- backtest arayüzü
def gunluk_evren(evren: pd.DataFrame | None = None, temiz: pd.DataFrame | None = None,
                 seanslar: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    """
    (date, kimlik) çiftleri: hisse o ay evrende VE o gün kullanım penceresinde.
    Ay ortasında endeksten çıkan hisse çıkış gününden sonra burada görünmez
    (yeni giriş yapılmaz; açık pozisyonun nasıl yönetileceği Faz 3 kararı).
    """
    evren = pd.read_parquet(EVREN_DOSYA) if evren is None else evren
    temiz = temiz_yukle() if temiz is None else temiz
    if seanslar is None:
        seanslar = pd.DatetimeIndex(sorted(
            pd.read_parquet(FIYAT / "gunluk_raw.parquet", columns=["date"])["date"].unique()))
    gunler = pd.DataFrame({"date": seanslar})
    gunler["ay"] = gunler["date"].dt.to_period("M").astype(str)
    g = evren[["ay", "kimlik"]].merge(gunler, on="ay")
    pen = temiz[temiz["durum"].isin(UYGUN_DURUMLAR)][["kimlik", "kullan_bas", "kullan_son"]]
    g = g.merge(pen, on="kimlik")
    g = g[(g["date"] >= g["kullan_bas"]) & (g["date"] <= g["kullan_son"])]
    return g[["date", "kimlik"]].drop_duplicates().sort_values(["date", "kimlik"]).reset_index(drop=True)


# ----------------------------------------------------------------------------- dosya / rapor
def temiz_yukle() -> pd.DataFrame:
    if not TEMIZ_DOSYA.exists():
        sys.exit("HATA: data/evren/temiz_donemler.csv yok. Önce python src/veri_kalite.py")
    return pd.read_csv(TEMIZ_DOSYA, parse_dates=["kullan_bas", "kullan_son"])


def ozet_yazdir(evren: pd.DataFrame, rapor: pd.DataFrame, temiz: pd.DataFrame,
                son_uyelik: pd.Timestamp, ayar: dict) -> None:
    print(f"\nAYLIK EVREN: {rapor['ay'].iloc[0]} -> {rapor['ay'].iloc[-1]} ({len(rapor)} ay)")
    print(f"  Seçilen hisse/ay  : ort {rapor['secilen'].mean():.0f} | "
          f"min {rapor['secilen'].min()} ({rapor.loc[rapor['secilen'].idxmin(), 'ay']}) | "
          f"max {rapor['secilen'].max()}")
    eksik = rapor[rapor["secilen"] < ayar["max_hisse"]]
    if len(eksik):
        print(f"  {ayar['max_hisse']}'ün altında kalan ay: {len(eksik)} -> {', '.join(eksik['ay'].head(8))}"
              + (" ..." if len(eksik) > 8 else ""))
    print(f"  Listeye giren en az likit hissenin medyan dolar hacmi: "
          f"ort {rapor['esik_dolar_hacim'].mean() / 1e6:,.0f} M$")

    print("\nHUNİ (tüm ayların ortalaması):")
    for k, ad in (("endeks_uye", "S&P 500 üyesi (sembol)"), ("uygun_donem", "temiz kullanım penceresinde"),
                  ("veri_var", "karar günü verisi var"), ("fiyat_gecen", f"fiyat >= {ayar['min_fiyat_usd']} $"),
                  ("likidite_gecen", f"medyan dolar hacmi >= {ayar['min_medyan_dolar_hacim_usd'] / 1e6:.0f} M$"),
                  ("sinif_sonrasi", "hisse sınıfı tekilleştirme"), ("secilen", f"ilk {ayar['max_hisse']}")):
        if rapor[k].notna().any():
            print(f"  {ad:<34}: {rapor[k].mean():6.1f}")

    # Survivorship kanıtı: bugün endekste olmayan hisseler de evrene girdi mi?
    kim = evren.drop_duplicates("kimlik")
    olu = kim[~kim["kimlik"].str.endswith("@guncel")]
    print(f"\nSURVIVORSHIP KONTROLÜ: evrene en az bir ay giren {len(kim)} kimlik; "
          f"{len(olu)} tanesi (%{100 * len(olu) / len(kim):.0f}) bugün endekste DEĞİL")
    print(f"  Örnek: {', '.join(olu['kimlik'].head(8))}")

    # Devir hızı: her ay kaç hisse değişiyor?
    onceki, degisim = None, []
    for _, g in evren.groupby("ay"):
        simdi = set(g["kimlik"])
        if onceki is not None:
            degisim.append(len(simdi - onceki))
        onceki = simdi
    print(f"\nDEVİR: ayda ortalama {sum(degisim) / len(degisim):.1f} hisse giriyor/çıkıyor "
          f"(max {max(degisim)})")

    # Mantık kontrolleri (look-ahead ve tutarlılık)
    hatalar = []
    if (evren["karar_tarihi"] >= evren["gecerli_bas"]).any():
        hatalar.append("karar_tarihi >= gecerli_bas (look-ahead!)")
    if evren.duplicated(["ay", "kimlik"]).any():
        hatalar.append("aynı ayda tekrar eden kimlik")
    if evren.duplicated(["ay", "symbol"]).any():
        hatalar.append("aynı ayda tekrar eden sembol")
    if (evren["kapanis_ham"] < ayar["min_fiyat_usd"]).any():
        hatalar.append("fiyat filtresi delinmiş")
    print("\nMANTIK KONTROLLERİ:", "HEPSİ GEÇTİ" if not hatalar else "HATA -> " + "; ".join(hatalar))

    bayat = rapor[pd.to_datetime(rapor["karar_tarihi"]) - son_uyelik
                  > pd.Timedelta(days=ayar["veri_tazelik_uyari_gun"])]
    if len(bayat):
        print(f"\nUYARI: Üyelik verisi {son_uyelik.date()} tarihinde bitiyor. {len(bayat)} ay "
              f"({bayat['ay'].iloc[0]} -> {bayat['ay'].iloc[-1]}) için sonradan endekse girenler eksik olabilir "
              f"(python src/evren.py --yenile).")


def main() -> None:
    ayar = ayarlari_yukle()
    temiz = temiz_yukle()
    raw = pd.read_parquet(FIYAT / "gunluk_raw.parquet", columns=["kimlik", "date", "close", "volume"])
    raw["kimlik"] = raw["kimlik"].astype(str)
    raw = raw[raw["kimlik"].isin(set(temiz["kimlik"]))]       # ETF'ler ve diğerleri dışarıda

    ev = EvrenTarihcesi(tarihceyi_indir(ayar["uyelik_kaynak_url"]), ayar["baslangic"])
    print(f"{raw['kimlik'].nunique()} kimlik, {len(raw):,} satır; likidite penceresi "
          f"{ayar['likidite_penceresi_gun']} seans (en az %{100 * ayar['min_gecmis_orani']:.0f})")

    evren, rapor = evren_olustur(raw, temiz, ayar, uye_sayisi=lambda t: len(ev.uyeler(t)))
    EVREN.mkdir(parents=True, exist_ok=True)
    evren.to_parquet(EVREN_DOSYA, index=False)
    rapor.to_csv(RAPOR_DOSYA, index=False)
    ozet_yazdir(evren, rapor, temiz, ev.son_tarih, ayar)

    g = gunluk_evren(evren, temiz, pd.DatetimeIndex(sorted(raw["date"].unique())))
    gunluk = g.groupby("date").size()
    print(f"\nGÜNLÜK EVREN: {len(g):,} (gün, hisse) çifti | ortalama {gunluk.mean():.0f}, "
          f"en az {gunluk.min()} hisse/gün (ay ortası endeks çıkışları düşülmüş)")
    print(f"\nKaydedildi: {EVREN_DOSYA.relative_to(PROJE_KOKU)}, {RAPOR_DOSYA.relative_to(PROJE_KOKU)}")


if __name__ == "__main__":
    main()
