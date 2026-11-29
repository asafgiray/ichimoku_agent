"""
ortam_kontrol.py — Faz 0, Adım 2

Geliştirme ortamının hazır olup olmadığını tek komutla kontrol eder:
  - Python sürümü (>= 3.11, tomllib için)
  - Proje klasörünün yeri (OneDrive / boşluk / Türkçe karakter riski)
  - Sanal ortam (venv) aktif mi
  - Gerekli paketler kurulu mu
  - Git kurulu mu, klasör bir Git deposu mu
  - Ayar dosyası okunuyor mu
  - .env dosyası var mı, gizli anahtarlar yanlışlıkla Git'e girmiş mi

Çalıştırma (proje kökünden, venv aktifken):
  python src/ortam_kontrol.py
"""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

PROJE_KOKU = Path(__file__).resolve().parent.parent

# pip paket adı -> import adı (ikisi her zaman aynı değildir!)
PAKETLER = {
    "pandas": "pandas",
    "numpy": "numpy",
    "matplotlib": "matplotlib",
    "yfinance": "yfinance",
    "alpaca-py": "alpaca",
    "python-dotenv": "dotenv",
    "ipykernel": "ipykernel",
    "pyarrow": "pyarrow",
    "pandas_market_calendars": "pandas_market_calendars",
}

# Adım 3'te doldurulacak anahtarlar (şimdilik eksik olmaları normal)
BEKLENEN_ANAHTARLAR = ["ALPACA_API_KEY", "ALPACA_SECRET_KEY"]

sonuclar = {"OK": 0, "UYARI": 0, "HATA": 0}


def yaz(durum: str, mesaj: str) -> None:
    """Tek tip çıktı: [OK] / [UYARI] / [HATA] mesaj"""
    sonuclar[durum] += 1
    print(f"[{durum:^5}] {mesaj}")


def python_kontrol() -> None:
    v = sys.version_info
    if v >= (3, 11):
        yaz("OK", f"Python {v.major}.{v.minor}.{v.micro}")
    else:
        yaz("HATA", f"Python {v.major}.{v.minor} — en az 3.11 gerekli")


def klasor_kontrol() -> None:
    yol = str(PROJE_KOKU)
    if "onedrive" in yol.lower():
        yaz("UYARI", "Proje OneDrive içinde: senkronizasyon venv/Git ile çakışabilir")
    if " " in yol:
        yaz("UYARI", "Klasör yolunda boşluk var: bazı araçlar sorun çıkarabilir")
    if not yol.isascii():
        yaz("UYARI", "Klasör yolunda Türkçe/özel karakter var (ç, ş, ü...)")
    if "onedrive" not in yol.lower() and " " not in yol and yol.isascii():
        yaz("OK", f"Proje klasörü: {yol}")


def venv_kontrol() -> None:
    # venv aktifken sys.prefix, sistem Python'unun prefix'inden farklıdır
    if sys.prefix != sys.base_prefix:
        yaz("OK", "Sanal ortam (venv) aktif")
    else:
        yaz("UYARI", "venv aktif değil — paketler sistem Python'una kurulur")


def paket_kontrol() -> None:
    eksik = [pip_adi for pip_adi, imp in PAKETLER.items()
             if importlib.util.find_spec(imp) is None]
    if eksik:
        yaz("HATA", f"Eksik paketler: {', '.join(eksik)} -> pip install -r requirements.txt")
    else:
        yaz("OK", f"{len(PAKETLER)} paket kurulu")


def git_kontrol() -> None:
    if shutil.which("git") is None:
        yaz("HATA", "Git bulunamadı — https://git-scm.com adresinden kur")
        return
    if not (PROJE_KOKU / ".git").exists():
        yaz("UYARI", "Klasör henüz Git deposu değil -> git init")
        return
    yaz("OK", "Git deposu mevcut")
    # .env asla Git tarafından takip edilmemeli
    takip = subprocess.run(["git", "ls-files", ".env"], cwd=PROJE_KOKU,
                           capture_output=True, text=True).stdout.strip()
    if takip:
        yaz("HATA", ".env Git'e eklenmiş! -> git rm --cached .env")


def ayar_kontrol() -> None:
    sys.path.insert(0, str(PROJE_KOKU / "src"))
    try:
        from ayarlar_kontrol import AYAR_DOSYASI, ayarlari_yukle, tutarlilik_kontrolu
        hatalar = tutarlilik_kontrolu(ayarlari_yukle(AYAR_DOSYASI))
        if hatalar:
            yaz("HATA", f"Ayar tutarsızlığı: {hatalar}")
        else:
            yaz("OK", "config/proje_ayarlari.toml okundu ve tutarlı")
    except SystemExit as e:  # ayarlari_yukle dosya yoksa sys.exit çağırır
        yaz("HATA", str(e))


def env_kontrol() -> None:
    env = PROJE_KOKU / ".env"
    if not env.exists():
        yaz("UYARI", ".env yok -> .env.example dosyasını kopyalayıp adını .env yap")
        return
    from dotenv import dotenv_values
    degerler = dotenv_values(env)
    bos = [k for k in BEKLENEN_ANAHTARLAR if not degerler.get(k)]
    if bos:
        yaz("UYARI", f".env var, boş anahtarlar (Adım 3'te dolacak): {', '.join(bos)}")
    else:
        yaz("OK", ".env var, Alpaca anahtarları dolu")


def main() -> None:
    print(f"Ortam kontrolü — {PROJE_KOKU.name}\n")
    python_kontrol()
    klasor_kontrol()
    venv_kontrol()
    paket_kontrol()
    git_kontrol()
    ayar_kontrol()
    if importlib.util.find_spec("dotenv"):
        env_kontrol()
    print(f"\nÖzet: {sonuclar['OK']} OK, {sonuclar['UYARI']} uyarı, {sonuclar['HATA']} hata")
    sys.exit(1 if sonuclar["HATA"] else 0)


if __name__ == "__main__":
    main()
