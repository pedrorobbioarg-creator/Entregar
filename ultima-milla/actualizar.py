"""Regenera el resumen público de Posadas (SPS1) desde el histórico privado."""
import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path


CAMPOS = "fecha;ruta;centro;facility;vehiculo;operaciones;despachos;sin_log;fecha_corregida;metabase;revisar".split(";")
CENTRO_PUBLICO = "SPS1"
PENDIENTE = "Sin confirmar"
# Solo categorías públicas. Una patente o un nombre en esta columna detiene la carga.
VEHICULOS = {
    "Automovil", "Automóvil", "Camioneta", "Camioneta Branding", "Camioneta H&B",
    "Camioneta SDD", "Chasis", "Chasis Liviano", "Chasis Mediano",
    "Chasis Mediano con Pala", "Fiorino", "Utilitario Largo", "Utilitario mediano",
}


def fecha(valor):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", valor):
        raise ValueError("se requiere una fecha AAAA-MM-DD")
    return date.fromisoformat(valor).isoformat()


def cantidad(valor):
    if not valor:
        return None
    if not re.fullmatch(r"[0-9]{1,9}", valor):
        raise ValueError("la cantidad debe ser un entero no negativo o quedar vacía")
    return int(valor)


def agrupar(archivo):
    grupos = defaultdict(lambda: [0] * 11)
    vistas = set()
    with archivo.open(encoding="utf-8-sig", newline="") as entrada:
        filas = csv.reader(entrada, delimiter=";", strict=True)
        if next(filas, None) != CAMPOS:
            raise ValueError("encabezado incorrecto. Se espera " + ";".join(CAMPOS))
        for fila in filas:
            try:
                if len(fila) != len(CAMPOS):
                    raise ValueError("se requieren 11 columnas")
                dia, ruta, centro, sitio, vehiculo, op, desp, *flags = map(str.strip, fila)
                dia = fecha(dia)
                sitio = sitio or PENDIENTE
                if not re.fullmatch(r"[0-9]{1,18}", ruta) or int(ruta) == 0:
                    raise ValueError("ruta no válida")
                if int(ruta) in vistas:
                    raise ValueError("ruta duplicada en el histórico")
                vistas.add(int(ruta))
                if not re.fullmatch(r"S[A-Z]{2,3}[0-9]{1,2}", centro):
                    raise ValueError("código de Service Center no válido")
                if sitio != PENDIENTE and not re.fullmatch(r"[ES][A-Z]{2,3}[0-9]{1,2}", sitio):
                    raise ValueError("código de facility no válido")
                if vehiculo not in VEHICULOS:
                    raise ValueError("revisar la categoría de vehículo")
                if any(x not in ("0", "1") for x in flags):
                    raise ValueError("los cuatro indicadores deben ser 0 o 1")
                sin_log, corregida, metabase, revisar = map(int, flags)
                op, desp = cantidad(op), cantidad(desp)
                if centro != CENTRO_PUBLICO:
                    continue
                distintas = op is not None and desp is not None and op != desp
                valores = (1, op or 0, desp or 0, op is not None, desp is not None,
                           sitio == PENDIENTE, corregida, sin_log, distintas, metabase, revisar)
                totales = grupos[dia, centro, sitio, vehiculo]
                for i, valor in enumerate(valores):
                    totales[i] += valor
            except ValueError as error:
                raise ValueError(f"línea {filas.line_num} · {error}") from None
    if not grupos:
        raise ValueError("sin rutas del centro publicado")
    dias = defaultdict(list)
    for (dia, centro, sitio, vehiculo), totales in sorted(grupos.items()):
        dias[dia].append([centro, sitio, vehiculo, *totales])
    return dias


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("historico", type=Path)
    parser.add_argument("--salida", type=Path, default=Path("datos.json"))
    parser.add_argument("--corte", type=fecha, required=True)
    parser.add_argument("--desde", type=fecha)
    parser.add_argument("--hasta", type=fecha, required=True)
    parser.add_argument("--preliminares", nargs="+", default=[], metavar="AAAA-MM")
    parser.add_argument("--parciales", nargs="+", default=[], type=fecha, metavar="AAAA-MM-DD")
    args = parser.parse_args()
    try:
        if args.salida.suffix != ".json" or args.historico.resolve() == args.salida.resolve():
            raise ValueError("elegí una salida .json distinta del histórico")
        dias = agrupar(args.historico)
        desde = args.desde or min(dias)
        if not desde <= min(dias) <= max(dias) <= args.hasta <= args.corte:
            raise ValueError("el período debe contener todo el histórico y terminar a más tardar en el corte")
        for mes in args.preliminares:
            if not desde[:7] <= fecha(mes + "-01")[:7] <= args.hasta[:7]:
                raise ValueError("mes preliminar fuera del período")
        if any(not desde <= dia <= args.hasta for dia in args.parciales):
            raise ValueError("día parcial fuera del período")
        info = dict(version=1, centro=CENTRO_PUBLICO, corte=args.corte, desde=desde, hasta=args.hasta,
                    preliminares=sorted(set(args.preliminares)), parciales=sorted(set(args.parciales)))
        lineas = [json.dumps(info, ensure_ascii=False)[:-1] + ', "dias": {']
        for dia, filas in dias.items():
            compacto = json.dumps(filas, ensure_ascii=False, separators=(",", ":"))
            lineas.append(f'"{dia}":' + compacto + ",")
        lineas[-1] = lineas[-1][:-1]
        args.salida.write_text("\n".join(lineas) + "\n}}\n", encoding="utf-8", newline="\n")
        print(f"{sum(f[3] for filas in dias.values() for f in filas)} viajes en {len(dias)} días con registros.")
    except (ValueError, OSError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
