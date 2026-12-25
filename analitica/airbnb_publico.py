"""Calificación pública de los anuncios de Airbnb (rating, reseñas, Guest Favorite, categorías).

Una tarea programada de Claude lee cada jueves la página pública de cada anuncio y agrega una fila
por anuncio a `airbnb_publico.csv` en la rama `datos` de este repo. El dashboard lee ese CSV
directo desde GitHub, así que se actualiza solo: no pasa por Postgres ni por subir_bigquery.

El CSV solo guarda el ID del anuncio (el repo es público). Los nombres de las propiedades van en
los Secrets de Streamlit:

    [airbnb_anuncios]
    "1683622000159477972" = "Mariano 917"
"""
import pandas as pd

URL_DATOS = "https://raw.githubusercontent.com/SVelez1904/andina-analytics/datos/airbnb_publico.csv"

CATEGORIAS = {"limpieza": "Limpieza", "exactitud": "Exactitud", "checkin": "Llegada",
              "comunicacion": "Comunicación", "ubicacion": "Ubicación", "valor": "Calidad-precio"}
NUMERICAS = ["rating", "n_reviews", *CATEGORIAS]


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def dia_semana(fecha):
    return DIAS[pd.Timestamp(fecha).weekday()]


def proxima_lectura(hoy):
    """El jueves siguiente a hoy (la tarea corre los jueves a las 7:23, hora de Chile).
    Si hoy es jueves, es el próximo: la lectura de hoy ya corrió en la mañana."""
    hoy = pd.Timestamp(hoy).normalize()
    return hoy + pd.Timedelta(days=(3 - hoy.weekday()) % 7 or 7)


def cargar(fuente=URL_DATOS):
    """Lee el CSV y deja solo las lecturas buenas, con tipos limpios."""
    df = pd.read_csv(fuente, dtype={"listing_id": str})
    if "estado" in df:
        df = df[df["estado"].fillna("ok").str.strip().str.lower().eq("ok")]
    df = df.copy()
    df["fecha"] = pd.to_datetime(df["fecha"]).dt.normalize()
    for col in NUMERICAS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["guest_favorite"] = df["guest_favorite"].astype(str).str.strip().str.lower().isin(["true", "1", "si", "sí", "yes"])
    # Si una fecha quedó repetida para un anuncio, vale la última fila escrita
    return df.drop_duplicates(["fecha", "listing_id"], keep="last").sort_values(["listing_id", "fecha"])


def con_nombres(df, nombres=None):
    """Agrega la columna `propiedad` con el nombre de los Secrets; si falta, 'Anuncio …1234'."""
    nombres = {str(k): v for k, v in (nombres or {}).items()}
    df = df.copy()
    df["propiedad"] = df["listing_id"].map(nombres).fillna("Anuncio …" + df["listing_id"].str[-4:])
    return df


def resumen(df):
    """Última lectura de cada anuncio comparada con la anterior."""
    filas = []
    for _, g in df.groupby("listing_id"):
        g = g.sort_values("fecha")
        act = g.iloc[-1]
        ant = g.iloc[-2] if len(g) > 1 else None
        cats = act[list(CATEGORIAS)].astype(float)
        peor = cats.idxmin() if cats.notna().any() else None
        fila = act.to_dict()
        fila.update({
            "fecha_anterior": ant["fecha"] if ant is not None else pd.NaT,
            "cambio_rating": act["rating"] - ant["rating"] if ant is not None else None,
            "reviews_nuevas": act["n_reviews"] - ant["n_reviews"] if ant is not None else None,
            "cambio_gf": ("Ganó" if act["guest_favorite"] and not ant["guest_favorite"] else
                          "Perdió" if ant["guest_favorite"] and not act["guest_favorite"] else "")
                         if ant is not None else "",
            "peor_categoria": CATEGORIAS.get(peor),
            "peor_nota": cats.min() if peor else None,
        })
        filas.append(fila)
    return pd.DataFrame(filas)


def alertas(res, piso_categoria=4.6):
    """Frases cortas con lo que cambió o necesita atención esta semana."""
    def num(v, dec):
        return f"{v:.{dec}f}".replace(".", ",")

    out = []
    for _, r in res.sort_values("rating").iterrows():
        p = r.get("propiedad", r["listing_id"])
        if r["cambio_gf"] == "Perdió":
            out.append(f"🔴 **{p}** perdió el Guest Favorite.")
        elif r["cambio_gf"] == "Ganó":
            out.append(f"🟢 **{p}** ganó el Guest Favorite.")
        if pd.notna(r["cambio_rating"]) and r["cambio_rating"] <= -0.01:
            out.append(f"🟠 **{p}** bajó de {num(r['rating'] - r['cambio_rating'], 2)} a {num(r['rating'], 2)}.")
        if pd.notna(r["peor_nota"]) and r["peor_nota"] < piso_categoria:
            out.append(f"🟠 **{p}**: {r['peor_categoria']} en {num(r['peor_nota'], 1)}.")
    return out
