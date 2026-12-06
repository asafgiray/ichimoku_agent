"""
hisse_veri.py — Faz 6, Adım 6.2: ABD hisse verisi (Alpaca) + güncel S&P 500 listesi, günlük önbellekli

GÜNLÜK KARARLILIK (docs/faz6_tasarim.md §2)
  Hisse tavsiyesi yalnız TAMAMLANMIŞ seans kapanışlarıyla hesaplanır. "Veri kesimi":
      New York saatiyle 17:30'dan (config [zamanlama] sinyal_calisma_et) sonra -> bugünkü seans,
      öncesinde -> bir önceki takvim günü (o güne kadarki son seans).
  17:30 ET = TSİ 00:30 (yaz) / 01:30 (kış). Yani Türkiye'de bir takvim günü içinde veri günü
  DEĞİŞMEZ; seans açıkken yarım kalmış günlük bar asla kullanılmaz.

VERİ
  Panel : güncel S&P 500 üyeleri + SPY, ~400 takvim günü (≈275 seans), bölünme+temettü düzeltmeli
          (Adjustment.ALL; göstergeler için doğru seri). Kesim başına BİR KEZ çekilir:
          data/hisse/panel/YYYY-AA-GG.parquet (yalnız en yenisi tutulur).
  Tek   : panelde olmayan sembol (ETF, küçük şirket) -> data/hisse/tek/SEMBOL_YYYY-AA-GG.parquet
  Liste : fja05680/sp500 açık veri setinin son satırı (config [evren] uyelik_kaynak_url),
          haftada bir yenilenir: data/hisse/sp500.csv. Ağ yoksa eldeki liste kullanılır.
  Ağ hatasında son kaydedilen panel kullanılır ve raporda 'bayat' diye işaretlenir.

Tüm ağ erişimi enjekte edilebilir fonksiyonlardan geçer -> testler internetsiz çalışır.
"""
from __future__ import annotations

import io
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

KOK = Path(__file__).resolve().parent.parent
DIZIN = KOK / "data" / "hisse"
ET = ZoneInfo("America/New_York")
TSI = ZoneInfo("Europe/Istanbul")
KESIM_ET = (17, 30)
GECMIS_GUN = 400
GRUP = 100
LISTE_YENILEME_GUN = 7
SUTUNLAR = ["sembol", "date", "open", "high", "low", "close", "volume"]


class HisseVeriHatasi(RuntimeError):
    pass


def veri_kesimi(simdi: datetime) -> date:
    """O an kullanılabilecek son TAMAMLANMIŞ günün takvim tarihi (NY). Saf dilimsiz zaman TSİ sayılır."""
    if simdi.tzinfo is None:
        simdi = simdi.replace(tzinfo=TSI)
    ny = simdi.astimezone(ET)
    return ny.date() if (ny.hour, ny.minute) >= KESIM_ET else ny.date() - timedelta(days=1)


# ----------------------------------------------------------------------------- gerçek ağ erişimi
def _uyelik_url() -> str:
    import tomllib
    with open(KOK / "config" / "proje_ayarlari.toml", "rb") as f:
        return tomllib.load(f)["evren"]["uyelik_kaynak_url"]


def _http_metin(url: str) -> str:
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ichimoku-agent/1.0"}),
                                timeout=60) as r:
        return r.read().decode("utf-8")


def _alpaca_bar_getir(semboller: list[str], bas: date, bit: datetime) -> pd.DataFrame:
    """Günlük barlar, bölünme+temettü düzeltmeli. Dönüş: SUTUNLAR. Bilinmeyen sembol sessizce eksik kalır."""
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
    df = c.get_stock_bars(StockBarsRequest(symbol_or_symbols=semboller, timeframe=TimeFrame.Day,
                                           start=pd.Timestamp(bas), end=bit, adjustment=Adjustment.ALL,
                                           feed=DataFeed(akis))).df
    if df.empty:
        return pd.DataFrame(columns=SUTUNLAR)
    df = df.reset_index().rename(columns={"symbol": "sembol"})
    df["date"] = (pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert(ET).dt.tz_localize(None).dt.normalize())
    return df[SUTUNLAR]


def _alpaca_anlik_getir(semboller: list[str]) -> dict[str, dict]:
    """Gün içi son fiyat (IEX akışı: ücretsiz planda gerçek zamanlı; tek borsa, SIP'ten biraz farklı olabilir).
    Dönüş: {sembol: {"fiyat", "zaman" (ISO, UTC), "onceki_kapanis"}}."""
    import os

    from alpaca.data.enums import DataFeed
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockSnapshotRequest
    from dotenv import load_dotenv
    load_dotenv(KOK / ".env")
    c = StockHistoricalDataClient(os.getenv("ALPACA_API_KEY", "").strip(), os.getenv("ALPACA_SECRET_KEY", "").strip())
    out = {}
    for s, sn in c.get_stock_snapshot(StockSnapshotRequest(symbol_or_symbols=semboller, feed=DataFeed.IEX)).items():
        if sn is None or sn.latest_trade is None or sn.previous_daily_bar is None:
            continue
        out[s] = {"fiyat": float(sn.latest_trade.price), "zaman": sn.latest_trade.timestamp.isoformat(),
                  "onceki_kapanis": float(sn.previous_daily_bar.close)}
    return out


def seans_acik(simdi: datetime) -> bool:
    """NY saatiyle hafta içi 09:30–16:00 (resmî tatiller ayrıca son işlem zamanından anlaşılır)."""
    if simdi.tzinfo is None:
        simdi = simdi.replace(tzinfo=TSI)
    ny = simdi.astimezone(ET)
    return ny.weekday() < 5 and (9, 30) <= (ny.hour, ny.minute) < (16, 0)


# ----------------------------------------------------------------------------- önbellekli erişim
class HisseVeri:
    def __init__(self, dizin: Path | str = DIZIN,
                 bar_getir: Callable[[list[str], date, datetime], pd.DataFrame] = _alpaca_bar_getir,
                 metin_getir: Callable[[str], str] = _http_metin,
                 uyelik_url: Callable[[], str] = _uyelik_url,
                 simdi: Callable[[], datetime] = datetime.now, bekleme_sn: float = 0.5,
                 anlik_getir: Callable[[list[str]], dict] | None = None):
        self.dizin = Path(dizin)
        self.anlik_getir = anlik_getir or _alpaca_anlik_getir
        self.bar_getir, self.metin_getir, self.uyelik_url = bar_getir, metin_getir, uyelik_url
        self.simdi, self.bekleme = simdi, bekleme_sn
        for alt in ("panel", "tek"):
            (self.dizin / alt).mkdir(parents=True, exist_ok=True)
        self._panel: tuple[date, pd.DataFrame, bool] | None = None

    # -- S&P 500 listesi
    def uyeler(self) -> tuple[list[str], str]:
        """(semboller, listenin tarihi). Haftada bir yenilenir; ağ yoksa eldeki liste."""
        yol = self.dizin / "sp500.csv"
        bugun = self.simdi().date()
        if yol.exists():
            eski = pd.read_csv(yol)
            yas = (bugun - date.fromisoformat(str(eski["indirme"].iloc[0]))).days
            if yas < LISTE_YENILEME_GUN:
                return eski["sembol"].tolist(), str(eski["liste_tarihi"].iloc[0])
        try:
            t = pd.read_csv(io.StringIO(self.metin_getir(self.uyelik_url())))
            son = t.sort_values("date").iloc[-1]
            semboller = sorted({s.strip() for s in str(son["tickers"]).split(",") if s.strip()})
            if len(semboller) < 400:
                raise HisseVeriHatasi(f"S&P 500 listesi şüpheli ({len(semboller)} sembol)")
            pd.DataFrame({"sembol": semboller, "liste_tarihi": son["date"], "indirme": bugun.isoformat()}
                         ).to_csv(yol, index=False)
            return semboller, str(son["date"])
        except Exception as e:
            if yol.exists():
                eski = pd.read_csv(yol)
                return eski["sembol"].tolist(), str(eski["liste_tarihi"].iloc[0])
            raise HisseVeriHatasi(f"S&P 500 listesi alınamadı ({type(e).__name__}); internet bağlantısını kontrol et")

    # -- çekim
    def _sinir(self, kesim: date) -> tuple[date, datetime]:
        bas = kesim - timedelta(days=GECMIS_GUN)
        bit = datetime.combine(kesim + timedelta(days=1), datetime.min.time(), ET)
        simdi = self.simdi()
        simdi = (simdi.replace(tzinfo=TSI) if simdi.tzinfo is None else simdi).astimezone(ET)
        return bas, min(bit, simdi - timedelta(minutes=20))       # ücretsiz SIP: son 15 dk sorgulanamaz

    def _temizle(self, df: pd.DataFrame, kesim: date) -> pd.DataFrame:
        df = df[SUTUNLAR].copy()
        df["date"] = pd.to_datetime(df["date"])
        df = df[df["date"] <= pd.Timestamp(kesim)]                 # yarım gün barı asla girmesin
        return df.drop_duplicates(["sembol", "date"]).sort_values(["sembol", "date"]).reset_index(drop=True)

    def _grup_getir(self, semboller: list[str], bas: date, bit: datetime) -> pd.DataFrame:
        """Grubu tek istekte çeker. API tek bir hatalı sembol yüzünden grubu reddederse ikiye bölüp
        yeniden dener (hatalı sembol atlanır). Ağ hatası (OSError) bölünmez, doğrudan yukarı çıkar."""
        try:
            return self.bar_getir(semboller, bas, bit)
        except OSError:
            raise
        except Exception:
            if len(semboller) == 1:
                return pd.DataFrame(columns=SUTUNLAR)
            orta = len(semboller) // 2
            return pd.concat([self._grup_getir(semboller[:orta], bas, bit),
                              self._grup_getir(semboller[orta:], bas, bit)], ignore_index=True)

    def panel(self) -> tuple[date, pd.DataFrame, bool]:
        """(kesim, panel, bayat). Kesim başına bir kez ağdan; aynı kesimde bellek/disk."""
        kesim = veri_kesimi(self.simdi())
        if self._panel and self._panel[0] == kesim:
            return self._panel
        yol = self.dizin / "panel" / f"{kesim.isoformat()}.parquet"
        if yol.exists():
            self._panel = (kesim, pd.read_parquet(yol), False)
            return self._panel
        try:
            semboller, _ = self.uyeler()
            semboller = sorted(set(semboller) | {"SPY"})
            bas, bit = self._sinir(kesim)
            parcalar = []
            for i in range(0, len(semboller), GRUP):
                if i:
                    time.sleep(self.bekleme)
                parcalar.append(self._grup_getir(semboller[i:i + GRUP], bas, bit))
            df = self._temizle(pd.concat(parcalar, ignore_index=True), kesim)
            if df.empty or "SPY" not in set(df["sembol"]):
                raise HisseVeriHatasi("Alpaca boş veri döndürdü")
            df.to_parquet(yol, index=False)
            for eski in (self.dizin / "panel").glob("*.parquet"):
                if eski != yol:
                    eski.unlink()
            self._panel = (kesim, df, False)
        except Exception as e:
            eldeki = sorted((self.dizin / "panel").glob("*.parquet"))
            if not eldeki:
                raise HisseVeriHatasi(f"Hisse verisi alınamadı ({type(e).__name__}: {e})") from e
            self._panel = (kesim, pd.read_parquet(eldeki[-1]), True)  # bellekte tut: her soruda yeniden denemesin
        return self._panel

    def seri(self, sembol: str) -> tuple[pd.DataFrame, bool]:
        """Tek sembolün barları (date sıralı) ve bayat bayrağı. Bulunamazsa boş tablo."""
        sembol = sembol.upper()
        kesim, p, bayat = self.panel()
        s = p[p["sembol"] == sembol]
        if len(s):
            return s.reset_index(drop=True), bayat
        yol = self.dizin / "tek" / f"{sembol}_{kesim.isoformat()}.parquet"
        if yol.exists():
            return pd.read_parquet(yol), False
        try:
            bas, bit = self._sinir(kesim)
            df = self._temizle(self.bar_getir([sembol], bas, bit), kesim)
        except Exception:
            eldeki = sorted((self.dizin / "tek").glob(f"{sembol}_*.parquet"))
            return (pd.read_parquet(eldeki[-1]), True) if eldeki else (pd.DataFrame(columns=SUTUNLAR), False)
        if len(df):
            df.to_parquet(yol, index=False)
            for eski in (self.dizin / "tek").glob(f"{sembol}_*.parquet"):
                if eski != yol:
                    eski.unlink()
        return df, False


if __name__ == "__main__":
    # Sunucuda bağlantı denemesi:  python src/hisse_veri.py [SEMBOL ...]
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from types import SimpleNamespace

    from hisse_komutlari import k_analiz
    hv = HisseVeri()
    semboller, liste_tarihi = hv.uyeler()
    print(f"S&P 500 listesi: {len(semboller)} sembol (kaynak tarihi {liste_tarihi})")
    t0 = time.time()
    kesim, p, bayat = hv.panel()
    print(f"Panel: kesim {kesim} · {p['sembol'].nunique()} sembol · {len(p)} bar · son gün {p['date'].max():%Y-%m-%d}"
          f" · {time.time() - t0:.0f} sn" + (" · BAYAT" if bayat else ""))
    eksik = sorted(set(semboller) - set(p["sembol"]))
    if eksik:
        print(f"Veri gelmeyen {len(eksik)} sembol: {', '.join(eksik[:20])}")
    bot = SimpleNamespace(simdi=datetime.now, hisse_veri=hv)
    for s in (sys.argv[1:] or ["AAPL"]):
        print("\n" + k_analiz(bot, [s]))

