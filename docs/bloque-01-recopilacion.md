# Zero Delirio · Bloque 01 · Recopilación y selección

Este informe describe el comportamiento del código y la configuración del proyecto. La disponibilidad de cada servicio externo puede variar. No se ha ejecutado una recopilación nueva para elaborar este informe.

## Alcance

El bloque recibe noticias de feeds RSS/Atom y cierres de índices de Yahoo Finance. Produce un informe estructurado en SQLite que consume el bloque de guion. Basalt evalúa y contrasta el material recopilado. El modelo no navega libremente por Internet durante esta fase.

## Recorrido

1. **Recopilación.** Lee los feeds configurados en `config.toml`, extrae título, enlace, fecha de publicación y texto disponible. Normaliza las URL y deduplica por identificador derivado de la URL. Descarta publicaciones fuera de las últimas 24 horas o con fecha futura.
2. **Mercados.** Consulta por separado los cierres diarios de cinco índices. Compara los dos últimos cierres completos disponibles y calcula la variación porcentual. Registra la fecha de sesión. Si falla un índice, continúa con los demás.
3. **Preselección.** Limita el conjunto a 120 candidatos. Reserva aproximadamente la mitad para alternar temas especializados y distribuye el resto entre medios. No equivale todavía a una selección editorial.
4. **Extracción.** Intenta recuperar el artículo original con seis trabajadores. Trafilatura y filtros HTML reducen publicidad, navegación, pies de foto y elementos multimedia. Guarda texto de hasta 40.000 caracteres cuando la extracción resulta suficiente. Si falla, puede quedar solo el extracto RSS.
5. **Evaluación.** Qwen4 mediante Basalt asigna importancia y singularidad de 0 a 100, tema, tipo de novedad y fecha. Se exige una cita textual de al menos 12 caracteres presente en el material y una fecha compatible con la ventana de actualidad. Una guerra en curso necesita un avance identificable.
6. **Contraste y selección.** Busca artículos relacionados mediante coincidencia de palabras y diversidad de medios. El modelo distingue el mismo suceso de otros sucesos próximos, redacta título y resumen y atribuye notas a fuentes. Valida identificadores y estados. Para marcar corroboración exige al menos dos medios distintos citados y evita contar metadatos de descubrimiento como artículo independiente.
7. **Diversidad y duplicados.** Aplica cuotas y bonificaciones por nivel editorial, límites ordinarios por tema y medio, y puede reservar una plaza para una noticia singular. Tras seleccionar, agrupa titulares iguales compatibles y pide al modelo comparar sucesos equivalentes. Conserva las fuentes asociadas. Al completar plazas pueden flexibilizarse los límites de diversidad.
8. **Persistencia.** Guarda artículos, noticias seleccionadas, fuentes y cierres en SQLite. El panel registra hitos y tiempos. Los errores relevantes generan un diagnóstico junto a la base de datos. El guion y el audio son etapas posteriores.

## Fuentes configuradas

Hay **26 feeds** configurados. La columna temática orienta la preselección y puede cambiar tras la evaluación del modelo.

| Feed | Medio | Tema inicial | Acceso |
|---|---|---|---|
| [Reuters vía Google News](https://news.google.com/rss/search?q=site%3Areuters.com+when%3A1d&hl=en-US&gl=US&ceid=US%3Aen) | Reuters | general | Descubrimiento indirecto |
| [BBC World](https://feeds.bbci.co.uk/news/world/rss.xml) | BBC | general | RSS del medio |
| [The Guardian World](https://www.theguardian.com/world/rss) | The Guardian | general | RSS del medio |
| [France 24](https://www.france24.com/en/rss) | France 24 | general | RSS del medio |
| [DW World](https://rss.dw.com/rdf/rss-en-world) | Deutsche Welle | general | RSS del medio |
| [NPR World](https://feeds.npr.org/1004/rss.xml) | NPR | general | RSS del medio |
| [Al Jazeera](https://www.aljazeera.com/xml/rss/all.xml) | Al Jazeera | general | RSS del medio |
| [BBC Science](https://feeds.bbci.co.uk/news/science_and_environment/rss.xml) | BBC | science | RSS del medio |
| [BBC Health](https://feeds.bbci.co.uk/news/health/rss.xml) | BBC | health | RSS del medio |
| [BBC Technology](https://feeds.bbci.co.uk/news/technology/rss.xml) | BBC | technology | RSS del medio |
| [BBC Business](https://feeds.bbci.co.uk/news/business/rss.xml) | BBC | economy | RSS del medio |
| [Guardian Science](https://www.theguardian.com/science/rss) | The Guardian | science | RSS del medio |
| [Guardian Environment](https://www.theguardian.com/environment/rss) | The Guardian | environment | RSS del medio |
| [Guardian Technology](https://www.theguardian.com/technology/rss) | The Guardian | technology | RSS del medio |
| [Guardian Business](https://www.theguardian.com/business/rss) | The Guardian | economy | RSS del medio |
| [Guardian Health](https://www.theguardian.com/society/health/rss) | The Guardian | health | RSS del medio |
| [WHO News](https://www.who.int/rss-feeds/news-english.xml) | WHO | health | RSS del medio |
| [NASA News](https://www.nasa.gov/rss/dyn/breaking_news.rss) | NASA | science | RSS del medio |
| [NPR Science](https://feeds.npr.org/1007/rss.xml) | NPR | science | RSS del medio |
| [NPR Health](https://feeds.npr.org/1008/rss.xml) | NPR | health | RSS del medio |
| [NPR Technology](https://feeds.npr.org/1019/rss.xml) | NPR | technology | RSS del medio |
| [NPR Business](https://feeds.npr.org/1006/rss.xml) | NPR | economy | RSS del medio |
| [BBC Sport](https://feeds.bbci.co.uk/sport/rss.xml) | BBC | international_sports | RSS del medio |
| [MARCA](https://www.marca.com/rss/googlenews/portada.xml) | MARCA | international_sports | RSS del medio |
| [Guardian Sport](https://www.theguardian.com/sport/rss) | The Guardian | international_sports | RSS del medio |
| [Guardian Markets](https://www.theguardian.com/business/stock-markets/rss) | The Guardian | markets | RSS del medio |

Reuters se descubre mediante Google News. Si no se resuelve el artículo original, se conserva el titular como metadato indirecto y se requiere evidencia documental adicional para seleccionarlo. La entrega oficial de Reuters por RSS puede requerir una cuenta de cliente de Reuters Connect.

WHO y NASA son organismos primarios. BBC, The Guardian y NPR tienen varias ediciones agrupadas bajo el mismo medio. MARCA y los feeds deportivos pueden incluir deportes de ámbito nacional. La evaluación decide si el suceso es pertinente para el informativo internacional.

Los índices configurados son S&P 500, Nasdaq Composite, Euro Stoxx 50, IBEX 35 y Nikkei 225. El adaptador consulta el servicio chart de Yahoo Finance. Los datos pueden retrasarse o no estar disponibles. Se rechazan cierres con más de siete días de antigüedad.

## Parámetros operativos

| Parámetro | Valor |
|---|---|
| Ventana de publicación | 24 horas |
| Entradas máximas por feed | 35 |
| Candidatos máximos | 120 |
| Noticias finales máximas | 15 |
| Umbral ordinario de importancia | 55/100 |
| Umbral de cuotas | 35/100 |
| Límite ordinario por tema / medio | 3 / 2 |
| Artículos relacionados por candidato | hasta 5 |
| Trabajadores de extracción | 6 |
| Tiempo máximo de petición de feed o artículo | 20 s |
| Modelo | Basalt, qwen4-35b-stq3 |
| Contexto del modelo | 32.768 tokens |
| Tiempo máximo por llamada al modelo | 300 s |

Las cuotas reservan hasta dos noticias de economía y una de tecnología, mercados, ciencia, salud, deporte internacional y acuerdos internacionales, siempre que haya candidatos elegibles.

## Cuando la selección queda vacía

Si no se ha intentado ningún contraste y hay avances recientes en la banda de cuotas (35–54 puntos), el modelo general revisa una sola vez su impacto, hasta el límite de plazas del episodio. La revisión usa el artículo y la cita validada. Mantiene tema, novedad y fecha. No recibe la puntuación inicial ni el mínimo de selección. Para pasar a contraste debe alcanzar el umbral ordinario de 55. El diagnóstico conserva ambas puntuaciones. Si se intentaron contrastes y todos fallaron, la ejecución informa del error.

Sin noticias elegibles se guarda el informe con un aviso. Si hay variaciones bursátiles que superan el umbral configurado, puede generarse el bloque de mercados. En otro caso se omiten guion, audio y publicación. La ejecución diaria queda completada sin episodio y no se intenta reanudar una producción sin guion. La falta total de datos de entrada sigue siendo un error.

## Estados de contraste

- **corroborated**: el modelo identifica respaldo de dos medios distintos y pasa las comprobaciones estructurales.
- **single_source**: una fuente respalda el suceso.
- **conflicting**: existen discrepancias relevantes.
- **insufficient**: falta evidencia suficiente.

Un medio reconocido no garantiza la veracidad. Dos medios pueden reproducir el mismo cable o comunicado. La independencia y la relación entre afirmaciones y evidencias dependen parcialmente del juicio del modelo. La selección puede incluir noticias de una sola fuente o con discrepancias. Revisar `verification`, `verification_reason`, `source_notes` y los enlaces antes de publicar afirmaciones sensibles.

## Límites y propuestas

- **Cobertura.** Los feeds se concentran en medios anglófonos y europeos o estadounidenses. Faltan fuentes regionales directas de América Latina, Asia y África. Añadir medios locales y medir la diversidad por región mejoraría la cobertura.
- **Disponibilidad.** Una entrada configurada puede fallar por cambios de RSS, restricciones del sitio o errores de red. La extracción no recupera todos los cuerpos. Conviene registrar métricas de éxito por fuente y alertar ante fallos persistentes.
- **Contraste.** La corroboración automatizada puede confundir republicaciones con información independiente. Conviene medir falsos positivos con una muestra revisada manualmente.
- **Rendimiento.** La evaluación llama al modelo por candidato y el contraste puede añadir llamadas. Medir duración y coste por etapa antes de aumentar el límite de candidatos.
- **Duplicados.** La agrupación semántica puede fallar o reducir el total tras seleccionar. Conviene medir duplicados residuales y comprobar las cuotas después de agrupar.

## Consultar el resultado

```bash
.venv/bin/python -m noticias status --watch
.venv/bin/python -m noticias export --run-id 21
```

Sustituye 21 por el identificador de ejecución. La exportación contiene las noticias, artículos, fechas, estados y procedencia. El informe de diagnóstico se guarda en `data/diagnostics/run-ID.md` cuando falla una etapa. La configuración de fuentes y límites está en `config.toml`.
