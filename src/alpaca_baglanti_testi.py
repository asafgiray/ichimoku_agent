"""
alpaca_baglanti_testi.py — Faz 0, Adım 3

Alpaca paper hesabına ve veri API'sine bağlantıyı test eder:
  1. .env'den anahtarları okur (anahtarları ASLA ekrana yazmaz).
  2. Paper hesap bilgilerini okur (durum, nakit, toplam değer).
  3. SPY'nin son günlük barlarını SIP (tüm borsalar) ve IEX (tek borsa) akışından çeker.
     SIP hacmi IEX'ten çok daha büyük çıkmalı: tam piyasa verisi aldığımızın kanıtı.
  4. 2016 başına ait veriyi ister: ücretsiz planda geçmişin ne kadar geriye gittiğini doğrular.

Çalıştırma (proje kökünden, venv aktifken):
  python src/alpaca_baglanti_testi.py
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests  # alpaca-py ile birlikte kurulur; ağ hatalarını yakalamak için
from dotenv import load_dotenv
from alpaca.common.exceptions import APIError
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.trading.client import TradingClient

PROJE_KOKU = Path(__file__).resolve().parent.parent
load_dotenv(PROJE_KOKU / ".env")

API_KEY = os.getenv("ALPACA_API_KEY", "").strip()
SECRET_KEY = os.getenv("ALPACA_SECRET_KEY", "").strip()
PAPER = os.getenv("ALPACA_PAPER", "true").strip().lower() == "true"


def anahtar_kontrol() -> None:
    """Anahtarlar boşsa veya paper değilse dur."""
    if not API_KEY or not SECRET_KEY:
        sys.exit("HATA: .env içinde ALPACA_API_KEY veya ALPACA_SECRET_KEY boş.")
    if not PAPER:
        sys.exit("HATA: ALPACA_PAPER=true olmalı. Bu projede canlı hesap kullanılmaz.")
    # Anahtarın sadece ilk 2 karakterini göster: hangi tür anahtar olduğunu anlamak için yeter.
    print(f"Anahtarlar okundu (API key '{API_KEY[:2]}...' ile başlıyor)\n")


def hesap_testi() -> None:
    print("1) PAPER HESAP")
    client = TradingClient(API_KEY, SECRET_KEY, paper=True)
    hesap = client.get_account()
    saat = client.get_clock()
    print(f"   Durum        : {hesap.status}")
    print(f"   Nakit        : {float(hesap.cash):,.2f} $")
    print(f"   Toplam değer : {float(hesap.equity):,.2f} $")
    print(f"   Piyasa açık mı: {'evet' if saat.is_open else 'hayır'} "
          f"(sonraki açılış: {saat.next_open})\n")


def bar_cek(client, sembol, baslangic, bitis, feed):
    """Günlük barları çeker, pandas DataFrame döndürür."""
    istek = StockBarsRequest(
        symbol_or_symbols=sembol,
        timeframe=TimeFrame.Day,
        start=baslangic,
        end=bitis,
        feed=feed,
        adjustment=Adjustment.ALL,  # bölünme + temettü düzeltmeli (Faz 1'de detaylı)
    )
    return client.get_stock_bars(istek).df


def veri_testi() -> None:
    client = StockHistoricalDataClient(API_KEY, SECRET_KEY)
    # Ücretsiz plan: SIP verisinin son 15 dakikası yasak, 20 dk güvenlik payı bırakıyoruz.
    bitis = datetime.now(timezone.utc) - timedelta(minutes=20)
    baslangic = bitis - timedelta(days=10)

    print("2) SON GÜNLÜK BARLAR — SPY")
    sip = bar_cek(client, "SPY", baslangic, bitis, DataFeed.SIP)
    iex = bar_cek(client, "SPY", baslangic, bitis, DataFeed.IEX)
    print(sip[["open", "high", "low", "close", "volume"]].tail(3).round(2).to_string())
    oran = sip["volume"].iloc[-1] / iex["volume"].iloc[-1]
    print(f"\n   Son gün hacmi  SIP: {sip['volume'].iloc[-1]:,.0f}  "
          f"IEX: {iex['volume'].iloc[-1]:,.0f}  (SIP/IEX = {oran:.0f}x)")
    if oran > 5:
        print("   -> OK: SIP tam piyasa hacmi veriyor.\n")
    else:
        print("   -> UYARI: SIP ve IEX benzer; tam piyasa verisi gelmiyor olabilir.\n")

    print("3) GEÇMİŞ DERİNLİĞİ — SPY, Ocak 2016")
    eski = bar_cek(client, "SPY", datetime(2016, 1, 4, tzinfo=timezone.utc),
                   datetime(2016, 1, 9, tzinfo=timezone.utc), DataFeed.SIP)
    if eski.empty:
        print("   -> UYARI: 2016 verisi gelmedi; geçmiş derinliği Faz 1'de yeniden ele alınır.")
    else:
        print(f"   -> OK: {len(eski)} bar geldi, ilk tarih "
              f"{eski.index.get_level_values('timestamp')[0].date()}")


def main() -> None:
    anahtar_kontrol()
    try:
        hesap_testi()
        veri_testi()
    except requests.exceptions.ConnectionError as e:
        sys.exit(f"HATA: Alpaca sunucusuna ulaşılamadı. İnternet bağlantını, VPN'i "
                 f"veya güvenlik duvarını kontrol et.\nAyrıntı: {e}")
    except APIError as e:
        mesaj = str(e).lower()
        kod = getattr(e, "status_code", None)
        if kod in (401, 403) or "authoriz" in mesaj or "forbidden" in mesaj:
            sys.exit(f"HATA: Yetki reddedildi. Anahtarlar yanlış, eksik kopyalanmış "
                     f"ya da paper değil canlı hesap anahtarı olabilir.\nAyrıntı: {e}")
        if "sip" in mesaj:
            sys.exit(f"HATA: SIP verisine izin yok (çok yakın tarih istenmiş olabilir).\nAyrıntı: {e}")
        raise
    print("\nBağlantı testi tamamlandı.")


if __name__ == "__main__":
    main()
