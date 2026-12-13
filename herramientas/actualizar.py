"""Descarga diaria de datos y cálculo de métricas propias del Observatorio JJ.

Uso:  python herramientas/actualizar.py --salida sitio/data --historico historico
Solo usa fuentes públicas gratuitas sin clave: FRED (CSV público), BCE, Banco Mundial,
FMI DataMapper, OCDE y los datos de Robert Shiller. Si una fuente falla, se registra
en estado.json y el resto sigue; nunca se rellenan huecos con valores inventados.
"""
import argparse
import datetime as dt
import io
import json
import math
import os
import re
import sys
import time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(__file__))
from catalogo import CATEGORIAS, ESTADOS, MAPAS, SERIES  # noqa: E402

UA = {"User-Agent": "observatorio-jj/1.0 (datos publicos; github.com/juanjo2004jv-dev/observatorio)"}
S = requests.Session()
S.headers.update(UA)
ERRORES = {}
HOY = dt.datetime.now(ZoneInfo("Europe/Madrid"))


def get(url, intentos=3, timeout=45, **kw):
    ultimo = None
    for i in range(intentos):
        try:
            r = S.get(url, timeout=timeout, **kw)
            if r.status_code == 200:
                return r
            ultimo = f"HTTP {r.status_code}"
            if r.status_code in (400, 404):
                break
        except requests.RequestException as e:  # noqa: PERF203
            ultimo = type(e).__name__
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"{ultimo} en {url}")


# ---------------------------------------------------------------- descargas
def fred(codigo):
    r = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={codigo}")
    df = pd.read_csv(io.StringIO(r.text))
    col_f = df.columns[0]
    s = pd.to_numeric(df[codigo], errors="coerce")
    s.index = pd.to_datetime(df[col_f])
    s = s.dropna()
    if s.empty:
        raise RuntimeError("serie vacía")
    return s


def ecb(codigo):
    flujo, clave = codigo.split("/", 1)
    r = get(f"https://data-api.ecb.europa.eu/service/data/{flujo}/{clave}?format=csvdata")
    df = pd.read_csv(io.StringIO(r.text))
    per = df["TIME_PERIOD"].astype(str)
    if per.str.match(r"^\d{4}-\d{2}$").all():
        idx = pd.to_datetime(per + "-01")
    elif per.str.contains("W").any():
        idx = pd.to_datetime(per.str.replace("-W", "-W") + "-3", format="%G-W%V-%u")
    else:
        idx = pd.to_datetime(per)
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values, index=idx).dropna().sort_index()
    if s.empty:
        raise RuntimeError("serie vacía")
    return s


def ecb_empalme(codigo):
    viejo, nuevo = codigo.split("|")
    partes = []
    for c in (viejo, nuevo):
        try:
            partes.append(ecb(c))
        except Exception:  # noqa: BLE001
            pass
    if not partes:
        raise RuntimeError("ninguna de las dos series del BCE respondió")
    s = pd.concat(partes)
    return s[~s.index.duplicated(keep="last")].sort_index()


def eurostat(codigo):
    tabla, filtro = codigo.split("?")
    r = get(f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{tabla}?{filtro}&format=JSON&lang=EN")
    j = r.json()
    tiempo = j["dimension"]["time"]["category"]["index"]  # {"1997-01": 0, ...}
    inv = {v: k for k, v in tiempo.items()}
    vals = {inv[int(k) % len(inv)]: v for k, v in j["value"].items()}
    s = pd.Series(vals)
    s.index = pd.to_datetime([k.replace("M", "-") + "-01" if "M" in k else k + "-01" for k in s.index])
    s = s.sort_index().dropna()
    if s.empty:
        raise RuntimeError("serie vacía")
    return s


def wb(codigo):
    r = get(f"https://api.worldbank.org/v2/country/all/indicator/{codigo}?format=json&per_page=30000&date=1960:{HOY.year}")
    j = r.json()
    if len(j) < 2 or not j[1]:
        raise RuntimeError("sin datos")
    panel = {}
    for o in j[1]:
        iso = o.get("countryiso3code")
        if not iso or o.get("value") is None:
            continue
        panel.setdefault(iso, {})[int(o["date"])] = round(float(o["value"]), 4)
    nombres = {o["countryiso3code"]: o["country"]["value"] for o in j[1] if o.get("countryiso3code")}
    return panel, nombres


def imf(codigo):
    r = get(f"https://www.imf.org/external/datamapper/api/v1/{codigo}")
    vals = r.json()["values"][codigo]
    panel = {}
    for iso, serie in vals.items():
        for anyo, v in serie.items():
            if v is not None and int(anyo) <= HOY.year - 1:
                panel.setdefault(iso, {})[int(anyo)] = round(float(v), 4)
    return panel, {}


def oecd_cli():
    paises = "USA+G20+EA20+OECD+DEU+ESP+FRA+ITA+GBR+JPN+CHN+IND+BRA+CAN+AUS+KOR"
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_CLI,/"
           f"{paises}.M.LI...AA...H?startPeriod=1955-01&dimensionAtObservation=AllDimensions&format=csvfile")
    r = get(url, timeout=120)
    df = pd.read_csv(io.StringIO(r.text))
    out = {}
    for area, g in df.groupby("REF_AREA"):
        s = pd.Series(pd.to_numeric(g["OBS_VALUE"], errors="coerce").values,
                      index=pd.to_datetime(g["TIME_PERIOD"].astype(str) + "-01")).dropna().sort_index()
        out[area] = s
    if not out:
        raise RuntimeError("sin datos")
    return out


def shiller():
    urls = []
    try:
        h = get("https://shillerdata.com/", timeout=60).text
        for u in re.findall(r'(?:https?:)?//[^"\'\s]+?ie_data\.xls[^"\'\s]*', h):
            urls.append(("https:" + u if u.startswith("//") else u).replace("&amp;", "&"))
    except Exception:  # noqa: BLE001
        pass
    urls = list(dict.fromkeys(urls)) + ["http://www.econ.yale.edu/~shiller/data/ie_data.xls"]
    raw, ultimo, origen = None, None, None
    for u in urls:
        try:
            raw = pd.read_excel(io.BytesIO(get(u, timeout=120).content), sheet_name="Data", header=None)
            origen = u
            break
        except Exception as e:  # noqa: BLE001
            ultimo = e
    if raw is None:
        raise RuntimeError(f"Shiller no disponible: {ultimo}")
    col0 = pd.to_numeric(raw[0], errors="coerce")
    primera = int(col0[(col0 > 1800) & (col0 < 2200)].index[0])
    cab = [" ".join(str(x).strip() for x in raw.iloc[:primera, c] if str(x).strip() not in ("", "nan")) for c in raw.columns]
    print("Shiller:", origen, "| cabeceras:", [f"{i}:{c}" for i, c in enumerate(cab) if c][:24], flush=True)
    datos = raw.iloc[primera:]
    fecha = pd.to_numeric(datos[0], errors="coerce")
    ok = fecha.notna() & (fecha > 1800)
    datos, fecha = datos[ok], fecha[ok]
    anyo = fecha.astype(int)
    mes = ((fecha - anyo) * 100).round().astype(int).clip(1, 12)
    idx = pd.to_datetime(dict(year=anyo, month=mes, day=1))

    def busca(cond):
        for i, c in enumerate(cab):
            t = c.lower().split()
            if i > 0 and cond(c.lower(), t):
                return i
        return None
    cols = {
        "P": busca(lambda c, t: t[-1:] == ["p"]),
        "D": busca(lambda c, t: t[-1:] == ["d"]),
        "E": busca(lambda c, t: t[-1:] == ["e"]),
        "CPI": busca(lambda c, t: "cpi" in t),
        "GS10": busca(lambda c, t: "gs10" in c),
        "RealP": busca(lambda c, t: "real" in t and "price" in t and "total" not in c and "tr" not in t and "return" not in c),
        "CAPE": busca(lambda c, t: "cape" in c and "tr" not in t and "total" not in c and "excess" not in c and "yield" not in c),
        "TR_CAPE": busca(lambda c, t: "cape" in c and ("tr" in t or "total" in c) and "excess" not in c and "yield" not in c),
        "ECY": busca(lambda c, t: "excess" in c and "yield" in c),
    }
    print("Shiller columnas:", cols, flush=True)
    out = {}
    for k, c in cols.items():
        if c is not None:
            out[k] = pd.Series(pd.to_numeric(datos[c], errors="coerce").values, index=idx).dropna()
    out["_origen"] = origen
    return out


# ---------------------------------------------------------------- utilidades
def a_lista(s, dec=4):
    s = s.dropna()
    return {"f": [d.strftime("%Y-%m-%d") for d in s.index], "v": [round(float(x), dec) for x in s.values]}


def guardar(ruta, obj):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def mensual(s, como="mean"):
    s = s.dropna()
    r = s.resample("MS")
    return (r.mean() if como == "mean" else r.last()).dropna()


def yoy(s):
    s = s.dropna()
    freq = pd.infer_freq(s.index[-24:]) if len(s) > 24 else None
    m = mensual(s, "mean")
    return (m / m.shift(12) - 1) * 100


def percentil_expansivo(s, minimo=60):
    """Percentil (0-1) de cada valor frente a toda la historia anterior y propia (sin mirar al futuro)."""
    s = s.dropna()
    v = s.values
    out = np.full(len(v), np.nan)
    for i in range(minimo - 1, len(v)):
        h = v[: i + 1]
        out[i] = (np.sum(h < v[i]) + 0.5 * np.sum(h == v[i])) / len(h)
    return pd.Series(out, index=s.index).dropna()


def episodios(binaria):
    """Lista de (inicio, fin) de tramos con valor True."""
    eps, ini, prev = [], None, None
    for d, x in binaria.items():
        if x and ini is None:
            ini = d
        if not x and ini is not None:
            eps.append((ini, prev))
            ini = None
        prev = d
    if ini is not None:
        eps.append((ini, None))
    return eps


def f(d):
    return None if d is None or (isinstance(d, float) and math.isnan(d)) else d.strftime("%Y-%m-%d")


def r(x, n=2):
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(float(x), n)


# ---------------------------------------------------------------- principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default="sitio/data")
    ap.add_argument("--historico", default="historico")
    ap.add_argument("--rapido", action="store_true", help="solo unas series (pruebas)")
    a = ap.parse_args()
    out = a.salida
    series = {}
    meta = []
    lista = SERIES[:12] if a.rapido else SERIES
    # FRED tarda ~10 s por serie: descarga en paralelo moderado (6 a la vez)
    from concurrent.futures import ThreadPoolExecutor
    trabajos = [(e["id"], e["fuente"], e["codigo"]) for e in lista]
    trabajos += [(f"EST_{st}", "fred", f"{st}UR") for st in ([] if a.rapido else ESTADOS)]

    def bajar(t):
        id_, fuente, cod = t
        try:
            return id_, {"fred": fred, "ecb": ecb, "ecb_empalme": ecb_empalme, "eurostat": eurostat}[fuente](cod), None
        except Exception as ex:  # noqa: BLE001
            return id_, None, str(ex)[:200]

    with ThreadPoolExecutor(max_workers=6) as pool:
        bajadas = {i: (s_, err) for i, s_, err in pool.map(bajar, trabajos)}
    for e in lista:
        s_, err = bajadas[e["id"]]
        if s_ is not None:
            series[e["id"]] = s_
            guardar(f"{out}/series/{e['id']}.json", a_lista(s_))
            meta.append({**e, "ok": True, "n": len(s_), "inicio": f(s_.index[0]), "ultima": f(s_.index[-1]),
                         "valor": r(s_.iloc[-1], 4)})
        else:
            ERRORES[e["id"]] = err
            meta.append({**e, "ok": False, "error": err})
        print(("OK " if s_ is not None else "ERR"), e["id"], err or "", flush=True)

    # ---- paro por estado
    estados = {}
    for st in ([] if a.rapido else ESTADOS):
        s_, err = bajadas[f"EST_{st}"]
        if s_ is not None:
            estados[st] = s_
        else:
            ERRORES[f"{st}UR"] = err
    if estados:
        df = pd.DataFrame(estados).dropna(how="all")
        guardar(f"{out}/mapas/eeuu_paro.json", {
            "nombre": "Tasa de paro por estado", "unidad": "%", "fuente": "BLS vía FRED ({ST}UR)",
            "fechas": [f(d) for d in df.index], "valores": {k: [r(x, 1) for x in df[k]] for k in df.columns}})
        sube = (df > df.shift(12)).sum(axis=1).where(df.shift(12).notna().any(axis=1))
        # Regla de Sahm por estado (cálculo propio con la fórmula pública de Sahm)
        m3 = df.rolling(3).mean()
        sahm = m3 - m3.rolling(12).min().shift(1)
        sahm = sahm.where(sahm.notna())
        activ = (sahm >= 0.5).sum(axis=1).where(sahm.notna().any(axis=1))
        for id_, s, nom in [("calc_estados_sube", sube, "Nº de estados con paro mayor que hace 12 meses"),
                            ("calc_estados_sahm", activ, "Nº de estados con la regla de Sahm activada (≥ 0,5, cálculo propio)")]:
            s = s.dropna()
            series[id_] = s
            guardar(f"{out}/series/{id_}.json", a_lista(s, 0))
            meta.append(dict(id=id_, fuente="calc", codigo="propio", nombre=nom, cat="paro", unidad="estados",
                             trans="nivel", ok=True, n=len(s), inicio=f(s.index[0]), ultima=f(s.index[-1]),
                             valor=r(s.iloc[-1], 0)))
        guardar(f"{out}/mapas/eeuu_sahm.json", {
            "nombre": "Regla de Sahm por estado (cálculo propio)", "unidad": "p.p.", "fuente": "Cálculo propio sobre BLS/FRED",
            "fechas": [f(d) for d in sahm.index], "valores": {k: [r(x, 2) for x in sahm[k]] for k in sahm.columns}})

    # ---- derivadas
    deriv = derivadas(series, meta, out)
    # ---- mapas mundiales
    for m in ([] if a.rapido else MAPAS):
        try:
            panel, nombres = wb(m["codigo"]) if m["fuente"] == "wb" else imf(m["codigo"])
            guardar(f"{out}/mapas/{m['id']}.json", {**m, "panel": panel})
        except Exception as ex:  # noqa: BLE001
            ERRORES[m["id"]] = str(ex)[:200]
        time.sleep(0.5)
    # ---- OCDE CLI
    if not a.rapido:
        try:
            cli = oecd_cli()
            for area, s in cli.items():
                id_ = f"OCDE_CLI_{area}"
                series[id_] = s
                guardar(f"{out}/series/{id_}.json", a_lista(s, 3))
                meta.append(dict(id=id_, fuente="oecd", codigo=f"DF_CLI {area}", nombre=f"Indicador adelantado compuesto OCDE (CLI): {area}",
                                 cat="recesion", unidad="índice (100 = tendencia)", trans="nivel", ok=True, n=len(s),
                                 inicio=f(s.index[0]), ultima=f(s.index[-1]), valor=r(s.iloc[-1], 2)))
        except Exception as ex:  # noqa: BLE001
            ERRORES["OCDE_CLI"] = str(ex)[:200]
    # ---- Shiller / S&P 500
    tablas = {}
    if not a.rapido:
        try:
            tablas.update(sp500(shiller(), series, meta, out))
        except Exception as ex:  # noqa: BLE001
            ERRORES["SHILLER"] = str(ex)[:300]
    tablas.update(tablas_macro(series))

    # ---- paneles de riesgo
    paneles = {}
    try:
        paneles["recesion"] = riesgo_recesion(series, out)
    except Exception as ex:  # noqa: BLE001
        ERRORES["panel_recesion"] = repr(ex)[:300]
    try:
        paneles["liquidez"] = riesgo_liquidez(series, out)
    except Exception as ex:  # noqa: BLE001
        ERRORES["panel_liquidez"] = repr(ex)[:300]
    paneles["indicadores"] = panel_indicadores(series, meta)
    guardar(f"{out}/paneles.json", paneles)
    guardar(f"{out}/tablas.json", tablas)

    # ---- calendario: novedades detectadas frente a la ejecución anterior
    hist = a.historico
    os.makedirs(hist, exist_ok=True)
    ruta_ult = f"{hist}/ultimas_fechas.json"
    previas = json.load(open(ruta_ult, encoding="utf-8")) if os.path.exists(ruta_ult) else {}
    novedades_previas = json.load(open(f"{hist}/novedades.json", encoding="utf-8")) if os.path.exists(f"{hist}/novedades.json") else []
    actuales = {m["id"]: m.get("ultima") for m in meta if m.get("ok")}
    nuevas = []
    for m in meta:
        if m.get("ok") and previas.get(m["id"]) and m["ultima"] != previas[m["id"]]:
            nuevas.append({"detectado": HOY.strftime("%Y-%m-%d"), "id": m["id"], "nombre": m["nombre"],
                           "periodo": m["ultima"], "valor": m["valor"], "unidad": m["unidad"]})
    novedades = (nuevas + novedades_previas)[:400]
    guardar(ruta_ult, {**previas, **actuales})
    guardar(f"{hist}/novedades.json", novedades)
    guardar(f"{out}/novedades.json", novedades)

    # ---- histórico propio de puntuaciones (crece cada día)
    fila = {"fecha": HOY.strftime("%Y-%m-%d"),
            "riesgo_recesion": paneles.get("recesion", {}).get("total"),
            "riesgo_liquidez": paneles.get("liquidez", {}).get("total")}
    for k, v in paneles.get("recesion", {}).get("categorias", {}).items():
        fila[f"rec_{k}"] = v.get("valor")
    ruta_p = f"{hist}/puntuaciones.csv"
    dfp = pd.read_csv(ruta_p) if os.path.exists(ruta_p) else pd.DataFrame()
    dfp = pd.concat([dfp[dfp.get("fecha", pd.Series(dtype=str)) != fila["fecha"]] if not dfp.empty else dfp,
                     pd.DataFrame([fila])], ignore_index=True)
    dfp.to_csv(ruta_p, index=False)
    import shutil
    shutil.copy(ruta_p, f"{out}/puntuaciones.csv")

    guardar(f"{out}/catalogo.json", {
        "actualizado": HOY.strftime("%Y-%m-%d %H:%M"), "categorias": CATEGORIAS, "series": meta,
        "mapas": [{k: v for k, v in m.items()} for m in MAPAS], "errores": ERRORES})
    ok = sum(1 for m in meta if m.get("ok"))
    print(f"Series OK: {ok}/{len(meta)}  Errores: {len(ERRORES)}")
    for k, v in ERRORES.items():
        print("  ERROR", k, v)
    # Falla el workflow solo si cae casi todo (fuente caída), no por series sueltas
    if ok < 0.7 * len(meta):
        sys.exit(1)


def nueva(series, meta, out, id_, s, nombre, cat, unidad, dec=4, nota=None, trans="nivel"):
    s = s.dropna()
    if s.empty:
        return
    series[id_] = s
    guardar(f"{out}/series/{id_}.json", a_lista(s, dec))
    d = dict(id=id_, fuente="calc", codigo="propio", nombre=nombre, cat=cat, unidad=unidad, trans=trans, ok=True,
             n=len(s), inicio=f(s.index[0]), ultima=f(s.index[-1]), valor=r(s.iloc[-1], dec))
    if nota:
        d["nota"] = nota
    meta.append(d)


def derivadas(S_, meta, out):
    # Liquidez neta de la Fed = activos totales − TGA − ON RRP (miles de millones $)
    if all(k in S_ for k in ("WALCL", "WTREGEN", "RRPONTSYD")):
        w = S_["WALCL"] / 1000
        tga = S_["WTREGEN"].reindex(w.index, method="ffill") / 1000
        rrp = S_["RRPONTSYD"].reindex(S_["RRPONTSYD"].index.union(w.index)).ffill().reindex(w.index).fillna(0)
        rrp = rrp.where(w.index >= S_["RRPONTSYD"].index[0], 0)
        ln = (w - tga - rrp).dropna()
        nueva(S_, meta, out, "calc_liquidez_neta", ln, "Liquidez neta de la Fed (activos − TGA − ON RRP)", "propias",
              "miles de millones $", 1, "Cálculo propio: WALCL/1000 − WTREGEN/1000 − RRPONTSYD (millones → miles de millones).")
    # M2 EE. UU. + zona euro en dólares
    if all(k in S_ for k in ("M2SL", "EZ_M2", "DEXUSEU")):
        fx = mensual(S_["DEXUSEU"])
        ez = (S_["EZ_M2"] / 1000 * fx.reindex(S_["EZ_M2"].index)).dropna()
        tot = (S_["M2SL"] + ez).dropna()
        nueva(S_, meta, out, "calc_m2_eeuu_ez", tot, "M2 EE. UU. + zona euro (en dólares)", "propias", "miles de millones $", 1,
              "Cálculo propio: M2SL + M2 zona euro (BCE) × dólares por euro (media mensual). No incluye China ni Japón.", "yoy")
    # Paro: subida desde el mínimo de 12 meses
    if "UNRATE" in S_:
        u = S_["UNRATE"]
        nueva(S_, meta, out, "calc_paro_desde_min", u - u.rolling(12).min(), "Tasa de paro menos su mínimo de 12 meses",
              "propias", "puntos porcentuales", 2)
    # Spreads 10a−3m con medias mensuales desde 1934/1953 (historia larga)
    if "GS10" in S_ and "TB3MS" in S_:
        nueva(S_, meta, out, "calc_10a_3m_mensual", (S_["GS10"] - S_["TB3MS"]).dropna(),
              "Diferencial 10 años − 3 meses (medias mensuales, desde 1953)", "propias", "puntos porcentuales", 2)
    # Tipo real de los fondos federales (Fed funds − IPC subyacente interanual)
    if "DFF" in S_ and "CPILFESL" in S_:
        nueva(S_, meta, out, "calc_fed_real", (mensual(S_["DFF"]) - yoy(S_["CPILFESL"])).dropna(),
              "Fed funds real (efectivo − IPC subyacente interanual)", "propias", "%", 2)
    # Diferencial de paro EE. UU. − zona euro
    if "UNRATE" in S_ and "EZ_PARO" in S_:
        nueva(S_, meta, out, "calc_paro_dif_ez", (S_["UNRATE"] - S_["EZ_PARO"]).dropna(),
              "Diferencial de paro EE. UU. − zona euro", "propias", "puntos porcentuales", 2)
    # Curva de tipos actual y pasada
    plazos = [("1M", "DGS1MO", 1 / 12), ("3M", "DGS3MO", .25), ("6M", "DGS6MO", .5), ("1A", "DGS1", 1), ("2A", "DGS2", 2),
              ("3A", "DGS3", 3), ("5A", "DGS5", 5), ("7A", "DGS7", 7), ("10A", "DGS10", 10), ("20A", "DGS20", 20), ("30A", "DGS30", 30)]
    curva = {"plazos": [p[0] for p in plazos], "fechas": {}}
    disp = [p for p in plazos if p[1] in S_]
    if disp:
        df = pd.DataFrame({p[0]: S_[p[1]] for p in disp}).dropna()
        ult = df.index[-1]
        for etiqueta, delta in [("hoy", 0), ("hace 1 mes", 30), ("hace 6 meses", 182), ("hace 1 año", 365), ("hace 2 años", 730)]:
            d = df.index[df.index <= ult - pd.Timedelta(days=delta)]
            if len(d):
                curva["fechas"][etiqueta] = {"fecha": f(d[-1]), "valores": [r(df.loc[d[-1]].get(p[0]), 3) for p in plazos]}
    # Días desde inversión / desinversión
    inv = {}
    for id_ in ("T10Y3M", "T10Y2Y", "calc_10a_3m_mensual"):
        if id_ not in S_:
            continue
        s = S_[id_].dropna()
        eps = episodios(s < 0)
        rec = S_.get("USREC")
        lista = []
        for ini, fin in eps:
            tramo = s[ini: fin] if fin is not None else s[ini:]
            dur = (tramo.index[-1] - ini).days
            if dur < 10 and id_ != "calc_10a_3m_mensual":
                continue  # inversiones de unos días: ruido
            sig = None
            if rec is not None:
                post = rec[(rec.index > ini) & (rec.index <= ini + pd.DateOffset(months=30))]
                if (post == 1).any():
                    sig = f(post[post == 1].index[0])
            lista.append({"inicio": f(ini), "fin": f(fin), "minimo": r(tramo.min(), 2), "dias": dur,
                          "recesion_inicio_en_30m": sig})
        ultimo = s.index[-1]
        invertida = bool(s.iloc[-1] < 0)
        cambios = s.index[(s < 0) != (s.shift(1) < 0)][1:]
        desde = cambios[-1] if len(cambios) else s.index[0]
        inv[id_] = {"invertida": invertida, "valor": r(s.iloc[-1], 2), "fecha": f(ultimo),
                    "dias_en_estado": (ultimo - desde).days, "desde": f(desde), "episodios": lista[::-1]}
    guardar(f"{out}/curva.json", {"curva": curva, "inversiones": inv})
    return True


def tablas_macro(S_):
    t = {}
    rec = S_.get("USREC")
    if rec is None:
        return t
    filas = []
    u = S_.get("UNRATE")
    pib = S_.get("GDPC1")
    for ini, fin in episodios(rec == 1):
        fila = {"inicio": f(ini), "fin": f(fin), "meses": None if fin is None else (fin.year - ini.year) * 12 + fin.month - ini.month + 1}
        if u is not None and ini >= u.index[0]:
            u0 = u[u.index <= ini]
            fin_v = (fin or u.index[-1]) + pd.DateOffset(months=18)
            tramo = u[(u.index >= ini) & (u.index <= fin_v)]
            if len(u0) and len(tramo):
                fila["paro_inicio"] = r(u0.iloc[-1], 1)
                fila["paro_max"] = r(tramo.max(), 1)
        if pib is not None and ini >= pib.index[0]:
            antes = pib[pib.index < ini]
            tramo = pib[(pib.index >= ini - pd.DateOffset(months=6)) & (pib.index <= (fin or pib.index[-1]) + pd.DateOffset(months=6))]
            if len(antes) and len(tramo):
                pico = max(antes.iloc[-1], tramo.iloc[0])
                fila["caida_pib"] = r((tramo.min() / pico - 1) * 100, 1)
        filas.append(fila)
    t["recesiones"] = filas[::-1]
    return t


def sp500(sh, S_, meta, out):
    t = {"sp_fuente": sh.pop("_origen", None)}
    P, D, E = sh.get("P"), sh.get("D"), sh.get("E")
    def add(id_, s, nom, uni, dec=3, nota="Datos de Robert Shiller (Yale), mensuales.", trans="nivel"):
        nueva(S_, meta, out, id_, s, nom, "sp500", uni, dec, nota, trans)
    if P is not None:
        add("sp_precio", P, "S&P 500 (precio medio mensual)", "puntos", 2, trans="nivel")
    if "CAPE" in sh:
        add("sp_cape", sh["CAPE"], "PER cíclico ajustado de Shiller (CAPE)", "veces")
    if "TR_CAPE" in sh:
        add("sp_tr_cape", sh["TR_CAPE"], "CAPE de retorno total", "veces")
    if "ECY" in sh:
        add("sp_ecy", sh["ECY"] * (100 if sh["ECY"].abs().median() < 1 else 1), "Rendimiento de exceso CAPE (ECY)", "%")
    if P is not None and D is not None:
        add("sp_div_yield", (D / P * 100), "Rentabilidad por dividendo", "%")
    if P is not None and E is not None:
        add("sp_earn_yield", (E / P * 100), "Rentabilidad por beneficios (E/P)", "%")
        add("sp_per", (P / E), "PER (beneficios de 12 meses)", "veces")
        if "GS10" in sh:
            add("sp_prima_riesgo", (E / P * 100 - sh["GS10"]), "Prima de riesgo simple (E/P − bono 10 años)", "p.p.", 2,
                "Cálculo propio sobre datos de Shiller: rentabilidad por beneficios menos el bono a 10 años.")
    if "RealP" in sh:
        add("sp_precio_real", sh["RealP"], "S&P 500 en términos reales", "puntos (dólares de hoy)", 2)
        rp = sh["RealP"].dropna()
        ratio = np.log(rp / rp.rolling(120).mean())
        riesgo = percentil_expansivo(ratio.dropna(), 120)
        add("sp_riesgo", riesgo, "Riesgo S&P 500 (propio, 0-1)", "0-1", 3,
            "Método propio: percentil histórico (sin mirar al futuro) de la distancia del precio real a su media de 10 años. No es la métrica de ningún tercero.")
    if P is not None:
        p = P.dropna()
        # Mercados bajistas (caída ≥ 20 % desde máximo, con precios medios mensuales)
        bajistas, pico_f, pico_v, en_baja, valle_f, valle_v = [], p.index[0], p.iloc[0], False, None, None
        for d, v in p.items():
            if not en_baja:
                if v > pico_v:
                    pico_f, pico_v = d, v
                elif v <= pico_v * 0.8:
                    en_baja, valle_f, valle_v = True, d, v
            else:
                if v < valle_v:
                    valle_f, valle_v = d, v
                if v > pico_v:
                    bajistas.append((pico_f, pico_v, valle_f, valle_v, d))
                    en_baja, pico_f, pico_v = False, d, v
        if en_baja:
            bajistas.append((pico_f, pico_v, valle_f, valle_v, None))
        filas = []
        for i, (pf, pv, vf, vv, rec) in enumerate(bajistas):
            sig_pico = bajistas[i + 1][0] if i + 1 < len(bajistas) else None
            alc = None
            if sig_pico is not None:
                alc = (p[sig_pico] / vv - 1) * 100
            filas.append({"pico": f(pf), "valle": f(vf), "caida": r((vv / pv - 1) * 100, 1),
                          "meses_caida": (vf.year - pf.year) * 12 + vf.month - pf.month, "recuperado": f(rec),
                          "subida_siguiente": r(alc, 1), "pico_siguiente": f(sig_pico)})
        t["sp_bajistas"] = filas[::-1]
        # ROI tras inversión de la curva 10a−3m (mensual, desde 1953)
        if "calc_10a_3m_mensual" in S_:
            sp = S_["calc_10a_3m_mensual"]
            ini_inv = [d for d in sp.index[1:] if sp[d] < 0 and (sp[sp.index < d].tail(3) >= 0).all()]
            filas = []
            for d in ini_inv:
                if d not in p.index:
                    continue
                fila = {"inversion": f(d)}
                for m in (6, 12, 18, 24):
                    dd = d + pd.DateOffset(months=m)
                    fila[f"roi_{m}m"] = r((p[dd] / p[d] - 1) * 100, 1) if dd in p.index else None
                tramo = p[(p.index > d) & (p.index <= d + pd.DateOffset(months=36))]
                if len(tramo):
                    fila["hasta_minimo"] = r((tramo.min() / p[d] - 1) * 100, 1)
                    fila["fecha_minimo"] = f(tramo.idxmin())
                filas.append(fila)
            t["sp_tras_inversion"] = filas[::-1]
        # ROI por año natural
        anual = p.groupby(p.index.year).last()
        t["sp_roi_anual"] = [{"anyo": int(y), "roi": r((anual[y] / anual[y - 1] - 1) * 100, 1)} for y in anual.index[1:]][::-1]
    return t


def riesgo_compuesto(categorias, S_, out, nombre_fichero, minimo=60):
    """categorias: {clave: (nombre, [(id_indicador, nombre, serie_mensual, signo)])}; signo +1 = más alto, más riesgo."""
    res = {"categorias": {}, "indicadores": []}
    cat_hist = {}
    for clave, (nom, inds) in categorias.items():
        pcts = []
        for id_, nomi, s, signo in inds:
            if s is None or s.dropna().empty:
                continue
            s = s.dropna()
            p = percentil_expansivo(s * signo, minimo)
            if p.empty:
                continue
            pcts.append(p.rename(id_))
            res["indicadores"].append({"id": id_, "nombre": nomi, "categoria": clave, "valor": r(s.iloc[-1], 3),
                                       "fecha": f(s.index[-1]), "riesgo": r(p.iloc[-1], 3),
                                       "sentido": "más alto = más riesgo" if signo > 0 else "más bajo = más riesgo"})
        if pcts:
            df = pd.concat(pcts, axis=1).ffill(limit=3)
            cs = df.mean(axis=1, skipna=True).dropna()
            cat_hist[clave] = cs
            res["categorias"][clave] = {"nombre": nom, "valor": r(cs.iloc[-1], 3), "fecha": f(cs.index[-1]), "n": len(pcts)}
    tot = pd.concat(cat_hist.values(), axis=1).ffill(limit=3).mean(axis=1).dropna()
    # solo desde que hay al menos la mitad de categorías
    cuenta = pd.concat(cat_hist.values(), axis=1).notna().sum(axis=1)
    tot = tot[cuenta.reindex(tot.index) >= max(2, len(cat_hist) // 2)]
    res["total"] = r(tot.iloc[-1], 3)
    res["fecha"] = f(tot.index[-1])
    hist = {"total": a_lista(tot, 3), "categorias": {k: a_lista(v, 3) for k, v in cat_hist.items()}}
    guardar(f"{out}/{nombre_fichero}", hist)
    return res, tot


def riesgo_recesion(S_, out):
    g = S_.get
    def m(id_, como="mean"):
        return mensual(g(id_), como) if g(id_) is not None else None
    def cambio(id_, meses=12):
        s = m(id_)
        return None if s is None else (s / s.shift(meses) - 1) * 100
    nom = m("PAYEMS", "last")
    cats = {
        "empleo": ("Empleo", [
            ("SAHMREALTIME", "Regla de Sahm", m("SAHMREALTIME"), +1),
            ("calc_paro_desde_min", "Paro sobre su mínimo de 12 meses", m("calc_paro_desde_min"), +1),
            ("IC4WSA_yoy", "Solicitudes iniciales (media 4 sem.), interanual", cambio("IC4WSA"), +1),
            ("PAYEMS_3m", "Nóminas: creación media de 3 meses", None if nom is None else nom.diff().rolling(3).mean(), -1),
            ("calc_estados_sube", "Estados con el paro subiendo", m("calc_estados_sube"), +1),
        ]),
        "curva": ("Curva de tipos", [
            ("T10Y3M", "10 años − 3 meses", m("calc_10a_3m_mensual") if g("calc_10a_3m_mensual") is not None else m("T10Y3M"), -1),
            ("T10Y2Y", "10 años − 2 años", m("T10Y2Y"), -1),
            ("calc_fed_real", "Fed funds real", m("calc_fed_real"), +1),
        ]),
        "credito": ("Crédito y condiciones financieras", [
            ("BAA10Y", "Diferencial Baa − 10 años", m("BAA10Y"), +1),
            ("NFCI", "Condiciones financieras (NFCI)", m("NFCI"), +1),
            ("STLFSI4", "Estrés financiero St. Louis", m("STLFSI4"), +1),
        ]),
        "actividad": ("Actividad", [
            ("INDPRO_yoy", "Producción industrial, interanual", cambio("INDPRO"), -1),
            ("RRSFS_yoy", "Ventas minoristas reales, interanual", cambio("RRSFS"), -1),
            ("CFNAIMA3", "Actividad nacional Chicago (3 m)", m("CFNAIMA3"), -1),
            ("PERMIT_yoy", "Permisos de vivienda, interanual", cambio("PERMIT"), -1),
        ]),
        "inflacion": ("Inflación", [
            ("PCEPILFE_yoy", "PCE subyacente, interanual", cambio("PCEPILFE"), +1),
            ("CPIAUCSL_yoy", "IPC general, interanual", cambio("CPIAUCSL"), +1),
        ]),
        "sentimiento": ("Sentimiento e incertidumbre", [
            ("UMCSENT", "Confianza del consumidor Michigan", m("UMCSENT"), -1),
            ("USEPUINDXM", "Incertidumbre de política económica", m("USEPUINDXM"), +1),
            ("VIXCLS", "VIX", m("VIXCLS"), +1),
        ]),
    }
    res, tot = riesgo_compuesto(cats, S_, out, "riesgo_recesion.json", 120)
    # Contraste histórico honesto: puntuación media en los 12 meses previos a cada recesión NBER
    rec = g("USREC")
    if rec is not None:
        filas = []
        for ini, fin in episodios(rec == 1):
            pre = tot[(tot.index >= ini - pd.DateOffset(months=12)) & (tot.index < ini)]
            if len(pre) >= 6:
                filas.append({"recesion": f(ini), "media_12m_previos": r(pre.mean(), 3), "max_12m_previos": r(pre.max(), 3)})
        res["contraste"] = {"recesiones": filas, "media_global": r(tot.mean(), 3),
                            "pct_meses_sobre_0_6": r((tot > 0.6).mean() * 100, 1)}
    return res


def riesgo_liquidez(S_, out):
    g = S_.get
    def m(id_):
        return mensual(g(id_)) if g(id_) is not None else None
    ln = m("calc_liquidez_neta")
    cats = {
        "fed": ("Liquidez de la Fed", [
            ("liq_neta_6m", "Liquidez neta: variación 6 meses", None if ln is None else (ln / ln.shift(6) - 1) * 100, -1),
            ("WRESBAL", "Reservas bancarias", m("WRESBAL"), -1),
        ]),
        "dinero": ("Oferta monetaria", [
            ("M2_yoy", "M2 EE. UU., interanual", None if m("M2SL") is None else (m("M2SL") / m("M2SL").shift(12) - 1) * 100, -1),
            ("M2EZ_yoy", "M2 EE. UU. + zona euro, interanual",
             None if m("calc_m2_eeuu_ez") is None else (m("calc_m2_eeuu_ez") / m("calc_m2_eeuu_ez").shift(12) - 1) * 100, -1),
        ]),
        "condiciones": ("Condiciones financieras", [
            ("NFCI", "NFCI", m("NFCI"), +1),
            ("BAA10Y", "Diferencial Baa − 10 años", m("BAA10Y"), +1),
        ]),
        "precio": ("Precio del dinero y dólar", [
            ("DFII10", "Tipo real 10 años", m("DFII10"), +1),
            ("dolar_yoy", "Dólar amplio, interanual",
             None if m("DTWEXBGS") is None else (m("DTWEXBGS") / m("DTWEXBGS").shift(12) - 1) * 100, +1),
        ]),
    }
    res, _ = riesgo_compuesto(cats, S_, out, "riesgo_liquidez.json", 60)
    return res


def panel_indicadores(S_, meta):
    filas = []
    for m in meta:
        if not m.get("ok") or m["id"] not in S_ or m["id"] == "USREC":
            continue
        s = S_[m["id"]].dropna()
        v = yoy(s).dropna() if m.get("trans") == "yoy" else s
        if len(v) < 24:
            continue
        ult = v.iloc[-1]
        pct = (np.sum(v.values < ult) + 0.5 * np.sum(v.values == ult)) / len(v)
        hace = v[v.index <= v.index[-1] - pd.DateOffset(years=1)]
        filas.append({"id": m["id"], "nombre": m["nombre"], "cat": m["cat"], "medida": "interanual %" if m.get("trans") == "yoy" else m["unidad"],
                      "valor": r(ult, 3), "fecha": f(v.index[-1]), "hace_1a": r(hace.iloc[-1], 3) if len(hace) else None,
                      "percentil": r(pct, 3), "min": r(v.min(), 3), "max": r(v.max(), 3), "desde": f(v.index[0])})
    return filas


if __name__ == "__main__":
    main()
