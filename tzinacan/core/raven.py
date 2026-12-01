"""Comparación del detector con tablas de selección de Raven Pro.

En Raven se marca con un recuadro cada pulso de murciélago de una grabación y
se guarda la tabla (*File → Save Selection Table*). El nombre de la tabla
empieza con el nombre del WAV (``MOLRUF_20261106_191416.Table.1.selections.txt``).

Para cada grabación marcada se vuelve a analizar el audio con los parámetros
actuales y se cuenta:

* **encontrados**: recuadros que se cruzan (en tiempo y frecuencia) con algún
  pulso válido del detector;
* **perdidos**: recuadros sin ningún pulso válido;
* **falsos**: pulsos válidos que no caen en ningún recuadro.

Se supone que en cada tabla están marcados *todos* los pulsos de esa
grabación (una tabla vacía = grabación sin murciélagos). Los archivos
originales solo se leen.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Parametros
from .deteccion import ErrorAnalisis, Evento, analizar, decidir
from .lote import buscar_wavs
from .wav_guano import ErrorWav, leer_audio

TOLERANCIA_S = 0.003     # holgura en tiempo al cruzar recuadros y pulsos
TOLERANCIA_KHZ = 3.0     # holgura en frecuencia


class ErrorRaven(Exception):
    """Problema con las tablas o las carpetas (mensaje para el usuario)."""


@dataclass
class Seleccion:
    """Un recuadro de Raven."""

    t_inicio_s: float
    t_fin_s: float
    f_min_khz: float | None = None
    f_max_khz: float | None = None


@dataclass
class ComparacionArchivo:
    """Resultado de una grabación marcada."""

    nombre: str                  # nombre del WAV sin extensión
    tabla: Path
    wav: Path | None = None
    marcados: int = 0
    encontrados: int = 0
    perdidos: int = 0
    falsos: int = 0
    decision: str = ""
    motivo: str = ""
    error: str = ""
    perdidos_s: list[float] = field(default_factory=list)  # inicio de los recuadros perdidos
    falsos_s: list[float] = field(default_factory=list)    # inicio de los pulsos falsos


@dataclass
class ComparacionRaven:
    """Resultado de todas las tablas."""

    archivos: list[ComparacionArchivo]
    avisos: list[str] = field(default_factory=list)
    encontrados_detecciones: int = 0  # pulsos válidos que caen en algún recuadro

    def _suma(self, campo: str) -> int:
        return sum(getattr(a, campo) for a in self.archivos if not a.error)

    @property
    def marcados(self) -> int:
        return self._suma("marcados")

    @property
    def encontrados(self) -> int:
        return self._suma("encontrados")

    @property
    def perdidos(self) -> int:
        return self._suma("perdidos")

    @property
    def falsos(self) -> int:
        return self._suma("falsos")

    def sensibilidad(self) -> float | None:
        """Fracción de recuadros encontrados."""
        return self.encontrados / self.marcados if self.marcados else None

    def precision(self) -> float | None:
        """Fracción de pulsos válidos que caen en recuadros."""
        validos = self.encontrados_detecciones + self.falsos
        return self.encontrados_detecciones / validos if validos else None


# ---------------------------------------------------------------------------
# Lectura de tablas
# ---------------------------------------------------------------------------

def _numero(texto: str | None) -> float | None:
    try:
        return float(str(texto).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


def leer_tabla_raven(ruta: str | Path) -> list[Seleccion]:
    """Lee una tabla de selección de Raven (texto separado por tabuladores).

    Raven repite cada selección una vez por vista (oscilograma y espectrograma);
    se toma una sola por número de selección. Si la tabla no tiene columnas
    de frecuencia, solo se compara en el tiempo.
    """
    ruta = Path(ruta)
    datos = ruta.read_bytes()
    for codificacion in ("utf-8-sig", "latin-1"):
        try:
            texto = datos.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    lector = csv.DictReader(io.StringIO(texto), delimiter="\t")
    columnas = {c.strip().lower(): c for c in (lector.fieldnames or [])}

    def col(*nombres: str) -> str | None:
        for n in nombres:
            if n in columnas:
                return columnas[n]
        return None

    c_ini, c_fin = col("begin time (s)"), col("end time (s)")
    if c_ini is None or c_fin is None:
        raise ErrorRaven(f"{ruta.name} no parece una tabla de selección de Raven (faltan las "
                         "columnas «Begin Time (s)» y «End Time (s)»).")
    c_sel = col("selection")
    c_bajo, c_alto = col("low freq (hz)"), col("high freq (hz)")
    selecciones: dict[str, Seleccion] = {}
    for k, fila in enumerate(lector):
        t0, t1 = _numero(fila.get(c_ini)), _numero(fila.get(c_fin))
        if t0 is None or t1 is None:
            continue
        clave = (fila.get(c_sel) or "").strip() if c_sel else str(k)
        if clave in selecciones:
            continue
        f0 = _numero(fila.get(c_bajo)) if c_bajo else None
        f1 = _numero(fila.get(c_alto)) if c_alto else None
        selecciones[clave] = Seleccion(
            t_inicio_s=min(t0, t1), t_fin_s=max(t0, t1),
            f_min_khz=None if f0 is None or f1 is None else min(f0, f1) / 1000,
            f_max_khz=None if f0 is None or f1 is None else max(f0, f1) / 1000)
    return sorted(selecciones.values(), key=lambda s: s.t_inicio_s)


def nombre_grabacion(tabla: Path) -> str:
    """Nombre del WAV (sin extensión) al que corresponde una tabla."""
    nombre = tabla.name
    for marca in (".Table.", ".table."):
        if marca in nombre:
            return nombre.split(marca)[0]
    nombre = Path(nombre).stem
    for sufijo in (".selections", ".wav", ".flac"):
        if nombre.lower().endswith(sufijo):
            nombre = nombre[: -len(sufijo)]
    return nombre


def buscar_tablas(carpeta: str | Path) -> list[Path]:
    """Tablas .txt de una carpeta (sin subcarpetas)."""
    carpeta = Path(carpeta)
    if not carpeta.is_dir():
        raise ErrorRaven(f"No existe la carpeta de tablas: {carpeta}")
    tablas = sorted(p for p in carpeta.iterdir() if p.is_file() and p.suffix.lower() == ".txt")
    if not tablas:
        raise ErrorRaven(f"No hay tablas de Raven (.txt) en {carpeta}")
    return tablas


# ---------------------------------------------------------------------------
# Comparación
# ---------------------------------------------------------------------------

def _se_cruzan(s: Seleccion, e: Evento) -> bool:
    if e.t_inicio_s > s.t_fin_s + TOLERANCIA_S or e.t_fin_s < s.t_inicio_s - TOLERANCIA_S:
        return False
    if s.f_min_khz is None or s.f_max_khz is None:
        return True
    return (e.f_min_khz <= s.f_max_khz + TOLERANCIA_KHZ
            and e.f_max_khz >= s.f_min_khz - TOLERANCIA_KHZ)


def cruzar(selecciones: list[Seleccion], validos: list[Evento]
           ) -> tuple[list[bool], list[bool]]:
    """Qué recuadros tienen algún pulso válido y qué pulsos caen en algún recuadro."""
    recuadro_ok = [False] * len(selecciones)
    pulso_ok = [False] * len(validos)
    for i, s in enumerate(selecciones):
        for j, e in enumerate(validos):
            if _se_cruzan(s, e):
                recuadro_ok[i] = True
                pulso_ok[j] = True
    return recuadro_ok, pulso_ok


def comparar_archivo(tabla: Path, wav: Path | None, p: Parametros) -> tuple[ComparacionArchivo, int]:
    """Compara una tabla con el detector. Devuelve el resultado y el número de
    pulsos válidos que caen en recuadros."""
    c = ComparacionArchivo(nombre=nombre_grabacion(tabla), tabla=tabla, wav=wav)
    try:
        selecciones = leer_tabla_raven(tabla)
    except (OSError, ErrorRaven) as e:
        c.error = str(e)
        return c, 0
    c.marcados = len(selecciones)
    if wav is None:
        c.error = "no se encontró el WAV en la carpeta de grabaciones"
        return c, 0
    try:
        res = analizar(leer_audio(wav, p.expansion_temporal), p)
    except (OSError, ErrorWav, ErrorAnalisis, ValueError) as e:
        c.error = f"no se pudo analizar: {e}"
        return c, 0
    validos = res.validos
    recuadro_ok, pulso_ok = cruzar(selecciones, validos)
    c.encontrados = sum(recuadro_ok)
    c.perdidos = c.marcados - c.encontrados
    c.falsos = pulso_ok.count(False)
    c.perdidos_s = [round(s.t_inicio_s, 3) for s, ok in zip(selecciones, recuadro_ok) if not ok]
    c.falsos_s = [round(e.t_inicio_s, 3) for e, ok in zip(validos, pulso_ok) if not ok]
    d = decidir(res, p)
    c.decision, c.motivo = d.decision, d.motivo
    return c, sum(pulso_ok)


def comparar_carpeta(tablas: str | Path, grabaciones: str | Path, p: Parametros,
                     progreso: Callable[[int, int], None] | None = None,
                     cancelado: Callable[[], bool] | None = None) -> ComparacionRaven:
    """Compara todas las tablas de ``tablas`` con las grabaciones del mismo
    nombre que haya en ``grabaciones`` (o en sus subcarpetas)."""
    rutas_tablas = buscar_tablas(tablas)
    grabaciones = Path(grabaciones)
    if not grabaciones.is_dir():
        raise ErrorRaven(f"No existe la carpeta de grabaciones: {grabaciones}")
    wavs: dict[str, list[Path]] = {}
    for w in buscar_wavs(grabaciones):
        wavs.setdefault(w.stem.lower(), []).append(w)
    resultado = ComparacionRaven(archivos=[])
    repetidos = []
    vistos: set[str] = set()
    for k, tabla in enumerate(rutas_tablas):
        if cancelado is not None and cancelado():
            raise ErrorRaven("Comparación cancelada.")
        nombre = nombre_grabacion(tabla)
        candidatos = wavs.get(nombre.lower(), [])
        if len(candidatos) > 1:
            repetidos.append(nombre)
        if nombre.lower() in vistos:
            resultado.avisos.append(f"Hay más de una tabla para {nombre}; se comparan todas por "
                                    "separado.")
        vistos.add(nombre.lower())
        c, en_recuadros = comparar_archivo(tabla, candidatos[0] if candidatos else None, p)
        resultado.archivos.append(c)
        resultado.encontrados_detecciones += en_recuadros
        if progreso is not None:
            progreso(k + 1, len(rutas_tablas))
    if repetidos:
        resultado.avisos.append("Estas grabaciones aparecen más de una vez en la carpeta de "
                                "grabaciones; se usó la primera: " + ", ".join(repetidos))
    faltan = [a.nombre for a in resultado.archivos if a.wav is None]
    if faltan:
        resultado.avisos.append(f"No se encontró el WAV de {len(faltan)} tabla(s): "
                                + ", ".join(faltan))
    return resultado


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.0%}"


def texto_comparacion(c: ComparacionRaven) -> str:
    """Resumen en texto (para la línea de comandos)."""
    lineas = [f"{'grabación':32s} {'marcados':>8s} {'encontr.':>8s} {'perdidos':>8s} "
              f"{'falsos':>7s}  decisión"]
    for a in c.archivos:
        if a.error:
            lineas.append(f"{a.nombre:32s} {a.marcados:8d}  —  {a.error}")
            continue
        lineas.append(f"{a.nombre:32s} {a.marcados:8d} {a.encontrados:8d} {a.perdidos:8d} "
                      f"{a.falsos:7d}  {a.decision}")
    lineas.append("")
    lineas.append(f"Pulsos marcados: {c.marcados}; encontrados: {c.encontrados} "
                  f"({_pct(c.sensibilidad())}); perdidos: {c.perdidos}; "
                  f"detecciones falsas: {c.falsos}")
    lineas.append(f"De los pulsos válidos del detector, {_pct(c.precision())} caen en un recuadro.")
    lineas += [f"Aviso: {a}" for a in c.avisos]
    return "\n".join(lineas)
