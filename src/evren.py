"""
evren.py — Faz 1, Adım 1

S&P 500'ün NOKTA-ZAMANLI (point-in-time) üyelik geçmişini yönetir.

Temel fikir: Backtest'te "2018-05-10 tarihinde hangi hisseler işlem adayıydı?"
sorusunun cevabı, BUGÜNKÜ listeye değil, O GÜNKÜ listeye göre verilmelidir.
Aksi halde aradan geçen sürede batan / endeksten düşen hisseleri görmeden
dışarıda bırakırız (survivorship bias) ve sonradan büyüyüp endekse giren
hisseleri "önceden biliyormuş gibi" seçeriz (look-ahead bias).

Kullanım:
  python src/evren.py            -> indirir, özet çıkarır, aralık tablosunu kaydeder
  from evren import EvrenTarihcesi   (diğer modüllerden)
"""

import sys
import tomllib
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd

PROJE_KOKU = Path(__file__).resolve().parent.parent
VERI_KLASORU = PROJE_KOKU / "data" / "evren"
TARIHCE_DOSYASI = VERI_KLASORU / "sp500_uyelik_tarihce.csv"
ARALIK_DOSYASI = VERI_KLASORU / "uyelik_araliklari.csv"


DUZELTME_DOSYASI = PROJE_KOKU / "config" / "evren_duzeltmeleri.csv"
GECERLI_ISLEMLER = {"haric", "baslangic_kes", "bitis_kes", "ek_donem",
                    "fiyat_carpani", "gercek_hareket"}


def duzeltmeleri_yukle() -> pd.DataFrame:
    """
    Elle düzeltme tablosu (config/evren_duzeltmeleri.csv, Git'te sürümlenir).
    islem:
      haric         -> dönem tamamen dışarıda
      baslangic_kes -> dönem en erken 'baslangic' tarihinde başlar
      bitis_kes     -> dönem en geç 'bitis' tarihinde biter
      ek_donem      -> yeni dönem: 'sembol' + 'asof' ile tanımlı seri, baslangic->bitis
                       (kimlik mevcut bir seriyle aynı olabilir: aynı seri, ek dönem)
      fiyat_carpani -> düzeltilmiş seride 'baslangic' tarihinden ÖNCEKİ fiyatlar 'carpan'
                       ile çarpılır (Alpaca'nın kaçırdığı bölünme / ayrılma düzeltmesi)
      gercek_hareket-> 'baslangic' tarihindeki şüpheli sıçrama incelendi, gerçek olay
    Her satırda 'gerekce' ve 'kaynak' zorunlu: neden yapıldığı belgelenmeden düzeltme olmaz.
    """
    sutunlar = ["kimlik", "islem", "baslangic", "bitis", "sembol", "asof",
                "carpan", "gerekce", "kaynak"]
    if not DUZELTME_DOSYASI.exists():
        return pd.DataFrame(columns=sutunlar)
    d = pd.read_csv(DUZELTME_DOSYASI, parse_dates=["baslangic", "bitis"], dtype={"asof": str})
    if "carpan" not in d.columns:
        d["carpan"] = float("nan")
    if d.loc[d["islem"] == "fiyat_carpani", "carpan"].isna().any():
        sys.exit("HATA: fiyat_carpani satırlarında 'carpan' alanı dolu olmalı.")
    hatali = set(d["islem"]) - GECERLI_ISLEMLER
    if hatali:
        sys.exit(f"HATA: evren_duzeltmeleri.csv içinde geçersiz islem: {hatali}")
    if d["gerekce"].isna().any() or d["kaynak"].isna().any():
        sys.exit("HATA: evren_duzeltmeleri.csv'de her satırın gerekce ve kaynak alanı dolu olmalı.")
    return d


def ayarlari_yukle() -> dict:
    with open(PROJE_KOKU / "config" / "proje_ayarlari.toml", "rb") as f:
        return tomllib.load(f)["evren"]


def tarihceyi_indir(url: str, zorla: bool = False) -> Path:
    """Üyelik CSV'sini indirir. Dosya zaten varsa tekrar indirmez (zorla=True hariç)."""
    VERI_KLASORU.mkdir(parents=True, exist_ok=True)
    if TARIHCE_DOSYASI.exists() and not zorla:
        return TARIHCE_DOSYASI
    print("Üyelik geçmişi indiriliyor...")
    with urllib.request.urlopen(url, timeout=60) as yanit:
        TARIHCE_DOSYASI.write_bytes(yanit.read())
    return TARIHCE_DOSYASI


class EvrenTarihcesi:
    """
    Kaynak dosyada her satır bir 'değişiklik tarihi' ve o tarihten itibaren
    geçerli üye listesidir. Bir tarihteki üyeler = o tarihe eşit veya ondan
    ÖNCEKİ en son satır. Gelecekteki bir satıra asla bakılmaz.
    """

    def __init__(self, csv_yolu: Path, baslangic: str):
        df = pd.read_csv(csv_yolu, parse_dates=["date"]).sort_values("date")
        df["tickers"] = df["tickers"].str.split(",").apply(
            lambda liste: frozenset(t.strip() for t in liste if t.strip()))
        # Başlangıçtan önceki SON satırı da tut: başlangıç günündeki üyeleri bilmek için
        onceki = df[df["date"] < baslangic].tail(1)
        sonraki = df[df["date"] >= baslangic]
        self.df = pd.concat([onceki, sonraki]).reset_index(drop=True)
        self.baslangic = pd.Timestamp(baslangic)

    @property
    def son_tarih(self) -> pd.Timestamp:
        return self.df["date"].iloc[-1]

    def uyeler(self, tarih) -> frozenset:
        """Verilen tarihte endekste olan hisseler (nokta-zamanlı, look-ahead yok)."""
        tarih = pd.Timestamp(tarih)
        gecerli = self.df[self.df["date"] <= tarih]
        if gecerli.empty:
            raise ValueError(f"{tarih.date()} için üyelik verisi yok (veri {self.df['date'].iloc[0].date()} başlıyor)")
        return gecerli["tickers"].iloc[-1]

    def uyelik_araliklari(self) -> pd.DataFrame:
        """
        Her hissenin endekste kaldığı kesintisiz dönemleri çıkarır.
        Bir hisse çıkıp tekrar girebilir (ör. AAL) -> birden fazla satır.
        son_gorulme : üye olarak görüldüğü son değişiklik satırının tarihi.
        cikis_tarihi: endeksten çıkışın geçerli olduğu tarih (hâlâ üyeyse boş).
        """
        tarihler = self.df["date"].tolist()
        son_indeks = len(tarihler) - 1
        satirlar_by_ticker: dict[str, list[int]] = {}
        for i, uye_seti in enumerate(self.df["tickers"]):
            for t in uye_seti:
                satirlar_by_ticker.setdefault(t, []).append(i)

        kayitlar = []
        for ticker, satirlar in satirlar_by_ticker.items():
            bas = satirlar[0]
            for onceki, simdiki in zip(satirlar, satirlar[1:] + [None]):
                if simdiki is None or simdiki != onceki + 1:  # dönem bitti
                    kayitlar.append({
                        "ticker": ticker,
                        "ilk_tarih": max(tarihler[bas], self.baslangic),
                        "son_gorulme": tarihler[onceki],
                        # Çıkış = üye olmadığı ilk değişiklik satırının tarihi
                        "cikis_tarihi": (tarihler[onceki + 1] if onceki < son_indeks
                                         else pd.NaT),
                        "hala_uye": onceki == son_indeks,
                    })
                    if simdiki is not None:
                        bas = simdiki
        return (pd.DataFrame(kayitlar)
                .sort_values(["ticker", "ilk_tarih"]).reset_index(drop=True))


def main() -> None:
    ayar = ayarlari_yukle()
    yol = tarihceyi_indir(ayar["uyelik_kaynak_url"], zorla="--yenile" in sys.argv)
    ev = EvrenTarihcesi(yol, ayar["baslangic"])

    # 1) Veri tazeliği
    gun = (pd.Timestamp(date.today()) - ev.son_tarih).days
    print(f"Üyelik verisi: {ev.df['date'].iloc[0].date()} -> {ev.son_tarih.date()} "
          f"({len(ev.df)} değişiklik satırı)")
    if gun > ayar["veri_tazelik_uyari_gun"]:
        print(f"  UYARI: Son kayıt {gun} gün önce. Sonraki endeks değişiklikleri eksik "
              f"olabilir (python src/evren.py --yenile ile güncellemeyi dene).")

    # 2) Survivorship bias'ın büyüklüğü
    araliklar = ev.uyelik_araliklari()
    tum = set(araliklar["ticker"])
    bugun = ev.uyeler(ev.son_tarih)
    bas = ev.uyeler(ev.baslangic)
    cikan = tum - bugun
    print(f"\n{ev.baslangic.date()} sonrası endekse en az bir gün girmiş hisse: {len(tum)}")
    print(f"  Son listede olan              : {len(bugun)}")
    print(f"  Aradan çıkmış (bias riski)    : {len(cikan)}  (%{100*len(cikan)/len(tum):.0f})")
    print(f"  Başlangıçta üye olup bugün yok: {len(bas - bugun)}")
    print(f"  Bugün üye olup başlangıçta yok: {len(bugun - bas)}  <- bugünkü listeyle test "
          f"etseydik bunları 'önceden bilmiş' olurduk")

    # 3) Nokta-zamanlı sorgu örnekleri
    print("\nNokta-zamanlı sorgu örnekleri:")
    for t in ("2016-01-04", "2020-03-23", str(ev.son_tarih.date())):
        print(f"  {t}: {len(ev.uyeler(t))} üye")
    ornek = sorted(cikan)[:12]
    print(f"\nÇıkanlardan örnekler: {', '.join(ornek)} ...")
    print("  Not: Bir kısmı gerçek çıkış (iflas, satın alınma), bir kısmı sadece sembol "
          "değişikliği (ör. ANTM -> ELV). Adım 2'de ayrıştırılacak.")

    araliklar.to_csv(ARALIK_DOSYASI, index=False)
    print(f"\nKaydedildi: {ARALIK_DOSYASI.relative_to(PROJE_KOKU)} ({len(araliklar)} dönem)")


if __name__ == "__main__":
    main()
