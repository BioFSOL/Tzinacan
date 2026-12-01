"""Núcleo de la revisión manual: espectrograma de vista, audio y decisiones."""

from __future__ import annotations

import hashlib
import os
import wave

import numpy as np
import pytest

from tzinacan.core.config import Parametros
from tzinacan.core.lote import ErrorLote, depurar, leer_resultados
from tzinacan.core.revision import (Revision, audio_expandido,
                                                 escribir_wav_simple, espectrograma_vista)
from tzinacan.core.wav_guano import leer_wav
from sinteticos import FS, escribir_wav, pulso_fm, ruido_blanco

B_TADBRA = "Sitio B/TADBRA_20261105_190202.wav"
A_TADBRA = "Sitio A/TADBRA_20261105_190202.wav"


def _hashes(carpeta):
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in carpeta.rglob("*") if p.is_file()}


@pytest.fixture
def salida(grabaciones, tmp_path):
    s = tmp_path / "s"
    depurar(grabaciones, s, Parametros(), procesos=1)
    return s


def test_espectrograma_vista(tmp_path):
    x = ruido_blanco(2.0)
    x[int(1.0 * FS):][:len(pulso_fm(40e3, 40e3, 5))] += pulso_fm(40e3, 40e3, 5)
    w = leer_wav(escribir_wav(tmp_path / "a.wav", x))
    completo = espectrograma_vista(w, max_columnas=500)
    assert completo.db.shape[0] <= 500
    assert completo.f_khz[-1] == pytest.approx(192)            # hasta Nyquist
    zoom = espectrograma_vista(w, 0.99, 1.02, max_columnas=4000)
    assert zoom.t_s[0] >= 0.99 - 0.001 and zoom.t_s[-1] <= 1.02 + 0.001
    # el tono de 40 kHz aparece donde debe
    i_f = int(np.argmin(np.abs(zoom.f_khz - 40)))
    i_t = int(np.argmax(zoom.db[:, i_f]))
    assert 1.0 <= zoom.t_s[i_t] <= 1.006
    # con más resolución en frecuencia hay más filas y el mismo paso temporal
    fino = espectrograma_vista(w, 0.99, 1.02, multiplo_nfft=4)
    assert fino.db.shape[1] > zoom.db.shape[1]


@pytest.mark.parametrize("columnas", [100, 4000])
def test_fondo_vista_coincide_con_la_agrupacion(tmp_path, columnas):
    """Con ruido estacionario, quitar el fondo deja la mediana de cada frecuencia en ~0 dB,
    tanto en la vista general (columnas = máximo de varias tramas) como en el detalle."""
    from tzinacan.core.revision import fondo_vista
    w = leer_wav(escribir_wav(tmp_path / "a.wav", ruido_blanco(1.0)))  # 3000 tramas
    esp = espectrograma_vista(w, max_columnas=columnas)
    assert (esp.grupo > 1) == (columnas == 100)
    fondo = fondo_vista(w, 2, esp.grupo_fondo, salto=esp.salto)
    resto = np.median(esp.db - fondo[None, :], axis=0)[2:-2]  # sin los bordes 0 y Nyquist
    assert np.abs(resto).max() < 1.0


def test_audio_expandido(tmp_path):
    fs = 384_000
    x = 0.5 * np.sin(2 * np.pi * 40e3 * np.arange(fs) / fs)
    w = leer_wav(escribir_wav(tmp_path / "a.wav", x))
    for factor in (8, 10, 16, 20):
        m, fs_rep = audio_expandido(w, 0.2, 0.4, factor)
        assert fs_rep == fs // factor
        assert len(m) == pytest.approx(0.2 * fs, abs=2)
        assert m.dtype == np.int16 and np.abs(m).max() <= 32767 * 0.91
    # el pasa-banda quita un tono fuera de la banda elegida
    filtrado, _ = audio_expandido(w, 0.2, 0.4, 10, banda_khz=(60, 100))
    sin_filtro, _ = audio_expandido(w, 0.2, 0.4, 10)
    assert np.abs(filtrado).max() == pytest.approx(np.abs(sin_filtro).max(), rel=0.05)  # normalizado
    ruta = escribir_wav_simple(tmp_path / "rep.wav", filtrado, 38_400)
    with wave.open(str(ruta)) as r:
        assert r.getframerate() == 38_400 and r.getnframes() == len(filtrado)
    with pytest.raises(ValueError):
        audio_expandido(w, 0.2, 0.2, 10)


@pytest.mark.parametrize("factor", [1, 2, 4, 5])
def test_audio_rapido_se_remuestrea_a_48k(tmp_path, factor):
    """A 1/1–1/5 la frecuencia de reproducción pasaría de 48 kHz (muchas tarjetas de
    sonido no la reproducen): se remuestrea, conservando la duración y lo audible."""
    fs = 384_000
    t = np.arange(fs) / fs
    x = 0.4 * np.sin(2 * np.pi * 130e3 * t) + 0.2 * np.sin(2 * np.pi * 2e3 * factor * t)
    w = leer_wav(escribir_wav(tmp_path / "a.wav", x))
    m, fs_rep = audio_expandido(w, 0.0, 0.5, factor)
    assert fs_rep == 48_000
    assert len(m) / fs_rep == pytest.approx(0.5 * factor, rel=0.01)
    espectro = np.abs(np.fft.rfft(m.astype(float)))
    f = np.fft.rfftfreq(len(m), 1 / fs_rep)
    assert abs(f[np.argmax(espectro)] - 2e3) < 50     # el tono audible queda a 2 kHz
    # el ultrasónico (130 kHz / factor > 24 kHz) desaparece y no se amplifica
    assert np.abs(m).max() <= 32767


def test_espectrograma_cancelable(tmp_path):
    from tzinacan.core.revision import Cancelado
    w = leer_wav(escribir_wav(tmp_path / "a.wav", ruido_blanco(2.0)))
    with pytest.raises(Cancelado):
        espectrograma_vista(w, cancelado=lambda: True)


def test_espectrograma_vista_wav_flotante(tmp_path):
    """Los WAV de punto flotante se abren como mapa de memoria de solo lectura."""
    w = leer_wav(escribir_wav(tmp_path / "a.wav", ruido_blanco(0.5), flotante=True))
    from tzinacan.core.revision import fondo_vista
    esp = espectrograma_vista(w)
    assert fondo_vista(w, 2, esp.grupo_fondo, salto=esp.salto).shape[0] == esp.db.shape[1]


def test_decision_manual_mueve_copia_y_guarda(grabaciones, salida):
    originales = _hashes(grabaciones)
    rev = Revision.abrir(salida)
    assert rev.entrada == grabaciones.resolve()
    assert len(rev.eventos(A_TADBRA)) >= 8
    assert rev.ruta_audio(B_TADBRA) == grabaciones.resolve() / B_TADBRA

    fila = rev.establecer_decision(B_TADBRA, "murcielago")
    assert fila["decision_manual"] == "murcielago"
    assert (salida / "murcielago" / B_TADBRA).is_file()
    assert not (salida / "ruido" / B_TADBRA).exists()
    guardada = {f["ruta_relativa"]: f for f in leer_resultados(salida)}[B_TADBRA]
    assert guardada["decision_manual"] == "murcielago" and guardada["decision"] == "ruido"

    # quitar la decisión regresa la copia a la categoría automática
    rev.establecer_decision(B_TADBRA, "")
    assert (salida / "ruido" / B_TADBRA).is_file()
    assert not (salida / "murcielago" / B_TADBRA).exists()
    assert rev.fila(B_TADBRA)["decision_manual"] == ""

    assert rev.conteos()["revisados"] == 0
    assert _hashes(grabaciones) == originales  # originales intactos


def test_decision_sin_originales_disponibles(grabaciones, salida, tmp_path):
    """Revisión en otra computadora: no hay originales, se mueve la copia."""
    rev = Revision.abrir(salida)
    rev.entrada = tmp_path / "no existe"
    assert rev.ruta_audio(A_TADBRA) == salida / "murcielago" / A_TADBRA
    rev.establecer_decision(A_TADBRA, "ruido")
    assert (salida / "ruido" / A_TADBRA).is_file()
    assert not (salida / "murcielago" / A_TADBRA).exists()


def test_decision_sin_copias(grabaciones, tmp_path):
    s = tmp_path / "s"
    depurar(grabaciones, s, Parametros(copiar_archivos=False), procesos=1)
    rev = Revision.abrir(s)
    assert rev.copiar is False
    rev.establecer_decision(A_TADBRA, "ruido")
    assert not (s / "ruido").exists()  # no se crean copias si no se pidieron


def test_csv_bloqueado_no_aplica_decision(salida, monkeypatch):
    rev = Revision.abrir(salida)
    real = os.replace

    def bloqueado(a, b):
        if str(b).endswith("resultados_depuracion.csv"):
            raise PermissionError("en uso")
        return real(a, b)

    monkeypatch.setattr(os, "replace", bloqueado)
    with pytest.raises(ErrorLote, match="Excel"):
        rev.establecer_decision(B_TADBRA, "murcielago")
    assert rev.fila(B_TADBRA)["decision_manual"] == ""
    assert (salida / "ruido" / B_TADBRA).is_file()


def test_exportar(salida, tmp_path):
    rev = Revision.abrir(salida)
    rev.establecer_decision(B_TADBRA, "revisar")
    destino = rev.exportar(tmp_path / "decisiones exportadas.csv")
    texto = destino.read_text(encoding="utf-8-sig")
    assert "decision_final" in texto.splitlines()[0]
    linea = next(l for l in texto.splitlines() if l.startswith("TADBRA") and "Sitio B" in l)
    assert linea.endswith(",revisar")


def test_reejecutar_tras_revision_conserva_decisiones(grabaciones, salida):
    Revision.abrir(salida).establecer_decision(B_TADBRA, "murcielago")
    depurar(grabaciones, salida, Parametros(), procesos=1)
    assert Revision.abrir(salida).fila(B_TADBRA)["decision_manual"] == "murcielago"
    assert (salida / "murcielago" / B_TADBRA).is_file()
