# Basalt en Zero Delirio

El motor de texto usa [Basalt v0.11.0 para Linux x64](https://github.com/jesdga95/basalt/releases/tag/v0.11.0) en `~/.local/opt/basalt-v0.11.0-linux-x64`, con su entorno creado mediante `uv sync --frozen`. El subdirectorio cuda contiene copias locales de libcublas, libcublasLt, libcudart y libnvJitLink de CUDA 13 procedentes de Ollama. El servidor funciona independientemente del servicio de Ollama. En models se conserva como alternativa [Gemma-4-12B-it-F8.basalt](https://huggingface.co/jesdga/Gemma-4-Basalt/blob/7e2073bb9cfd8e5cc94765656d95c03668c3b676/Gemma-4-12B-it-F8.basalt), con SHA-256 verificado d6d9f4bcf403670d2de631fb151ddc48d4d4dc3308c34c98248938675188d2b8.

El servicio de usuario escucha solo en 127.0.0.1, puerto 18080. Carga bajo demanda con contexto de 32 768 tokens y caché KV FP16. El estado unloaded en reposo es normal. El cliente pide JSON con esquema estricto, temperatura cero y, salvo en la evaluación inicial, sin razonamiento adicional y con un máximo de 2048 tokens. El proceso descarga el modelo de la GPU antes de Ming con `audio.release_model`. Basalt también lo descarga tras 600 segundos sin peticiones.

Para reinstalar las unidades en este equipo o aplicar cambios desde la raíz del proyecto, ejecutar lo siguiente entre episodios.

```bash
install -Dm644 config/basalt.service ~/.config/systemd/user/basalt.service
install -Dm644 config/basalt-daily.conf ~/.config/systemd/user/noticias-diarias.service.d/basalt.conf
systemctl --user daemon-reload
systemctl --user enable basalt.service
systemctl --user restart basalt.service
curl -fsS http://127.0.0.1:18080/v1/models
journalctl --user -u basalt.service -n 15
```

## Modelo activo

El alias `qwen4-35b-stq3` corresponde al [paquete comunitario Qwen4 STQ 3.000 para 16 GB](https://huggingface.co/florian862-art/Qwen4-35B-A3B-STQ-Basalt/blob/58b1cbd6553fa2e92d0413e93529b7b99fc0d3e2/Qwen4-35B-A3B-STQ-3.000bpw-16GB.basalt) en models. Su SHA-256 verificado es `14b16ffb561d76d23ea2adb5700294f5392e88f6ac3ac967667fb97207a6457b`. Usa la tabla PLE en RAM y visión dinámica. Para probar el esquema de diálogo sin publicar ni crear episodios, ejecutar entre producciones `PYTHONPATH=. .venv/bin/python scripts/check-basalt.py`.

Para recuperar Gemma, quitar la sección [model.rank] y cambiar model.name en config.toml y el alias de config/basalt.service a `gemma4-12b-f8`. En el servicio usar `models/Gemma-4-12B-it-F8.basalt` y sustituir `--kv fp16 --ple-io ram --vision dynamic` por `--kv fp16`. Aplicar las unidades según las instrucciones anteriores.

## Perfil para producción en solitario

La tabla PLE ocupa unos 10,7 GiB de RAM. Con la caché KV en FP16 se observaron unos 6 GiB disponibles durante la prueba. El SSD SATA sigue almacenando los pesos. Si falta memoria, cambiar `--ple-io ram` a `--ple-io direct` y volver a aplicar la unidad. La ubicación de la tabla afecta al acceso a los datos. FP16 conserva más precisión numérica en la caché, sin garantizar mejor precisión factual.

La sección `[model.rank]` solo se aplica a la evaluación inicial de artículos. Se reservan 4096 tokens totales con un presupuesto de razonamiento de 1536 en nivel bajo. Si la respuesta se trunca o el JSON es inválido, se reintenta una vez sin razonamiento. Para desactivarlo basta fijar `reasoning_budget = 0`. La prueba con razonamiento alto agotó 6144 tokens en el primer artículo. El modo bajo aplicado también al contraste produjo notas de fuente inválidas en los dos casos de la muestra. Por eso el contraste conserva el perfil normal.

Para repetir la prueba con las opciones actuales, usar `PYTHONPATH=. .venv/bin/python data/diagnostics/stq-run7/comparar.py` entre episodios. La prueba lee la ejecución 7 de SQLite y libera el modelo al final. Las citas se evalúan normalizando espacios y mayúsculas. No se verifican externamente los hechos.

## Mediciones anteriores sin razonamiento en la RTX 5060 Ti de 16 GB

Con Qwen4 STQ 3.000 se mantiene la carga bajo demanda. La espera antes de liberar por inactividad pasa de tres a diez minutos para poder retomar conversaciones sin repetir la carga. Mientras espera, el modelo ocupa casi toda la VRAM. La liberación explícita antes de Ming sigue siendo inmediata.

Tiempos de una pasada en segundos. La primera columna de tiempos incluye la carga. Las otras dos suman peticiones con el modelo cargado.

| Ajustes | Primera noticia | Otras nueve | Dos contrastes | Total |
|---|---:|---:|---:|---:|
| SSD directo, INT8 | 41,86 | 18,48 | 13,63 | 73,97 |
| Tabla PLE en RAM, INT8 | 62,75 | 17,07 | 11,41 | 91,23 |
| SSD directo, FP16 | 41,98 | 20,10 | 13,74 | 75,83 |
| SSD directo, INT8, puntos de control cada 512 tokens | 44,99 | 18,74 | 13,97 | 77,70 |

Para repetir la prueba con el perfil activo y la ejecución 7 disponible, ejecutar entre episodios `PYTHONPATH=. .venv/bin/python data/diagnostics/stq-run7/comparar.py`. Los JSONL de esa carpeta conservan las URL y respuestas. Las variantes temporales usaron respectivamente `--ple-io ram`, `--kv fp16 --checkpoint-pool-mib 1024` y `--prompt-cache-every 512`. El tamaño efectivo del grupo de puntos de control fue 632 MiB en los dos primeros perfiles y en FP16.

La tabla en RAM consumió 10,7 GiB adicionales. Las tres alternativas dieron una nota de fuente inválida en el primer contraste. La referencia pasó ambos validadores. Las salidas varían en longitud y contenido. Esta muestra pequeña no permite atribuir los errores a los ajustes ni extrapolar el resultado a un episodio completo.

## Medición histórica de Gemma con el servicio de Gemma activo

Comparación con el registro anterior de Ollama en data/diagnostics/qwen4-iq3-run7/gemma.jsonl. Cambian el motor y los pesos. Una pasada sobre el archivo local de la ejecución 7 no permite separar sus efectos. La caché del disco afecta especialmente a la primera solicitud.

| Medida | Ollama | Basalt |
|---|---:|---:|
| Primera petición con carga | 5,65 s | 32,86 s |
| Mediana de las nueve siguientes | 2,76 s | 2,74 s |
| Dos contrastes, suma | 23,80 s | 27,90 s |
| Citas encontradas tras normalizar espacios y mayúsculas | 6/10 | 6/10 |
| Noticias que pasan el filtro de novedad | 4/10 | 5/10 |

Ambos marcaron como corroborado el caso de Meta con una sola fuente y el filtro lo rebajó a insuficiente. Superar el filtro no demuestra exactitud. Los resultados con URL están en data/diagnostics/basalt-run7/gemma.jsonl. El diálogo sintético comprueba estructura y referencias. No mide la calidad de un episodio completo.

```bash
PYTHONPATH=. .venv/bin/python data/diagnostics/basalt-run7/comparar.py
PYTHONPATH=. .venv/bin/python data/diagnostics/basalt-run7/dialogo.py
.venv/bin/python -m unittest discover -s tests
```

## Volver a Ollama

Con Ollama disponible, sustituir el bloque model de config.toml por el siguiente. Mantener release_model en audio.

```toml
[model]
provider = "ollama"
base_url = "http://localhost:11434"
name = "gemma4:12b"
timeout = 300
context = 16384
```

Retirar el arranque de Basalt entre episodios y reiniciar los paneles abiertos para que lean la configuración.

```bash
rm -f ~/.config/systemd/user/noticias-diarias.service.d/basalt.conf
systemctl --user daemon-reload
systemctl --user disable --now basalt.service
```

## Comprobación del perfil de producción

En data/diagnostics/stq-run7, ram-fp16.jsonl contiene la pasada sin razonamiento adicional y low.jsonl la prueba con razonamiento limitado en ambas etapas. En quality.jsonl el modelo reprodujo literalmente 8 de 10 citas y el validador rechazó una nota de contexto histórico. Después de aclarar las instrucciones de contraste se repitieron solo los dos casos de verificación en verify-recheck.jsonl. UNIFIL pasó como corroborada y Meta como fuente única con el nombre High Court. La muestra sirve para detectar errores concretos, no para estimar la precisión general del modelo.
