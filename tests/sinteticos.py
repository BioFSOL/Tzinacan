"""Generación de grabaciones sintéticas para las pruebas."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

FS = 384_000
GUID_PCM = bytes.fromhex("0100000000001000800000aa00389b71")
GUID_FLOAT = bytes.fromhex("0300000000001000800000aa00389b71")


def texto_guano(**campos: str) -> str:
    """Texto GUANO al estilo del Echo Meter."""
    base = {"GUANO|Version": "1.0", "Make": "Wildlife Acoustics",
            "Model": "Echo Meter Touch 2 Pro Android",
            "Timestamp": "2026-11-05 19:02:02-0600",
            "Loc Position": "20.1396049 -98.1466619"}
    base.update(campos)
    return "\n".join(f"{k}: {v}" for k, v in base.items())


def _bloque(ident: bytes, datos: bytes, relleno: bool = True) -> bytes:
    """Bloque RIFF; si ``relleno`` es False omite el byte de relleno (bug del Echo Meter)."""
    b = ident + struct.pack("<I", len(datos)) + datos
    if len(datos) % 2 and relleno:
        b += b"\x00"
    return b


def escribir_wav(ruta: Path, x: np.ndarray, fs: int = FS, guano: str | None = None,
                 bits: int = 16, flotante: bool = False, extensible: bool = False,
                 relleno_guano: bool = True, bloque_extra: bool = True,
                 comentario: str | None = None) -> Path:
    """Escribe un WAV. ``x`` puede ser 1-D (mono) o (n, canales), en [-1, 1].

    Coloca el bloque ``guan`` después de ``data`` (como el Echo Meter) y, tras
    él, un bloque ``wamd`` para comprobar que el recorrido no se desalinea.
    ``comentario`` agrega un bloque LIST/INFO/ICMT antes de ``data`` (como AudioMoth).
    """
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    canales = x.shape[1]
    if flotante:
        datos = x.astype("<f4").tobytes()
        bits, codigo = 32, 3
    else:
        tope = 2 ** (bits - 1)
        v = np.clip(np.round(x * tope), -tope, tope - 1).astype(np.int64)
        if bits == 16:
            datos = v.astype("<i2").tobytes()
        elif bits == 24:
            u = (v & 0xFFFFFF).astype("<u4").view(np.uint8).reshape(-1, 4)[:, :3]
            datos = u.tobytes()
        elif bits == 32:
            datos = v.astype("<i4").tobytes()
        else:
            raise ValueError(bits)
        codigo = 1
    alineacion = canales * bits // 8
    if extensible:
        fmt = struct.pack("<HHIIHH", 0xFFFE, canales, fs, fs * alineacion, alineacion, bits)
        fmt += struct.pack("<HHI", 22, bits, 0) + (GUID_FLOAT if flotante else GUID_PCM)
    else:
        fmt = struct.pack("<HHIIHH", codigo, canales, fs, fs * alineacion, alineacion, bits)

    cuerpo = b"WAVE" + _bloque(b"fmt ", fmt)
    if comentario is not None:
        cuerpo += _bloque(b"LIST", b"INFO" + _bloque(b"ICMT", comentario.encode() + b"\x00"))
    cuerpo += _bloque(b"data", datos)
    if guano is not None:
        cuerpo += _bloque(b"guan", guano.encode("utf-8"), relleno=relleno_guano)
        if bloque_extra:
            cuerpo += _bloque(b"wamd", b"\x01\x00" * 8)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(b"RIFF" + struct.pack("<I", len(cuerpo)) + cuerpo)
    return ruta


def escribir_flac(ruta: Path, x: np.ndarray, fs: int = FS, subtipo: str = "PCM_16") -> Path:
    """Escribe un FLAC con soundfile."""
    import soundfile
    ruta.parent.mkdir(parents=True, exist_ok=True)
    soundfile.write(str(ruta), np.clip(x, -1, 1), fs, subtype=subtipo, format="FLAC")
    return ruta


# ---------------------------------------------------------------------------
# Señales
# ---------------------------------------------------------------------------

def ruido_blanco(dur_s: float, fs: int = FS, sigma: float = 0.01, semilla: int = 0) -> np.ndarray:
    """Ruido blanco gaussiano."""
    return np.random.default_rng(semilla).normal(0, sigma, int(dur_s * fs))


def pulso_fm(f0: float, f1: float, dur_ms: float, fs: int = FS, amp: float = 0.3) -> np.ndarray:
    """Barrido de frecuencia exponencial f0 → f1 (Hz) con envolvente Hann."""
    n = int(dur_ms / 1000 * fs)
    t = np.arange(n) / fs
    T = n / fs
    if f0 == f1:
        fase = 2 * np.pi * f0 * t
    else:
        k = np.log(f1 / f0) / T
        fase = 2 * np.pi * f0 * (np.exp(k * t) - 1) / k
    return amp * np.hanning(n) * np.sin(fase)


def insertar(x: np.ndarray, s: np.ndarray, t_s: float, fs: int = FS) -> None:
    """Suma la señal ``s`` en ``x`` a partir del tiempo ``t_s``."""
    i = int(t_s * fs)
    x[i:i + len(s)] += s[: max(0, len(x) - i)]


def tren_pulsos(n: int, intervalo_s: float, pulso: np.ndarray, dur_total_s: float,
                fs: int = FS, t0: float = 0.1, sigma: float = 0.01, semilla: int = 0) -> np.ndarray:
    """Ruido blanco con ``n`` pulsos iguales cada ``intervalo_s`` segundos."""
    x = ruido_blanco(dur_total_s, fs, sigma, semilla)
    for k in range(n):
        insertar(x, pulso, t0 + k * intervalo_s, fs)
    return x
