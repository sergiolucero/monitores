# OpenWAQ Chile — Monitores en vivo de Agua, Aire, Residuos e Incendios

Monorepositorio con tableros sin backend publicados en GitHub Pages sobre datos
abiertos oficiales de Chile, más el cuaderno DuckDB original que genera la línea
base de agua.

| Ruta | Qué es |
|---|---|
| **`index.html`** | Página de inicio con secciones de agua/territorio, aire/residuos/futuro e incendios, y mini-KPI en vivo de los monitores |
| **`water_monitor/`** | Monitor de agua GEMStat / DGA: Santiago por defecto + 5 regiones, Leaflet + Chart.js, datos en dos niveles (en vivo / validado) |
| **`air_monitor/`** | Monitor de aire SINCA (MMA): 121 estaciones, 15 regiones, PM2.5/PM10/NO₂/SO₂/CO/O₃ horarios con ICAP + marcas OMS 24 h y contraste opcional con OpenAQ |
| **`residuos_monitor/`** | Monitor de residuos RETC/SINADER/SIDREP: municipales, industriales no peligrosos, peligrosos y lodos PTAS con series anuales, gráficos, mapa nacional, gestores y Ley REP |
| **`incendios/`** | Monitor de incendios forestales: temporada CONAF GEPRIF, Botón Rojo, pronóstico de riesgo y focos de calor NASA FIRMS VIIRS (24 h / 7 días), con mapa nacional, buscador de ciudades, gráficos y tablas |
| **`mapocho/`** | Monitor Mapocho: mediciones de calidad de agua del río Mapocho y sus afluentes (laboratorio SMA 2026, red DGA 2020–2025 y sensores diarios DGA), mapa de estaciones, series por parámetro, superaciones NCh 1333 / DS 53/2013 y descarga CSV |
| **`cosechas/`** | Tablero **Cosechas + Humedales** del Valle Central: catastro hortícola 2021 CIREN/ODEPA por comuna, riesgo por cultivo, cuencas, canales/bocatomas, estaciones DGA, superaciones NCh 1333 e Inventario Nacional de Humedales (MMA) con capas opcionales por cuenca y estadística de superficie |
| **`endpoints/cosechas/`** | Endpoint de gráficos y mapas de Cosechas + Humedales (Chart.js + Leaflet) respaldado por `cosechas/data/graficos.json`, `mapas.geojson` y los GeoJSON de humedales |
| **`endpoints/`** | Página con el catálogo de todos los endpoints JSON/GeoJSON publicados y las fuentes externas consultadas por los scripts |
| **`dataflow/`** | Página con el diagrama del flujo de datos: cadencias de GitHub Actions, scripts, DuckDB local, JSON/GeoJSON versionados y publicación en GitHub Pages |
| **`updates/`** | Página de estado de actualización de fuentes: última marca de tiempo de cada JSON publicado, frescura según su cadencia, historial de workflows de GitHub Actions (último éxito y último fallo) y avisos de atrasos o errores |
| **`ideas/`** | Hoja de ruta con las 5 ideas de `IDEAS.md` con prototipo y 2 ideas futuras (especies de humedales y peces/vida marina) |
| **`test/`** | Prototipos documentados de las 5 ideas de `IDEAS.md` para revisión: `/test/idea1/` a `/test/idea5/` |
| **`OpenWAQ_Plan.md`** | Plan de registro del repositorio de doble monitor, contratos de datos y flujos |
| **`GemStat_Plan.md`** | Plan detallado del monitor de agua, adaptaciones a fuentes verificadas y advertencias |
| **`PLANS/Cosecha.md`** | Plan y estado de avance del tablero de cosechas (impacto de la minería en hortalizas del Valle Central) |
| **`cities.json`** | Top 100 ciudades/comunas de Chile por población (Censo 2017) con región, comuna, población y coordenadas; usado por el buscador de todos los mapas |
| **`map-search.js`** | Helper Leaflet compartido que agrega el buscador de ciudades (datalist + reenfoque + marcador) a cada mapa |
| **`SOURCES.md`** | Catálogo de fuentes abiertas con endpoints, licencias, frescura y accesibilidad desde scripts |
| **`water_monitor/openaq_duckdb_santiago.ipynb`** | Flujos DuckDB sobre OpenAQ v3, SINCA, el registro curado Mapocho nov–dic 2026 (Zenodo, CC-BY-4.0) y el catálogo de estaciones DGA |

Estructura desplegada: `/` → inicio, `/water_monitor/` → agua, `/air_monitor/` → aire, `/residuos_monitor/` → residuos, `/mapocho/` → monitor Mapocho, `/cosechas/` → Cosechas + Humedales, `/incendios/` → monitor de incendios, `/endpoints/` → catálogo de endpoints, `/endpoints/cosechas/` → gráficos y mapas de Cosechas + Humedales, `/dataflow/` → flujo de datos, `/ideas/` → hoja de ruta de ideas, `/test/` → prototipos de ideas en revisión, `/updates/` → estado de actualización de fuentes y workflows.

## Inicio rápido (local)

```bash
pip install -r requirements.txt

# Agua: obtener capas en vivo, reconstruir JSON estático, ejecutar motor de umbrales
cd water_monitor
python scripts/fetch_dga.py
python scripts/build_static_data.py
python scripts/check_alerts.py
cd ..

# Mapocho: reconstruir datos del monitor a partir del registro curado
python mapocho/scripts/build_mapocho.py

# Aire: obtener JSON nacional SINCA y contraste opcional OpenAQ
python air_monitor/scripts/fetch_air.py
python air_monitor/scripts/fetch_openaq.py   # opcional; requiere OPENAQ_API_KEY

# Cosechas + Humedales: normativa, catastro CIREN, agua DGA/SMA, riego y humedales MMA
python cosechas/scripts/build_normativa.py
python cosechas/scripts/fetch_cultivos.py
python cosechas/scripts/fetch_agua.py
python cosechas/scripts/fetch_infraestructura.py
python cosechas/scripts/fetch_humedales.py
python cosechas/scripts/build_graficos.py

# Residuos: compilar RETC / SINADER / SIDREP / REP en JSON y CSV
python residuos_monitor/scripts/fetch_residuos.py

# Incendios: CONAF GEPRIF + Botón Rojo + riesgo + focos NASA FIRMS
python incendios/scripts/fetch_incendios.py

# Servir todo el repositorio
python -m http.server 8000
# abrir http://localhost:8000/  (inicio)
#       http://localhost:8000/water_monitor/
#       http://localhost:8000/air_monitor/
#       http://localhost:8000/residuos_monitor/
#       http://localhost:8000/mapocho/
#       http://localhost:8000/cosechas/
#       http://localhost:8000/incendios/
#       http://localhost:8000/endpoints/cosechas/
```

GitHub Actions: `update-water.yml` (trabajo en vivo cada hora a los `:15`, trabajo
de línea base mensual el día 1 a las 04:30 UTC), `update-air.yml` (cada hora a
los `:25`, incluye el contraste opcional OpenAQ), `update-incendios.yml` (cada hora
a los `:50`, CONAF GEPRIF + NASA FIRMS), `update-residuos.yml` (día 1 a
las 05:10 UTC, compila los conjuntos anuales del RETC) y `update-cosechas.yml`
(amenaza hídrica y gráficos cada hora a los `:40`; actualización completa de
normativa, CIREN, agua, infraestructura, humedales MMA y mapas el día 1 a las 07:00 UTC). Cada
flujo confirma solo los archivos `data/` de su monitor y no reescribe JSON si el
contenido no cambió (solo se actualiza la marca `generated_utc` cuando hay
diferencia real).

## Monitor de agua

* **Nivel en vivo:** alertas de la Red Hidrométrica DGA, embalses (ArcGIS MOP sin
  clave) y sensores de calidad de agua cada 30 min (pH, conductividad, turbidez).
* **Cuencas y ríos en el mapa:** polígonos de cuencas, subcuencas y subsubcuencas
  DGA/MOP («Cuencas de Chile») y ríos principales OpenStreetMap por ciudad, con
  capas activables en el mapa (`scripts/fetch_geo.py` → `data/geo/`).
* **Nivel validado:** registro de laboratorio de fiscalización SMA 2026 + red
  nacional DGA 2020–2025 del registro Mapocho de Zenodo, con límites DS 53/2013
  (MP-1, MP-2, LA-1) y NCh 1333 de riego.
* **Ciudades:** Santiago, Antofagasta, Valparaíso, La Serena/Coquimbo,
  Concepción, Puerto Montt. Fuera de Santiago los datos abiertos permiten hoy
  catálogos de estaciones + telemetría hidrométrica en vivo, no química de
  laboratorio fresca.
* **Evolución histórica 1M / 3M / 1A:** sección con series de laboratorio (SMA 2026 + DGA 2020–2025) y sensores diarios DGA 2020–2026 para cobre, manganeso, hierro, arsénico, sulfato, pH y otros parámetros (`scripts/build_water_history.py` → `data/history/water_quality_history.json`).
* **Alertas:** superaciones de límites, anomalías respecto de la línea base
  (p05–p95 y media ± 2σ por estación/cuenca), alertas hidrométricas oficiales;
  los valores censurados (`bajo_ld`) se tratan como límites de reporte
  (vigilancia, no alerta).
* **GEMStat:** el portal requiere inicio de sesión. Deja una exportación CSV
  manual en `water_monitor/data/raw/gemstat_chl.csv` y ejecuta
  `water_monitor/scripts/process_gemstat.py` para incorporarla a la línea base.

## Monitor Mapocho

* **Qué es:** tablero dedicado a las mediciones del río Mapocho y sus afluentes
  (Estero San Francisco y quebradas, afluentes cordilleranos, Estero Lampa,
  Canal Colina y Río Colina), publicado en `/mapocho/`.
* **Datos:** `mapocho/scripts/build_mapocho.py` lee
  `water_monitor/data/history/water_quality_history.json`,
  `water_monitor/data/standards.json` y
  `water_monitor/data/geo/santiago_rivers.geojson`, y genera
  `mapocho/data/mapocho.json` + `mapocho/data/rivers_mapocho.geojson`.
  El registro curado Mapocho (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0) aporta
  30 estaciones, 91 parámetros y ~41.500 mediciones (laboratorio SMA 2026, red
  DGA 2020–2025 y sensores diarios DGA 2020–2026).
* **Visualización:** mapa Leaflet de la red hidrográfica y estaciones, gráfico
  Chart.js por parámetro/estación/fuente con líneas de límite, tablas de últimas
  mediciones, superaciones y estaciones, y descarga CSV de la serie filtrada.
* **Superaciones:** cada punto no censurado se compara con el límite más exigente
  aplicable a la estación (NCh 1333 de riego para todas y DS 53/2013 según área
  MP-1, MP-2 o LA-1); los valores censurados (`bajo_ld=1`) son límites de reporte
  y no se cuentan como superaciones.
* **Actualización:** el flujo horario y el mensual de `update-water.yml`
  reconstruyen `mapocho/data/` solo si cambia el contenido.

## Monitor de aire

* JSON SINCA sin clave: `https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/`
* El navegador consulta SINCA directamente (CORS habilitado, por lo que el mapa
  está en vivo en cada visita); `data/air.json` es el respaldo confirmado. Los
  runners de GitHub reciben HTTP 403 de SINCA (geobloqueo), así que
  `update-air.yml` trata ese fallo como advertencia y solo confirma cuando la
  descarga funciona.
* **Alertas activas vs recientes:** una marca es *activa* cuando los datos son
  vigentes (≤ 24 h) y su lectura tiene ≤ 24 h; si no, se muestra como *reciente*
  (gris atenuado) cuando tiene hasta **15 días**. En la portada (columna Aire de
  «Mayores alertas activas o recientes») y en la pestaña **Superaciones** del
  monitor se listan primero las activas (rojo/ámbar) y luego las recientes
  (gris); las de más de 15 días se excluyen.
* **Contraste opcional OpenAQ:** `air_monitor/scripts/fetch_openaq.py` consulta la
  API v3 de OpenAQ (requiere la clave gratuita `OPENAQ_API_KEY` en los secretos
  del repositorio; ver `.env.example`) alrededor de las seis ciudades de estudio,
  y publica `air_monitor/data/openaq.json`. El tablero muestra esas estaciones
  como puntos morados discontinuos en el mapa y en la pestaña **OpenAQ**, junto a
  la estación SINCA más cercana para comparar. Sin clave, la pestaña explica cómo
  activarlo y el resto del monitor funciona igual. OpenAQ es **solo aire** (no
  tiene parámetros de agua).
* Bandas ICAP oficiales de SINCA + comparación con la guía OMS 2021 de 24 h
  (PM2.5 15, PM10 45 µg/m³; NO₂ 25, SO₂ 40, O₃ 100 µg/m³; CO 4 mg/m³, mostrados
  en las unidades nativas de SINCA).
* Filtra por todo Chile, las seis ciudades de estudio o cualquiera de las 15
  regiones; el detalle de estación muestra series horarias con líneas de guía.

## Monitor de residuos

* **Fuente:** portal CKAN del RETC (MMA), sin clave y con licencia de datos abiertos
  (ODbL según metadatos): `https://datosretc.mma.gob.cl/`.
* **Flujos compilados (`residuos_monitor/data/residuos.json`):**
  * **Municipales no peligrosos** (SINADER, 2014–2025): toneladas por región,
    comuna, material LER, tratamiento declarado y destino; serie mensual 2025.
  * **Industriales no peligrosos** (SINADER, 2019–2025): por región, rubro,
    material LER y tratamiento nivel 2.
  * **Residuos peligrosos** (SIDREP/MINSAL, 2019–2025): por región, peligrosidad,
    tipo de residuo y rubro; los kilos de 2025 se convierten a toneladas.
  * **Lodos de PTAS** (2014–2025): por región, tipo de lodo y tratamiento.
  * **Infraestructura:** gestores destinatarios (2025), destinatarios finales
    (2024) e instalaciones de recepción y almacenamiento IRAR (2024), con
    coordenadas para el mapa Leaflet.
  * **Ley REP:** productores registrados por producto prioritario (2024). El
    archivo de cantidades comercializadas 2022 se conserva como referencia en el
    JSON, pero no se grafica porque el origen mezcla escalas/unidades.
* **Página (`/residuos_monitor/`):** KPIs, mapa nacional con capas activables,
  evolución anual, gráficos por región/material/tratamiento/peligrosidad y
  descargas CSV.
* **Endpoints:** `residuos_monitor/data/residuos.json`,
  `residuos_series.csv`, `residuos_municipal_regiones.csv`,
  `residuos_municipal_comunas_2025.csv`, `residuos_peligrosos_regiones.csv`.
* **Lectura:** sin filtrar duplicados ni valores atípicos del origen; se informa
  el conteo de registros marcados como `es_outlier` en la serie municipal. La
  categoría «Recepción y almacenamiento» son transferencias intermedias y no
  deben sumarse como destino final.

## Monitor de incendios

* **Fuentes oficiales/abiertas:** CONAF GEPRIF (ArcGIS público) –
  `incendios_base` con los incendios de la temporada en curso (estado, hectáreas,
  región, comuna, coordenadas, ámbito CONAF/empresa), `Boton_Rojo` con el
  pronóstico de los próximos días, `riesgo_dissolve_point` con el pronóstico de
  riesgo y `Regiones` para atribuir los focos; NASA FIRMS VIIRS NOAA-20
  (archivos CSV abiertos de Sudamérica 24 h y 7 días, sin API key).
* **Datos (`incendios/data/incendios.json`):** resumen y detalle de incendios
  CONAF, Botón Rojo por fecha/región/comuna, pronóstico de riesgo por nivel y
  región, y focos de calor FIRMS filtrados a las 16 regiones de Chile (marca de
  últimas 24 h).
* **Página (`/incendios/`):** KPIs, mapa nacional con capas activables (CONAF
  activos/controlados, extinguidos, FIRMS 7 días y 24 h), buscador de ciudades,
  gráficos por mes/región/comuna/estado, FIRMS por día/región, Botón Rojo por
  fecha, riesgo por región y tablas de mayores incendios y comunas.
* **Buscador de ciudades:** `cities.json` reúne las 100 ciudades/comunas más
  pobladas (Censo 2017, coordenadas GeoNames y centroides comunales IDE/CONAF) y
  `map-search.js` agrega el control Leaflet a cada mapa (agua, aire, Mapocho,
  residuos, cosechas y incendios), reenfocando el mapa y mostrando la población.
* **Límites:** los focos FIRMS son detecciones térmicas satelitales, no
  necesariamente incendios confirmados por CONAF; las fechas CONAF se muestran
  en UTC y el pronóstico Botón Rojo/riesgo cambia según la fecha de ejecución.

## Prototipos de ideas (`/test/`)

Las cinco ideas de `IDEAS.md` tienen un endpoint de prueba documentado para
revisión y aprobación:

| Idea | Endpoint | Resumen |
|---|---|---|
| 1 · Alertas proactivas | `/test/idea1/` | Digest de alertas de agua y aire + script `notify_alerts.py` para Telegram/webhook |
| 2 · Pronóstico de crecidas y dilución | `/test/idea2/` | Open-Meteo lluvia 108 días + GloFAS 184 días escalado a DGA y simulador de derrame |
| 3 · Comparativa de aire por comuna | `/test/idea3/` | Ranking por comuna/región y descarga CSV/GeoJSON |
| 4 · Reproducción episodio Los Bronces | `/test/idea4/` | Serie SMA 2026 completa (contexto pre-evento + 25 nov–20 dic) con mapa, gráfico e hitos |
| 5 · Embalses, sequía y reservas | `/test/idea5/` | Instantánea DGA, decretos de escasez e inventario; brecha histórica documentada |

Ver detalle en `test/README.md` y en la sección “Documentación del prototipo” de
cada página. Para revisar localmente: `python -m http.server 8000` y abrir
`http://localhost:8000/test/`.

## Despliegue en una VM Linux de Azure

`tools/deploy_azure.sh` publica el sitio estático (HTML, JS, JSON y GeoJSON; sin
`.git`, scripts, notebooks, DuckDB ni cachés) en una VM Ubuntu/Debian con nginx,
usando SSH por clave. Sube cada despliegue a `releases/<timestamp>`, activa el
symlink `current` y conserva las últimas 5 releases para rollback.

```bash
# 1) Abrir HTTP/HTTPS en el Network Security Group de la VM
az vm open-port -g <RESOURCE_GROUP> -n <VM_NAME> --port 80  --priority 1001
az vm open-port -g <RESOURCE_GROUP> -n <VM_NAME> --port 443 --priority 1002

# 2) Desplegar (requiere acceso SSH por clave; azureuser con sudo sin contraseña)
AZURE_HOST=20.1.2.3 AZURE_KEY=~/.ssh/azure ./tools/deploy_azure.sh

# Con dominio y certificado Let's Encrypt (DNS apuntando a la VM)
./tools/deploy_azure.sh --host 20.1.2.3 --key ~/.ssh/azure \
  --domain agua.midominio.cl --email tu@midominio.cl

# Ver qué se subiría sin conectarse
./tools/deploy_azure.sh --host 20.1.2.3 --dry-run

# Otras opciones: --user, --port, --site-root, --keep N, --no-install,
# --skip-nginx, --skip-verify (ver --help)
```

El script instala `nginx` (y `certbot` si se pide TLS) si faltan, escribe la
configuración `/etc/nginx/sites-available/openwaq` con compresión gzip, cabeceras
`Cache-Control: no-cache` para HTML/JS/JSON/GeoJSON y un endpoint `/healthz`, y
verifica el sitio localmente y por la URL pública.

## Cuaderno (línea base de datos)

```bash
jupyter lab water_monitor/openaq_duckdb_santiago.ipynb   # luego: Run All
```

Sin `OPENAQ_API_KEY` las celdas de OpenAQ se omiten limpiamente; SINCA entrega
los números de aire en vivo. Para acceder sin clave al archivo histórico de
OpenAQ, coloca IDs de ubicación separados por coma en `OPENAQ_LOCATION_IDS`
(ver `.env.example`).

El cuaderno escribe dentro de `water_monitor/data/`:

* `santiago.duckdb` — `openaq_locations`, `openaq_all`, `sinca_air`,
  `sinca_24h`, `wq_sma_2026`, `wq_dga_2020_2025`, `wq_sensores_30min`,
  `wq_sensores_diario`, `wq_caudal_lluvia`, `wq_limites`, `wq_superaciones`,
  `wq_estaciones`, `wq_event_summary`, `dga_estaciones_rm`.
* `out/santiago_snapshot_<ts>.{csv,json}` y CSV/figuras por capa.

`tools/build_notebook.py` regenera el cuaderno desde sus celdas fuente y
`tools/test_openaq_path.py` prueba la ruta de OpenAQ con respuestas simuladas.

## Lo que mostró la instantánea del 2026-12-25

* **Agua:** ventana del evento 25 nov – 20 dic 2026, 9.364 resultados de
  laboratorio, 1.662 superaciones registradas; 28,8 % de las muestras de 30 min
  en Los Almendros bajo pH 6,5 (mínimo 4,23); pico de cobre 642 mg/L =
  **3.210× el límite de riego NCh 1333** (0,2 mg/L); 224 de 234 resultados de
  cobre sobre el límite.
* **Aire:** 10 estaciones de la RM reportando a SINCA, promedio PM2.5 (últimas
  24 h) 8,5 µg/m³, 0 estaciones sobre la guía OMS 2021 de 24 h (15 µg/m³).
* **Brecha:** la serie curada de caudal termina en agosto 2026, por lo que no hay
  registro de flujo para normalizar cargas; ninguna fuente abierta legible por
  máquina de química de agua es más reciente que el registro de fiscalización
  del 20 dic 2026.

## Dos cosas que recordar sobre los datos de agua

1. `bajo_ld = 1` → `valor` es el **límite de reporte** del laboratorio, no una
   concentración medida. Las medianas que caen en un límite son cotas superiores
   de censura; las razones calculadas con ellas son cotas inferiores.
2. `codigo` y `cod_parametro` tienen ceros a la izquierda — cárgalos como texto
   (el cuaderno lo hace).
