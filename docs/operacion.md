# Operación de Zero Delirio

## Entregables y estado

Con `audio.compact_outputs = true`, cada producción nueva deja tres archivos en `data/episodes/run-ID-episode-ID/`, con el mismo título y extensiones MP3, JSON y TXT. El JSON contiene el diálogo y sus identificadores de fuente. El TXT amplía los hechos con contexto, relevancia y referencias numeradas.

Los datos editoriales y el estado de publicación permanecen en SQLite para conservar el historial y reanudar sin duplicar subidas. El RSS y los MP3 de distribución se mantienen en el directorio de cada destino. Son necesarios para que el feed siga funcionando.

La retención de episodios publicados es indefinida: cada ejecución añade al feed un elemento nuevo con GUID propio (`urn:noticias:episode:ID-de-ejecución`) y conserva todos los anteriores. El MP3 se nombra con el título del episodio; si otro episodio ya publicó el mismo título, el archivo se distingue con el sufijo « - ID-de-ejecución» para no sobrescribirlo. Los metadatos de cada episodio viven en `data/public/items/EJECUCIÓN-EPISODIO.json` y son la fuente autoritativa para regenerar el feed con `scripts/rebuild-feed.py`; si un mismo episodio se publica en dos revisiones, el feed conserva la mayor y la anterior deja de aparecer.

El trabajo temporal de síntesis se guarda en `data/work/` mientras se ejecuta. Tras finalizar el audio y guardar su estado se elimina la carpeta temporal propia de esa ejecución. Si falla la síntesis, se conserva para reintentar. No se borran automáticamente ejecuciones antiguas ni archivos de prueba previos. La exportación adicional de `data/podcast.json` y Markdown está desactivada mediante `podcast.export_latest`.

## Diagnóstico

Si falla una etapa se genera `data/diagnostics/run-ID.md` junto a la base de datos. Incluye hitos, duración mediante sus fechas, resultados y feedback registrado, además de la traza técnica. Los eventos se limitan a los 200 más recientes. Un fallo de publicación por destino también genera un diagnóstico. Consulta primero la etapa indicada y su último feedback. El panel de hitos sigue disponible durante la ejecución.

## Locución y edición

Ming diseña cada voz sintética desde su descripción en la primera generación. Los turnos posteriores usan la referencia generada y su transcripción para mantener el timbre. Puedes modificar la descripción en el panel de voces. La referencia se regenera al cambiarla.

La preparación de locución reconoce agrupaciones como 7,000 y 7.000 como siete mil. También admite 1,234.56 y 1.234,56 como decimales. Una cifra como 1,234 es ambigua entre convenciones. Se interpreta como millares salvo cuando empieza por cero. Conviene revisar cifras ambiguas en fuentes especializadas.

La selección compara los sucesos finales y conserva las fuentes agrupadas. El guion menciona medios cuando hay controversias, diferencias relevantes o atribuciones necesarias. En deportes internacionales se solicita la ciudad documentada y, cuando la competición es poco conocida, la disciplina. Si la fuente no indica la ciudad, no se inventa.

## Fuentes

MARCA se incorpora mediante su RSS de portada. Reuters se descubre mediante Google News. Si no se recupera el artículo original, el titular indirecto requiere corroboración documental adicional para entrar. En la ejecución 9 hubo 35 entradas Reuters de descubrimiento y ninguna fue noticia principal. La alternativa oficial de entrega RSS de Reuters requiere acceso de cliente a [Reuters Connect](https://liaison.thomsonreuters.com/page/rss-feeds-tech-notes).

## Orden y personajes

El orden editorial es Europa, Norteamérica (Canadá, Estados Unidos y México),
Centroamérica, Caribe y Sudamérica, Asia, ciencia y tecnología, economía y mercados,
otras noticias y, al cierre, las curiosidades. África y Oceanía se incluyen en otras
noticias. La clasificación regional la realiza el modelo y puede requerir revisión.

Las voces se configuran en `config/personajes/voces.toml`. La biblia editorial está
en `config/personajes/biblia.md`. Consulta el README de esa carpeta para mantener
la correspondencia de nombres. Las notas TXT comienzan directamente con la primera
noticia y enumeran los medios sin enlaces. Los enlaces permanecen en el JSON.

## Indicaciones de locución

Cada intervención puede incluir `delivery` con una etiqueta paralingüística de Ming
y `emotion` con un valor de su control emocional. Ambos son opcionales. El texto
editorial permanece separado de las etiquetas y el verificador compara las palabras
habladas. Ming recibe la etiqueta en línea y usa la tarea EMOTION cuando se indica
una emoción. El generador reserva estos recursos para reacciones pertinentes.

Los dialectos explícitos de Ming son cantonés y sichuanés. Para español se mantiene
la descripción acústica del personaje. La eficacia de los controles emocionales
en español requiere escucha humana.

## Revisión y recuperación

La redacción y su revisión deben conservar el actor exacto de cada acción, la
unidad, el periodo y el alcance de las cifras. Las inferencias se presentan
como interpretaciones y las versiones discrepantes se atribuyen a cada fuente.
Si falla la revisión, el guion usa una mención conservadora atribuida y registra
el aviso para revisión humana.

El verificador equipara «medioambiente» y «medio ambiente». Si un turno no supera
la calidad tras los reintentos, Ming continúa con los demás y registra los
turnos pendientes en `failed.json` dentro del trabajo temporal. La producción
no publica un episodio incompleto. Al reanudar, reutiliza los turnos aceptados.
Las advertencias de SDPA, torchaudio o caché de Transformers por sí solas no
identifican la causa de un rechazo de calidad.
