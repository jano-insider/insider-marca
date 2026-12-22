#!/usr/bin/env python3
"""
Plantilla A04 - Insider AgroFinance · Dólar y tasas (historia 1080x1920).

Misma estructura que la A02 (pizarra) y que la placa de cierre H01, con la marca de AgroFinance.

Uso:
    python3 generar.py bloques.txt [otro.txt ...] --kit /tmp/marca --salida /mnt/session/outputs --nombre dolar-tasas-22-12

Entrada: los bloques DATO AGRO (contrato C21) TAL CUAL los devuelve AgroFinance, uno por cifra. Pueden venir en un
solo archivo, uno debajo del otro (cada uno empieza con la línea "DATO AGRO: <cifra>"), o en varios archivos.
Nadie reescribe los números: la plantilla los toma de los bloques y les da formato.

Cifras que acepta (de 1 a 4, sin repetir; salen siempre en este orden):
    dolar oficial    → valores [{compra, venta, fecha}]               fuente BNA          → filas "OFICIAL BNA compra/venta"
    dolar mayorista  → valores [{valor, fecha}]                       fuente BCRA         → fila "MAYORISTA BCRA"
    dolar mep        → valores [{valor, fecha}]                       fuente A3 Market Data (MAE) → fila "MEP (AL30)"
    caucion          → valores [{tramo_dias, plazo_operado, tna, monto_ars}]  fuente A3 Market Data (MAE)
                       → fila "CAUCIÓN 1 DÍA" con la TNA del tramo de 1 día (tna en porcentaje, por ejemplo 28.5)

Controles (todo o nada; si algo está mal no genera y lista los errores):
- cada bloque: envoltorio de C21, estado = ok (un dato demorado no sale en una pieza pública).
- fuente oficial por cifra: BNA, BCRA o A3 Market Data / MAE ("A3 Mercados" NO es oficial).
- cifras de la lista, sin repetir; valores > 0; la TNA entre 1 y 300 (en porcentaje).
- todos los valores del mismo día (la caución, que no trae fecha, toma la de su corte).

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
ORDEN = ["dolar oficial", "dolar mayorista", "dolar mep", "caucion"]
FUENTES = {
    "dolar oficial": (re.compile(r"\bbna\b|banco (de la )?naci[oó]n", re.I), "BNA"),
    "dolar mayorista": (re.compile(r"bcra|banco central", re.I), "BCRA"),
    "dolar mep": (re.compile(r"a3 market data|\bmae\b", re.I), "A3 Market Data (MAE)"),
    "caucion": (re.compile(r"a3 market data|\bmae\b", re.I), "A3 Market Data (MAE)"),
}


# ---------------------------------------------------------------- lectura
def leer_bloques(textos):
    """Separa los bloques 'DATO AGRO: <cifra>' de uno o varios textos. Devuelve [(cifra_de_la_linea, json), ...]."""
    bloques, errores = [], []
    for texto in textos:
        lineas = [l for l in texto.splitlines() if not l.strip().startswith("```")]
        actual = None
        for l in lineas:
            if l.strip().upper().startswith("DATO AGRO:"):
                if actual:
                    bloques.append(actual)
                actual = [l.split(":", 1)[1].strip().lower(), []]
            elif actual is not None:
                actual[1].append(l)
            elif l.strip():
                errores.append("Hay texto antes del primer 'DATO AGRO:'. Pasá los bloques tal cual, sin nada alrededor.")
        if actual:
            bloques.append(actual)
    salida = []
    for cifra, cuerpo in bloques:
        try:
            salida.append((cifra, json.loads("\n".join(cuerpo))))
        except json.JSONDecodeError as ex:
            errores.append(f"{cifra}: el JSON no se puede leer ({ex.msg}).")
    if not bloques:
        errores.append("No llegó ningún bloque 'DATO AGRO:'.")
    return salida, errores


def numero(v):
    """1595 / 1595.5 / '1595,50' / '1.595,50' -> float. None si no es un número."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("$", "").replace("%", "").strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    if re.fullmatch(r"\d{1,3}(\.\d{3})*(,\d+)?|\d+(,\d+)?", s):
        return float(s.replace(".", "").replace(",", "."))
    return None


def fecha_de(v):
    s = str(v or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- validación
def validar(bloques):
    """Devuelve (errores, datos) con datos = {cifra: {...}} y la fecha común."""
    e, datos, fechas = [], {}, set()
    for cifra_linea, d in bloques:
        if not isinstance(d, dict):
            e.append(f"{cifra_linea}: el bloque tiene que ser un objeto JSON.")
            continue
        cifra = str(d.get("cifra", "")).lower()
        if cifra != cifra_linea:
            e.append(f"{cifra_linea}: la primera línea dice '{cifra_linea}' y el JSON '{cifra}'.")
            continue
        if cifra not in ORDEN:
            e.append(f"{cifra}: esta placa lleva solo {', '.join(ORDEN)}.")
            continue
        if cifra in datos:
            e.append(f"{cifra}: repetida.")
            continue
        if d.get("estado") != "ok":
            e.append(f"{cifra}: estado '{d.get('estado')}'. Solo sale un dato en 'ok'.")
        rx, sigla = FUENTES[cifra]
        fuente = str(d.get("fuente", ""))
        if not rx.search(fuente) or (cifra in ("dolar mep", "caucion") and re.search(r"a3 mercados", fuente, re.I)
                                     and not re.search(r"market data", fuente, re.I)):
            e.append(f"{cifra}: fuente '{fuente}' no es la oficial ({sigla}). Falta el dato oficial de {cifra}.")
        vals = d.get("valores")
        if not isinstance(vals, list) or not vals or not all(isinstance(v, dict) for v in vals):
            e.append(f"{cifra}: 'valores' tiene que ser una lista de objetos.")
            continue
        if cifra == "caucion":
            uno = [v for v in vals if numero(v.get("tramo_dias")) == 1]
            if len(uno) != 1:
                e.append("caucion: tiene que traer un solo tramo de 1 día.")
                continue
            tna = numero(uno[0].get("tna"))
            if tna is None or not 1 <= tna <= 300:
                e.append(f"caucion: TNA '{uno[0].get('tna')}' fuera de rango (va en porcentaje, por ejemplo 28.5).")
                continue
            f = fecha_de(d.get("corte"))
            if not f:
                e.append(f"caucion: corte inválido ('{d.get('corte')}').")
                continue
            datos[cifra] = {"tna": tna}
        else:
            if len(vals) != 1:
                e.append(f"{cifra}: tiene que traer un solo valor.")
                continue
            v = vals[0]
            f = fecha_de(v.get("fecha"))
            if not f:
                e.append(f"{cifra}: fecha inválida ('{v.get('fecha')}'). Va AAAA-MM-DD.")
                continue
            claves = ("compra", "venta") if cifra == "dolar oficial" else ("valor",)
            nums = {k: numero(v.get(k)) for k in claves}
            malos = [k for k, n in nums.items() if n is None or n <= 0]
            if malos:
                e.append(f"{cifra}: {', '.join(malos)} inválido ({', '.join(repr(v.get(k)) for k in malos)}).")
                continue
            if cifra == "dolar oficial" and nums["compra"] > nums["venta"]:
                e.append("dolar oficial: la compra no puede ser mayor que la venta.")
                continue
            datos[cifra] = nums
        datos[cifra]["sigla"] = sigla
        fechas.add(f)
    if len(fechas) > 1:
        e.append("Los bloques son de días distintos: " + ", ".join(f"{x:%d/%m/%Y}" for x in sorted(fechas)) + ".")
    return e, datos, (fechas.pop() if len(fechas) == 1 else None)


def fuentes_instaladas():
    salida = subprocess.run(["fc-list"], capture_output=True, text=True).stdout
    return all(f in salida for f in ("Insider Sans Expanded", "Numans"))


# ---------------------------------------------------------------- formato
def pesos(n):
    """1441.5 -> '1.441,50'."""
    entero, dec = f"{n:,.2f}".split(".")
    return entero.replace(",", ".") + "," + dec


def porcentaje(n):
    return f"{n:.2f}".replace(".", ",") + "%"


def unir(siglas):
    siglas = list(dict.fromkeys(siglas))
    return siglas[0] if len(siglas) == 1 else ", ".join(siglas[:-1]) + " y " + siglas[-1]


# ---------------------------------------------------------------- dibujo
def logo(kit):
    datos = base64.b64encode((Path(kit) / LOGO).read_bytes()).decode()
    ancho = 210
    alto = round(ancho * 1626 / 1541)
    return (f'<image href="data:image/png;base64,{datos}" x="{(ANCHO - ancho) / 2:.0f}" y="1485" '
            f'width="{ancho}" height="{alto}"/>')


def seccion(titulo, y):
    return [f'<text x="540" y="{y}" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" font-size="70" fill="{VIOLETA}">{titulo}</text>',
            f'<rect x="{540 - 110}" y="{y + 46}" width="220" height="4" rx="2" fill="{CORAL}"/>']


def fila(y, etiqueta, valor, nota=""):
    t = escape
    partes = [f'<text x="72" y="{y}" dominant-baseline="central" font-family="{TITULO}" font-weight="700" font-size="38" fill="{VIOLETA}">{t(etiqueta)}'
              + (f'<tspan font-family="{CUERPO}" font-weight="400" font-size="30" fill="{CORAL}"> {t(nota)}</tspan>' if nota else "")
              + '</text>',
              f'<text x="1008" y="{y}" text-anchor="end" dominant-baseline="central" font-family="{CUERPO}" font-size="46" fill="{VIOLETA}">{t(valor)}</text>']
    return partes


def armar_svg(datos, fecha, kit):
    fecha_txt = f"{DIAS[fecha.weekday()]} {fecha:%d/%m}"
    partes = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{ANCHO}" height="{ALTO}" viewBox="0 0 {ANCHO} {ALTO}">',
        '<style>text { font-feature-settings: "calt" 0; }</style>',
        '<!-- Insider AgroFinance · Plantilla A04 Dólar y tasas -->',
        f'<rect width="{ANCHO}" height="{ALTO}" fill="{BLANCO}"/>',
        f'<rect x="0" y="0" width="{ANCHO}" height="213" fill="{CORAL}"/>',
        f'<rect x="0" y="1836" width="{ANCHO}" height="84" fill="{CORAL}"/>',
        f'<text x="540" y="330" text-anchor="middle" font-family="{TITULO}" font-weight="700" font-size="63.6" fill="{CORAL}">DÓLAR Y TASAS</text>',
        f'<rect id="pildora" x="132" y="355" width="347" height="77" rx="38.5" fill="{VIOLETA}"/>',
        f'<text id="fecha" x="305.5" y="393.5" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" font-size="57.7" fill="{BLANCO}">{escape(fecha_txt)}</text>',
        f'<text x="305.5" y="478" text-anchor="middle" dominant-baseline="central" font-family="{CUERPO}" font-size="38" fill="{VIOLETA}">valores de referencia</text>',
    ]
    dolar = [c for c in ("dolar oficial", "dolar mayorista", "dolar mep") if c in datos]
    paso = 100
    y = 590
    if dolar:
        partes += seccion("Dólar", y)
        y += 125
        if "dolar oficial" in datos:
            partes += fila(y, "OFICIAL BNA", "$ " + pesos(datos["dolar oficial"]["compra"]), "compra"); y += paso
            partes += fila(y, "OFICIAL BNA", "$ " + pesos(datos["dolar oficial"]["venta"]), "venta"); y += paso
        if "dolar mayorista" in datos:
            partes += fila(y, "MAYORISTA", "$ " + pesos(datos["dolar mayorista"]["valor"]), "BCRA"); y += paso
        if "dolar mep" in datos:
            partes += fila(y, "MEP", "$ " + pesos(datos["dolar mep"]["valor"]), "AL30"); y += paso
    if "caucion" in datos:
        if dolar:
            y += 40
        partes += seccion("Tasas", y)
        y += 125
        partes += fila(y, "CAUCIÓN 1 DÍA", porcentaje(datos["caucion"]["tna"]), "TNA"); y += paso
    sep = y - paso + 75
    partes.append(f'<rect x="132" y="{sep}" width="809" height="3" rx="1.5" fill="{CORAL}"/>')
    fuentes = unir([datos[c]["sigla"] for c in ORDEN if c in datos])
    palabra = "Fuente" if len({datos[c]["sigla"] for c in datos}) == 1 else "Fuentes"
    partes.append(f'<text x="540" y="{sep + 62}" text-anchor="middle" font-family="Insider Sans Expanded Light" font-style="italic" '
                  f'font-size="26" fill="{VIOLETA}">{escape(palabra + ": " + fuentes + ".")}</text>')
    partes.append(logo(kit))
    partes += [
        f'<text x="540" y="1772" text-anchor="middle" font-family="{CUERPO}" font-size="24" fill="{CORAL}">*Valores al {fecha:%d/%m/%Y}. No constituyen recomendación de inversión.</text>',
        f'<text x="540" y="1810" text-anchor="middle" font-family="{CUERPO}" font-size="22" fill="{VIOLETA}">Un área de Insider Finance · Agente Productor CNV Mat. 1581</text>',
        "</svg>",
    ]
    return "\n".join(partes), sep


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
    ap = argparse.ArgumentParser(description="Plantilla A04 - Dólar y tasas")
    ap.add_argument("bloques", nargs="+", help="archivos con los bloques DATO AGRO, tal cual")
    ap.add_argument("--kit", required=True, help="carpeta con agro-logo-vertical-color.png")
    ap.add_argument("--salida", required=True)
    ap.add_argument("--nombre", required=True)
    a = ap.parse_args()

    if not re.match(r"^[a-z0-9\-]{1,60}$", a.nombre):
        sys.exit("ERROR: --nombre solo minúsculas, números y guiones (máx. 60).")
    errores = []
    textos = []
    for ruta in a.bloques:
        try:
            textos.append(Path(ruta).read_text(encoding="utf-8"))
        except OSError as ex:
            errores.append(f"No se pudo leer {ruta}: {ex}")
    bloques, e1 = leer_bloques(textos)
    errores += e1
    e2, datos, fecha = validar(bloques)
    errores += e2
    if not errores and not datos:
        errores.append("Ningún bloque válido.")
    if not fuentes_instaladas():
        errores.append("Faltan las fuentes del kit (Insider Sans Expanded / Numans). Corré la preparación.")
    if not (Path(a.kit) / LOGO).exists():
        errores.append(f"Falta {a.kit}/{LOGO}. Bajalo del kit de marca.")
    if errores:
        print("NO SE GENERÓ LA PIEZA. Errores en los bloques:")
        for x in dict.fromkeys(errores):
            print(" -", x)
        sys.exit(1)

    svg, sep = armar_svg(datos, fecha, a.kit)
    if sep + 62 > 1460:
        sys.exit("NO SE GENERÓ LA PIEZA. El contenido no entra sobre el logo.")
    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)
    render(svg, salida, a.nombre)
    print(f"OK: {salida / (a.nombre + '.png')} y {salida / (a.nombre + '.svg')}")


if __name__ == "__main__":
    main()
