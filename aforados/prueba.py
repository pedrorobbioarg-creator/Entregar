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



from retarifados.cierre import METABASE,secreto

def cargar(tipo,filas):
    return post(SUPABASE+"analisis_ingesta_dic",dict(tipo=tipo,filas=filas),cabeceras_supabase(),180)

def main():
    api=Actividad()
    codigos=set(post(SUPABASE+"control_codigos_oct_dic",{},cabeceras_supabase()))
    cursor=datetime(2026,10,1)
    variantes={}
    while cursor<datetime(2026,11,1):
        fin=cursor+timedelta(hours=4)
        for r in api.consultar(cursor,fin):
            motivo=str(r.get('description','')).strip().casefold()
            f=r.get('fields')
            if "afor" not in motivo or not isinstance(f,dict) or texto(f.get('code')) not in codigos:continue
            clave=(motivo,texto(f["code"]),r["creation_date"])
            variantes[clave]=dict(motivo=motivo[:100],codigo=clave[1],fecha=clave[2])
        cursor=fin
    post(SUPABASE+"revisar_clasificacion_171226",dict(filas=list(variantes.values())),cabeceras_supabase())
    print("Control por código finalizado")

if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        servicio = "Supabase" if exc.geturl().startswith(SUPABASE) else "Activity"
        sys.exit(f"{servicio}: HTTP {exc.code}")
    except Exception as exc:
        sys.exit("Prueba interrumpida en línea %s (%s)" %
                 (__import__("traceback").extract_tb(exc.__traceback__)[-1].lineno, type(exc).__name__))
