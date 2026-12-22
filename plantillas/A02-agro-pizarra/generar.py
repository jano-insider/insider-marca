#!/usr/bin/env python3
"""
Plantilla A02 - Insider AgroFinance · Pizarra de Rosario (historia 1080x1920).

Misma estructura que la placa de cierre H01, con la marca de AgroFinance.

Uso:
    python3 generar.py dato.json --kit /tmp/marca --salida /mnt/session/outputs --nombre pizarra-17-12

La ficha es el bloque DATO AGRO de pizarra TAL CUAL lo devuelve AgroFinance (contrato C21): puede ser el
archivo con la primera línea "DATO AGRO: pizarra" y el JSON debajo, o solo el JSON. Nadie reescribe los
números: la plantilla los toma del bloque y les da formato.

    {"cifra": "pizarra", "corte": "...", "consultado": "...", "fuente": "Bolsa de Comercio de Rosario",
     "estado": "ok", "valores": [{"grano": "soja", "ars_t": 485000, "usd_t": 336.5, "fecha": "2026-12-17"}, ...]}

Variación (opcional, todas las filas o ninguna): cada fila puede traer "ars_t_anterior", el precio de pizarra de la
rueda anterior (dato oficial de BCR, lo trae AgroFinance). La plantilla calcula la variación del $/t y pone la flecha.
Si además viene "var_pct" (número, ej. 1.25 o -0.8), tiene que coincidir con la calculada (tolerancia 0,05 puntos).

Controles (todo o nada; si algo está mal no genera y lista los errores):
- cifra = pizarra; estado = ok (un dato "demorado" no sale en una pieza pública).
- fuente oficial: tiene que ser la Bolsa de Comercio de Rosario (regla de fuentes oficiales, 12/12/2026).
- granos: soja, maíz y trigo, sin repetir; de 1 a 3 filas (si la pizarra no fijó un grano, esa fila no va).
- todas las filas de la misma fecha; precios mayores que cero.

Opcional --dolar: el bloque DATO AGRO "dolar mayorista" (BCRA) o "dolar oficial" (BNA; con compra y venta usa la venta) tal cual (estado ok, fuente
oficial, misma fecha que la pizarra). Agrega debajo de la tabla la línea "Dólar mayorista BCRA: $ X" (o "Dólar oficial BNA"), de referencia para
los US$/t. Si el bloque no pasa los controles, no se genera nada.

Requisitos: fuentes del kit instaladas (Insider Sans Expanded y Numans) y agro-logo-vertical-color.png en --kit.
"""
import argparse
import base64
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ANCHO, ALTO = 1080, 1920
CORAL, VIOLETA, BLANCO = "#EE7563", "#573D8B", "#FFFFFF"
TITULO = "Insider Sans Expanded"
CUERPO = "Numans"
LOGO = "agro-logo-vertical-color.png"
DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
GRANOS = {"soja": "SOJA", "maiz": "MAÍZ", "maíz": "MAÍZ", "trigo": "TRIGO"}
ORDEN = ["SOJA", "MAÍZ", "TRIGO"]
TOLERANCIA = 0.05
FUENTE_OFICIAL = re.compile(r"bolsa de comercio de rosario|\bbcr\b", re.I)


# ---------------------------------------------------------------- lectura y validación
def leer_bloque(texto):
    """Acepta el bloque con la línea 'DATO AGRO: pizarra' (con o sin comillas de bloque) o solo el JSON."""
    lineas = [l for l in texto.strip().splitlines() if not l.strip().startswith("```")]
    if lineas and lineas[0].strip().upper().startswith("DATO AGRO:"):
        cabecera = lineas[0].split(":", 1)[1].strip().lower()
        if cabecera != "pizarra":
            raise ValueError(f"el bloque es de '{cabecera}', no de pizarra.")
        lineas = lineas[1:]
    return json.loads("\n".join(lineas))


def numero(v):
    """485000 / 485000.0 / '485000' / '485.000,00' -> float. None si no es un número."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").strip().replace("$", "").replace("USD", "").replace("US$", "").strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    if re.fullmatch(r"\d{1,3}(\.\d{3})*(,\d+)?|\d+(,\d+)?", s):
        return float(s.replace(".", "").replace(",", "."))
    return None


def fecha_de(v):
    """'2026-12-17' o '17/12/2026' -> date. None si no es una fecha."""
    s = str(v or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def validar(d):
    e = []
    if not isinstance(d, dict):
        return ["El bloque tiene que ser un objeto JSON."]
    if str(d.get("cifra", "")).lower() != "pizarra":
        e.append("cifra: tiene que ser 'pizarra'.")
    if d.get("estado") != "ok":
        e.append(f"estado: '{d.get('estado')}'. Solo sale un dato en 'ok'; uno demorado no va en una pieza pública.")
    if not FUENTE_OFICIAL.search(str(d.get("fuente", ""))):
        e.append(f"fuente: '{d.get('fuente')}' no es la Bolsa de Comercio de Rosario (falta el dato oficial de pizarra).")
    valores = d.get("valores")
    if not isinstance(valores, list) or not 1 <= len(valores) <= 3:
        e.append("valores: entre 1 y 3 granos.")
        return e
    vistos, fechas = [], set()
    for i, v in enumerate(valores, 1):
        donde = f"valores[{i}]"
        if not isinstance(v, dict):
            e.append(f"{donde}: tiene que ser un objeto.")
            continue
        grano = GRANOS.get(str(v.get("grano", "")).strip().lower())
        if not grano:
            e.append(f"{donde}.grano: '{v.get('grano')}'. Van soja, maíz o trigo.")
        elif grano in vistos:
            e.append(f"{donde}.grano: {grano} repetido.")
        else:
            vistos.append(grano)
        for campo in ("ars_t", "usd_t"):
            n = numero(v.get(campo))
            if n is None or n <= 0:
                e.append(f"{donde}.{campo}: precio inválido ('{v.get(campo)}').")
        f = fecha_de(v.get("fecha"))
        if not f:
            e.append(f"{donde}.fecha: inválida ('{v.get('fecha')}'). Va AAAA-MM-DD.")
        else:
            fechas.add(f)
    if len(fechas) > 1:
        e.append("valores: todas las filas tienen que ser de la misma fecha de pizarra.")
    con_ant = [isinstance(v, dict) and v.get("ars_t_anterior") is not None for v in valores]
    if any(con_ant) and not all(con_ant):
        e.append("ars_t_anterior: va en todas las filas o en ninguna.")
    for i, v in enumerate(valores, 1):
        if not isinstance(v, dict):
            continue
        if v.get("var_pct") is not None and v.get("ars_t_anterior") is None:
            e.append(f"valores[{i}].var_pct: sin ars_t_anterior no se puede controlar. Mandá el precio anterior.")
        if v.get("ars_t_anterior") is None:
            continue
        ant, hoy = numero(v.get("ars_t_anterior")), numero(v.get("ars_t"))
        if ant is None or ant <= 0:
            e.append(f"valores[{i}].ars_t_anterior: precio inválido ('{v.get('ars_t_anterior')}').")
            continue
        if v.get("var_pct") is not None and hoy:
            informada = numero(v.get("var_pct")) if not isinstance(v.get("var_pct"), str) else numero(str(v["var_pct"]).replace("%", "").replace("-", "")) * (-1 if "-" in str(v["var_pct"]) else 1)
            calculada = (hoy / ant - 1) * 100
            if informada is None or abs(informada - calculada) > TOLERANCIA:
                e.append(f"valores[{i}].var_pct: informada {v.get('var_pct')} no coincide con la calculada {calculada:.2f}.")
    return e


DOLAR_FUENTES = [(re.compile(r"bcra|banco central", re.I), "Dólar mayorista BCRA", "BCRA"),
                 (re.compile(r"\bbna\b|banco (de la )?naci[oó]n", re.I), "Dólar oficial BNA", "BNA")]


def validar_dolar(dol, fecha_pizarra):
    """Devuelve (errores, etiqueta, sigla, valor)."""
    e = []
    if not isinstance(dol, dict):
        return ["dolar: el bloque tiene que ser un objeto JSON."], None, None, None
    cifra = str(dol.get("cifra", "")).lower()
    if cifra not in ("dolar mayorista", "dolar oficial"):
        e.append("dolar.cifra: tiene que ser 'dolar mayorista' (BCRA) o 'dolar oficial' (BNA).")
    if dol.get("estado") != "ok":
        e.append(f"dolar.estado: '{dol.get('estado')}'. Solo sale un dato en 'ok'.")
    etiqueta = sigla = None
    for rx, et, sg in DOLAR_FUENTES:
        if rx.search(str(dol.get("fuente", ""))):
            etiqueta, sigla = et, sg
            break
    if not etiqueta:
        e.append(f"dolar.fuente: '{dol.get('fuente')}' no es BCRA ni BNA (falta el dato oficial del dólar).")
    elif cifra == "dolar mayorista" and sigla != "BCRA":
        e.append("dolar: el mayorista tiene que venir del BCRA.")
    elif cifra == "dolar oficial" and sigla == "BCRA":
        etiqueta = "Dólar oficial BCRA"
    vals = dol.get("valores")
    if not isinstance(vals, list) or len(vals) != 1 or not isinstance(vals[0], dict):
        e.append("dolar.valores: tiene que traer un solo valor.")
        return e, etiqueta, sigla, None
    clave = "venta" if cifra == "dolar oficial" and "valor" not in vals[0] else "valor"
    if clave == "venta" and etiqueta:
        etiqueta += " (venta)"
    valor = numero(vals[0].get(clave))
    if valor is None or valor <= 0:
        e.append(f"dolar.{clave}: inválido ('{vals[0].get(clave)}').")
    f = fecha_de(vals[0].get("fecha"))
    if not f:
        e.append(f"dolar.fecha: inválida ('{vals[0].get('fecha')}').")
    elif fecha_pizarra and f != fecha_pizarra:
        e.append(f"dolar.fecha: {f:%d/%m/%Y} no es la fecha de la pizarra ({fecha_pizarra:%d/%m/%Y}).")
    return e, etiqueta, sigla, valor


def fuentes_instaladas():
    salida = subprocess.run(["fc-list"], capture_output=True, text=True).stdout
    return all(f in salida for f in ("Insider Sans Expanded", "Numans"))


# ---------------------------------------------------------------- formato
def pesos_enteros(n):
    """485000 -> '485.000' (pesos sin decimales, pedido de Jano 19/12/2026)."""
    return f"{round(n):,}".replace(",", ".")


def pesos(n):
    """485000 -> '485.000,00' (formato argentino, dos decimales)."""
    entero, dec = f"{n:,.2f}".split(".")
    return entero.replace(",", ".") + "," + dec


# ---------------------------------------------------------------- dibujo
def flecha(cx, cy, tendencia, color, tam=56):
    """Ícono de tendencia centrado en (cx, cy); el mismo de H01."""
    if tendencia == "igual":
        w, h = tam * 1.25, tam * 0.24
        return (f'<rect x="{cx - w/2:.1f}" y="{cy - h*1.35:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h/2:.1f}" fill="{color}"/>'
                f'<rect x="{cx - w/2:.1f}" y="{cy + h*0.35:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h/2:.1f}" fill="{color}"/>')
    s = tam / 2
    puntos = [(0, -s), (s, -0.05 * s), (0.42 * s, -0.05 * s), (0.42 * s, s),
              (-0.42 * s, s), (-0.42 * s, -0.05 * s), (-s, -0.05 * s)]
    if tendencia == "baja":
        puntos = [(x, -y) for x, y in puntos]
    p = " ".join(f"{cx + x:.1f},{cy + y:.1f}" for x, y in puntos)
    return f'<polygon points="{p}" fill="{color}"/>'


def logo(kit):
    datos = base64.b64encode((Path(kit) / LOGO).read_bytes()).decode()
    ancho = 210
    alto = round(ancho * 1626 / 1541)
    return (f'<image href="data:image/png;base64,{datos}" x="{(ANCHO - ancho) / 2:.0f}" y="1485" '
            f'width="{ancho}" height="{alto}"/>')


def armar_svg(d, kit, dolar=None):
    t = lambda s: escape(str(s))
    filas = sorted(({"grano": GRANOS[str(v["grano"]).strip().lower()], "ars": numero(v["ars_t"]),
                     "usd": numero(v["usd_t"]), "fecha": fecha_de(v["fecha"]),
                     "ant": numero(v["ars_t_anterior"]) if v.get("ars_t_anterior") is not None else None} for v in d["valores"]),
                   key=lambda f: ORDEN.index(f["grano"]))
    f = filas[0]["fecha"]
    fecha_txt = f"{DIAS[f.weekday()]} {f:%d/%m}"
    partes = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{ANCHO}" height="{ALTO}" viewBox="0 0 {ANCHO} {ALTO}">',
        '<style>text { font-feature-settings: "calt" 0; }</style>',
        '<!-- Insider AgroFinance · Plantilla A02 Pizarra de Rosario -->',
        f'<rect width="{ANCHO}" height="{ALTO}" fill="{BLANCO}"/>',
        f'<rect x="0" y="0" width="{ANCHO}" height="213" fill="{CORAL}"/>',
        f'<rect x="0" y="1836" width="{ANCHO}" height="84" fill="{CORAL}"/>',
        f'<text x="540" y="330" text-anchor="middle" font-family="{TITULO}" font-weight="700" font-size="58" fill="{CORAL}">PIZARRA DE ROSARIO</text>',
        f'<rect id="pildora" x="132" y="355" width="347" height="77" rx="38.5" fill="{VIOLETA}"/>',
        f'<text id="fecha" x="305.5" y="393.5" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" font-size="57.7" fill="{BLANCO}">{t(fecha_txt)}</text>',
        f'<text x="305.5" y="478" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" font-size="38" fill="{VIOLETA}">precio por tonelada</text>',
        f'<text x="540" y="636" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" font-size="83" fill="{VIOLETA}">Granos</text>',
        f'<rect x="409" y="690" width="262" height="4" rx="2" fill="{CORAL}"/>',
        # encabezados de columna
    ]
    con_var = filas[0]["ant"] is not None
    x_ars, x_usd = (530, 760) if con_var else (640, 1000)
    partes += [
        f'<text x="{x_ars}" y="800" text-anchor="end" dominant-baseline="central" font-family="{TITULO}" font-weight="700" font-size="30" fill="{CORAL}">$/t</text>',
        f'<text x="{x_usd}" y="800" text-anchor="end" dominant-baseline="central" font-family="{TITULO}" font-weight="700" font-size="30" fill="{CORAL}">US$/t</text>',
    ]
    if con_var:
        partes.append(f'<text x="1003" y="800" text-anchor="end" dominant-baseline="central" font-family="{TITULO}" font-weight="700" font-size="30" fill="{CORAL}">Var. $/t</text>')
    y, paso = 900, 140
    for fila in filas:
        partes += [
            f'<text x="72" y="{y}" dominant-baseline="central" font-family="{TITULO}" font-weight="700" font-size="40" fill="{VIOLETA}">{t(fila["grano"])}</text>',
            f'<text x="{x_ars}" y="{y}" text-anchor="end" dominant-baseline="central" font-family="{CUERPO}" font-size="44" fill="{VIOLETA}">$ {t(pesos_enteros(fila["ars"]))}</text>',
            f'<text x="{x_usd}" y="{y}" text-anchor="end" dominant-baseline="central" font-family="{CUERPO}" font-size="44" fill="{VIOLETA}">{t(pesos(fila["usd"]))}</text>',
        ]
        if con_var:
            var = (fila["ars"] / fila["ant"] - 1) * 100
            var_txt = f"{abs(var):.2f}".replace(".", ",") + "%"
            tendencia = "igual" if var_txt == "0,00%" else ("sube" if var > 0 else "baja")
            partes += [
                f'<text x="920" y="{y}" text-anchor="end" dominant-baseline="central" font-family="{CUERPO}" font-size="40" fill="{VIOLETA}">{t(var_txt)}</text>',
                flecha(975, y, tendencia, CORAL),
            ]
        y += paso
    sep = y - paso + 100
    partes.append(f'<rect x="132" y="{sep}" width="809" height="3" rx="1.5" fill="{CORAL}"/>')
    fuente_txt = "Fuente: Bolsa de Comercio de Rosario."
    if dolar:
        etiqueta, sigla, valor = dolar
        partes.append(f'<text x="540" y="{sep + 75}" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" '
                      f'font-size="38" fill="{VIOLETA}">{t(etiqueta)}: <tspan fill="{CORAL}">$ {t(pesos(valor))}</tspan></text>')
        fuente_txt = f"Fuentes: Bolsa de Comercio de Rosario (granos) y {sigla} (dólar)."
        sep += 75
    partes.append(f'<text x="540" y="{sep + 70}" text-anchor="middle" font-family="Insider Sans Expanded Light" font-style="italic" '
                  f'font-size="26" fill="{VIOLETA}">{t(fuente_txt)}</text>')
    partes.append(logo(kit))
    fecha_larga = f"{f:%d/%m/%Y}"
    partes += [
        f'<text x="540" y="1772" text-anchor="middle" font-family="{CUERPO}" font-size="24" fill="{CORAL}">*Valores de pizarra al {fecha_larga}. No constituyen recomendación de inversión.</text>',
        f'<text x="540" y="1810" text-anchor="middle" font-family="{CUERPO}" font-size="22" fill="{VIOLETA}">Un área de Insider Finance · Agente Productor CNV Mat. 1581</text>',
        "</svg>",
    ]
    return "\n".join(partes)


# ---------------------------------------------------------------- render
AJUSTES_JS = """
() => {
  const f = document.getElementById('fecha').getBBox();
  const p = document.getElementById('pildora');
  const w = f.width + 64;
  p.setAttribute('x', (305.5 - w / 2).toFixed(1));
  p.setAttribute('width', w.toFixed(1));
  return new XMLSerializer().serializeToString(document.documentElement);
}
"""


def render(svg, salida, nombre):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        nav = p.chromium.launch()
        pag = nav.new_page(viewport={"width": ANCHO, "height": ALTO})
        pag.set_content(svg)
        pag.wait_for_timeout(300)
        svg_final = pag.evaluate(AJUSTES_JS)
        pag.screenshot(path=str(salida / f"{nombre}.png"))
        nav.close()
    (salida / f"{nombre}.svg").write_text(svg_final, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Plantilla A02 - Pizarra de Rosario")
    ap.add_argument("datos")
    ap.add_argument("--kit", required=True, help="carpeta con agro-logo-vertical-color.png")
    ap.add_argument("--salida", required=True)
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--dolar", help="opcional: bloque DATO AGRO 'dolar mayorista' (BCRA) o 'dolar oficial' (BNA)")
    a = ap.parse_args()

    if not re.match(r"^[a-z0-9\-]{1,60}$", a.nombre):
        sys.exit("ERROR: --nombre solo minúsculas, números y guiones (máx. 60).")
    try:
        datos = leer_bloque(Path(a.datos).read_text(encoding="utf-8"))
    except Exception as ex:
        sys.exit(f"ERROR: no se pudo leer el bloque DATO AGRO: {ex}")
    errores = validar(datos)
    dolar = None
    if a.dolar:
        try:
            bloque = Path(a.dolar).read_text(encoding="utf-8")
            lineas = [l for l in bloque.strip().splitlines() if not l.strip().startswith("```")]
            if lineas and lineas[0].strip().upper().startswith("DATO AGRO:"):
                lineas = lineas[1:]
            dol = json.loads("\n".join(lineas))
        except Exception as ex:
            dol = None
            errores.append(f"dolar: no se pudo leer el bloque ({ex}).")
        if dol is not None:
            fp = {fecha_de(v.get("fecha")) for v in datos.get("valores", []) if isinstance(v, dict)}
            ed, et, sg, val = validar_dolar(dol, fp.pop() if len(fp) == 1 else None)
            errores += ed
            dolar = (et, sg, val)
    if not fuentes_instaladas():
        errores.append("Faltan las fuentes del kit (Insider Sans Expanded / Numans). Corré la preparación.")
    if not (Path(a.kit) / LOGO).exists():
        errores.append(f"Falta {a.kit}/{LOGO}. Bajalo del kit de marca.")
    if errores:
        print("NO SE GENERÓ LA PIEZA. Errores en el bloque:")
        for x in errores:
            print(" -", x)
        sys.exit(1)

    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)
    render(armar_svg(datos, a.kit, dolar), salida, a.nombre)
    print(f"OK: {salida / (a.nombre + '.png')} y {salida / (a.nombre + '.svg')}")


if __name__ == "__main__":
    main()
