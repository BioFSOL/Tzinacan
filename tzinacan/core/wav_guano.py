"""Lectura de grabaciones (WAV y FLAC) y de sus metadatos.

Funciona con grabaciones de cualquier detector. De los metadatos solo se usan
la fecha y hora, las coordenadas y el factor de expansión temporal, tomados de:

* el bloque **GUANO** (estándar abierto que escriben Wildlife Acoustics,
  Titley/Anabat, Pettersson y otros);
* el comentario de **AudioMoth** (bloque ``ICMT``: «Recorded at 19:14:16
  06/11/2026 …»);
* el **nombre del archivo**, si contiene la fecha (``20261106_191416``,
  ``2026-11-06 19-14-16``, ``SITIO_20261106T191416``…).

Para WAV se usa un lector RIFF propio (en lugar de soundfile) porque:
  * soundfile no expone el bloque ``guan``;
  * algunos grabadores (el Echo Meter Touch para Android, por ejemplo)
    escriben el bloque ``guan`` con tamaño impar y SIN el byte de relleno que
    exige RIFF, lo que desalinea a los lectores estrictos;
  * permite abrir el audio como mapa de memoria de solo lectura, sin cargar
    en RAM grabaciones de varios minutos.
Los FLAC se leen con soundfile (se cargan completos en memoria).

Los archivos se abren siempre en modo de solo lectura: nunca se modifican.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# Códigos de formato del bloque "fmt "
FORMATO_PCM = 1
FORMATO_FLOTANTE = 3
FORMATO_EXTENSIBLE = 0xFFFE


class ErrorWav(Exception):
    """El archivo no es un WAV válido o no se puede leer."""


@dataclass
class Wav:
    """Grabación abierta.

    ``muestras`` es una vista (normalmente un mapa de memoria) del primer
    canal con el tipo de dato original; usa :meth:`segmento` para obtener
    valores en punto flotante escalados a [-1, 1].
    """

    ruta: Path
    muestras: np.ndarray
    escala: float            # multiplicar por esto para llevar a [-1, 1]
    desplazamiento: float    # restar antes de escalar (solo PCM de 8 bits)
    fs_archivo: int          # frecuencia de muestreo escrita en el archivo
    fs: float                # frecuencia real (fs_archivo × TE si TE > 1)
    canales: int
    bits: int
    formato: int
    guano: dict[str, str] = field(default_factory=dict)
    comentario: str = ""     # bloque ICMT (AudioMoth y otros)

    @property
    def fecha_hora(self) -> str:
        """Fecha y hora de la grabación: GUANO, comentario de AudioMoth o nombre."""
        return (campo_guano(self.guano, "Timestamp") or fecha_audiomoth(self.comentario)
                or fecha_desde_nombre(self.ruta.name))

    @property
    def coordenadas(self) -> str:
        """Coordenadas de GUANO («lat lon»), o ""."""
        return campo_guano(self.guano, "Loc Position")

    @property
    def n_muestras(self) -> int:
        """Número de muestras por canal."""
        return int(self.muestras.shape[0])

    @property
    def duracion_s(self) -> float:
        """Duración en segundos (en tiempo real, considerando TE)."""
        return self.n_muestras / self.fs

    @property
    def valor_maximo(self) -> float:
        """Valor crudo de recorte (saturación) para el tipo de dato, o inf en flotante."""
        if self.formato == FORMATO_FLOTANTE:
            return float("inf")
        return 1.0 / self.escala

    def segmento(self, inicio: int = 0, fin: int | None = None,
                 dtype: type = np.float32) -> np.ndarray:
        """Devuelve las muestras [inicio, fin) del primer canal escaladas a [-1, 1]."""
        x = np.asarray(self.muestras[inicio:fin], dtype=dtype)
        if self.desplazamiento:
            x = x - dtype(self.desplazamiento)
        if self.escala != 1.0:
            x = x * dtype(self.escala)
        return x

    def cerrar(self) -> None:
        """Libera el mapa de memoria (Windows bloquea el archivo mientras exista)."""
        self.muestras = np.empty(0, dtype=self.muestras.dtype)


# ---------------------------------------------------------------------------
# GUANO
# ---------------------------------------------------------------------------

def parsear_guano(datos: bytes) -> dict[str, str]:
    """Convierte el contenido de un bloque ``guan`` (líneas ``Clave: valor``) en un dict.

    Se ignoran las líneas sin dos puntos. La clave termina en los primeros
    dos puntos, así que los valores pueden contener ``:`` (por ejemplo la hora).
    """
    texto = datos.replace(b"\x00", b"").decode("utf-8", errors="replace")
    guano: dict[str, str] = {}
    for linea in texto.splitlines():
        if ":" not in linea:
            continue
        clave, valor = linea.split(":", 1)
        clave = clave.strip()
        if clave:
            guano[clave] = valor.strip()
    return guano


def campo_guano(guano: dict[str, str], *claves: str) -> str:
    """Devuelve el primer campo no vacío entre ``claves``, o "" si no hay ninguno."""
    for clave in claves:
        valor = guano.get(clave, "").strip()
        if valor:
            return valor
    return ""


# Fecha y hora en el nombre: año(4) mes(2) día(2), separador opcional, hora(2) min(2) seg(2)
_FECHA_NOMBRE = re.compile(
    r"(?<!\d)(20\d{2}|19\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[-_ T.]?(\d{2})[-_:.h]?(\d{2})[-_:.m]?(\d{2})(?!\d)")
# Comentario de AudioMoth: "Recorded at 19:14:16 06/11/2026 (UTC-6) by AudioMoth …"
_FECHA_AUDIOMOTH = re.compile(r"(\d{2}):(\d{2}):(\d{2}) (\d{2})/(\d{2})/(\d{4})")


def _fecha_valida(a: str, mes: str, dia: str, h: str, mi: str, s: str) -> str:
    if not (1 <= int(mes) <= 12 and 1 <= int(dia) <= 31 and int(h) <= 23
            and int(mi) <= 59 and int(s) <= 59):
        return ""
    return f"{a}-{mes}-{dia} {h}:{mi}:{s}"


def fecha_desde_nombre(nombre: str) -> str:
    """Fecha y hora («AAAA-MM-DD hh:mm:ss») contenidas en el nombre del archivo,
    o "" si no tiene una reconocible."""
    for m in _FECHA_NOMBRE.finditer(Path(nombre).stem):
        fecha = _fecha_valida(*m.groups())
        if fecha:
            return fecha
    return ""


def fecha_audiomoth(comentario: str) -> str:
    """Fecha y hora del comentario que escribe AudioMoth, o ""."""
    m = _FECHA_AUDIOMOTH.search(comentario or "")
    if not m:
        return ""
    h, mi, s, dia, mes, a = m.groups()
    return _fecha_valida(a, mes, dia, h, mi, s)


def factor_expansion(guano: dict[str, str]) -> float:
    """Factor de expansión temporal (campo ``TE``); 1 si no existe o no es válido."""
    try:
        te = float(guano.get("TE", "1").strip())
    except ValueError:
        return 1.0
    return te if te > 1 else 1.0


# ---------------------------------------------------------------------------
# Recorrido de bloques RIFF
# ---------------------------------------------------------------------------

def _es_id_valido(ident: bytes) -> bool:
    """Un identificador de bloque RIFF son 4 caracteres ASCII imprimibles."""
    return len(ident) == 4 and all(0x20 <= b <= 0x7E for b in ident)


def recorrer_bloques(ruta: str | Path) -> list[tuple[str, int, int]]:
    """Lista los bloques RIFF como (identificador, posición de los datos, tamaño).

    Tolera el byte de relleno faltante tras bloques de tamaño impar: si en la
    posición con relleno no hay un identificador válido pero sin relleno sí,
    se usa la segunda. Un bloque ``data`` con tamaño 0 o mayor que el archivo
    (grabación interrumpida) se recorta al final del archivo.
    """
    ruta = Path(ruta)
    total = ruta.stat().st_size
    bloques: list[tuple[str, int, int]] = []
    with open(ruta, "rb") as f:
        cabecera = f.read(12)
        if len(cabecera) < 12 or cabecera[:4] != b"RIFF":
            raise ErrorWav("no es un archivo WAV (falta 'RIFF')")
        if cabecera[8:12] != b"WAVE":
            raise ErrorWav("no es un archivo WAV (falta 'WAVE')")
        pos = 12
        while pos + 8 <= total:
            f.seek(pos)
            ident = f.read(4)
            if not _es_id_valido(ident):
                break
            (tam,) = struct.unpack("<I", f.read(4))
            inicio = pos + 8
            if ident == b"data" and (tam == 0 or inicio + tam > total):
                tam = total - inicio
            bloques.append((ident.decode("ascii"), inicio, tam))
            siguiente = inicio + tam
            if tam % 2 == 1:
                f.seek(siguiente + 1)
                con_relleno = f.read(4)
                f.seek(siguiente)
                sin_relleno = f.read(4)
                if _es_id_valido(con_relleno) or not _es_id_valido(sin_relleno):
                    siguiente += 1
            pos = siguiente
    return bloques


def _leer_fmt(datos: bytes) -> tuple[int, int, int, int]:
    """Interpreta el bloque ``fmt `` y devuelve (formato, canales, fs, bits)."""
    if len(datos) < 16:
        raise ErrorWav("bloque 'fmt ' incompleto")
    formato, canales, fs = struct.unpack("<HHI", datos[:8])
    (bits,) = struct.unpack("<H", datos[14:16])
    if formato == FORMATO_EXTENSIBLE:
        if len(datos) < 26:
            raise ErrorWav("bloque 'fmt ' extensible incompleto")
        (formato,) = struct.unpack("<H", datos[24:26])  # subformato (GUID)
    return formato, canales, fs, bits


def _abrir_datos(ruta: Path, inicio: int, tam: int, formato: int, canales: int,
                 bits: int) -> tuple[np.ndarray, float, float]:
    """Abre el bloque ``data`` y devuelve (primer canal, escala, desplazamiento)."""
    bytes_muestra = bits // 8
    if bits % 8 or bytes_muestra == 0:
        raise ErrorWav(f"profundidad de bits no soportada: {bits}")
    n = tam // (bytes_muestra * canales)
    if n == 0:
        raise ErrorWav("el archivo no contiene audio")

    if formato == FORMATO_FLOTANTE:
        if bits not in (32, 64):
            raise ErrorWav(f"punto flotante de {bits} bits no soportado")
        tipo, escala, desp = np.dtype(f"<f{bytes_muestra}"), 1.0, 0.0
    elif formato == FORMATO_PCM:
        if bits == 8:
            tipo, escala, desp = np.dtype("u1"), 1 / 128, 128.0
        elif bits == 16:
            tipo, escala, desp = np.dtype("<i2"), 1 / 32768, 0.0
        elif bits == 32:
            tipo, escala, desp = np.dtype("<i4"), 1 / 2**31, 0.0
        elif bits == 24:
            # numpy no tiene un tipo de 24 bits: se decodifica completo a int32
            crudo = np.fromfile(ruta, dtype=np.uint8, count=n * canales * 3, offset=inicio)
            crudo = crudo.reshape(n, canales, 3)[:, 0, :].astype(np.int32)
            v = crudo[:, 0] | (crudo[:, 1] << 8) | (crudo[:, 2] << 16)
            v = np.where(v >= 2**23, v - 2**24, v).astype(np.int32)
            return v, 1 / 2**23, 0.0
        else:
            raise ErrorWav(f"profundidad de bits no soportada: {bits}")
    else:
        raise ErrorWav(f"formato de audio no soportado (código {formato})")

    mapa = np.memmap(ruta, dtype=tipo, mode="r", offset=inicio, shape=(n, canales))
    return mapa[:, 0], escala, desp


EXTENSIONES_AUDIO = (".wav", ".flac")


def _comentario_info(datos: bytes) -> str:
    """Texto del subbloque ICMT de un bloque ``LIST``/``INFO``, o ""."""
    if datos[:4] != b"INFO":
        return ""
    pos = 4
    while pos + 8 <= len(datos):
        ident = datos[pos:pos + 4]
        (tam,) = struct.unpack("<I", datos[pos + 4:pos + 8])
        if ident == b"ICMT":
            return datos[pos + 8:pos + 8 + tam].split(b"\x00")[0].decode("utf-8", "replace")
        pos += 8 + tam + (tam % 2)
    return ""


def _fs_real(fs_archivo: float, guano: dict[str, str], expansion: float) -> float:
    """Frecuencia de muestreo real: ``expansion`` > 0 la fija; 0 = automático
    (campo TE de GUANO; si no hay, la del archivo)."""
    return fs_archivo * (expansion if expansion and expansion > 0 else factor_expansion(guano))


def leer_audio(ruta: str | Path, expansion: float = 0) -> Wav:
    """Abre un WAV o FLAC (solo lectura). ``expansion`` es el factor de
    expansión temporal (0 = automático; ver :func:`_fs_real`)."""
    ruta = Path(ruta)
    if ruta.suffix.lower() == ".flac":
        return leer_flac(ruta, expansion)
    return leer_wav(ruta, expansion)


def leer_flac(ruta: str | Path, expansion: float = 0) -> Wav:
    """Abre un FLAC con soundfile (se carga completo; se usa el primer canal)."""
    ruta = Path(ruta)
    try:
        import soundfile
        info = soundfile.info(str(ruta))
        if info.frames == 0:
            raise ErrorWav("el archivo no contiene audio")
        if info.subtype == "PCM_16":
            datos, _ = soundfile.read(str(ruta), dtype="int16", always_2d=True)
            muestras, escala, bits = datos[:, 0].copy(), 1 / 32768, 16
        else:  # 24 bits (u 8): se lee alineado a la izquierda en int32
            datos, _ = soundfile.read(str(ruta), dtype="int32", always_2d=True)
            muestras, escala, bits = (datos[:, 0] >> 8).astype(np.int32), 1 / 2**23, 24
    except ErrorWav:
        raise
    except Exception as e:  # soundfile.LibsndfileError, OSError, …
        raise ErrorWav(f"no se pudo leer el FLAC: {e}") from e
    return Wav(ruta=ruta, muestras=muestras, escala=escala, desplazamiento=0.0,
               fs_archivo=info.samplerate, fs=_fs_real(info.samplerate, {}, expansion),
               canales=info.channels, bits=bits, formato=FORMATO_PCM)


def leer_wav(ruta: str | Path, expansion: float = 0) -> Wav:
    """Abre un WAV (solo lectura) y sus metadatos (GUANO, comentario ICMT).

    Soporta PCM de 8/16/24/32 bits, punto flotante de 32/64 bits,
    WAVE_FORMAT_EXTENSIBLE y varios canales (se usa el primero).
    ``expansion`` es el factor de expansión temporal (0 = automático).
    Lanza :class:`ErrorWav` con un mensaje en español si algo falla.
    """
    ruta = Path(ruta)
    try:
        bloques = recorrer_bloques(ruta)
    except OSError as e:
        raise ErrorWav(f"no se pudo abrir el archivo: {e.strerror or e}") from e

    fmt = None
    datos = None
    guano: dict[str, str] = {}
    comentario = ""
    with open(ruta, "rb") as f:
        for ident, inicio, tam in bloques:
            if ident == "fmt " and fmt is None:
                f.seek(inicio)
                fmt = _leer_fmt(f.read(tam))
            elif ident == "data" and datos is None:
                datos = (inicio, tam)
            elif ident == "guan":
                f.seek(inicio)
                guano = parsear_guano(f.read(tam))
            elif ident == "LIST" and not comentario and tam < 1 << 20:
                f.seek(inicio)
                comentario = _comentario_info(f.read(tam))

    if fmt is None:
        raise ErrorWav("falta el bloque 'fmt '")
    if datos is None:
        raise ErrorWav("el archivo no contiene audio ('data')")
    formato, canales, fs_archivo, bits = fmt
    if canales < 1 or fs_archivo <= 0:
        raise ErrorWav("cabecera 'fmt ' no válida")

    muestras, escala, desp = _abrir_datos(ruta, datos[0], datos[1], formato, canales, bits)
    return Wav(ruta=ruta, muestras=muestras, escala=escala, desplazamiento=desp,
               fs_archivo=fs_archivo, fs=_fs_real(fs_archivo, guano, expansion),
               canales=canales, bits=bits, formato=formato, guano=guano,
               comentario=comentario)
