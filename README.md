# andina_analytics

Análisis, pronóstico, IA y dashboard del negocio de arriendo de corto plazo.
Es el "cerebro" que trabaja **encima** de los datos que carga `andina_lab`.

---

## Índice

1. [Cómo encaja con andina_lab](#1-cómo-encaja-con-andina_lab)
2. [Estructura de carpetas](#2-estructura-de-carpetas)
3. [Instalación (una sola vez)](#3-instalación-una-sola-vez)
4. [Rutina: qué hacer cuando llegan datos nuevos](#4-rutina-qué-hacer-cuando-llegan-datos-nuevos)
5. [Pronóstico de ocupación](#5-pronóstico-de-ocupación)
6. [Clasificación de reviews con IA](#6-clasificación-de-reviews-con-ia)
7. [Reporte semanal](#7-reporte-semanal)
8. [Dashboard (Streamlit)](#8-dashboard-streamlit)
9. [Tablas y vistas del esquema `analitica`](#9-tablas-y-vistas-del-esquema-analitica)
10. [Seguridad y privacidad](#10-seguridad-y-privacidad)
11. [Costos de la IA](#11-costos-de-la-ia)
12. [Solución de problemas](#12-solución-de-problemas)
13. [Limitaciones conocidas e ideas para después](#13-limitaciones-conocidas-e-ideas-para-después)
14. [Referencia rápida de comandos](#14-referencia-rápida-de-comandos)

---

## 1. Cómo encaja con andina_lab

```
 Stays / Airbnb (Excel descargados)
            │
            ▼
 ┌──────────────────────────┐        usuario: stays (dueño)
 │ andina_lab  (Django)     │  ───►  esquema public
 │ importa, limpia, valida  │        tablas: reservas, avaliaciones, dim_propiedades,
 └──────────────────────────┘                hechos_airbnb_conversion, ...
                                     vistas: vw_kpis_*, vw_reviews_*, vw_scorecard_mensual,
                                             vw_controles_calidad, ...
            │  (solo lectura)
            ▼
 ┌──────────────────────────┐        usuario: analitica_app
 │ andina_analytics (este)  │  ───►  esquema analitica
 │ pronóstico, IA, reporte, │        pronósticos, temas de reviews, reportes
 │ dashboard                │
 └──────────────────────────┘
            │
            ▼
   Dashboard (navegador) · PDF semanal
```

| | andina_lab | andina_analytics |
|---|---|---|
| Para qué | **Poblar** la base: importar y limpiar | **Analizar**: pronosticar, clasificar, reportar, mostrar |
| Usuario de la base | `stays` (puede todo) | `analitica_app` (lee `public`, escribe solo en `analitica`) |
| Se usa | Cada vez que descargas un Excel | Después de importar, y para mirar el dashboard |

Los dos usan **la misma base Postgres** que corre en Docker. andina_analytics **nunca modifica**
tus tablas de negocio: si algo sale mal aquí, tus datos de andina_lab no se tocan.

**Qué se actualiza solo y qué no:**

- Las **vistas** de andina_lab (`vw_kpis_*`, `vw_reviews_*`, scorecard, controles) se calculan al
  momento de consultarlas: apenas importas, ya están al día.
- El **pronóstico** es una "foto" de un día: hay que volver a calcularlo (`--guardar`).
- La **clasificación de reviews** solo procesa las reviews nuevas cuando la corres.
- El **reporte** se genera cuando lo pides.

---

## 2. Estructura de carpetas

```
andina_analytics/
├── .env.example            plantilla de configuración (copiar a .env)
├── .env                    TU configuración: claves. Nunca se sube a Git
├── requirements.txt        librerías de Python
├── sql/
│   └── esquema_analitica.sql   crea el usuario analitica_app, el esquema analitica, tablas y vistas
├── analitica/              la lógica (se ejecuta con python -m analitica.<módulo>)
│   ├── config.py           lee el .env
│   ├── db.py               conexión a Postgres
│   ├── pronostico.py       pronóstico de ocupación e ingresos
│   ├── reviews_ia.py       clasificación de comentarios con Claude Haiku
│   └── reporte.py          reporte semanal HTML / PDF
├── app/                    dashboard Streamlit
│   ├── Inicio.py           portada (resumen)
│   ├── comun.py            colores, formatos y conexión compartidos
│   └── pages/
│       ├── 1_Ocupacion.py
│       ├── 2_Reviews.py
│       ├── 3_Conversion.py
│       ├── 4_Reporte.py
│       └── 5_Finanzas.py
├── .streamlit/config.toml  colores del dashboard
├── reportes/               aquí quedan los PDF/HTML generados
└── tests/                  pruebas automáticas (pytest)
```

---

## 3. Instalación (una sola vez)

Requisitos: Docker con la base de andina_lab corriendo, Python 3.11 o más nuevo y `psql`.

### 3.1 Entorno de Python

```bash
cd ~/andina_analytics
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`source .venv/bin/activate` hay que hacerlo **cada vez que abres una terminal nueva** para trabajar
en este proyecto (el prompt muestra `(.venv)` cuando está activo).

Para que el reporte salga en PDF, weasyprint necesita librerías del sistema:

```bash
sudo apt install libpango-1.0-0 libpangoft2-1.0-0        # Ubuntu / Debian / WSL
sudo dnf install pango                                    # Fedora
```

Sin ellas el reporte se genera igual, pero solo en HTML.

### 3.2 Usuario y esquema de análisis

Inventa una clave **nueva** para `analitica_app` (distinta a la de `stays`) y ejecuta con el usuario
`stays` (te pedirá la clave de `stays`, la del `.env` de andina_lab):

```bash
psql -h localhost -U stays -d stays -v analitica_pass='LA-CLAVE-NUEVA' -f sql/esquema_analitica.sql
```

Qué hace:

- Crea el usuario `analitica_app` con esa clave.
- Le da permiso de **lectura** sobre todo el esquema `public`, **excepto** `dim_hospedes`,
  `vw_reservas_analisis` (tienen datos de huéspedes) y las tablas de usuarios de Django.
- Crea el esquema `analitica` con sus tablas y vistas (ver sección 9).

Se puede volver a ejecutar cuando quieras: no borra datos. Sirve para cambiar la clave o si
aparece un error de permisos. **Ojo:** cada ejecución deja como clave de `analitica_app` la que pases en
`analitica_pass`; si solo quieres crear vistas nuevas, pasa la misma del `.env`:
`-v analitica_pass="$(grep '^ANALITICA_DB_PASSWORD=' .env | cut -d= -f2-)"`.

### 3.3 Archivo `.env`

```bash
cp .env.example .env
nano .env
```

| Variable | Qué poner |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME` | Normalmente `localhost`, `5432`, `stays` |
| `ANALITICA_DB_USER` | `analitica_app` |
| `ANALITICA_DB_PASSWORD` | **La misma clave** que pusiste en `analitica_pass` |
| `ANTHROPIC_API_KEY` | Opcional. Vacío = sin IA (ver sección 11) |
| `CLAUDE_MODELO_REVIEWS`, `CLAUDE_MODELO_REPORTE` | Dejar `claude-haiku-4-5-20251001` |
| `CONFIABLE_DESDE` | `2026-05-16` (ver sección 5) |
| `META_INGRESO_MENSUAL_CLP` | `14000000`: meta de ingresos mensual del KPI financiero (ver sección 7) |

Guarda con Ctrl+O, Enter y sal con Ctrl+X.

### 3.4 Comprobar que todo funciona

```bash
pytest -q                          # 10 pruebas, no necesitan la base
python -m analitica.pronostico     # debe mostrar el pronóstico de 3 meses
```

---

## 4. Rutina: qué hacer cuando llegan datos nuevos

### Paso 1 · andina_lab (cargar)

```bash
cd ~/andina_lab && source .venv/bin/activate
python manage.py importar_reservas data/reservas/ARCHIVO.xlsx
python manage.py importar_avaliaciones data/reviews/ARCHIVO.xlsx
python manage.py importar_conversion_airbnb data/conversion/plantilla_conversion_airbnb.xlsx   # 1 vez al mes
```

Consejo: al exportar reservas de Stays, usa un rango que **cubra las llegadas futuras** (no solo
las reservas creadas esta semana). Así se actualizan también cambios de fecha y cancelaciones.

### Paso 2 · andina_analytics (analizar)

```bash
cd ~/andina_analytics && source .venv/bin/activate
python -m analitica.pronostico --guardar     # SIEMPRE después de importar reservas
python -m analitica.reviews_ia               # si hay reviews nuevas y tienes API key
python -m analitica.reporte                  # opcional: genera el PDF semanal
python -m analitica.subir_bigquery           # SIEMPRE al final: copia los datos al dashboard
```

### Paso 3 · Mirar

El dashboard lee de **BigQuery** (no de Postgres): abre la app publicada en Streamlit Cloud, o en tu
computador:

```bash
streamlit run app/Inicio.py
```

Se abre en http://localhost:8501. Para cerrarlo, Ctrl+C en esa terminal.
El dashboard guarda los datos en caché y detecta solo las subidas nuevas (máx. 10 minutos); para verlas al
tiro usa **🔄 Actualizar datos** en la barra lateral (ver 8.6).

### Frecuencia sugerida

| Qué | Cuándo |
|---|---|
| Importar reservas + pronóstico `--guardar` | 1-2 veces por semana (el dashboard avisa si el pronóstico tiene más de 7 días) |
| Importar reviews + `reviews_ia` | Cuando bajes el Excel de reviews |
| Conversión de Airbnb | 1 vez al mes (los últimos 30 días cerrados) |
| Reporte | 1 vez por semana (por ejemplo, el lunes) |
| `--backtest` | 1 vez al mes, para ver si el pronóstico sigue acertando |

---

## 5. Pronóstico de ocupación

`python -m analitica.pronostico`

### Cómo funciona (método "pickup")

Para cada propiedad y cada noche de los próximos 3 meses:

- Si la noche **ya está reservada** → cuenta 1.
- Si está **libre** → cuenta la probabilidad de que se venda a tiempo, según cuántos días faltan.

```
pronóstico del mes = noches ya reservadas + Σ (noches libres × probabilidad según anticipación)
```

**La probabilidad se aprende de tus propias reservas.** Mira, en el pasado, todas las noches que
estaban libres a X días de distancia, y cuenta cuántas terminaron vendiéndose. Por ejemplo, con tus
datos la curva quedó así:

| Días que faltan | 0-2 | 3-6 | 7-13 | 14-20 | 21-29 | 30+ |
|---|---|---|---|---|---|---|
| Prob. de que una noche libre se venda | ~7 % | ~31 % | ~46 % | ~53 % | ~58 % | ~62 % |

Luego cada propiedad se ajusta con un **factor propio**: si en los últimos 120 días vendió más
(o menos) de lo que la curva general esperaba, su probabilidad sube (o baja). Con pocos datos el
factor se acerca a 1 (suavizado), para no exagerar.

El **ingreso pronosticado** = ingreso de lo ya reservado + noches probables × ADR promedio de la
propiedad en los últimos 90 días, en la moneda de cada propiedad (CLP o BRL).

### Qué fecha usa como "hoy"

Por defecto, el día en que lo corres. Cuenta como "ya reservada" cualquier reserva creada hasta
ese mismo día (incluidas las que importaste hoy).

### Por qué `CONFIABLE_DESDE = 2026-05-16`

Las reservas migradas a Stays aparecen todas "creadas" el 15-05-2026, aunque se hicieron antes.
Eso confundiría el cálculo de anticipación, así que la curva solo aprende de reservas creadas
desde el 16-05-2026. Con el tiempo habrá más historia y será más precisa.

### Opciones

| Comando | Qué hace |
|---|---|
| `python -m analitica.pronostico` | Muestra el pronóstico en pantalla (no guarda) |
| `python -m analitica.pronostico --guardar` | Además lo guarda para el dashboard y el reporte |
| `python -m analitica.pronostico --meses 6` | Pronostica 6 meses en vez de 3 |
| `python -m analitica.pronostico --fecha-corte 2026-09-01` | "Como si hoy fuera" esa fecha |
| `python -m analitica.pronostico --csv pronostico.csv` | Exporta a CSV para Excel |
| `python -m analitica.pronostico --backtest` | Mide el error en meses pasados |

### Cómo leer el backtest

Pronostica cada mes cerrado como si fuera el día 1 y el día 15, y lo compara con lo que realmente
pasó. Muestra dos errores:

- **Error del pronóstico**: cuánto se equivocó el modelo.
- **Error sin pronóstico**: cuánto te equivocarías mirando solo lo ya reservado.

En las pruebas: ~9 puntos de ocupación por propiedad con el modelo, contra ~20-22 sin él.

### Dónde se guarda

- `analitica.pronostico_ocupacion`: una fila por propiedad y mes, por cada fecha de corte.
- `analitica.pronostico_noches`: una fila por propiedad y noche futura (reservada o no, y su probabilidad).

Si lo corres varias veces el mismo día, la foto de ese día se reemplaza. Las fotos de días
anteriores se conservan (sirven para comparar después).

---

## 6. Clasificación de reviews con IA

`python -m analitica.reviews_ia` · requiere `ANTHROPIC_API_KEY`

### Qué hace

Lee cada review que tenga comentario (público o privado) y le pide a **Claude Haiku** que extraiga
los temas concretos que menciona. Por cada tema guarda:

| Campo | Ejemplo |
|---|---|
| `tema` | limpieza, ropa_de_cama, mantenimiento, equipamiento, cocina, bano, climatizacion, wifi_tv, privacidad, ruido, seguridad, check_in, comunicacion, ubicacion, precio_valor, exactitud, espacio, vista, externo, otro |
| `sentimiento` | positivo (elogio) · negativo (queja) · neutro (sugerencia amable) |
| `severidad` | 1 = detalle · 2 = molestia clara · 3 = grave (higiene, seguridad, algo que no funcionó en toda la estadía). Solo quejas/sugerencias |
| `cita` | La frase textual del huésped (máx. 25 palabras, en su idioma) |
| `fuente` | publico o privado |
| `accion_sugerida` | Acción operativa concreta, ej. "Revisar presión del agua caliente" |

- `externo` = problemas que no dependen de ti (clima, cortes de luz, obras). No cuentan como pendientes.
- Si la review es solo un elogio general ("todo excelente") se marca como revisada sin temas.
- La IA no inventa causas: si una nota es 4 sin explicación, no genera tema.

### Opciones

| Comando | Qué hace |
|---|---|
| `python -m analitica.reviews_ia --dry-run --limite 3` | Muestra exactamente qué se enviaría. **No gasta** |
| `python -m analitica.reviews_ia --limite 5` | Clasifica solo 5 (para probar) |
| `python -m analitica.reviews_ia` | Clasifica todas las que faltan |
| `python -m analitica.reviews_ia --reclasificar` | Vuelve a clasificar todas (reemplaza los temas) |

Al terminar muestra cuántos tokens usó y el costo aproximado en dólares.

### Para qué sirve

- **Pendientes por propiedad** (`vw_pendientes_propiedad`): quejas de los últimos 90 días ordenadas
  por **prioridad = suma de severidades**. Una queja grave pesa 3; un detalle, 1. Si se repite en
  varias reviews, sube.
- **Fortalezas** (`vw_fortalezas_propiedad`): lo que más elogian; úsalo en título y descripción del anuncio.
- Ambas aparecen en la página **Reviews** del dashboard y en el reporte.

### Criticidad de reviews (viene de andina_lab, no de la IA)

| Estado | Regla |
|---|---|
| 🔴 Crítico | Promedio acumulado < 4,80, **o** promedio 3 meses < 4,70, **o** alguna review ≤ 3 este mes |
| 🟠 Alerta | Acumulado < 4,90, **o** 3 meses < 4,85 |
| 🟢 OK | El resto |
| ⚪ Sin datos suficientes | Menos de 3 reviews |

---

## 7. Reporte semanal

`python -m analitica.reporte`

### Contenido

- **Resumen** y **Acciones de la semana** (texto). La primera viñeta es siempre el KPI financiero.

1. Rendimiento financiero: ingresos vs meta (ver abajo).
2. Desempeño del último mes cerrado: ocupación, ADR, RevPAR por mercado y por propiedad.
3. Pronóstico de los próximos meses (usa el último `--guardar`; avisa si está viejo).
4. Noches libres en los próximos 21 días.
5. Reviews: estado por propiedad y pendientes según los comentarios.
6. Conversión de Airbnb: última captura y cuello de botella de cada propiedad.
7. Controles de calidad de datos que están en "REVISAR".

En todas las tablas, textos y gráficos (reporte y dashboard), **Chile va siempre antes que Brasil**
(y CLP antes que BRL). El orden está definido en `ORDEN_MERCADO` de `analitica/config.py`.

### KPI financiero: ingresos vs meta

- **Meta**: 14.000.000 CLP al mes de ingreso por alojamiento, para **todo el portafolio** (Brasil se
  convierte a CLP con `ingreso_noche_clp`). Se cambia con `META_INGRESO_MENSUAL_CLP` en el `.env`.
- **Cumplimiento** = ingreso del mes / meta. **Estado**: En meta ≥ 100 % · Cerca ≥ 70 % · Lejos < 70 %.
- El reporte muestra el último mes cerrado (y cuántos de los últimos 6 meses llegaron a la meta), el mes
  en curso con lo ya reservado y cuánto falta, y una tabla de 6 meses con ingreso, meta, cumplimiento,
  diferencia y estado. Si el mes en curso va bajo la meta, se agrega una acción de la semana.
- El mes en curso incluye las noches futuras ya reservadas ("on the books"), así que todavía puede subir.

### ¿Quién escribe el texto?

- **Con API key**: Claude Haiku redacta el resumen y las acciones **usando solo las cifras de las
  tablas** (recibe un resumen numérico, no tus datos crudos). Al pie se indica el modelo.
- **Sin API key** o con `--sin-ia`: el texto se arma con reglas fijas (mismas tablas, redacción más simple).

Las tablas y cifras **siempre** salen de la base, nunca de la IA.

### Dónde queda

- Archivo: `reportes/reporte_AAAA-MM-DD.pdf` (y `.html`).
- Historial: tabla `analitica.reportes` y página **Reporte** del dashboard (desde ahí también se descarga).

### Opciones

| Comando | Qué hace |
|---|---|
| `python -m analitica.reporte` | Genera con IA si hay clave |
| `python -m analitica.reporte --sin-ia` | Sin llamar a la API |
| `python -m analitica.reporte --sin-pdf` | Solo HTML |
| `python -m analitica.reporte --no-guardar` | No lo registra en el historial |
| `python -m analitica.reporte --fecha-corte 2026-10-06` | Reporte "al" día indicado |

---

## 8. Dashboard (Streamlit)

`streamlit run app/Inicio.py` → http://localhost:8501

El dashboard **lee de BigQuery**. Postgres sigue siendo tu base de trabajo: ahí importa andina_lab y ahí
escriben el pronóstico, la clasificación de reviews y el reporte. `python -m analitica.subir_bigquery`
copia a BigQuery solo las tablas y vistas que usa el dashboard (lista `OBJETOS` en ese archivo), cada schema
a un dataset con el mismo nombre (`public`, `analitica`). Usa el usuario `analitica_app`, así que los datos
personales de huéspedes nunca salen de tu computador.

### 8.1 Primera vez en BigQuery

```bash
gcloud auth application-default login                 # tu usuario de Google, una vez
# en el .env: GCP_PROJECT=tu-proyecto-id
python -m analitica.subir_bigquery --dry-run          # revisa qué se va a subir
python -m analitica.subir_bigquery
```

Con este volumen, BigQuery queda dentro de la capa gratuita (10 GB de almacenamiento y 1 TB de consultas al
mes; las cargas no se cobran). Igual conviene crear una alerta de presupuesto de USD 1 en Facturación.

### 8.2 Publicar en Streamlit Community Cloud

1. Cuenta de servicio **solo de lectura** para la app:
   ```bash
   P=tu-proyecto-id
   gcloud iam service-accounts create streamlit-lector --project=$P
   gcloud projects add-iam-policy-binding $P --member=serviceAccount:streamlit-lector@$P.iam.gserviceaccount.com --role=roles/bigquery.dataViewer
   gcloud projects add-iam-policy-binding $P --member=serviceAccount:streamlit-lector@$P.iam.gserviceaccount.com --role=roles/bigquery.jobUser
   gcloud iam service-accounts keys create llave-streamlit.json --iam-account=streamlit-lector@$P.iam.gserviceaccount.com
   ```
2. En share.streamlit.io → **Create app**: repositorio, rama `master`, *Main file path* `app/Inicio.py`.
3. **Advanced settings → Secrets**: pega el contenido de `.streamlit/secrets.toml.example` con los valores
   de `llave-streamlit.json`. Después **borra** el JSON de tu computador (nunca lo subas a Git).
4. Configura el inicio de sesión (8.3). Con eso la app puede quedar pública en **Settings → Sharing**:
   igual solo entran los correos autorizados.

### 8.3 Inicio de sesión con Google (gratis)

El dashboard pide ingresar con Google (`st.login`, en `app/auth.py`) y solo deja pasar cuentas
de Google verificadas (Gmail o de empresa) que estén en `[access] allowed_emails`. Si falta la
configuración, la app no muestra datos.

1. En Google Cloud (mismo proyecto) → **APIs y servicios → Pantalla de consentimiento de OAuth**:
   tipo **Interno** si el proyecto pertenece a la organización de Google Workspace de Andina Group
   (así Google ya rechaza cuentas de fuera); si no, **Externo** y publícala.
2. **Credenciales → Crear credenciales → ID de cliente de OAuth → Aplicación web**. En *URIs de
   redireccionamiento autorizados* agrega `https://tu-app.streamlit.app/oauth2callback` (y
   `http://localhost:8501/oauth2callback` para probar en tu computador).
3. En Streamlit Cloud → **Settings → Secrets**, agrega las secciones `[access]` y `[auth]` de
   `.streamlit/secrets.toml.example` con los correos autorizados, el *client_id*, *client_secret* y un
   `cookie_secret` aleatorio. Para dar o quitar acceso, edita `allowed_emails`.

Para probar en tu computador, crea `.streamlit/secrets.toml` (está en `.gitignore`) con
`redirect_uri = "http://localhost:8501/oauth2callback"`.

La app muestra los datos de la última subida (`_cargado_en` en cada tabla). En la nube, la página **Reporte**
solo muestra y descarga; los reportes se generan en tu computador y se suben con `subir_bigquery`
(si generas desde el dashboard local, se suben solos).

| Página | Qué muestra |
|---|---|
| **Inicio** | KPI financiero: ingreso del último mes cerrado y del mes en curso vs la meta mensual (% de cumplimiento, barra de avance y cuánto falta); último mes cerrado por mercado (ocupación, ADR, RevPAR con variación vs. mes anterior); reservas y reviews del mes que elijas (por defecto el último cerrado): reservas, estadías terminadas, cuántas dejaron review y %, y cuántas aún pueden dejarla; propiedades en Crítico/Alerta; pronóstico de los próximos meses; noches libres de los próximos 7 días; aviso si hay controles de datos para revisar |
| **Ocupación** | Ingresos vs meta del período (total, meta × meses, % de cumplimiento y barras por mes con la meta punteada; siempre todo el portafolio, no depende del filtro de anuncios); ranking de propiedades por mes; **anticipación de las reservas** por anuncio (barras 100 % por tramos: 0–2, 3–7, 8–14, 15–30, 31–60 y más de 60 días entre que se crea la reserva y la llegada, con la mediana junto al nombre; usa todas las reservas desde `CONFIABLE_DESDE` o, con el interruptor, solo las llegadas del período); **reservas y reviews** del período y anuncios filtrados: reservas por mes vs. con review (con el % sobre las terminadas) y % de review por anuncio; pronóstico por propiedad (azul oscuro = ya reservado, azul claro = lo que se espera vender); mapa de calor de los próximos 21 días (gris = reservada, azul claro = libre y con poca probabilidad → necesita precio o promoción) |
| **Reviews** | Estado y criticidad; notas por categoría de los últimos 3 meses; temas de los comentarios (quejas vs. elogios), pendientes con citas y acciones, fortalezas; al final, nota general mes a mes: mapa de calor propiedad × mes con la nota en cada celda (escala 4,5–5: naranjo bajo 4,80, azul desde 4,90) y el detalle de una propiedad con el eje ajustado a sus notas |
| **Conversión** | Embudo de Airbnb de la última captura: visibilidad (1ª página) → atractivo (búsqueda→anuncio) → cierre (anuncio→reserva), con ✅/⚠️ frente a la referencia y el cuello de botella; tendencia por propiedad; acciones registradas |
| **Finanzas** | De dónde sale el ingreso del KPI para el mes elegido: total, % de la meta, puente por mercado (total reservas − limpieza = alojamiento × tipo de cambio = CLP; la comisión se muestra pero no se descuenta), ingreso por propiedad, reserva por reserva (noches del mes, montos, tipo de cambio, CSV) y las canceladas que no suman |
| **Reporte** | Historial y descargas; en tu computador, además, botón para generar el reporte de hoy |

Bajo el título de cada página hay una línea pequeña con la **frescura de los datos**:
"🗓️ Datos hasta el 13-10-2026 (última reserva) · subidos a BigQuery el 15-10-2026 15:19". Si la subida
tiene más de 7 días, agrega "⚠️ conviene actualizar". El ícono **?** de esa línea muestra el proyecto de
BigQuery del que se leen los datos. Es una sola consulta pequeña (2 columnas de `public.vw_fct_noches`)
que queda en caché como todo lo demás (ver 8.6).

**¿De dónde salen los datos?** El dashboard lee **siempre de BigQuery** (`app/bq.py`), nunca de Postgres.
Para ver cuándo se subió cada tabla, en la consola de BigQuery:

```sql
SELECT MAX(_cargado_en) FROM `tu-proyecto-id.public.vw_fct_noches`;   -- en UTC
```

(o mira "Last modified" en los detalles de la tabla). La columna `_cargado_en` la agrega
`python -m analitica.subir_bigquery` en cada subida.

Cada gráfico tiene debajo **"Ver tabla"** con los números exactos (se puede descargar a CSV desde la tabla).

ADR y RevPAR se muestran **por mercado y en su moneda** (CLP para Chile, BRL para Brasil); nunca se mezclan en un mismo eje.

### 8.4 Página Finanzas: de dónde sale el ingreso

**Qué hace.** Explica, para el mes que elijas, cómo se llega al número de **ingresos vs meta** que muestran
Inicio y el reporte semanal: qué reservas suman, cuánto aporta cada una y qué queda fuera. Sirve para
cuadrar el KPI contra Stays o Airbnb y para responder "¿por qué este mes dio X?".

**De dónde extrae la información.** Todo nace en la base Postgres de andina_lab y llega a la página así:

```
andina_lab (Postgres, esquema public)
  reservas             total_reserva, taxa_limpeza, comissao_empresa, moeda, fechas de llegada/salida,
                       status_reserva, data_cancelamento, numero_registro, id_canal
  dim_propiedades      nombre del anuncio (nome_anuncio)
  propiedad_fechas     moneda local de la propiedad (CLP/BRL), fecha de alta y de baja
  dim_canales          nombre del canal (Airbnb, Booking, directo…)
  tipo_cambio_mensual  tasa BRL→CLP de cada mes (respaldo: tipo_cambio, valor fijo)
        │
        ▼  sql/vw_kpis.sql de andina_lab
  public.vw_fct_noches       una fila por propiedad y noche, con el ingreso de esa noche en CLP
        │                    (es lo que suma el KPI de ingresos)
        ▼  sql/esquema_analitica.sql de este proyecto
  analitica.vw_finanzas_reservas   una fila por reserva y mes: agrupa las noches de vw_fct_noches y les
        │                          pega los montos de la reserva (total, limpieza, comisión, canal)
        ▼  python -m analitica.subir_bigquery
  BigQuery (dataset analitica)  →  app/pages/5_Finanzas.py
```

La vista **no toma datos de huéspedes** (nombres, correos, documentos): solo montos, fechas y el N° de
reserva.

**Cómo se calcula el ingreso.** Por cada reserva **no cancelada**:

1. **Ingreso por alojamiento** = `total_reserva − taxa_limpeza` (la limpieza no es ingreso por alojamiento).
2. Se divide **en partes iguales por noche**: ingreso por alojamiento ÷ noches de la reserva.
3. Cada noche se asigna al **mes en que cae**. Una reserva del 30-sep al 3-oct (3 noches) aporta 1 noche a
   septiembre y 2 a octubre.
4. Cada noche se convierte a **CLP** con la tasa de su mes (`tipo_cambio_mensual`; si falta el mes, el valor
   fijo de `tipo_cambio`). Las reservas en CLP quedan igual (tasa 1).
5. Se suman todas las noches del mes de todas las propiedades, Chile y Brasil. Ese total es el KPI.

Ejemplo: reserva de 3 noches por 211.000 CLP con 25.000 de limpieza → 186.000 de alojamiento → 62.000 por
noche. Si 2 noches caen en octubre, aporta 124.000 CLP a octubre.

**Qué NO considera.**

- Reservas **canceladas** (`data_cancelamento` con fecha o estado que contenga "cancel"). Se listan al final
  de la página para que sepas qué quedó fuera, pero no suman.
- Noches **antes de la fecha de alta** o **desde la fecha de baja** de la propiedad (`propiedad_fechas`).
- La **comisión** de la plataforma (`comissao_empresa`) **no se descuenta**: el KPI es ingreso bruto por
  alojamiento. La página la muestra solo como referencia.
- Costos de operación, impuestos, limpieza cobrada al huésped.
- Noches de una moneda sin tipo de cambio a CLP: no suman y la página muestra un aviso con cuántas son.

**Qué muestra la página.**

| Sección | Contenido |
|---|---|
| Resultado | Ingreso del mes en CLP y % de la meta, reservas consideradas, noches vendidas, promedio por noche. El mes en curso y los futuros incluyen noches ya reservadas que aún no ocurren |
| Cómo se llega al número | Puente por mercado, en la moneda de la reserva: total de reservas − limpieza = alojamiento × tipo de cambio = ingreso CLP. Los montos están **prorrateados** a las noches del mes. Comisión aparte, sin descontar |
| Por propiedad | Ingreso CLP por propiedad (barras de color por mercado) y tabla con noches, reservas y % del total |
| Reserva por reserva | Una fila por reserva con noches en el mes: canal, N° de reserva, fechas, noches de la reserva y del mes, total, limpieza, alojamiento total y del mes, tipo de cambio e ingreso CLP. Botón para descargar CSV |
| Canceladas, no suman | Reservas canceladas con noches en ese mes (solo si hay) |

**Cómo verificarlo tú mismo** (pgAdmin, como `stays` o `analitica_app`): las dos consultas deben dar lo mismo.

```sql
-- Lo que suma el KPI
SELECT SUM(ingreso_noche_clp) FROM vw_fct_noches
WHERE vendida AND date_trunc('month', fecha) = '2026-10-01';

-- Lo que suma la página Finanzas
SELECT SUM(ingreso_mes_clp) FROM analitica.vw_finanzas_reservas
WHERE considerada AND mes = '2026-10-01';
```

**Activarla (una vez).** La vista se crea con `sql/esquema_analitica.sql` y se sube con `subir_bigquery`.
Si la página dice *"Todavía no existe analitica.vw_finanzas_reservas"*, ejecuta en tu computador, desde la
carpeta `andina_analytics`:

```bash
# 1) Crear la vista en Postgres. Te pedirá la clave de "stays" (la del .env de andina_lab).
#    analitica_pass se lee del .env para que la clave de analitica_app NO cambie.
psql -h localhost -U stays -d stays \
     -v analitica_pass="$(grep '^ANALITICA_DB_PASSWORD=' .env | cut -d= -f2-)" \
     -f sql/esquema_analitica.sql

# 2) Si BigQuery pide volver a iniciar sesión (RefreshError: Reauthentication is needed)
gcloud auth application-default login

# 3) Subirla a BigQuery (solo esa vista, o sin --solo para subir todo)
python -m analitica.subir_bigquery --solo analitica.vw_finanzas_reservas
```

Luego recarga la página (o **🔄 Actualizar datos** en la barra lateral si sigue el aviso: la lista de tablas
se revisa cada 10 minutos).

### 8.5 Reservas y reviews: cuántas reservas dejan review

Aparece en **Inicio** (un mes, con selector "Mes analizado"; parte en el mes en curso), en **Ocupación**
(período y anuncios de la barra lateral, por mes y por anuncio) y en **Reviews** ("Qué departamentos tienen
review": por mes de salida separa los departamentos con review de los que tuvieron reservas y aún no tienen,
con la situación de cada reserva y las estadías que hoy todavía pueden dejarla).

**De dónde sale.** `analitica.vw_reservas_reviews` (en `sql/esquema_analitica.sql`) toma `public.reservas`
(sin canceladas, mismo criterio que el KPI de ingresos) y le pega `public.avaliaciones` por `id_reserva`:
una fila por reserva, con `con_review`, la fecha y la nota. Se sube a BigQuery con `subir_bigquery`.

**Cómo se cuenta.**

- Cada reserva va al mes de su **salida** (check-out): la review se escribe después de la estadía.
- **Reservas** = reservas no canceladas con salida en el mes. **Estadías terminadas** = las que ya hicieron check-out.
- **% con review** = reservas con review ÷ estadías terminadas (las futuras no cuentan en el denominador).
- **Aún pueden dejarla** = terminadas hace 14 días o menos y sin review (Airbnb da 14 días;
  `DIAS_PARA_REVIEW` en `app/comun.py`). Por eso el mes en curso y el anterior todavía pueden subir.
- Solo se cuentan meses desde el primero que tiene reviews cargadas (hoy, mayo 2026): antes no se
  importaron reviews y el % saldría 0 sin serlo.

Verificar en pgAdmin:

```sql
SELECT mes_salida, COUNT(*) AS reservas, COUNT(*) FILTER (WHERE con_review) AS con_review
FROM analitica.vw_reservas_reviews
GROUP BY 1 ORDER BY 1;
```

**Inicio** parte por el mes en curso, calculado con `@hoy` (`c.mes_completo()`, la misma consulta de Ocupación):
ingreso reservado vs meta y, por mercado, las noches ya ocurridas junto con lo reservado del mes completo. Después
viene "Cómo nos fue con las reviews" (`c.evaluar_reviews()`: evaluación del mes y tabla de todos los anuncios, según la
fecha de la review). El último mes cerrado queda plegado al final. La página **Guía** (`app/pages/6_Guia.py`) explica cómo leer cada página: si
cambia una definición o un umbral, actualízala también ahí.

### 8.6 Caché y consumo de BigQuery

Objetivo: que F5, cambiar de página o mover un filtro **no** lance queries a BigQuery.

**Cómo funciona** (`app/comun.py` y `app/bq.py`):

| Pieza | Qué hace | Costo |
|---|---|---|
| `bq.cliente()` | Cliente de BigQuery creado una vez por servidor (`st.cache_resource`) | — |
| `estado_datos()` | Cada **10 minutos** lee la *metadata* de las tablas (`list_tables` + `get_table`): qué tablas existen y la última modificación (la "versión" de los datos) | Gratis: no es una query |
| `leer(sql, params)` | Ejecuta la query y guarda el resultado con la versión como parte de la llave. TTL de **12 horas** | Solo la primera vez por versión |
| `existe(objeto)` | Revisa la lista de tablas de `estado_datos()` | Gratis |

- Al correr `subir_bigquery` cambia la fecha de modificación de las tablas → en máx. 10 minutos cambia la
  versión → la siguiente visita relee todo una vez. Mientras no subas datos, **ninguna** visita lanza queries.
- **🔄 Actualizar datos** (barra lateral, solo con sesión iniciada) borra la caché para todos al instante.
- Los **filtros se aplican en pandas** sobre lo ya leído (mes, anuncio, propiedad). Las tablas son chicas
  (toda la data pesa < 1 MB), así que leerlas enteras es lo más barato.
- **Sin `CURRENT_DATE()` en el SQL**: la fecha de hoy (Chile) se calcula en Python (`c.hoy()`) y va como
  parámetro `@hoy`. Así BigQuery puede responder desde su propia caché de resultados (gratis).
- **Tope por query**: `maximum_bytes_billed` = 100 MB (`MAX_BYTES_FACTURADOS` en `app/bq.py`). Si una query
  fuera a escanear más, BigQuery la rechaza sin cobrar. No puede ser menor a 10 MB (mínimo facturable).
- **Seguridad**: `configurar()` pide el login **antes** de cualquier lectura, porque la caché es compartida
  entre todos los usuarios del servidor. Todos los correos autorizados ven los mismos datos, así que la llave
  de caché no incluye al usuario. La caché nunca guarda credenciales ni tokens.

**Consumo medido** (dry run, todas las páginas):

| Situación | Antes | Ahora |
|---|---|---|
| Primera carga (caché vacía) | 23 queries · 0,72 MB procesados · ≈ 200 MB facturados | 21 queries · 0,71 MB · ≈ 190 MB |
| F5 en todas las páginas | 0 (si pasaron < 5 min) | 0 |
| Cambiar filtros (mes en Finanzas, período, anuncios, mes en Inicio, propiedad) | 3+ queries (1 por mes en Finanzas, 3 por propiedad en temas IA) | **0** |
| Cada cuánto se relee todo | cada 5 minutos con uso | solo al subir datos (o cada 12 h) |

BigQuery cobra mínimo 10 MB por query: una primera carga son ≈ 0,2 GB del 1 TB gratis al mes.

**Particionamiento**: las tablas no están particionadas y no hace falta: la más grande (`vw_fct_noches`)
tiene ~3.500 filas y 0,3 MB, y particionar no baja del mínimo de 10 MB por query. Revisarlo si alguna tabla
pasa de ~1 GB.

**Verificar en BigQuery que no hay queries de más**: consola de BigQuery → **Historial de trabajos** →
pestaña **Historial del proyecto**, filtra por *Usuario* = la cuenta `streamlit-lector@…`. Anota el último
trabajo, aprieta F5 y cambia filtros en el dashboard, y vuelve a cargar el historial: no debe aparecer
ninguno nuevo. También con SQL:

```sql
SELECT creation_time, total_bytes_billed, cache_hit, LEFT(query, 80) AS query
FROM `region-us`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
WHERE user_email LIKE 'streamlit-lector@%'
  AND creation_time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 HOUR)
ORDER BY creation_time DESC;
```

(`cache_hit = true` y `total_bytes_billed = 0` = BigQuery respondió desde su caché de resultados.)

---

### 8.x Calificación pública en Airbnb (se actualiza sola cada jueves)

Arriba en la página **Reviews**. Muestra lo que ve un huésped en cada anuncio: rating, n° de reseñas,
Guest Favorite y notas por categoría, comparado con la lectura anterior.

- **De dónde sale:** una tarea programada de Claude abre cada jueves la página pública de cada anuncio
  (sin iniciar sesión y sin abrir la lista de reseñas) y agrega una fila por anuncio a
  `airbnb_publico.csv` en la rama **`datos`** de este repo.
- **Cómo llega al dashboard:** se lee directo desde GitHub (`analitica/airbnb_publico.py`, caché de 1 hora).
  No pasa por Postgres ni por `subir_bigquery`, así que no tienes que correr nada.
- **Nombres:** el CSV solo guarda el ID del anuncio (este repo es público). Los nombres van solo en
  Secrets, sección `[airbnb_anuncios]` (ver `.streamlit/secrets.toml.example`). Sin eso se ve "Anuncio …1234".
- **Agregar o quitar un anuncio:** edita `anuncios.csv` en la rama `datos`, agrega su nombre en Secrets
  y actualiza la lista de links de la tarea programada.
- **El texto de las reseñas no viene aquí:** eso sigue llegando por la exportación de datos de Airbnb.

## 9. Tablas y vistas del esquema `analitica`

Las puedes consultar en pgAdmin → base `stays` → Schemas → `analitica`.

| Objeto | Tipo | Contenido |
|---|---|---|
| `review_temas` | tabla | Un tema por fila (ver sección 6). Se borra solo si se borra la review |
| `vw_review_temas_detalle` | vista | Temas + fecha, propiedad y nota de la review |
| `vw_temas_mensual` | vista | Conteo de elogios/quejas/sugerencias por propiedad, mes y tema |
| `vw_pendientes_propiedad` | vista | Quejas de los últimos 90 días por propiedad y tema, con prioridad, citas y acciones |
| `vw_fortalezas_propiedad` | vista | Elogios por propiedad y tema, con citas |
| `pronostico_ocupacion` | tabla | Pronóstico por fecha de corte, propiedad y mes |
| `vw_pronostico_actual` | vista | Solo el último pronóstico guardado, con % reservado y % pronosticado |
| `pronostico_noches` | tabla | Pronóstico noche a noche |
| `vw_noches_en_riesgo` | vista | Noches **libres** de los próximos 21 días del último pronóstico, con su probabilidad |
| `vw_finanzas_reservas` | vista | Desglose del KPI de ingresos: una fila por reserva y mes, con total, limpieza, comisión, noches del mes e ingreso en moneda original y CLP (suma lo mismo que `vw_fct_noches`). Canceladas con `considerada = false` |
| `vw_reservas_reviews` | vista | Una fila por reserva no cancelada con su review si la dejó (enlazadas por `id_reserva`), mes de salida y nota. Base del % de reservas que dejan review |
| `reportes` | tabla | Historial de reportes: texto, cifras (JSON), modelo de IA, tokens, archivo |

Ejemplos útiles en pgAdmin:

```sql
-- Qué corregir primero en cada propiedad
SELECT propiedad, tema, menciones, prioridad, acciones_sugeridas
FROM analitica.vw_pendientes_propiedad
ORDER BY prioridad DESC;

-- Noches libres esta semana, de la menos a la más probable de venderse
SELECT propiedad, fecha, dia_semana, probabilidad
FROM analitica.vw_noches_en_riesgo
WHERE dias_para_la_noche <= 6
ORDER BY probabilidad;

-- Cómo cambió el pronóstico de un mes entre dos fechas de corte
SELECT fecha_corte, SUM(noches_pronostico) / SUM(disponibles) AS ocupacion_pronostico
FROM analitica.pronostico_ocupacion
WHERE mes = '2026-11-01'
GROUP BY fecha_corte ORDER BY fecha_corte;
```

---

## 10. Seguridad y privacidad

- **Usuario con permisos mínimos**: `analitica_app` solo lee `public` y escribe en `analitica`.
  No puede modificar reservas, propiedades ni nada de andina_lab.
- **Sin datos personales**: `analitica_app` no puede leer `dim_hospedes`, `reservas`, `vw_reservas_analisis`,
  `vw_reviews_detalle`, los códigos de reserva de `avaliaciones` ni las tablas de usuarios de Django.
  Las vistas de análisis sí funcionan: corren con los permisos de su dueño.
- **Qué llega a BigQuery** (`subir_bigquery.sanear`):
  - Los códigos de reserva (`id_reserva`, etc.) van **seudonimizados** con HMAC (`SEUDONIMO_CLAVE` del `.env`):
    sirven para contar y cruzar tablas, pero no para encontrar la reserva en Stays o Airbnb.
    Si cambias la clave, vuelve a subir todo.
  - No se suben el N° de registro de la reserva, las observaciones ni la dirección/coordenadas de las propiedades.
  - Las citas de comentarios **privados** no se suben; las públicas van sin emails, teléfonos ni documentos
    (andina_lab además quita el nombre del huésped al importar).
- **A la IA nunca se envían** nombres de huéspedes, códigos de reserva ni datos de contacto.
  A `reviews_ia` le llega: nombre del anuncio, notas y comentarios. Al reporte: cifras agregadas.
  Usa `--dry-run` para verlo tú misma.
- **El `.env` no se sube a Git** (está en `.gitignore`), igual que los Excel y los reportes.
- No pegues claves (de la base o de la API) en chats ni correos. Si se filtró una:
  - Clave de la base → vuelve a ejecutar `esquema_analitica.sql` con una nueva y actualiza el `.env`.
  - API key → bórrala en platform.claude.com y crea otra.

---

## 11. Costos de la IA

Todo funciona **sin** API key, excepto `reviews_ia`. Si la quieres:

1. Crea una cuenta en https://platform.claude.com (es aparte de la suscripción de Claude.ai).
2. *Billing*: carga crédito y, si quieres, pon un **límite de gasto mensual**.
3. *API Keys*: crea una clave (empieza con `sk-ant-`; se muestra una sola vez).
4. Pégala en el `.env` como `ANTHROPIC_API_KEY=sk-ant-...`.
5. Prueba: `python -m analitica.reviews_ia --limite 5`.

Costo aproximado con Haiku:

| Tarea | Costo |
|---|---|
| Clasificar ~500 reviews | < 1 USD (una sola vez; después solo las nuevas) |
| Un reporte semanal | < 0,01 USD |

---

## 12. Solución de problemas

| Mensaje / síntoma | Causa | Solución |
|---|---|---|
| `password authentication failed for user "analitica_app"` | La clave del `.env` no coincide con la de `analitica_pass` | Corrige `ANALITICA_DB_PASSWORD` en `.env` (sin espacios al final). Si no la recuerdas, vuelve a ejecutar `esquema_analitica.sql` con una nueva |
| `Connection refused` / "No me pude conectar a la base" | Docker o el contenedor de Postgres está apagado | Inicia Docker y el contenedor (`docker start <nombre>`) |
| `permission denied for table ...` | Una tabla/vista nueva de andina_lab sin permisos | Vuelve a ejecutar `esquema_analitica.sql` |
| `Todavía no existe analitica.vw_...` en el dashboard | La vista no se ha creado en Postgres o no se ha subido a BigQuery | Ejecuta `esquema_analitica.sql` (con la misma clave del `.env`, ver 8.4) y `python -m analitica.subir_bigquery` |
| `relation "public.vw_..." does not exist` | Falta ejecutar un `.sql` de andina_lab | Ejecuta en andina_lab `vw_kpis.sql`, `vw_reviews.sql`, `vw_scorecard.sql`, `controles_calidad.sql` (en ese orden) |
| `ModuleNotFoundError: No module named 'analitica'` | No estás en la carpeta del proyecto o falta activar el entorno | `cd ~/andina_analytics && source .venv/bin/activate` |
| `streamlit: command not found` | Entorno no activado | `source .venv/bin/activate` |
| El dashboard no muestra lo recién importado | Pronóstico no recalculado o caché | `python -m analitica.pronostico --guardar`, `subir_bigquery` y luego **🔄 Actualizar datos** |
| Las noches reservadas no coinciden con Stays | Reservas no importadas, rango de exportación corto o estado no considerado | Revisa en pgAdmin la tabla `reservas` de esa propiedad y `vw_fct_noches` (consultas abajo) |
| `Falta ANTHROPIC_API_KEY` | No hay clave de IA | Normal si no la tienes; usa `--sin-ia` en el reporte |
| El reporte sale solo en HTML | Faltan librerías de weasyprint | Ver sección 3.1 |
| Una propiedad que ya no operas baja la ocupación | Sigue contando como disponible | Ponle `fecha_baja` en `propiedad_fechas` (andina_lab) |

Verificar las reservas de una propiedad en pgAdmin (como `stays`):

```sql
SELECT r.id_reserva, r.numero_registro, r.data_criacao, r.data_chegada, r.data_checkout,
       r.numero_noites, r.status_reserva, r.data_cancelamento
FROM reservas r
JOIN dim_propiedades p ON p.id_interno = r.id_propriedade
WHERE p.nome_anuncio = 'ENCINA 1101'
  AND r.data_checkout > '2026-10-01' AND r.data_chegada < '2026-11-01'
ORDER BY r.data_chegada;

SELECT n.fecha, n.vendida, n.fecha_reserva
FROM vw_fct_noches n
JOIN dim_propiedades p ON p.id_interno = n.id_propriedade
WHERE p.nome_anuncio = 'ENCINA 1101'
  AND n.fecha BETWEEN '2026-10-01' AND '2026-10-31'
ORDER BY n.fecha;
```

---

## 13. Limitaciones conocidas e ideas para después

**Limitaciones actuales**

- El pronóstico **no considera temporada**: diciembre-febrero (y feriados) pueden salir bajos.
- No conoce **bloqueos** del calendario (el Excel de reservas de Stays no los trae): los ve como noches libres.
- No anticipa **cancelaciones** futuras.
- Historia corta: aprende desde el 16-05-2026.
- La conversión de Airbnb depende de tu captura manual mensual.
- Si borras y vuelves a crear `vw_reservas_analisis` en andina_lab, vuelve a ejecutar
  `esquema_analitica.sql` para que `analitica_app` siga sin acceso a ella.

**Ideas para siguientes versiones**

- Estacionalidad en el pronóstico cuando haya 12 meses de historia confiable.
- Cargar bloqueos desde Stays o PriceLabs.
- Sugerencias de precio para noches en riesgo (cruzando con PriceLabs).
- Script `actualizar.sh` que corra toda la rutina con un comando.
- Programar el reporte para que se genere solo cada lunes.

---

## 14. Referencia rápida de comandos

```bash
# Siempre primero
cd ~/andina_analytics && source .venv/bin/activate

# Rutina
python -m analitica.pronostico --guardar
python -m analitica.reviews_ia
python -m analitica.reporte
python -m analitica.subir_bigquery
streamlit run app/Inicio.py

# Diagnóstico
python -m analitica.pronostico --backtest
python -m analitica.reviews_ia --dry-run --limite 3
pytest -q

# Volver a aplicar permisos / cambiar clave
psql -h localhost -U stays -d stays -v analitica_pass='CLAVE' -f sql/esquema_analitica.sql
```