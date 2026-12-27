# Laboratorio local de Ming

Desde la raíz del proyecto:

```bash
.venv/bin/python scripts/panel-ming.py
```

Se abre en el navegador local en http://127.0.0.1:8765. La reproducción utiliza los controles del navegador. El panel permite editar la descripción acústica y el texto de referencia, elegir emoción y etiqueta, y escuchar un texto de prueba. «Guardar voz» modifica explícitamente la configuración editorial de voces. Las pruebas utilizan un directorio temporal independiente y no reemplazan las voces de producción. La primera síntesis puede tardar y requiere el motor Ming instalado.

Los efectos ambientales y fragmentos de reportajes se deben montar en la etapa de mezcla con archivos propios o autorizados. Las etiquetas de Ming describen reacciones vocales como risas y respiraciones. Los sonidos de estadio y las grabaciones originales requieren pistas de audio separadas.

Chino	Pinyin	Español
高兴	gāoxìng	Contento / alegre
悲伤	bēishāng	Tristeza / triste
愤怒	fènnù	Ira / furia / enfado
恐惧	kǒngjù	Miedo / temor
厌恶	yànwù	Asco / repulsión
惊讶	jīngyà	Sorpresa / asombro
中性	zhōngxìng	Neutro / neutral


ollama run qwen4:ud-iq3-xxs
