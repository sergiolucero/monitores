# Plan de Trabajo: Impacto de la Minería en la Inocuidad de Cosechas + Humedales (Valle Central)

## 1. Objetivo General
Desarrollar una metodología basada en datos públicos y una visualización espacial que permita identificar el nivel de exposición y riesgo potencial de las cosechas de hortalizas en el Valle Central de Chile (cuencas del Aconcagua, Maipo-Mapocho y Cachapoal) frente a pasivos y eventos mineros.

---

## 0. Estado de avance (2026-12-28)

Primera implementación operativa en el directorio [`cosechas/`](../cosechas/README.md) del monorepositorio (tablero estático en `/cosechas/`):

| Fase | Estado | Implementación |
|---|---|---|
| 1 · Normativa | **Hecha** | `cosechas/docs/normativa.md` + `data/normativa.json` generados por `scripts/build_normativa.py`; NCh 1333 reutilizada de `water_monitor/data/standards.json`; DS 977/96 Art. 160 extraído del texto consolidado BCN. |
| 2 · Datos | **Parcial** | Catastro hortícola 2021 CIREN/ODEPA (100 comunas), superficie bajo riego 2021, catálogo DGA (283 estaciones en las 3 cuencas), canales/bocatomas CIREN (15.962 trazados y 1.574 bocatomas) y superaciones SMA 2026 / red DGA 2020–2025 del registro curado del repo. Faltan series químicas propias para Aconcagua y Cachapoal. |
| 3 · Vulnerabilidad | **Hecha** | Clasificación de ~70 especies en riesgo alto/medio/bajo y riesgo ponderado por comuna (`scripts/fetch_cultivos.py` → `data/cultivos.json`). |
| 4 · Cruce y visualización | **Hecha (comunal + humedales)** | Tablero Leaflet (`cosechas/index.html` + `app.js`): comunas hortícolas coloreadas por riesgo, cuencas, canales/bocatomas, estaciones DGA y superaciones SMA; capas opcionales de humedales por cuenca (MMA) y panel con Cultivos, Agua, Humedales, Normativa y Método. Endpoint de gráficos y mapas en `/endpoints/cosechas/` (`cosechas/data/graficos.json` + `mapas.geojson`, generados por `scripts/build_graficos.py`). |
| 5 · Documentación | **Parcial** | README, normativa y capa de humedales documentados; falta informe narrativo de hallazgos y mapas exportados (PNG/SVG). |

### Hallazgos de la primera implementación

* **Vacío regulatorio:** el DS 977/96 Art. 160 no fija límites específicos de Cd, Pb ni As para hortalizas frescas (solo valores generales de “Otros productos” y alimentos procesados); tampoco hay límite de manganeso.
* **Superficie hortícola:** 26.368 ha en las tres regiones (Censo 2021), de las cuales 13.301 ha (50,4 %) son especies de hoja, raíz o bulbo (riesgo alto).
* **Amenaza hídrica documentada:** 250 superaciones NCh 1333 en 17 estaciones (ventana 14–20 dic 2026), con máximo de cobre 642 mg/L = 3.210× el límite en SF-VTO; para Aconcagua y Cachapoal solo hay catálogo de estaciones.
* **Escala:** el catastro entrega hectáreas por comuna (no predios), por lo que el cruce es municipal y de priorización; 19 comunas costeras quedan fuera de las tres cuencas (~4 % de la superficie).
* **Humedales (MMA/SIMBIO):** 11.884 polígonos y 91.658 ha inventariadas en las tres cuencas (Aconcagua 15.640 ha, Maipo-Mapocho 44.508 ha, Rapel/Cachapoal 31.510 ha), con 25 humedales urbanos declarados. La capa entrega `HECTAREAS` (no longitud); 10.287 polígonos figuran como “Sin Información” y se informa su magnitud aparte.

### Pendientes sugeridos

1. Conseguir series químicas para Aconcagua y Cachapoal (portal SNIA/BNA vía navegador o solicitud DGA) e incorporarlas al pipeline.
2. Cruce a nivel de tramo de canal y bocatoma (buffer de canales × comunas con mayor riesgo) en lugar de solo centroide comunal.
3. Factores de bioconcentración por especie/suelo (literatura INIA/FAO) para convertir excedencia de agua en riesgo de alimento.
4. Informe narrativo por cuenca y exportación de mapas finales.

---

## 2. Fases del Proyecto

### Fase 1: Recopilación de Normativa y Umbrales de Referencia
Establecer los parámetros legales y toxicológicos para clasificar las muestras y el riesgo:
* **Agua de riego:** Límites máximos de la Norma Chilena **NCh 1.333** ($\text{Cu, Mn, As, Cd, Pb, Fe, Mo}$, sulfatos y pH).
* **Alimentos finales:** Límites máximos de metales pesados en el Reglamento Sanitario de los Alimentos (**DS N° 977/96, Art. 160**).
* **Criterios complementarios:** Revisión de guías internacionales (Codex Alimentarius / EFSA) para elementos sin límite específico en hortalizas frescas en Chile (ej. manganeso).

### Fase 2: Extracción y Estandarización de Datos
Recopilar series de datos y capas geográficas de fuentes oficiales:
1. **Calidad de agua (Amenaza hídrica):**
   * **DGA (Portal SNIA):** Descarga de series históricas de metales disueltos y totales en estaciones de cabecera vs. valle.
   * **SMA (Sistema SNIFA):** Revisión de expedientes de fiscalización, reportes RCA y medidas provisionales tras incidentes en faenas o tranques de relave.
2. **Infraestructura y uso de suelo (Exposición territorial):**
   * **CIREN / CNR:** Obtención de capas SIG (shapefiles/GeoJSON) de la red de canales, bocatomas y áreas bajo riego.
   * **CIREN / ODEPA:** Descarga del Catastro Hortícola y Frutícola por comuna y sector.
3. **Vigilancia directa (Validación):**
   * Solicitudes o revisión de informes públicos de **MINSAL / SEREMI de Salud / ISP**, **SAG**, **INIA** y **ACHIPIA**.

### Fase 3: Clasificación de Vulnerabilidad por Cultivo
Categorizar los polígonos agrícolas según el factor de bioconcentración y morfología de las especies registradas:
* **Riesgo Alto (Hoja, raíz y bulbo):** Lechuga, espinaca, acelga, cilantro, repollo, zanahoria, betarraga, rabanito, cebolla. (Alta transpiración y/o contacto directo con el suelo y sedimentos).
* **Riesgo Bajo Relativo (Fruto y cereales):** Tomate, zapallo, pimentón, berenjena, choclo y frutales. (Barrera fisiológica que restringe el transporte de metales hacia el fruto).

### Fase 4: Cruce Espacial y Visualización
Integrar las capas en un entorno SIG (QGIS / Python + GeoPandas) o visualización web interactiva:
1. Marcar tramos de ríos con excedencias respecto a la NCh 1.333.
2. Trazar los canales derivados desde las bocatomas en dichos tramos.
3. Cruzar el área de influencia de esos canales con los polígonos del Catastro Hortícola ponderados por nivel de riesgo de cultivo.

### Fase 5: Documentación y Entregables
* Repositorio estructurado con scripts de limpieza, fuentes documentadas y metadatos.
* Mapa interactivo / infografía de riesgo por cuenca.
* Informe de hallazgos con limitaciones de los datos (vacíos regulatorios y falta de monitoreo predio por predio).

---

## 3. Estructura implementada del Repositorio
```text
monitores/cosechas/          # implementación en este monorepositorio
├── index.html + app.js      # tablero estático (Leaflet) en /cosechas/
├── data/
│   ├── normativa.json       # NCh 1333 + DS 977/96 + Codex/UE
│   ├── cultivos.json        # hortalizas 2021 por comuna + clasificación de riesgo
│   ├── estaciones_agua.json # catálogo DGA + superaciones SMA/DGA
│   ├── cuencas.geojson      # cuencas y subcuencas de interés
│   ├── graficos.json        # series agregadas para el endpoint de gráficos
│   ├── mapas.geojson        # comunas hortícolas 2021 como FeatureCollection
│   ├── red_riego.json       # canales y bocatomas CIREN
│   ├── humedales.json       # estadísticas MMA por cuenca y tipo
│   ├── humedales_0xx.geojson# polígonos opcionales por cuenca (054/057/060)
│   └── humedales_urbanos.geojson # humedales urbanos declarados MMA
├── scripts/
│   ├── common.py
│   ├── build_normativa.py
│   ├── fetch_cultivos.py
│   ├── fetch_agua.py
│   ├── fetch_infraestructura.py
│   ├── fetch_humedales.py   # MMA SIMBIO_HUMEDALES (inventario + urbanos)
│   └── build_graficos.py    # graficos.json + mapas.geojson
├── docs/
│   └── normativa.md         # umbrales y vacío regulatorio
└── README.md                # fuentes, scripts y limitaciones
```

El plan original planteaba un repositorio separado `impacto-mineria-cosechas/`; se optó por
integrarlo como monitor hermano (`cosechas/`) para reutilizar los límites NCh 1333, las capas
de cuencas y el registro curado SMA/DGA del monitor de agua, y publicarlo bajo el mismo sitio
estático y despliegue nginx.
