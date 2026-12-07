# Cierre de envíos retarifados

El workflow `.github/workflows/retarifados.yml` se ejecuta a las **04:17 de Buenos Aires**. Usa la fecha argentina de ingreso a depósito para el tablero y la fecha argentina del movimiento para descargar Log Activity. Se puede lanzar de nuevo desde Actions → Cierre diario de envíos retarifados → Run workflow.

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
3. Metabase proporciona la fecha de depósito, el cliente, el volumen y la tarifa de cada envío ingresado. La facturación general cuenta cada código una vez por ingreso. Para los envíos con ajustes utiliza el precio anterior al primero y el nuevo del último. El resto conserva la tarifa de Metabase en ambos totales. El total por cliente debe conciliar con los códigos distintos ingresados ese día.
4. Cada día se guarda en una transacción. Las repeticiones reemplazan el día completo y se frena la carga si faltan movimientos previamente registrados. El resumen público se actualiza al finalizar los días pendientes. Al abrir el tablero se ve la fecha efectiva del último cierre.
5. Si falla una corrida, revisar el primer error en Actions y volver a lanzarla. El tablero sigue mostrando el último cierre publicado. La próxima corrida recupera cualquier día pendiente.
