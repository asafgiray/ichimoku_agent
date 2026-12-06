"""
fon_analiz.py — Faz 6, Adım 6.1b: Fon puanlama ve AL / TUT / SAT (kural fon-v0)

KURAL fon-v0.1 (sezgisel; henüz TEST EDİLMEDİ — karne canlı ölçer, Adım 6.5'te araştırılır):
  Evren: yalnız TEFAS'ta işlem gören fonlar (Midas'ta alınabilenler).
  Analiz sınıfı: TEFAS kategorisi geniş olabilir (ör. "Serbest" içinde hisse, döviz ve para piyasası
  fonları bir arada). Fon, kategori + adındaki anahtar kelimeyle bir SINIFA atanır (Para piyasası,
  Kıymetli maden, Hisse, Döviz/Eurobond, Borçlanma, Katılım, Fon sepeti, Değişken, ...) ve o sınıfla kıyaslanır.
  Her dönem için (3 ay, 6 ay, 1 yıl), iki bileşen:
    a) Sınıf içi sıra : fon kendi sınıfının üst %25'indeyse +1, alt %25'indeyse -1
    b) Risksiz eşiğe göre: getirisi para piyasası fonlarının MEDYANINDAN yüksekse +1, düşükse -1
       (para piyasası sınıfında b atlanır -> bu fonlar en fazla TUT olur: nakit park yeridir)
  Skor = toplam (-6 .. +6).   AL: skor >= +4   SAT: skor <= -3   arası TUT
  6 ay ve 1 yıl getirisi yoksa (yeni fon): TUT + "geçmişi kısa" notu.
  Sınıfta 5'ten az fon varsa sıra bileşeni hesaplanmaz.
  Sürüm geçmişi: fon-v0 (2026-12-06, ilk gün) geniş TEFAS kategorisiyle kıyaslıyordu -> para piyasası
  karakterli "Serbest" fonlara yanıltıcı AL verdi; fon-v0.1 sınıf eşlemesi ve TEFAS filtresi ekledi.

Neden bu kural: "kendi türünde güçlü ve risksiz faizi geçen" fonu öne çıkarır; tek dönemlik şansı
3 dönemle sınırlar. Bilinen zayıflık: geçmiş getiri geleceği garanti etmez (momentum testimizde gördük).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

KURAL = "fon-v0.1"
DONEMLER = [("g3a", "3 ay"), ("g6a", "6 ay"), ("g1y", "1 yıl")]
AL_ESIK, SAT_ESIK, MIN_KATEGORI = 4, -3, 5


def tr_kucuk(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


PPF = "Para piyasası"


def sinif(kategori: str, unvan: str) -> str:
    """Analiz sınıfı: kategori + fon adındaki anahtar kelime (sıra önemli)."""
    k, u = tr_kucuk(str(kategori)), tr_kucuk(str(unvan))
    if "para piyasas" in k or "para piyasas" in u:
        return PPF
    if "kıymetli maden" in k or any(x in u for x in ("altın", "gümüş", "kıymetli maden")):
        return "Kıymetli maden"
    if "hisse" in u or "hisse senedi" in k:
        return "Hisse"
    if any(x in u for x in ("eurobond", "döviz", "dış borçlanma", "dolar", "avro")):
        return "Döviz/Eurobond"
    if "borçlanma" in k or any(x in u for x in ("borçlanma", "tahvil", "bono", "kira sertifika")):
        return "Borçlanma"
    if "katılım" in k or "katılım" in u:
        return "Katılım"
    if "fon sepeti" in k or "fon sepeti" in u:
        return "Fon sepeti"
    if "değişken" in k or "değişken" in u:
        return "Değişken"
    return str(kategori).replace(" Şemsiye Fonu", "").strip() or "Diğer"


def ppf_maskesi(df: pd.DataFrame) -> pd.Series:
    return df["sinif"] == PPF


def puanla(df: pd.DataFrame) -> pd.DataFrame:
    """Tüm fonlar için bileşenler, skor ve etiket (aynı tablo -> her zaman aynı sonuç)."""
    d = df[df["tefas"]].copy() if "tefas" in df else df.copy()      # yalnız TEFAS'ta işlem görenler
    d["sinif"] = [sinif(k, u) for k, u in zip(d["kategori"], d["unvan"])]
    ppf = ppf_maskesi(d)
    ppf_med = {g: d.loc[ppf, g].median() for g, _ in DONEMLER}
    d["skor"] = 0
    for g, _ in DONEMLER:
        grup = d.groupby("sinif")[g]
        sayi = grup.transform("count")
        yuzde = grup.rank(pct=True, method="average")
        sira = np.where(sayi < MIN_KATEGORI, 0, np.where(yuzde >= 0.75, 1, np.where(yuzde <= 0.25, -1, 0)))
        d[f"sira_{g}"] = np.where(d[g].isna(), 0, sira).astype(int)
        d[f"yuzde_{g}"] = yuzde
        d[f"kat_med_{g}"] = grup.transform("median")
        fark = d[g] - ppf_med[g]
        esik = np.where(fark > 0, 1, np.where(fark < 0, -1, 0))
        d[f"ppf_{g}"] = np.where(d[g].isna() | ppf | pd.isna(ppf_med[g]), 0, esik).astype(int)
        d[f"ppf_fark_{g}"] = fark
        d[f"ppf_med_{g}"] = ppf_med[g]
        d["skor"] += d[f"sira_{g}"] + d[f"ppf_{g}"]
    d["kisa_gecmis"] = d["g6a"].isna() & d["g1y"].isna()
    d["etiket"] = np.where(d["kisa_gecmis"], "TUT",
                           np.where(d["skor"] >= AL_ESIK, "AL", np.where(d["skor"] <= SAT_ESIK, "SAT", "TUT")))
    d["sinif_sayisi"] = d.groupby("sinif")["kod"].transform("count")
    return d


def _y(x) -> str:
    return "  —  " if pd.isna(x) else f"{x:+6.1f}".replace(".", ",")


def rapor(satir: pd.Series, veri_gunu: str, kayit: dict) -> str:
    s = satir
    risk = "?" if pd.isna(s["risk"]) else int(s["risk"])
    ilk = kayit.get("hesaplanma", "")[11:16]
    out = [f"{s['kod']} — {s['unvan']}",
           f"TEFAS kategorisi: {s['kategori']} → kıyas sınıfı: {s['sinif']} ({int(s['sinif_sayisi'])} fon) · Risk: {risk}/7",
           f"TAVSİYE: {kayit['etiket']} (skor {int(kayit['skor']):+d} / ±6) · kural {KURAL} · veri {veri_gunu}"
           + (f" · ilk hesaplama {ilk}" if ilk else ""),
           "Getiri (%)        1 ay   3 ay   6 ay  1 yıl  yılbaşı",
           f"  Fon            {_y(s['g1a'])} {_y(s['g3a'])} {_y(s['g6a'])} {_y(s['g1y'])} {_y(s['gyb'])}",
           f"  Sınıf med.            {_y(s['kat_med_g3a'])} {_y(s['kat_med_g6a'])} {_y(s['kat_med_g1y'])}",
           f"  Para piy. med.        {_y(s['ppf_med_g3a'])} {_y(s['ppf_med_g6a'])} {_y(s['ppf_med_g1y'])}",
           "Gerekçe:"]
    for g, ad in DONEMLER:
        if pd.isna(s[g]):
            out.append(f"  {ad}: veri yok (0)")
            continue
        yuzde = s[f"yuzde_{g}"]
        dilim = f"sınıfında üst %{100 * (1 - yuzde):.0f}" if pd.notna(yuzde) else "sınıf küçük"
        ppf_txt = ("para piyasası sınıfı (eşik uygulanmaz)" if s["sinif"] == PPF
                   else f"risksiz eşiğe göre {_y(s[f'ppf_fark_{g}']).strip()} puan")
        out.append(f"  {ad}: {dilim} ({s[f'sira_{g}']:+d}) · {ppf_txt} ({s[f'ppf_{g}']:+d})")
    if s["kisa_gecmis"]:
        out.append("  Not: 6 ay ve 1 yıl getirisi yok (yeni fon) → değerlendirme için TUT.")
    if risk != "?" and risk >= 6:
        out.append("  Risk 6–7: sert düşüşler olağan; kısa vadeli para için uygun değil.")
    anlam = {"AL": "kendi sınıfında güçlü ve risksiz getiriyi (para piyasası) geçiyor",
             "SAT": "risksiz getirinin gerisinde ve/veya sınıfında zayıf: parayı burada tutmanın gerekçesi zayıf",
             "TUT": "belirgin bir üstünlük ya da zayıflık yok"}[kayit["etiket"]]
    if s["sinif"] == PPF:
        anlam = ("para piyasası fonu = nakit park yeri (AL/SAT değil, TUT); sınıfının "
                 + ("üst" if kayit["skor"] >= 2 else "alt" if kayit["skor"] <= -2 else "orta") + " diliminde")
    out.append(f"Anlamı: {anlam}.")
    out.append(f"Kural {KURAL} henüz test edilmedi; isabeti karnede canlı ölçülüyor.")
    return "\n".join(out)


def tara(p: pd.DataFrame, filtre: str | None = None, n: int = 10) -> str:
    d = p
    if filtre:
        f = tr_kucuk(filtre)
        esanlam = {"altın": "kıymetli maden", "gümüş": "kıymetli maden", "para": "para piyasas",
                   "borç": "borçlanma", "tahvil": "borçlanma", "katılım": "katılım", "sepet": "fon sepeti"}
        kat = esanlam.get(f, f)
        d = d[d["sinif"].map(lambda k: kat in tr_kucuk(k)) | d["kategori"].map(lambda k: kat in tr_kucuk(k))
              | d["unvan"].map(lambda u: f in tr_kucuk(str(u)))]
        if d.empty:
            siniflar = sorted(p["sinif"].unique())
            return f"'{filtre}' ile eşleşen fon yok. Sınıflar:\n" + "\n".join(f"  • {k}" for k in siniflar)
    sayim = d["etiket"].value_counts()
    bas = (f"{'Tüm fonlar' if not filtre else repr(filtre) + ' (sınıf, kategori ya da fon adında)'}: {len(d)} fon · "
           f"AL {sayim.get('AL', 0)} · TUT {sayim.get('TUT', 0)} · SAT {sayim.get('SAT', 0)} (kural {KURAL})")
    en = d.sort_values(["skor", "g6a"], ascending=False).head(n)
    satir = [bas, f"En yüksek skorlu {len(en)} fon:"]
    for _, r in en.iterrows():
        risk = "?" if pd.isna(r["risk"]) else int(r["risk"])
        satir.append(f"  {r['etiket']:<3} {r['kod']:<4} {r['skor']:+d} · 6a {_y(r['g6a']).strip()} · "
                     f"1y {_y(r['g1y']).strip()} · risk {risk} · {r['sinif']} · {r['unvan'][:30]}")
    if (d["sinif"] == PPF).all():
        satir.append("  Para piyasası fonları nakit park yeridir: en fazla TUT alır; listede en iyi getirenler üstte.")
    satir.append("Ayrıntı: /fon KOD")
    return "\n".join(satir)
