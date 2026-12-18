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

def destinos(cid):
    pendientes=post(SUPABASE+"control_pendientes_dic",{},cabeceras_supabase()) or []
    for i in range(0,len(pendientes),100):
        lot=pendientes[i:i+100]
        if not all(re.fullmatch(r"[0-9a-zA-Z_.-]+",c) for c in lot):raise ValueError("codigo")
        lista=",".join("'"+c+"'" for c in lot)
        sql="""select s.code,date(s.date_deposito),p.name,pc.code,z.name,s.price,s.kg,pc.localidad
        from shipping s left join provincia p on p.id=s.provincia_id
        left join postal_code pc on pc.id=s.postal_code_id left join zones z on z.id=pc.zone_id
        where s.cliente_id=%d and s.code in (%s)"""%(cid,lista)
        res=post(METABASE,{"database":2,"type":"native","native":{"query":sql,"template-tags":{}}},{"X-API-Key":secreto("METABASE_API_KEY")},240)
        if res.get('status')!='completed' or res.get('data',{}).get('rows_truncated'):raise ValueError("Metabase")
        lote=[dict(codigo=code,deposito=str(f)[:10] if f else None,provincia=p,cp=c,zona=z,precio=numero(v),kg=numero(k),localidad=l) for code,f,p,c,z,v,k,l in res['data']['rows']]
        if lote:cargar("envios",lote)

def movimientos(codigos):
    api=Actividad()
    inicio=datetime(2026,10,1)
    fin=datetime(2026,11,14)
    cursor=inicio
    vistos=Counter()
    while cursor<fin:
        if cursor==datetime(2026,11,1):cursor=datetime(2026,11,13,12)
        siguiente=min(cursor+(timedelta(hours=4) if cursor.month==10 else timedelta(minutes=25)),fin)
        lote=[]
        actuales=Counter()
        for r in api.consultar(cursor,siguiente):
            a=TIPOS.get(str(r.get('description','')).strip().casefold())
            if not a:
                motivo=str(r.get('description','')).casefold().strip()
                if 'afor' not in motivo or not isinstance(r.get('fields'),dict) or texto(r['fields'].get('code')) not in codigos: continue
                conocidos={'aforado de envío','aforado de envio','aforo','aforar','envío aforado','aforado manual','retarifado por aforo','aforo manual','cambio de aforo','sin aforo','anulación de aforo','desaforado','aforado automatico','aforado automático','no aforado','pendiente de aforo'}
                print("Categoría de control:",motivo if motivo in conocidos else 'no reconocida',flush=True)
                if motivo not in {'aforado de envío','aforado de envio','envío aforado','aforado manual','aforado automatico','aforado automático'}: continue
                a='A'
            f=r.get('fields')
            if not isinstance(f,dict) or texto(f.get('code')) not in codigos:continue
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
    codigos=set(post(SUPABASE+"control_codigos_oct_dic",{},cabeceras_supabase()))
    if not codigos:raise ValueError("Sin universo")
    movimientos(codigos)
    destinos(int(cargar("config",[])['id']))
    print("Control por código finalizado",flush=True)

if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        servicio = "Supabase" if exc.geturl().startswith(SUPABASE) else "Activity"
        sys.exit(f"{servicio}: HTTP {exc.code}")
    except Exception as exc:
        sys.exit("Prueba interrumpida en línea %s (%s)" %
                 (__import__("traceback").extract_tb(exc.__traceback__)[-1].lineno, type(exc).__name__))
