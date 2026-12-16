# Cierre de envíos retarifados

El workflow `.github/workflows/retarifados.yml` está programado para la 01:17, con controles a las 04:37 y 06:37 de Buenos Aires. El tablero agrupa los envíos retarifados, los importes y los kilos por fecha argentina del ajuste en Log Activity. El volumen se agrupa por fecha de ingreso a depósito. Se puede lanzar de nuevo desde Actions → Cierre diario de envíos retarifados → Run workflow.

## Accesos de GitHub Actions

Configurar en Settings → Secrets and variables → Actions → Repository secrets.

| Secreto | Uso |
| --- | --- |
| ACTIVITY_USER y ACTIVITY_PASS | Usuario de consulta del servicio Log Activity de EntregAR |
| METABASE_API_KEY | Clave de un grupo de lectura de Metabase con acceso a shipping y user_app de la base prod_entregar |
| SUPABASE_SECRET_KEY | Clave secreta del proyecto envios-retarifados para el proceso de carga. También admite la clave service_role heredada. |

El lector del sitio solo accede a la tabla pública `retarifados_resumen`. El detalle de envíos, eventos, ingresos por día y cierres está en el esquema privado `retarifados`. El SQL de instalación se conserva en `esquema.sql`.

## Cómo se actualiza

1. La tarea relee el último día cargado para recuperar registros diferidos y procesa los días pendientes hasta ayer inclusive.
2. Para cada movimiento contrasta el precio anterior y nuevo y guarda el código, la hora argentina y los pesos. Cuenta cada ajuste, incluso cuando un envío aparece varias veces.
3. Metabase proporciona la fecha de depósito, el cliente, el volumen y la tarifa de cada envío ingresado. La facturación original cuenta cada ingreso una vez, con el precio previo al primer ajuste o la tarifa de Metabase si no hubo ajustes. El tablero suma a esa base las diferencias de los movimientos del período filtrado, incluso si corresponden a ingresos anteriores. El total por cliente debe conciliar con los códigos distintos ingresados ese día.
4. Cada día se guarda en una transacción. Las repeticiones reemplazan el día completo y se frena la carga si faltan movimientos previamente registrados. El resumen público se actualiza al finalizar los días pendientes. Al abrir el tablero se ve la fecha efectiva del último cierre.
5. Si falla una corrida, revisar el primer error en Actions y volver a lanzarla. El tablero sigue mostrando el último cierre publicado. La próxima corrida recupera cualquier día pendiente.
