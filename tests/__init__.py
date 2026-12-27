"""Suite de pruebas de Zero Delirio.

Se desactivan los avisos del proyecto durante las pruebas: los módulos
registran fallos esperados (reintentos de Basalt, candidatos editoriales
omitidos, ausencia de noticias) y su salida ensucia el resultado de unittest.
"""
import logging

logging.disable(logging.WARNING)