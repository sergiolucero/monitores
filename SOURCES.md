# Fuentes abiertas de calidad de agua para contrastar Santiago de Chile (revisadas el 2026-12-25)

Versión corta: **OpenAQ es solo aire** (no tiene parámetros de agua). Para la
cuenca Mapocho / Maipo, el único lugar con química de agua reciente y densa es el
registro curado de fiscalización en Zenodo (ítem 1). Todo lo demás es metadatos
de estaciones, reportes anuales/normativos o datos de red nacional con meses de
rezago.

Leyenda de **Estado**: `verificado` = se descargó con éxito desde esta máquina el
2026-12-25; `bloqueado` = el servidor rechazó o agotó el tiempo a un cliente
script (a menudo funciona en navegador); `login` = requiere registro gratuito.

---

## 1. Qué está pasando en Santiago *ahora mismo* (nov–dic 2026)

| # | Fuente | Qué entrega | Acceso | Frescura | Estado |
|---|---|---|---|---|---|
| 1 | **Registro curado del río Mapocho 2026** — Zenodo `10.5281/zenodo.25573961`, CC-BY-4.0 | 30.459 determinaciones de laboratorio, 17 puntos, 9 ene–20 dic 2026 (muestreo de fiscalización SMA por la descarga ácida/con metales de Los Bronces al Estero San Francisco → Mapocho alto); registro de red nacional DGA 2020–2025 (4.963 det.); sensores de pH/conductividad/turbidez cada 30 min 2024–2026 (2 estaciones); caudal diario + lluvia; límites DS 53/2013 y NCh 1333; superaciones precalculadas; bitácora de curación | Descarga directa sin clave: `https://zenodo.org/api/records/25573961/files/mapocho_datos_y_codigo.zip/content` (10,2 MB; el README documenta 6 advertencias, incl. `bajo_ld` = el valor es el límite de reporte, no una medición) | hasta 20 dic 2026 | **verificado** (200, 10,2 MB) |
| 2 | **SMA – Sistema de Seguimiento Ambiental (SSA)** | Fuente primaria detrás del ítem 1: reportes de cumplimiento de RCA (resultados de laboratorio de automonitoreo) de instalaciones reguladas, incluida agua | App web `https://ssa.sma.gob.cl` (200, SPA). La API `https://api-ssa.sma.gob.cl/api/v1/` está tras ClaveÚnica/Keycloak → sin API anónima; raspar vía interfaz o búsqueda documental SNIFA, o solicitar datos | según lo reporta el operador | app web verificada / API **login** |
| 3 | **DGA – Estaciones de Calidad de Aguas** (ArcGIS FeatureServer, dueño `DGA_SITMinisterial`) | Catálogo nacional de estaciones de calidad de agua: `COD_BNA`, nombre, comuna, cuenca/subcuenca, lat/lon, tipo de estación, lista de parámetros. 143 estaciones en la Región Metropolitana | REST sin clave: `https://services3.arcgis.com/aSoEm9TBK2shtWjP/arcgis/rest/services/Estaciones_de_Calidad_de_Aguas/FeatureServer/0/query?where=COD_REG='13'&outFields=*&f=json` | catálogo, refrescado periódicamente | **verificado** (143 estaciones RM) |
| 4 | **DGA – BNA (Banco Nacional de Aguas) consultas** | Mediciones históricas/actuales de estaciones DGA (el "registro de red nacional"), la serie oficial larga detrás de la parte 2020–2025 del ítem 1 | App de formularios `https://snia.mop.gob.cl/BNAConsultas/reportes` (enlazada desde `https://dga.mop.gob.cl/estadisticas-estaciones-dga/`). JSF/RichFaces + ViewState → GET script devuelve **403**, usar navegador o exportar manualmente | según estación | raíz 200, subrutas **bloqueadas** a scripts |
| 5 | **DGA – Red hidrométrica / ALERTAS (MOP IDE)** | Capas de estaciones + alertas hidrometeorológicas vía servidor ArcGIS del MOP (caudal/nivel, no concentraciones) | `https://rest-sit.mop.gob.cl/arcgis/rest/services/DGA?f=json` (carpetas: `Red_Hidrometrica`, `ALERTAS`, `ESTACION_EMBALSE`, …) | alertas casi en tiempo real | **verificado** |
| 6 | **DGA – SAT informes hidrométricos** | Informes hidrológicos diarios/periódicos de la cuenca | `https://snia.mop.gob.cl/sat/site/informes/mapas/mapas.xhtml` | diario | **bloqueado** a scripts |
| 7 | **SISS – SIPAC (calidad de agua potable)** | Cumplimiento de calidad de agua potable por comuna/empresa (Santiago: Aguas Andinas) — el lado "qué salió de la llave" | `https://sipac.siss.gob.cl` (no resolvió desde aquí). También `https://www.siss.gob.cl` | reportes anuales/semestrales | **bloqueado** |
| 8 | **Aguas Andinas** (empresa de agua de Santiago) | Reportes de calidad de agua potable por comuna (PDF) | `https://www.aguasandinas.cl` — 403 a clientes script | periódico | **bloqueado** (navegador) |
| 9 | **RETC – Registro de Emisiones y Transferencias de Contaminantes (MMA)** | Descargas/transferencias anuales de contaminantes al agua reportadas por instalaciones (metales, etc.) — útil para atribuir cargas aguas arriba | `https://retc.mma.gob.cl` | anual | **verificado** (portal 200) |
| 10 | **datos.gob.cl (CKAN, portal nacional de datos abiertos)** | Conjuntos abiertos chilenos incl. tablas de agua DGA/SISS/SMA; API CKAN si es accesible | `https://datos.gob.cl/api/3/action/package_search?q=calidad+agua` | variable | **bloqueado** desde esta red (000) |
| 11 | **SINIA (MMA)** | Sistema de información ambiental, resúmenes de calidad de agua | `https://snia.mma.gob.cl` | variable | **bloqueado** desde esta red |
| 12 | **SINCA (MMA) – aire, no agua** | Calidad del aire oficial en tiempo real, 10 estaciones RM, PM2.5/PM10/NO2/SO2/CO/O3 horarios — sin clave y genuinamente "ahora mismo" | `https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/` (JSON 1,4 MB, 121 estaciones, 10 en RM) | horario, ~1 día de rezago en algunas estaciones | **verificado** |

## 2. Archivos regionales / globales de calidad de agua abierta

| # | Fuente | Qué entrega | Acceso | Estado |
|---|---|---|---|---|
| 13 | **GRQA v1.4 – Global River Water Quality Archive** (`10.5281/zenodo.15335450`, CC-BY-4.0, 2025-05-04) | Química fluvial global armonizada construida con WQP, GEMStat, EEA, … incl. estaciones chilenas | API Zenodo sin clave: `https://zenodo.org/api/records/15335450` — `GRQA_data_v1.4.zip` 1,2 GB, `GRQA_meta_v1.4.zip` 45 MB, `GRQA_data_catalog_v1.4.pdf` | **verificado** (API 200) |
| 14 | **GEMStat (UNEP GEMS/Water)** | Química global de estaciones incl. estaciones DGA chilenas | `https://gemstat.org/data/` — Portal de Datos + solicitud de datos personalizada; requiere registro | **verificado** (sitio 200), datos **login** |
| 15 | **Water Quality Portal (USGS + EPA)** | Referencia de EE.UU.: resultados, estaciones, actividades; totalmente scriptable sin clave | `https://www.waterqualitydata.us/data/Result/search?siteid=...&mimeType=csv&zip=no` (filtro CL devuelve solo cabecera — conjunto solo EE.UU.) | **verificado** |
| 16 | **USGS NWIS / Water Services** | Medidores de EE.UU. + datos históricos de agua; `waterdata.usgs.gov` bloquea clientes script | `https://waterservices.usgs.gov/nwis/site/?format=rdb&sites=01646500` | **verificado** |
| 17 | **EEA Waterbase / Water Data (UE)** | Química y calidad de ríos/aguas subterráneas de la UE | `https://water.europa.eu/freshwater/data-and-maps`, `https://discodata.eea.europa.eu` | 503 durante la revisión |
| 18 | **WHO/UNICEF JMP + ODS 6.3.2** | Indicadores país de agua potable/saneamiento y calidad de agua ambiental (referencias Chile) | `https://washdata.org`, API de base de datos ODS ONU | no sondeado |
| 19 | **Auditoría de cobertura abierta**: "Global blind spots in open-archive river water-quality monitoring" (`10.5281/zenodo.18464091`, CC-BY-4.0) | Cuantifica dónde no hay monitoreo fluvial en archivos abiertos — buen marco de por qué existe el ítem 1 | API Zenodo | **verificado** |

## 3. Aire: OpenAQ (contraste opcional del monitor de aire)

OpenAQ v3 es **solo aire** (pm1, pm25, pm10, bc, no, no2, nox, o3, so2, co) —
no dice nada sobre química de ríos. En este repositorio se usa como **fuente de
contraste independiente** frente a la red oficial SINCA del monitor de aire:

* `air_monitor/scripts/fetch_openaq.py` consulta la API v3 alrededor de las seis
  ciudades de estudio y escribe `air_monitor/data/openaq.json` (estado
  `not_configured` si falta `OPENAQ_API_KEY`).
* El tablero muestra las estaciones OpenAQ como puntos morados discontinuos en
  el mapa y en la pestaña **OpenAQ**, comparando con la estación SINCA más
  cercana.
* El cuaderno `water_monitor/openaq_duckdb_santiago.ipynb` también soporta
  OpenAQ v3 (con clave) y el archivo histórico S3 (sin clave, con
  `OPENAQ_LOCATION_IDS`).

| Vía de acceso | Notas | Estado |
|---|---|---|
| **API v3** `https://api.openaq.org/v3/` | Requiere clave **gratuita** (`X-API-Key`), registro instantáneo en `https://explore.openaq.org/register`. Endpoints usados: `/locations?coordinates=lat,lon&radius=25000`, `/locations/{id}/latest`, `/sensors/{id}/measurements?datetime_from=&datetime_to=`. Límites ≈ 60 req/min, 2000 req/h | **401 sin clave**, verificado |
| **Archivo abierto S3** `https://openaq-data-archive.s3.amazonaws.com/records/csv.gz/locationid=<ID>/year=<Y>/month=<M>/location-<ID>-<YMMDD>.csv.gz` | Sin clave, histórico, un CSV gzipeado por ubicación-día. Columnas: `location_id, sensors_id, location, datetime, lat, lon, parameter, units, value`. Requiere IDs de ubicación conocidos (de la API o de una URL `explore.openaq.org/locations/<id>`) | **verificado** (200) |
| API v1 / v2 | Retiradas (`410 Gone`) | verificado |


## 4. Humedales (Cosechas + Humedales)

| Fuente | Qué entrega | Acceso | Estado |
|---|---|---|---|
| **MMA – SIMBIO_HUMEDALES (capa 0)** | Inventario Nacional de Humedales: polígonos con código, nombre, tipo (ORDEN_1), `HECTAREAS`, hectáreas en límite urbano y URL ficha SIMBIO | `https://arcgis.mma.gob.cl/server/rest/services/SIMBIO/SIMBIO_HUMEDALES/MapServer/0/query` (ArcGIS REST, paginado 2000, GeoJSON WGS84) | **verificado** |
| **MMA – SIMBIO_HUMEDALES (capa 1)** | Humedales Urbanos Declarados: nombre, comuna, región, `HECTAREAS`, resolución exenta y enlace BCN | `https://arcgis.mma.gob.cl/server/rest/services/SIMBIO/SIMBIO_HUMEDALES/MapServer/1/query` | **verificado** |
| Visor MMA | Geoportal de Humedales (web app) | `https://arcgis.mma.gob.cl/portal/apps/webappviewer/index.html?id=6a79f6b535154991895f2bb2204b83bb` | **verificado** |

En el tablero se filtran los polígonos por centroide en las cuencas 054/057/060 y se
publican estadísticas de **superficie** (`HECTAREAS`); la capa no trae un campo de longitud.
Los GeoJSON por cuenca se simplifican (~100 m) y se cargan de forma opcional en el mapa.


## 5. Incendios forestales y buscador de ciudades

| Fuente | Qué entrega | Acceso | Estado |
|---|---|---|---|
| **CONAF GEPRIF – incendios_base** | Incendios de la temporada en curso: nombre, estado (En combate/Controlado/Extinguido), región, comuna, lat/lon, hectáreas, fechas, ámbito CONAF/empresa y SNASPE | `https://services5.arcgis.com/A1ELWse9bRAi2JiV/arcgis/rest/services/incendios_base/FeatureServer/0/query` | **verificado** |
| **CONAF GEPRIF – Boton_Rojo** | Pronóstico Botón Rojo por fecha, región, provincia y comuna (polígonos; se resume sin geometrías) | `https://services5.arcgis.com/A1ELWse9bRAi2JiV/arcgis/rest/services/Boton_Rojo/FeatureServer/0/query` | **verificado** |
| **CONAF GEPRIF – riesgo_dissolve_point** | Pronóstico de riesgo (Nulo, Bajo, Medio, Alto, Muy alto) con superficie `sup_ha` por región/comuna | `https://services5.arcgis.com/A1ELWse9bRAi2JiV/arcgis/rest/services/riesgo_dissolve_point/FeatureServer/0/query` | **verificado** |
| **CONAF GEPRIF – Regiones** | 16 polígonos regionales (WGS84) usados para atribuir los focos FIRMS a región | `https://services5.arcgis.com/A1ELWse9bRAi2JiV/arcgis/rest/services/Regiones/FeatureServer/0/query` | **verificado** |
| **NASA FIRMS – VIIRS NOAA-20 NRT South America** | Focos de calor activos (lat, lon, fecha/hora UTC, confianza, FRP, día/noche) en CSV abiertos de 24 h y 7 días; se filtran a Chile | `https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_South_America_7d.csv` (y `_24h.csv`) | **verificado** |
| **CONAF – situación actual** | Página oficial con reporte de incendios, pronóstico, Botón Rojo y acceso a los tableros CONAF | `https://www.conaf.cl/incendios/situacion-actual-y-pronostico-de-incendios/` | **verificado** |
| **INE Censo 2017 / GeoNames / IDE-CONAF** | Top 100 ciudades/comunas de Chile por población y coordenadas para el buscador de mapas (`cities.json`) | Anexo:Ciudades de Chile (Wikipedia), `download.geonames.org/export/dump/CL.zip`, centroides del servicio CONAF `Comunas` | **verificado** |

---

## Notas prácticas

* **Realidad de acceso desde un cliente script** (esta máquina, 2026-12-25):
  accesibles y útiles — Zenodo, ArcGIS (MOP + DGA `Estaciones_de_Calidad_de_Aguas`),
  JSON SINCA, OpenAQ (con clave), OpenAQ S3, WQP, USGS Water Services, sitio de
  GEMStat, portal RETC, app web SSA. Bloqueados — `datos.gob.cl`,
  `snia.mma.gob.cl`, subrutas `bna`/`sat` en `snia.mop.gob.cl` (403),
  `sipac.siss.gob.cl`, `aguasandinas.cl` (403), datos disco de EEA (503).
* **Licencias:** los ítems de Zenodo son CC-BY-4.0 (atribuir autores:
  Galbán-Malagón, Pozo, Pérez-Matus, Chiang, Bahamonde, Rodríguez-Jorquera
  2026). OpenAQ es CC-BY 4.0 por fuente. Las capas DGA/ArcGIS son datos abiertos
  del sector público (citar Dirección General de Aguas, MOP).
* **Dos trampas en los datos de agua:** `bajo_ld = 1` significa que `valor` es
  el límite de reporte del laboratorio, no una concentración medida (las medianas
  en el límite son cotas superiores de censura); y `codigo` / `cod_parametro`
  tienen ceros a la izquierda — cárgalos como texto.
