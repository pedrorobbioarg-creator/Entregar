# Seguimiento de reseñas de Dropshipping S.A.

La fuente es la ficha de Masantonio 2947, CABA, en [Google Maps](https://www.google.com/maps/place/Dropshipping+S.A./@-34.6456305,-58.403025,17z/data=!4m8!3m7!1s0x95a3332393dda2a5:0xf44ed9c70c13f012!8m2!3d-34.6456305!4d-58.403025!9m1!1b1!16s%2Fg%2F11fr3qk5y7?hl=es). [Abrir reporte](https://pedrorobbioarg-creator.github.io/Entregar/resenas/).

Un agente programado en ChatGPT revisa la ficha cada dos días. GitHub Pages presenta los datos verificados. El historial de commits permite auditar los cambios. El informe público no incluye nombres, enlaces a usuarios, códigos de envío, teléfonos, correos, domicilios particulares ni textos originales.

## Actualización

- El primer corte de `estado.json` y las 572 filas de `base.json` quedan fijos. El control completo del 22/12/2026 dio 267, 9, 22, 26 y 248 valoraciones de 1 a 5 estrellas. 
- Ordenar por Más recientes en la misma ficha, sin filtros. Verificar total, promedio mostrado y recuentos por estrella. Abrir los textos nuevos o modificados. No mezclar respuestas del propietario con opiniones. Revisar incluso sin cambios en el total. Cubrir el intervalo desde el último éxito con solapamiento de reseñas conocidas y ampliar la lectura ante cualquier discrepancia.
- Conservar los identificadores numéricos originales. Ante una clave ambigua, verificar texto, calificación y antigüedad. Si sigue sin resolverse, no publicar una correspondencia inventada. Considerar bajas solo tras una segunda lectura completa que confirme la ausencia. Un cambio de orden, de antigüedad relativa o de nombre visible por sí solo no constituye un alta.
- Agregar un objeto al final del array de `estado.json` por cada día de control verificado en Argentina, aunque no haya cambios. Mismo día o control anterior ya publicado implica omitir el duplicado. Nunca reemplazar cortes históricos. Usar la versión vigente del archivo. No escribir si el acceso está bloqueado o la lectura es inconclusa.

## Formato del corte

`fecha` es AAAA-MM-DD. `total` es la cantidad de valoraciones. `estrellas` es un array de cinco cantidades enteras, ordenadas de 1 a 5. `promedio` es el número decimal publicado por Google. `altas` y `cambios` son arrays de registros. `bajas` es un array de números internos confirmados. Los tres arrays pueden estar vacíos.

Cada alta recibe el siguiente número `i` sin reutilizar bajas, comenzando en 573. Dentro del control se asignan en orden de más reciente a más antigua. Una edición usa el mismo `i` y envía la clasificación completa. El reporte conserva el mes de detección original. Un registro lleva los siguientes campos.

| Campo | Contenido |
| --- | --- |
| i | Número interno |
| s | Estrellas de 1 a 5 |
| c | Código principal seguido de los secundarios sin repetir, sin espacios |
| n | Síntesis neutral propia en español de hasta 240 caracteres si hay reclamo. Cadena vacía en los demás casos |
| r | 1 si tiene respuesta pública del propietario, 0 si no |
| bot | 1 si menciona automatización en atención al reclamar, 0 si no |
| q | 0 normal, 1 posible confusión por línea blanca, 2 atribución discutida por el propietario |
| k | Referencia numérica de seis dígitos como texto para comparar altas posteriores, sin identificadores originales de Google |

Códigos de reclamo según el incidente central. Usar d para demoras, reprogramación o pedido pendiente, v para visita o rechazo discutido, c para coordinación o falta de aviso, a para atención sin solución, p para faltantes, daños o pérdida, e para entrega desconocida o a terceros, t para seguimiento, m para trato, g para disconformidad sin detalle y o para otros. Ejemplo de codificación, va representa visita discutida acompañada de un problema de atención. Los códigos especiales se usan solos. f indica texto favorable sin reclamo, n una consulta o texto sin incidente concreto y _ una valoración sin texto. Las negativas son todas las de 1 o 2 estrellas, con o sin texto. Los reclamos incluyen también incidentes concretos de otras calificaciones.

Antes de guardar, aplicar las altas, cambios y bajas a la vista anterior y cotejar las cinco cantidades y el total con Google. La función consolidate de index.html valida los cortes. No ejecutar código remoto para cargar datos. No incorporar credenciales ni datos de contacto. Ante fallos, mantener el último corte válido y avisar al responsable.
