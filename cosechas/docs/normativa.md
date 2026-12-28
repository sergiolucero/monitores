# Normativa y umbrales de referencia — Cosechas (Valle Central)

Generado automáticamente por `cosechas/scripts/build_normativa.py` el `2026-12-28`. Fuentes primarias: NCh 1333 (riego), DS 977/96 Art. 160 (texto consolidado BCN) y referencias Codex/UE.

## 1. Agua de riego — NCh 1333

| Parámetro | Unidad | Mínimo | Máximo |
|---|---|---:|---:|
| Aluminio total | mg/L | — | 5 |
| Arsénico total | mg/L As | — | 0.1 |
| Boro | mg/L B | — | 0.75 |
| Cadmio total | mg/L Cd | — | 0.01 |
| Cloruro | mg/L Cl | — | 200 |
| Cobalto total | mg/L | — | 0.05 |
| Cobre total | mg/L Cu | — | 0.2 |
| Cromo total | mg/L Cr | — | 0.1 |
| Hierro total | mg/L Fe | — | 5 |
| Manganeso total | mg/L | — | 0.2 |
| Molibdeno disuelto | mg/L Mo | — | 0.01 |
| Níquel total | mg/L Ni | — | 0.2 |
| Plomo total | mg/L Pb | — | 5 |
| Selenio total | mg/L Se | — | 0.02 |
| Sulfato | mg/L | — | 250 |
| Zinc total | mg/L Zn | — | 2 |
| pH | unidad pH | 5.5 | 9 |

> Límites usados por el monitor de agua para calcular superaciones. En el código y JSON los parámetros de laboratorio se normalizan (sin acentos, minúsculas) antes de comparar.

## 2. Alimentos — DS 977/96, Art. 160

Texto vigente consultado en [BCN Ley Chile](https://www.bcn.cl/leychile/navegar?idNorma=71271). Unidad: mg/kg de producto final (salvo indicación mg/L).

| Parámetro | Alimento | Máximo | Nota |
|---|---|---:|---|
| Arsénico | Arroz pulido | 0.2 | Límite para arsénico inorgánico; solo se determina si el As total lo supera. |
| Arsénico | Sal comestible | 0.5 | — |
| Cadmio | Sal comestible | 0.5 | — |
| Cadmio | Agua mineral de mesa | 0.01 | mg/L |
| Cobre | Otros productos | 10 | — |
| Cobre | Jugos de frutas y hortalizas | 5 | — |
| Plomo | Conservas de frutas y hortalizas (excepto concentrado de tomate) | 1 | — |
| Plomo | Concentrado de tomate | 1.5 | — |
| Plomo | Jugos de frutas y hortalizas (excepto limón) | 0.3 | — |
| Plomo | Otros productos | 2 | — |
| Selenio | Productos sólidos | 0.3 | — |
| Zinc | Otros productos | 100 | — |

### Hallazgo: vacío regulatorio en hortalizas frescas

El Art. 160 del DS 977/96 no fija límites específicos para hortalizas frescas para cadmio, plomo ni arsénico. Solo aplican los valores generales de 'Otros productos' (Pb 2,0; Cu 10,0; Zn 100,0 mg/kg), el límite de plomo para conservas (1,0) y no existe un límite de manganeso. Por eso se complementa con referencias internacionales (Codex / UE) y se declara como vacío regulatorio.

## 3. Referencias internacionales

Complemento para elementos y hortalizas sin límite específico en Chile (Codex CXS 193-1995 (Norma general para los contaminantes y toxinas en los alimentos); Reglamento (UE) 2023/915 (límites máximos de contaminantes en alimentos)). Unidad: mg/kg de peso fresco.

| Parámetro | Grupo | Codex | UE | Nota |
|---|---|---:|---:|---|
| Cadmio | Hortalizas de hoja | 0.2 | 0.2 | — |
| Cadmio | Raíces y tubérculos | 0.1 | 0.1 | — |
| Cadmio | Hortalizas de fruto | 0.05 | 0.05 | — |
| Plomo | Hortalizas de hoja | 0.3 | 0.3 | — |
| Plomo | Raíces y tubérculos | 0.1 | 0.1 | — |
| Plomo | Hortalizas de fruto | 0.1 | 0.05 | — |
| Arsénico inorgánico | Arroz pulido | 0.2 | 0.2 | — |
| Manganeso | Sin límite máximo en Codex/UE | — | — | EFSA: ingesta diaria tolerable; no hay límite en hortalizas frescas. |

## 4. Cómo se usa en el tablero

* **Amenaza hídrica**: una muestra de agua supera si su valor > máximo NCh 1333 o < mínimo (pH). Los valores censurados (`bajo_ld = 1`) se tratan como límites de reporte, no como concentraciones medidas.
* **Riesgo de cultivo**: los polígonos/comunas con mayor superficie de hortalizas de hoja, raíz y bulbo reciben un peso alto; frutos, vainas y cereales, peso bajo.
* **Inocuidad del alimento**: no hay monitoreo predio por predio; los límites de alimentos se muestran como referencia y el cruce es indicativo.
