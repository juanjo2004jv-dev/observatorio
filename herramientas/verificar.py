"""Control de calidad independiente (otro "departamento").

No reutiliza el código de actualizar.py: vuelve a descargar una muestra de series por
otra vía (csv a mano, sin pandas), recalcula a mano las cifras derivadas clave y las
compara con lo publicado en sitio/data. Escribe data/verificacion.json; la web lo muestra.
Uso: python herramientas/verificar.py --datos sitio/data
"""
import argparse
import csv
import datetime as dt
import io
import json
import random
import requests

UA = {"User-Agent": "observatorio-jj/1.0 (verificador; github.com/juanjo2004jv-dev/observatorio)"}
FIJAS = ["UNRATE", "CPIAUCSL", "DGS10", "WALCL", "WTREGEN", "RRPONTSYD", "T10Y3M"]


def bajar(url):
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    return r.text


def fred_csv(cod, extra=""):
    filas = list(csv.reader(io.StringIO(bajar(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={cod}{extra}"))))[1:]
    return [(f, float(v)) for f, v in filas if v not in (".", "")]


def bajar_muestra(ruta):
    """Fase 1 (antes de la descarga principal, para no coincidir con su ráfaga de peticiones)."""
    import os
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from catalogo import SERIES
    fred = [e["codigo"] for e in SERIES if e["fuente"] == "fred" and e["codigo"] not in FIJAS]
    cods = FIJAS + random.Random(dt.date.today().toordinal()).sample(fred, 5)
    muestra = {}
    for c in cods:
        try:
            muestra[c] = fred_csv(c)
        except Exception as e:  # noqa: BLE001
            muestra[c] = str(e)
    try:
        muestra["CPIAUCSL_pc1"] = fred_csv("CPIAUCSL", "&transformation=pc1")
    except Exception as e:  # noqa: BLE001
        muestra["CPIAUCSL_pc1"] = str(e)
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump(muestra, fh)
    print("Muestra descargada:", {k: (len(v) if isinstance(v, list) else v) for k, v in muestra.items()})


def leer(datos, ruta):
    with open(f"{datos}/{ruta}", encoding="utf-8") as fh:
        return json.load(fh)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", default="sitio/data")
    ap.add_argument("--muestra", default="muestra_verificacion.json")
    ap.add_argument("--fase", choices=["bajar", "comparar"], default="comparar")
    a = ap.parse_args()
    if a.fase == "bajar":
        bajar_muestra(a.muestra)
        return
    with open(a.muestra, encoding="utf-8") as fh:
        M = json.load(fh)

    def fred_csv(cod, extra=""):  # noqa: F811 — en la fase de comparación se lee la muestra ya bajada
        v = M.get(cod + ("_pc1" if "pc1" in extra else ""))
        if not isinstance(v, list):
            raise RuntimeError(v or "no está en la muestra")
        return [tuple(x) for x in v]
    cat = leer(a.datos, "catalogo.json")
    comprobaciones = []

    def anota(nombre, ok, detalle):
        comprobaciones.append({"comprobacion": nombre, "ok": bool(ok), "detalle": detalle})
        print("OK " if ok else "FALLO", nombre, "·", detalle, flush=True)

    # 1) Muestra aleatoria + fijas: último dato publicado = último dato en la fuente
    muestra = [s for s in cat["series"] if s.get("ok") and s["fuente"] == "fred" and s["codigo"] in M]
    for s in muestra:
        try:
            obs = fred_csv(s["codigo"])
            f, v = obs[-1]
            ok = f == s["ultima"] and abs(v - s["valor"]) <= 1e-3 * max(1, abs(v))
            anota(f"Último dato de {s['id']}", ok, f"fuente {f} = {v}; publicado {s['ultima']} = {s['valor']}")
        except Exception as e:  # noqa: BLE001
            anota(f"Último dato de {s['id']}", False, f"no se pudo descargar: {e}")

    # 2) Interanual del IPC recalculado a mano y contrastado con la transformación propia de FRED (pc1)
    try:
        cpi = fred_csv("CPIAUCSL")
        f, v = cpi[-1]
        f12 = f"{int(f[:4]) - 1}{f[4:]}"
        v12 = dict(cpi)[f12]
        mano = (v / v12 - 1) * 100
        p = {r["id"]: r for r in leer(a.datos, "paneles.json")["indicadores"]}["CPIAUCSL"]
        ok = abs(mano - p["valor"]) < 0.01
        detalle = f"a mano {mano:.3f} % vs publicado {p['valor']} % ({f})"
        try:
            pc1 = dict(fred_csv("CPIAUCSL", "&transformation=pc1"))
            if f in pc1:
                ok = ok and abs(pc1[f] - mano) < 0.01
                detalle += f"; FRED pc1 {pc1[f]:.3f} %"
        except Exception:  # noqa: BLE001
            detalle += "; FRED pc1 no disponible"
        anota("IPC interanual", ok, detalle)
    except Exception as e:  # noqa: BLE001
        anota("IPC interanual", False, str(e))

    # 3) Liquidez neta recalculada a mano para la última fecha de WALCL
    try:
        w, t, r = fred_csv("WALCL"), dict(fred_csv("WTREGEN")), fred_csv("RRPONTSYD")
        f, wv = w[-1]
        rrp = [v for d, v in r if d <= f][-1]
        mano = wv / 1000 - t[f] / 1000 - rrp
        pub = leer(a.datos, "series/calc_liquidez_neta.json")
        ok = pub["f"][-1] == f and abs(pub["v"][-1] - mano) < 0.5
        anota("Liquidez neta de la Fed", ok, f"a mano {mano:,.1f} vs publicado {pub['v'][-1]:,.1f} mm$ ({f})")
    except Exception as e:  # noqa: BLE001
        anota("Liquidez neta de la Fed", False, str(e))

    # 4) Curva: los valores de "hoy" coinciden con las series brutas publicadas
    try:
        c = leer(a.datos, "curva.json")
        hoy = c["curva"]["fechas"]["hoy"]
        cods = ["DGS1MO", "DGS3MO", "DGS6MO", "DGS1", "DGS2", "DGS3", "DGS5", "DGS7", "DGS10", "DGS20", "DGS30"]
        mal = []
        for cod, v in zip(cods, hoy["valores"]):
            s = leer(a.datos, f"series/{cod}.json")
            d = dict(zip(s["f"], s["v"]))
            if v is not None and abs(d.get(hoy["fecha"], 1e9) - v) > 1e-3:
                mal.append(cod)
        anota("Curva de tipos (hoy)", not mal, f"fecha {hoy['fecha']}" + (f"; discrepan {mal}" if mal else "; 11 plazos coinciden"))
        inv = c["inversiones"].get("T10Y3M")
        if inv:
            s = leer(a.datos, "series/T10Y3M.json")
            ultimo = s["v"][-1] < 0
            i = len(s["v"]) - 1
            while i > 0 and (s["v"][i - 1] < 0) == ultimo:
                i -= 1
            dias = (dt.date.fromisoformat(s["f"][-1]) - dt.date.fromisoformat(s["f"][i])).days
            anota("Días en el estado actual (10a−3m)", dias == inv["dias_en_estado"] and ultimo == inv["invertida"],
                  f"a mano {dias} días ({'invertida' if ultimo else 'no invertida'}) vs publicado {inv['dias_en_estado']}")
    except Exception as e:  # noqa: BLE001
        anota("Curva de tipos", False, str(e))

    # 5) Rangos plausibles y frescura
    rangos = {"%": (-30, 100), "puntos porcentuales": (-15, 15)}
    raros = [f"{s['id']}={s['valor']}" for s in cat["series"] if s.get("ok") and s["unidad"] in rangos
             and not (rangos[s["unidad"]][0] <= s["valor"] <= rangos[s["unidad"]][1])]
    anota("Valores en rango plausible", not raros, "todos dentro de rango" if not raros else ", ".join(raros))
    hoy = dt.date.today()
    def limite(s):  # series anuales: margen mayor
        paso = (dt.date.fromisoformat(s["ultima"]) - dt.date.fromisoformat(s["inicio"])).days / max(1, s["n"] - 1)
        return 800 if paso > 300 else 550
    viejas = [f"{s['id']} ({s['ultima']})" for s in cat["series"] if s.get("ok") and
              (hoy - dt.date.fromisoformat(s["ultima"])).days > limite(s)]
    anota("Series sin datos nuevos en 18 meses", not viejas, "ninguna" if not viejas else ", ".join(viejas))

    res = {"fecha": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
           "total": len(comprobaciones), "correctas": sum(c["ok"] for c in comprobaciones), "comprobaciones": comprobaciones}
    with open(f"{a.datos}/verificacion.json", "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False)
    print(f"Verificación: {res['correctas']}/{res['total']} correctas")


if __name__ == "__main__":
    main()
