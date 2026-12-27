# Producción automática de Zero Delirio

## Flujo diario

El temporizador de usuario inicia el trabajo a las 06:00, hora de Madrid. La aplicación recopila y contrasta noticias, guarda el informe en SQLite, genera y revisa el guion con el modelo local y sintetiza el audio con Ming. El controlador ordena las etapas y registra sus hitos. La publicación se realiza en los destinos configurados cuando el audio está terminado.

Para revisar cada etapa y elegir destinos, abre el [banco de pruebas](banco-pruebas.md). Consulta también la [guía de operación](operacion.md) y el [alojamiento WebDAV](alojamiento.md).

```bash
.venv/bin/python -m noticias status --watch
.venv/bin/python -m noticias test-bank
.venv/bin/python -m noticias produce --run-id 7
```

El último comando reanuda la producción de un informe guardado y puede publicar según la configuración. El equipo y los servicios locales deben estar disponibles.

## Ming y voces

Ming diseña una voz sintética a partir de la descripción de cada personaje mediante FREEFORM. Los turnos posteriores emplean MULTILINGUAL con el audio generado y su transcripción para mantener el timbre. Por tanto, las referencias se generan inicialmente desde los perfiles, y después se reutilizan para cada voz. Cambiar la descripción o el texto de referencia hace que se regenere cuando se necesite.

Las personalidades editoriales y las descripciones sonoras se editan en `config/personajes/voces.toml`, también desde el panel local

```bash
.venv/bin/python -m noticias voice-panel
```

El panel permite escuchar una voz guardada o probar un diálogo sin modificar el episodio publicado. El [repositorio de Ming](https://github.com/inclusionAI/Ming-3.0-tts) documenta la API y sus ejemplos.

## Guion

El JSON de versión 3 incluye `episode_title`, `presentation`, `farewell` y `segments`. Cada segmento identifica la noticia con `story_id`. La transición, cuando existe, figura al principio del segmento entrante antes de `lines`. Cada línea contiene `speaker`, `text`, `spoken_text`, `kind`, `source_ids` y `stance`. El diccionario `sources` permite resolver las referencias. Las fuentes permanecen como metadatos y solo se nombran en la locución cuando la atribución resulta necesaria.

La preparación convierte números, porcentajes, euros y fechas ISO a texto hablado. Para comparar la lectura real de los separadores

```bash
.venv/bin/python scripts/check-number-reading.py
```

La prueba usa Ming y el verificador local, y elimina sus archivos temporales al terminar.

## Audio y recuperación

El verificador local transcribe referencias y turnos con faster-whisper y compara las palabras esperadas. También mide energía, actividad y velocidad. Reintenta hasta los límites configurados. Si se agotan, detiene la producción antes de publicar. El montaje ajusta niveles y normaliza la mezcla. La naturalidad y el timbre requieren escucha humana.

Durante la síntesis, las pistas y los puntos de control se guardan en `data/work/`. Tras completar la producción en modo compacto se retira la carpeta temporal propia y quedan el MP3, el diálogo JSON y las notas TXT en `data/episodes/`. En caso de fallo se conservan los temporales para reintentar. SQLite mantiene el historial y el estado de publicación. El motor local libera su modelo antes de cargar Ming cuando `audio.release_model` está activo.

## Publicación

El proveedor inicial `local` prepara el RSS y los MP3 en `data/public`. Sin una URL pública, el RSS no se publica en iVoox. Para automatizar la distribución, sigue la [guía de alojamiento](alojamiento.md). El alta inicial del feed se realiza en iVoox Podcasters.

## Instalación

La instalación probada utiliza Linux, Python 3.11, uv, Git y una GPU NVIDIA compatible con CUDA 12.8.

```bash
./scripts/install-ming.sh
./scripts/install-audio-quality.sh
.venv/bin/python -m unittest discover -s tests -v
```

Los entornos de Ming y del verificador se mantienen separados del entorno principal.

Las personalidades editoriales se editan en `config/personajes/biblia.md`. El TOML contiene las voces para Ming.
