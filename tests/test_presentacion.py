"""Presentación de rendimiento (.pptx) con datos sintéticos:  pytest -q tests/test_presentacion.py"""
from io import BytesIO

import pandas as pd
from pptx import Presentation

from analitica import presentacion as pr


def datos():
    meses = pd.date_range("2024-11-01", "2025-12-01", freq="MS")
    props = [("Depto A", "Chile", "CLP", 1.0), ("Depto B", "Chile", "CLP", 1.0), ("Casa P", "Brasil", "BRL", 110.0)]
    kp = pd.DataFrame([{"propiedad": p, "mercado": m, "moneda_local": mon, "mes": mes, "estado_mes": "cerrado",
                        "noches_disponibles": 30, "noches_vendidas": 20 if p != "Depto B" else 10,
                        "ingreso_alojamiento": 1_000_000 / fx, "ingreso_alojamiento_clp": 1_000_000}
                       for mes in meses for p, m, mon, fx in props])
    fin = pd.DataFrame([{"mes": mes, "considerada": True, "id_reserva": f"{p}{mes:%m}{i}", "propiedad": p,
                         "mercado": m, "canal": "Airbnb" if m == "Chile" else "Booking.com", "noches_mes": 5,
                         "ingreso_mes_clp": 250_000, "fuente_ingreso": "pagado_airbnb" if m == "Chile" else
                         "estimado_stays"} for mes in meses for p, m, _, _ in props for i in range(4)])
    pag = pd.DataFrame({"mes": meses, "moneda": "CLP", "pagado": 1_900_000, "transferencias": 6})
    pagp = pd.DataFrame([{"mes": mes, "moneda": "CLP", "propiedad": p, "pagado": 950_000, "reservas": 4}
                         for mes in meses for p in ("Depto A", "Depto B")])
    conc = pd.DataFrame([{"mes": mes, "ingreso_noches": 3_000_000, "airbnb_llegadas_anteriores": 200_000,
                          "otros_canales": 1_000_000, "airbnb_noches_meses_siguientes": 150_000,
                          "airbnb_llegadas_del_mes": 1_950_000, "pagado": 1_900_000, "por_pagar": 0,
                          "pagado_mas_por_pagar": 1_900_000, "diferencia_resto": -50_000} for mes in meses])
    rmen = pd.DataFrame([{"propiedad": "Depto A", "mes": mes, "reviews_con_nota": 3, "suma_general": 14,
                          "general": 4.67, "reviews_bajo_5": 1, "nota_minima": 4} for mes in meses])
    ract = pd.DataFrame([{"propiedad": "Depto A", "criticidad": "OK", "promedio_acumulado": 4.95,
                          "reviews_acumuladas": 40, "promedio_3m": 4.9, "reviews_3m": 9,
                          "peor_categoria_3m": "Limpieza", "peor_nota_3m": 4.7, "motivo": None},
                         {"propiedad": "Depto B", "criticidad": "Crítico", "promedio_acumulado": 4.7,
                          "reviews_acumuladas": 20, "promedio_3m": 4.6, "reviews_3m": 5,
                          "peor_categoria_3m": "Ubicación", "peor_nota_3m": 4.2, "motivo": "acumulado 4.7 < 4.8"}])
    return {"kp": kp, "fin": fin, "pag": pag, "pagp": pagp, "conc": conc, "rmen": rmen, "ract": ract}


def test_genera_portafolio_y_una_lamina_por_propiedad():
    b = pr.generar(datos(), "2025-11-01", meta=14_000_000, hoy="2025-12-04")
    prs = Presentation(BytesIO(b))
    assert len(prs.slides) == 7 + 3
    textos = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "Noviembre 2025" in textos and "Depto B" in textos and "Casa P" in textos


def test_kpis_y_comparacion():
    c = pr.comparar(datos()["kp"], "2025-11-01", lambda k: k["mercado"] == "Chile")
    assert c["mes"]["ocupacion"] == 30 / 60
    assert c["mes"]["adr"] == 2_000_000 / 30
    assert c["anio"]["vendidas"] == 30          # nov 2024 existe
    assert pr.var_txt(0.6, 0.5, puntos=True) == "+10,0 pp"


def test_estado_anuncios():
    est = pr.estado_anuncios(datos()["kp"], datos()["ract"], "2025-11-01").set_index("propiedad")
    assert est.loc["Depto B", "estado"] == "Crítico"            # reviews mandan
    assert est.loc["Depto A", "estado"] == "OK"
    assert est.loc["Casa P", "estado"] == "Sin datos suficientes"
    assert "Ocupación del mes" in est.loc["Depto B", "alertas"]   # 10/30 < 50 %


def test_sin_datos_no_falla():
    d = datos()
    vacios = {k: v.iloc[0:0] for k, v in d.items() if k != "kp"}
    b = pr.generar({**vacios, "kp": d["kp"]}, "2025-11-01", meta=None, hoy="2025-12-04")
    assert len(Presentation(BytesIO(b)).slides) == 10


def test_animaciones_y_transiciones():
    prs = Presentation(BytesIO(pr.generar(datos(), "2025-11-01", meta=14_000_000, hoy="2025-12-04")))
    for s in prs.slides:
        assert s._element.find("{%s}transition" % pr.P_NS) is not None
    resumen = prs.slides[1]
    ids = {sh.shape_id for sh in resumen.shapes}
    grupos = pr.grupos_animables(resumen)
    assert len(grupos) >= 4 and all(i in ids for g in grupos for i in g)
    assert resumen._element.find("{%s}timing" % pr.P_NS) is not None


def test_reestilar_cambia_paleta_y_anima():
    from analitica.presentacion import PALETA_ANTERIOR
    viejo = pr.generar(datos(), "2025-11-01", animado=False, hoy="2025-12-04")
    # simular un archivo de la versión 1: pasar la paleta actual a la anterior
    inversa = {v: k for k, v in PALETA_ANTERIOR.items()}
    prs = Presentation(BytesIO(viejo))
    for parte in prs.part.package.iter_parts():
        if str(parte.partname).startswith("/ppt/slides/slide"):
            xml = parte.blob.decode()
            for nuevo, ant in inversa.items():
                xml = xml.replace(f'val="{nuevo}"', f'val="{ant}"')
            parte._element = pr.parse_xml(xml.encode())
    v1 = pr._guardar(prs)
    assert b"2A78D6" in b"".join(p.blob for p in Presentation(BytesIO(v1)).part.package.iter_parts()
                                 if "slide" in str(p.partname))
    nuevo = Presentation(BytesIO(pr.reestilar(v1)))
    blobs = b"".join(p.blob for p in nuevo.part.package.iter_parts() if "slides/slide" in str(p.partname))
    assert b"2A78D6" not in blobs and pr.PRIMARIO.encode() in blobs and b"p:timing" in blobs
