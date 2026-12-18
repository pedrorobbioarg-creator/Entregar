"""Extracción puntual, sin publicar datos en el tablero."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.error import HTTPError
import json
import re
import sys

from retarifados.cierre import Actividad, AR, SUPABASE, cabeceras_supabase, post

VENTANAS = (
    (datetime(2026,12,17,tzinfo=AR), datetime(2026,12,18,tzinfo=AR)),
    (datetime(2026,12,18,13,15,tzinfo=AR), datetime(2026,12,18,13,21,tzinfo=AR)),
)


def texto(v):
    if isinstance(v, dict):
        v = v.get("username") or v.get("name") or v.get("id")
    return str(v).strip() if isinstance(v, (int,str)) and str(v).strip() else None


def numero(v):
    t = texto(v)
    if t is None:
        return None
    if not re.fullmatch(r"-?\d{1,16}(?:\.\d{1,10})?", t):
        raise ValueError("Número inesperado")
    return t


def extraer(api, inicio, fin):
    cursor = inicio.replace(tzinfo=None)
    limite = fin.astimezone(timezone.utc).replace(tzinfo=None)
    previos = Counter()
    while cursor < limite:
        siguiente = min(cursor + timedelta(hours=2), limite)
        actuales = Counter()
        for row in api.consultar(cursor, siguiente):
            if str(row.get("description", "")).strip().casefold() != "aforado":
                continue
            stamp = datetime.fromisoformat(row["creation_date"].replace("Z", "+00:00"))
            if stamp.utcoffset() is None:
                raise ValueError("Fecha sin zona")
            local = stamp.astimezone(AR)
            if not inicio <= local < fin:
                continue
            firma = sha256(json.dumps(row,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            actuales[firma] += 1
            if actuales[firma] <= previos[firma]:
                continue
            f = row["fields"]
            if not texto(f.get("code")):
                raise ValueError("Falta código")
            usuario = next((texto(row.get(k)) for k in
                ("user","username","user_name","created_by","user_id") if texto(row.get(k))), None)
            yield {
                "fecha":local.isoformat(), "codigo":texto(f["code"]), "envio_id":texto(f.get("id")),
                "cliente":texto(f.get("cliente")), "usuario":usuario,
                "deposito":texto(f.get("date_deposito")), "bultos":numero(f.get("bultos")),
                "kg_anterior":numero(f.get("kg_anterior")), "kg_nuevo":numero(f.get("kg") if f.get("kg_nuevo") is None else f["kg_nuevo"]),
                "precio_anterior":numero(f.get("price_anterior")),
                "precio_nuevo":numero(f.get("price") if f.get("price_nuevo") is None else f["price_nuevo"]),
                "diferencia_precio":numero(f.get("diferencia_precio")),
                "items":f.get("items"), "valor_declarado":numero(f.get("valor_declarado")),
                "firma":firma, "ocurrencia":actuales[firma],
            }
        previos |= actuales
        cursor = siguiente


def control(api):
    # Comparar ventanas breves en hora local y UTC sin publicar campos del log.
    inicio, fin = VENTANAS[1]
    muestras = {}
    for base in (inicio, inicio.astimezone(timezone.utc)):
        desde = base.replace(tzinfo=None)
        for minuto in range(0, 6, 2):
            a = desde + timedelta(minutes=minuto)
            b = a + timedelta(minutes=2)
            for r in api.consultar(a,b):
                stamp = datetime.fromisoformat(r["creation_date"].replace("Z", "+00:00"))
                if stamp.utcoffset() is None:
                    raise ValueError("Falta zona horaria")
                if inicio <= stamp.astimezone(AR) < fin:
                    firma = sha256(json.dumps(r,sort_keys=True,separators=(",",":")).encode()).digest()
                    muestras[firma] = r
    motivos = Counter()
    for r in muestras.values():
        motivo = str(r.get("description","")).strip().casefold()
        if "afor" in motivo:
            motivos[motivo if motivo in ("aforado","aforado de envío","aforado de envio","aforo") else "otra variante"] += 1
    print("Descripciones de aforo en la muestra:", dict(motivos), flush=True)
    class Muestra:
        def consultar(self, a, b):
            return muestras.values()
    return list(extraer(Muestra(),inicio,fin))


def main():
    api = Actividad()
    filas = control(api)
    if not filas:
        sys.exit("Sin registros AFORADO en el control. Revisar filtro.")
    n = post(SUPABASE+"aforados_prueba_20261217", {"p_filas":filas}, cabeceras_supabase())
    if n != len(filas):
        sys.exit("Conteo de recepción distinto del enviado")
    print("Extracción de prueba guardada y conteo verificado.")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        servicio = "Supabase" if exc.geturl().startswith(SUPABASE) else "Activity"
        sys.exit(f"{servicio}: HTTP {exc.code}")
    except Exception as exc:
        sys.exit("Prueba interrumpida en línea %s (%s)" %
                 (__import__("traceback").extract_tb(exc.__traceback__)[-1].lineno, type(exc).__name__))
