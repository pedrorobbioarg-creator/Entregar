-- Dimensión usuario del evento (no del cliente).
alter table retarifados.eventos add column if not exists usuario text;
alter table retarifados.cierres add column if not exists usuarios_revisados boolean not null default false;
CREATE OR REPLACE FUNCTION public.retarifados_estado()
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
 select jsonb_build_object('hasta',(select max(dia) from retarifados.cierres),
 'usuarios_pendientes',coalesce((select jsonb_agg(c.dia order by c.dia desc)
 from retarifados.cierres c where not c.usuarios_revisados and exists(select 1 from retarifados.eventos e where e.dia=c.dia)), '[]'::jsonb),
 'pendientes',coalesce((select jsonb_agg(codigo order by codigo) from retarifados.envios where deposito is null),'[]'::jsonb))
$function$
;
CREATE OR REPLACE FUNCTION public.retarifados_cargar(p_dia date, p_datos jsonb)
 RETURNS void
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare ultimo date;
begin
 perform pg_advisory_xact_lock(730031);
 select max(dia) into ultimo from retarifados.cierres;
 if p_dia is null or p_dia<date '2026-10-01' or p_dia>coalesce(ultimo+1,date '2026-10-01')
 or p_dia >= (now() at time zone 'America/Argentina/Buenos_Aires')::date then raise exception 'Fecha fuera del cierre permitido'; end if;
 if not (p_datos ?& array['clientes','envios','eventos','ingresos','total'])
 or jsonb_typeof(p_datos->'total') is distinct from 'number'
 or exists(select 1 from unnest(array['clientes','envios','eventos','ingresos']) k where jsonb_typeof(p_datos->k) is distinct from 'array') then raise exception 'Cierre incompleto'; end if;
 if (p_datos->>'total')::bigint <> (select coalesce(sum((r->>1)::integer),0) from jsonb_array_elements(p_datos->'ingresos') r) then raise exception 'Volumen sin conciliar'; end if;
 -- Una lectura parcial no puede borrar movimientos previamente confirmados.
 if exists(select codigo,precio_anterior_centavos,precio_nuevo_centavos,kg_anterior_x10000,kg_nuevo_x10000 from retarifados.eventos where dia=p_dia
   except all select r->>1,(r->>2)::bigint,(r->>3)::bigint,(r->>4)::bigint,(r->>5)::bigint from jsonb_array_elements(p_datos->'eventos') r) then raise exception 'Faltan movimientos ya registrados'; end if;
 insert into retarifados.clientes select (r->>0)::bigint,r->>1 from jsonb_array_elements(p_datos->'clientes') r
 on conflict(id) do update set nombre=excluded.nombre;
 insert into retarifados.envios select r->>0,(r->>1)::bigint,(r->>2)::date from jsonb_array_elements(p_datos->'envios') r
 on conflict(codigo) do update set cliente=excluded.cliente,deposito=coalesce(excluded.deposito,retarifados.envios.deposito);
 insert into retarifados.cierres values(p_dia,now()) on conflict(dia) do update set actualizado=now();
 delete from retarifados.eventos where dia=p_dia;
 insert into retarifados.eventos(dia,orden,codigo,hora_argentina,precio_anterior_centavos,precio_nuevo_centavos,kg_anterior_x10000,kg_nuevo_x10000,usuario)
 select p_dia,n,r->>1,(r->>0)::timestamp,(r->>2)::bigint,(r->>3)::bigint,(r->>4)::bigint,(r->>5)::bigint,nullif(btrim(r->>6),'')
 from jsonb_array_elements(p_datos->'eventos') with ordinality e(r,n);
 update retarifados.cierres set usuarios_revisados=not exists(select 1 from retarifados.eventos where dia=p_dia and usuario is null) where dia=p_dia;
 delete from retarifados.ingresos where dia=p_dia;
 insert into retarifados.ingresos select p_dia,(r->>0)::bigint,(r->>1)::integer from jsonb_array_elements(p_datos->'ingresos') r;
 if jsonb_typeof(p_datos->'tarifas') is distinct from 'array' then
   raise exception 'Faltan las tarifas de los envíos ingresados';
 end if;
 delete from retarifados.tarifas_ingreso where dia=p_dia;
 insert into retarifados.tarifas_ingreso(dia,codigo,cliente,precio_centavos)
 select p_dia,r->>0,(r->>1)::bigint,(r->>2)::bigint from jsonb_array_elements(p_datos->'tarifas') r;
 if exists (
   select cliente,cantidad from retarifados.ingresos where dia=p_dia and cantidad>0
   except select cliente,count(*) from retarifados.tarifas_ingreso where dia=p_dia group by cliente
 ) or jsonb_array_length(p_datos->'tarifas') <> (p_datos->>'total')::integer then
   raise exception 'Las tarifas por cliente no concilian con el volumen';
 end if;
end $function$
;
CREATE OR REPLACE FUNCTION public.retarifados_publicar()
 RETURNS date
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare inicio constant date := date '2026-10-01'; fin date; informe jsonb;
begin
 perform pg_advisory_xact_lock(730031);
 select max(dia) into strict fin from retarifados.cierres;
 if fin is null or (select count(*) from retarifados.cierres) <> fin-inicio+1 then raise exception 'Faltan cierres'; end if;
 if exists(select 1 from retarifados.envios e left join retarifados.ingresos i on i.dia=e.deposito and i.cliente=e.cliente
 where e.deposito between inicio and fin group by e.deposito,e.cliente,i.cantidad having count(*)>coalesce(i.cantidad,0)) then raise exception 'Retarifados mayores al volumen'; end if;
 if exists (
   select dia,cliente,sum(n) from (
     select dia,cliente,cantidad as n from retarifados.ingresos
     union all select dia,cliente,-count(*) from retarifados.tarifas_ingreso group by dia,cliente
   ) t group by dia,cliente having sum(n)<>0
 ) then raise exception 'La facturación no cubre todos los ingresos'; end if;
 if exists (
   select 1 from retarifados.envios e where e.deposito between inicio and fin
   and not exists (select 1 from retarifados.tarifas_ingreso t where t.dia=e.deposito and t.codigo=e.codigo and t.cliente=e.cliente)
 ) then raise exception 'Hay retarifados fuera de su grupo de facturación'; end if;
 -- Base confirmada para E001400058. Conservar intactos los datos de origen.
 with base_confirmada as (
   select 'E001400058'::text codigo, 1220750::bigint centavos, 5100::bigint peso
 ),
 -- Usar la base sólo en el primer ajuste del 17/12. Los siguientes conservan su secuencia.
 correccion as (
   select e.dia,e.orden,b.codigo,b.centavos,b.peso
   from retarifados.eventos e join base_confirmada b using(codigo)
   where e.dia=date '2026-12-17'
   order by e.hora_argentina,e.orden desc limit 1
 ),
 -- Dos pesajes de 2,8 kg cargados como 2800 kg el 13/11.
 -- Conservar el ajuste real y excluir únicamente su reversión técnica del 01/12.
 pesos_validados(codigo,anterior,peso_inicial,hora_alta,hora_reversion) as (
   values ('E001336935',598624,285000,timestamp '2026-11-13 14:15:12',timestamp '2026-12-01 15:40:34'),
          ('E001337770',458624,25000,timestamp '2026-11-13 14:15:42',timestamp '2026-12-01 15:40:47')
 ),
 movimientos as materialized (
 select e.dia,e.orden,e.codigo,e.hora_argentina,e.usuario,
   coalesce(c.centavos,e.precio_anterior_centavos) precio_anterior_centavos,
   case when p.codigo is not null then 458624 else e.precio_nuevo_centavos end precio_nuevo_centavos,
   coalesce(c.peso,e.kg_anterior_x10000) kg_anterior_x10000,
   case when p.codigo is not null then 28000 else e.kg_nuevo_x10000 end kg_nuevo_x10000,
   s.cliente,s.deposito,min(e.dia) over(partition by e.codigo) primer_dia
 from retarifados.eventos e join retarifados.envios s using(codigo)
 left join correccion c on (c.codigo,c.dia,c.orden)=(e.codigo,e.dia,e.orden)
 left join pesos_validados p on s.cliente=8150 and e.codigo=p.codigo and e.dia=p.hora_alta::date
   and e.hora_argentina in (p.hora_alta,date_trunc('minute',p.hora_alta))
   and (e.precio_anterior_centavos,e.precio_nuevo_centavos,e.kg_anterior_x10000,e.kg_nuevo_x10000)=(p.anterior,55479445,p.peso_inicial,28000000)
 -- Omitir solo el evento erróneo, aun cuando el cierre vuelva a procesarlo.
 where (e.codigo = 'E001400058' AND e.dia = DATE '2026-12-16' AND e.hora_argentina = TIMESTAMP '2026-12-16 13:40:12' AND e.precio_nuevo_centavos = 13262499019875) IS NOT TRUE
 and not exists (
   select 1 from pesos_validados r where s.cliente=8150 and e.codigo=r.codigo and e.dia=r.hora_reversion::date
   and e.hora_argentina in (r.hora_reversion,date_trunc('minute',r.hora_reversion))
   and (e.precio_anterior_centavos,e.precio_nuevo_centavos,e.kg_anterior_x10000,e.kg_nuevo_x10000)=(55479445,458624,28000,28000)
 )),
 -- Los archivos históricos pueden registrar varios ajustes en el mismo minuto.
 -- El saldo de entradas y salidas de cada precio identifica los extremos de la secuencia.
 instantes as (
   select codigo,hora_argentina,array_agg(precio_anterior_centavos order by orden desc) anteriores,
          array_agg(precio_nuevo_centavos order by orden asc) nuevos
   from movimientos where deposito between inicio and fin group by codigo,hora_argentina
 ),
 saldos as (
   select codigo,hora_argentina,p,sum(signo) saldo from (
     select codigo,hora_argentina,unnest(anteriores) p,1 signo from instantes where cardinality(anteriores)>1
     union all
     select codigo,hora_argentina,unnest(nuevos) p,-1 signo from instantes where cardinality(nuevos)>1
   ) precios group by codigo,hora_argentina,p
 ),
 extremos as (
   select codigo,hora_argentina,
     case when count(*) filter (where saldo>0)=1 then min(p) filter (where saldo>0) end inicial,
     case when count(*) filter (where saldo<0)=1 then min(p) filter (where saldo<0) end final
   from saldos group by codigo,hora_argentina
 ),
 tarifas_ajustadas as (
   select i.codigo,
     (array_agg(coalesce(e.inicial,i.anteriores[1]) order by i.hora_argentina))[1] original,
     (array_agg(coalesce(e.final,i.nuevos[1]) order by i.hora_argentina desc))[1] nueva
   from instantes i left join extremos e using(codigo,hora_argentina) group by i.codigo
 ),
 facturacion as (
   select t.dia,t.cliente,sum(coalesce(a.original,b.centavos,t.precio_centavos)) original,
          sum(coalesce(a.nueva,b.centavos,t.precio_centavos)) nueva
   from retarifados.tarifas_ingreso t left join tarifas_ajustadas a using(codigo)
   left join base_confirmada b on b.codigo=t.codigo and t.dia=date '2026-12-07'
   group by t.dia,t.cliente
 ),
 deposito as (select deposito dia,cliente,count(distinct codigo) n,count(*) m,sum(precio_anterior_centavos) a,sum(precio_nuevo_centavos) b,sum(kg_anterior_x10000) k,sum(kg_nuevo_x10000) l from movimientos where deposito between inicio and fin group by 1,2),
 ajuste as (select dia,cliente,count(distinct codigo) n,count(distinct codigo) filter(where dia=primer_dia) f,count(*) m,sum(precio_anterior_centavos) a,sum(precio_nuevo_centavos) b,sum(kg_anterior_x10000) k,sum(kg_nuevo_x10000) l from movimientos group by 1,2),
 claves as (select dia,cliente from deposito union select dia,cliente from ajuste union select dia,cliente from retarifados.ingresos),
 filas as (select c.dia,jsonb_agg(jsonb_build_array(c.cliente,coalesce(i.cantidad,0),coalesce(d.n,0),coalesce(d.n,0),coalesce(d.m,0),coalesce(d.a,0),coalesce(d.b,0),coalesce(d.k,0),coalesce(d.l,0),coalesce(a.n,0),coalesce(a.f,0),coalesce(a.m,0),coalesce(a.a,0),coalesce(a.b,0),coalesce(a.k,0),coalesce(a.l,0),coalesce(b.original,0),coalesce(b.nueva,0)) order by c.cliente::text collate "C") items from claves c left join deposito d using(dia,cliente) left join ajuste a using(dia,cliente) left join retarifados.ingresos i using(dia,cliente) left join facturacion b using(dia,cliente) group by 1),
 pares as (select cliente,dia,lag(dia) over(partition by codigo order by dia) previo from (select distinct cliente,codigo,dia from movimientos) m),
 rep as (select cliente,previo,dia,count(*) veces from pares where previo is not null group by 1,2,3),
 ua as (select dia,cliente,usuario,count(distinct codigo) n,count(*) m,sum(precio_anterior_centavos) a,sum(precio_nuevo_centavos) b,sum(kg_anterior_x10000) k,sum(kg_nuevo_x10000) l from movimientos group by 1,2,3),
 uf as (select dia,jsonb_agg(jsonb_build_array(usuario,cliente,n,m,a,b,k,l) order by usuario nulls last,cliente) items from ua group by dia),
 up as (select usuario,cliente,dia,lag(dia) over(partition by usuario,codigo order by dia) previo from (select distinct usuario,cliente,codigo,dia from movimientos) m),
 ur as (select usuario,cliente,previo,dia,count(*) veces from up where previo is not null group by 1,2,3,4)
 select jsonb_build_object('facturacion_general',true,'desde',inicio,'hasta',fin,
 'clientes',(select jsonb_object_agg(id,nombre) from retarifados.clientes),
 'dias',(select jsonb_object_agg(c.dia,coalesce(f.items,'[]'::jsonb)) from retarifados.cierres c left join filas f using(dia)),
 'usuarios_dias',coalesce((select jsonb_object_agg(dia,items) from uf),'{}'::jsonb),
 'usuarios_repeticiones',coalesce((select jsonb_agg(jsonb_build_array(usuario,cliente,previo,dia,veces) order by usuario nulls last,cliente,previo,dia) from ur),'[]'::jsonb),
 'repeticiones',coalesce((select jsonb_agg(jsonb_build_array(cliente,previo,dia,veces) order by cliente::text collate "C",previo,dia) from rep),'[]'::jsonb)) into informe;
 insert into public.retarifados_resumen values(1,informe) on conflict(id) do update set datos=excluded.datos;
 return fin;
end $function$
;
-- Recupera sólo el actor de los movimientos que ya pertenecen al histórico.
-- Los ajustes históricos importados pueden tener precisión de minuto.
-- Coincidencia por código, minuto, importes y kilos, multiplicidad y actor inequívoco.
create or replace function public.retarifados_atribuir_usuarios(p_dia date,p_eventos jsonb)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare total integer; conocidos integer;
begin
 perform pg_advisory_xact_lock(730031);
 if not exists(select 1 from retarifados.cierres where dia=p_dia)
 or jsonb_typeof(p_eventos) is distinct from 'array' then raise exception 'Fecha o eventos inválidos'; end if;
 if exists(select 1 from jsonb_array_elements(p_eventos) r where (r->>0)::timestamp::date is distinct from p_dia) then raise exception 'Fecha no conciliada'; end if;
 with origen as (
   select r->>1 codigo,date_trunc('minute',(r->>0)::timestamp) minuto,(r->>2)::bigint p0,(r->>3)::bigint p1,(r->>4)::bigint k0,(r->>5)::bigint k1,
          min(nullif(btrim(r->>6),'')) usuario,count(*) n
   from jsonb_array_elements(p_eventos) r
   group by 1,2,3,4,5,6
   having count(distinct nullif(btrim(r->>6),''))=1 and count(nullif(btrim(r->>6),''))=count(*)
 ), destino as (
   select codigo,date_trunc('minute',hora_argentina) minuto,precio_anterior_centavos p0,precio_nuevo_centavos p1,kg_anterior_x10000 k0,kg_nuevo_x10000 k1,count(*) n
   from retarifados.eventos where dia=p_dia group by 1,2,3,4,5,6
 )
 update retarifados.eventos e set usuario=o.usuario
 from origen o join destino d using(codigo,minuto,p0,p1,k0,k1,n)
 where e.dia=p_dia and e.usuario is null and
 (e.codigo,date_trunc('minute',e.hora_argentina),e.precio_anterior_centavos,e.precio_nuevo_centavos,e.kg_anterior_x10000,e.kg_nuevo_x10000)=(o.codigo,o.minuto,o.p0,o.p1,o.k0,o.k1);
 -- Si la exportación manual alteró hora o cifras, el cruce conserva la atribución
 -- sólo cuando todos los movimientos de un mismo código y día tienen un solo actor
 -- y la cantidad de registros del origen coincide exactamente con la ya guardada.
 with origen as (
   select r->>1 codigo,min(nullif(btrim(r->>6),'')) usuario,count(*) n
   from jsonb_array_elements(p_eventos) r group by 1
   having count(distinct nullif(btrim(r->>6),''))=1 and count(nullif(btrim(r->>6),''))=count(*)
 ), destino as (
   select codigo,count(*) n from retarifados.eventos where dia=p_dia group by codigo
 )
 update retarifados.eventos e set usuario=o.usuario
 from origen o join destino d using(codigo,n)
 where e.dia=p_dia and e.usuario is null and e.codigo=o.codigo
 and not exists(select 1 from retarifados.eventos v where v.dia=p_dia and v.codigo=e.codigo and v.usuario is not null and v.usuario<>o.usuario);
 select count(*),count(usuario) into total,conocidos from retarifados.eventos where dia=p_dia;
 if total>0 and conocidos=0 and not exists(select 1 from jsonb_array_elements(p_eventos) r where nullif(btrim(r->>6),'') is not null) then
   raise exception 'El log no devolvió usuarios para el día';
 end if;
 update retarifados.cierres set usuarios_revisados=true where dia=p_dia;
 return jsonb_build_object('total',total,'identificados',conocidos);
end $$;
revoke all on function public.retarifados_atribuir_usuarios(date,jsonb) from public,anon,authenticated;
grant execute on function public.retarifados_atribuir_usuarios(date,jsonb) to service_role;
