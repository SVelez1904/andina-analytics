"""Presentación de rendimiento (.pptx) de un mes: portafolio + una lámina por propiedad.

No lee la base de datos: recibe DataFrames (los que arma `app/pages/7_Presentacion.py` desde BigQuery) y devuelve
los bytes del .pptx. Así se puede probar sin conexión (tests/test_presentacion.py).

Datos que usa (cualquiera puede faltar o venir vacío; la lámina lo dice en vez de fallar):
    kp    mes_completo(): propiedad, mercado, moneda_local, mes, estado_mes, noches_disponibles, noches_vendidas,
          ingreso_alojamiento, ingreso_alojamiento_clp
    fin   analitica.vw_finanzas_reservas: mes, considerada, id_reserva, propiedad, mercado, canal, noches_mes,
          ingreso_mes_clp, fuente_ingreso
    pag   public.vw_airbnb_pagado_mensual: mes, moneda, pagado, transferencias
    pagp  public.vw_airbnb_pagado_mensual_propiedad: mes, moneda, propiedad, pagado, reservas
    conc  public.vw_conciliacion_ingresos (una fila por mes)
    rmen  public.vw_reviews_mensual: propiedad, mes, reviews_con_nota, suma_general, reviews_bajo_5, nota_minima
    ract  public.vw_reviews_actual: propiedad, criticidad, promedio_acumulado, reviews_acumuladas, promedio_3m,
          reviews_3m, peor_categoria_3m, peor_nota_3m, motivo
"""
import re
from io import BytesIO

import pandas as pd
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
MESES_LARGO = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
               "octubre", "noviembre", "diciembre"]

# Paleta "editorial": azul marino, oro champaña, salvia, ocre y terracota sobre marfil.
# Los pares que se comparan (marino/oro, salvia/terracota) difieren también en luminosidad: se leen en gris.
PRIMARIO, ORO, SALVIA, OCRE, TERRACOTA = "1F2E45", "B08D57", "5E8B70", "C49A3A", "B0533C"
PIZARRA = "4E6A8C"                    # segundo azul, para series y acentos suaves
TINTA, GRIS, GRIS_CLARO, FONDO = "1C2230", "7A766C", "E3DDD1", "F6F2EA"
MARFIL = "F3EEE4"                     # texto sobre fondo marino
SERIF, SANS = "Georgia", "Calibri"    # títulos y cifras / cuerpo (ambas existen en Google Slides)
COLOR_ESTADO = {"Crítico": TERRACOTA, "Alerta": OCRE, "OK": SALVIA, "Sin datos suficientes": GRIS}

# Umbrales del "estado actual del anuncio" (además de la criticidad de reviews)
OCUPACION_BAJA = 0.50           # ocupación del mes bajo esto = alerta
RESERVADO_SIGUIENTE_BAJO = 0.30  # mes siguiente con menos de esto ya reservado = alerta

ANCHO, ALTO = Inches(13.333), Inches(7.5)
MARGEN = Inches(0.5)


# -- Formatos ------------------------------------------------------------------------------------------------

def nombre_mes(m, largo=False):
    m = pd.Timestamp(m)
    return f"{MESES_LARGO[m.month - 1]} {m.year}" if largo else f"{MESES[m.month - 1]} {m.year}"


def _nulo(x):
    return x is None or (not isinstance(x, str) and bool(pd.isna(x)))


def dinero(x, moneda=""):
    if _nulo(x):
        return "—"
    return f"{float(x):,.0f}".replace(",", ".") + (f" {moneda}" if moneda else "")


def millones(x):
    """12.345.678 → '12,3 M' (para tarjetas grandes)."""
    if _nulo(x):
        return "—"
    return f"{float(x) / 1e6:,.1f} M".replace(".", ",")


def pct(x, dec=0):
    return "—" if _nulo(x) else f"{float(x) * 100:.{dec}f} %".replace(".", ",")


def nota(x):
    return "—" if _nulo(x) else f"{float(x):.2f}".replace(".", ",")


def var_pct(actual, anterior):
    if _nulo(actual) or _nulo(anterior) or not anterior:
        return None
    return actual / anterior - 1


def var_txt(actual, anterior, puntos=False):
    """'+12 %' o '+3,4 pp' (puntos porcentuales, para la ocupación), o '—'."""
    if puntos:
        if _nulo(actual) or _nulo(anterior):
            return "—"
        return f"{(actual - anterior) * 100:+.1f} pp".replace(".", ",")
    v = var_pct(actual, anterior)
    return "—" if v is None else f"{v * 100:+.0f} %"


# -- Cálculos ------------------------------------------------------------------------------------------------

def _vacio(df):
    return df is None or len(df) == 0


def _mes(df, mes, col="mes"):
    if _vacio(df):
        return df.iloc[0:0] if df is not None else pd.DataFrame()
    return df[pd.to_datetime(df[col]) == pd.Timestamp(mes)]


def kpis(kp_mes):
    """Ocupación, ADR y RevPAR del mes completo (incluye noches futuras ya reservadas) de un grupo de filas
    de mes_completo. El ingreso va en moneda local y en CLP."""
    if _vacio(kp_mes):
        return {"vendidas": 0, "disponibles": 0, "ingreso": None, "ingreso_clp": None,
                "ocupacion": None, "adr": None, "revpar": None}
    vend = float(kp_mes["noches_vendidas"].sum())
    disp = float(kp_mes["noches_disponibles"].sum())
    ing = float(kp_mes["ingreso_alojamiento"].sum())
    ing_clp = float(kp_mes["ingreso_alojamiento_clp"].sum())
    return {"vendidas": vend, "disponibles": disp, "ingreso": ing, "ingreso_clp": ing_clp,
            "ocupacion": vend / disp if disp else None,
            "adr": ing / vend if vend else None,
            "revpar": ing / disp if disp else None}


def comparar(kp, mes, filtro=None):
    """kpis del mes, del mes anterior y del mismo mes del año anterior."""
    kp = kp if filtro is None else kp[filtro(kp)]
    m = pd.Timestamp(mes)
    return {clave: kpis(_mes(kp, f)) for clave, f in
            (("mes", m), ("anterior", m - pd.DateOffset(months=1)), ("anio", m - pd.DateOffset(years=1)))}


def pagado_airbnb(pag, mes, moneda="CLP"):
    f = _mes(pag, mes)
    if _vacio(f):
        return None
    f = f[f["moneda"] == moneda]
    return float(f["pagado"].sum()) if len(f) else None


def canales(fin, mes, propiedad=None):
    """Reservas, noches e ingreso (CLP) por canal de las noches del mes."""
    f = _mes(fin, mes)
    if _vacio(f):
        return pd.DataFrame(columns=["canal", "reservas", "noches", "ingreso_clp", "participacion"])
    if "considerada" in f:
        f = f[f["considerada"].astype(bool)]
    if propiedad is not None:
        f = f[f["propiedad"] == propiedad]
    g = (f.assign(canal=f["canal"].fillna("Sin canal"))
          .groupby("canal", as_index=False)
          .agg(reservas=("id_reserva", "nunique"), noches=("noches_mes", "sum"), ingreso_clp=("ingreso_mes_clp", "sum"))
          .sort_values("ingreso_clp", ascending=False))
    total = g["ingreso_clp"].sum()
    g["participacion"] = g["ingreso_clp"] / total if total else None
    return g.reset_index(drop=True)


def reviews(rmen, mes, propiedad=None):
    """Reviews recibidas en el mes: cantidad, nota promedio, cuántas de 5 y nota mínima."""
    f = _mes(rmen, mes)
    if not _vacio(f) and propiedad is not None:
        f = f[f["propiedad"] == propiedad]
    n = int(f["reviews_con_nota"].sum()) if not _vacio(f) else 0
    if not n:
        return {"reviews": 0, "nota": None, "cinco": 0, "minima": None}
    return {"reviews": n, "nota": float(f["suma_general"].sum()) / n,
            "cinco": n - int(f["reviews_bajo_5"].sum()), "minima": float(f["nota_minima"].min())}


def estado_anuncios(kp, ract, mes):
    """Estado actual de cada anuncio activo en el mes: la criticidad de reviews (Crítico/Alerta/OK) más dos
    alertas de demanda: ocupación del mes baja y poco reservado del mes siguiente."""
    m = pd.Timestamp(mes)
    sig = m + pd.DateOffset(months=1)
    props = sorted(_mes(kp, m)["propiedad"].unique()) if not _vacio(kp) else []
    rv = ract.set_index("propiedad") if not _vacio(ract) else pd.DataFrame()
    filas = []
    for p in props:
        k = kpis(_mes(kp[kp["propiedad"] == p], m))
        ks = kpis(_mes(kp[kp["propiedad"] == p], sig))
        r = rv.loc[p] if p in rv.index else None
        if isinstance(r, pd.DataFrame):
            r = r.iloc[0]
        crit = r["criticidad"] if r is not None and not _nulo(r.get("criticidad")) else "Sin datos suficientes"
        alertas = []
        if r is not None and not _nulo(r.get("motivo")) and crit in ("Crítico", "Alerta"):
            alertas.append(f"Reviews: {r['motivo']}")
        if k["ocupacion"] is not None and k["ocupacion"] < OCUPACION_BAJA:
            alertas.append(f"Ocupación del mes {pct(k['ocupacion'])}")
        if ks["disponibles"] and ks["ocupacion"] is not None and ks["ocupacion"] < RESERVADO_SIGUIENTE_BAJO:
            alertas.append(f"{nombre_mes(sig)} solo {pct(ks['ocupacion'])} reservado")
        demanda = len(alertas) - (1 if alertas and alertas[0].startswith("Reviews") else 0)
        if crit == "Crítico":
            estado = "Crítico"
        elif crit == "Alerta" or demanda:
            estado = "Alerta"
        elif crit == "OK":
            estado = "OK"
        else:
            estado = "Sin datos suficientes"
        filas.append({
            "propiedad": p, "estado": estado, "criticidad_reviews": crit,
            "promedio_3m": None if r is None else r.get("promedio_3m"),
            "promedio_acumulado": None if r is None else r.get("promedio_acumulado"),
            "reviews_acumuladas": None if r is None else r.get("reviews_acumuladas"),
            "peor_categoria": None if r is None else r.get("peor_categoria_3m"),
            "peor_nota": None if r is None else r.get("peor_nota_3m"),
            "ocupacion_mes": k["ocupacion"], "reservado_siguiente": ks["ocupacion"],
            "alertas": "; ".join(alertas) if alertas else "Sin alertas",
        })
    orden = {"Crítico": 0, "Alerta": 1, "OK": 2, "Sin datos suficientes": 3}
    df = pd.DataFrame(filas)
    if len(df):
        df = df.assign(o=df["estado"].map(orden)).sort_values(["o", "propiedad"]).drop(columns="o")
    return df.reset_index(drop=True)


# -- Dibujo --------------------------------------------------------------------------------------------------

def _emu(*valores):
    """Posiciones enteras: un float (p. ej. '457200.0') deja el XML inválido para otros programas."""
    return [Emu(int(round(v))) for v in valores]


def _rgb(h):
    return RGBColor.from_string(h)


def _texto(slide, x, y, w, h, texto, tam=12, color=TINTA, negrita=False, alinear=PP_ALIGN.LEFT,
           anclar=MSO_ANCHOR.TOP, fuente=SANS):
    tb = slide.shapes.add_textbox(*_emu(x, y, w, h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anclar
    tf.margin_left = tf.margin_right = Inches(0.05)
    lineas = texto if isinstance(texto, list) else [texto]
    for i, linea in enumerate(lineas):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = alinear
        r = p.add_run()
        r.text = str(linea)
        r.font.size = Pt(tam)
        r.font.bold = negrita
        r.font.name = fuente
        r.font.color.rgb = _rgb(color)
    return tb


def _rect(slide, x, y, w, h, relleno, forma=MSO_SHAPE.RECTANGLE):
    s = slide.shapes.add_shape(forma, *_emu(x, y, w, h))
    s.fill.solid()
    s.fill.fore_color.rgb = _rgb(relleno)
    s.line.fill.background()
    s.shadow.inherit = False
    return s


def _lamina(prs, titulo, subtitulo=""):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _texto(s, MARGEN, Inches(0.28), ANCHO - 2 * MARGEN, Inches(0.6), titulo, tam=28, color=PRIMARIO, fuente=SERIF)
    _rect(s, MARGEN, Inches(0.84), Inches(0.9), Inches(0.035), ORO)
    if subtitulo:
        _texto(s, MARGEN, Inches(0.95), ANCHO - 2 * MARGEN, Inches(0.4), subtitulo, tam=12, color=GRIS)
    return s


def _pie(slide, texto):
    _texto(slide, MARGEN, ALTO - Inches(0.55), ANCHO - 2 * MARGEN, Inches(0.4), texto, tam=10, color=GRIS)


TARJETA_GRANDE = Inches(1.6)   # tarjetas más bajas usan cifra más chica para no pisar el detalle


def _tarjeta(slide, x, y, w, h, etiqueta, valor, detalle="", color=PRIMARIO):
    _rect(slide, x, y, w, h, FONDO, MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.08
    _rect(slide, x, y + Inches(0.15), Inches(0.07), h - Inches(0.3), color)
    _texto(slide, x + Inches(0.2), y + Inches(0.12), w - Inches(0.3), Inches(0.35), etiqueta, tam=12, color=GRIS)
    chica = h < TARJETA_GRANDE
    _texto(slide, x + Inches(0.2), y + Inches(0.42), w - Inches(0.3), Inches(0.6), valor, tam=22 if chica else 28,
           color=PRIMARIO, fuente=SERIF)
    if detalle:
        _texto(slide, x + Inches(0.2), y + h - Inches(0.5 if chica else 0.6), w - Inches(0.3), Inches(0.5),
               detalle if isinstance(detalle, list) else [detalle], tam=10, color=GRIS)


def _tabla(slide, x, y, w, encabezados, filas, anchos=None, tam=11, alto_fila=Inches(0.36), colores=None,
           negritas=(), texto=(0,)):
    """Tabla simple. `colores`: {(fila, col): hex} para pintar el texto de una celda (fila 0 = primera de datos).
    `negritas`: índices de filas de datos en negrita. `texto`: columnas alineadas a la izquierda."""
    n_f, n_c = len(filas) + 1, len(encabezados)
    gf = slide.shapes.add_table(n_f, n_c, *_emu(x, y, w, alto_fila * n_f))
    t = gf.table
    anchos = anchos or [1] * n_c
    total = sum(anchos)
    for i, a in enumerate(anchos):
        t.columns[i].width = Emu(int(w * a / total))
    for i in range(n_f):
        t.rows[i].height = alto_fila
    colores = colores or {}
    for j, e in enumerate(encabezados):
        _celda(t.cell(0, j), e, tam, MARFIL, True, PRIMARIO, PP_ALIGN.LEFT if j in texto else PP_ALIGN.RIGHT)
    for i, fila in enumerate(filas, start=1):
        fondo = "FFFFFF" if i % 2 else FONDO
        for j, v in enumerate(fila):
            _celda(t.cell(i, j), v, tam, colores.get((i - 1, j), TINTA), (i - 1) in negritas, fondo,
                   PP_ALIGN.LEFT if j in texto else PP_ALIGN.RIGHT)
    return t


def _celda(cell, valor, tam, color, negrita, fondo, alinear):
    cell.fill.solid()
    cell.fill.fore_color.rgb = _rgb(fondo)
    cell.margin_left = cell.margin_right = Inches(0.08)
    cell.margin_top = cell.margin_bottom = Inches(0.03)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf = cell.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = alinear
    r = p.add_run()
    r.text = "" if valor is None else str(valor)
    r.font.size = Pt(tam)
    r.font.bold = negrita
    r.font.name = SANS
    r.font.color.rgb = _rgb(color)


def _barras(slide, x, y, w, h, categorias, series, colores=(PRIMARIO, ORO), formato='#,##0', titulo=None,
            tipo=XL_CHART_TYPE.COLUMN_CLUSTERED):
    """Gráfico nativo (editable en PowerPoint). `series`: lista de (nombre, valores)."""
    cd = CategoryChartData()
    cd.categories = categorias
    for nombre, valores in series:
        cd.add_series(nombre, [None if _nulo(v) else float(v) for v in valores])
    ch = slide.shapes.add_chart(tipo, *_emu(x, y, w, h), cd).chart
    ch.font.size = Pt(10)
    ch.font.color.rgb = _rgb(GRIS)
    ch.has_legend = len(series) > 1
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
    if titulo:
        ch.has_title = True
        ch.chart_title.text_frame.text = titulo
        ch.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(12)
    else:
        ch.has_title = False
    va = ch.value_axis
    va.tick_labels.number_format = formato
    va.tick_labels.number_format_is_linked = False
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = _rgb(GRIS_CLARO)
    va.format.line.fill.background()
    for i, s in enumerate(ch.plots[0].series):
        color = _rgb(colores[i % len(colores)])
        if tipo in (XL_CHART_TYPE.LINE, XL_CHART_TYPE.LINE_MARKERS):
            _color_linea(s, color)
        else:
            s.format.fill.solid()
            s.format.fill.fore_color.rgb = color
    ch.plots[0].gap_width = 60
    if tipo == XL_CHART_TYPE.BAR_CLUSTERED:     # barras horizontales: la primera categoría arriba
        ch.category_axis.reverse_order = True
    return ch


def _color_linea(serie, color):
    serie.format.line.color.rgb = color
    serie.format.line.width = Pt(2.25)
    serie.smooth = False
    m = serie.marker
    m.format.fill.solid()
    m.format.fill.fore_color.rgb = color
    m.format.line.color.rgb = color


def _color_var(actual, anterior, puntos=False):
    if _nulo(actual) or _nulo(anterior):
        return GRIS
    d = (actual - anterior) if puntos else (var_pct(actual, anterior) or 0)
    return SALVIA if d > 0.005 else TERRACOTA if d < -0.005 else GRIS


# -- Láminas -------------------------------------------------------------------------------------------------

def _portada(prs, mes, n_props, generado):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _rect(s, 0, 0, ANCHO, ALTO, PRIMARIO)
    _rect(s, Inches(0.9), Inches(2.25), Inches(0.035), Inches(2.9), ORO)
    _texto(s, Inches(1.2), Inches(2.2), Inches(11), Inches(0.5), "INFORME DE RENDIMIENTO", tam=14, color=ORO)
    _texto(s, Inches(1.2), Inches(2.75), Inches(11), Inches(1.2), nombre_mes(mes, largo=True).capitalize(),
           tam=56, color=MARFIL, fuente=SERIF)
    _texto(s, Inches(1.2), Inches(4.15), Inches(11), Inches(1),
           [f"{n_props} propiedades · comparado con el mes anterior y con el mismo mes del año anterior",
            f"Generado el {generado:%d-%m-%Y}"], tam=13, color="B9C2CF")


def _fila_kpi(etiqueta, c, campo, fmt, puntos=False):
    a, b, d = c["mes"][campo], c["anterior"][campo], c["anio"][campo]
    return [etiqueta, fmt(a), fmt(b), var_txt(a, b, puntos), fmt(d), var_txt(a, d, puntos)]


def _tabla_comparada(slide, x, y, w, comp, moneda, mes, tam=12):
    m = pd.Timestamp(mes)
    ant, anio = m - pd.DateOffset(months=1), m - pd.DateOffset(years=1)
    filas = [
        _fila_kpi("Ocupación", comp, "ocupacion", pct, puntos=True),
        _fila_kpi(f"ADR ({moneda})", comp, "adr", dinero),
        _fila_kpi(f"RevPAR ({moneda})", comp, "revpar", dinero),
        _fila_kpi(f"Ingreso ocurrido ({moneda})", comp, "ingreso", dinero),
        _fila_kpi("Noches vendidas", comp, "vendidas", dinero),
    ]
    campos = [("ocupacion", True), ("adr", False), ("revpar", False), ("ingreso", False), ("vendidas", False)]
    colores = {}
    for i, (campo, pts) in enumerate(campos):
        colores[(i, 3)] = _color_var(comp["mes"][campo], comp["anterior"][campo], pts)
        colores[(i, 5)] = _color_var(comp["mes"][campo], comp["anio"][campo], pts)
    return _tabla(slide, x, y, w, ["", nombre_mes(m), nombre_mes(ant), "Var.", nombre_mes(anio), "Var."], filas,
                  anchos=[2.2, 1.4, 1.4, 0.9, 1.4, 0.9], tam=tam, colores=colores)


def _resumen(prs, d, mes, meta, en_curso):
    kp = d.get("kp")
    s = _lamina(prs, "Resumen del portafolio", nombre_mes(mes, largo=True).capitalize()
                + (" · mes en curso: incluye noches ya reservadas que aún no ocurren" if en_curso else ""))
    total = comparar(kp, mes) if not _vacio(kp) else None
    ing = total["mes"]["ingreso_clp"] if total else None
    pagado = pagado_airbnb(d.get("pag"), mes)
    pagado_ant = pagado_airbnb(d.get("pag"), pd.Timestamp(mes) - pd.DateOffset(months=1))
    rv = reviews(d.get("rmen"), mes)
    est = estado_anuncios(kp, d.get("ract"), mes) if not _vacio(kp) else pd.DataFrame()

    w, h, y, gap = Inches(2.95), Inches(1.75), Inches(1.45), Inches(0.17)
    x0 = MARGEN
    _tarjeta(s, x0, y, w, h, "Ingreso ocurrido (CLP)", millones(ing),
             [f"Meta {millones(meta)} · {pct(ing / meta) if ing and meta else '—'} de la meta",
              f"vs. mes anterior {var_txt(ing, total['anterior']['ingreso_clp']) if total else '—'}"])
    _tarjeta(s, x0 + (w + gap), y, w, h, "Pagado por Airbnb (CLP)", millones(pagado),
             f"vs. mes anterior {var_txt(pagado, pagado_ant)}", color=ORO)
    _tarjeta(s, x0 + 2 * (w + gap), y, w, h, "Ocupación del portafolio",
             pct(total["mes"]["ocupacion"]) if total else "—",
             f"vs. mes anterior {var_txt(total['mes']['ocupacion'], total['anterior']['ocupacion'], True)}"
             if total else "", color=SALVIA)
    _tarjeta(s, x0 + 3 * (w + gap), y, w, h, "Reviews del mes", str(rv["reviews"]),
             f"Nota {nota(rv['nota'])} · {rv['cinco']} de 5 estrellas", color=OCRE)

    # Una tabla por mercado (moneda local), Chile primero
    y2 = Inches(3.45)
    if not _vacio(kp):
        mercados = [m for m in ("Chile", "Brasil") if m in set(_mes(kp, mes)["mercado"])]
        ancho_t = (ANCHO - 2 * MARGEN - Inches(0.3) * (len(mercados) - 1)) / max(len(mercados), 1)
        for i, mer in enumerate(mercados):
            sub = kp[kp["mercado"] == mer]
            moneda = sub["moneda_local"].iloc[0]
            x = MARGEN + i * (ancho_t + Inches(0.3))
            _texto(s, x, y2, ancho_t, Inches(0.35), f"{mer} ({moneda})", tam=14, negrita=True)
            _tabla_comparada(s, x, y2 + Inches(0.4), ancho_t, comparar(sub, mes), moneda, mes,
                             tam=11 if len(mercados) > 1 else 12)
    if len(est):
        cuenta = est["estado"].value_counts()
        _pie(s, "Estado de los anuncios: " + " · ".join(f"{cuenta.get(e, 0)} {e.lower()}"
                                                       for e in ("Crítico", "Alerta", "OK")) +
             ". Ocupación, ADR y RevPAR sobre el mes completo; ingreso por noches de estadía (pagado real de Airbnb "
             "cuando ya se pagó, estimado de Stays si no).")


def _conciliacion(prs, d, mes):
    s = _lamina(prs, "Ocurrido vs. pagado por Airbnb",
                "Es la misma plata en distinto calendario: Airbnb paga la reserva completa ~1 día después del check-in")
    f = _mes(d.get("conc"), mes)
    if _vacio(f):
        _texto(s, MARGEN, Inches(1.6), Inches(10), Inches(0.5), "Sin datos de conciliación para este mes.", tam=14,
               color=GRIS)
        return
    f = f.iloc[0]
    filas = [
        ("Ocurrido en el mes", f["ingreso_noches"], "Noches de estadía del mes, todos los canales"),
        ("− Llegaron el mes anterior", -f["airbnb_llegadas_anteriores"], "Airbnb ya las pagó el mes pasado"),
        ("− Otros canales", -f["otros_canales"], "Porto Seguro y otras plataformas: no las paga Airbnb"),
        ("+ Noches del mes siguiente", f["airbnb_noches_meses_siguientes"],
         "Llegan este mes y se quedan después: Airbnb paga todo ahora"),
        ("= Llegadas de Airbnb del mes", f["airbnb_llegadas_del_mes"], "Lo que Airbnb debería pagar este mes"),
        ("Pagado por Airbnb", f["pagado"], "Transferencias ya recibidas"),
        ("+ Por pagar", f["por_pagar"], "Llegadas del mes que Airbnb aún no paga (estimado de Stays)"),
        ("Diferencia restante", f["diferencia_resto"], "Ajustes, reembolsos, créditos y llegadas del último día"),
    ]
    _tabla(s, MARGEN, Inches(1.5), Inches(8.2), ["Concepto", "CLP", "Qué significa"],
           [[a, dinero(b), c] for a, b, c in filas], anchos=[2.6, 1.6, 4.0], tam=12, alto_fila=Inches(0.48),
           negritas=(0, 4, 5), texto=(0, 2))
    # Tres cifras grandes a la derecha
    x, w = MARGEN + Inches(8.6), Inches(3.7)
    _tarjeta(s, x, Inches(1.5), w, Inches(1.35), "Ocurrido en el mes", millones(f["ingreso_noches"]))
    _tarjeta(s, x, Inches(3.0), w, Inches(1.35), "Pagado por Airbnb", millones(f["pagado"]), color=ORO)
    _tarjeta(s, x, Inches(4.5), w, Inches(1.35), "Pagado + por pagar", millones(f["pagado_mas_por_pagar"]),
             color=SALVIA)


def _evolucion(prs, d, mes):
    s = _lamina(prs, "Evolución de 12 meses", "Ingreso ocurrido (noches del mes) y pagado por Airbnb, en CLP")
    m = pd.Timestamp(mes)
    meses = [m - pd.DateOffset(months=i) for i in range(11, -1, -1)]
    kp = d.get("kp")
    ocurrido = [kpis(_mes(kp, x))["ingreso_clp"] if not _vacio(kp) else None for x in meses]
    pagado = [pagado_airbnb(d.get("pag"), x) for x in meses]
    ocup = [kpis(_mes(kp, x))["ocupacion"] if not _vacio(kp) else None for x in meses]
    cats = [nombre_mes(x) for x in meses]
    _barras(s, MARGEN, Inches(1.35), Inches(8.1), Inches(5.4), cats,
            [("Ocurrido", ocurrido), ("Pagado por Airbnb", pagado)])
    _barras(s, MARGEN + Inches(8.3), Inches(1.35), Inches(4.0), Inches(5.4), cats, [("Ocupación", ocup)],
            colores=(SALVIA,), formato="0%", titulo="Ocupación", tipo=XL_CHART_TYPE.LINE_MARKERS)


def _canales(prs, d, mes):
    s = _lamina(prs, "Canal de la reserva", "Noches del mes por canal; ingreso en CLP")
    g = canales(d.get("fin"), mes)
    if _vacio(g):
        _texto(s, MARGEN, Inches(1.6), Inches(10), Inches(0.5), "Sin reservas en este mes.", tam=14, color=GRIS)
        return
    filas = [[r.canal, int(r.reservas), dinero(r.noches), dinero(r.ingreso_clp), pct(r.participacion)]
             for r in g.itertuples()]
    filas.append(["Total", int(g["reservas"].sum()), dinero(g["noches"].sum()), dinero(g["ingreso_clp"].sum()),
                  "100 %"])
    _tabla(s, MARGEN, Inches(1.5), Inches(6.3), ["Canal", "Reservas", "Noches", "Ingreso (CLP)", "% ingreso"],
           filas, anchos=[2.2, 1, 1, 1.6, 1.1], tam=12, negritas=(len(filas) - 1,))
    _barras(s, MARGEN + Inches(6.7), Inches(1.4), Inches(5.6), Inches(5.3), list(g["canal"]),
            [("Ingreso (CLP)", list(g["ingreso_clp"]))], tipo=XL_CHART_TYPE.BAR_CLUSTERED)
    fuente = _mes(d.get("fin"), mes)
    if not _vacio(fuente) and "fuente_ingreso" in fuente:
        fuente = fuente[fuente["considerada"].astype(bool)] if "considerada" in fuente else fuente
        pag = fuente.loc[fuente["fuente_ingreso"] == "pagado_airbnb", "ingreso_mes_clp"].sum()
        tot = fuente["ingreso_mes_clp"].sum()
        _pie(s, f"{pct(pag / tot if tot else None)} del ingreso del mes ya está confirmado con el pago real de "
                "Airbnb; el resto es estimado de Stays (otros canales o reservas aún no pagadas).")


def _reviews(prs, d, mes):
    s = _lamina(prs, "Reviews del mes", "Reviews recibidas en el mes, por propiedad")
    rv = reviews(d.get("rmen"), mes)
    rv_ant = reviews(d.get("rmen"), pd.Timestamp(mes) - pd.DateOffset(months=1))
    w, h, gap = Inches(2.95), Inches(1.45), Inches(0.17)
    _tarjeta(s, MARGEN, Inches(1.4), w, h, "Reviews recibidas", str(rv["reviews"]),
             f"Mes anterior: {rv_ant['reviews']}")
    _tarjeta(s, MARGEN + (w + gap), Inches(1.4), w, h, "Nota promedio", nota(rv["nota"]),
             f"Mes anterior: {nota(rv_ant['nota'])}", color=OCRE)
    _tarjeta(s, MARGEN + 2 * (w + gap), Inches(1.4), w, h, "De 5 estrellas", str(rv["cinco"]),
             pct(rv["cinco"] / rv["reviews"]) + " del total" if rv["reviews"] else "", color=SALVIA)
    _tarjeta(s, MARGEN + 3 * (w + gap), Inches(1.4), w, h, "Nota más baja",
             "—" if rv["minima"] is None else f"{rv['minima']:.0f}", "3 o menos = revisar el caso",
             color=TERRACOTA if rv["minima"] is not None and rv["minima"] <= 3 else GRIS)
    f = _mes(d.get("rmen"), mes)
    if _vacio(f) or not f["reviews_con_nota"].sum():
        _texto(s, MARGEN, Inches(3.2), Inches(10), Inches(0.5), "No hubo reviews con nota este mes.", tam=14,
               color=GRIS)
        return
    f = f[f["reviews_con_nota"] > 0].copy()
    f["prom"] = f["suma_general"] / f["reviews_con_nota"]
    f = f.sort_values(["prom", "reviews_con_nota"], ascending=[True, False]).head(12)
    filas = [[r.propiedad, int(r.reviews_con_nota), nota(r.prom), int(r.reviews_con_nota - r.reviews_bajo_5),
              f"{r.nota_minima:.0f}"] for r in f.itertuples()]
    colores = {(i, 4): TERRACOTA for i, r in enumerate(f.itertuples()) if r.nota_minima <= 3}
    _tabla(s, MARGEN, Inches(3.1), ANCHO - 2 * MARGEN, ["Propiedad", "Reviews", "Nota", "De 5 ★", "Mínima"],
           filas, anchos=[5, 1, 1, 1, 1], tam=11, alto_fila=Inches(0.3), colores=colores)


def _estado(prs, d, mes):
    s = _lamina(prs, "Estado actual de los anuncios",
                "Reviews (criticidad) + demanda: ocupación del mes y cuánto ya está reservado del mes siguiente")
    est = estado_anuncios(d.get("kp"), d.get("ract"), mes)
    if _vacio(est):
        _texto(s, MARGEN, Inches(1.6), Inches(10), Inches(0.5), "Sin propiedades activas este mes.", tam=14,
               color=GRIS)
        return
    sig = nombre_mes(pd.Timestamp(mes) + pd.DateOffset(months=1))
    filas = [[r.propiedad, "● " + r.estado, nota(r.promedio_3m), nota(r.promedio_acumulado),
              "—" if _nulo(r.peor_categoria) else f"{r.peor_categoria} ({nota(r.peor_nota)})",
              pct(r.ocupacion_mes), pct(r.reservado_siguiente), r.alertas] for r in est.itertuples()]
    colores = {(i, 1): COLOR_ESTADO.get(r.estado, GRIS) for i, r in enumerate(est.itertuples())}
    alto = Inches(0.42) if len(filas) <= 11 else Inches(0.34)
    _tabla(s, MARGEN, Inches(1.4), ANCHO - 2 * MARGEN,
           ["Propiedad", "Estado", "Nota 3m", "Acumulada", "Peor categoría 3m", "Ocupación", f"Reservado {sig}",
            "Alertas"], filas, anchos=[2.6, 1.2, 0.8, 0.9, 1.7, 0.9, 1.1, 3.2], tam=10, alto_fila=alto,
           colores=colores, texto=(0, 1, 4, 7))
    _pie(s, f"Crítico: acumulado < 4,80, 3 meses < 4,70 o una review ≤ 3. Alerta: acumulado < 4,90, 3 meses < 4,85, "
            f"ocupación < {pct(OCUPACION_BAJA)} o mes siguiente < {pct(RESERVADO_SIGUIENTE_BAJO)} reservado.")


def _propiedad(prs, d, mes, propiedad, estado):
    kp = d.get("kp")
    sub = kp[kp["propiedad"] == propiedad]
    mercado = sub["mercado"].iloc[0]
    moneda = sub["moneda_local"].iloc[0]
    est = estado if estado is not None else {}
    s = _lamina(prs, propiedad, f"{mercado} · {nombre_mes(mes, largo=True)}")
    # Estado en la esquina
    color = COLOR_ESTADO.get(est.get("estado"), GRIS)
    etiqueta = _rect(s, ANCHO - MARGEN - Inches(2.2), Inches(0.38), Inches(2.2), Inches(0.45), color,
                     MSO_SHAPE.ROUNDED_RECTANGLE)
    etiqueta.text_frame.text = est.get("estado", "Sin datos")
    p = etiqueta.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    p.runs[0].font.size, p.runs[0].font.bold, p.runs[0].font.color.rgb = Pt(13), True, _rgb(MARFIL)

    comp = comparar(sub, mes)
    pagado = None
    pp = _mes(d.get("pagp"), mes)
    if not _vacio(pp):
        pp = pp[pp["propiedad"] == propiedad]
        pagado = float(pp["pagado"].sum()) if len(pp) else None
    rv = reviews(d.get("rmen"), mes, propiedad)

    w, h, gap = Inches(2.95), Inches(1.4), Inches(0.17)
    k = comp["mes"]
    _tarjeta(s, MARGEN, Inches(1.4), w, h, "Ocupación", pct(k["ocupacion"]),
             f"vs. mes anterior {var_txt(k['ocupacion'], comp['anterior']['ocupacion'], True)}", color=SALVIA)
    _tarjeta(s, MARGEN + (w + gap), Inches(1.4), w, h, f"Ingreso ocurrido ({moneda})",
             dinero(k["ingreso"]), f"ADR {dinero(k['adr'])} · RevPAR {dinero(k['revpar'])}")
    _tarjeta(s, MARGEN + 2 * (w + gap), Inches(1.4), w, h, "Pagado por Airbnb", dinero(pagado),
             "Transferencias con fecha en el mes", color=ORO)
    _tarjeta(s, MARGEN + 3 * (w + gap), Inches(1.4), w, h, "Reviews del mes", str(rv["reviews"]),
             f"Nota {nota(rv['nota'])} · {rv['cinco']} de 5 ★", color=OCRE)

    _texto(s, MARGEN, Inches(3.0), Inches(7.5), Inches(0.35), "Comparación", tam=13, negrita=True)
    _tabla_comparada(s, MARGEN, Inches(3.35), Inches(7.5), comp, moneda, mes, tam=11)

    x2, w2 = MARGEN + Inches(7.8), ANCHO - 2 * MARGEN - Inches(7.8)
    _texto(s, x2, Inches(3.0), w2, Inches(0.35), "Canales del mes", tam=13, negrita=True)
    g = canales(d.get("fin"), mes, propiedad)
    if _vacio(g):
        _texto(s, x2, Inches(3.4), w2, Inches(0.4), "Sin reservas", tam=11, color=GRIS)
        y_est = Inches(4.0)
    else:
        g = g.head(4)
        _tabla(s, x2, Inches(3.35), w2, ["Canal", "Reservas", "Noches", "% ingreso"],
               [[r.canal, int(r.reservas), dinero(r.noches), pct(r.participacion)] for r in g.itertuples()],
               anchos=[1.8, 1, 1, 1], tam=10, alto_fila=Inches(0.3))
        y_est = Inches(3.35) + Inches(0.3) * (len(g) + 1) + Inches(0.25)
    lineas = [f"Reviews: nota 3 meses {nota(est.get('promedio_3m'))} · acumulada "
              f"{nota(est.get('promedio_acumulado'))}"]
    if not _nulo(est.get("peor_categoria")):
        lineas.append(f"Peor categoría (3 meses): {est['peor_categoria']} ({nota(est.get('peor_nota'))})")
    lineas.append(f"Reservado del mes siguiente: {pct(est.get('reservado_siguiente'))}")
    lineas.append(f"Alertas: {est.get('alertas', 'Sin alertas')}")
    _texto(s, x2, y_est, w2, Inches(1.8), lineas, tam=11, color=TINTA)


# -- Animaciones ---------------------------------------------------------------------------------------------
# Transición "desvanecer" entre láminas y, dentro de cada lámina, los bloques aparecen solos uno tras otro
# (tarjetas, tablas y gráficos; el título queda fijo). Es XML estándar de PowerPoint: Google Slides importa la
# transición y las animaciones de entrada de tipo "desvanecer".

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
DURACION_ANIM = 400      # ms por bloque
ZONA_TITULO = Inches(1.3)


def _es_tarjeta(sh):
    return (sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE
            and sh.width < ANCHO / 2)


def grupos_animables(slide):
    """Bloques que aparecen juntos, de arriba a abajo y de izquierda a derecha. Cada tarjeta se lleva lo que
    tiene dentro; lo que está en la zona del título o cubre toda la lámina (fondo) no se anima."""
    formas = [sh for sh in slide.shapes
              if sh.top is not None and sh.top >= ZONA_TITULO and not (sh.width >= ANCHO and sh.height >= ALTO)]
    tarjetas = [sh for sh in formas if _es_tarjeta(sh)]
    grupos = {t.shape_id: [t] for t in tarjetas}
    sueltos = []
    for sh in formas:
        if sh in tarjetas:
            continue
        cx, cy = sh.left + sh.width / 2, sh.top + sh.height / 2
        dueño = next((t for t in tarjetas if t.left <= cx <= t.left + t.width and t.top <= cy <= t.top + t.height),
                     None)
        if dueño is not None:
            grupos[dueño.shape_id].append(sh)
        else:
            sueltos.append([sh])
    bloques = list(grupos.values()) + sueltos
    fila = Inches(0.3)
    bloques.sort(key=lambda g: (round(g[0].top / fila), g[0].left))
    return [[sh.shape_id for sh in g] for g in bloques]


def _xml_timing(grupos, ids_graficos):
    ids = iter(range(4, 100000))
    pars, t = [], 0
    for g in grupos:
        externo = next(ids)
        efectos = []
        for k, spid in enumerate(g):
            a, b, c = next(ids), next(ids), next(ids)
            efectos.append(
                f'<p:par><p:cTn id="{a}" presetID="10" presetClass="entr" presetSubtype="0" fill="hold" grpId="0" '
                f'nodeType="{"afterEffect" if k == 0 else "withEffect"}"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
                f'<p:childTnLst><p:set><p:cBhvr><p:cTn id="{b}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/>'
                f'</p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst>'
                f'<p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/>'
                f'</p:to></p:set><p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{c}" '
                f'dur="{DURACION_ANIM}"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect>'
                f'</p:childTnLst></p:cTn></p:par>')
        pars.append(f'<p:par><p:cTn id="{externo}" fill="hold"><p:stCondLst><p:cond delay="{t}"/></p:stCondLst>'
                    f'<p:childTnLst>{"".join(efectos)}</p:childTnLst></p:cTn></p:par>')
        t += DURACION_ANIM
    bld = "".join(f'<p:bldGraphic spid="{i}" grpId="0"><p:bldAsOne/></p:bldGraphic>' if i in ids_graficos
                  else f'<p:bldP spid="{i}" grpId="0" animBg="1"/>' for g in grupos for i in g)
    return (
        f'<p:timing xmlns:p="{P_NS}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        '<p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        '<p:childTnLst><p:par><p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="indefinite"/>'
        '<p:cond evt="onBegin" delay="0"><p:tn val="2"/></p:cond></p:stCondLst>'
        f'<p:childTnLst>{"".join(pars)}</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>'
        '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        f'</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst><p:bldLst>{bld}</p:bldLst></p:timing>')


def animar(prs):
    """Agrega a cada lámina la transición de desvanecer y la entrada escalonada de sus bloques."""
    for slide in prs.slides:
        sld = slide._element
        for viejo in sld.findall(qn("p:transition")) + sld.findall(qn("p:timing")):
            sld.remove(viejo)
        ancla = sld.find(qn("p:clrMapOvr"))
        if ancla is None:
            ancla = sld.find(qn("p:cSld"))
        transicion = parse_xml(f'<p:transition xmlns:p="{P_NS}" spd="med"><p:fade/></p:transition>')
        ancla.addnext(transicion)
        grupos = grupos_animables(slide)
        if grupos:
            graficos = {sh.shape_id for sh in slide.shapes if sh.shape_type in
                        (MSO_SHAPE_TYPE.CHART, MSO_SHAPE_TYPE.TABLE) or sh.has_chart or sh.has_table}
            transicion.addnext(parse_xml(_xml_timing(grupos, graficos)))
    return prs


# -- Cambiar el estilo de una presentación ya descargada -----------------------------------------------------

PALETA_ANTERIOR = {     # colores de la versión 1 → paleta actual
    "2A78D6": PRIMARIO, "EB6834": ORO, "1BAF7A": SALVIA, "EDA100": OCRE, "E34948": TERRACOTA,
    "1F2328": TINTA, "6B6A63": GRIS, "E6E5DF": GRIS_CLARO, "F6F5F1": FONDO, "DCE9FA": "B9C2CF",
}


def _recolorear_xml(blob):
    texto = blob.decode("utf-8")
    texto = re.sub(r'(\b(?:x|y|cx|cy)=")(\d+)\.\d+"', r'\1\2"', texto)   # posiciones float de la versión 1
    texto = re.sub(r'(srgbClr val=")([0-9A-Fa-f]{6})(")',
                   lambda m: m.group(1) + PALETA_ANTERIOR.get(m.group(2).upper(), m.group(2)) + m.group(3), texto)
    return texto.encode("utf-8")


def reestilar(contenido):
    """Pasa un .pptx generado con la paleta anterior a la actual (colores, títulos en serif, filete dorado) y le
    agrega las animaciones. Devuelve los bytes nuevos."""
    prs = Presentation(BytesIO(contenido))
    for parte in prs.part.package.iter_parts():
        nombre = str(parte.partname)
        if re.match(r"/ppt/(slides/slide|charts/chart)\d+\.xml$", nombre):
            if hasattr(parte, "_element"):
                xml = _recolorear_xml(parte.blob)
                parte._element = parse_xml(xml)
            else:
                parte._blob = _recolorear_xml(parte.blob)
    prs = Presentation(BytesIO(_guardar(prs)))     # recargar con el XML ya recoloreado
    for slide in prs.slides:
        portada = any(sh.width >= ANCHO and sh.height >= ALTO for sh in slide.shapes)
        chicas = [t for t in slide.shapes if _es_tarjeta(t) and t.height < TARJETA_GRANDE]
        for sh in list(slide.shapes):
            # banda superior → filete dorado bajo el título
            if not portada and sh.top == 0 and sh.height < Inches(0.2) and sh.width >= ANCHO:
                sh.left, sh.top, sh.width, sh.height = MARGEN, Inches(0.84), Inches(0.9), Inches(0.035)
                sh.fill.fore_color.rgb = _rgb(ORO)
            if sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        if r.font.size and r.font.size >= Pt(20):    # títulos y cifras grandes
                            r.font.name, r.font.bold = SERIF, False
                            if any(t.left <= sh.left <= t.left + t.width and t.top <= sh.top <= t.top + t.height
                                   for t in chicas):
                                r.font.size = Pt(22)
                            if not portada:
                                r.font.color.rgb = _rgb(PRIMARIO)
            if sh.has_chart and sh.chart.chart_type in (XL_CHART_TYPE.LINE, XL_CHART_TYPE.LINE_MARKERS):
                for serie in sh.chart.plots[0].series:
                    _color_linea(serie, _rgb(SALVIA))
            if sh.has_table:
                for celda in sh.table.rows[0].cells:
                    for p in celda.text_frame.paragraphs:
                        for r in p.runs:
                            r.font.color.rgb = _rgb(MARFIL)
    animar(prs)
    return _guardar(prs)


def _guardar(prs):
    out = BytesIO()
    prs.save(out)
    return out.getvalue()


# -- Entrada -------------------------------------------------------------------------------------------------

def generar(datos, mes, meta=None, hoy=None, por_propiedad=True, animado=True):
    """Arma la presentación del `mes` (primer día del mes) y devuelve los bytes del .pptx."""
    mes = pd.Timestamp(mes).normalize().replace(day=1)
    hoy = pd.Timestamp(hoy) if hoy is not None else pd.Timestamp.now()
    en_curso = mes == hoy.normalize().replace(day=1)
    kp = datos.get("kp")
    if not _vacio(kp):
        kp = kp.copy()
        kp["mes"] = pd.to_datetime(kp["mes"])
        datos = {**datos, "kp": kp}
    props = sorted(_mes(kp, mes)["propiedad"].unique()) if not _vacio(kp) else []

    prs = Presentation()
    prs.slide_width, prs.slide_height = ANCHO, ALTO
    _portada(prs, mes, len(props), hoy)
    _resumen(prs, datos, mes, meta, en_curso)
    _conciliacion(prs, datos, mes)
    _evolucion(prs, datos, mes)
    _canales(prs, datos, mes)
    _reviews(prs, datos, mes)
    _estado(prs, datos, mes)
    if por_propiedad and props:
        est = estado_anuncios(kp, datos.get("ract"), mes).set_index("propiedad")
        orden = _mes(kp, mes).groupby("propiedad")["ingreso_alojamiento_clp"].sum().sort_values(ascending=False)
        for p in orden.index:
            _propiedad(prs, datos, mes, p, est.loc[p].to_dict() if p in est.index else None)
    if animado:
        animar(prs)
    out = BytesIO()
    prs.save(out)
    return out.getvalue()
