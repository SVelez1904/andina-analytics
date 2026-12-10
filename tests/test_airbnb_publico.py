"""Calificación pública de Airbnb (CSV de la rama `datos`)."""
import io

import pandas as pd

from analitica import airbnb_publico as ap

CSV = """fecha,listing_id,rating,n_reviews,guest_favorite,limpieza,exactitud,checkin,comunicacion,ubicacion,valor,estado
2026-12-10,111,4.89,37,true,4.9,4.9,4.9,4.9,5.0,4.9,ok
2026-12-10,222,4.70,23,false,4.4,4.8,4.9,4.7,5.0,4.6,ok
2026-12-17,111,4.87,39,false,4.8,4.9,4.9,4.9,5.0,4.9,ok
2026-12-17,222,4.72,25,false,4.5,4.8,4.9,4.7,5.0,4.6,ok
2026-12-17,333,,,,,,,,,,error
"""


def datos():
    return ap.con_nombres(ap.cargar(io.StringIO(CSV)), {"111": "Depto Prueba"})


def test_cargar_descarta_errores_y_limpia_tipos():
    df = datos()
    assert set(df["listing_id"]) == {"111", "222"}
    assert df["guest_favorite"].dtype == bool
    assert df.loc[df["listing_id"] == "222", "propiedad"].iloc[0] == "Anuncio …222"


def test_resumen_compara_con_lectura_anterior():
    res = ap.resumen(datos()).set_index("listing_id")
    assert res.loc["111", "cambio_gf"] == "Perdió"
    assert res.loc["111", "reviews_nuevas"] == 2
    assert round(res.loc["111", "cambio_rating"], 2) == -0.02
    assert res.loc["222", "peor_categoria"] == "Limpieza"
    assert res.loc["222", "fecha"] == pd.Timestamp("2026-12-17")


def test_alertas():
    frases = ap.alertas(ap.resumen(datos()))
    assert any("Depto Prueba" in f and "perdió el Guest Favorite" in f for f in frases)
    assert any("bajó de 4,89 a 4,87." in f for f in frases)
    assert any("Limpieza en 4,5." in f for f in frases)


def test_primera_lectura_sin_comparacion():
    res = ap.resumen(ap.con_nombres(ap.cargar(io.StringIO(CSV.splitlines()[0] + "\n" + CSV.splitlines()[1]))))
    assert res["cambio_gf"].iloc[0] == "" and pd.isna(res["reviews_nuevas"].iloc[0])
    assert ap.alertas(res) == []


def test_fecha_repetida_vale_la_ultima():
    doble = CSV + "2026-12-17,222,4.75,26,true,4.5,4.8,4.9,4.7,5.0,4.6,ok\n"
    res = ap.resumen(ap.cargar(io.StringIO(doble))).set_index("listing_id")
    assert res.loc["222", "rating"] == 4.75 and bool(res.loc["222", "guest_favorite"])


def test_proxima_lectura_es_jueves():
    assert ap.proxima_lectura("2026-12-10") == pd.Timestamp("2026-12-17")   # jueves -> el siguiente
    assert ap.proxima_lectura("2026-12-11") == pd.Timestamp("2026-12-17")   # viernes
    assert ap.proxima_lectura("2026-12-16") == pd.Timestamp("2026-12-17")   # miércoles
    assert ap.dia_semana("2026-12-10") == "jueves"
