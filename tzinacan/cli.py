"""Uso por línea de comandos.

Ejemplos:
    python -m tzinacan.cli --entrada "D:\\Grabaciones" --salida "D:\\Depuración"
    python -m tzinacan.cli --evaluar "D:\\Depuración" --calibrar
    python -m tzinacan.cli --raven "D:\\Tablas Raven" --entrada "D:\\Grabaciones"
"""

from __future__ import annotations

import argparse
import multiprocessing
import sys
from dataclasses import fields
from pathlib import Path

from .core.config import OPCIONES_ESPECTROGRAMAS, Parametros
from .core.evaluacion import ErrorEvaluacion, calibrar, evaluar_carpeta, texto_calibracion
from .core.lote import ARCHIVO_CONFIG, ErrorLote, Progreso, depurar, procesos_por_defecto
from .core.raven import ErrorRaven, comparar_carpeta, texto_comparacion

# Parámetros que se exponen como opciones --nombre-con-guiones
_NUMERICOS = [f for f in fields(Parametros) if f.type in ("float", "int")]


def construir_parser() -> argparse.ArgumentParser:
    """Define las opciones de la línea de comandos."""
    ap = argparse.ArgumentParser(
        prog="python -m tzinacan.cli",
        description="Depura grabaciones de murciélagos (WAV o FLAC, de cualquier detector): clasifica cada una como "
                    "murciélago, revisar o ruido. Los originales nunca se modifican.")
    ap.add_argument("--entrada", type=Path,
                    help="carpeta con las grabaciones (se buscan .wav y .flac en subcarpetas)")
    ap.add_argument("--salida", type=Path,
                    help="carpeta donde se guardan tablas, copias y espectrogramas")
    ap.add_argument("--evaluar", type=Path, metavar="CARPETA_SALIDA",
                    help="compara las decisiones manuales de una depuración anterior con "
                         "las automáticas (no necesita --entrada ni --salida)")
    ap.add_argument("--calibrar", action="store_true",
                    help="con --evaluar: prueba combinaciones de parámetros y muestra las que "
                         "menos fallan; con --guardar-config guarda la mejor")
    ap.add_argument("--raven", type=Path, metavar="CARPETA_TABLAS",
                    help="compara el detector con tablas de selección de Raven Pro (pulsos "
                         "marcados a mano); las grabaciones se buscan en --entrada")
    ap.add_argument("--config", type=Path,
                    help="JSON de parámetros (de 'Guardar configuración' o configuracion_usada.json)")
    ap.add_argument("--guardar-config", type=Path, metavar="JSON",
                    help="guarda los parámetros resultantes en este JSON y termina")
    ap.add_argument("--procesos", type=int, default=procesos_por_defecto(),
                    help="procesos en paralelo (por defecto: núcleos - 1 = %(default)s)")
    ap.add_argument("--sin-copias", action="store_true",
                    help="no copiar las grabaciones a carpetas por categoría")
    ap.add_argument("--espectrogramas", choices=OPCIONES_ESPECTROGRAMAS,
                    help="categorías para las que se generan PNG (por defecto: revisar)")
    ap.add_argument("--sin-filtro", action="store_true",
                    help="desactiva el filtro pasa-altas en f_min")
    ap.add_argument("--sin-insectos", action="store_true",
                    help="no mandar a revisar los archivos cuyos pulsos parecen de insecto")
    ap.add_argument("--silencioso", action="store_true", help="no mostrar cada archivo")

    grupo = ap.add_argument_group("parámetros de detección")
    base = Parametros()
    for f in _NUMERICOS:
        grupo.add_argument("--" + f.name.replace("_", "-"), type=float, metavar="N",
                           help=f"{f.metadata['etiqueta']} (por defecto {getattr(base, f.name)})")
    return ap


def parametros_desde_args(args: argparse.Namespace) -> Parametros:
    """Combina el JSON (si se dio) con las opciones de la línea de comandos."""
    if args.config:
        p = Parametros.cargar_json(args.config)
    elif args.evaluar and (args.evaluar / ARCHIVO_CONFIG).is_file():
        p = Parametros.cargar_json(args.evaluar / ARCHIVO_CONFIG)  # los de esa corrida
    else:
        p = Parametros()
    datos = p.a_dict()
    for f in _NUMERICOS:
        valor = getattr(args, f.name)
        if valor is not None:
            datos[f.name] = valor
    if args.sin_copias:
        datos["copiar_archivos"] = False
    if args.espectrogramas:
        datos["espectrogramas"] = args.espectrogramas
    if args.sin_filtro:
        datos["filtro_paso_alto"] = False
    if args.sin_insectos:
        datos["detectar_insectos"] = False
    return Parametros.desde_dict(datos)


def evaluar_y_calibrar(args: argparse.Namespace, p: Parametros) -> int:
    """Modo --evaluar [--calibrar]."""
    try:
        try:
            print("===== EVALUACIÓN (decisiones manuales vs. automáticas) =====")
            print(evaluar_carpeta(args.evaluar).texto())
        except ErrorEvaluacion as e:
            print(e)
            if not args.calibrar:
                return 1
        if args.calibrar:
            print("\n===== CALIBRACIÓN =====")
            print("Cuenta solo los archivos que revisaste como murciélago o ruido. Costo = "
                  "perdidos × 2 + falsos × 1 + mandados a revisar × 0.2")
            cal = calibrar(args.evaluar, p)
            print(texto_calibracion(cal))
            if args.guardar_config:
                cal.mejor.parametros.guardar_json(args.guardar_config)
                print(f"\nMejor combinación guardada en {args.guardar_config}")
    except ErrorEvaluacion as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada. Devuelve 0 si terminó bien, 1 si hubo un error, 130 si se canceló."""
    # La consola de Windows puede no estar en UTF-8: evita errores con acentos
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(errors="replace")

    parser = construir_parser()
    args = parser.parse_args(argv)
    if args.calibrar and not args.evaluar:
        parser.error("--calibrar se usa junto con --evaluar CARPETA_SALIDA")
    if args.raven and not args.entrada:
        parser.error("--raven necesita --entrada (carpeta donde están las grabaciones marcadas)")
    if (not args.evaluar and not args.raven and not args.guardar_config
            and not (args.entrada and args.salida)):
        parser.error("indica --entrada y --salida (o --evaluar CARPETA_SALIDA, o --raven)")
    try:
        p = parametros_desde_args(args)
    except (OSError, ValueError) as e:
        print(f"Error al leer la configuración: {e}", file=sys.stderr)
        return 1
    problemas = p.validar()
    if problemas:
        print("Parámetros no válidos: " + " ".join(problemas), file=sys.stderr)
        return 1
    if args.evaluar:
        return evaluar_y_calibrar(args, p)
    if args.raven:
        try:
            print("===== COMPARACIÓN CON TABLAS DE RAVEN =====", flush=True)
            print(texto_comparacion(comparar_carpeta(args.raven, args.entrada, p)))
        except ErrorRaven as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        return 0
    if args.guardar_config:
        p.guardar_json(args.guardar_config)
        print(f"Configuración guardada en {args.guardar_config}")
        return 0

    def mostrar(pr: Progreso) -> None:
        if not args.silencioso:
            f = pr.fila
            print(f"[{pr.hechos}/{pr.total}] {f['ruta_relativa']} -> {f['decision']} ({f['motivo']})",
                  flush=True)

    try:
        resumen = depurar(args.entrada, args.salida, p, progreso=mostrar,
                          procesos=args.procesos)
    except ErrorLote as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelado por el usuario.", file=sys.stderr)
        return 130
    print("\n===== RESUMEN =====")
    print(resumen.texto())
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
