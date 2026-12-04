"""Descargar la presentación de rendimiento de un mes (.pptx): portafolio + una lámina por propiedad."""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

RAIZ = Path(__file__).resolve().parents[1] if Path(__file__).parent.name == "app" else Path(__file__).resolve().parents[2]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import comun as c  # noqa: E402
from analitica import presentacion  # noqa: E402

c.configurar("Presentación de rendimiento")
if not c.conexion_ok():
    st.stop()
if not c.requiere("public.vw_fct_noches", c.COMO_ACTUALIZAR):
    st.stop()

st.caption("Arma un PowerPoint del mes elegido, comparado con el mes anterior y con el mismo mes del año anterior: "
           "ocupación, ADR y RevPAR, ingreso ocurrido, pagado por Airbnb (y cómo se pasa de uno a otro), canal de la "
           "reserva, reviews del mes y estado actual de cada anuncio. Los gráficos son nativos: se pueden editar en "
           "PowerPoint o Google Slides.")

kp = c.mes_completo()
hoy_mes = pd.Timestamp(c.hoy()).replace(day=1)
meses = sorted((pd.Timestamp(m) for m in kp["mes"].unique() if pd.Timestamp(m) <= hoy_mes), reverse=True)
if not meses:
    st.info("Aún no hay meses con datos.")
    st.stop()
mes_cerrado = hoy_mes - pd.DateOffset(months=1)
mes = st.selectbox("Mes", meses, index=meses.index(mes_cerrado) if mes_cerrado in meses else 0,
                   format_func=lambda m: c.nombre_mes(m) + (" (en curso)" if m == hoy_mes else ""))
por_propiedad = st.toggle("Incluir una lámina por propiedad", value=True)
if mes == hoy_mes:
    st.caption("⚠️ Mes en curso: la ocupación y el ingreso incluyen noches ya reservadas que aún no ocurren, y el "
               "pagado por Airbnb suma solo lo transferido hasta el último CSV importado.")


def opcional(objeto, sql):
    """Lee `sql` si `objeto` existe en BigQuery; si no, None (la lámina dirá que no hay datos)."""
    return c.leer(sql) if c.existe(objeto) else None


faltan = [o for o in ("analitica.vw_finanzas_reservas", "public.vw_airbnb_pagado_mensual",
                      "public.vw_airbnb_pagado_mensual_propiedad", "public.vw_conciliacion_ingresos",
                      "public.vw_reviews_mensual", "public.vw_reviews_actual") if not c.existe(o)]
if faltan:
    st.warning("Faltan en BigQuery: " + ", ".join(faltan) + ". Esas láminas saldrán sin datos. " + c.COMO_ACTUALIZAR)

if st.button("Preparar presentación", type="primary"):
    with st.spinner("Armando la presentación..."):
        datos = {
            "kp": kp,
            "fin": opcional("analitica.vw_finanzas_reservas",
                            """SELECT mes, considerada, id_reserva, propiedad, mercado, canal, noches_mes,
                                      ingreso_mes_clp, fuente_ingreso FROM analitica.vw_finanzas_reservas"""),
            "pag": opcional("public.vw_airbnb_pagado_mensual",
                            """SELECT CAST(mes AS DATE) AS mes, moneda, pagado, transferencias
                               FROM public.vw_airbnb_pagado_mensual"""),
            "pagp": opcional("public.vw_airbnb_pagado_mensual_propiedad",
                             """SELECT CAST(mes AS DATE) AS mes, moneda, propiedad, pagado, reservas
                                FROM public.vw_airbnb_pagado_mensual_propiedad"""),
            "conc": opcional("public.vw_conciliacion_ingresos",
                             """SELECT CAST(mes AS DATE) AS mes, ingreso_noches, airbnb_llegadas_anteriores,
                                       otros_canales, airbnb_noches_meses_siguientes, airbnb_llegadas_del_mes,
                                       pagado, por_pagar, pagado_mas_por_pagar, diferencia_resto
                                FROM public.vw_conciliacion_ingresos"""),
            "rmen": opcional("public.vw_reviews_mensual",
                             """SELECT propiedad, CAST(mes AS DATE) AS mes, reviews_con_nota, suma_general,
                                       reviews_bajo_5, nota_minima
                                FROM public.vw_reviews_mensual WHERE reviews_con_nota > 0"""),
            "ract": opcional("public.vw_reviews_actual",
                             """SELECT propiedad, criticidad, promedio_acumulado, reviews_acumuladas, promedio_3m,
                                       reviews_3m, peor_categoria_3m, peor_nota_3m, motivo
                                FROM public.vw_reviews_actual"""),
        }
        st.session_state["pptx"] = (mes, por_propiedad, presentacion.generar(
            datos, mes, meta=c.META_INGRESO_MENSUAL_CLP, hoy=c.hoy(), por_propiedad=por_propiedad))

listo = st.session_state.get("pptx")
if listo and listo[0] == mes and listo[1] == por_propiedad:
    st.download_button("⬇️ Descargar presentación (.pptx)", listo[2],
                       file_name=f"Rendimiento {mes:%Y-%m}.pptx",
                       mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
    st.success("Lista. Láminas: portada, resumen del portafolio, ocurrido vs. pagado, evolución de 12 meses, "
               "canales, reviews del mes, estado de los anuncios" + (" y una por propiedad." if por_propiedad else "."))

with st.expander("Cómo se calcula el estado del anuncio"):
    st.markdown(
        f"- **Reviews (criticidad):** Crítico si el acumulado < 4,80, el promedio de 3 meses < 4,70 o hubo una review "
        f"≤ 3 en el mes; Alerta si el acumulado < 4,90 o el de 3 meses < 4,85.\n"
        f"- **Demanda:** Alerta si la ocupación del mes es menor a {c.pct(presentacion.OCUPACION_BAJA)} o si el mes "
        f"siguiente tiene menos de {c.pct(presentacion.RESERVADO_SIGUIENTE_BAJO)} ya reservado.\n"
        "- El estado final es el peor de los dos. El CSV de Airbnb no trae si el anuncio está activo o pausado: "
        "una propiedad aparece mientras tenga noches disponibles en Stays (hasta su fecha de baja).")
