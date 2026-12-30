# Ideas para OpenWAQ Chile

Ideas nuevas para seguir mejorando los monitores de agua, aire y residuos.

Vista web: `/ideas/` · prototipos documentados: `/test/idea1/` a `/test/idea5/` · ideas futuras: 6 y 7.

## 1. Alertas proactivas por Telegram / WhatsApp / correo

Enviar notificaciones cuando aparezca una alerta nueva o cambie el estado de una cuenca
(por ejemplo, Cobre Total > NCh 1333 en la cuenca Maipo–Mapocho o PM2.5 > guía OMS 24 h).
Puede implementarse como un paso adicional de GitHub Actions que compare `alerts.json`
contra el commit anterior y publique en un webhook o bot de Telegram configurado por secretos,
con resumen por ciudad, severidad y enlace a la estación. Sin backend ni costo adicional.

**Estado:** prototipo implementado en `/test/idea1/` (pendiente de aprobación).

## 2. Pronóstico de crecidas y dilución de derrames

Integrar pronóstico meteorológico abierto (por ejemplo Open-Meteo, sin clave) y un modelo
simple lluvia–escorrentía para estimar caudales futuros de 24–72 h en los ríos Mapocho/Maipo,
mostrando en la sección de hidrología escenarios de crecida y cómo cambiaría la dilución de
un derrame según el caudal proyectado. Incluir avisos cuando el pronóstico indique crecida
y el umbral de alerta hidrométrica pueda superarse.

**Estado:** prototipo implementado en `/test/idea2/` (pendiente de aprobación).

## 3. Vista comparativa de calidad del aire por comuna y descarga de datos

Agregar un tablero comparativo de SINCA por comuna/región (ranking, evolución de PM2.5,
PM10, NO₂ y O₃, y días sobre las guías OMS), además de botones de descarga CSV/GeoJSON por
estación y período directamente desde los JSON del sitio. Ayudaría a periodistas, municipios
y ciudadanía a reutilizar los datos sin scripts propios.

**Estado:** prototipo implementado en `/test/idea3/` (pendiente de aprobación).

## 4. Reproducción animada del episodio Los Bronces / Estero San Francisco

Construir una línea de tiempo interactiva del evento de noviembre–diciembre 2026 con
mapa y gráficos sincronizados: avance de las mediciones de cobre, manganeso y pH en cada
punto de la cuenca, hitos de fiscalización SMA y comparación con la línea base previa.
Reutilizaría la cadena hidrológica y las tablas `wq_sma_2026`, `wq_sensores_30min` y
`wq_event_summary` del DuckDB para explicar el episodio con trazabilidad.

**Estado:** prototipo implementado en `/test/idea4/` (pendiente de aprobación).

## 5. Estado histórico de embalses, sequía y reservas de riego

Explotar los datos de la capa DGA `ESTACION_EMBALSE` y decretos de escasez/agotamiento para
mostrar series históricas de nivel y volumen de embalses relevantes (El Yeso, Rapel, Peñuelas
y otros), porcentaje de llenado y contexto de sequía por región. Incluir una vista de
tendencias estacionales y un semáforo por embalse, integrada al selector de ciudad del
monitor de agua.

**Estado:** prototipo implementado en `/test/idea5/` (pendiente de aprobación).

## 6. Monitor de especies de humedales, destacando aves

Incorporar a Cosechas + Humedales un monitor de biodiversidad por humedal: aves como grupo
destacado (riqueza, abundancia, especies migratorias y endémicas) y registros de flora,
anfibios, reptiles e insectos asociados. Integraría el Inventario Nacional de Humedales (MMA),
el Sistema de Información de la Biodiversidad (SBAP/SIMBIO) y registros ciudadanos de iNaturalist
y GBIF, con búsqueda por cuenca/humedal, serie temporal y fichas de especies.

**Estado:** idea futura (sin prototipo); requiere evaluar cobertura y calidad de registros por humedal.

## 7. Monitor de peces y vida marina

Desarrollar un monitor de peces y vida marina para la costa y las cuencas del sitio: especies
nativas e introducidas, hábitat, estado de conservación, vedas y alertas, zonas de pesca y
varamientos. Usaría datos abiertos de Sernapesca/Subpesca, SBAP/SIMBIO, GBIF/OBIS y registros
ciudadanos, con capas por cuenca costera, mapas de distribución y fichas de especies.

**Estado:** idea futura (sin prototipo); requiere priorizar fuentes marinas y costeras.
