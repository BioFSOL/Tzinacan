"""Procesamiento por lotes: búsqueda de archivos, análisis (en paralelo) y salidas.

Salidas en la carpeta elegida:
  * ``resultados_depuracion.csv`` — una fila por archivo;
  * ``pulsos_detectados.csv`` — una fila por evento;
  * ``murcielago/``, ``revisar/``, ``ruido/``, ``error/`` — copias de los WAV,
    conservando las subcarpetas de origen;
  * ``espectrogramas/`` — PNG de las categorías elegidas;
  * ``configuracion_usada.json`` — parámetros de la corrida.

Regla inviolable: los archivos originales solo se abren en modo lectura; nunca
se mueven, renombran, modifican ni borran. Todo lo que se escribe o borra
está dentro de la carpeta de salida.
"""

from __future__ import annotations

import csv
import json
import math
import os
import shutil
import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from .. import __version__
from .config import Parametros
from .deteccion import DECISIONES, Evento, ResultadoAnalisis, analizar, decidir
from .wav_guano import EXTENSIONES_AUDIO, leer_audio

ARCHIVO_RESULTADOS = "resultados_depuracion.csv"
ARCHIVO_PULSOS = "pulsos_detectados.csv"
ARCHIVO_CONFIG = "configuracion_usada.json"
CARPETA_PNG = "espectrogramas"
CATEGORIAS = DECISIONES  # murcielago, revisar, ruido, error

# Qué categorías se grafican según la opción "espectrogramas"
GRAFICAR = {
    "ninguno": (),
    "revisar": ("revisar",),
    "revisar_y_ruido": ("revisar", "ruido"),
    "todos": ("murcielago", "revisar", "ruido"),
}

# Columnas de resultados_depuracion.csv, en orden
COLUMNAS_RESULTADOS = [
    "archivo", "ruta_relativa", "fecha_hora", "coordenadas", "duracion_s", "fs_khz",
    "n_eventos", "n_pulsos_validos", "f_pico_mediana_khz", "f_max_mediana_khz",
    "f_min_mediana_khz", "fc_mediana_khz", "ancho_banda_mediano_khz",
    "pendiente_mediana_khz_ms", "dur_mediana_ms", "tipo_pulso", "n_llamadas",
    "dur_llamada_mediana_ms", "intervalo_mediano_ms", "dispersion_intervalo",
    "fraccion_banda_estrecha", "fraccion_en_sonidos_largos", "sospecha_insecto",
    "fraccion_activa", "planitud_fondo", "fraccion_saturada", "decision", "motivo",
    "decision_manual",
]
COLUMNAS_BOOLEANAS = ("valido", "sospecha_insecto")
COLUMNAS_TEXTO = ("decision_manual", "motivo",
                  "tipo_pulso", "tipo")

COLUMNAS_PULSOS = [
    "archivo", "ruta_relativa", "n_evento", "t_inicio_s", "t_fin_s", "t_pico_s", "dur_ms",
    "snr_db", "f_pico_khz", "f_max_khz", "f_min_khz", "planitud", "f_inicio_khz",
    "f_final_khz", "ancho_banda_khz", "fc_khz", "pendiente_khz_ms", "tipo", "contraste_db",
    "contraste_fm_db", "descenso_khz_ms", "actividad_vecina", "valido",
]


class ErrorLote(Exception):
    """Problema con las carpetas o archivos del lote (mensaje para el usuario)."""


@dataclass
class ResultadoArchivo:
    """Resultado del procesamiento de un archivo."""

    fila: dict
    eventos: list[Evento] = field(default_factory=list)
    analisis: ResultadoAnalisis | None = None
    png: str = ""  # ruta del PNG generado (vacía si no se graficó)


@dataclass
class Progreso:
    """Aviso de avance que se entrega después de cada archivo."""

    hechos: int
    total: int
    fila: dict


@dataclass
class Resumen:
    """Resumen de una corrida."""

    total: int
    procesados: int
    conteos: dict[str, int]
    cancelado: bool
    segundos: float
    salida: Path
    avisos: list[str] = field(default_factory=list)

    def texto(self) -> str:
        """Resumen legible en español."""
        lineas = [f"Archivos procesados: {self.procesados} de {self.total}"
                  + (" (cancelado)" if self.cancelado else "")]
        for c in CATEGORIAS:
            lineas.append(f"  {c:11s} {self.conteos.get(c, 0)}")
        lineas.append(f"Tiempo: {self.segundos:.1f} s")
        lineas.append(f"Resultados en: {self.salida}")
        lineas += [f"Aviso: {a}" for a in self.avisos]
        return "\n".join(lineas)


# ---------------------------------------------------------------------------
# Búsqueda de archivos y validación de carpetas
# ---------------------------------------------------------------------------

def _dentro_de(hijo: Path, padre: Path) -> bool:
    """True si ``hijo`` es ``padre`` o está dentro de él (rutas ya resueltas)."""
    return hijo == padre or padre in hijo.parents


def validar_carpetas(entrada: str | Path, salida: str | Path) -> tuple[Path, Path]:
    """Resuelve y valida las carpetas. La salida puede estar dentro de la entrada
    (se excluye de la búsqueda) pero no puede ser la misma ni contenerla."""
    entrada = Path(entrada).expanduser().resolve()
    salida = Path(salida).expanduser().resolve()
    if not entrada.is_dir():
        raise ErrorLote(f"No existe la carpeta de grabaciones: {entrada}")
    if salida == entrada:
        raise ErrorLote("La carpeta de salida no puede ser la misma que la de grabaciones.")
    if _dentro_de(entrada, salida):
        raise ErrorLote("La carpeta de grabaciones no puede estar dentro de la carpeta de salida.")
    return entrada, salida


def buscar_wavs(entrada: str | Path, excluir: str | Path | None = None) -> list[Path]:
    """Busca recursivamente grabaciones .wav y .flac (sin distinguir mayúsculas).

    Excluye la carpeta ``excluir`` (la de salida) si está dentro de la entrada.
    Devuelve las rutas ordenadas.
    """
    entrada = Path(entrada).resolve()
    excluida = Path(excluir).resolve() if excluir else None
    encontrados: list[Path] = []
    for raiz, carpetas, archivos in os.walk(entrada):
        raiz_p = Path(raiz)
        if excluida is not None:
            carpetas[:] = [c for c in carpetas if (raiz_p / c).resolve() != excluida]
        carpetas.sort(key=str.lower)
        encontrados += [raiz_p / a for a in archivos if a.lower().endswith(EXTENSIONES_AUDIO)]
    return sorted(encontrados, key=lambda r: str(r).lower())


# ---------------------------------------------------------------------------
# Análisis de un archivo
# ---------------------------------------------------------------------------

def _mediana(valores: list[float], decimales: int) -> float | None:
    """Mediana redondeada, o None si no hay valores."""
    return round(float(np.median(valores)), decimales) if valores else None


def categoria_final(fila: dict) -> str:
    """Categoría vigente: la decisión manual si existe, si no la automática."""
    return fila.get("decision_manual") or fila.get("decision") or "error"


FS_MINIMA_KHZ = 96.0  # por debajo, la grabación no cubre bien los ultrasonidos


def procesar_archivo(ruta: Path, raiz: Path, p: Parametros,
                     con_espectrograma: bool = False) -> ResultadoArchivo:
    """Analiza un archivo y arma su fila de resultados. Nunca lanza excepciones:
    si el archivo no se puede leer devuelve decisión "error" con el mensaje."""
    try:
        relativa = ruta.relative_to(raiz).as_posix()
    except ValueError:
        relativa = ruta.name
    fila: dict = {c: None for c in COLUMNAS_RESULTADOS}
    fila.update(archivo=ruta.name, ruta_relativa=relativa, decision_manual="")

    try:
        wav = leer_audio(ruta, p.expansion_temporal)
        fecha_hora, coordenadas = wav.fecha_hora, wav.coordenadas
        try:
            res = analizar(wav, p, con_espectrograma=con_espectrograma)
        finally:
            wav.cerrar()
        d = decidir(res, p)
    except MemoryError:
        fila.update(decision="error", motivo="memoria insuficiente para analizar el archivo")
        return ResultadoArchivo(fila=fila)
    except Exception as e:  # cualquier problema del archivo se reporta, no detiene el lote
        fila.update(decision="error", motivo=str(e) or type(e).__name__)
        return ResultadoArchivo(fila=fila)
    if res.fs / 1000 < FS_MINIMA_KHZ:
        d.motivo += (f"; frecuencia de muestreo de solo {res.fs / 1000:g} kHz: si la grabación "
                     "está en expansión temporal, ajusta «Expansión temporal»")

    val = res.validos
    tren = d.detalles["tren"]
    r = lambda v, n=1: None if v is None else round(v, n)  # noqa: E731
    fila.update(
        fecha_hora=fecha_hora,
        coordenadas=coordenadas,
        duracion_s=round(res.duracion_s, 2),
        fs_khz=round(res.fs / 1000, 3),
        n_eventos=len(res.eventos),
        n_pulsos_validos=len(val),
        f_pico_mediana_khz=_mediana([e.f_pico_khz for e in val], 1),
        f_max_mediana_khz=_mediana([e.f_max_khz for e in val], 1),
        f_min_mediana_khz=_mediana([e.f_min_khz for e in val], 1),
        fc_mediana_khz=r(tren.fc_khz),
        ancho_banda_mediano_khz=r(tren.ancho_banda_khz),
        pendiente_mediana_khz_ms=r(tren.pendiente_khz_ms, 2),
        dur_mediana_ms=_mediana([e.dur_ms for e in val], 1),
        n_llamadas=tren.n_llamadas,
        dur_llamada_mediana_ms=r(tren.dur_llamada_ms),
        intervalo_mediano_ms=r(tren.intervalo_ms),
        dispersion_intervalo=r(tren.dispersion_intervalo, 3),
        fraccion_banda_estrecha=r(tren.fraccion_banda_estrecha, 3),
        fraccion_en_sonidos_largos=r(tren.fraccion_en_largos, 3),
        tipo_pulso=tren.tipo,
        sospecha_insecto=tren.sospecha_insecto,
        fraccion_activa=round(res.fraccion_activa, 3),
        planitud_fondo=round(res.planitud_fondo, 4),
        fraccion_saturada=round(res.fraccion_saturada, 4),
        decision=d.decision,
        motivo=d.motivo,
    )
    return ResultadoArchivo(fila=fila, eventos=res.eventos, analisis=res)


def analizar_lote(archivos: list[Path], raiz: Path, p: Parametros,
                  cancelado: Callable[[], bool] | None = None) -> Iterator[ResultadoArchivo]:
    """Procesa los archivos uno por uno (en serie) y entrega cada resultado,
    sin escribir salidas."""
    for ruta in archivos:
        if cancelado is not None and cancelado():
            return
        yield procesar_archivo(ruta, raiz, p)


def ruta_png(salida: Path, relativa: str) -> Path:
    """PNG de un archivo, conservando sus subcarpetas para evitar choques de nombres."""
    return salida / CARPETA_PNG / Path(relativa).with_suffix(".png")


def tarea_archivo(ruta: Path, raiz: Path, salida: Path, p: Parametros,
                  manual: str) -> ResultadoArchivo:
    """Trabajo de un proceso: analiza el archivo y, si su categoría se grafica,
    genera el PNG. Devuelve el resultado sin el análisis completo (para que el
    traspaso entre procesos sea liviano)."""
    graficar = GRAFICAR.get(p.espectrogramas, ())
    r = procesar_archivo(ruta, raiz, p, con_espectrograma=bool(graficar))
    r.fila["decision_manual"] = manual
    destino = ruta_png(salida, r.fila["ruta_relativa"])
    if r.analisis is not None and categoria_final(r.fila) in graficar:
        from .graficos import guardar_espectrograma  # importa matplotlib solo si hace falta
        titulo = f"{r.fila['ruta_relativa']}  |  {r.fila['decision']}: {r.fila['motivo']}"
        if manual:
            titulo += f"  |  decisión manual: {manual}"
        try:
            guardar_espectrograma(r.analisis.espectrograma, r.eventos, destino, titulo)
            r.png = str(destino)
        except Exception as e:
            r.fila["motivo"] += f" (no se pudo graficar: {e})"
    elif destino.exists():
        destino.unlink()  # PNG de una corrida anterior que ya no corresponde
    r.analisis = None
    return r


# ---------------------------------------------------------------------------
# Lectura y escritura de tablas
# ---------------------------------------------------------------------------

def _a_texto(valor) -> str:
    """Formatea un valor para CSV: booleanos como sí/no, None vacío."""
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    if isinstance(valor, float):
        return "" if math.isnan(valor) else repr(round(valor, 6))
    return str(valor)


def escribir_csv(ruta: Path, filas: list[dict], columnas: list[str]) -> Path:
    """Escribe un CSV en UTF-8 con BOM (Excel en Windows muestra bien los acentos).

    Escribe primero a un archivo temporal. Si el destino está abierto en Excel
    (bloqueado), guarda con otro nombre y lo devuelve.
    """
    tmp = ruta.with_name(ruta.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(columnas)
        for fila in filas:
            w.writerow([_a_texto(fila.get(c)) for c in columnas])
    try:
        os.replace(tmp, ruta)
        return ruta
    except PermissionError:
        alterna = ruta.with_name(f"{ruta.stem}_{datetime.now():%Y%m%d_%H%M%S}{ruta.suffix}")
        os.replace(tmp, alterna)
        return alterna


def _de_texto(columna: str, texto: str):
    """Convierte un valor leído del CSV a su tipo."""
    if columna in COLUMNAS_BOOLEANAS:
        return texto.strip().lower() in ("sí", "si", "true", "verdadero", "1")
    if columna in COLUMNAS_TEXTO:
        return texto
    if texto == "":
        return None
    try:
        return int(texto)
    except ValueError:
        pass
    try:
        return float(texto)
    except ValueError:
        return texto


def leer_resultados(salida: str | Path) -> list[dict]:
    """Lee ``resultados_depuracion.csv`` de una carpeta de salida (lista vacía si no existe)."""
    ruta = Path(salida) / ARCHIVO_RESULTADOS
    if not ruta.exists():
        return []
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        filas = []
        for crudo in csv.DictReader(f):
            fila = {c: _de_texto(c, crudo.get(c) or "") for c in COLUMNAS_RESULTADOS}
            for c in ("archivo", "ruta_relativa", "fecha_hora", "coordenadas", "decision"):
                fila[c] = crudo.get(c) or ""
            filas.append(fila)
    return filas


def leer_pulsos(salida: str | Path) -> list[dict]:
    """Lee ``pulsos_detectados.csv`` (lista vacía si no existe)."""
    ruta = Path(salida) / ARCHIVO_PULSOS
    if not ruta.exists():
        return []
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        filas = []
        for crudo in csv.DictReader(f):
            fila = {c: _de_texto(c, crudo.get(c) or "") for c in COLUMNAS_PULSOS}
            fila["archivo"] = crudo.get("archivo", "")
            fila["ruta_relativa"] = crudo.get("ruta_relativa", "")
            filas.append(fila)
    return filas


def filas_pulsos(fila: dict, eventos: list[Evento]) -> list[dict]:
    """Filas de pulsos_detectados.csv de un archivo."""
    salida = []
    for k, e in enumerate(eventos, start=1):
        d = {c: (round(v, 4) if isinstance(v, float) else v) for c, v in e.a_dict().items()}
        d.update(archivo=fila["archivo"], ruta_relativa=fila["ruta_relativa"], n_evento=k)
        salida.append(d)
    return salida


# ---------------------------------------------------------------------------
# Copias por categoría
# ---------------------------------------------------------------------------

def ruta_copia(salida: Path, categoria: str, relativa: str) -> Path:
    """Destino de la copia de un archivo en su categoría."""
    return salida / categoria / Path(relativa)


def colocar_copia(original: Path | None, salida: Path, relativa: str, categoria: str) -> Path | None:
    """Deja la copia del archivo en ``categoria`` y quita las que hubiera en
    otras categorías (de corridas anteriores o decisiones corregidas).

    Si ``original`` es None o ya no existe pero hay una copia en otra
    categoría, se mueve esa copia. Solo se tocan archivos dentro de ``salida``.
    """
    destino = ruta_copia(salida, categoria, relativa)
    otras = [ruta_copia(salida, c, relativa) for c in CATEGORIAS if c != categoria]
    otras = [o for o in otras if o.is_file()]
    destino.parent.mkdir(parents=True, exist_ok=True)

    if original is not None and original.is_file():
        st = original.stat()
        if not (destino.is_file() and destino.stat().st_size == st.st_size
                and int(destino.stat().st_mtime) == int(st.st_mtime)):
            shutil.copy2(original, destino)
        for o in otras:
            o.unlink()
    elif not destino.is_file() and otras:
        shutil.move(otras.pop(0), destino)
        for o in otras:
            o.unlink()
    elif destino.is_file():
        for o in otras:
            o.unlink()
    else:
        return None
    _limpiar_carpetas_vacias([o.parent for o in otras], salida)
    return destino


def _limpiar_carpetas_vacias(carpetas: list[Path], salida: Path) -> None:
    """Borra subcarpetas vacías dentro de las categorías (nunca fuera de la salida)."""
    for c in carpetas:
        while c != salida and salida in c.parents and c.parent != salida:
            try:
                c.rmdir()
            except OSError:
                break
            c = c.parent


# ---------------------------------------------------------------------------
# Corrida completa
# ---------------------------------------------------------------------------

def guardar_configuracion(salida: Path, p: Parametros, entrada: Path,
                          resumen: Resumen) -> None:
    """Escribe configuracion_usada.json (parámetros y datos de la corrida)."""
    datos = {
        "programa": "Tzinacan",
        "version": __version__,
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "carpeta_grabaciones": str(entrada),
        "carpeta_salida": str(salida),
        "archivos": resumen.total,
        "procesados": resumen.procesados,
        "cancelado": resumen.cancelado,
        "conteos": resumen.conteos,
        "parametros": p.a_dict(),
    }
    (salida / ARCHIVO_CONFIG).write_text(json.dumps(datos, indent=2, ensure_ascii=False),
                                         encoding="utf-8")


def procesos_por_defecto() -> int:
    """Núcleos a usar: todos menos uno (para que la computadora siga respondiendo)."""
    return max(1, (os.cpu_count() or 2) - 1)


def depurar(entrada: str | Path, salida: str | Path, p: Parametros,
            progreso: Callable[[Progreso], None] | None = None,
            cancelado: Callable[[], bool] | None = None,
            procesos: int | None = None) -> Resumen:
    """Corre la depuración completa y escribe todas las salidas.

    ``progreso`` se llama después de cada archivo; ``cancelado`` se consulta
    entre archivos (si devuelve True se detiene y se guardan los resultados
    parciales). Con ``procesos`` = 1 todo corre en el proceso actual.

    Si la carpeta de salida ya tiene resultados, se conservan las decisiones
    manuales (por ruta relativa).
    """
    t_ini = time.perf_counter()
    problemas = p.validar()
    if problemas:
        raise ErrorLote(" ".join(problemas))
    entrada, salida = validar_carpetas(entrada, salida)
    archivos = buscar_wavs(entrada, excluir=salida)
    if not archivos:
        raise ErrorLote(f"No encontré grabaciones (.wav o .flac) en {entrada}")
    salida.mkdir(parents=True, exist_ok=True)

    avisos: list[str] = []

    manuales = {f["ruta_relativa"]: f["decision_manual"] for f in leer_resultados(salida)
                if f.get("decision_manual") in CATEGORIAS}

    resultados: list[ResultadoArchivo] = []
    total = len(archivos)

    def registrar(r: ResultadoArchivo) -> None:
        resultados.append(r)
        if p.copiar_archivos:
            original = entrada / r.fila["ruta_relativa"]
            try:
                colocar_copia(original, salida, r.fila["ruta_relativa"], categoria_final(r.fila))
            except OSError as e:
                avisos.append(f"no se pudo copiar {r.fila['ruta_relativa']}: {e}")
        if progreso is not None:
            progreso(Progreso(len(resultados), total, r.fila))

    def _manual(ruta: Path) -> str:
        return manuales.get(ruta.relative_to(entrada).as_posix(), "")

    fue_cancelado = False
    n_proc = procesos or procesos_por_defecto()
    if n_proc <= 1 or total == 1:
        for ruta in archivos:
            if cancelado is not None and cancelado():
                fue_cancelado = True
                break
            registrar(tarea_archivo(ruta, entrada, salida, p, _manual(ruta)))
    else:
        fue_cancelado = _depurar_en_paralelo(archivos, entrada, salida, p, _manual,
                                             n_proc, registrar, cancelado)

    resultados.sort(key=lambda r: r.fila["ruta_relativa"].lower())
    filas = [r.fila for r in resultados]
    pulsos = [pf for r in resultados for pf in filas_pulsos(r.fila, r.eventos)]
    for nombre, tabla, columnas in ((ARCHIVO_RESULTADOS, filas, COLUMNAS_RESULTADOS),
                                    (ARCHIVO_PULSOS, pulsos, COLUMNAS_PULSOS)):
        escrito = escribir_csv(salida / nombre, tabla, columnas)
        if escrito.name != nombre:
            avisos.append(f"{nombre} estaba abierto (¿en Excel?); se guardó como {escrito.name}")

    conteos = {c: sum(categoria_final(f) == c for f in filas) for c in CATEGORIAS}
    resumen = Resumen(
        total=total, procesados=len(filas), conteos=conteos,
        cancelado=fue_cancelado, segundos=time.perf_counter() - t_ini,
        salida=salida, avisos=avisos)
    guardar_configuracion(salida, p, entrada, resumen)
    return resumen


def _depurar_en_paralelo(archivos: list[Path], entrada: Path, salida: Path, p: Parametros,
                         manual: Callable[[Path], str], n_proc: int,
                         registrar: Callable[[ResultadoArchivo], None],
                         cancelado: Callable[[], bool] | None) -> bool:
    """Reparte los archivos entre procesos. Mantiene pocas tareas en cola para
    que cancelar sea inmediato. Devuelve True si se canceló."""
    pendientes: dict[Future, Path] = {}
    cola = iter(archivos)
    fue_cancelado = False
    with ProcessPoolExecutor(max_workers=n_proc) as ex:
        def llenar() -> None:
            while len(pendientes) < 2 * n_proc:
                ruta = next(cola, None)
                if ruta is None:
                    return
                fut = ex.submit(tarea_archivo, ruta, entrada, salida, p, manual(ruta))
                pendientes[fut] = ruta

        llenar()
        while pendientes:
            listos, _ = wait(pendientes, timeout=0.2, return_when=FIRST_COMPLETED)
            if cancelado is not None and cancelado():
                fue_cancelado = True
                for f in pendientes:
                    f.cancel()
                ex.shutdown(wait=True, cancel_futures=True)
                # se registran los que alcanzaron a terminar
                for f, ruta in pendientes.items():
                    if f.done() and not f.cancelled() and f.exception() is None:
                        registrar(f.result())
                break
            for f in listos:
                ruta = pendientes.pop(f)
                try:
                    r = f.result()
                except Exception as e:  # el proceso murió (p. ej. sin memoria)
                    r = procesar_fallido(ruta, entrada, f"fallo interno al procesar: {e}")
                registrar(r)
            llenar()
    return fue_cancelado


def procesar_fallido(ruta: Path, entrada: Path, motivo: str) -> ResultadoArchivo:
    """Fila de error para un archivo cuyo proceso falló."""
    fila: dict = {c: None for c in COLUMNAS_RESULTADOS}
    fila.update(archivo=ruta.name, ruta_relativa=ruta.relative_to(entrada).as_posix(),
                decision="error", motivo=motivo, decision_manual="")
    return ResultadoArchivo(fila=fila)
