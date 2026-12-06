"""
rapor_komutlari.py — Faz 6, Adım 6.4: zamanlanmış raporlar, /tara ve /karne

Görevler (telegram_bot zamanlayıcısı):
  sabah    (pzt–cmt 09:30 TSİ) : karne kayıtları + izleme listesi özeti (tavsiyesi değişenler) + S&P 500 özeti
  saatlik  (ABD seansında)     : izleme listesindeki hisselerde sert hareket (±%5, ±%10 ...) uyarısı
  haftalik (pazar 20:00 TSİ)   : karne + haftalık fon raporu (sınıf liderleri)

Günlük kararlılık korunur: gün içi uyarı tavsiyeyi DEĞİŞTİRMEZ; tavsiyeler yalnız tamamlanmış kapanışla,
kayıttan okunur. Uyarı aynı gün aynı seviye için bir kez gönderilir (durum: data/bot_durum.json).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pandas as pd

from bicim import EMOJI, esc, i, pre, sayi, skor, yuzde
from fon_analiz import KURAL as FON_KURAL, PPF, puanla, ppf_maskesi
from fon_komutlari import _kaynak as fon_kaynak, _puanli, g_fon_gunluk
from hisse_analiz import KURAL as HISSE_KURAL
from hisse_komutlari import (_baglam, _izleme_yolu, _kaynak as hisse_kaynak, g_hisse_gunluk, hisse_tavsiye,
                             izleme_oku)
from hisse_veri import ET, TSI, seans_acik
from karne import MIN_ANLAMLI, UFUKLAR, fon_karne, hisse_karne

GUNLER = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
UYARI_ADIM = 0.05


def _gg_aa(iso: str) -> str:
    return f"{iso[8:10]}.{iso[5:7]}"


# ----------------------------------------------------------------------------- kayıt sorguları
def _kayitlar(yol, tur: str, kural: str, veri_gunu: str | None = None) -> pd.DataFrame:
    q = "SELECT sembol, veri_gunu, etiket, skor, ayrinti FROM tavsiyeler WHERE tur=? AND kural=?"
    a: tuple = (tur, kural)
    if veri_gunu:
        q += " AND veri_gunu=?"
        a += (veri_gunu,)
    with sqlite3.connect(yol) as db:
        return pd.DataFrame(db.execute(q, a).fetchall(), columns=["sembol", "veri_gunu", "etiket", "skor", "ayrinti"])


TAM_GUN_ESIK = {"hisse": 200, "fon": 300}     # bir veri gününün "tam kayıt günü" sayılması için en az kayıt


def _tam_gunler(yol, tur: str, kural: str) -> list[str]:
    """Günlük toplu kaydın yapıldığı veri günleri. Tek tük kayıtlı günler (işlemden kalkmış hissenin son günü,
    elle sorgu) karne ve 'önceki gün' karşılaştırmasına girmez."""
    with sqlite3.connect(yol) as db:
        r = db.execute("SELECT veri_gunu FROM tavsiyeler WHERE tur=? AND kural=? GROUP BY veri_gunu "
                       "HAVING COUNT(*) >= ? ORDER BY veri_gunu", (tur, kural, TAM_GUN_ESIK[tur])).fetchall()
    return [x[0] for x in r]


def _onceki_gun(yol, tur: str, kural: str, veri_gunu: str) -> str | None:
    onceki = [g for g in _tam_gunler(yol, tur, kural) if g < veri_gunu]
    return onceki[-1] if onceki else None


def _onceki_etiket(yol, tur: str, sembol: str, kural: str, veri_gunu: str) -> str | None:
    with sqlite3.connect(yol) as db:
        r = db.execute("SELECT etiket FROM tavsiyeler WHERE tur=? AND sembol=? AND kural=? AND veri_gunu<? "
                       "ORDER BY veri_gunu DESC LIMIT 1", (tur, sembol, kural, veri_gunu)).fetchone()
    return r[0] if r else None


# ----------------------------------------------------------------------------- S&P 500 taraması
def sp_durum(bot) -> dict:
    """Bugünkü (son kapanış) S&P 500 tavsiyeleri + önceki güne göre değişenler."""
    g_hisse_gunluk(bot)                                     # kayıt yoksa üretir (veri günü başına bir kez)
    _, kayit = hisse_kaynak(bot)
    panel, spy, _, uyeler, _ = _baglam(bot)
    veri_gunu = pd.Timestamp(spy["date"].max()).date().isoformat()
    bugun = _kayitlar(kayit.yol, "hisse", HISSE_KURAL, veri_gunu)
    bugun = bugun[bugun["sembol"].isin(uyeler)].copy()
    bugun["mom"] = bugun["ayrinti"].map(lambda a: (json.loads(a or "{}").get("mom_yuzde")))
    onceki_gun = _onceki_gun(kayit.yol, "hisse", HISSE_KURAL, veri_gunu)
    yeni_al = yeni_sat = None
    if onceki_gun:
        onceki = _kayitlar(kayit.yol, "hisse", HISSE_KURAL, onceki_gun).set_index("sembol")["etiket"]
        dun = bugun["sembol"].map(onceki)
        yeni_al = bugun[(bugun["etiket"] == "AL") & dun.notna() & (dun != "AL")]
        yeni_sat = bugun[(bugun["etiket"] == "SAT") & dun.notna() & (dun != "SAT")]
    sc = spy.sort_values("date")["close"]
    rejim = bool(sc.iloc[-1] > sc.tail(200).mean()) if len(sc) >= 200 else None
    return {"veri_gunu": veri_gunu, "bugun": bugun, "onceki_gun": onceki_gun, "yeni_al": yeni_al,
            "yeni_sat": yeni_sat, "rejim": rejim}


def _sirala(df: pd.DataFrame, artan: bool = False) -> pd.DataFrame:
    return df.assign(_m=df["mom"].fillna(0.5)).sort_values(["skor", "_m"], ascending=[artan, artan])


def _hisse_satiri(r) -> str:
    m = "" if r["mom"] is None or pd.isna(r["mom"]) else (
        f" · mom. üst %{max(1, round(100 * (1 - r['mom'])))}" if r["mom"] >= 0.5 else f" · mom. alt %{max(1, round(100 * r['mom']))}")
    return f"{EMOJI[r['etiket']]} <b>{esc(r['sembol'])}</b> {skor(r['skor'])}{m}"


def _rejim_satiri(rejim) -> str:
    if rejim is None:
        return ""
    return ("📈 Piyasa: SPY 200g ortalamanın üstünde (yükselen eğilim)" if rejim else
            "⚠️ Piyasa: SPY 200g ortalamanın altında (düşüş eğilimi) → AL sinyalleri daha sık başarısız olur")


def k_tara(bot, arg: list[str]) -> str:
    d = sp_durum(bot)
    b = d["bugun"]
    say = b["etiket"].value_counts()
    out = ["🔎 <b>S&amp;P 500 taraması</b>", i(f"{_gg_aa(d['veri_gunu'])} kapanışı · {HISSE_KURAL} · {len(b)} hisse"),
           f"🟢 AL {say.get('AL', 0)} · 🟡 TUT {say.get('TUT', 0)} · 🔴 SAT {say.get('SAT', 0)}"]
    if _rejim_satiri(d["rejim"]):
        out.append(_rejim_satiri(d["rejim"]))
    if d["onceki_gun"] is None:
        out += ["", i("Önceki gün kaydı yok; AL'a / SAT'a dönenler bir sonraki kapanıştan itibaren görünür.")]
    else:
        for baslik, df, artan in (("Yeni AL", d["yeni_al"], False), ("Yeni SAT", d["yeni_sat"], True)):
            out += ["", f"<b>{baslik}</b> <i>({_gg_aa(d['onceki_gun'])} kapanışına göre, {len(df)} hisse)</i>"]
            out += [_hisse_satiri(r) for _, r in _sirala(df, artan).head(10).iterrows()] or ["—"]
    guclu = _sirala(b[b["etiket"] == "AL"]).head(10)
    out += ["", "<b>En güçlü AL'lar</b> <i>(skor, sonra momentum)</i>"]
    out += [_hisse_satiri(r) for _, r in guclu.iterrows()] or ["— bugün AL yok"]
    out += ["", "Ayrıntı: /analiz SEMBOL"]
    return "\n".join(out)


# ----------------------------------------------------------------------------- izleme listesi özeti
def _izleme_ozeti(bot) -> tuple[list[str], str | None, str | None]:
    d = izleme_oku(_izleme_yolu(bot))
    out, hisse_gun, fon_gun = [], None, None
    _, kayit = hisse_kaynak(bot)
    for s in d["hisse"]:
        r = hisse_tavsiye(bot, s)
        if r is None:
            out.append(f"⚪ <b>{esc(s)}</b> veri yok")
            continue
        g, _, t, _, _ = r
        hisse_gun = g["tarih"]
        once = _onceki_etiket(kayit.yol, "hisse", s, HISSE_KURAL, g["tarih"])
        out.append(_degisim_satiri(s, t, once))
    if d["fon"]:
        fon_gun, p = _puanli(bot)
        _, fkayit = fon_kaynak(bot)
        for kod in d["fon"]:
            sat = p[p["kod"] == kod]
            if sat.empty:
                out.append(f"⚪ <b>{esc(kod)}</b> TEFAS'ta yok")
                continue
            s = sat.iloc[0]
            t = fkayit.al_ya_da_hesapla("fon", kod, fon_gun, FON_KURAL, lambda s=s: {
                "etiket": s["etiket"], "skor": float(s["skor"]), "ayrinti": {}})
            once = _onceki_etiket(fkayit.yol, "fon", kod, FON_KURAL, fon_gun)
            out.append(_degisim_satiri(kod, t, once))
    return out, hisse_gun, fon_gun


def _degisim_satiri(ad: str, t: dict, once: str | None) -> str:
    if once and once != t["etiket"]:
        return f"🔄 {EMOJI[t['etiket']]} <b>{esc(ad)}</b> {once} → <b>{t['etiket']}</b> {skor(t['skor'])}"
    return f"{EMOJI[t['etiket']]} <b>{esc(ad)}</b> {t['etiket']} {skor(t['skor'])}"


def g_sabah(bot) -> list[str]:
    """Pzt–Cmt 09:30: kayıtlar (karne izi) + izleme listesi + S&P 500 özeti."""
    for g in (g_fon_gunluk, g_hisse_gunluk):
        try:
            g(bot)
        except Exception:
            pass
    simdi = bot.simdi()
    out = [f"☀️ <b>Sabah özeti</b> · {simdi:%d.%m} {GUNLER[simdi.weekday()]}"]
    try:
        satir, hg, fg = _izleme_ozeti(bot)
    except ValueError as e:
        satir, hg, fg = [f"⚠️ İzleme listesi hazırlanamadı: {esc(e)}"], None, None
    if satir:
        out += ["", "<b>İzleme listen</b>"] + satir
        notlar = ([f"hisse {_gg_aa(hg)} kapanışı"] if hg else []) + ([f"fon {_gg_aa(fg)}"] if fg else [])
        if notlar:
            out.append(i("veri: " + " · ".join(notlar) + " · 🔄 = tavsiye değişti"))
    else:
        out += ["", "İzleme listen boş — /ekle AAPL · /ekle fon AU1"]
    try:
        d = sp_durum(bot)
        durum = bot.durum()
        if durum.get("son_sabah_hisse_gunu") == d["veri_gunu"]:
            out += ["", "<b>S&amp;P 500</b>", i(f"Yeni ABD kapanışı yok (son: {_gg_aa(d['veri_gunu'])}); "
                                                  "tavsiyeler aynı.")]
        else:
            say = d["bugun"]["etiket"].value_counts()
            out += ["", f"<b>S&amp;P 500</b> <i>({_gg_aa(d['veri_gunu'])} kapanışı)</i>",
                    f"🟢 AL {say.get('AL', 0)} · 🟡 TUT {say.get('TUT', 0)} · 🔴 SAT {say.get('SAT', 0)}"]
            for ad, df, artan in (("Yeni AL", d["yeni_al"], False), ("Yeni SAT", d["yeni_sat"], True)):
                if df is not None and len(df):
                    isimler = ", ".join(esc(s) for s in _sirala(df, artan)["sembol"].head(8))
                    out.append(f"{ad} ({len(df)}): {isimler}" + (" …" if len(df) > 8 else ""))
            if _rejim_satiri(d["rejim"]):
                out.append(_rejim_satiri(d["rejim"]))
            durum["son_sabah_hisse_gunu"] = d["veri_gunu"]
            bot.durum_yaz(durum)
    except ValueError as e:
        out += ["", f"⚠️ S&amp;P 500 verisi alınamadı: {esc(e)}"]
    out += ["", "Ayrıntı: /liste · /tara · /karne"]
    return ["\n".join(out)]


# ----------------------------------------------------------------------------- seans içi uyarı
def g_seans_uyari(bot) -> list[str]:
    """Saatlik (yalnız ABD seansı açıkken): izleme listesindeki hisselerde ±%5 adımlı sert hareket."""
    simdi = bot.simdi()
    if not seans_acik(simdi):
        return []
    semboller = izleme_oku(_izleme_yolu(bot))["hisse"]
    if not semboller:
        return []
    hv, _ = hisse_kaynak(bot)
    try:
        anlik = hv.anlik_getir(semboller)
    except Exception:
        return []
    ny = (simdi.replace(tzinfo=TSI) if simdi.tzinfo is None else simdi).astimezone(ET)
    bugun = ny.date().isoformat()
    durum = bot.durum()
    st = durum.get("seans_uyari", {})
    if st.get("gun") != bugun:
        st = {"gun": bugun, "seviye": {}}
    satir = []
    for s in semboller:
        a = anlik.get(s)
        if not a or not a.get("onceki_kapanis"):
            continue
        if datetime.fromisoformat(a["zaman"].replace("Z", "+00:00")).astimezone(ET).date().isoformat() != bugun:
            continue                                        # bugün işlem yok (tatil) -> eski fiyat, uyarı yok
        deg = a["fiyat"] / a["onceki_kapanis"] - 1
        seviye = int(abs(deg) // UYARI_ADIM) * (1 if deg >= 0 else -1)
        once = st["seviye"].get(s, 0)
        if seviye == 0 or (abs(seviye) <= abs(once) and (seviye > 0) == (once > 0)):
            continue
        st["seviye"][s] = seviye
        ok = "🔺" if deg > 0 else "🔻"
        satir.append(f"{ok} <b>{esc(s)}</b> {yuzde(deg)} · {sayi(a['fiyat'])} $ <i>(önceki kapanış "
                     f"{sayi(a['onceki_kapanis'])})</i>")
        try:
            r = hisse_tavsiye(bot, s)
            if r:
                g, _, t, _, _ = r
                satir.append(f"   Tavsiye: {EMOJI[t['etiket']]} {t['etiket']} {skor(t['skor'])} "
                             f"<i>({_gg_aa(g['tarih'])} kapanışına göre)</i>")
        except Exception:
            pass
    durum["seans_uyari"] = st
    bot.durum_yaz(durum)
    if not satir:
        return []
    return ["\n".join([f"⚡ <b>Sert hareket</b> · ABD seansı {ny:%H:%M} NY ({simdi:%H:%M} TSİ)", ""] + satir + [
        "", i("Gün içi hareket tavsiyeyi değiştirmez; yeni tavsiye ABD kapanışından sonra hesaplanır. "
              "Fiyat: IEX (yaklaşık).")])]


# ----------------------------------------------------------------------------- karne
def _karne_tablosu(oz: pd.DataFrame) -> list[str]:
    satir = [f"{'':4}{'n':>5} {'ort.':>6} {'±':>5} {'isabet':>7}"]
    for _, r in oz.iterrows():
        ort = f"{r['ort'] * 100:+.1f}".replace(".", ",").replace("-", "−")
        gv = "—" if pd.isna(r["se"]) else f"{2 * r['se'] * 100:.1f}".replace(".", ",")
        isb = "—" if pd.isna(r["isabet"]) else f"%{r['isabet'] * 100:.0f}"
        satir.append(f"{r['etiket']:<4}{int(r['n']):>5} {ort:>6} {gv:>5} {isb:>7}")
    return satir


def _fon_anliklar(bot) -> dict[str, pd.DataFrame]:
    fv, _ = fon_kaynak(bot)
    out = {}
    for f in sorted(fv.dizin.glob("*.parquet")):
        try:
            out[f.stem] = puanla(pd.read_parquet(f))
        except Exception:
            continue
    return out


def k_karne(bot, arg: list[str]) -> str:
    _, kayit = hisse_kaynak(bot)
    out = ["📊 <b>Karne</b> — tavsiyeler sonra ne getirdi?"]
    hk = _kayitlar(kayit.yol, "hisse", HISSE_KURAL)
    hk = hk[hk["veri_gunu"].isin(_tam_gunler(kayit.yol, "hisse", HISSE_KURAL))]
    out += ["", f"<b>Hisse</b> <i>({HISSE_KURAL} · SPY'a göre fazla getiri, %)</i>"]
    if hk.empty:
        out.append(i("Henüz kayıt yok."))
    else:
        try:
            panel = _baglam(bot)[0]
        except ValueError as e:
            panel = None
            out.append(f"⚠️ Fiyat verisi alınamadı: {esc(e)}")
        if panel is not None:
            for h, ad in UFUKLAR:
                oz, n_gun = hisse_karne(hk, panel, h)
                if oz.empty:
                    ilk = (pd.Timestamp(hk["veri_gunu"].min()) + pd.offsets.BDay(h)).date().isoformat()
                    out.append(f"{ad}: ölçüm yok — ilk sonuç ~{_gg_aa(ilk)} kapanışından sonra")
                else:
                    out += [f"{ad} sonra <i>({n_gun} ölçüm günü)</i>", pre(_karne_tablosu(oz))]
    fk = _kayitlar(kayit.yol, "fon", FON_KURAL)
    fk = fk[fk["veri_gunu"].isin(_tam_gunler(kayit.yol, "fon", FON_KURAL))]
    out += ["", f"<b>Fon</b> <i>({FON_KURAL} · para piyasasına göre fazla getiri, %, 1 ay)</i>"]
    if fk.empty:
        out.append(i("Henüz kayıt yok."))
    else:
        oz, n_gun = fon_karne(fk, _fon_anliklar(bot), ppf_maskesi)
        if oz.empty:
            ilk = (pd.Timestamp(fk["veri_gunu"].min()) + pd.Timedelta(days=30)).date().isoformat()
            out.append(f"Ölçüm yok — ilk sonuç ~{_gg_aa(ilk)} sonrası")
        else:
            out += [f"1 ay sonra <i>({n_gun} ölçüm günü)</i>", pre(_karne_tablosu(oz))]
    out += ["", i(f"isabet: AL'da kıyası geçen, SAT'ta gerisinde kalan oranı. ± ≈ %95 güven aralığı (iyimser: aynı "
                  f"gündeki hisseler birbirine bağlı). n < {MIN_ANLAMLI} iken sonuç tesadüf olabilir.")]
    return "\n".join(out)


# ----------------------------------------------------------------------------- haftalık
def g_haftalik(bot) -> list[str]:
    mesajlar = [k_karne(bot, [])]
    try:
        veri_gunu, p = _puanli(bot)
    except ValueError:
        return mesajlar
    out = [f"📅 <b>Haftalık fon raporu</b> · veri {_gg_aa(veri_gunu)}", i(f"{FON_KURAL} · sınıf başına en güçlü 2 fon")]
    siniflar = (p.groupby("sinif")["etiket"].apply(lambda e: (e == "AL").sum()).sort_values(ascending=False))
    for sinif, n_al in siniflar.items():
        g = p[p["sinif"] == sinif]
        en = g.sort_values(["skor", "g6a"], ascending=False).head(2)
        out += ["", f"<b>{esc(sinif)}</b> <i>({len(g)} fon · 🟢 {n_al})</i>"]
        for _, r in en.iterrows():
            out.append(f"{EMOJI[r['etiket']]} <b>{esc(r['kod'])}</b> {skor(r['skor'])} · 6 ay {yuzde(r['g6a'] / 100, 0)}"
                       f" · 1 yıl {yuzde(r['g1y'] / 100, 0) if pd.notna(r['g1y']) else '—'}")
    if (p["sinif"] == PPF).any():
        out += ["", i("Para piyasası fonları nakit park yeridir (en fazla TUT).")]
    out += ["", "Ayrıntı: /fon KOD · /fon_tara SINIF"]
    mesajlar.append("\n".join(out))
    return mesajlar


KOMUTLAR = {
    "/tara": (k_tara, "S&P 500: bugün AL'a / SAT'a dönenler, en güçlü AL'lar"),
    "/karne": (k_karne, "tavsiyelerin ölçülen isabeti (hisse ve fon)"),
}
GOREVLER = {"sabah": [g_sabah], "saatlik": [g_seans_uyari], "haftalik": [g_haftalik]}


if __name__ == "__main__":
    # Sunucuda deneme:  python src/rapor_komutlari.py   (Telegram'a göndermez, ekrana yazar)
    from pathlib import Path

    from bicim import duz
    from telegram_bot import Bot

    class Ekran:
        def gonder(self, c, m):
            print(duz(m))
    kok = Path(__file__).resolve().parent.parent
    bot = Bot(Ekran(), None, durum_yolu=kok / "data" / "deneme_durum.json", komutlar=KOMUTLAR)
    print(duz(k_tara(bot, [])), "\n" + "-" * 40)
    print(duz(g_sabah(bot)[0]), "\n" + "-" * 40)
    print(duz(k_karne(bot, [])), "\n" + "-" * 40)
    hv, _ = hisse_kaynak(bot)
    semboller = izleme_oku(_izleme_yolu(bot))["hisse"] or ["AAPL"]
    print(f"Gün içi fiyat (IEX) denemesi {semboller}:")
    for s, a in hv.anlik_getir(semboller).items():
        print(f"  {s}: {a['fiyat']:.2f} $ · {a['zaman'][:16]} UTC · önceki kapanış {a['onceki_kapanis']:.2f} "
              f"({(a['fiyat'] / a['onceki_kapanis'] - 1) * 100:+.1f}%)")
