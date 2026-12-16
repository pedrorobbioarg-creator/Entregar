# Última Milla · Posadas

[Abrir el tablero de lectura libre](https://pedrorobbioarg-creator.github.io/Entregar/ultima-milla/)

La publicación muestra solo el Service Center SPS1 y todos sus facilities. El conversor filtra el histórico privado antes de publicar los agregados. El enlace se mantiene al renovar los datos. Cualquier persona puede consultar y descargar los agregados publicados. Solo quienes tienen permisos de escritura en el repositorio pueden actualizar la publicación.

## Actualizar el informe

1. Prepará fuera del repositorio un CSV privado con **todo el histórico** y una fila por viaje. Incorporá las novedades y corregí los viajes existentes antes de procesarlo. Guardalo en UTF-8 con separador `;` y este encabezado exacto.

   ```text
   fecha;ruta;centro;facility;vehiculo;operaciones;despachos;sin_log;fecha_corregida;metabase;revisar
   ```

2. Desde la carpeta `ultima-milla`, ejecutá el conversor con Python 3.10 o superior. Este ejemplo usa fechas ficticias.

   ```sh
   python actualizar.py ../../privado/historico.csv --corte 2030-02-16 --hasta 2030-02-15 --preliminares 2030-02 --parciales 2030-02-02 2030-02-09 --salida datos.json
   ```

3. Verificá los totales de Posadas, las fechas y los volúmenes por facility. Confirmá que el único centro de datos.json sea SPS1. Publicá solo el nuevo `ultima-milla/datos.json` en la rama `main`. Conservá `index.html` y el CSV privado por separado. Cuando GitHub Pages termine el despliegue, recargá el enlace y comprobá el corte.

`--corte` indica la fecha de la actualización. `--hasta` es el último día incluido. `--desde` toma por defecto la primera fecha con viajes. En `--preliminares` indicá los meses con validación pendiente y en `--parciales` las fechas con cobertura incompleta. Omití estas opciones si no corresponden.

## Criterios de carga

- Usá fechas `AAAA-MM-DD`, identificadores de ruta numéricos únicos y códigos operativos de centro y facility. Dejá vacío el facility sin confirmar.
- Indicá la categoría del vehículo. Si aparece una categoría nueva, validala antes de incorporarla a `VEHICULOS` en el conversor. Mantené los nombres y patentes fuera de la publicación.
- Para operaciones y despachos, diferenciá el cero informado del campo vacío por falta de dato.
- En las últimas cuatro columnas, usá `1` si falta el log, se corrigió la fecha, el viaje se incorporó desde Metabase o queda un resultado por revisar, respectivamente. Usá `0` en los demás casos.

Cada ejecución reemplaza el resumen. Los registros se agrupan por fecha, centro, facility y vehículo. Los identificadores de ruta quedan fuera del archivo público.

## Primera quincena de diciembre de 2026

Se cotejaron las 1.438 rutas del centro con el operativo y se confirmaron por número de viaje los facilities de las 193 incorporaciones. Todas las rutas tienen despachos informados. Las 193 sin registro del sistema mantienen operaciones en blanco, incluso cuando el operativo indica cero despachos. Conservá las asignaciones y ambas medidas por separado al actualizar el histórico.

Los demás centros se mantienen únicamente en el histórico privado. Para cambiar el alcance en el futuro, adaptá tanto el conversor como la validación y los controles de la página.
