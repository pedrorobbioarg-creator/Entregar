create schema retarifados;
revoke all on schema retarifados from public, anon, authenticated;
grant usage on schema retarifados to service_role;
create table retarifados.clientes(id bigint primary key, nombre text not null);
create table retarifados.envios(codigo text primary key, cliente bigint not null references retarifados.clientes, deposito date);
create index envios_deposito on retarifados.envios(deposito,cliente);
create table retarifados.cierres(dia date primary key, actualizado timestamptz not null default now());
create table retarifados.eventos(dia date not null references retarifados.cierres, orden integer not null,
  codigo text not null references retarifados.envios, hora_argentina timestamp not null,
  precio_anterior_centavos bigint not null, precio_nuevo_centavos bigint not null,
  kg_anterior_x10000 bigint not null, kg_nuevo_x10000 bigint not null,
  primary key(dia,orden),check(hora_argentina::date=dia));
create index eventos_codigo on retarifados.eventos(codigo,dia);
create table retarifados.ingresos(dia date not null references retarifados.cierres, cliente bigint not null references retarifados.clientes, cantidad integer not null check(cantidad>=0),primary key(dia,cliente));
grant select,insert,update,delete on all tables in schema retarifados to service_role;

create table retarifados.tarifas_ingreso (
  dia date not null references retarifados.cierres,
  codigo text not null,
  cliente bigint not null references retarifados.clientes,
  precio_centavos bigint not null,
  primary key (dia, codigo)
);
grant select,insert,update,delete on retarifados.tarifas_ingreso to service_role;

create table public.retarifados_resumen(id smallint primary key check(id=1), datos jsonb not null);
alter table public.retarifados_resumen enable row level security;
revoke all on public.retarifados_resumen from public,anon,authenticated;
grant select on public.retarifados_resumen to anon,authenticated;
grant select, insert, update on public.retarifados_resumen to service_role;
create policy lectura_resumen on public.retarifados_resumen for select to anon,authenticated using(id=1);

create function public.retarifados_estado() returns jsonb language sql stable security invoker set search_path='' as $$
 select jsonb_build_object('hasta',(select max(dia) from retarifados.cierres),
 'pendientes',coalesce((select jsonb_agg(codigo order by codigo) from retarifados.envios where deposito is null),'[]'::jsonb))
$$;
create function public.retarifados_cargar(p_dia date,p_datos jsonb) returns void language plpgsql security invoker set search_path='' as $$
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
 insert into retarifados.eventos select p_dia,n,r->>1,(r->>0)::timestamp,(r->>2)::bigint,(r->>3)::bigint,(r->>4)::bigint,(r->>5)::bigint
 from jsonb_array_elements(p_datos->'eventos') with ordinality e(r,n);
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
end $$;

create function public.retarifados_publicar() returns date language plpgsql security invoker set search_path='' as $$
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
 with movimientos as materialized (
 select e.*,s.cliente,s.deposito,min(e.dia) over(partition by e.codigo) primer_dia from retarifados.eventos e join retarifados.envios s using(codigo)),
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
   select t.dia,t.cliente,sum(coalesce(a.original,t.precio_centavos)) original,
          sum(coalesce(a.nueva,t.precio_centavos)) nueva
   from retarifados.tarifas_ingreso t left join tarifas_ajustadas a using(codigo)
   group by t.dia,t.cliente
 ),
 deposito as (select deposito dia,cliente,count(distinct codigo) n,count(*) m,sum(precio_anterior_centavos) a,sum(precio_nuevo_centavos) b,sum(kg_anterior_x10000) k,sum(kg_nuevo_x10000) l from movimientos where deposito between inicio and fin group by 1,2),
 ajuste as (select dia,cliente,count(distinct codigo) n,count(distinct codigo) filter(where dia=primer_dia) f,count(*) m,sum(precio_anterior_centavos) a,sum(precio_nuevo_centavos) b,sum(kg_anterior_x10000) k,sum(kg_nuevo_x10000) l from movimientos group by 1,2),
 claves as (select dia,cliente from deposito union select dia,cliente from ajuste union select dia,cliente from retarifados.ingresos),
 filas as (select c.dia,jsonb_agg(jsonb_build_array(c.cliente,coalesce(i.cantidad,0),coalesce(d.n,0),coalesce(d.n,0),coalesce(d.m,0),coalesce(d.a,0),coalesce(d.b,0),coalesce(d.k,0),coalesce(d.l,0),coalesce(a.n,0),coalesce(a.f,0),coalesce(a.m,0),coalesce(a.a,0),coalesce(a.b,0),coalesce(a.k,0),coalesce(a.l,0),coalesce(b.original,0),coalesce(b.nueva,0)) order by c.cliente::text collate "C") items from claves c left join deposito d using(dia,cliente) left join ajuste a using(dia,cliente) left join retarifados.ingresos i using(dia,cliente) left join facturacion b using(dia,cliente) group by 1),
 pares as (select cliente,dia,lag(dia) over(partition by codigo order by dia) previo from (select distinct cliente,codigo,dia from movimientos) m),
 rep as (select cliente,previo,dia,count(*) veces from pares where previo is not null group by 1,2,3)
 select jsonb_build_object('facturacion_general',true,'desde',inicio,'hasta',fin,
 'clientes',(select jsonb_object_agg(id,nombre) from retarifados.clientes),
 'dias',(select jsonb_object_agg(c.dia,coalesce(f.items,'[]'::jsonb)) from retarifados.cierres c left join filas f using(dia)),
 'repeticiones',coalesce((select jsonb_agg(jsonb_build_array(cliente,previo,dia,veces) order by cliente::text collate "C",previo,dia) from rep),'[]'::jsonb)) into informe;
 insert into public.retarifados_resumen values(1,informe) on conflict(id) do update set datos=excluded.datos;
 return fin;
end $$;
revoke all on function public.retarifados_estado(),public.retarifados_cargar(date,jsonb),public.retarifados_publicar() from public,anon,authenticated;
grant execute on function public.retarifados_estado(),public.retarifados_cargar(date,jsonb),public.retarifados_publicar() to service_role;
notify pgrst, 'reload schema';