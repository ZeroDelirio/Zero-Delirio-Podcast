# Zero Delirio · Banco de pruebas

## Abrir el banco

Desde la carpeta del proyecto

```bash
.venv/bin/python -m noticias test-bank
```

El navegador abre el panel local. También puedes visitar http://127.0.0.1:8766/ si no se abre automáticamente. Para usar otro puerto añade `--port 8767`. Con `--no-browser` se inicia sin abrir el navegador.

Pulsa **Nueva sesión**. El banco se detiene antes de cada etapa. **Ejecutar etapa** procesa el siguiente hito y muestra su resultado al terminar. Puedes seleccionar hitos anteriores y consultar sus datos completos en JSON. En audio aparecen el reproductor y el documento de notas.

**Omitir etapa** salta el hito. Si la etapa es imprescindible para continuar, la sesión termina y conserva los resultados anteriores. Omitir mercados o extracción permite continuar con los datos disponibles. Omitir guion o audio impide producir el episodio. **Continuar automáticamente** ejecuta las etapas restantes hasta llegar a publicación. **Detener al próximo hito** deja terminar la etapa en curso.

Las sesiones y sus resultados se guardan en `data/test-bank/`. El banco utiliza su propia base de datos, pistas y directorios de publicación local. No cambia la hora del temporizador ni la base de producción. Mantén el servidor del banco abierto mientras avanzas. Tras cerrarlo, los resultados permanecen consultables y una sesión interrumpida debe iniciarse de nuevo. Evita ejecutar síntesis simultáneas con el proceso diario si ambos usan la misma GPU.

Para lanzar el flujo completo de producción inmediatamente, con sus destinos habituales

```bash
.venv/bin/python -m noticias run
```

Este comando puede publicar según la configuración. Para revisar antes de publicar, usa el banco.

## Destinos

En publicación se muestran los destinos configurados. Selecciona solo los que quieras utilizar y pulsa **Ejecutar etapa**. Los destinos externos aparecen desmarcados. Cada destino registra su resultado de manera independiente.

La configuración sencilla de `[publishing]` sigue funcionando como destino `principal`. Para varios destinos añade entradas como estas y conserva la configuración común de `[publishing]`

```toml
[[publishing.targets]]
name = "local"
provider = "local"
directory = "data/public-local"
public_base_url = ""

[[publishing.targets]]
name = "alojamiento"
provider = "webdav"
directory = "data/public-alojamiento"
public_base_url = "https://audio.example.org/zero"
webdav_url = "https://audio.example.org/zero"
credential_prefix = "PODCAST_ALOJAMIENTO"
```

Las credenciales del segundo ejemplo se leen de `PODCAST_ALOJAMIENTO_USER` y `PODCAST_ALOJAMIENTO_PASSWORD` en el entorno. Cada servidor WebDAV necesita su propia URL pública y de escritura. Los valores del ejemplo son ilustrativos.

En el banco, una publicación WebDAV requiere un RSS remoto existente y legible. Se conservan sus episodios al añadir el nuevo, que recibe un identificador y nombre de archivo propios de la prueba. Si no puede leerse el RSS, se cancela ese destino antes de subir archivos. Una prueba enviada a un servidor real puede aparecer en su programa público. Evita publicar simultáneamente desde el banco y el proceso diario sobre el mismo feed.

Para iVoox, registra el RSS público del alojamiento y conserva el alojamiento externo. Los destinos WebDAV publican archivos y RSS en el servidor configurado. No se ha implementado subida directa a las cuentas de iVoox, Spotify, Apple Podcasts o YouTube. Consulta la [guía de iVoox](https://ivooxpodcasters.zendesk.com/hc/es-es/articles/4407308523665-Importar-podcast-usando-un-feed-RSS).

## Voces y personajes

```bash
.venv/bin/python -m noticias voice-panel
```

Abre **Personalidad y voz**, despliega un personaje y modifica su nombre, personalidad editorial, descripción sonora y texto de referencia. Guarda el personaje y usa **Escuchar una voz guardada** para generar una muestra. Cambiar la descripción o el texto de referencia hace que Ming regenere la referencia al utilizarla. La descripción sonora está en inglés para orientar a Ming. El archivo editable es `config/personajes/voces.toml`. Las personalidades se aplican al redactar guiones nuevos.

## Títulos y Reuters

La evaluación incluye una puntuación de singularidad independiente de la importancia. Si existe un suceso suficientemente singular y contrastable, se intenta reservarle una plaza. El título busca una o dos noticias singulares y compara su redacción con títulos de episodios anteriores. El límite sigue siendo de 19 palabras. `podcast.singular_threshold` y `podcast.title_history_episodes` permiten ajustar el criterio.

Reuters se descubre mediante un RSS de Google News limitado a Reuters. Se comprueba el dominio de la fuente y se intenta resolver el enlace original. Si no se consigue, se conserva el enlace de Google y se identifica el contenido como metadatos de descubrimiento. En ese caso solo se dispone del titular y la fecha del índice, que pueden ser insuficientes para contrastar la noticia. La entrega oficial por RSS de Reuters está disponible para clientes de Reuters Connect según su [documentación](https://liaison.thomsonreuters.com/page/rss-feeds-tech-notes). La disponibilidad y los derechos de uso del contenido dependen del proveedor y del uso previsto.

Las personalidades editoriales se editan en `config/personajes/biblia.md`. El TOML contiene las voces para Ming.
