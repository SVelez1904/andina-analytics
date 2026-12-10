# Rama `datos`

Solo datos, sin código. La escribe la tarea programada de los jueves; el dashboard la lee desde
`https://raw.githubusercontent.com/SVelez1904/andina-analytics/datos/airbnb_publico.csv`.

- `anuncios.csv` — anuncios a leer (ID y link). Para agregar o quitar un anuncio, edita este archivo.
- `airbnb_publico.csv` — una fila por anuncio y semana, con lo que muestra la página pública del anuncio.

Columnas de `airbnb_publico.csv`:

| columna | qué es |
|---|---|
| fecha | día de la lectura (AAAA-MM-DD, hora de Chile) |
| listing_id | ID del anuncio en Airbnb (el número del link /rooms/…) |
| rating | calificación general (punto decimal) |
| n_reviews | total de reseñas |
| guest_favorite | true / false |
| limpieza, exactitud, checkin, comunicacion, ubicacion, valor | notas por categoría |
| estado | `ok`, o `error` si la página no se pudo leer (resto de columnas vacías) |

Reglas para la tarea: una sola fila por (fecha, listing_id); si ya existe, se reemplaza; nunca se
borran filas de otras fechas. Aquí no van nombres de propiedades ni números de departamento
(el repo es público): los nombres se ponen en los Secrets de Streamlit, sección `[airbnb_anuncios]`.
