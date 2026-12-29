# Monitor Mapocho

Tablero estático para visualizar las mediciones de calidad de agua del río Mapocho
y sus afluentes, publicado en `/mapocho/`.

![Red de monitoreo en la cuenca del Mapocho: río Mapocho, Estero San Francisco y quebradas, afluentes cordilleranos y estaciones DGA/SMA](docs/cuenca-mapocho.png)

*Red de monitoreo en la cuenca del Mapocho: río Mapocho, Estero San Francisco y quebradas, afluentes cordilleranos, canales y estaciones con mediciones de laboratorio y sensores (captura del tablero).*

## Contenido

- `index.html` + `app.js`: mapa Leaflet de la red hidrográfica y estaciones,
  gráfico Chart.js con líneas de límite, tablas de últimas mediciones,
  superaciones y estaciones, y descarga CSV de la serie filtrada.
- `scripts/build_mapocho.py`: genera `data/mapocho.json` y
  `data/rivers_mapocho.geojson` a partir de:
  - `water_monitor/data/history/water_quality_history.json`
  - `water_monitor/data/standards.json`
  - `water_monitor/data/geo/santiago_rivers.geojson`
- `data/mapocho.json`: 30 estaciones, 91 parámetros, ~41.500 mediciones
  (laboratorio SMA 2026, red DGA 2020–2025 y sensores diarios DGA 2020–2026) y
  resumen de superaciones.
- `data/rivers_mapocho.geojson`: río Mapocho, Estero Lampa, Río Colina,
  Estero El Arrayán, Zanjón de la Aguada y afluentes (OSM, ODbL).

## Reproducir

```bash
python mapocho/scripts/build_mapocho.py
python -m http.server 8000
# abrir http://localhost:8000/mapocho/
```

El script no reescribe los JSON si el contenido no cambió (solo actualiza
`generated_utc` cuando hay cambios reales). En GitHub Actions se ejecuta en el
flujo de agua (`update-water.yml`) después de reconstruir la evolución histórica.

## Criterio de superaciones

Cada punto no censurado se compara con el límite más exigente aplicable a la
estación: NCh 1333 de riego para todas, más DS 53/2013 cuando la estación tiene
área MP-1, MP-2 o LA-1. Los valores censurados (`bajo_ld = 1`) son límites de
reporte y no se cuentan como superaciones.

## Datos

Registro curado Mapocho (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0): laboratorio
SMA 2026, red DGA 2020–2025 y sensores diarios DGA 2020–2026.
