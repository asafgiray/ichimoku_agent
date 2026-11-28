"""
ayarlar_kontrol.py — Faz 0, Adım 1

Ne yapar?
  1. config/proje_ayarlari.toml dosyasını okur.
  2. Ayarların kendi içinde tutarlı olup olmadığını kontrol eder.
  3. Komisyonun farklı pozisyon büyüklüklerinde ne kadar "yük" olduğunu gösterir.
  4. Örnek bir işlemde risk tabanlı pozisyon büyüklüğünü hesaplar.

Çalıştırma (proje kök klasöründen):
  python src/ayarlar_kontrol.py

Gereksinim: Python 3.11+ (tomllib standart kütüphanede, ek kurulum gerekmez).
"""

import sys
import tomllib
from pathlib import Path

# Bu dosya src/ içinde; proje kökü bir üst klasör.
PROJE_KOKU = Path(__file__).resolve().parent.parent
AYAR_DOSYASI = PROJE_KOKU / "config" / "proje_ayarlari.toml"


def ayarlari_yukle(yol: Path) -> dict:
    """TOML dosyasını okuyup sözlük (dict) olarak döndürür."""
    if not yol.exists():
        sys.exit(f"HATA: Ayar dosyası bulunamadı: {yol}")
    with open(yol, "rb") as f:  # tomllib dosyayı binary modda ister
        return tomllib.load(f)


def tutarlilik_kontrolu(a: dict) -> list[str]:
    """Ayarlar arasında çelişki varsa hata mesajlarını liste olarak döndürür."""
    hatalar = []
    r, s, b = a["risk"], a["sermaye"], a["basari_kriteri"]

    # Eşzamanlı pozisyonlar sığmalı: 3 pozisyon x %35 = %105 > %100 olursa uyar.
    toplam = r["max_eszamanli_pozisyon"] * r["max_pozisyon_yuzde"]
    if toplam > 110:  # küçük bir taşma payı kabul (pozisyonlar hep tam dolu olmaz)
        hatalar.append(f"Pozisyonlar sığmıyor: {toplam}% > %110")

    # Minimum pozisyon, paper sermayede açılabilir olmalı.
    max_tek = s["paper_sermaye_usd"] * r["max_pozisyon_yuzde"] / 100
    if r["min_pozisyon_usd"] > max_tek:
        hatalar.append("min_pozisyon_usd, izin verilen en büyük pozisyondan büyük")

    if not 0 < b["win_rate_min"] < 1:
        hatalar.append("win_rate_min 0 ile 1 arasında olmalı (ör. 0.45)")

    if a["profil"]["vade_islem_gunu_min"] >= a["profil"]["vade_islem_gunu_max"]:
        hatalar.append("Vade aralığı hatalı: min >= max")
    return hatalar


def gidis_donus_maliyeti(pozisyon_usd: float, m: dict, emir_sayisi: int = 2) -> float:
    """
    Bir pozisyonun toplam maliyetini (USD) hesaplar.
    emir_sayisi=2 -> 1 alış + 1 satış. Kademeli çıkışta emir sayısı artar.
    Slippage hem girişte hem çıkışta pozisyon tutarı üzerinden uygulanır.
    """
    komisyon = emir_sayisi * m["komisyon_usd_emir_basi"]
    slippage = 2 * pozisyon_usd * m["slippage_yuzde_taraf_basi"] / 100
    return komisyon + slippage


def main() -> None:
    a = ayarlari_yukle(AYAR_DOSYASI)
    print(f"Ayar dosyası okundu: {AYAR_DOSYASI.name}\n")

    hatalar = tutarlilik_kontrolu(a)
    if hatalar:
        print("TUTARLILIK HATALARI:")
        for h in hatalar:
            print("  -", h)
        sys.exit(1)
    print("Tutarlılık kontrolü: OK\n")

    m = a["maliyet"]

    # --- Tablo 1: Komisyon yükü ---
    print("KOMİSYON YÜKÜ (1 alış + 1 satış, slippage dahil)")
    print(f"{'Pozisyon $':>11} | {'Maliyet $':>9} | {'Başabaş hareket %':>17}")
    print("-" * 44)
    for poz in (50, 100, 150, 300, 500):
        maliyet = gidis_donus_maliyeti(poz, m)
        print(f"{poz:>11} | {maliyet:>9.2f} | {100 * maliyet / poz:>16.2f}%")

    # --- Örnek: risk tabanlı pozisyon büyüklüğü (paper hesap) ---
    r, s = a["risk"], a["sermaye"]
    sermaye = s["paper_sermaye_usd"]
    stop_mesafesi_yuzde = 6.0  # örnek: girişin %6 altında stop (ör. ~2 ATR)

    risk_usd = sermaye * r["islem_basi_risk_yuzde"] / 100
    ham_pozisyon = risk_usd / (stop_mesafesi_yuzde / 100)
    tavan = sermaye * r["max_pozisyon_yuzde"] / 100
    pozisyon = min(ham_pozisyon, tavan)

    print("\nÖRNEK İŞLEM (paper hesap)")
    print(f"  Sermaye                 : {sermaye:.0f} $")
    print(f"  İşlem başı risk         : %{r['islem_basi_risk_yuzde']} = {risk_usd:.2f} $")
    print(f"  Stop mesafesi           : %{stop_mesafesi_yuzde}")
    print(f"  Pozisyon büyüklüğü      : {pozisyon:.2f} $ (tavan {tavan:.0f} $)")
    maliyet = gidis_donus_maliyeti(pozisyon, m)
    print(f"  Gidiş-dönüş maliyet     : {maliyet:.2f} $")
    print(f"  Maliyet / risk oranı    : %{100 * maliyet / risk_usd:.0f}")
    if pozisyon < r["min_pozisyon_usd"]:
        print("  UYARI: Pozisyon min_pozisyon_usd altında — bu işlem alınmamalı.")


if __name__ == "__main__":
    main()
