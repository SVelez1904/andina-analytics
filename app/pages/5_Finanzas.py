"""Finanzas: lo que Airbnb pagó (la cifra oficial) y de dónde sale el ingreso del KPI, reserva por reserva."""
import pandas as pd
import plotly.express as px
import streamlit as st
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1] if Path(__file__).parent.name == "app" else Path(__file__).resolve().parents[2]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import comun as c

c.configurar("Finanzas")
if not c.conexion_ok() or not c.requiere("analitica.vw_finanzas_reservas",
                                         "Ejecuta de nuevo `sql/esquema_analitica.sql` y luego "
                                         "`python -m analitica.subir_bigquery` en tu computador."):
    st.stop()

# Toda la vista se lee una vez (es chica) y el mes se filtra en pandas: cambiar de mes no consulta BigQuery
# id_reserva llega seudonimizado (analitica/subir_bigquery.py): sirve para contar, no para buscar en Stays
todo = c.leer("""SELECT mes, considerada, id_reserva, propiedad, mercado, canal, status_reserva,
                        fecha_reserva, llegada, salida, fecha_cancelacion, noches_reserva, noches_mes, moneda,
                        total_reserva, limpieza, pagado_airbnb, fuente_ingreso, ingreso_alojamiento, comision,
                        ingreso_mes_original, ingreso_mes_clp, noches_sin_tipo_cambio
                 FROM analitica.vw_finanzas_reservas""")
todo["mes"] = pd.to_datetime(todo["mes"])
meses = sorted((pd.Timestamp(m) for m in todo.loc[todo["considerada"], "mes"].unique()), reverse=True)
if not meses:
    st.info("Aún no hay reservas con ingreso.")
    st.stop()
hoy_mes = pd.Timestamp.now(tz="America/Santiago").tz_localize(None).normalize().replace(day=1)
mes = st.selectbox("Mes", meses, index=meses.index(hoy_mes) if hoy_mes in meses else 0,
                   format_func=lambda m: c.nombre_mes(m) + (" (en curso)" if m == hoy_mes else
                                                            " (futuro)" if m > hoy_mes else ""))

df = todo[todo["mes"] == mes]
df = c.chile_primero(df, ["mercado", "propiedad", "llegada"])
fin = df[df["considerada"]].copy()
canceladas = df[~df["considerada"]]

# Montos de la reserva llevados a las noches de este mes (una reserva de 31-ene a 3-feb aporta 1/3 a enero)
fin["fraccion"] = fin["noches_mes"] / fin["noches_reserva"]
for col in ("total_reserva", "limpieza", "comision"):
    fin[f"{col}_mes"] = fin[col].fillna(0) * fin["fraccion"]
fin["tipo_cambio"] = fin["ingreso_mes_clp"] / fin["ingreso_mes_original"].where(fin["ingreso_mes_original"] != 0)

plata = lambda t: st.column_config.NumberColumn(t, format="localized")  # noqa: E731

# -- Pagado por Airbnb: la cifra oficial, por mes en que Airbnb transfirió ------------------------------
if c.existe("public.vw_airbnb_pagado_mensual"):
    st.subheader("Pagado por Airbnb")
    pg = c.leer("""SELECT CAST(mes AS DATE) AS mes, pagado, transferencias
                   FROM public.vw_airbnb_pagado_mensual
                   WHERE moneda = 'CLP' AND pagado IS NOT NULL""")
    pg["mes"] = pd.to_datetime(pg["mes"])
    pg = pg.sort_values("mes")
    del_mes = pg[pg["mes"] == mes]
    anterior = pg[pg["mes"] == mes - pd.DateOffset(months=1)]
    pagado_mes = float(del_mes["pagado"].sum())
    pagado_ant = float(anterior["pagado"].sum()) if not anterior.empty else None
    p1, p2 = st.columns(2)
    p1.metric(f"Pagado en {c.nombre_mes(mes)} (CLP)", c.dinero(pagado_mes, "CLP"),
              None if not pagado_ant else f"{pagado_mes / pagado_ant - 1:+.1%}".replace(".", ",")
              + f" vs. {c.nombre_mes(mes - pd.DateOffset(months=1))}",
              help="Suma de las transferencias (Payout) de Airbnb con fecha en este mes: exactamente lo que "
                   "muestra Airbnb en Ganancias. Ya descuenta la comisión de Airbnb e incluye la limpieza.")
    p2.metric("Transferencias de Airbnb", f"{int(del_mes['transferencias'].sum())}")
    if mes >= hoy_mes:
        st.caption("Mes en curso: suma solo lo que Airbnb ya transfirió. Los pagos programados aparecen al "
                   "importar el próximo CSV de Airbnb.")

    if c.existe("public.vw_airbnb_pagado_mensual_propiedad"):
        pp = c.leer("""SELECT COALESCE(propiedad, 'Sin propiedad (cargos y créditos de Airbnb)') AS propiedad,
                              SUM(pagado) AS pagado, SUM(reservas) AS reservas
                       FROM public.vw_airbnb_pagado_mensual_propiedad
                       WHERE moneda = 'CLP' AND mes = @mes
                       GROUP BY 1""", {"mes": mes.date()})
        pp = pp.sort_values("pagado", ascending=False)
        c.ver_tabla(pp.rename(columns={"propiedad": "Propiedad", "pagado": "Pagado (CLP)", "reservas": "Reservas"}),
                    titulo=f"Pagado por propiedad en {c.nombre_mes(mes)}",
                    column_config={"Pagado (CLP)": plata("Pagado (CLP)")})
        dif = pagado_mes - float(pp["pagado"].sum())
        if abs(dif) >= 1:
            st.caption(f"La suma por propiedad difiere de lo pagado en {c.dinero(dif, 'CLP')}: son créditos de "
                       "Airbnb en USD (referidos) que llegan convertidos a CLP, o movimientos de otro mes.")

    historia = pg.tail(12).sort_values("mes", ascending=False).assign(mes=lambda d: d["mes"].map(c.nombre_mes))
    c.ver_tabla(historia.rename(columns={"mes": "Mes", "pagado": "Pagado (CLP)", "transferencias": "Transferencias"}),
                titulo="Últimos 12 meses (igual al informe de Airbnb)",
                column_config={"Pagado (CLP)": plata("Pagado (CLP)")})
    st.divider()

# -- Resultado ----------------------------------------------------------------------------------------
st.subheader("Ingreso de las noches del mes")
st.caption("Lo mismo que pagó Airbnb, pero asignado a las **noches de estadía** de este mes (no a la fecha de "
           "pago): así se calculan la ocupación, el ADR, el RevPAR y la meta. Incluye Brasil y otros canales.")
total = float(fin["ingreso_mes_clp"].sum())
meta = c.META_INGRESO_MENSUAL_CLP
noches = int(fin["noches_mes"].sum())
k1, k2, k3, k4 = st.columns(4)
_, estado = c.estado_meta(total / meta)
k1.metric("Ingreso de las noches (CLP)", c.dinero(total, "CLP"), f"{c.pct(total / meta)} de la meta · {estado}",
          delta_color="normal" if total >= meta else "inverse",
          help="Es el mismo número de Inicio y del reporte semanal (KPI de ingresos vs meta).")
k2.metric("Reservas consideradas", f"{fin['id_reserva'].nunique()}")
k3.metric("Noches vendidas", f"{noches}")
k4.metric("Promedio por noche (CLP)", c.dinero(total / noches if noches else None))
if mes >= hoy_mes:
    st.caption("Mes en curso o futuro: incluye las noches ya reservadas que todavía no ocurren, "
               "así que puede subir con nuevas reservas o bajar con cancelaciones.")

# -- Cómo se calcula ------------------------------------------------------------------------------------
st.subheader("Cómo se llega al número")
st.markdown(
    "Por cada reserva **no cancelada**:\n\n"
    "1. **Ingreso** = lo que **Airbnb pagó** por la reserva (reserva + ajustes + resoluciones; sin la comisión "
    "de Airbnb y con la limpieza). Si la reserva es de otro canal o Airbnb aún no la paga, se usa un **estimado** "
    "del Excel de Stays: total de la reserva − limpieza.\n"
    "2. Se reparte **en partes iguales por noche** (÷ noches de la reserva) y se suman solo las noches que caen "
    "en este mes. Una reserva que cruza de un mes a otro aporta a ambos.\n"
    "3. Se convierte a **CLP** con el tipo de cambio del mes de cada noche (`tipo_cambio_mensual` de andina_lab; "
    "si falta el mes, el valor fijo de `tipo_cambio`).\n"
    "4. Se suman todas las reservas de todas las propiedades, Chile y Brasil.\n\n"
    "**No se descuentan** costos de operación. "
    "**No suman** las reservas canceladas ni las noches anteriores a la fecha de alta (o posteriores a la baja) "
    "de cada propiedad.")

fin["fuente"] = fin["fuente_ingreso"].map({"pagado_airbnb": "Pagado por Airbnb"}).fillna("Estimado (Stays)")
puente = []
for (mercado, moneda), g in fin.groupby(["mercado", "moneda"], sort=False):
    original = g["ingreso_mes_original"].sum()
    clp = g["ingreso_mes_clp"].sum()
    puente.append({
        "Mercado": f"{mercado} ({moneda})", "Reservas": g["id_reserva"].nunique(), "Noches": int(g["noches_mes"].sum()),
        "Pagado por Airbnb": g.loc[g["fuente"] == "Pagado por Airbnb", "ingreso_mes_original"].sum(),
        "+ Estimado (Stays)": g.loc[g["fuente"] != "Pagado por Airbnb", "ingreso_mes_original"].sum(),
        "= Ingreso": original, "Tipo de cambio": clp / original if original else None, "Ingreso CLP": clp,
    })
puente = pd.DataFrame(puente)
st.dataframe(puente, hide_index=True, width="stretch",
             column_config={"Pagado por Airbnb": plata("Pagado por Airbnb"),
                            "+ Estimado (Stays)": plata("+ Estimado (Stays)"),
                            "= Ingreso": plata("= Ingreso"), "Ingreso CLP": plata("Ingreso CLP"),
                            "Tipo de cambio": st.column_config.NumberColumn("× Tipo de cambio", format="%.2f")})
st.caption("Montos en la moneda de la reserva y proporcionales a las noches del mes, hasta \"= Ingreso\"; "
           f"la última columna en CLP. Suma de \"Ingreso CLP\": **{c.dinero(total, 'CLP')}**. "
           "\"Estimado\" = otros canales (p. ej. Porto Seguro) y reservas de Airbnb que aún no se pagan.")

sin_tc = int(fin["noches_sin_tipo_cambio"].sum())
if sin_tc:
    st.warning(f"{sin_tc} noches no tienen tipo de cambio a CLP y **no suman** al total. "
               "Agrega la tasa del mes en `tipo_cambio_mensual` (andina_lab).")

# -- Por propiedad -----------------------------------------------------------------------------------------
st.subheader("Por propiedad")
prop = (fin.groupby(["propiedad", "mercado"], sort=False)
           .agg(reservas=("id_reserva", "nunique"), noches=("noches_mes", "sum"), ingreso_clp=("ingreso_mes_clp", "sum"))
           .reset_index().sort_values("ingreso_clp", ascending=False))
prop["participacion"] = prop["ingreso_clp"] / total if total else None
fig = px.bar(prop, x="ingreso_clp", y="propiedad", color="mercado", orientation="h",
             category_orders={"propiedad": prop["propiedad"].tolist(), "mercado": c.ORDEN_MERCADOS},
             color_discrete_map=c.COLOR_MERCADO, custom_data=["noches", "reservas"])
fig.update_traces(hovertemplate="%{y}: %{x:,.0f} CLP · %{customdata[0]} noches · %{customdata[1]} reservas"
                                "<extra></extra>")
fig.update_xaxes(tickformat=",.0f")
st.plotly_chart(c.estilo_figura(fig, alto=100 + 32 * len(prop)).update_layout(hovermode="closest", separators=",."),
                width="stretch")
c.ver_tabla(prop.rename(columns={"propiedad": "Propiedad", "mercado": "Mercado", "reservas": "Reservas",
                                 "noches": "Noches", "ingreso_clp": "Ingreso CLP", "participacion": "% del total"}),
            column_config={"Ingreso CLP": plata("Ingreso CLP"),
                           "% del total": st.column_config.NumberColumn("% del total", format="percent")})

# -- Reserva por reserva --------------------------------------------------------------------------------------
st.subheader("Reserva por reserva")
st.caption("Cada fila suma su \"Ingreso CLP\" al total. Los montos de la reserva están completos (todas sus noches); "
           "\"Ingreso del mes\" es la parte que corresponde a las noches de este mes. Las columnas de Stays "
           "quedan solo como referencia.")
detalle = fin[["propiedad", "mercado", "canal", "fecha_reserva", "llegada", "salida",
               "noches_reserva", "noches_mes", "moneda", "fuente", "ingreso_alojamiento",
               "ingreso_mes_original", "tipo_cambio", "ingreso_mes_clp", "total_reserva", "limpieza"]]
st.dataframe(detalle, hide_index=True, width="stretch",
             column_config={"propiedad": "Propiedad", "mercado": "Mercado", "canal": "Canal",
                            "fecha_reserva": st.column_config.DateColumn("Reservada", format="DD-MM-YYYY"),
                            "llegada": st.column_config.DateColumn("Llegada", format="DD-MM-YYYY"),
                            "salida": st.column_config.DateColumn("Salida", format="DD-MM-YYYY"),
                            "noches_reserva": "Noches reserva", "noches_mes": "Noches en el mes", "moneda": "Moneda",
                            "fuente": "Fuente", "ingreso_alojamiento": plata("Ingreso (total)"),
                            "ingreso_mes_original": plata("Ingreso del mes"),
                            "tipo_cambio": st.column_config.NumberColumn("Tipo de cambio", format="%.2f"),
                            "ingreso_mes_clp": plata("Ingreso CLP"),
                            "total_reserva": plata("Total Stays (ref.)"), "limpieza": plata("Limpieza Stays (ref.)")})
st.download_button("Descargar CSV", detalle.to_csv(index=False).encode("utf-8-sig"),
                   file_name=f"ingresos_{mes:%Y-%m}.csv", mime="text/csv")

if not canceladas.empty:
    st.markdown(f"**Canceladas, no suman** ({canceladas['id_reserva'].nunique()} con noches en este mes)")
    st.dataframe(canceladas[["propiedad", "canal", "llegada", "salida", "noches_mes",
                             "moneda", "total_reserva", "status_reserva", "fecha_cancelacion"]],
                 hide_index=True, width="stretch",
                 column_config={"propiedad": "Propiedad", "canal": "Canal",
                                "llegada": st.column_config.DateColumn("Llegada", format="DD-MM-YYYY"),
                                "salida": st.column_config.DateColumn("Salida", format="DD-MM-YYYY"),
                                "noches_mes": "Noches en el mes", "moneda": "Moneda",
                                "total_reserva": plata("Total reserva"), "status_reserva": "Estado",
                                "fecha_cancelacion": st.column_config.DateColumn("Cancelada", format="DD-MM-YYYY")})
