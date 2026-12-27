# Medición histórica de motores TTS

La primera prueba usó referencias vocales comunes generadas por VoxCPM2. Los resultados de una pasada en la RTX 5060 Ti fueron

| Motor | Síntesis | Pico CUDA asignado |
| --- | ---: | ---: |
| VoxCPM2 | 32,38 s | 5,52 GiB |
| Ming 3.0 0.5B | 14,14 s | 2,83 GiB |
| FireRedTTS3 Base | 28,97 s | 14,10 GiB |

Las cifras incluyen el calentamiento de la primera intervención y no incluyen la carga del modelo. La transcripción automática detectó una posible confusión con un decimal de Ming. Se corrigió escribiendo las cifras en palabras. La naturalidad requiere escucha.

Se conservan los [episodios originales de Ming](../data/tts-comparison/ming/episodio.mp3) y su [variante con cifras en palabras](../data/tts-comparison/lectura/ming/episodio.mp3). La comparación de voces diseñadas por cada motor está en [voces nativas](voces-nativas.md).
