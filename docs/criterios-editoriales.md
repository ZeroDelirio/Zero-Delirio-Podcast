# Criterios editoriales del episodio

Estos criterios se aplican a nuevas generaciones. Los episodios existentes se conservan.

## Locución y contexto

- El saludo abre con una bienvenida efusiva a Zero Delirio y la fecha local.
- El narrador rota entre las voces configuradas para cada noticia. Puede intervenir una segunda voz cuando aporte algo.
- Cada noticia debe explicar qué ocurrió, a quién afecta y por qué importa, según las fuentes disponibles. En empresas se aporta sector y país cuando constan. Las propuestas, recomendaciones, aceptaciones y operaciones completadas se distinguen.
- En conflictos se identifica la guerra y las partes. Las noticias de guerra se sitúan antes del bloque de mercados. En deportes se integra la disciplina en la frase y se indica la ciudad si está documentada.
- Las fuentes se nombran en voz alta cuando la atribución resulta relevante, especialmente ante discrepancias. Las referencias completas permanecen en los metadatos.
- Las notas sitúan «Fuentes: 1. MEDIO 2. MEDIO» inmediatamente después de la descripción y separan las noticias con una línea vacía.

## Mercados

El adaptador obtiene los dos últimos cierres completos. La configuración `markets.watch` define los valores seguidos por índice. Se seleccionan los tres movimientos de mayor magnitud absoluta de esa muestra y de la misma sesión. La muestra inicial es limitada y no garantiza identificar los tres mayores movimientos de todo el índice. Amplíese la lista o sustitúyase el proveedor para aumentar la cobertura.

Se consulta GDELT para buscar explicaciones en medios reconocidos. El modelo propone una causa posible con una cita literal y una fuente. Si no hay evidencia suficiente, se omite la explicación. La fecha de indexación de GDELT sirve como filtro aproximado y no equivale a la fecha de publicación. La validación de la cita no demuestra causalidad.

La variación del índice se comunica cuando coincide con una tendencia de la muestra seguida. Los umbrales se ajustan mediante `breadth_minimum` y `breadth_threshold`. La amplitud de la muestra no representa necesariamente al índice completo. No se locutan niveles absolutos. Los fallos de consulta se registran y no detienen el episodio.

## Despedida

Se revisan las fuentes del episodio para encontrar eventos públicos importantes fechados en los próximos tres días. También se consulta `config/calendario-editorial.toml`, que admite fechas anuales y fechas ISO. Si no hay un evento verificable se invita a consultar las notas. El calendario requiere mantenimiento para festivos móviles y eventos que no aparezcan en las noticias recopiladas.

## Diversidad y enlaces

La selección de candidatos alterna medios y, dentro de cada medio, temáticas. El límite global sigue siendo configurable en `app.max_candidates`. Los hitos de recopilación registran artículos recientes, añadidos y errores por feed. La preparación registra candidatos por medio. La selección editorial posterior puede reducir la diversidad según relevancia y cuotas.

Al cambiar de tema se locuta su nombre. Entre noticias del mismo tema se solicita un puente basado en sus textos. Si no hay conexión clara o falla el modelo se utiliza el nombre del bloque.

## Interacciones del elenco

El objetivo es quince noticias por episodio, incluido el bloque bursátil cuando dispone de datos. Una pasada editorial adicional propone dos intercambios distribuidos en noticias distintas y al menos un comentario ingenioso. Solo Valeria, Antón y Paul pueden realizar humor. Se preserva el límite de dos voces por noticia. Si el modelo no produce intercambios válidos tras dos intentos, se registra una advertencia para revisión antes de publicar. La calidad y sutileza del humor requieren evaluación auditiva.

## Procedencia, pronunciación y mercados

Google News se utiliza únicamente para descubrir enlaces de Reuters. Los enlaces sin resolver se excluyen antes de la selección editorial. El texto y la atribución corresponden al medio original.

La preparación de locución deletrea códigos como KH-101 y convierte cifras a palabras. La lectura de pausas depende de Ming y de cada voz. Se conserva la ortografía española de los numerales.

El mercado locuta únicamente índices con variación absoluta superior al umbral configurado, ordenados por magnitud. Las causas se buscan en noticias recientes y se omiten si no hay evidencia. Se emplean cierres completos del proveedor. La disponibilidad de cada índice depende del proveedor.

## Proveedores de índices

El CSI 300 utiliza cierres diarios de Sina Finance mediante el adaptador local. Se descartan sesiones todavía abiertas. MSCI Emerging Markets sigue pendiente de un proveedor operativo. La página de Investing.com y el servicio público probado de MSCI devolvieron HTTP 403 en esta instalación. No se utilizan ETF como sustitutos.
