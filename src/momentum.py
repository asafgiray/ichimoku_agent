"""
momentum.py — Plan B (ADR-024): 12-1 kesitsel momentum sıralaması ve işlem yolları

Tasarım: docs/plan_b_momentum.md (kullanıcı onayı 2026-11-29). Buradaki her kural o belgeye bağlıdır.

12-1 MOMENTUM (t günü kapanışında bilinir):
    mom(t) = kapanış(t-21) / kapanış(t-252) - 1        (düzeltilmiş kapanış; son ~1 ay hariç)
    İlk geçerli bar: 252 (0 tabanlı) -> en az 253 bar geçmiş.

OYNAKLIK AYARLI SKOR (Tur 7, skor = "mom_vol"):
    sigma(t) = std( günlük getiri r(t-251) .. r(t-21) )   (231 getiri = momentum penceresiyle aynı)
    skor(t)  = mom(t) / sigma(t)
    skor = "mom" (varsayılan, Tur 6): skor = mom.

REJİM FİLTRESİ (Tur 8, rejim = "spy_sma200"):
    karar_tarihi'nde SPY kapanışı <= SPY SMA200 ise o ay YENİ GİRİŞ YOK (sinyal ve portföy düzeyi).
    Eldeki işlemler etkilenmez: sıralar tampon çıkışı için her ay hesaplanmaya devam eder.
    SMA200 henüz yoksa (ilk 199 bar) filtre uygulanmaz (bilinmiyor != ayı piyasası; Tur 2 ile aynı).

SIRALAMA: Her ay, karar_tarihi'nde o ayın evrenindeki (aylik_evren) hisseler skora göre büyükten
küçüğe sıralanır (1 = en güçlü). Skoru olmayan hisse sıralanmaz.

İŞLEM YOLU (bir hissenin m ayında girişi):
    giriş   : gecerli_bas(m) açılışı
    stop    : giriş x (1 - felaket_stop)          gün içi; açılış stop altındaysa açılıştan (gap)
              felaket_stop = 0 -> STOP YOK (Tur 9): çıkış yalnız tampon / pencere / dönem / veri sonu
    tampon  : sonraki ilk j ayında sıra > cikis_sira (veya sıralanmamış / evren dışı) ->
              karar_tarihi(j)'den sonraki ilk seansın açılışında çık
    pencere : kullanım penceresi (S&P üyeliği + temiz veri) biterse o günün kapanışında çık
    veri    : seri biterse son kapanıştan çık ('veri_sonu')
    dönem   : veri dönem kesiminde (ör. IS sonu) bitiyorsa son kapanıştan çık ('donem_sonu', ADR-027)
    Aynı gün: stop önce (gün içi), tampon çıkışı açılışta olduğu için o günün stop'u aranmaz.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

VARSAYILAN = {"geri_bakis": 252, "atla": 21, "giris_sira": 30, "cikis_sira": 60,
              "felaket_stop": 0.15, "nominal_usd": 300.0, "portfoy_slot": 3, "sermaye_usd": 900.0,
              "rastgele_cekilis": 20, "duyarlilik_komisyon_usd": 0.35, "skor": "mom",
              "rejim": "yok"}


def parametreler() -> dict:
    import tomllib
    from pathlib import Path
    with open(Path(__file__).resolve().parent.parent / "config" / "proje_ayarlari.toml", "rb") as f:
        return {**VARSAYILAN, **tomllib.load(f).get("momentum", {})}


def momentum_12_1(fiyat: pd.DataFrame, p: dict = VARSAYILAN) -> pd.Series:
    """(kimlik, date) sıralı panel -> mom serisi (aynı indeks). Her kimlik ayrı; yalnız pozitif kaydırma."""
    g = fiyat.groupby("kimlik", sort=False)["close"]
    return g.shift(p["atla"]) / g.shift(p["geri_bakis"]) - 1


def oynaklik(fiyat: pd.DataFrame, p: dict = VARSAYILAN) -> pd.Series:
    """Momentum penceresindeki günlük getirilerin standart sapması (t-251..t-21), t'de bilinir."""
    pencere = p["geri_bakis"] - p["atla"]                       # 231 getiri
    r = fiyat.groupby("kimlik", sort=False)["close"].pct_change()
    s = r.groupby(fiyat["kimlik"], sort=False).transform(lambda x: x.rolling(pencere, min_periods=pencere).std())
    return s.groupby(fiyat["kimlik"], sort=False).shift(p["atla"])


def skor_hesapla(fiyat: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """mom, vol ve sıralama skoru (aynı indeks)."""
    mom = momentum_12_1(fiyat, p)
    tur = p.get("skor", "mom")
    if tur == "mom":
        return pd.DataFrame({"mom": mom, "vol": np.nan, "skor": mom})
    if tur == "mom_vol":
        vol = oynaklik(fiyat, p)
        return pd.DataFrame({"mom": mom, "vol": vol, "skor": mom / vol})
    raise ValueError(f"Bilinmeyen skor: {tur} (tanımlı: mom, mom_vol)")


def aylik_siralar(fiyat: pd.DataFrame, evren: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    evren: aylik_evren (ay, karar_tarihi, gecerli_bas, kimlik).
    Dönüş: ay, karar_tarihi, gecerli_bas, kimlik, mom, vol, skor, sira (yalnız skoru olanlar).
    """
    f = fiyat.sort_values(["kimlik", "date"]).reset_index(drop=True)
    f[["mom", "vol", "skor"]] = skor_hesapla(f, p)
    m = evren[["ay", "karar_tarihi", "gecerli_bas", "kimlik"]].merge(
        f[["kimlik", "date", "mom", "vol", "skor"]], left_on=["kimlik", "karar_tarihi"],
        right_on=["kimlik", "date"], how="left").drop(columns="date")
    m = m[np.isfinite(m["skor"])].copy()
    m["sira"] = m.groupby("ay")["skor"].rank(ascending=False, method="first").astype(int)
    return m.sort_values(["ay", "sira"]).reset_index(drop=True)


def kapali_aylar(spy: pd.DataFrame, takvim: pd.DataFrame, p: dict = VARSAYILAN) -> set[str]:
    """rejim = 'spy_sma200': karar_tarihi kapanışında SPY <= SMA200 olan aylar (yeni giriş yok)."""
    tur = p.get("rejim", "yok")
    if tur == "yok":
        return set()
    if tur != "spy_sma200":
        raise ValueError(f"Bilinmeyen rejim: {tur} (tanımlı: yok, spy_sma200)")
    s = spy.sort_values("date").set_index("date")["close"]
    sma = s.rolling(200, min_periods=200).mean()
    kapali = set()
    for r in takvim.itertuples():
        t = pd.Timestamp(r.karar_tarihi)
        if t in s.index and pd.notna(sma.get(t)) and s[t] <= sma[t]:
            kapali.add(r.ay)
    return kapali


class IslemMotoru:
    """
    Kimlik başına günlük dizileri tutar; bir (kimlik, ay) girişinin işlem yolunu hesaplar.
    fiyat: (kimlik, date, open, low, close) düzeltilmiş. pencereler: (kimlik, kullan_bas, kullan_son).
    takvim: ay, karar_tarihi, gecerli_bas (tüm aylar; siralar boş olsa bile).
    donem_kesim: True ise veri dönem sonunda kesilmiştir -> açık işlem 'donem_sonu' olarak kapatılır.
    """

    def __init__(self, fiyat: pd.DataFrame, siralar: pd.DataFrame, pencereler: pd.DataFrame,
                 p: dict, takvim: pd.DataFrame | None = None, donem_kesim: bool = False):
        self.p, self.donem_kesim = p, donem_kesim
        self.d = {}
        for k, g in fiyat.sort_values(["kimlik", "date"]).groupby("kimlik", sort=False):
            self.d[k] = {"date": g["date"].to_numpy("datetime64[ns]"), "open": g["open"].to_numpy(float),
                         "low": g["low"].to_numpy(float), "close": g["close"].to_numpy(float)}
        if takvim is None:
            takvim = siralar[["ay", "karar_tarihi", "gecerli_bas"]]
        t = takvim.drop_duplicates("ay").sort_values("ay").reset_index(drop=True)
        self.ay_listesi = list(t["ay"])
        self.ay_no = {a: i for i, a in enumerate(self.ay_listesi)}
        self.karar = t["karar_tarihi"].to_numpy("datetime64[ns]")
        self.gecerli = t["gecerli_bas"].to_numpy("datetime64[ns]")
        self.sira = {(r.ay, r.kimlik): r.sira for r in siralar.itertuples()}
        self.pencere = {k: list(zip(w["kullan_bas"].to_numpy("datetime64[ns]"),
                                    w["kullan_son"].to_numpy("datetime64[ns]")))
                        for k, w in pencereler.groupby("kimlik")}
        self._onbellek = {}
        self.giris_kapali: set[str] = set()     # rejim filtresinin yeni girişi kapattığı aylar

    # ---- yardımcılar
    def indeks(self, k, tarih) -> int | None:
        """tarih'in k serisindeki indeksi (tam eşleşme yoksa None)."""
        g = self.d.get(k)
        if g is None:
            return None
        t = np.datetime64(pd.Timestamp(tarih), "ns")
        i = int(np.searchsorted(g["date"], t))
        return i if i < len(g["date"]) and g["date"][i] == t else None

    def pencere_sonu(self, k, tarih):
        t = np.datetime64(pd.Timestamp(tarih), "ns")
        for bas, son in self.pencere.get(k, []):
            if bas <= t <= son:
                return son
        return None

    def yol(self, k: str, ay: str) -> dict | None:
        """k hissesine ay'ın başında girilirse işlemin tamamı (girilemiyorsa None)."""
        anahtar = (k, ay)
        if anahtar not in self._onbellek:
            self._onbellek[anahtar] = self._yol(k, ay)
        return self._onbellek[anahtar]

    def _yol(self, k, ay):
        g = self.d.get(k)
        if g is None or ay not in self.ay_no:
            return None
        i_ay = self.ay_no[ay]
        e = self.indeks(k, self.gecerli[i_ay])
        p_son = self.pencere_sonu(k, self.gecerli[i_ay])
        if e is None or p_son is None:
            return None
        n = len(g["date"])
        son_izin = int(np.searchsorted(g["date"], p_son, side="right")) - 1   # pencere içindeki son bar
        giris = g["open"][e]
        stop = giris * (1 - self.p["felaket_stop"]) if self.p["felaket_stop"] > 0 else -np.inf

        # Tampon: sonraki ilk ayda sıra > cikis_sira veya sıralanmamış -> karar gününden sonraki ilk seans
        plan = None
        for j in range(i_ay + 1, len(self.ay_listesi)):
            s = self.sira.get((self.ay_listesi[j], k))
            if s is None or s > self.p["cikis_sira"]:
                plan = int(np.searchsorted(g["date"], self.karar[j], side="right"))
                break
        ust = son_izin if plan is None else min(plan - 1, son_izin)
        for i in range(e, ust + 1):
            if i > e and g["open"][i] <= stop:
                return self._kayit(k, ay, g, e, i, g["open"][i], "stop_gap", giris)
            if g["low"][i] <= stop:
                return self._kayit(k, ay, g, e, i, stop, "stop", giris)
        if plan is not None and plan <= son_izin:
            return self._kayit(k, ay, g, e, plan, g["open"][plan], "tampon", giris)
        if son_izin < n - 1:
            return self._kayit(k, ay, g, e, son_izin, g["close"][son_izin], "pencere_sonu", giris)
        neden = "donem_sonu" if self.donem_kesim else "veri_sonu"
        return self._kayit(k, ay, g, e, son_izin, g["close"][son_izin], neden, giris)

    def _kayit(self, k, ay, g, e, i, fiyat, neden, giris):
        return {"kimlik": k, "ay": ay, "durum": "kapandi", "giris_tarihi": pd.Timestamp(g["date"][e]),
                "cikis_tarihi": pd.Timestamp(g["date"][i]), "giris_fiyat": float(giris),
                "cikis_fiyat": float(fiyat), "cikis_nedeni": neden, "tutma_gun": int(i - e + 1),
                "brut_getiri": float(fiyat / giris - 1), "giris_i": int(e), "cikis_i": int(i)}

    def eslesik_getiri(self, k, giris_tarihi, cikis_tarihi, acilista: bool) -> float | None:
        """
        Kıyas işlemi: k'yi giris_tarihi açılışında al, cikis_tarihi'nde sat (acilista ise açılış,
        değilse kapanış). Stop yok. k o güne kadar biterse son mevcut kapanış. Brüt getiri.
        """
        g = self.d.get(k)
        e = self.indeks(k, giris_tarihi)
        if g is None or e is None:
            return None
        t = np.datetime64(pd.Timestamp(cikis_tarihi), "ns")
        x = int(np.searchsorted(g["date"], t))
        if x < len(g["date"]) and g["date"][x] == t:
            fiyat = g["open"][x] if acilista else g["close"][x]
        else:
            x = min(x, len(g["date"])) - 1          # o gün yoksa: önceki son kapanış
            if x < e:
                return None
            fiyat = g["close"][x]
        return float(fiyat / g["open"][e] - 1)


def sinyal_islemleri(motor: IslemMotoru, siralar: pd.DataFrame) -> pd.DataFrame:
    """Sinyal düzeyi: her hisse için, elde değilken sırası <= giris_sira olduğu her ay bir işlem."""
    p = motor.p
    adaylar = siralar[siralar["sira"] <= p["giris_sira"]]
    kayit = []
    for k, g in adaylar.groupby("kimlik", sort=False):
        elde_bitis = None                        # açık işlemin çıkış tarihi
        for r in g.sort_values("ay").itertuples():
            if r.ay in motor.giris_kapali:
                continue
            gb = pd.Timestamp(r.gecerli_bas)
            if elde_bitis is not None and elde_bitis >= gb:
                continue                         # hâlâ elde (tampon çıkışı gecerli_bas açılışındaysa da
                                                 # aynı gün yeniden giriş olmaz: sıra > 60 ise zaten <= 30 değil)
            t = motor.yol(k, r.ay)
            if t is None:
                continue
            kayit.append({**t, "sira": int(r.sira), "mom": float(r.mom), "vol": float(getattr(r, "vol", np.nan)),
                          "karar_tarihi": pd.Timestamp(r.karar_tarihi)})
            elde_bitis = t["cikis_tarihi"]
    return pd.DataFrame(kayit)


def net_sonuc(t: pd.DataFrame, nominal: float, komisyon: float, kayma_yuzde: float,
              felaket_stop: float = 0.15, r_referans: float = 0.15) -> pd.DataFrame:
    """Kapanan işlemlere net $ / net getiri / R ekler.
    R: risk = nominal x felaket_stop; stop yoksa (0) karşılaştırma için r_referans (%15) kullanılır (yalnız bilgi)."""
    t = t.copy()
    kay = kayma_yuzde / 100
    dolum_g = t["giris_fiyat"] * (1 + kay)
    dolum_c = t["cikis_fiyat"] * (1 - kay)
    t["net_kar_usd"] = nominal * (dolum_c / dolum_g - 1) - 2 * komisyon
    t["net_getiri"] = t["net_kar_usd"] / nominal
    risk = felaket_stop if felaket_stop > 0 else r_referans
    t["R"] = t["net_kar_usd"] / (nominal * risk)
    t["stop_yuzde"] = risk
    return t
