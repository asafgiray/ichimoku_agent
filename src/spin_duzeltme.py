"""
spin_duzeltme.py — Faz 1, Adım 4 (ek): Alpaca'nın KAYDETMEDİĞİ / eksik düzelttiği spin-off'lar

Sorun:
    Bir şirket bir bölümünü ayırdığında (spin-off), ana hissenin fiyatı ex-tarihinde
    ayrılan parçanın değeri kadar düşer. Bu bir kayıp DEĞİLDİR: hissedar karşılığında
    yeni şirketin hisselerini alır. Düzeltilmiş seride bu düşüş duruyorsa indikatörler
    sahte bir çöküş görür (Ichimoku bulutu kırılır, stop tetiklenir...).

Yöntem: STANDART fiyat düzeltmesi (CRSP / veri sağlayıcıların ve Alpaca'nın kendi yöntemi)
    Eski 1 ana hisse karşılığında ex-tarihinde elinde:
        a adet ana hisse (ters bölünme yoksa a = 1) + b adet yeni şirket hissesi
    Ayrılan değer (eski hisse başına):  D = b * P_cocuk(t)
    Kalan şirketin o günkü getirisi:
        r_std = a * P_ana(t) / (P_ana(t-1) - D) - 1
    Düzeltilmiş serinin o günkü getirisi r_duz ise, t'den ÖNCEKİ barları
        c = (1 + r_duz) / (1 + r_std)
    ile çarparsak serinin o günkü getirisi r_std olur.
    Neden "hissedarın toplam getirisi" (a*P_ana + D)/P_ana(t-1) - 1 değil? Seri artık KALAN
    şirketin fiyatıdır; indikatörler onun hareketini görmeli. Ayrıca Alpaca'nın kaydettiği
    spin'ler bu yöntemle düzeltiliyor: veri setinde tek bir kural olmalı.
    Toplam getiri bilgi amaçlı yazdırılır.
    |c - 1| < %0,5 ise Alpaca zaten doğru düzeltmiştir -> satır EKLENMEZ.

Ters bölünme tuzağı (HON):
    Alpaca'nın "raw" serisi bazen ters bölünmeyi geçmişe zaten uygulamış olabilir.
    Bu yüzden iki varyant hesaplanır:
        A: ham t-1 fiyatı gerçekten ham          -> payda P_ana(t-1)
        B: ham t-1 fiyatı bölünmeye göre ölçekli -> payda P_ana(t-1) * a
    Kalan şirketin getirisi makul olmalı. |r| < %15 olan ve
    en küçük olan varyant seçilir; ikisi de makul değilse KAYIT EKLENMEZ.

Kullanım:
    python src/spin_duzeltme.py           -> hesapla ve yazdır (dosyaya dokunmaz)
    python src/spin_duzeltme.py --uygula  -> config/evren_duzeltmeleri.csv'ye ekle (mükerrer eklemez)
"""
from __future__ import annotations

import os
import sys
import tomllib
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evren import DUZELTME_DOSYASI, duzeltmeleri_yukle   # noqa: E402
from veri_kalite import fiyat_verisi_yukle               # noqa: E402

PROJE_KOKU = Path(__file__).resolve().parent.parent
MAKUL_GETIRI = 0.15   # getiri bundan büyükse oranlar/fiyatlar yanlış demektir
ESIK_CARPAN = 0.005   # |c-1| bundan küçükse Alpaca düzeltmesi zaten yeterli

# Her satır birincil kaynaktan doğrulandı (Faz 1 Adım 4, 2026-11-28).
SPINLER = [
    dict(kimlik="PNR@guncel", tarih="2018-05-01", a=1.0, cocuk="NVT", b=1.0,
         olay="nVent ayrılması: 1 PNR başına 1 NVT",
         kaynak="Pentair 8-K Ex.99.1 (2018-04) ve 10-K FY2018: ayrılma 2018-04-30, NVT işlemi 2018-05-01"),
    dict(kimlik="PFE@guncel", tarih="2020-11-17", a=1.0, cocuk="VTRS", b=0.124079,
         olay="Upjohn/Viatris ayrılması: 1 PFE başına 0,124079 VTRS",
         kaynak="Pfizer 10-K FY2021 ve ARS FY2022; VTRS işlemi 2020-11-17"),
    dict(kimlik="IP@guncel", tarih="2021-10-01", a=1.0, cocuk="SLVM", b=1 / 11,
         olay="Sylvamo ayrılması: 11 IP başına 1 SLVM",
         kaynak="International Paper 10-Q Q3 2021; IP basın bülteni 2021-10-01"),
    dict(kimlik="HON@guncel", tarih="2026-06-29", a=0.5, cocuk="HONA", b=0.5,
         olay="Honeywell Aerospace ayrılması (2 HON başına 1 HONA) + 1'e 2 ters bölünme",
         kaynak="Honeywell basın bülteni 2026-06-29; Nasdaq ECA #2026-399"),
]


def standart_getiri(p_once: float, p_sonra: float, p_cocuk: float, a: float, b: float) -> dict:
    """Kalan şirketin ex-günü getirisi, iki varyant (bkz. modül açıklaması)."""
    d = b * p_cocuk
    return {"A": a * p_sonra / (p_once - d) - 1, "B": a * p_sonra / (p_once * a - d) - 1}


def toplam_getiri(p_once: float, p_sonra: float, p_cocuk: float, a: float, b: float) -> float:
    """Bilgi amaçlı: hissedarın (ana + yeni hisse) toplam getirisi, varyant A."""
    return (a * p_sonra + b * p_cocuk) / p_once - 1


def varyant_sec(getiriler: dict, a: float) -> tuple[str | None, float | None]:
    """a = 1 ise varyantlar aynıdır. Makul olanlar içinden |r| en küçüğü seçilir."""
    adaylar = {"A": getiriler["A"]} if a == 1 else getiriler
    makul = {k: v for k, v in adaylar.items() if abs(v) < MAKUL_GETIRI}
    if not makul:
        return None, None
    k = min(makul, key=lambda x: abs(makul[x]))
    return k, makul[k]


def cocuk_kapanis(client, sembol: str, gun: pd.Timestamp, akis: str) -> float | None:
    """Ayrılan şirketin ex-günündeki HAM kapanışı (bugünkü sembol eşlemesiyle)."""
    from alpaca.data.enums import Adjustment
    from veri_indir import indir
    sonuc = indir(client, [sembol], "guncel", gun.date(), (gun + timedelta(days=4)).date(),
                  Adjustment.RAW, akis)
    df = sonuc.get(sembol)
    if df is None or df.empty:
        return None
    satir = df[df["date"] == gun]
    return float(satir["close"].iloc[0]) if len(satir) else None


def hesapla() -> pd.DataFrame:
    load_dotenv(PROJE_KOKU / ".env")
    anahtar, gizli = os.getenv("ALPACA_API_KEY", "").strip(), os.getenv("ALPACA_SECRET_KEY", "").strip()
    if not anahtar or not gizli:
        sys.exit("HATA: .env içinde ALPACA_API_KEY / ALPACA_SECRET_KEY yok.")
    from alpaca.data.historical import StockHistoricalDataClient
    client = StockHistoricalDataClient(anahtar, gizli)
    akis = tomllib.loads((PROJE_KOKU / "config" / "proje_ayarlari.toml")
                         .read_text(encoding="utf-8"))["veri"]["akis"]

    fiyat = fiyat_verisi_yukle(ham_kapanis=True)
    spy = fiyat[fiyat["kimlik"] == "SPY@guncel"].set_index("date")["close"].pct_change()

    satirlar = []
    for s in SPINLER:
        gun = pd.Timestamp(s["tarih"])
        seri = fiyat[fiyat["kimlik"] == s["kimlik"]].reset_index(drop=True)
        idx = seri.index[seri["date"] == gun]
        if len(idx) == 0 or idx[0] == 0:
            print(f"  UYARI: {s['kimlik']} {s['tarih']} seride yok, atlandı")
            continue
        once, sonra = seri.iloc[idx[0] - 1], seri.iloc[idx[0]]
        p_cocuk = cocuk_kapanis(client, s["cocuk"], gun, akis)
        if p_cocuk is None:
            print(f"  UYARI: {s['cocuk']} {s['tarih']} kapanışı alınamadı, atlandı")
            continue
        r_duz = sonra["close"] / once["close"] - 1
        r_ham = sonra["close_raw"] / once["close_raw"] - 1
        g = standart_getiri(once["close_raw"], sonra["close_raw"], p_cocuk, s["a"], s["b"])
        secim, r_gercek = varyant_sec(g, s["a"])
        carpan = (1 + r_duz) / (1 + r_gercek) if secim else None
        gerekli = carpan is not None and abs(carpan - 1) >= ESIK_CARPAN
        satirlar.append({**s, "ham_once": once["close_raw"], "ham_sonra": sonra["close_raw"],
                         "cocuk_kapanis": p_cocuk, "r_ham": r_ham, "r_duz": r_duz,
                         "r_A": g["A"], "r_B": g["B"], "secim": secim, "r_gercek": r_gercek,
                         "r_toplam": toplam_getiri(once["close_raw"], sonra["close_raw"], p_cocuk,
                                                   s["a"], s["b"]),
                         "spy": spy.get(gun), "carpan": carpan, "gerekli": gerekli})
    return pd.DataFrame(satirlar)


def yazdir(t: pd.DataFrame) -> None:
    print("\nSPIN-OFF DÜZELTME HESABI")
    print("-" * 100)
    for _, r in t.iterrows():
        print(f"{r['kimlik']:<12} {r['tarih']}  {r['olay']}")
        print(f"   ham: {r['ham_once']:.2f} -> {r['ham_sonra']:.2f} ({100 * r['r_ham']:+.2f}%)  "
              f"düz: {100 * r['r_duz']:+.2f}%   {r['cocuk']} kapanış: {r['cocuk_kapanis']:.2f}")
        spy = "yok" if pd.isna(r["spy"]) else f"{100 * r['spy']:+.2f}%"
        print(f"   standart getiri A: {100 * r['r_A']:+.2f}%  B: {100 * r['r_B']:+.2f}%  "
              f"seçilen: {r['secim']}   (bilgi: hissedar toplam {100 * r['r_toplam']:+.2f}%, "
              f"SPY {spy})")
        if r["secim"] and r["gerekli"]:
            print(f"   -> fiyat_carpani = {r['carpan']:.6f}")
        elif r["secim"]:
            print(f"   -> çarpan {r['carpan']:.6f} (|c-1| < %{100 * ESIK_CARPAN:.1f}): "
                  "Alpaca zaten doğru düzeltmiş, satır gerekmiyor")
        else:
            print("   -> İKİ VARYANT DA MAKUL DEĞİL: oranları ve ham fiyatları kontrol et, kayıt eklenmeyecek")
    print("-" * 100)


def ekle(t: pd.DataFrame) -> int:
    mevcut = duzeltmeleri_yukle()
    var = set(zip(mevcut["kimlik"], mevcut["islem"], mevcut["baslangic"].dt.normalize()))
    yeni = []
    for _, r in t[t["gerekli"]].iterrows():
        if (r["kimlik"], "fiyat_carpani", pd.Timestamp(r["tarih"])) in var:
            print(f"  {r['kimlik']} {r['tarih']} zaten var, atlandı")
            continue
        yeni.append({"kimlik": r["kimlik"], "islem": "fiyat_carpani", "baslangic": r["tarih"],
                     "bitis": "", "sembol": "", "asof": "", "carpan": r["carpan"],
                     "gerekce": f"{r['olay']}. Alpaca kurumsal kaydı yok/eksik; düz. seride "
                                f"{100 * r['r_duz']:+.1f}%. Standart düzeltmeyle kalan şirket getirisi {100 * r['r_gercek']:+.2f}% "
                                f"(varyant {r['secim']}, {r['cocuk']} kapanışı {r['cocuk_kapanis']:.2f})",
                     "kaynak": f"{r['kaynak']}; spin_duzeltme.py {date.today()}"})
    if yeni:
        pd.DataFrame(yeni).to_csv(DUZELTME_DOSYASI, mode="a", header=False, index=False)
    return len(yeni)


def main() -> None:
    t = hesapla()
    if t.empty:
        sys.exit("Hesaplanacak spin-off bulunamadı.")
    yazdir(t)
    if "--uygula" in sys.argv:
        n = ekle(t)
        print(f"{n} satır eklendi -> {DUZELTME_DOSYASI.relative_to(PROJE_KOKU)}")
        print("Şimdi: python src/veri_kalite.py")
    else:
        print("Dosyaya dokunulmadı. Sonuçlar makulse: python src/spin_duzeltme.py --uygula")


if __name__ == "__main__":
    main()
