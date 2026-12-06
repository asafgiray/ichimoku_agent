"""
fon_veri.py — Faz 6, Adım 6.1b: TEFAS fon listesi (günlük anlık görüntü)

KAYNAK: TEFAS'ın herkese açık fon listesi uç noktası (fonGetiriBazliBilgiGetir). Sonda (6.1a) sunucudan
çalıştığını gösterdi: ~1.078 yatırım fonu; dönem getirileri (1a, 3a, 6a, 1y, yılbaşı, 3y, 5y), kategori,
risk değeri. Günde BİR istek atılır (siteye yük bindirmeyiz, bot korumasını zorlamayız).

GÜNLÜK KARARLILIK: Günün ilk isteği data/fon/anlik/YYYY-AA-GG.parquet olarak kaydedilir; o gün içindeki
bütün analizler bu dosyadan yapılır. Kaynak gün içinde değişse bile cevaplar değişmez.

FİYAT GEÇMİŞİ (fonFiyatBilgiGetir): yalnız SORULAN fon için, günde bir kez, istekler arası en az 2 sn.
İlk sondada bağlantı kesildi, ikinci sondada çalıştı (geçici sınırlama). Yine kesilirse zorlamayız:
rapor fiyat bölümünü "alınamadı" diye geçer, tavsiye dönem getirilerinden yine üretilir.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

KOK = Path(__file__).resolve().parent.parent
ANLIK_DIZIN = KOK / "data" / "fon" / "anlik"
LISTE_URL = "https://www.tefas.gov.tr/api/funds/fonGetiriBazliBilgiGetir"
FIYAT_URL = "https://www.tefas.gov.tr/api/funds/fonFiyatBilgiGetir"
FIYAT_DIZIN = KOK / "data" / "fon" / "fiyat"
ISTEK_ARASI_SN = 2.0
_son_istek = [0.0]
LISTE_GOVDE = {
    "dil": "TR", "fonTipi": "YAT", "kurucuKodu": None, "sfonTurKod": None, "fonTurAciklama": None,
    "islem": 1, "fonTurKod": None, "fonGrubu": None, "donemGetiri1a": "1", "donemGetiri3a": "1",
    "donemGetiri6a": "1", "donemGetiri1y": "1", "donemGetiriyb": "1", "donemGetiri3y": "1",
    "donemGetiri5y": "1", "basTarih": None, "bitTarih": None, "calismaTipi": 2, "getiriOrani": "1",
}
ALANLAR = {"fonKodu": "kod", "fonUnvan": "unvan", "fonTurAciklama": "kategori", "riskDegeri": "risk",
           "tefasDurum": "tefas", "getiri1a": "g1a", "getiri3a": "g3a", "getiri6a": "g6a", "getiri1y": "g1y",
           "getiriyb": "gyb", "getiri3y": "g3y", "getiri5y": "g5y"}
GETIRILER = ["g1a", "g3a", "g6a", "g1y", "gyb", "g3y", "g5y"]


class FonVeriHatasi(RuntimeError):
    pass


def _post(url: str, govde: dict) -> dict:
    bekle = ISTEK_ARASI_SN - (time.monotonic() - _son_istek[0])
    if bekle > 0:
        time.sleep(bekle)                                     # TEFAS'a nazik ol: istekler arası >= 2 sn
    req = urllib.request.Request(url, data=json.dumps(govde).encode(), method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "ichimoku-agent/1.0 (kisisel analiz; dusuk frekans)"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    finally:
        _son_istek[0] = time.monotonic()


def _tefas_fiyat_getir(kod: str, ay: int = 12) -> list[dict]:
    try:
        govde = _post(FIYAT_URL, {"fonKodu": kod, "dil": "TR", "periyod": ay})
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
        raise FonVeriHatasi(f"{kod} fiyat geçmişi alınamadı: {e}") from e
    return (govde.get("resultList") if isinstance(govde, dict) else None) or []


def _tefas_getir() -> list[dict]:
    try:
        govde = _post(LISTE_URL, LISTE_GOVDE)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
        raise FonVeriHatasi(f"TEFAS fon listesi alınamadı: {e}") from e
    satirlar = govde.get("resultList") if isinstance(govde, dict) else None
    if not satirlar:
        raise FonVeriHatasi("TEFAS boş liste döndürdü")
    return satirlar


def normallestir(satirlar: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(satirlar).rename(columns=ALANLAR)
    for c in ALANLAR.values():
        if c not in df:
            df[c] = None
    df = df[list(ALANLAR.values())].copy()
    df["kod"] = df["kod"].astype(str).str.strip().str.upper()
    df["kategori"] = df["kategori"].fillna("Diğer").astype(str).str.strip()
    df["risk"] = pd.to_numeric(df["risk"], errors="coerce").astype("Int64")
    for c in GETIRILER:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["tefas"] = df["tefas"].fillna(False).astype(bool)
    return df.drop_duplicates("kod").sort_values("kod").reset_index(drop=True)


class FonVeri:
    def __init__(self, dizin: Path = ANLIK_DIZIN, getir: Callable[[], list[dict]] = _tefas_getir,
                 bugun: Callable[[], date] = date.today, fiyat_getir: Callable[[str], list[dict]] = _tefas_fiyat_getir,
                 fiyat_dizin: Path | None = None):
        self.dizin, self.getir, self.bugun = Path(dizin), getir, bugun
        self.fiyat_getir = fiyat_getir
        self.fiyat_dizin = Path(fiyat_dizin) if fiyat_dizin else (Path(dizin).parent / "fiyat")

    def fiyat_gecmisi(self, kod: str, gun: date | None = None) -> pd.DataFrame | None:
        """Son ~1 yılın günlük fiyatları (date, fiyat). Günde bir kez çekilir; alınamazsa None."""
        kod, gun = kod.upper(), gun or self.bugun()
        yol = self.fiyat_dizin / f"{kod}_{gun.isoformat()}.parquet"
        if yol.exists():
            return pd.read_parquet(yol)
        try:
            satirlar = self.fiyat_getir(kod)
        except FonVeriHatasi:
            return None
        if not satirlar:
            return None
        f = pd.DataFrame(satirlar)
        f = pd.DataFrame({"date": pd.to_datetime(f["tarih"]), "fiyat": pd.to_numeric(f["fiyat"], errors="coerce")})
        f = f.dropna().drop_duplicates("date").sort_values("date").reset_index(drop=True)
        self.fiyat_dizin.mkdir(parents=True, exist_ok=True)
        for eski in self.fiyat_dizin.glob(f"{kod}_*.parquet"):
            eski.unlink()                                       # fon başına yalnız en güncel gün saklanır
        f.to_parquet(yol, index=False)
        return f

    def anlik(self, gun: date | None = None) -> tuple[str, pd.DataFrame]:
        """(veri günü, fon tablosu). Günün dosyası varsa onu okur; yoksa TEFAS'tan bir kez çeker.
        Ağ hatasında en son kaydedilen günü döndürür (tarihi mesajda görünür)."""
        gun = gun or self.bugun()
        yol = self.dizin / f"{gun.isoformat()}.parquet"
        if yol.exists():
            return gun.isoformat(), pd.read_parquet(yol)
        try:
            df = normallestir(self.getir())
        except FonVeriHatasi:
            onceki = sorted(self.dizin.glob("*.parquet")) if self.dizin.exists() else []
            if not onceki:
                raise
            return onceki[-1].stem, pd.read_parquet(onceki[-1])
        self.dizin.mkdir(parents=True, exist_ok=True)
        df.to_parquet(yol, index=False)
        return gun.isoformat(), df
