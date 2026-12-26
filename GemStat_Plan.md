# GEMStat Chile — Monitor de Agua en Vivo (Plan de implementación en GitHub Pages)

Tablero de monitoreo de agua en vivo, autoactualizado y sin backend para Chile,
alojado en **GitHub Pages**, con **Santiago (cuenca Maipo–Mapocho)** por defecto
y cambio dinámico a otras ciudades chilenas.

> **Estado: implementado (Fase 1) y ajustado a la realidad de las fuentes
> verificadas en `SOURCES.md`.** Ver §8 para lo que cambió respecto del borrador
> original.

---

## 1. Arquitectura general (sin servidor, vía GitHub Actions)

GitHub Pages solo sirve archivos estáticos, así que una base de datos/backend
tradicional se reemplaza por un **flujo automático de GitHub Actions** más una
interfaz puramente estática.

### Modelo de datos en dos niveles (implementado)

1. **Nivel en tiempo real (datos operativos en vivo)**
   * **DGA Red Hidrométrica / ALERTAS** (ArcGIS MOP, sin clave) — último caudal /
     nivel y marca oficial de alerta por estación, a nivel nacional.
   * **DGA ESTACION_EMBALSE** (ArcGIS MOP, sin clave) — último nivel, volumen y
     porcentaje de llenado de embalses.
   * **Sensores DGA de calidad de agua cada 30 minutos** en *Río Mapocho en Los
     Almendros* y *Río San Francisco antes Estero Yerba Loca* (pH, conductividad,
     turbidez), incluidos en el registro curado Mapocho — la química abierta más
     reciente disponible.
2. **Nivel línea base / cumplimiento (datos validados)**
   * **Registro de laboratorio de fiscalización SMA 2026** (30.459 determinaciones,
     17 puntos, ene–dic 2026) y **red nacional DGA 2020–2025**, curados en el
     registro Zenodo `10.5281/zenodo.25573961` (CC-BY-4.0).
   * **Catálogo ArcGIS DGA Estaciones de Calidad de Aguas** — metadatos de
     estaciones para las seis regiones objetivo (143 RM + 524 otras regiones).
   * **GEMStat** (`gemstat.org`, país `CHL`): el Portal de Datos requiere inicio
     de sesión (sin API anónima). El flujo incluye
     `water_monitor/scripts/process_gemstat.py`, que ingiere una exportación CSV
     manual (`water_monitor/data/raw/gemstat_chl.csv`) cuando existe; hasta
     entonces la línea base validada es el registro DGA/SMA.

### Ciclo automático de autoalimentación

1. **Flujo horario** (`update-water.yml`): obtiene catálogo DGA + alertas
   hidrométricas + embalses, reconstruye `water_monitor/data/latest/<city>.json`
   (conservando las capas validadas de laboratorio/sensor confirmadas), ejecuta
   el motor de umbrales, confirma los JSON actualizados y GitHub Pages los sirve
   al tablero.
2. **Flujo mensual** (`update-water.yml`, trabajo mensual de línea base): reejecuta
   el cuaderno (refresca el registro Zenodo Mapocho y DuckDB), procesa
   opcionalmente un CSV de GEMStat, reconstruye los percentiles de línea base y
   recalcula todos los estados de estación.

---

## 2. Estructura del repositorio (real)

```text
monitors/                          # repositorio de doble monitor (ver OpenWAQ_Plan.md)
├── .github/
│   └── workflows/
│       ├── update-water.yml       # Trabajos horario en vivo + mensual de línea base
│       └── update-air.yml         # Monitor de aire SINCA horario + contraste OpenAQ
├── index.html                     # Inicio -> water_monitor/ + air_monitor/
├── water_monitor/
│   ├── index.html                 # Interfaz de agua (Leaflet + Chart.js; CSS inline)
│   ├── app.js                     # Lógica de interfaz
│   ├── openaq_duckdb_santiago.ipynb  # Cuaderno de fuentes (construcción DuckDB)
│   ├── data/
│   │   ├── cities.json            # Registro ciudad -> cuenca / bbox / foco
│   │   ├── standards.json         # Tabla de límites DS 53/2013 y NCh 1333
│   │   ├── stations_geo.json      # GeoJSON de todas las estaciones con estado
│   │   ├── latest/                # santiago, antofagasta, valparaiso, la_serena,
│   │   │                          # concepcion, puerto_montt .json
│   │   ├── history/
│   │   │   ├── baseline_stats.json      # Bandas de percentiles (cuenca + por estación)
│   │   │   ├── recent_exceedances.json  # Registro reciente de superaciones SMA/DGA
│   │   │   └── gemstat_baseline.json    # Opcional, de process_gemstat.py
│   │   ├── stations/<city>_stations.json  # Cachés del catálogo de estaciones DGA
│   │   ├── live/                  # Alertas hidrométricas DGA y embalses
│   │   └── alerts.json            # Feed de alertas entre ciudades + resumen KPI
│   └── scripts/
│       ├── common.py              # utilidades HTTP/ArcGIS/JSON/parámetros
│       ├── fetch_dga.py           # catálogo DGA + hidrométrica + embalse
│       ├── build_static_data.py   # DuckDB + JSON en vivo -> JSON público
│       ├── check_alerts.py        # límites NCh/DS53 + anomalías 2σ de línea base
│       └── process_gemstat.py     # procesador opcional de CSV GEMStat
├── air_monitor/                   # monitor de aire SINCA separado (OpenWAQ_Plan.md)
│   ├── scripts/fetch_openaq.py    # contraste opcional OpenAQ v3
│   └── data/openaq.json
├── GemStat_Plan.md                # Este plan del monitor de agua
├── OpenWAQ_Plan.md                # Plan del repositorio de doble monitor
├── SOURCES.md                     # Catálogo de fuentes verificadas (empezar aquí)
└── README.md
```

---

## 3. Flujo de datos y motor de umbrales

### Ingestión y normalización (`water_monitor/scripts/build_static_data.py`)

* **Etiquetado de fuente:** cada lectura lleva `parameter`, `parameter_key`,
  `unit`, `value`, `timestamp` y `source` (`live_dga`, `live_dga_hidrometrica`,
  `gemstat_validated`), más `source_detail`, `censored` (`bajo_ld`) y
  `historical` cuando corresponde.
* **Gestión de tamaño:** `santiago.json` ≈ 0,5 MB; las demás ciudades < 130 KB.
  Cada estación conserva como máximo 24 lecturas recientes y hasta 8 series
  graficables (≤ 60 puntos cada una, ventana rodante en `build_static_data.py`).
* **Preservación:** si no existe `water_monitor/data/santiago.duckdb` (runner
  horario de CI), `build_static_data.py` conserva las lecturas/series validadas
  confirmadas y refresca solo la capa en vivo hidrométrica/embalses.

### Motor de alertas y umbrales (`water_monitor/scripts/check_alerts.py`)

Las últimas lecturas entrantes se evalúan contra tres referencias:

1. **Límites normativos:** **DS 53/2013** chileno (según zona de estación MP-1,
   MP-2, LA-1) y umbrales de riego **NCh 1333** desde `wq_limites`.
2. **Anomalías históricas:** percentiles/media±2σ DGA 2020–2025 a nivel de
   estación (o de cuenca como respaldo); marcas fuera de p05..p95 como `watch`.
3. **Alertas hidrométricas oficiales:** marcas de la capa DGA ALERTAS
   (`mod_alerta`/`mod_indale`) como `alert` en vivo.

Modelo de severidad: `alert` (rojo) > `watch` (ámbar) > `ok` (verde) >
`stale` (>30 días respecto de la hora de referencia de la ciudad) > `nodata`
(solo catálogo). Los valores de laboratorio censurados (`bajo_ld = 1`) se tratan
como límites de reporte: un valor censurado sobre un límite pasa a `watch`,
nunca a `alert` confirmada.

---

## 4. Fase 1: despliegue de Santiago (vista por defecto)

La vista por defecto es **Santiago (cuenca Maipo–Mapocho)** con 268 estaciones
(143 catálogo DGA + 17 puntos de fiscalización SMA + estaciones
hidrométricas/embalses, deduplicadas).

* **Cuenca alta:** Río Molina, Estero Yerba Loca, Río San Francisco (pH,
  conductividad, turbidez, oxígeno disuelto, metales).
* **Corredor urbano y agrícola:** Mapocho en Los Almendros (sensor cada 30 min),
  Mapocho después de Zanjón de la Aguada, Estero Lampa, Canal Colina.
* **Componentes del tablero:**
  * **Franja de KPI en vivo:** Estado de cuenca, Alertas activas,
    Vigilancia/Anomalías, Estaciones reportando (en vivo vs laboratorio validado),
    Última lectura.
  * **Mapa interactivo:** Leaflet con marcadores coloreados por estado (alerta /
    vigilancia / ok / desactualizado / solo catálogo), tooltips y detalle al
    hacer clic.
  * **Pestañas laterales:** feed de Alertas, lista filtrable de Estaciones,
    Registro de eventos de superaciones SMA/DGA recientes.
  * **Modal de detalle de estación:** tabla de últimas lecturas (fuente, censura,
    etiquetas de estado), selector de parámetro, tendencia Chart.js con banda
    histórica (p05–p95, p25–p75, mediana) y líneas de límite normativo.

---

## 5. Modelo de expansión multiciudad

La interfaz se guía por `water_monitor/data/cities.json`. El **Selector de
ciudad** carga el `water_monitor/data/latest/<city>.json` correspondiente,
desplaza el mapa a la bbox de la ciudad y actualiza KPI, alertas y listas de
estaciones.

| Ciudad / Región | Cuenca(s) principal(es) | Foco de monitoreo | Profundidad de datos hoy |
| :--- | :--- | :--- | :--- |
| **Santiago (RM)** *(por defecto)* | Río Maipo / Río Mapocho | Caudal de deshielo, escorrentía urbana, turbidez, metales pesados (Cu, Mn, As) | Hidrométrica en vivo + sensores 30 min + laboratorio 2026 + línea base 2020–25 |
| **Antofagasta (II)** | Río Loa / Salar de Atacama | Salinidad, conductividad, arsénico, boro, agotamiento de agua subterránea | Catálogo DGA + hidrométrica en vivo |
| **Valparaíso / Viña del Mar (V)** | Río Aconcagua / Marga-Marga | Déficit de megasequía, nitratos agrícolas, salud de estuario | Catálogo DGA + hidrométrica en vivo |
| **La Serena / Coquimbo (IV)** | Río Elqui / Río Limarí | Volumen de embalses, salinidad de riego, sequía | Catálogo DGA + hidrométrica en vivo + embalses |
| **Concepción (VIII)** | Río Biobío / Río Itata | Descargas industriales, temperatura del agua, oxígeno disuelto | Catálogo DGA + hidrométrica en vivo |
| **Puerto Montt / Osorno (X)** | Río Bueno / Lago Llanquihue | Eutrofización, transparencia de lagos, indicadores biológicos | Catálogo DGA (sin estación hidrométrica en la bbox en esta instantánea) |

*Limitación honesta:* fuera de Santiago no hay una fuente de **química**
verificada, sin clave y legible por máquina más fresca que el reporte anual
(SISS, Aguas Andinas, DGA BNA y SAT están bloqueados para clientes script — ver
`SOURCES.md`). Por eso esas ciudades exponen el catálogo DGA más telemetría
hidrométrica/embalses en vivo. Agregar química de laboratorio de estaciones más
adelante solo requiere un nuevo `water_monitor/scripts/fetch_*.py` que escriba el
mismo esquema de lectura (opcionalmente vía **GRQA v1.4** en Zenodo, que incluye
datos chilenos de GEMStat).

---

## 6. Flujos de GitHub Actions (implementados)

* `.github/workflows/update-water.yml` (trabajo `live`) — cron horario
  `'15 * * * *'`, `workflow_dispatch` manual, `contents: write`, con guarda de
  concurrencia: instala solo `requests`, ejecuta `fetch_dga.py` →
  `build_static_data.py` → `check_alerts.py`, y confirma
  `water_monitor/data/latest/`, `water_monitor/data/live/`,
  `water_monitor/data/stations/`, `water_monitor/data/stations_geo.json`,
  `water_monitor/data/alerts.json`,
  `water_monitor/data/history/recent_exceedances.json`.
* `.github/workflows/update-water.yml` (trabajo `baseline`) — cron mensual
  `'30 4 1 * *'`: instala `requirements.txt`, reejecuta el cuaderno (Zenodo +
  DuckDB, OpenAQ opcional vía secreto), ejecuta `process_gemstat.py` (se omite si
  no hay CSV), `fetch_dga.py`, `build_static_data.py`, `check_alerts.py`, y
  confirma la línea base y los metadatos de estaciones refrescados.

---

## 7. Hoja de ruta de implementación

1. **Semana 1 – Repositorio y datos de línea base: ✅** diseño estático listo
   para Pages, registro de ciudades, catálogo DGA de 6 regiones, percentiles de
   línea base (`water_monitor/data/history/baseline_stats.json`), tabla de
   umbrales.
2. **Semana 2 – Ingestión automática: ✅** `water_monitor/scripts/fetch_dga.py` +
   `update-water.yml`; refresco horario de lecturas hidrométricas/embalses en vivo
   conservando las capas validadas.
3. **Semana 3 – Tablero estático: ✅** `water_monitor/index.html` + `app.js` con
   Leaflet + Chart.js, Santiago por defecto, selector de ciudad, franja de KPI,
   modal de estación con banda histórica y líneas de límite.
4. **Semana 4 – Despliegue multiciudad y alertas: ✅ (limitado por datos)** las
   seis ciudades registradas y servidas; motor de umbrales + feed de alertas +
   registro de eventos implementados. Paso opcional siguiente: webhook
   Slack/Discord o GitHub Issue cuando `active_alerts > 0` (extender el paso de
   confirmación con una acción de notificación).

### Próximos pasos (opcionales)

* Agregar secreto de repositorio `GEMSTAT_CSV` / importación programada para
  poblar `gemstat_baseline.json` desde la exportación autenticada de GEMStat.
* Agregar un paso de notificación por webhook para nuevos elementos `alert`.
* Incorporar GRQA v1.4 (Zenodo `10.5281/zenodo.15335450`) para líneas base de
  química regional fuera de Santiago.
* Persistir un historial rodante (`water_monitor/data/history/<city>_readings.jsonl`
  solo-agregar o JSON particionado) para que las mini-series en vivo superen la
  ventana de sensores de 30 días de Zenodo.

---

## 8. Cambios respecto del borrador original (factibilidad de fuentes)

| Supuesto original | Realidad verificada (`SOURCES.md`, 2026-12-25) | Adaptación |
| :--- | :--- | :--- |
| Sincronización por API GEMStat (CHL, 2.100+ estaciones) | Sitio accesible, portal de datos requiere **inicio de sesión** | Procesador CSV opcional + línea base validada DGA/SMA |
| Descargas horarias DGA desde Hidrolínea / BNA | Subrutas BNA y SAT devuelven **403** a scripts | Usar capas ArcGIS verificadas **Red Hidrométrica / ALERTAS** y **ESTACION_EMBALSE** para telemetría en vivo de caudal/nivel/embalse |
| Química de agua en vivo cada hora | Ninguna fuente sin clave más fresca que el registro de laboratorio del 2026-12-20; sensores de 30 min hasta 2026-12-22 | Nivel en vivo = hidrométrica + series diarias de sensores de 30 min; nivel validado se refresca mensualmente |
| KPI de mezcla de suministro (superficial vs subterráneo %) | No disponible en datos abiertos | Reemplazado por Estaciones reportando (en vivo vs laboratorio validado vs total) |
| Umbrales NCh 409 de agua potable | NCh 409 no aplica a estaciones fluviales ambientales | Usar **DS 53/2013** (por zona) + límites de riego **NCh 1333** del registro curado |

### Advertencias de datos (heredadas del registro curado)

1. `bajo_ld = 1` → `valor` es el **límite de reporte** del laboratorio, no una
   concentración medida (las medianas en el límite son cotas superiores).
2. `codigo` / `cod_parametro` tienen ceros a la izquierda — se tratan como texto
   en todo el flujo.
3. Atribución: registro curado Mapocho 2026 por Galbán-Malagón, Pozo,
   Pérez-Matus, Chiang, Bahamonde, Rodríguez-Jorquera (2026), CC-BY-4.0,
   Zenodo `10.5281/zenodo.25573961`; capas DGA citan a la Dirección General de
   Aguas, MOP.

### Desarrollo local

```bash
pip install -r requirements.txt
cd water_monitor
python scripts/fetch_dga.py            # refrescar cachés DGA (red)
python scripts/build_static_data.py    # construir data/*.json
python scripts/check_alerts.py         # umbrales + estados
cd ..
python -m http.server 8000             # abrir http://localhost:8000/water_monitor/
```
