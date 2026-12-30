# Cosechas + Humedales · Minería, inocuidad y humedales por cuenca

Tablero estático y flujo de datos abiertos para estimar la exposición y el riesgo potencial de
las cosechas de hortalizas del Valle Central de Chile (cuencas Aconcagua `054`, Maipo-Mapocho
`057` y Rapel/Cachapoal `060`) frente a pasivos y eventos mineros, incorporando el
Inventario Nacional de Humedales (MMA) y capas opcionales por cuenca. Implementa las fases
del plan [`PLANS/Cosecha.md`](../PLANS/Cosecha.md).

Abrir en el sitio: `/cosechas/` (servir con `python -m http.server 8000` o el despliegue nginx).
Endpoint de gráficos y mapas: [`/endpoints/cosechas/`](../endpoints/cosechas/index.html) (Chart.js + Leaflet).

![Mapa de exposición y amenaza: comunas hortícolas, cuencas, superaciones SMA 2026 y estaciones DGA en Aconcagua, Maipo-Mapocho y Rapel/Cachapoal](docs/mapa-cosechas.png)

*Mapa de exposición y amenaza: comunas hortícolas 2021 por riesgo ponderado, cuencas, superaciones SMA 2026 y estaciones DGA (captura del tablero).*

## Qué contiene

| Archivo | Descripción |
|---|---|
| `index.html` + `app.js` | Mapa Leaflet (comunas hortícolas, cuencas, canales/bocatomas, estaciones DGA, superaciones SMA 2026 y humedales opcionales por cuenca) y panel con pestañas **Cultivos**, **Agua**, **Humedales**, **Normativa** y **Método y límites** |
| `docs/normativa.md` | Tablas de umbrales NCh 1333 (riego) y DS 977/96 Art. 160 (alimentos), vacío regulatorio y referencias Codex/UE (generado por `build_normativa.py`) |
| `data/normativa.json` | Umbrales en formato máquina usado por el tablero |
| `data/cultivos.json` | Catastro hortícola 2021 CIREN/ODEPA por comuna: hectáreas por especie, clase de riesgo (alto/medio/bajo), riesgo ponderado, superficie bajo riego y polígono simplificado |
| `data/estaciones_agua.json` | Catálogo DGA de estaciones de calidad en las tres cuencas, resumen de superaciones NCh 1333 (ventana 14–20 dic 2026, SMA/DGA) y red DGA 2020–2025 |
| `data/graficos.json` | Series agregadas para gráficos (KPIs, top comunas, especies, clases de riesgo, cuencas, superaciones y normativa) usadas por `/endpoints/cosechas/` |
| `data/mapas.geojson` | FeatureCollection de las 100 comunas hortícolas 2021 con atributos de riesgo, cuenca y especies principales |
| `data/cuencas.geojson` | Cuencas y subcuencas de interés (DGA/MOP) |
| `data/red_riego.json` | Canales y bocatomas CIREN para Valparaíso, Metropolitana y O'Higgins (simplificados, ~1,9 MB, carga diferida) |
| `data/humedales.json` | Estadísticas del Inventario Nacional de Humedales (MMA/SIMBIO): superficie total, polígonos, tipos, sistemas principales y humedales urbanos declarados por cuenca |
| `data/humedales_054.geojson`, `humedales_057.geojson`, `humedales_060.geojson` | Polígonos simplificados de humedales por cuenca (~100 m), carga opcional y diferida desde el mapa |
| `data/humedales_urbanos.geojson` | Humedales urbanos declarados (MMA) en las tres cuencas, con comuna, resolución y superficie |

## Scripts (sin claves)

```bash
# Desde la raíz del repositorio
python cosechas/scripts/build_normativa.py        # normativa.json + docs/normativa.md
python cosechas/scripts/fetch_cultivos.py         # CIREN Censo Agropecuario 2021 (capas 23 y 6)
python cosechas/scripts/fetch_agua.py             # catálogo DGA + superaciones SMA/DGA del repo + cuencas
python cosechas/scripts/fetch_infraestructura.py  # CIREN canales (19-21) y bocatomas (11-13)
python cosechas/scripts/fetch_humedales.py         # MMA SIMBIO_HUMEDALES: humedales.json + GeoJSON por cuenca
python cosechas/scripts/build_graficos.py          # graficos.json + mapas.geojson (endpoint de gráficos y mapas)
python -m http.server 8000                        # abrir http://localhost:8000/cosechas/
```

Solo requieren `requests` (ya en `requirements.txt`). `build_normativa.py` lee los límites
NCh 1333 verificados de `water_monitor/data/standards.json`; `fetch_agua.py` reutiliza
`water_monitor/data/history/` y `water_monitor/data/geo/santiago_basins.geojson`.

## Actualización automática

El flujo `.github/workflows/update-cosechas.yml` mantiene los datos al día:

* **Cada hora (`:40 UTC`)**: ejecuta `fetch_agua.py` y `build_graficos.py` para reflejar
  el registro curado SMA/DGA que actualiza `update-water.yml`, el catálogo DGA de
  estaciones de calidad y las series de `/endpoints/cosechas/`.
* **Mensual (día 1, `07:00 UTC`)**: ejecuta el pipeline completo (`build_normativa.py`,
  `fetch_cultivos.py`, `fetch_agua.py`, `fetch_infraestructura.py`, `fetch_humedales.py`,
  `build_graficos.py`).
* **Manual**: `workflow_dispatch` con la opción `full=true` para la corrida completa.

Los scripts usan `write_json_if_changed`, que ignora `generated_utc`: si los datos no
cambiaron, el archivo no se reescribe y el workflow no genera commits vacíos.

## Fuentes y frescura

* **CIREN / ODEPA** — Censo Agropecuario 2021, capa `CULTIVOS DE HORTALIZAS - 2021`
  (`esri.ciren.cl/.../IDEMINAGRI/CENSO_AGROPECUARIO/MapServer/23`): 100 comunas,
  26.368 ha de hortalizas en las tres regiones (13.301 ha de riesgo alto).
* **CIREN** — `INFRAESTRUCTURA_DE_RIEGO_CIREN` (años 2022–2025): 15.962 trazados de canales
  y 1.574 bocatomas.
* **DGA / MOP** — catálogo de estaciones de calidad de agua (283 en las tres cuencas) y
  capas de cuencas.
* **Registro curado Mapocho 2026** (Zenodo `10.5281/zenodo.25573961`, CC-BY-4.0) —
  superaciones NCh 1333 del episodio Los Bronces/San Francisco: 250 resultados en 17
  estaciones en la ventana 14–20 dic 2026; peor caso cobre 642 mg/L = 3.210× el límite.
* **BCN Ley Chile** (`idNorma=71271`) — DS 977/96 Art. 160 vigente.
* **MMA / SIMBIO** — `SIMBIO_HUMEDALES` (ArcGIS): capa 0 Inventario Nacional de Humedales
  y capa 1 Humedales Urbanos Declarados. La capa de polígonos entrega `HECTAREAS`; la
  estadística es de superficie total (no hay campo de longitud). En las tres cuencas:
  11.884 polígonos y 91.658 ha inventariadas, más 25 humedales urbanos declarados.

## Clasificación de riesgo por cultivo

* **Alto (peso 1,0):** hoja, raíz, bulbo, tallo y hierbas de hoja (lechuga, espinaca, acelga,
  cilantro, repollo, zanahoria, betarraga, rabanito, cebolla, apio, brócoli, coliflor…).
* **Medio (peso 0,5):** hongos, especias, flores y sin clasificar.
* **Bajo (peso 0,15):** fruto, vaina, grano e inflorescencia (tomate, zapallo, pimentón,
  berenjena, choclo, melón, sandía, porotos, arvejas, alcachofa, espárrago…).

El **riesgo ponderado** por comuna es Σ(ha × peso). El detalle de especies está en
`data/cultivos.json` (`clasificacion`).

## Limitaciones

* El catastro es por **comuna**, no por predio: el cruce espacial es municipal y sirve para
  priorizar, no para diagnosticar un campo.
* No existe monitoreo abierto de metales en hortalizas ni en suelos predio por predio.
* La química de agua abierta reciente y densa corresponde al episodio Maipo–Mapocho 2026;
  para Aconcagua y Cachapoal hay catálogo de estaciones, sin resultados químicos abiertos
  descargables por script.
* El DS 977/96 **no fija límites específicos para hortalizas frescas** en Cd, Pb ni As; se
  documenta el vacío y se usan referencias Codex/UE con valores generales chilenos.
* 19 comunas costeras de las tres regiones quedan fuera de las cuencas 054/057/060 y se
  etiquetan como “Costera (fuera)”; representan ~4 % de la superficie hortícola.
* Los valores censurados (`bajo_ld = 1`) son límites de reporte, no mediciones.
* En el Inventario Nacional de Humedales hay 10.287 polígonos sin nombre o “Sin Información”
  (37.205 ha); se informan aparte y los polígonos se asignaron a cuenca por centroide
  (algunos sistemas pueden cruzar límites). La geometría se simplifica (~100 m) para la web.
