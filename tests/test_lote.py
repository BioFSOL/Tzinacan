"""Recorrido de carpetas, originales intactos, formatos y configuración del lote."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tzinacan.core.config import Parametros
from tzinacan.core.lote import (COLUMNAS_RESULTADOS, analizar_lote, buscar_wavs,
                                             procesar_archivo)
from sinteticos import (escribir_flac, escribir_wav, pulso_fm, ruido_blanco, texto_guano,
                        tren_pulsos)


def _hash(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def test_sin_columnas_de_identificadores_automaticos():
    for c in ("autoid_echometer", "autoid_kaleidoscope", "posible_falso_positivo",
              "posible_falso_negativo"):
        assert c not in COLUMNAS_RESULTADOS


def test_buscar_grabaciones_excluye_salida(tmp_path):
    entrada = tmp_path / "Práctica de campo"
    for rel in ["a.wav", "sub/B.WAV", "sub/c.flac", "sub/notas.txt", "salida/ruido/a.wav"]:
        (entrada / rel).parent.mkdir(parents=True, exist_ok=True)
        (entrada / rel).write_bytes(b"x")
    rutas = buscar_wavs(entrada, excluir=entrada / "salida")
    assert [r.relative_to(entrada.resolve()).as_posix() for r in rutas] == \
        ["a.wav", "sub/B.WAV", "sub/c.flac"]


def test_grabacion_de_otra_marca_sin_metadatos(tmp_path):
    """Sin GUANO: la fecha sale del nombre y la clasificación funciona igual."""
    x = tren_pulsos(8, 0.1, pulso_fm(60e3, 28e3, 4), 1.0)
    ruta = escribir_wav(tmp_path / "SITIO3_20261106_191416.wav", x, guano=None)
    f = procesar_archivo(ruta, tmp_path, Parametros()).fila
    assert f["decision"] == "murcielago"
    assert f["fecha_hora"] == "2026-11-06 19:14:16"
    assert f["coordenadas"] == ""


def test_audiomoth(tmp_path):
    x = tren_pulsos(8, 0.1, pulso_fm(60e3, 28e3, 4), 1.0)
    ruta = escribir_wav(tmp_path / "5F3A2B10.WAV", x, guano=None,
                        comentario="Recorded at 21:05:09 07/11/2026 (UTC-6) by AudioMoth "
                                   "24F319055FE0B64C at medium gain while battery was 4.2V.")
    f = procesar_archivo(ruta, tmp_path, Parametros()).fila
    assert f["decision"] == "murcielago"
    assert f["fecha_hora"] == "2026-11-07 21:05:09"


def test_flac(tmp_path):
    x = tren_pulsos(8, 0.1, pulso_fm(60e3, 28e3, 4), 1.0)
    f = procesar_archivo(escribir_flac(tmp_path / "20261106_191416.flac", x), tmp_path,
                         Parametros()).fila
    assert f["decision"] == "murcielago", f["motivo"]
    assert f["n_pulsos_validos"] == 8
    assert f["fs_khz"] == 384


def test_expansion_temporal_manual(tmp_path):
    """Pettersson D240x y similares: WAV de 38.4 kHz que en realidad es 10 veces más agudo."""
    x = tren_pulsos(8, 0.1, pulso_fm(60e3, 28e3, 4), 1.0)
    ruta = escribir_wav(tmp_path / "te.wav", x, fs=38_400, guano=None)
    sin = procesar_archivo(ruta, tmp_path, Parametros()).fila
    assert sin["decision"] != "murcielago"
    assert "Expansión temporal" in sin["motivo"]          # aviso de muestreo bajo
    con = procesar_archivo(ruta, tmp_path, Parametros(expansion_temporal=10)).fila
    assert con["decision"] == "murcielago", con["motivo"]
    assert con["fs_khz"] == 384
    # el archivo dura 10 s a 38.4 kHz; en tiempo real, 1 s
    assert con["duracion_s"] == pytest.approx(1.0, abs=0.01)


def test_lote_no_se_detiene_y_no_modifica_originales(tmp_path):
    entrada = tmp_path / "Grabaciones ñandú"
    archivos = [
        escribir_wav(entrada / "a" / "fm.wav", tren_pulsos(6, 0.1, pulso_fm(60e3, 28e3, 4), 0.8),
                     guano=texto_guano(), relleno_guano=False),
        escribir_wav(entrada / "b" / "fm.wav", ruido_blanco(0.5), guano=texto_guano()),
        escribir_flac(entrada / "c.flac", ruido_blanco(0.5)),
    ]
    roto = entrada / "roto.wav"
    roto.write_bytes(b"RIFF\x00\x00\x00\x00WAVEbasura")
    archivos.append(roto)
    flac_roto = entrada / "roto.flac"
    flac_roto.write_bytes(b"fLaC basura")
    archivos.append(flac_roto)
    antes = {r: (_hash(r), r.stat().st_mtime_ns) for r in archivos}

    rutas = buscar_wavs(entrada)
    resultados = list(analizar_lote(rutas, entrada.resolve(), Parametros()))

    assert len(resultados) == 5
    por_ruta = {r.fila["ruta_relativa"].replace("\\", "/"): r.fila for r in resultados}
    assert por_ruta["roto.wav"]["decision"] == "error"
    assert por_ruta["roto.flac"]["decision"] == "error"
    assert "FLAC" in por_ruta["roto.flac"]["motivo"]
    assert por_ruta["a/fm.wav"]["decision"] == "murcielago"
    assert por_ruta["b/fm.wav"]["decision"] == "ruido"
    assert por_ruta["c.flac"]["decision"] == "ruido"
    for r, (h, m) in antes.items():
        assert _hash(r) == h and r.stat().st_mtime_ns == m


def test_lote_cancelable(tmp_path):
    rutas = [escribir_wav(tmp_path / f"{i}.wav", ruido_blanco(0.2)) for i in range(5)]
    vistos = []
    for r in analizar_lote(rutas, tmp_path, Parametros(), cancelado=lambda: len(vistos) >= 2):
        vistos.append(r)
    assert len(vistos) == 2


def test_config_json_ida_y_vuelta(tmp_path):
    p = Parametros(contraste_min_db=18.5, pulsos_min=4, filtro_paso_alto=False,
                   expansion_temporal=10)
    ruta = tmp_path / "Configuración.json"
    p.guardar_json(ruta)
    assert Parametros.cargar_json(ruta) == p
    assert Parametros().validar() == []
    assert Parametros(f_min_khz=130).validar()
    assert Parametros.desde_dict({"pulsos_min": 5.0, "desconocido": 1}).pulsos_min == 5
