"""
hisse_komutlari.py — Faz 6, Adım 6.2: /analiz, izleme listesi (/liste /ekle /cikar) + günlük hisse görevi

Kararlılık: panel veri kesimi başına bir kez çekilir (hisse_veri), tavsiye tavsiye_kaydi'na
(hisse, sembol, veri günü, kural) başına BİR KEZ yazılır; aynı gün aynı soru aynı cevabı alır.
İzleme listesi: data/izleme.json  {"hisse": [...], "fon": [...]}  (elle yönetilir).
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pandas as pd

from bicim import EMOJI, esc, i, sayi, skor, yuzde
from haber import HaberAnaliz, HaberHatasi, bolum
from hisse_analiz import KURAL, gostergeler, momentum_dagilimi, puanla, rapor, yuzdelik
from hisse_veri import HisseVeri, HisseVeriHatasi
from tavsiye_kaydi import TavsiyeKaydi

KOK = Path(__file__).resolve().parent.parent
IZLEME = KOK / "data" / "izleme.json"
SEMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def _kaynak(bot):
    if not hasattr(bot, "hisse_veri"):
        bot.hisse_veri = HisseVeri(simdi=bot.simdi)
    if not hasattr(bot, "tavsiye_kaydi"):
        bot.tavsiye_kaydi = TavsiyeKaydi(simdi=bot.simdi)
    return bot.hisse_veri, bot.tavsiye_kaydi


def _baglam(bot) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, set, bool]:
    """(panel, spy, momentum dağılımı, üyeler, bayat) — kesim başına bir kez hesaplanır."""
    hv, _ = _kaynak(bot)
    try:
        kesim, panel, bayat = hv.panel()
    except HisseVeriHatasi as e:
        raise ValueError(str(e)) from e
    onb = getattr(bot, "_hisse_baglam", None)
    if onb and onb[0] == (kesim, id(panel)):
        return onb[1]
    spy = panel[panel["sembol"] == "SPY"].reset_index(drop=True)
    b = (panel, spy, momentum_dagilimi(panel), set(panel["sembol"]) - {"SPY"}, bayat)
    bot._hisse_baglam = ((kesim, id(panel)), b)
    return b


def hisse_tavsiye(bot, sembol: str) -> tuple[dict, float, dict, bool, bool] | None:
    """(göstergeler, momentum yüzdeliği, kayıt, üye mi, bayat) ya da sembol bulunamazsa None."""
    hv, kayit = _kaynak(bot)
    _, spy, dagilim, uyeler, bayat = _baglam(bot)
    df, tek_bayat = hv.seri(sembol)
    if df.empty:
        return None
    g = gostergeler(df, spy)
    my = yuzdelik(g["mom"], dagilim)

    def hesapla():
        etiket, skor, b = puanla(g, my)
        return {"etiket": etiket, "skor": skor,
                "ayrinti": {"kapanis": g["kapanis"], "mom_yuzde": None if pd.isna(my) else round(my, 4),
                            "bilesen": {ad: p for ad, p, _ in b}}}
    t = kayit.al_ya_da_hesapla("hisse", sembol, g["tarih"], KURAL, hesapla)
    return g, my, t, sembol in uyeler, bayat or tek_bayat


def _sembol(arg: list[str], kullanim: str) -> str:
    if len(arg) != 1 or not SEMBOL_RE.match(arg[0].upper()):
        raise ValueError(f"Kullanım: {kullanim}")
    return arg[0].upper()


def k_analiz(bot, arg: list[str]) -> str:
    s = _sembol(arg, "/analiz SEMBOL  (ör. /analiz AAPL)")
    r = hisse_tavsiye(bot, s)
    if r is None:
        from fon_komutlari import _puanli, k_fon
        try:
            _, p = _puanli(bot)                     # TEFAS'a ulaşılamazsa yalnız bu adım atlanır
        except ValueError:
            p = None
        if p is not None and s in set(p["kod"]):
            return f"{s} bir TEFAS fonu → fon analizi (/fon {s}):\n" + k_fon(bot, [s])
        return f"{s} için veri bulunamadı. Sembolü kontrol et (ABD borsası, ör. AAPL, MSFT, VOO; fon için /fon KOD)."
    g, my, t, uye, bayat = r
    metin = rapor(s, g, my, t, uye, bayat)
    son_seans = pd.Timestamp(_baglam(bot)[1]["date"].max()).date().isoformat()
    if g["tarih"] < son_seans:
        metin += (f"\n\n⚠️ Son işlem verisi {g['tarih'][8:10]}.{g['tarih'][5:7]}.{g['tarih'][:4]}: hisse artık işlem "
                  "görmüyor olabilir (birleşme, satın alma ya da borsadan çekilme). Tavsiye o güne aittir.")
    return metin + "\n\n" + "\n".join(_haber_satirlari(bot, s, kisa=True))


def _haber(bot) -> HaberAnaliz:
    if not hasattr(bot, "haber_analiz"):
        bot.haber_analiz = HaberAnaliz(simdi=bot.simdi)
    return bot.haber_analiz


def _haber_satirlari(bot, sembol: str, kisa: bool) -> list[str]:
    """Haber bölümü; haber tarafındaki hiçbir hata analizi bozmaz."""
    try:
        return bolum(_haber(bot).ozet(sembol), kisa, sembol)
    except HaberHatasi as e:
        return [f"📰 Haberler şu an alınamadı ({esc(e)}). Biraz sonra yeniden dene."]
    except Exception as e:                                  # beklenmeyen: logla, analizi yine ver
        import logging
        logging.getLogger(__name__).exception("haber bölümü")
        return [f"📰 Haberler: beklenmeyen hata ({type(e).__name__})."]


def k_haber(bot, arg: list[str]) -> str:
    s = _sembol(arg, "/haber SEMBOL  (ör. /haber NVDA)")
    satir = [f"<b>{s}</b> — haber özeti", ""] + _haber_satirlari(bot, s, kisa=False)
    try:
        n, usd = _haber(bot).aylik_maliyet()
        satir += ["", i(f"Bu ay {n} özet · tahmini maliyet ${usd:.3f}".replace(".", ","))]
    except Exception:
        pass
    return "\n".join(satir)


# ----------------------------------------------------------------------------- izleme listesi
def izleme_oku(yol: Path = IZLEME) -> dict:
    if yol.exists():
        d = json.loads(yol.read_text(encoding="utf-8"))
        return {"hisse": d.get("hisse", []), "fon": d.get("fon", [])}
    return {"hisse": [], "fon": []}


def izleme_yaz(d: dict, yol: Path = IZLEME) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _izleme_yolu(bot) -> Path:
    return getattr(bot, "izleme_yolu", IZLEME)


def _tur_sembol(arg: list[str], komut: str) -> tuple[str, str]:
    if len(arg) == 2 and arg[0].lower() == "fon":
        return "fon", arg[1].upper()
    if len(arg) == 1:
        return "hisse", _sembol(arg, f"{komut} SEMBOL")
    raise ValueError(f"Kullanım: {komut} SEMBOL (hisse) · {komut} fon KOD (fon)")


def k_ekle(bot, arg: list[str]) -> str:
    tur, s = _tur_sembol(arg, "/ekle")
    d = izleme_oku(_izleme_yolu(bot))
    if s in d[tur]:
        return f"{s} zaten izleme listende."
    if tur == "fon":
        from fon_komutlari import _puanli
        _, p = _puanli(bot)
        if s not in set(p["kod"]):
            return f"{s} TEFAS'ta bulunamadı."
    elif hisse_tavsiye(bot, s) is None:
        return f"{s} için veri bulunamadı; eklenmedi."
    d[tur].append(s)
    izleme_yaz(d, _izleme_yolu(bot))
    return f"{s} izleme listesine eklendi ({tur}). Liste: /liste"


def k_cikar(bot, arg: list[str]) -> str:
    tur, s = _tur_sembol(arg, "/cikar")
    d = izleme_oku(_izleme_yolu(bot))
    if s not in d[tur]:
        return f"{s} izleme listende yok."
    d[tur].remove(s)
    izleme_yaz(d, _izleme_yolu(bot))
    return f"{s} izleme listesinden çıkarıldı."


def k_liste(bot, arg: list[str]) -> str:
    d = izleme_oku(_izleme_yolu(bot))
    if not d["hisse"] and not d["fon"]:
        return "İzleme listen boş.\nEkle: /ekle AAPL · /ekle fon AU1"
    out = ["<b>İzleme listem</b>"]
    if d["hisse"]:
        out += ["", f"<b>Hisseler</b> <i>({KURAL})</i>"]
        son_gun = None
        for s in d["hisse"]:
            r = hisse_tavsiye(bot, s)
            if r is None:
                out.append(f"⚪ <b>{s}</b> veri yok")
                continue
            g, _, t, _, _ = r
            son_gun = g["tarih"]
            out.append(f"{EMOJI[t['etiket']]} <b>{s}</b> {t['etiket']} {skor(t['skor'])} · {sayi(g['kapanis'])} $ · "
                       f"20 seans {yuzde(g['d20'])}")
        if son_gun:
            out.append(i(f"veri {son_gun[8:10]}.{son_gun[5:7]} kapanışı"))
    if d["fon"]:
        from fon_analiz import KURAL as FON_KURAL
        from fon_komutlari import _kaynak as fon_kaynak, _puanli
        veri_gunu, p = _puanli(bot)
        _, kayit = fon_kaynak(bot)
        out += ["", f"<b>Fonlar</b> <i>({FON_KURAL}, veri {veri_gunu[8:10]}.{veri_gunu[5:7]})</i>"]
        for kod in d["fon"]:
            sat = p[p["kod"] == kod]
            if sat.empty:
                out.append(f"⚪ <b>{esc(kod)}</b> TEFAS'ta yok")
                continue
            s = sat.iloc[0]
            t = kayit.al_ya_da_hesapla("fon", kod, veri_gunu, FON_KURAL, lambda s=s: {
                "etiket": s["etiket"], "skor": float(s["skor"]),
                "ayrinti": {k: (None if pd.isna(s[k]) else float(s[k])) for k in ("g1a", "g3a", "g6a", "g1y", "gyb")}})
            out.append(f"{EMOJI[t['etiket']]} <b>{esc(kod)}</b> {t['etiket']} {skor(t['skor'])} · 1 ay "
                       f"{yuzde(None if pd.isna(s['g1a']) else s['g1a'] / 100)} · {esc(s['sinif'])}")
    out += ["", "Ayrıntı: /analiz SEMBOL · /fon KOD"]
    return "\n".join(out)


# ----------------------------------------------------------------------------- günlük görev
def g_hisse_gunluk(bot) -> list[str]:
    """Günlük: S&P 500'ün tamamı + izleme listesindeki hisseler için tavsiyeyi (yoksa) kaydet -> karne izi."""
    hv, kayit = _kaynak(bot)
    panel, spy, dagilim, uyeler, _ = _baglam(bot)
    zaman = bot.simdi().isoformat(timespec="seconds")
    veri_gunu = pd.Timestamp(spy["date"].max()).date().isoformat()
    with sqlite3.connect(kayit.yol) as db:
        var = db.execute("SELECT COUNT(*) FROM tavsiyeler WHERE tur='hisse' AND kural=? AND veri_gunu=?",
                         (KURAL, veri_gunu)).fetchone()[0]
    if var >= 0.9 * len(uyeler):                     # bu veri günü zaten kaydedilmiş (sabah görevi / /tara)
        return []
    satirlar = []
    son_seans = pd.Timestamp(spy["date"].max())
    for s, df in panel[panel["sembol"] != "SPY"].groupby("sembol", sort=False):
        if pd.Timestamp(df["date"].max()) < son_seans:
            continue                                 # işlem görmüyor (birleşme / borsadan çekilme): kayda girmez
        try:
            g = gostergeler(df, spy)
        except Exception:
            continue
        my = yuzdelik(g["mom"], dagilim)
        etiket, skor, b = puanla(g, my)
        satirlar.append(("hisse", s, g["tarih"], KURAL, etiket, float(skor),
                         json.dumps({"kapanis": g["kapanis"], "mom_yuzde": None if pd.isna(my) else round(my, 4),
                                     "bilesen": {ad: p for ad, p, _ in b}}, ensure_ascii=False), zaman))
    with sqlite3.connect(kayit.yol) as db:
        db.executemany("INSERT OR IGNORE INTO tavsiyeler VALUES (?,?,?,?,?,?,?,?)", satirlar)
    for s in izleme_oku(_izleme_yolu(bot))["hisse"]:
        try:
            hisse_tavsiye(bot, s)                     # panel dışındakiler de kaydedilsin
        except Exception:
            pass
    return []


KOMUTLAR = {
    "/analiz": (k_analiz, "hisse analizi ve tavsiye: /analiz SEMBOL"),
    "/haber": (k_haber, "hisse haberleri ve Türkçe özet: /haber SEMBOL"),
    "/liste": (k_liste, "izleme listesi ve bugünkü tavsiyeler"),
    "/ekle": (k_ekle, "listeye ekle: /ekle AAPL · /ekle fon AU1"),
    "/cikar": (k_cikar, "listeden çıkar: /cikar AAPL · /cikar fon AU1"),
}
GOREVLER = {"gunluk": [g_hisse_gunluk]}
