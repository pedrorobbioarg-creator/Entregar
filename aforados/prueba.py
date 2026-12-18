"""Extracción puntual, sin publicar datos en el tablero."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.error import HTTPError
import json
import re
import sys

from retarifados.cierre import Actividad, AR, SUPABASE, cabeceras_supabase, post

def texto(v):
    if isinstance(v, dict):
        v = v.get("username") or v.get("name") or v.get("id")
    return str(v).strip() if isinstance(v, (int,str)) and str(v).strip() else None


def numero(v):
    from decimal import Decimal, InvalidOperation
    if v is None:
        return None
    try:
        n = Decimal(str(v).strip())
        if n.is_finite() and -30 <= n.adjusted() <= 30:
            return format(n, "f")
    except InvalidOperation:
        pass
    # No interpretar cadenas ambiguas como importes o pesos de cero.
    return None


TIPOS = {"aforado":"A", "retarifado":"R", "retarifado de envío":"R", "retarifado de envio":"R"}


def extraer(api):
    inicio = datetime(2026,12,14)
    fin = datetime(2026,12,18,3)
    cursor = inicio
    vistos = Counter()
    eventos = []
    while cursor < fin:
        siguiente = min(cursor + timedelta(hours=1), fin)
        actuales = Counter()
        for row in api.consultar(cursor, siguiente):
            f = row.get("fields")
            accion = TIPOS.get(str(row.get("description","")).strip().casefold())
            if not isinstance(f, dict) or not texto(f.get("code")):
                if accion:
                    raise ValueError("Evento sin código")
                continue
            estado = texto(f.get("state"))
            antes = texto(f.get("state_anterior") or f.get("estado_anterior") or f.get("previous_state"))
            despues = texto(f.get("state_nuevo") or f.get("estado_nuevo") or f.get("new_state"))
            if not (accion or estado or despues):
                continue
            stamp = datetime.fromisoformat(row["creation_date"].replace("Z","+00:00"))
            if stamp.utcoffset() is None:
                raise ValueError("Fecha sin zona")
            hora = stamp.astimezone(timezone.utc).replace(tzinfo=None)
            if not inicio <= hora < fin:
                continue
            firma = sha256(json.dumps(row,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            actuales[firma] += 1
            if actuales[firma] <= vistos[firma]:
                continue
            d = dict(fecha_log=hora.isoformat(),codigo=texto(f["code"]),accion=accion,estado=estado,
                     estado_anterior=antes,estado_nuevo=despues,envio_id=texto(f.get("id")))
            if accion:
                d.update(cliente=texto(f.get("cliente")),firma=firma,ocurrencia=actuales[firma],
                         kg_anterior=numero(f.get("kg_anterior")),kg_nuevo=numero(f.get("kg") if f.get("kg_nuevo") is None else f["kg_nuevo"]),
                         precio_anterior=numero(f.get("price_anterior")),precio_nuevo=numero(f.get("price") if f.get("price_nuevo") is None else f["price_nuevo"]),
                         diferencia_precio=numero(f.get("diferencia_precio")))
            eventos.append(d)
        vistos |= actuales
        cursor = siguiente
    # El último estado observado es un indicio, nunca sustituye al estado anterior explícito.
    from itertools import groupby
    ultimos = {}
    for fecha,grupo in groupby(sorted(eventos,key=lambda e:e["fecha_log"]), key=lambda e:e["fecha_log"]):
        estados = {}
        for d in grupo:
            k = (d["codigo"],d["envio_id"])
            if d["accion"]:
                d["fecha_observacion"],d["ultimo_estado_observado"] = ultimos.get(k,(None,None))
                yield d
            estado = d["estado_nuevo"] or d["estado"]
            if estado:
                estados.setdefault(k,set()).add(estado)
        for k,unicos in estados.items():
            ultimos[k]=(fecha,next(iter(unicos)) if len(unicos)==1 else None)


def main():
    filas=list(extraer(Actividad()))
    if {d["accion"] for d in filas}!={"A","R"}:
        sys.exit("Falta una acción en el período")
    n=post(SUPABASE+"aforados_cruce_20261214_17", {"p_filas":filas}, cabeceras_supabase())
    if n!=len(filas):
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
