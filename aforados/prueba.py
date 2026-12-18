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

def api_envios(cid):
    sql="""select s.id,s.code,date(s.date_deposito),p.name,pc.code,z.name,s.price,s.kg,pc.localidad
    from shipping s left join provincia p on p.id=s.provincia_id
    left join postal_code pc on pc.id=s.postal_code_id left join zones z on z.id=pc.zone_id
    where s.cliente_id=%d and s.date_deposito >= '2026-10-01' and s.date_deposito < '2026-12-18'
    and s.code<>'' and s.id>%d order by s.id limit 1000"""
    last=0
    while True:
        q={"database":2,"type":"native","native":{"query":sql%(cid,last),"template-tags":{}}}
        res=post(METABASE,q,{"X-API-Key":secreto("METABASE_API_KEY")},240)
        if res.get('status')!='completed' or res.get('data',{}).get('rows_truncated'):
            raise ValueError("Metabase")
        rows=res['data']['rows']
        if not rows: break
        lote=[]
        for i,code,fecha,prov,cp,zona,p,kg,loc in rows:
            if int(i)<=last: raise ValueError("paginacion")
            last=int(i)
            lote.append(dict(codigo=str(code).strip(),deposito=str(fecha)[:10],provincia=prov,cp=cp,zona=zona,precio=numero(p),kg=numero(kg),localidad=loc))
        cargar("envios",lote)
        if len(rows)<1000:break

def movimientos(usuario):
    api=Actividad()
    inicio=datetime(2026,10,1)
    fin=datetime(2026,12,18)
    cursor=inicio
    vistos=Counter()
    while cursor<fin:
        siguiente=min(cursor+timedelta(hours=4),fin)
        lote=[]
        actuales=Counter()
        for r in api.consultar(cursor,siguiente):
            a=TIPOS.get(str(r.get('description','')).strip().casefold())
            if not a:continue
            f=r.get('fields')
            if not isinstance(f,dict) or (texto(f.get("cliente")) or "").casefold()!=usuario:continue
            stamp=datetime.fromisoformat(r["creation_date"].replace("Z","+00:00"))
            if stamp.utcoffset() is None:raise ValueError("Fecha")
            fecha=stamp.astimezone(timezone.utc).replace(tzinfo=None)
            if not inicio<=fecha<fin:continue
            firma=sha256(json.dumps(r,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            actuales[firma]+=1
            if actuales[firma]<=vistos[firma]:continue
            c=f.get('postal_code')
            cp=c.get("code") if isinstance(c,dict) else c
            lote.append(dict(firma=firma,orden=actuales[firma],codigo=texto(f.get('code')),fecha=fecha.isoformat(),accion=a,
              provincia=texto(f.get('provincia')),cp=texto(cp),estado=texto(f.get('state')),p0=numero(f.get('price_anterior')),
              p1=numero(f.get('price') if f.get('price_nuevo') is None else f.get('price_nuevo')),
              k0=numero(f.get('kg_anterior')),k1=numero(f.get('kg') if f.get('kg_nuevo') is None else f.get('kg_nuevo'))))
        vistos|=actuales
        for i in range(0,len(lote),700): cargar('mov',lote[i:i+700])
        cursor=siguiente
        if cursor.day==1 and cursor.hour==0: print('Mes consultado',flush=True)

def main():
    cfg=cargar("config",[])
    fallo=False
    try:
        api_envios(int(cfg['id']))
        print('Geografía consultada',flush=True)
    except Exception as exc:
        print('Error en Metabase',type(exc).__name__,getattr(exc,'code',''),flush=True)
        fallo=True
    movimientos(cfg['usuario'].casefold())
    print('Eventos consultados',flush=True)
    if fallo:sys.exit("Revisar geografía")

if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        servicio = "Supabase" if exc.geturl().startswith(SUPABASE) else "Activity"
        sys.exit(f"{servicio}: HTTP {exc.code}")
    except Exception as exc:
        sys.exit("Prueba interrumpida en línea %s (%s)" %
                 (__import__("traceback").extract_tb(exc.__traceback__)[-1].lineno, type(exc).__name__))
