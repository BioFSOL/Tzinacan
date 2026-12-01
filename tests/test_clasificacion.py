"""Clasificación de grabaciones sintéticas (casos que pasaban con la versión en R)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from tzinacan.core.config import Parametros
from tzinacan.core.lote import procesar_archivo
from sinteticos import (FS, escribir_wav, insertar, pulso_fm, ruido_blanco, texto_guano,
                        tren_pulsos)

# Configuraciones probadas: la de fábrica y una sin filtro pasa-altas ni
# sospecha de insecto (el resultado no debe depender de esas opciones).
CONFIGS = {
    "espectrograma": dict(),
    "sin_filtro": dict(filtro_paso_alto=False, detectar_insectos=False),
}
MODOS = list(CONFIGS)


def _procesar(ruta: Path, modo: str = "espectrograma"):
    p = Parametros(**CONFIGS[modo])
    return procesar_archivo(ruta, ruta.parent, p)


# --- Constructores de casos -------------------------------------------------

def caso_fm(tmp: Path) -> Path:
    x = tren_pulsos(15, 0.110, pulso_fm(60e3, 28e3, 4), 1.9)
    return escribir_wav(tmp / "fm.wav", x, guano=texto_guano(**{"Species Auto ID": "TADBRA"}))


def caso_molosido(tmp: Path) -> Path:
    x = tren_pulsos(10, 0.200, pulso_fm(24e3, 20e3, 10, amp=0.1), 2.3, semilla=1)
    return escribir_wav(tmp / "molosido.wav", x, guano=texto_guano(**{"Species Auto ID": "MOLRUF"}))


def caso_ruido_blanco(tmp: Path) -> Path:
    x = ruido_blanco(2.0, semilla=2)
    return escribir_wav(tmp / "ruido.wav", x, guano=texto_guano(**{"Species Auto ID": "TADBRA"}))


def caso_lluvia(tmp: Path) -> Path:
    rng = np.random.default_rng(3)
    x = ruido_blanco(3.0, semilla=3)
    n = int(0.0003 * FS)
    for t in np.sort(rng.uniform(0.05, 2.9, 25)):
        insertar(x, rng.normal(0, 0.3, n), t)
    return escribir_wav(tmp / "lluvia.wav", x, guano=texto_guano(**{"Species Auto ID": "EPTFUS"}))


def caso_tono(tmp: Path) -> Path:
    x = ruido_blanco(2.0, semilla=4)
    x += 0.2 * np.sin(2 * np.pi * 40e3 * np.arange(len(x)) / FS)
    return escribir_wav(tmp / "tono.wav", x, guano=texto_guano())


def caso_un_pulso(tmp: Path) -> Path:
    x = ruido_blanco(1.0, semilla=5)
    insertar(x, pulso_fm(60e3, 28e3, 4), 0.4)
    return escribir_wav(tmp / "un_pulso.wav", x, guano=texto_guano())


def caso_tonos_graves(tmp: Path) -> Path:
    x = ruido_blanco(2.0, semilla=6)
    t = np.arange(len(x)) / FS
    x += 0.4 * np.sin(2 * np.pi * 3e3 * t) + 0.4 * np.sin(2 * np.pi * 7e3 * t)
    return escribir_wav(tmp / "graves.wav", x, guano=None)


def caso_largo_256k(tmp: Path) -> Path:
    fs = 256_000
    x = tren_pulsos(41, 0.355, pulso_fm(50e3, 25e3, 5, fs=fs), 15.0, fs=fs, t0=0.2, semilla=7)
    return escribir_wav(tmp / "largo_256k.wav", x, fs=fs, guano=texto_guano())


# --- Pruebas ----------------------------------------------------------------

@pytest.mark.parametrize("modo", MODOS)
def test_fm_es_murcielago(tmp_path, modo):
    r = _procesar(caso_fm(tmp_path), modo)
    assert r.fila["decision"] == "murcielago", r.fila["motivo"]
    assert r.fila["n_pulsos_validos"] == 15
    assert 25 <= r.fila["f_min_mediana_khz"] <= 35
    assert 50 <= r.fila["f_max_mediana_khz"] <= 62
    assert 100 <= r.fila["intervalo_mediano_ms"] <= 120


@pytest.mark.parametrize("modo", MODOS)
def test_molosido_debil_es_murcielago(tmp_path, modo):
    r = _procesar(caso_molosido(tmp_path), modo)
    assert r.fila["decision"] == "murcielago", r.fila["motivo"]
    assert r.fila["n_pulsos_validos"] == 10
    assert 18 <= r.fila["f_pico_mediana_khz"] <= 26


@pytest.mark.parametrize("modo", MODOS)
def test_ruido_blanco_es_ruido(tmp_path, modo):
    r = _procesar(caso_ruido_blanco(tmp_path), modo)
    assert r.fila["decision"] == "ruido", r.fila["motivo"]


@pytest.mark.parametrize("modo", MODOS)
def test_lluvia_es_ruido_de_banda_ancha(tmp_path, modo):
    r = _procesar(caso_lluvia(tmp_path), modo)
    assert r.fila["decision"] == "ruido", r.fila["motivo"]
    # no sobresale de sus frecuencias vecinas
    assert "contraste" in r.fila["motivo"]
    assert r.fila["n_eventos"] > 0


@pytest.mark.parametrize("modo", MODOS)
def test_tono_continuo_es_revisar(tmp_path, modo):
    r = _procesar(caso_tono(tmp_path), modo)
    assert r.fila["decision"] == "revisar"
    assert "fondo tonal" in r.fila["motivo"]


@pytest.mark.parametrize("modo", MODOS)
def test_un_pulso_es_revisar(tmp_path, modo):
    r = _procesar(caso_un_pulso(tmp_path), modo)
    assert r.fila["decision"] == "revisar", r.fila["motivo"]
    assert r.fila["n_pulsos_validos"] == 1


@pytest.mark.parametrize("modo", MODOS)
def test_tonos_graves_fuera_de_banda_son_ruido(tmp_path, modo):
    r = _procesar(caso_tonos_graves(tmp_path), modo)
    assert r.fila["decision"] == "ruido", r.fila["motivo"]


def test_archivo_que_no_es_wav_da_error(tmp_path):
    ruta = tmp_path / "no_es_audio.wav"
    ruta.write_text("esto no es un wav", encoding="utf-8")
    r = _procesar(ruta)
    assert r.fila["decision"] == "error"
    assert "RIFF" in r.fila["motivo"]


def test_archivo_demasiado_corto_da_error(tmp_path):
    ruta = escribir_wav(tmp_path / "corto.wav", ruido_blanco(0.0005))
    r = _procesar(ruta)
    assert r.fila["decision"] == "error"
    assert "corta" in r.fila["motivo"]


@pytest.mark.parametrize("modo", MODOS)
def test_archivo_largo_256k_rapido(tmp_path, modo):
    ruta = caso_largo_256k(tmp_path)
    t0 = time.perf_counter()
    r = _procesar(ruta, modo)
    transcurrido = time.perf_counter() - t0
    assert r.fila["decision"] == "murcielago", r.fila["motivo"]
    assert r.fila["n_pulsos_validos"] == 41
    assert r.fila["fs_khz"] == 256
    assert transcurrido < 5, f"tardó {transcurrido:.1f} s"


@pytest.mark.parametrize("modo", MODOS)
def test_resultado_no_depende_del_tamano_de_bloque(tmp_path, modo, monkeypatch):
    from tzinacan.core import deteccion
    ruta = caso_largo_256k(tmp_path)
    grande = _procesar(ruta, modo).eventos
    monkeypatch.setattr(deteccion, "TRAMAS_POR_BLOQUE", 777)
    chico = _procesar(ruta, modo).eventos
    assert len(grande) == len(chico)
    for a, b in zip(grande, chico):
        assert a.valido == b.valido
        assert a.t_pico_s == pytest.approx(b.t_pico_s)
        assert a.snr_db == pytest.approx(b.snr_db, abs=0.05)


def test_espectrograma_reducido(tmp_path):
    from tzinacan.core.deteccion import COLUMNAS_ESPECTROGRAMA
    ruta = caso_largo_256k(tmp_path)
    r = procesar_archivo(ruta, tmp_path, Parametros(), con_espectrograma=True)
    esp = r.analisis.espectrograma
    assert esp.db.shape[0] <= COLUMNAS_ESPECTROGRAMA
    assert esp.db.shape[1] == len(esp.f_khz)
    assert esp.t_s[-1] <= 15.0
    assert esp.f_khz[0] >= 9 and esp.f_khz[-1] <= 125
