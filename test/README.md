# Prototipos en revisión (`/test/`)

Implementaciones de las cinco ideas con prototipo de `IDEAS.md` para revisión y aprobación.
Las ideas futuras 6 (especies de humedales) y 7 (peces y vida marina) están documentadas en
`/ideas/#idea6` y `/ideas/#idea7` y aún no tienen prototipo.
Cada una es un endpoint estático documentado en `/test/ideaX/`; ninguna se ha
integrado aún a la navegación principal de producción.

| Idea | Endpoint | Documentación en página | Datos / script |
|---|---|---|---|
| 1 · Alertas proactivas | `/test/idea1/` | Vista previa del digest + canales; limitaciones | Lee `water_monitor/data/alerts.json` y `air_monitor/data/air.json`; script `test/idea1/notify_alerts.py` (Telegram/webhook/stdout, estado local) |
| 2 · Pronóstico de crecidas y dilución | `/test/idea2/` | Lluvia 108 días + GloFAS 184 días, modelo ilustrativo y decisión | Lee `water_monitor/data/hydrology.json`; consulta Open-Meteo Forecast y Flood en vivo (sin clave) |
| 3 · Comparativa de aire por comuna | `/test/idea3/` | Ranking, descarga CSV/GeoJSON, limitación “días vs horas” | Lee `air_monitor/data/air.json` (SINCA); descargas en el navegador |
| 4 · Reproducción episodio Los Bronces | `/test/idea4/` | Serie SMA 2026 completa (ene–dic) con foco en 25 nov–20 dic, hitos y limitaciones | `test/idea4/data/event.json`, generado con `python test/idea4/build_event_data.py` desde `santiago.duckdb` (5.198 puntos pre-evento + 2.861 del evento) |
| 5 · Embalses, sequía y reservas | `/test/idea5/` | Instantánea + decretos, brecha de serie histórica | `test/idea5/data/reservoirs.json`, generado con `python test/idea5/fetch_reservoir_data.py` (ArcGIS DGA/MOP) |

## Pruebas locales

```bash
# Desde la raíz del repositorio
python test/idea1/notify_alerts.py --dry-run
python test/idea4/build_event_data.py
python test/idea5/fetch_reservoir_data.py
python -m http.server 8000
# abrir http://localhost:8000/test/
```

## Estado y aprobación

- Estado actual: **pendiente de aprobación** para las cinco ideas con prototipo; las ideas 6 y 7 son futuras.
- La tabla de revisión está en `/test/` (`test/index.html`).
- Aprobar o pedir cambios por issue/PR del repositorio; al aprobar se integra la
  idea a la navegación y a los flujos de producción y se retira de `/test/`.

## Notas de implementación

- **Idea 1:** el envío real requiere secretos (`TELEGRAM_BOT_TOKEN` y
  `TELEGRAM_CHAT_ID`, o `WEBHOOK_URL`) y ejecutar el script como paso final de
  GitHub Actions; la página solo previsualiza el mensaje con las alertas activas.
  El estado se guarda en `test/idea1/state/last_alerts.json` (no versionado).
- **Idea 2:** consulta Open-Meteo Forecast (`past_days=92`, `forecast_days=16`,
  lluvia diaria) y Open-Meteo Flood/GloFAS (`past_days=92`, `forecast_days=92`,
  caudal diario + p25/p75). La serie GloFAS se normaliza por su valor de hoy y se
  multiplica por el p10/p50/p90 DGA local, conservando la forma temporal del
  modelo pero la escala del caudal local; es un híbrido ilustrativo, no un
  pronóstico oficial y no reemplaza mediciones DGA.
- **Idea 3:** la instantánea SINCA conserva ~24 h de serie horaria; por eso se
  muestran “horas sobre guía” y no “días sobre guía”. Para días se necesitaría
  un histórico diario en el pipeline.
- **Idea 4:** incluye todas las mediciones SMA 2026 de los parámetros
  seleccionados desde el primer registro (2026-01-09): 5.198 puntos pre-evento
  (13 estaciones) y 2.861 del episodio (17 estaciones). La línea de tiempo cubre
  346 días y abre en el inicio del episodio (25 nov); retrocediendo se ve el
  contexto pre-evento. Solo 5 de 17 estaciones SMA tienen lat/lon en la fuente
  original; las demás aparecen en gráfico y tabla. Los hitos de informe se
  derivan del campo `informe` de `wq_sma_2026`.
- **Idea 5:** `ESTACION_EMBALSE` entrega una sola lectura por embalse (fecha
  2019-11-12) y porcentaje nulo; no hay serie histórica de nivel/volumen en los
  servicios ArcGIS abiertos consultados. Los decretos históricos cubren
  2008–2019 (411 registros) y los vigentes a marzo 2026 se muestran aparte.
