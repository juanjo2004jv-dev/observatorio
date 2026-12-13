# Observatorio JJ · Macro

Paneles macroeconómicos con **datos públicos y gratuitos**, actualizados cada día a las 06:00 (hora de Madrid) por GitHub Actions y publicados con GitHub Pages.

- **Fuentes**: FRED (Fed de St. Louis), Banco Central Europeo, Banco Mundial, FMI DataMapper, OCDE y datos de Robert Shiller (Yale). Sin claves, sin servicios de pago.
- **Métricas propias** (riesgo de recesión, riesgo de liquidez, Sahm por estado, riesgo S&P 500…): método documentado en la página *Metodología*. No reproducen métricas de terceros.
- **Historia que crece**: la rama `historico` guarda cada día las puntuaciones propias y los datos nuevos detectados.

## Estructura
| Ruta | Qué es |
|---|---|
| `docs/` | Web estática (HTML + JS + ECharts local) |
| `herramientas/catalogo.py` | Lista de series, mapas y categorías |
| `herramientas/actualizar.py` | Descarga, métricas propias y JSON para la web |
| `.github/workflows/datos.yml` | Ejecución diaria + despliegue en Pages |
| rama `historico` | Histórico propio (puntuaciones, novedades) |

## Coste
Repositorio público: GitHub Actions y Pages son gratuitos sin límite de minutos en ejecutores estándar. No hay ningún servicio de pago.

Licencias de terceros: ECharts (Apache 2.0, `docs/vendor/LICENSE-echarts.txt`); mapas de Natural Earth / US Census vía `world-atlas` y `us-atlas` (dominio público / ISC).
