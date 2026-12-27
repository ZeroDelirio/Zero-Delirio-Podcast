# Alojar Zero Delirio con WebDAV

## Opción gratuita para empezar

[Onyvo](https://onyvo.eu/) anuncia un plan gratuito con WebDAV, HTTPS y subdominio propio. Su límite anunciado es de 100 MB. Es una opción de prueba. A 320 kb/s, diez minutos de audio ocupan aproximadamente 24 MB. Cuatro episodios de esa duración casi agotarían el espacio. El proyecto no elimina automáticamente episodios publicados, porque el RSS debe conservar sus enlaces.

La documentación indica el acceso WebDAV `https://onyvo.eu/dav.php/` con las credenciales de la cuenta. Las condiciones pueden cambiar. No se ha probado una cuenta real ni confirmado la correspondencia entre la raíz WebDAV y el subdominio asignado. [Documentación del proveedor](https://www.onyvo.eu/index.html).

## Desde cero

1. Entra en [Onyvo](https://onyvo.eu/) y crea la cuenta desde su opción de registro. El proveedor indica que el registro puede llevar a SMBPos.
2. Anota el subdominio asignado, por ejemplo `https://zerodeliriopodcast-53b9a9.onyvo.eu/`.
Username: zerodeliriopodcast-53b9a9
Password: Aa1!aa122b1e91da
Sign-in URL: https://onyvo.eu/login.php
WebDAV URL: https://onyvo.eu/dav.php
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

## Capacidad

Al alcanzar la cuota, amplía el espacio o migra a otro alojamiento y conserva las URL antiguas mientras sigan apareciendo en el RSS. Una propuesta posterior es añadir alertas de cuota y un archivo histórico en otro alojamiento. La disponibilidad de WebDAV y las condiciones del plan dependen del proveedor.
