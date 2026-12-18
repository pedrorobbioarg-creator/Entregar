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




from unicodedata import normalize,combining
from collections import defaultdict

def rpc(tipo,filas):
    return post(SUPABASE+"verificar_dias_actividad",{"p_tipo":tipo,"p_lote":filas},cabeceras_supabase(),180)

def norm(t):
    return ' '.join(''.join(c for c in normalize("NFKD",str(t or '').casefold()) if not combining(c)).split())

def ventanas(api,desde,hasta,ctrl):
    ctrl['consultas']+=1
    rows=api.consultar(desde,hasta)
    if len(rows)>=5000 or len(rows) in (500,1000,1500,2000,2500,3000,4000):
        largo=(hasta-desde).total_seconds()
        if largo>60:
            corte=desde+timedelta(seconds=int(largo//2))
            yield from ventanas(api,desde,corte,ctrl)
            yield from ventanas(api,corte,hasta,ctrl)
            return
        if len(rows)>=5000:raise ValueError("Posible limite")
    yield rows

def validar(api,ids,user):
    primero=datetime(2026,10,1)
    fin=datetime(2026,12,18)
    vistos=Counter()
    tot=defaultdict(Counter)
    fecha=primero
    for dia in ('2026-10-04','2026-10-25','2026-11-09','2026-11-23','2026-12-06','2026-12-13'):
        fecha=datetime.fromisoformat(dia)
        ctrl=tot[fecha.date().isoformat()]
        lote=[]
        # Tramos corridos y solapados para evitar repetir los mismos límites.
        paso=30 if dia=='2026-11-09' else 60
        for minuto in range(-7,1441,paso):
            desde=fecha+timedelta(minutes=minuto)
            ctrl['ventanas']+=1
            for rows in ventanas(api,desde,desde+timedelta(minutes=paso+1),ctrl):
                actuales=Counter()
                for r in rows:
                    dt=datetime.fromisoformat(r['creation_date'].replace('Z','+00:00')).astimezone(timezone.utc).replace(tzinfo=None)
                    if dt.date()!=fecha.date():continue
                    ctrl["registros"]+=1
                    descripcion=norm(r.get('description'))
                    af=descripcion=='aforado'
                    ret=descripcion in ('retarifado','retarifado de envio')
                    f=r.get('fields')
                    if isinstance(f,str):
                        try:f=json.loads(f)
                        except ValueError:f={}
                    if not isinstance(f,dict):f={}
                    codigo=(texto(f.get('code')) or texto(r.get('code')) or '').upper()
                    cliente=norm(texto(f.get('cliente')) or texto(r.get('cliente')))
                    por_codigo=codigo in ids
                    por_usuario=cliente==user
                    cambio=any(k in f for k in ('kg_anterior','kg_nuevo','price_anterior','price_nuevo'))
                    if not (af or ((por_codigo or por_usuario) and (cambio or 'afor' in descripcion or 'retarif' in descripcion or 'pesaje' in descripcion))):
                        continue
                    stamp=datetime.fromisoformat(r['creation_date'].replace('Z','+00:00'))
                    if stamp.utcoffset() is None:raise ValueError('TZ')
                    t=stamp.astimezone(timezone.utc).replace(tzinfo=None)
                    if not primero<=t<fin:continue
                    huella=sha256(json.dumps(r,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                    actuales[huella]+=1
                    if actuales[huella]<=vistos[huella]:continue
                    c=tot[t.date().isoformat()]
                    if af:
                        c['aforados_general']+=1
                        if not codigo and not cliente:c['sin_clave']+=1
                    if not (por_codigo or por_usuario):continue
                    if af:c['aforados_cliente']+=1
                    if ret:c['retarifados_cliente']+=1
                    actor=next((texto(r.get(k)) for k in ('user','username','user_name','created_by','user_id') if texto(r.get(k))),None)
                    lote.append(dict(huella=huella,repeticion=actuales[huella],codigo=codigo,fecha=t.isoformat(),
                        motivo=descripcion[:120],actor=("sin referencia" if not actor else "sistema" if norm(actor) in ("sistema","system","automatico","api","robot","cron","bot","automated","automatic","service","scheduler") else "cuenta sin clasificar"),por_codigo=por_codigo,por_usuario=por_usuario,
                        k0=numero(f.get('kg_anterior')),k1=numero(f.get('kg') if f.get('kg_nuevo') is None else f['kg_nuevo']),
                        p0=numero(f.get('price_anterior')),p1=numero(f.get('price') if f.get('price_nuevo') is None else f['price_nuevo']),
                        items=bool(f.get('items') and f['items']!='[]'),medidas=bool(f.get('package_dimensions'))))
                vistos|=actuales

        for i in range(0,len(lote),600):rpc('verificacion',lote[i:i+600])
        fecha+=timedelta(days=1)
        if fecha.day==1:print("Mes consultado",flush=True)
    return [dict(dia=dia,**{k:cnt[k] for k in ('ventanas','consultas','registros','aforados_general','sin_clave','aforados_cliente','retarifados_cliente')}) for dia,cnt in tot.items()]

def main():
    cfg=rpc("config",[])
    ids={str(c).strip().upper() for c in cfg["codigos"]}
    if not ids:raise ValueError("Faltan codigos")
    control=validar(Actividad(),ids,norm(cfg["usuario"]))
    if len(control)!=6:raise ValueError("Dias")
    rpc('control',control)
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
