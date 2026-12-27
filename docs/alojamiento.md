# Alojar Zero Delirio con WebDAV

## Opción gratuita para empezar

[Onyvo](https://onyvo.eu/) anuncia un plan gratuito con WebDAV, HTTPS y subdominio propio. Su límite anunciado es de 100 MB. Es una opción de prueba. A 320 kb/s, diez minutos de audio ocupan aproximadamente 24 MB. Cuatro episodios de esa duración casi agotarían el espacio. El proyecto no elimina automáticamente episodios publicados, porque el RSS debe conservar sus enlaces.

La documentación indica el acceso WebDAV `https://onyvo.eu/dav.php/` con las credenciales de la cuenta. Las condiciones pueden cambiar. No se ha probado una cuenta real ni confirmado la correspondencia entre la raíz WebDAV y el subdominio asignado. [Documentación del proveedor](https://www.onyvo.eu/index.html).

## Desde cero

1. Entra en [Onyvo](https://onyvo.eu/) y crea la cuenta desde su opción de registro. El proveedor indica que el registro puede llevar a SMBPos.
2. Anota el subdominio asignado, por ejemplo `https://zerodeliriopodcast-53b9a9.onyvo.eu/`. Anota también el usuario, la contraseña y la URL WebDAV que te facilite el proveedor. No escribas esas credenciales en este documento ni en el repositorio.
3. En el gestor de archivos, sube un pequeño archivo de prueba. Comprueba que se abre desde el subdominio público. Localiza la carpeta correspondiente en WebDAV con la dirección que indique el proveedor. Si la raíz WebDAV no corresponde a la raíz del sitio, usa la ruta de escritura correcta de ese sitio.
4. Edita `config.toml` con las direcciones reales. El siguiente ejemplo usa valores ilustrativos.

```toml
[publishing]
provider = "webdav"
directory = "data/public-ivoox"
public_base_url = "https://zerodelirio.onyvo.eu"
webdav_url = "https://onyvo.eu/dav.php"
preserve_remote_feed = true
allow_new_feed = true
title = "Zero Delirio"
description = "Informativo diario de noticias internacionales."
language = "es"
author = "Zero Delirio"
image_url = ""
```

5. Configura las credenciales del servicio de usuario. Crea y edita el archivo de entorno con estos comandos

```bash
mkdir -p ~/.config/zero-delirio
touch ~/.config/zero-delirio/publishing.env
chmod 600 ~/.config/zero-delirio/publishing.env
nano ~/.config/zero-delirio/publishing.env
```

Introduce tus valores en el editor

```text
PODCAST_WEBDAV_USER=tu_usuario
PODCAST_WEBDAV_PASSWORD=tu_contraseña
```

Si ya instalaste el servicio mediante `scripts/install-systemd.sh`, abre su configuración adicional

```bash
systemctl --user edit noticias-diarias.service
```

Añade estas líneas y guarda

```ini
[Service]
EnvironmentFile=%h/.config/zero-delirio/publishing.env
```

Después ejecuta `systemctl --user daemon-reload`. Las credenciales se cargarán al iniciar el servicio. No las incluyas en el TOML ni las compartas en el chat. Para una prueba manual puedes cargarlas en la sesión de terminal que ejecutará la publicación.
6. Elige una ejecución terminada. La carpeta nueva del ejemplo mantiene separado el historial de este destino. El adaptador puede subir todos los episodios presentes en la carpeta local del destino. Para una prueba manual, introduce las credenciales en la terminal y sustituye `ID` por el identificador de ejecución. La orden publica en el destino configurado.

```bash
read -r -p "Usuario Onyvo: " PODCAST_WEBDAV_USER
read -r -s -p "Contraseña Onyvo: " PODCAST_WEBDAV_PASSWORD
printf '\n'
export PODCAST_WEBDAV_USER PODCAST_WEBDAV_PASSWORD
.venv/bin/python -m noticias produce --run-id ID
unset PODCAST_WEBDAV_USER PODCAST_WEBDAV_PASSWORD
```

7. Comprueba en una ventana sin sesión que `https://zerodelirio.onyvo.eu/feed.xml` contiene RSS y que las URL de los elementos `enclosure` descargan MP3. Si la subida o la lectura falla, revisa el resultado del destino y el diagnóstico. La URL pública y la de escritura deben referirse a la misma carpeta.
8. En [iVoox Podcasters](https://podcasters.ivoox.com/), crea un programa mediante «¿Ya tienes un programa?», introduce la URL pública del RSS y pulsa «Comprobar». Completa los datos y la carátula. Para conservar Onyvo como alojamiento, elige «Ahora no» cuando iVoox ofrezca alojarlo. [Guía oficial de importación](https://ivooxpodcasters.zendesk.com/hc/es-es/articles/4407308523665-Importar-podcast-usando-un-feed-RSS).

El banco de pruebas solo publica si seleccionas el destino. Para un destino WebDAV del banco debe existir un RSS remoto legible. La prueba se añade al feed público y puede aparecer en iVoox. El adaptador conserva los elementos remotos existentes. Evita publicar simultáneamente al mismo feed desde dos procesos.

## Opción GitHub Pages

GitHub Pages sirve el contenido de `data/public` por HTTPS sin coste y sin límite de subida relevante para este proyecto: el workflow `pages.yml` publica como raíz del sitio ese directorio, de modo que la URL pública solo expone el `feed.xml` y los MP3 (la carpeta `items/` de metadatos queda excluida por `.gitignore` y nunca llega al sitio). Cada episodio ocupa unos 16 MB a 320 kb/s; el repositorio admitiría decenas de episodios antes de rozar los límites anunciados por GitHub, pero conviene revisar el tamaño total con `du -sh data/public` de vez en cuando.

1. En la configuración del repositorio en GitHub, activa Pages con la fuente «GitHub Actions» (el despliegue lo hace `pages.yml` en cada empuje a `main`). La URL base queda `https://zerodelirio.github.io/Zero-Delirio-Podcast/`, que coincide con la raíz del sitio publicado.
2. Configura `config.toml`:

```toml
[publishing]
provider = "github-pages"
directory = "data/public"
public_base_url = "https://zerodelirio.github.io/Zero-Delirio-Podcast"
title = "Zero Delirio"
description = "Informativo diario de noticias internacionales."
language = "es"
author = "Zero Delirio"
image_url = ""
```

3. La producción con `provider = "github-pages"` no ejecuta git. El adaptador deja los MP3, el feed y los metadatos en `data/public` y devuelve el estado `prepared`. Los MP3 se siguen del repositorio; `data/public/items/` queda excluido por `.gitignore`, por lo que los metadatos no se publican en el sitio ni viajan al empuje.
4. Para subir los cambios, genera primero el episodio y luego ejecuta el script preparado para ello:

```bash
.venv/bin/python -m noticias produce --run-id ID
scripts/publish-github-pages.sh
```

El script hace `git add data/public`, confirma y empuja a la rama indicada por `PAGES_BRANCH` (por defecto `main`). Si defines `GITHUB_TOKEN` en el entorno, lo usa para la autenticación; si no, emplea las credenciales ya configuradas en git. No guardes nunca el token en el repositorio, en `.git/config` ni en el chat. `PAGES_OWNER` y `PAGES_REPO` permiten apuntar a otro repositorio.

Tras un empuje con cambios nuevos, el script consulta el feed remoto indicado por `public_base_url` y compara el número de `<item>` con el del `feed.xml` local. Si no coinciden tras unos cinco minutos, termina con error y recuerda revisar la ejecución de `pages.yml` en GitHub Actions; el despliegue Pages puede tardar uno o dos minutos.

Para regenerar el feed sin publicar nada, a partir de los registros JSON de `data/public/items/`, ejecuta `python3 scripts/rebuild-feed.py`. Reproduce exactamente la lógica del adaptador (identificadores de episodio y revisiones) y sobrescribe `data/public/feed.xml` de forma atómica.

Limitación conocida: GitHub Pages sirve los `.mp3` con `Content-Type: audio/mp3`, mientras el feed declara `type="audio/mpeg"` según la convención RSS. Los clientes de podcasts aceptan ambos y detectan el contenido por sí mismos, pero algunos validadores estrictos pueden señalar la diferencia.

5. Comprueba en una ventana sin sesión que `https://zerodelirio.github.io/Zero-Delirio-Podcast/feed.xml` contiene RSS y que cada `enclosure` apunta a una URL HTTPS que descarga su MP3. El primer despliegue puede tardar uno o dos minutos en estar disponible.

Nota sobre la migración de URL: al publicar `data/public` como raíz del sitio, el feed pasa de `.../Zero-Delirio-Podcast/data/public/feed.xml` a `.../Zero-Delirio-Podcast/feed.xml` y los MP3 se sirven desde la raíz. Las URLs anteriores dejan de responder tras el despliegue. Si el feed ya está dado de alta en iVoox Podcasters, actualiza allí la URL del feed; los clientes que ya hayan descargado el feed la refrescarán en la siguiente actualización.

## Capacidad

Al alcanzar la cuota, amplía el espacio o migra a otro alojamiento y conserva las URL antiguas mientras sigan apareciendo en el RSS. Una propuesta posterior es añadir alertas de cuota y un archivo histórico en otro alojamiento. La disponibilidad de WebDAV y las condiciones del plan dependen del proveedor.
