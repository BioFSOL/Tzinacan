"""Lectores WAV/FLAC y metadatos (GUANO, AudioMoth, nombre del archivo)."""

from __future__ import annotations

import numpy as np
import pytest

from tzinacan.core.wav_guano import (ErrorWav, fecha_audiomoth, fecha_desde_nombre,
                                                  leer_audio, leer_wav, recorrer_bloques)
from sinteticos import escribir_flac, escribir_wav, texto_guano

SENAL = 0.5 * np.sin(2 * np.pi * np.arange(2000) / 50)


def _guano_impar(**campos) -> str:
    """GUANO con un número impar de bytes."""
    g = texto_guano(**campos)
    return g if len(g.encode()) % 2 else g + "\nNote: ok"


def test_sin_guano(tmp_path):
    w = leer_wav(escribir_wav(tmp_path / "a.wav", SENAL, guano=None))
    assert w.guano == {}
    assert w.fs == 384_000
    assert np.allclose(w.segmento(), SENAL, atol=1e-4)


def test_con_guano(tmp_path):
    g = texto_guano(**{"Species Auto ID": "EUMPER", "Note": "hora 19:02: ok"})
    w = leer_wav(escribir_wav(tmp_path / "a.wav", SENAL, guano=g))
    assert w.guano["Species Auto ID"] == "EUMPER"
    assert w.guano["Timestamp"] == "2026-11-05 19:02:02-0600"  # valores con ':'
    assert w.guano["Note"] == "hora 19:02: ok"
    assert w.fecha_hora == "2026-11-05 19:02:02-0600"
    assert w.coordenadas == "20.1396049 -98.1466619"


@pytest.mark.parametrize("relleno", [True, False])
def test_guano_de_tamano_impar(tmp_path, relleno):
    """El Echo Meter para Android omite el byte de relleno tras un 'guan' impar."""
    g = _guano_impar(**{"Species Auto ID": "TADBRA"})
    assert len(g.encode()) % 2 == 1
    ruta = escribir_wav(tmp_path / "a.wav", SENAL, guano=g, relleno_guano=relleno)
    ids = [b[0] for b in recorrer_bloques(ruta)]
    assert ids == ["fmt ", "data", "guan", "wamd"]
    assert leer_wav(ruta).guano["Species Auto ID"] == "TADBRA"


@pytest.mark.parametrize("nombre, esperado", [
    ("20261106_191416.wav", "2026-11-06 19:14:16"),               # AudioMoth, Song Meter
    ("MOLRUF_20261106_191416.wav", "2026-11-06 19:14:16"),        # Echo Meter
    ("SITIO_A_20261106T191416.WAV", "2026-11-06 19:14:16"),
    ("2026-11-06 19-14-16 (3).wav", "2026-11-06 19:14:16"),
    ("M500_2026-11-06_19.14.16.wav", "2026-11-06 19:14:16"),
    ("grabacion 12.wav", ""), ("20261399_250000.wav", ""), ("12345678901234.wav", ""),
])
def test_fecha_desde_nombre(nombre, esperado):
    assert fecha_desde_nombre(nombre) == esperado


def test_fecha_audiomoth():
    assert fecha_audiomoth("Recorded at 03:07:00 01/02/2026 (UTC) by AudioMoth 24F3") == \
        "2026-02-01 03:07:00"
    assert fecha_audiomoth("otro comentario") == ""


def test_expansion_temporal(tmp_path):
    ruta = escribir_wav(tmp_path / "a.wav", SENAL, fs=38_400, guano=texto_guano(TE="10"))
    w = leer_wav(ruta)
    assert w.fs == 384_000              # automático: campo TE de GUANO
    assert w.fs_archivo == 38_400
    assert leer_wav(ruta, expansion=20).fs == 768_000   # el parámetro manda
    sin_te = escribir_wav(tmp_path / "b.wav", SENAL, fs=44_100, guano=None)
    assert leer_wav(sin_te).fs == 44_100
    assert leer_audio(sin_te, 10).fs == 441_000


@pytest.mark.parametrize("subtipo", ["PCM_16", "PCM_24"])
def test_flac(tmp_path, subtipo):
    w = leer_audio(escribir_flac(tmp_path / "a.FLAC", SENAL, subtipo=subtipo))
    assert w.fs == 384_000 and w.n_muestras == len(SENAL)
    assert np.allclose(w.segmento(), SENAL, atol=1e-4)
    assert w.fecha_hora == ""


def test_flac_invalido(tmp_path):
    ruta = tmp_path / "a.flac"
    ruta.write_bytes(b"fLaC esto no es audio")
    with pytest.raises(ErrorWav, match="FLAC"):
        leer_audio(ruta)


@pytest.mark.parametrize("opciones", [
    dict(bits=24), dict(bits=32), dict(flotante=True), dict(extensible=True),
    dict(extensible=True, bits=24), dict(extensible=True, flotante=True),
])
def test_formatos(tmp_path, opciones):
    w = leer_wav(escribir_wav(tmp_path / "a.wav", SENAL, guano=texto_guano(), **opciones))
    assert np.allclose(w.segmento(), SENAL, atol=1e-4)
    assert w.guano["Make"] == "Wildlife Acoustics"


def test_estereo_usa_primer_canal(tmp_path):
    x = np.column_stack([SENAL, -0.25 * np.ones_like(SENAL)])
    w = leer_wav(escribir_wav(tmp_path / "a.wav", x, guano=texto_guano()))
    assert w.canales == 2
    assert np.allclose(w.segmento(), SENAL, atol=1e-4)


def test_no_es_wav(tmp_path):
    ruta = tmp_path / "a.wav"
    ruta.write_bytes(b"ID3\x03 esto es un mp3")
    with pytest.raises(ErrorWav, match="RIFF"):
        leer_wav(ruta)


def test_wav_sin_datos(tmp_path):
    ruta = tmp_path / "a.wav"
    ruta.write_bytes(b"RIFF\x04\x00\x00\x00WAVE")
    with pytest.raises(ErrorWav):
        leer_wav(ruta)
