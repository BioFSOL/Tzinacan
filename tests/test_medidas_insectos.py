"""Medidas de forma de los pulsos, llamadas y criterio de sospecha de insecto."""

from __future__ import annotations

import numpy as np
import pytest

from tzinacan.core.config import Parametros
from tzinacan.core.deteccion import (Evento, agrupar_llamadas, caracterizar_tren,
                                                  forma_pulso)
from tzinacan.core.lote import leer_pulsos, leer_resultados, procesar_archivo
from tzinacan.core.revision import eventos_desde_filas
from sinteticos import FS, escribir_wav, insertar, pulso_fm, ruido_blanco, tren_pulsos

MODOS = [dict(), dict(filtro_paso_alto=False)]
# sin el criterio de descenso, los tonos planos de insecto son "pulsos"
SIN_DESCENSO = [dict(descenso_min_khz_ms=-5), dict(descenso_min_khz_ms=-5, filtro_paso_alto=False)]


def _procesar(ruta, **kw):
    return procesar_archivo(ruta, ruta.parent, Parametros(**kw))


def pulso_cf_fm(fs=FS, dur_cf_ms=20, dur_fm_ms=3, f_cf=61e3, f_fin=48e3, amp=0.3):
    """Pulso tipo murciélago CF: tono constante con barrido final, fase continua."""
    n1, n2 = int(dur_cf_ms / 1000 * fs), int(dur_fm_ms / 1000 * fs)
    f = np.concatenate([np.full(n1, f_cf), np.linspace(f_cf, f_fin, n2)])
    env = np.ones(n1 + n2)
    r = int(0.001 * fs)
    env[:r], env[-r:] = np.linspace(0, 1, r), np.linspace(1, 0, r)
    return amp * env * np.sin(2 * np.pi * np.cumsum(f) / fs)


# --- forma de un pulso ------------------------------------------------------

def test_forma_de_barrido_fm():
    t = np.arange(12) * 0.35
    f = 60 - 8 * t              # 8 kHz/ms, descendente
    m = forma_pulso(t, f, 3.0)
    assert m["tipo"] == "FM"
    assert m["pendiente_khz_ms"] == pytest.approx(8, rel=0.01)
    assert m["ancho_banda_khz"] == pytest.approx(f[0] - f[-1])
    assert m["f_inicio_khz"] > m["f_final_khz"]


def test_forma_fm_que_termina_plano_es_fm_qcf():
    t = np.arange(20) * 0.35
    f = np.concatenate([np.linspace(45, 25, 8), np.full(12, 24.0) - np.arange(12) * 0.05])
    m = forma_pulso(t, f, 3.0)
    assert m["tipo"] == "FM-QCF"
    assert m["fc_khz"] == pytest.approx(24, abs=1)


def test_forma_de_tono_es_cf():
    t = np.arange(10) * 0.35
    m = forma_pulso(t, np.full(10, 40.0), 3.0)
    assert m["tipo"] == "CF/QCF"
    assert m["ancho_banda_khz"] == 0
    assert m["fc_khz"] == 40


# --- llamadas y tren --------------------------------------------------------

def _ev(t0, dur_ms, ancho=1.0, valido=True, f=20.0):
    return Evento(t_inicio_s=t0, t_fin_s=t0 + dur_ms / 1000, t_pico_s=t0 + dur_ms / 2000,
                  dur_ms=dur_ms, snr_db=20, f_pico_khz=f, f_max_khz=f, f_min_khz=f,
                  planitud=0.1, valido=valido, f_inicio_khz=f, f_final_khz=f,
                  ancho_banda_khz=ancho, fc_khz=f, pendiente_khz_ms=0, tipo="CF/QCF")


def test_fragmentos_cercanos_forman_una_llamada():
    # tres fragmentos separados por 1 ms (una llamada) y otro 100 ms después
    evs = [_ev(0.0, 5), _ev(0.006, 5), _ev(0.012, 0.3, valido=False), _ev(0.112, 5)]
    ll = agrupar_llamadas(evs, 3.0)
    assert len(ll) == 2
    assert ll[0].validos == 2
    assert ll[0].dur_ms == pytest.approx(12.3)


def test_sonido_continuo_fragmentado_es_sospechoso():
    # canto de 300 ms cortado en fragmentos de 5 ms con huecos de 0.5 ms
    evs = [_ev(k * 0.0055, 5) for k in range(55)]
    t = caracterizar_tren(evs, Parametros())
    assert t.n_llamadas == 1
    assert t.fraccion_en_largos == 1
    assert t.sospecha_insecto
    assert "continuos" in t.motivo_insecto


def test_tren_estrecho_rapido_y_regular_es_sospechoso():
    evs = [_ev(k * 0.025, 6) for k in range(30)]
    t = caracterizar_tren(evs, Parametros())
    assert t.intervalo_ms == pytest.approx(25)
    assert t.dispersion_intervalo == pytest.approx(0, abs=1e-6)
    assert t.sospecha_insecto
    assert "regular" in t.motivo_insecto


def test_tren_estrecho_lento_no_es_sospechoso():
    evs = [_ev(k * 0.2, 10) for k in range(10)]   # molósido: intervalo de 200 ms
    t = caracterizar_tren(evs, Parametros())
    assert not t.sospecha_insecto


def test_tren_de_banda_ancha_no_es_sospechoso():
    evs = [_ev(k * 0.025, 4, ancho=20) for k in range(30)]   # zumbido de alimentación FM
    t = caracterizar_tren(evs, Parametros())
    assert t.fraccion_banda_estrecha == 0
    assert not t.sospecha_insecto


def test_se_puede_desactivar():
    evs = [_ev(k * 0.025, 6) for k in range(30)]
    assert not caracterizar_tren(evs, Parametros(detectar_insectos=False)).sospecha_insecto


# --- archivos sintéticos completos -------------------------------------------

@pytest.mark.parametrize("kw", MODOS)
def test_murcielago_fm_mide_forma(tmp_path, kw):
    ruta = escribir_wav(tmp_path / "fm.wav", tren_pulsos(15, 0.110, pulso_fm(60e3, 28e3, 4), 1.9))
    f = _procesar(ruta, **kw).fila
    assert f["decision"] == "murcielago"
    assert f["tipo_pulso"] == "FM"
    assert f["pendiente_mediana_khz_ms"] > 4
    assert 26 <= f["fc_mediana_khz"] <= 36
    assert f["ancho_banda_mediano_khz"] > 10
    assert f["n_llamadas"] == 15
    assert f["sospecha_insecto"] is False


def test_descarta_tonos_planos_de_insecto(tmp_path):
    # tren rápido y regular de tonos de 40 kHz sin descenso de frecuencia
    x = tren_pulsos(40, 0.025, pulso_fm(40e3, 40e3, 6), 1.2, semilla=2)
    f = _procesar(escribir_wav(tmp_path / "insecto.wav", x)).fila
    assert f["decision"] == "ruido", f["motivo"]
    assert "sin descenso" in f["motivo"]
    # sin el criterio de descenso, son pulsos y entra la sospecha de insecto
    f2 = _procesar(tmp_path / "insecto.wav", descenso_min_khz_ms=-5).fila
    assert f2["decision"] == "revisar" and f2["sospecha_insecto"] is True, f2["motivo"]


@pytest.mark.parametrize("kw", SIN_DESCENSO)
def test_insecto_regular_va_a_revisar(tmp_path, kw):
    x = tren_pulsos(40, 0.025, pulso_fm(40e3, 40e3, 6), 1.2, semilla=2)
    f = _procesar(escribir_wav(tmp_path / "insecto.wav", x), **kw).fila
    assert f["decision"] == "revisar", f["motivo"]
    assert "insecto" in f["motivo"]
    assert f["sospecha_insecto"] is True
    assert f["tipo_pulso"] == "CF/QCF"
    # desactivado: el mismo archivo es murciélago
    f2 = _procesar(tmp_path / "insecto.wav", detectar_insectos=False, **kw).fila
    assert f2["decision"] == "murcielago"


@pytest.mark.parametrize("kw", MODOS)
def test_canto_continuo_va_a_revisar(tmp_path, kw):
    # tono de 300 ms con la amplitud modulada (se fragmenta en "pulsos")
    x = ruido_blanco(1.0, semilla=8)
    n = int(0.3 * FS)
    t = np.arange(n) / FS
    canto = 0.3 * (0.6 + 0.4 * np.sign(np.sin(2 * np.pi * 180 * t))) * np.sin(2 * np.pi * 20e3 * t)
    insertar(x, canto, 0.3)
    f = _procesar(escribir_wav(tmp_path / "canto.wav", x), **kw).fila
    assert f["decision"] != "murcielago", f["motivo"]


@pytest.mark.parametrize("kw", MODOS)
def test_murcielago_cf_sigue_siendo_murcielago(tmp_path, kw):
    x = tren_pulsos(10, 0.08, pulso_cf_fm(), 1.0, semilla=4)
    f = _procesar(escribir_wav(tmp_path / "cf.wav", x), **kw).fila
    assert f["decision"] == "murcielago", f["motivo"]
    assert f["tipo_pulso"] in ("FM-QCF", "CF/QCF")
    assert 59 <= f["fc_mediana_khz"] <= 63


def test_tablas_guardan_y_leen_medidas(tmp_path):
    from tzinacan.core.lote import depurar
    e = tmp_path / "e"
    escribir_wav(e / "fm.wav", tren_pulsos(6, 0.1, pulso_fm(60e3, 28e3, 4), 0.8))
    depurar(e, tmp_path / "s", Parametros(), procesos=1)
    fila = leer_resultados(tmp_path / "s")[0]
    assert fila["tipo_pulso"] == "FM"
    assert fila["sospecha_insecto"] is False
    assert isinstance(fila["planitud_fondo"], float)
    eventos = eventos_desde_filas(leer_pulsos(tmp_path / "s"))
    validos = [ev for ev in eventos if ev.valido]
    assert validos and all(ev.tipo == "FM" and ev.fc_khz > 20 for ev in validos)


def test_pulsos_de_version_anterior_se_leen(tmp_path):
    # tabla sin las columnas de forma: los eventos se leen con medidas vacías
    filas = [dict(t_inicio_s=0.1, t_fin_s=0.105, t_pico_s=0.102, dur_ms=5.0, snr_db=20.0,
                  f_pico_khz=40.0, f_max_khz=41.0, f_min_khz=39.0, planitud=0.1, valido=True)]
    ev = eventos_desde_filas(filas)[0]
    assert np.isnan(ev.fc_khz) and ev.tipo == ""
