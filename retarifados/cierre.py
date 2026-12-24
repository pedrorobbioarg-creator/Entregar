"""Cierra el día operativo de Buenos Aires y publica sus agregados en Supabase."""
import json
from collections import Counter
from hashlib import sha256
import os
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

AR = ZoneInfo("America/Argentina/Buenos_Aires")
ACTIVITY = "https://activity-mws.entregarweb.com/"
METABASE = "https://metabase.entregarweb.com/api/dataset"
SUPABASE = "https://zcqwusooqgctnhzhwodt.supabase.co/rest/v1/rpc/"
DIA = timedelta(days=1)
MOTIVOS = {"Retarifado", "Retarifado de envío"}


class SinRedireccion(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


HTTP = build_opener(SinRedireccion())


def post(url, cuerpo, headers, timeout=120):
    req = Request(url, data=json.dumps(cuerpo).encode(), headers={
        **headers, "Accept": "application/json", "Content-Type": "application/json",
    })
    for intento in range(3):
        try:
            with HTTP.open(req, timeout=timeout) as respuesta:
                raw = respuesta.read()
                return json.loads(raw) if raw.strip() else None
        except HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or intento == 2:
                raise
        except (TimeoutError, URLError):
            if intento == 2:
                raise
        sleep(5 * (intento + 1))


def secreto(nombre):
    valor = os.environ.get(nombre)
    if not valor:
        raise ValueError("Falta configurar el secreto de GitHub " + nombre)
    return valor


def cabeceras_supabase():
    key = secreto("SUPABASE_SECRET_KEY")
    headers = {"apikey": key}
    if key.startswith("eyJ"):
        headers["Authorization"] = "Bearer " + key
    return headers


def rpc(nombre, **params):
    return post(SUPABASE + "retarifados_" + nombre, params, cabeceras_supabase())


def ya_publicado(dia):
    # Un cierre guardado puede haber fallado antes de la publicación.
    url = (SUPABASE.removesuffix("rpc/") +
           "retarifados_resumen?id=eq.1&select=hasta:datos-%3E%3Ehasta")
    req = Request(url, headers=cabeceras_supabase())
    try:
        with HTTP.open(req, timeout=20) as respuesta:
            filas = json.loads(respuesta.read())
        return filas == [{"hasta": dia.isoformat()}]
    except (URLError, OSError, ValueError):
        print("No se pudo comprobar la publicación. Se ejecutará el cierre.", flush=True)
        return False


class Actividad:
    def __init__(self):
        self.token = None

    def consultar(self, desde, hasta):
        for intento in range(2):
            if not self.token:
                res = post(ACTIVITY+"v1/auth/login", {"name": secreto("ACTIVITY_USER"),
                           "password": secreto("ACTIVITY_PASS")}, {})
                self.token = res["access_token"]
            filtros = {"table": "shipping", "action": "update",
                       "from_date": desde.strftime("%Y-%m-%d %H:%M:%S"),
                       "to_date": hasta.strftime("%Y-%m-%d %H:%M:%S")}
            try:
                res = post(ACTIVITY+"activity/filter", filtros, {"Authorization": "Bearer "+self.token}, 300)
            except HTTPError as exc:
                if exc.code == 404:
                    return []
                if exc.code == 401 and intento == 0:
                    self.token = None
                    continue
                raise
            rows = res.get("result")
            if res.get("status") is not True or not isinstance(rows, list):
                raise ValueError("Respuesta incompleta de Log Activity")
            if len(rows) == 1 and isinstance(rows[0], list):
                rows = rows[0]
            return rows


def unidades(valor, factor):
    n = Decimal(str(valor)) * factor
    if not n.is_finite() or n != n.to_integral_value():
        raise ValueError("Importe o peso con precisión inesperada")
    return int(n)


def usuario_evento(r):
    # El actor se lee únicamente de los metadatos del evento, nunca de fields.cliente.
    claves = ("usuario", "username", "user_name", "userName", "user_username",
              "actor", "user", "created_by", "createdBy", "name_user")
    for clave in claves:
        valor = r.get(clave)
        if isinstance(valor, dict):
            valor = next((valor.get(k) for k in ("username", "user_name", "usuario", "name", "login")
                          if isinstance(valor.get(k), str) and valor[k].strip()), None)
        if isinstance(valor, str):
            valor = valor.strip()
            # No publicar emails, IDs numéricos, tokens ni otros datos de identidad.
            if re.fullmatch(r"[À-ɏ\w.-]{1,80}", valor) and not valor.isdigit():
                return valor
    return None


def movimientos(api, dia, solo_usuarios=False):
    # Los filtros del servicio no tienen offset. Esta ventana cubre tanto UTC como
    # Argentina. La fecha ISO del evento determina a qué día pertenece cada ajuste.
    inicio = datetime.combine(dia, time.min, AR)
    fin = (inicio + DIA).astimezone(timezone.utc).replace(tzinfo=None)
    cursor = inicio.replace(tzinfo=None)
    filas = []
    anteriores = Counter()
    claves_sin_usuario = set()
    while cursor < fin:
        siguiente = min(cursor + timedelta(hours=4), fin)
        # Compartir el segundo de corte evita huecos con timestamps fraccionarios.
        actuales = Counter()
        for r in api.consultar(cursor, siguiente):
            if r["description"] not in MOTIVOS:
                continue
            stamp = datetime.fromisoformat(r["creation_date"].replace("Z", "+00:00"))
            if stamp.utcoffset() is None:
                raise ValueError("Log Activity devolvió una fecha sin zona")
            local = stamp.astimezone(AR)
            if local.date() != dia:
                continue
            firma = sha256(json.dumps(r, sort_keys=True, separators=(",", ":")).encode()).digest()
            actuales[firma] += 1
            if actuales[firma] <= anteriores[firma]:
                continue
            f = r["fields"]
            if not f.get("code") or not str(f["code"]).strip():
                raise ValueError("Movimiento sin código")
            # La recuperación de actores no corrige ni vuelve a cargar las tarifas originales.
            # Acepta un valor no comparable sólo para intentar el cruce inequívoco por código/día.
            def valor(clave, alternativo, factor):
                try:
                    return unidades(f.get(clave, f.get(alternativo)), factor)
                except (ArithmeticError, ValueError, TypeError):
                    if not solo_usuarios:
                        raise
                    return None
            p0 = valor("price_anterior", "price_anterior", 100)
            p1 = valor("price_nuevo", "price", 100)
            k0 = valor("kg_anterior", "kg_anterior", 10000)
            k1 = valor("kg_nuevo", "kg", 10000)
            if not solo_usuarios and f.get("diferencia_precio") is not None and unidades(f["diferencia_precio"],100) != p1-p0:
                raise ValueError("Diferencia de precio inconsistente")
            usuario = usuario_evento(r)
            if usuario is None:
                claves_sin_usuario.update(str(k) for k in r.keys() if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", str(k)))
            filas.append([local.replace(tzinfo=None).isoformat(),str(f["code"]).strip(),p0,p1,
                          k0,k1,usuario])
        anteriores = actuales
        cursor = siguiente
    if claves_sin_usuario:
        print("Metadatos del log sin actor reconocido (sólo claves):",
              ", ".join(sorted(claves_sin_usuario)), flush=True)
    return filas


def campo(i):
    return ["field", i, None]


def mb(tabla, sel, columnas):
    result = post(METABASE, {"database":2,"type":"query","query":{"source-table":tabla,**sel}},
                  {"X-API-Key":secreto("METABASE_API_KEY")}, 240)
    data = result.get("data") or {}
    if result.get("status") != "completed" or data.get("rows_truncated") or result.get("rows_truncated"):
        raise ValueError("Metabase devolvió una consulta incompleta")
    # Las columnas agregadas carecen de field id.
    ids = [c.get("id") for c in data["cols"]]
    indices = [ids.index(col) for col in columnas]
    return [[r[i] for i in indices] for r in data["rows"]]


def buscar(tabla, columnas, valores):
    valores = sorted(set(valores))
    filas = []
    for i in range(0, len(valores), 200):
        filas += mb(tabla, {"fields":list(map(campo,columnas)),
                    "filter":["=",campo(columnas[0]),*valores[i:i+200]]}, columnas)
    return filas


def tarifas_ingresadas(filtro, ingresos):
    # La paginación por ID mantiene el mismo orden aunque haya códigos alfanuméricos.
    campos = [1249, 1256, 1255, 1268]
    tarifas = []
    por_cliente = Counter()
    codigos = set()
    ultimo = 0
    while True:
        pagina = mb(133, {"fields": list(map(campo, campos)),
                         "filter": ["and", filtro, [">", campo(1249), ultimo]],
                         "order-by": [["asc", campo(1249)]], "limit": 500}, campos)
        if not pagina:
            break
        for identificador, codigo, cliente, precio in pagina:
            if identificador <= ultimo or codigo in codigos or precio is None:
                raise ValueError("Ingresos duplicados, desordenados o sin tarifa en Metabase")
            ultimo = identificador
            codigos.add(codigo)
            por_cliente[int(cliente)] += 1
            tarifas.append([str(codigo), int(cliente), unidades(precio, 100)])
        if len(pagina) < 500:
            break
    if por_cliente != Counter({int(cliente): int(n) for cliente, n in ingresos}):
        raise ValueError("Las tarifas por cliente no concilian con los ingresos")
    return tarifas


def preparar(dia, eventos, pendientes):
    codigos = {r[1] for r in eventos}
    envios = buscar(133,[1256,1255,1252],codigos.union(pendientes))
    vistos = set()
    for r in envios:
        r[0] = str(r[0]).strip()
        if r[0] in vistos or r[1] is None:
            raise ValueError("Cruce de envíos ambiguo")
        vistos.add(r[0])
        r[1] = int(r[1])
        r[2] = str(r[2])[:10] if r[2] else None
    if codigos - vistos:
        raise ValueError("Hay envíos del log sin cruce en Metabase")
    filtro = ["and",[">=",campo(1252),dia.isoformat()],["<",campo(1252),(dia+DIA).isoformat()],
              ["not-empty",campo(1256)]]
    consulta = {"filter":filtro,"aggregation":[["distinct",campo(1256)]]}
    ingresos = mb(133,{**consulta,"breakout":[campo(1255)]},[1255,None])
    total = int(mb(133,consulta,[None])[0][0])
    if sum(int(r[1]) for r in ingresos) != total or any(r[0] is None for r in ingresos):
        raise ValueError("Los ingresos por cliente no concilian con el volumen total")
    clientes = {int(r[0]) for r in ingresos} | {r[1] for r in envios}
    nombres = buscar(155,[1437,1445],clientes)
    if {int(cid) for cid,_ in nombres} != clientes or any(not nombre for _,nombre in nombres):
        raise ValueError("Faltan nombres de clientes en Metabase")
    return {"clientes":nombres,"envios":envios,"eventos":eventos,"ingresos":ingresos,
            "total":total,"tarifas":tarifas_ingresadas(filtro, ingresos)}


def completar_usuarios(api):
    # Sólo consulta Activity; no vuelve a calcular precios ni ingresos históricos.
    # Priorizar las fechas recientes. En corridas automáticas el cierre se publica primero.
    pendientes = rpc("estado").get("usuarios_pendientes", [])
    limite = 60 if os.environ.get("GITHUB_EVENT_NAME") in ("workflow_dispatch", "push") else 10
    for dia in pendientes[:limite]:
        eventos = movimientos(api, date.fromisoformat(dia), solo_usuarios=True)
        if not any(r[6] for r in eventos):
            print(f"{dia}: no se recuperaron usuarios; quedan pendientes.", flush=True)
            continue
        resultado = rpc("atribuir_usuarios", p_dia=dia, p_eventos=eventos)
        print(f"{dia}: usuarios identificados {resultado['identificados']}/{resultado['total']}", flush=True)
        # Publicar los avances para que no dependan del final de todo el histórico.
        rpc("publicar")


def main():
    for nombre in ("ACTIVITY_USER","ACTIVITY_PASS","METABASE_API_KEY","SUPABASE_SECRET_KEY"):
        secreto(nombre)
    ayer = datetime.now(AR).date() - DIA
    estado = rpc("estado")
    if not estado["hasta"]:
        raise ValueError("Primero debe importarse el histórico")
    # Los controles posteriores omiten las consultas si el tablero ya está al día.
    # La ejecución manual y los reintentos explícitos permiten recalcular el corte.
    if (os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "push")
            and os.environ.get("GITHUB_RUN_ATTEMPT", "1") == "1"
            and estado["hasta"] == ayer.isoformat() and ya_publicado(ayer)):
        print("Cierre ya publicado:", ayer, flush=True)
        completar_usuarios(Actividad())
        return
    # Reconciliar el último día previo para capturar reintentos diferidos y recuperar huecos.
    dia = min(date.fromisoformat(estado["hasta"]), ayer)
    api = Actividad()
    while dia <= ayer:
        datos = preparar(dia, movimientos(api,dia), estado["pendientes"])
        rpc("cargar", p_dia=dia.isoformat(), p_datos=datos)
        print(f"{dia}: {len(datos['eventos'])} movimientos y {datos['total']} ingresos", flush=True)
        dia += DIA
        if dia <= ayer:
            estado = rpc("estado")
    if rpc("publicar") != ayer.isoformat():
        raise ValueError("El corte publicado difiere del cierre esperado")
    print("Cierre publicado:", ayer, flush=True)
    completar_usuarios(api)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        operaciones = {
            ACTIVITY + "v1/auth/login": "Activity (inicio de sesión)",
            ACTIVITY + "activity/filter": "Activity (consulta del log)",
            METABASE: "Metabase (consulta de datos)",
            **{SUPABASE + "retarifados_" + nombre: "Supabase (" + nombre + ")"
               for nombre in ("estado", "cargar", "publicar", "atribuir_usuarios")},
        }
        operacion = operaciones.get(exc.geturl(), "servicio externo")
        contexto = ""
        if exc.geturl() == METABASE and exc.code in (401, 403):
            # Registrar solo la categoría del error; la respuesta puede contener datos privados.
            cuerpo = exc.read(8192).lower()
            if exc.headers.get("cf-mitigated") == "challenge":
                contexto = " (verificación de Cloudflare)"
            elif b"cloudfront" in cuerpo:
                contexto = " (página de denegación de CloudFront)"
            elif b"cloudflare" in cuerpo:
                contexto = " (página de denegación de Cloudflare)"
            elif exc.headers.get_content_type() == "text/html":
                contexto = " (página HTML de acceso denegado)"
            elif b"api key" in cuerpo or b"api-key" in cuerpo:
                contexto = " (la respuesta menciona la clave de API)"
            elif b"permission" in cuerpo or b"permis" in cuerpo:
                contexto = " (la respuesta indica falta de permisos)"
            else:
                contexto = " (sin detalle adicional identificable)"
        sys.exit(f"Cierre interrumpido: {operacion} respondió HTTP {exc.code}{contexto}")
    except (ValueError, URLError, KeyError, TimeoutError) as exc:
        sys.exit("Cierre interrumpido: " + str(exc))
