# ichimoku_agent

ABD hisseleri (NYSE/NASDAQ) için Ichimoku merkezli, çoklu agent'lı yatırım karar destek sistemi.
Gerçek emirler manuel (Midas); simülasyon ve veri Alpaca paper üzerinden.

> Karar destek amaçlıdır, yatırım tavsiyesi değildir.

## Klasör yapısı
| Klasör | İçerik |
|---|---|
| `config/` | `proje_ayarlari.toml` — tüm parametrelerin tek kaynağı |
| `src/` | Çalışan Python kodu (agent'lar, backtest, araçlar) |
| `notebooks/` | Keşif ve görselleştirme defterleri (kalıcı kod buraya değil, `src/`'ye) |
| `tests/` | Otomatik testler |
| `data/` | İndirilen fiyat verisi (Git dışı) |
| `logs/` | Çalışma kayıtları (Git dışı) |
| `docs/` | Proje Defteri, ADR'ler, deneme günlüğü |

## Hızlı başlangıç (Windows, PowerShell)
```powershell
cd C:\Projeler\ichimoku_agent
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python src/ortam_kontrol.py
```
