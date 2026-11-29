"""
piyasa.py — Faz 5, Adım 5.3: ETF fiyatı (Alpaca) + USD/TRY (TCMB), önbellekli (docs/faz5_tasarim.md §7)

KAYNAKLAR
  USD/TRY : TCMB gösterge kuru, döviz SATIŞ (ForexSelling). Anahtar gerekmez.
            Bugün : https://www.tcmb.gov.tr/kurlar/today.xml
            Geçmiş: https://www.tcmb.gov.tr/kurlar/YYYYAA/GGAAYYYY.xml  (hafta sonu/tatil yok -> geriye git)
            Bu kur PLANLAMA içindir; alım kaydında Midas'ın gerçekleşen kuru kullanılır (defter.alim_kaydet).
  ETF     : Alpaca günlük bar, HAM fiyat (Midas'ta gördüğün fiyat). Temettü nakit olarak USD'ye düşer.
            Ücretsiz planda SIP verisinin son 15 dakikası sorgulanamaz -> bitiş = şimdi - 20 dk.

ÖNBELLEK: data/piyasa/kurlar.csv, data/piyasa/fiyatlar.csv. Ağ yoksa son bilinen değer kullanılır ve
'bayat' olarak işaretlenir (rapor ve bildirimlerde gösterilir). Hiçbir veri yoksa açık hata.

Tüm ağ erişimi enjekte edilebilir fonksiyonlardan geçer -> testler internetsiz çalışır.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

KOK = Path(__file__).resolve().parent.parent
ONBELLEK = KOK / "data" / "piyasa"
TCMB_BUGUN = "https://www.tcmb.gov.tr/kurlar/today.xml"
GERIYE_GUN = 7                     # tatil/hafta sonu için en fazla bu kadar gün geriye bakılır
BAYAT_GUN = 4                      # bu kadar günden eski değer 'bayat' sayılır (uzun bayram tatilini kapsar)


@dataclass
class Deger:
    tarih: date
    deger: float
    kaynak: str
    bayat: bool = False


class PiyasaHatasi(RuntimeError):
    pass


# ----------------------------------------------------------------------------- TCMB
def tcmb_url(g: date) -> str:
    return f"https://www.tcmb.gov.tr/kurlar/{g:%Y%m}/{g:%d%m%Y}.xml"


def tcmb_coz(xml_metni: str, kod: str = "USD") -> tuple[date, float, float]:
    """TCMB XML -> (bülten tarihi, döviz alış, döviz satış)."""
    kok = ET.fromstring(xml_metni)
    tarih = datetime.strptime(kok.attrib["Tarih"], "%d.%m.%Y").date()
    for c in kok.iter("Currency"):
        if c.attrib.get("Kod") == kod or c.attrib.get("CurrencyCode") == kod:
            birim = float(c.findtext("Unit") or 1)
            alis = float(c.findtext("ForexBuying")) / birim
            satis = float(c.findtext("ForexSelling")) / birim
            return tarih, alis, satis
    raise PiyasaHatasi(f"TCMB bülteninde {kod} yok")


def _http_getir(url: str) -> str | None:
    """Gerçek ağ erişimi (404/bağlantı hatasında None)."""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ichimoku-agent"}),
                                    timeout=15) as r:
            return r.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


# ----------------------------------------------------------------------------- Alpaca
def _alpaca_getir(sembol: str, bas: date, bit: datetime) -> pd.DataFrame:
    """Gerçek Alpaca isteği: günlük HAM kapanış (date, close)."""
    import os
    import tomllib

    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    from dotenv import load_dotenv
    load_dotenv(KOK / ".env")
    with open(KOK / "config" / "proje_ayarlari.toml", "rb") as f:
        akis = tomllib.load(f).get("veri", {}).get("akis", "sip")
    c = StockHistoricalDataClient(os.getenv("ALPACA_API_KEY", "").strip(), os.getenv("ALPACA_SECRET_KEY", "").strip())
    df = c.get_stock_bars(StockBarsRequest(symbol_or_symbols=sembol, timeframe=TimeFrame.Day, start=pd.Timestamp(bas),
                                           end=bit, adjustment=Adjustment.RAW, feed=DataFeed(akis))).df
    if df.empty:
        return pd.DataFrame(columns=["date", "close"])
    df = df.reset_index()
    df["date"] = (pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/New_York")
                  .dt.tz_localize(None).dt.normalize().dt.date)
    return df[["date", "close"]]


# ----------------------------------------------------------------------------- önbellekli erişim
class Piyasa:
    def __init__(self, dizin: Path = ONBELLEK, http_getir: Callable[[str], str | None] = _http_getir,
                 fiyat_getir: Callable[[str, date, datetime], pd.DataFrame] = _alpaca_getir,
                 bugun: Callable[[], date] = date.today):
        self.dizin, self.http_getir, self.fiyat_getir, self.bugun = Path(dizin), http_getir, fiyat_getir, bugun
        self.dizin.mkdir(parents=True, exist_ok=True)
        self.kur_dosya, self.fiyat_dosya = self.dizin / "kurlar.csv", self.dizin / "fiyatlar.csv"

    # -- önbellek
    def _kurlar(self) -> pd.DataFrame:
        if self.kur_dosya.exists():
            k = pd.read_csv(self.kur_dosya, parse_dates=["tarih"])
            k["tarih"] = k["tarih"].dt.date
            return k
        return pd.DataFrame(columns=["tarih", "alis", "satis"])

    def _kur_yaz(self, tarih: date, alis: float, satis: float) -> None:
        k = self._kurlar()
        k = pd.concat([k[k["tarih"] != tarih], pd.DataFrame([{"tarih": tarih, "alis": alis, "satis": satis}])])
        k.sort_values("tarih").to_csv(self.kur_dosya, index=False)

    def _fiyatlar(self) -> pd.DataFrame:
        if self.fiyat_dosya.exists():
            f = pd.read_csv(self.fiyat_dosya, parse_dates=["date"])
            f["date"] = f["date"].dt.date
            return f
        return pd.DataFrame(columns=["sembol", "date", "close"])

    def _fiyat_yaz(self, sembol: str, yeni: pd.DataFrame) -> None:
        f = self._fiyatlar()
        yeni = yeni.assign(sembol=sembol)[["sembol", "date", "close"]]
        f = pd.concat([f, yeni]).drop_duplicates(["sembol", "date"], keep="last")
        f.sort_values(["sembol", "date"]).to_csv(self.fiyat_dosya, index=False)

    def _bayat_mi(self, t: date) -> bool:
        return (self.bugun() - t).days > BAYAT_GUN

    # -- kur
    def kur(self, tarih: date | None = None) -> Deger:
        """USD/TRY döviz satış. tarih=None -> en güncel bülten. Tatil/hafta sonunda önceki iş günü."""
        k = self._kurlar()
        hedef = tarih or self.bugun()

        def bul(g: date):
            satir = k[k["tarih"] == g]
            return float(satir["satis"].iloc[0]) if len(satir) else None

        if tarih is None:
            v = bul(hedef)
            if v is not None:
                return Deger(hedef, v, "onbellek")
            metin = self.http_getir(TCMB_BUGUN)
            if metin:
                t, alis, satis = tcmb_coz(metin)
                self._kur_yaz(t, alis, satis)
                return Deger(t, satis, "tcmb", self._bayat_mi(t))
        else:
            for i in range(GERIYE_GUN + 1):                 # her gün: önce önbellek, sonra o günün bülteni
                g = hedef - timedelta(days=i)
                v = bul(g)
                if v is not None:
                    return Deger(g, v, "onbellek", (hedef - g).days > BAYAT_GUN)
                metin = self.http_getir(tcmb_url(g))
                if metin:
                    t, alis, satis = tcmb_coz(metin)
                    self._kur_yaz(t, alis, satis)
                    return Deger(t, satis, "tcmb", (hedef - t).days > BAYAT_GUN)
        onceki = k[k["tarih"] <= hedef]
        if len(onceki):                                     # ağ yok: son bilinen değer, BAYAT
            s = onceki.sort_values("tarih").iloc[-1]
            return Deger(s["tarih"], float(s["satis"]), "onbellek", True)
        raise PiyasaHatasi(f"USD/TRY kuru alınamadı ({hedef}); internet bağlantısını kontrol et")

    # -- fiyat
    def fiyat_gecmisi(self, sembol: str, bas: date) -> pd.DataFrame:
        """bas'tan bugüne günlük ham kapanışlar (önbellek + eksik kısım ağdan)."""
        f = self._fiyatlar()
        f = f[f["sembol"] == sembol]
        son = max(f["date"]) if len(f) else None
        istek_bas = bas if son is None or bas < min(f["date"]) else son + timedelta(days=1)
        if istek_bas <= self.bugun():
            try:
                bit = datetime.now(timezone.utc) - timedelta(minutes=20)
                yeni = self.fiyat_getir(sembol, istek_bas, bit)
                if len(yeni):
                    self._fiyat_yaz(sembol, yeni)
                    f = self._fiyatlar()
                    f = f[f["sembol"] == sembol]
            except Exception:                                           # ağ/anahtar hatası: önbellekle devam
                pass
        return f[f["date"] >= bas].sort_values("date").reset_index(drop=True)

    def fiyat(self, sembol: str) -> Deger:
        onceki = self._fiyatlar()
        onceki = onceki[onceki["sembol"] == sembol]
        bas = max(onceki["date"]) if len(onceki) else self.bugun() - timedelta(days=10)
        g = self.fiyat_gecmisi(sembol, bas)                 # yalnız son bilinen günden sonrası istenir
        if not len(g):
            f = self._fiyatlar()
            f = f[f["sembol"] == sembol]
            if not len(f):
                raise PiyasaHatasi(f"{sembol} fiyatı alınamadı; .env Alpaca anahtarlarını ve interneti kontrol et")
            g = f.sort_values("date")
        s = g.iloc[-1]
        return Deger(s["date"], float(s["close"]), "alpaca", self._bayat_mi(s["date"]))

    def zirve(self, sembol: str, bas: date) -> float | None:
        """bas'tan (ilk alım) bu yana en yüksek kapanış — düşüş bildirimi için."""
        g = self.fiyat_gecmisi(sembol, bas)
        return float(g["close"].max()) if len(g) else None


# ----------------------------------------------------------------------------- değerleme
def degerle(bakiye: dict, kur: float, fiyat: float) -> dict:
    """Defter bakiyesi + kur + fiyat -> kovaların TL/USD değeri ve çekirdek kâr/zararı (saf fonksiyon)."""
    cek_usd = bakiye["cekirdek_adet"] * fiyat
    cek_tl = cek_usd * kur
    return {
        "tampon_tl": bakiye["tampon_tl"], "bekleyen_tl": bakiye["bekleyen_tl"],
        "usd_nakit": bakiye["usd_nakit"], "usd_nakit_tl": bakiye["usd_nakit"] * kur,
        "cekirdek_usd": cek_usd, "cekirdek_tl": cek_tl,
        "cekirdek_kar_usd": cek_usd - bakiye["cekirdek_maliyet_usd"],
        "cekirdek_kar_tl": cek_tl - bakiye["cekirdek_maliyet_tl"],
        "toplam_tl": bakiye["tampon_tl"] + bakiye["bekleyen_tl"] + bakiye["usd_nakit"] * kur + cek_tl,
    }


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from kovalar import parametreler
    etf = parametreler()["cekirdek_etf"]
    p = Piyasa()
    k = p.kur()
    print(f"USD/TRY (TCMB döviz satış): {k.deger:.4f}  [{k.tarih}, {k.kaynak}{', BAYAT' if k.bayat else ''}]")
    f = p.fiyat(etf)
    print(f"{etf} son kapanış: {f.deger:.2f} $  [{f.tarih}{', BAYAT' if f.bayat else ''}]  ≈ {f.deger * k.deger:,.0f} TL")
