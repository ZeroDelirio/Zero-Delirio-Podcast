# Zero Delirio

Para ejecutar a demanda, revisar cada etapa y elegir destinos, abre el [banco de pruebas](docs/banco-pruebas.md) con `.venv/bin/python -m noticias test-bank`. Para editar voces y personalidades utiliza `.venv/bin/python -m noticias voice-panel`.

## Informativo diario

Sistema local para seleccionar novedades internacionales, contrastar sus afirmaciones y guardar un informe estructurado en SQLite.

## Inicio

Requiere Python 3.11 o posterior, Internet para las fuentes y [Basalt con Qwen4 35B A3B STQ 3.000](docs/basalt.md) en este equipo. También se admite Ollama.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m noticias run
python -m noticias export --output data/ultima.json
```

En Windows se puede activar el entorno con `.venv\Scripts\Activate.ps1`. El servidor de inferencia configurado debe estar iniciado. Cambiar `model.name` en `config.toml` permite usar otro modelo. Para sustituir el motor, implementar el contrato `LocalModel` de `noticias/adapters/llm.py` y registrar el adaptador en `make_model`.

## Fuentes y selección

La recopilación usa los RSS/Atom enumerados en `config.toml`. No realiza búsquedas abiertas en toda la web. Hay feeds generales y especializados de BBC, The Guardian, NPR, DW, France 24, Al Jazeera, OMS y NASA. La cobertura depende de esos medios y es principalmente en inglés.

Los candidatos se reparten entre feeds especializados y medios generales. El modelo asigna importancia y tema. Se admiten sucesos nuevos y avances significativos con fecha reciente y una cita textual de apoyo. Se descartan análisis sin novedad, noticias antiguas y casos sin fecha o cita comprobable. La ventana inicial es de 24 horas. La comprobación de fecha tiene precisión de día y depende de la interpretación del modelo.

Los objetivos de visibilidad de `[quotas]` reservan plazas para economía, ciencia, tecnología, salud y medioambiente cuando hay candidatos recientes que superan `min_importance`. Si faltan candidatos válidos, las plazas se liberan. Se intenta limitar cada tema a `max_per_topic` antes de completar las plazas restantes si faltan alternativas. El máximo total es `max_stories`. Se puede ajustar todo en `config.toml`.

El contraste busca documentos relacionados dentro de los feeds recopilados. El modelo distingue el mismo avance de otros sucesos del mismo tema. Los IDs de `same_event_ids` evitan repetir artículos agrupados en el informe. No se consultan noticias de días anteriores para seleccionar. Sin ese historial no se puede garantizar que un medio no vuelva a presentar como nuevo un avance ya incluido.

## Texto y atribución

Trafilatura extrae el cuerpo de la página con preferencia por precisión. Se eliminan figuras, pies de foto, audio, vídeo, navegación y elementos publicitarios habituales. Si no se obtiene texto suficiente, se conserva el extracto RSS identificado como `feed_excerpt`. La extracción automática puede dejar ruido o perder párrafos. Conviene revisar muestras de cada medio.

El campo `title` es un titular editorial generado en español. `source_title` conserva el titular original para trazabilidad. `source_notes` contiene una afirmación por fuente con su ID, nombre, enlace, tipo y atribución. Los tipos son `fact` (hecho descrito), `statement` (declaración) y `hypothesis` (hipótesis). El resumen integra los matices relevantes con atribución. Son clasificaciones del modelo y pueden contener errores.

## Esquema de salida

- `run` contiene metadatos de la ejecución. `started_at` y `finished_at` son horas de inicio y fin del **proceso**. No describen la duración del suceso.
- `run.status` admite `running`, `ok` y `failed`. `scheduled_day` es la fecha local asignada a una ejecución programada para evitar repetirla. En ejecuciones manuales es null.
- `stories` contiene el informe seleccionado. Cada entrada incluye `id`, `title`, `source_title`, `body`, `body_kind`, `url`, `source`, `publisher`, `published_at` y `collected_at`.
- `event_date` es la fecha del suceso cuando consta. `development_date`, `development_kind` y `development_quote` describen el avance reciente y su cita de apoyo.
- `topic`, `importance` e `importance_reason` describen la selección editorial.
- `summary`, `central_claim`, `source_notes`, `verification` y `verification_reason` contienen el resumen y el contraste.
- `evidence_ids`, `evidence`, `related_sources` y `same_event_ids` permiten rastrear documentos relacionados. `information_origin` y `origin_urls` describen el origen estimado.
- `verification` puede ser `corroborated`, `single_source`, `conflicting` o `insufficient`. Dos medios pueden reproducir el mismo despacho. La corroboración es una estimación documental y requiere revisión humana cuando corresponda.

Los artículos tienen IDs derivados de URL. Las tablas SQLite `runs`, `articles` y `stories` conservan instantáneas de cada ejecución para revisión. Los informes antiguos mantienen sus datos originales y pueden carecer de campos editoriales nuevos.

## Horario

El temporizador systemd de usuario ejecuta el proceso a las 06:00 de Madrid. Necesita el equipo encendido, el gestor de usuario activo y el servidor local disponible. Recupera activaciones perdidas y reintenta fallos a los 15 minutos.

```bash
systemctl --user list-timers noticias-diarias.timer
journalctl --user -u noticias-diarias.service
```

Para instalarlo con el entorno virtual activo, ejecutar `bash scripts/install-systemd.sh`. Para retirarlo, ejecutar `bash scripts/uninstall-systemd.sh`. En Windows se incluyen scripts PowerShell de instalación y retirada que mantienen el programador activo desde el inicio de sesión. También existe `python -m noticias schedule` para mantenerlo en primer plano. No activar dos programadores a la vez.

## Pruebas

```bash
python -m unittest discover -s tests -t . -v
```

La extracción y la cobertura dependen de cada sitio. Revisar las condiciones de uso y derechos de los medios antes de redistribuir textos completos.

## Prioridades editoriales

La sección `[editorial]` de `config.toml` organiza los temas en tres niveles.

- **Diarios** — economía, tecnología y mercados bursátiles.
- **Medios** — ciencia, salud, deporte internacional, acuerdos y asuntos internacionales.
- **Esporádicos** — política nacional, sucesos locales, entretenimiento, medioambiente y tendencias sociales.

Las cuotas de `[quotas]` reservan plazas para noticias elegibles. Los niveles diarios y medios reciben prioridad adicional al ordenar candidatos. Las preferencias de diversidad por tema y medio se aplican antes de completar las plazas restantes. La ausencia de una novedad válida puede dejar una cuota vacía. La política y los conflictos internacionales tienen prioridad media por su alcance global.

## Mercados

La sección superior `markets` de la exportación contiene cierres de índices y variación porcentual frente al cierre de la sesión anterior. Se incluyen fecha de ambas sesiones, moneda cuando está disponible y enlace al proveedor. Los datos se calculan directamente con precios del proveedor, sin estimación del modelo. Los índices se configuran en `[markets]`.

El adaptador inicial usa el endpoint de gráficos de Yahoo Finance, que carece de una garantía de servicio para esta integración. Puede cambiar o limitar el acceso. Los fallos quedan reflejados en el hito de mercados y nunca se sustituyen por valores inventados. Revisar las condiciones del proveedor para usos de redistribución.

## Progreso y tiempos

Con una ejecución activa o terminada, abrir otra terminal desde la raíz y activar el entorno virtual.

```bash
python -m noticias status
python -m noticias status --watch
python -m noticias status --run-id 7
```

El panel muestra el estado, la duración y las cantidades agregadas de cada hito. `--watch` refresca cada dos segundos. Se puede cerrar con Ctrl+C sin detener el proceso principal. Los estados de hito son `pending`, `running`, `ok`, `warning`, `failed` y `skipped`. La duración permite localizar cuellos de botella. Las ejecuciones anteriores a esta versión carecen de hitos.

La extracción de páginas usa hasta `fetch_workers` trabajadores de red. La evaluación del modelo permanece secuencial para evitar competir por la memoria del equipo. Los contadores se actualizan por lotes y se guardan en `run_stages`.

La exportación incluye `stages` y `markets` junto a `run` y `stories`. El panel no necesita que la exportación JSON esté actualizada durante el procesamiento.

## Panel automático

Con `ui.auto_open = true`, cada ejecución del informe o del guion intenta abrir una terminal gráfica con el panel. El panel conserva los tiempos al finalizar hasta pulsar Intro. En equipos sin sesión gráfica o sin terminal compatible, la ejecución continúa y se puede consultar el progreso desde otra terminal.

```bash
python -m noticias status --watch
python -m noticias podcast-status --watch
```

Para desactivar la ventana, usar `--no-panel` antes del comando o cambiar `ui.auto_open` a false. Los servicios systemd de usuario necesitan acceso a la sesión gráfica para abrir la ventana.

## Segundo bloque · Guion del podcast

El bloque toma las noticias y los cierres de mercado del informe guardado en SQLite. El modelo decide entre una mención breve, contexto, debate documentado o hipótesis condicional. Cada intervención identifica al interlocutor y referencia las fuentes utilizadas. Las voces se editan en `config/personajes/voces.toml` y la personalidad editorial en `config/personajes/biblia.md`.

La planificación favorece titulares con una explicación breve. Se reserva más tiempo para noticias que necesitan contexto, posturas documentadas o hipótesis relevantes. El humor inteligente puede surgir de cualquier interlocutor cuando encaje con la noticia.

`podcast.min_brief_fraction` establece la proporción mínima de menciones breves en guiones nuevos. El valor inicial es 0,6 y puede ajustarse. El modelo puntúa el beneficio de ampliar cada noticia y el presupuesto de tiempo se asigna a las de mayor prioridad. Para condensar una noticia concreta se puede añadir `--brief-story ID` al comando `podcast`, incluso varias veces. Al reanudar, los segmentos ya revisados se conservan salvo los indicados expresamente.

El proceso planifica cada segmento, redacta y revisa el texto contra las fuentes. Los debates requieren dos posturas atribuidas con citas literales comprobables. Cuando faltan, se convierten en contexto. La revisión usa el mismo modelo local y puede cometer errores. Tras dos intentos fallidos se conserva una mención atribuida y se registra un aviso. El guion requiere revisión editorial antes de publicarse.

```bash
python -m noticias podcast
python -m noticias podcast --run-id 7
python -m noticias podcast --resume-episode 4
python -m noticias podcast-status --watch
```

La ejecución diaria genera el guion si `podcast.enabled` está activo. Se guarda en la tabla `podcast_runs`. La exportación adicional a `data/podcast.json` y `data/podcast.md` se activa con `podcast.export_latest`. El informe JSON exportado también incluye el último guion correcto asociado a la ejecución. Los guiones anteriores se conservan como revisiones independientes. `--resume-episode` reutiliza segmentos correctos y reintenta los que quedaron como menciones de respaldo.

### Formato

- `segments` contiene una entrada por noticia y un segmento de mercados cuando hay datos.
- Cada segmento incluye `mode`, `planning_reason` y `lines`.
- Cada línea contiene `speaker`, `text`, `kind`, `source_ids` y `stance`.
- `sources` permite resolver los identificadores a documentos y enlaces.
- `research` registra las consultas adicionales y sus resultados.
- `warnings` recoge segmentos con problemas o consultas fallidas.

Las citas se guardan separadas del texto hablado. Los identificadores de interlocutor se leen del documento de perfiles. El guion incluye `spoken_text` para la síntesis local con Ming.

## Audio y publicación

Los archivos finales, el diagnóstico y la recuperación se describen en la [guía de operación](docs/operacion.md). Para publicar mediante WebDAV consulta el [alojamiento desde cero](docs/alojamiento.md).

Ming es el motor local seleccionado. Consulta la [guía de producción](docs/produccion.md) para el panel de voces, el formato del guion, la reanudación y la configuración del RSS. Sin alojamiento público, la publicación queda preparada localmente.

Las pruebas anteriores se conservan como referencia en [comparación de voces](docs/voces-nativas.md).

### Investigación adicional

Cuando el modelo considera necesario añadir contexto, puede formular una consulta pública al índice de noticias GDELT. El adaptador selecciona resultados de los dominios configurados en `research_sources` y extrae texto disponible. Si el índice falla o no ofrece resultados, consulta introducciones de Wikipedia como contexto enciclopédico identificado. La fecha de indexación se guarda como tal y puede diferir de la publicación. Las consultas se limitan con `podcast.max_research_queries`. Si el servicio falla, queda registrado y el guion se limita al material disponible.

### Corroboración del primer bloque

La selección de feeds identifica medios y sus ediciones. El modelo compara documentos sobre el mismo avance y marca `corroborated` cuando cita al menos dos medios editoriales distintos que respaldan la afirmación central. También puede devolver `single_source`, `conflicting` o `insufficient`. La independencia real y el respaldo de cada afirmación dependen del análisis del modelo. La presencia en un medio reconocido demuestra que ese medio publicó la información. Una declaración oficial atribuida puede informarse con una sola fuente, manteniendo visible su carácter y sus límites.
# Informe del bloque de recopilación

Consulta [el informe del bloque 01](docs/bloque-01-recopilacion.md) para ver el flujo, los feeds configurados, los criterios de contraste y las limitaciones.


## Criterios editoriales del episodio

Consulta [los criterios de locución, mercados y despedida](docs/criterios-editoriales.md) y [el análisis del episodio 20](docs/analisis-episodio-20.md).

Para editar y escuchar voces de Ming consulta el [laboratorio local](docs/laboratorio-ming.md).
