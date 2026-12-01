"""Detector «espectrograma» y comparación con tablas de selección de Raven Pro."""

from __future__ import annotations

import json
import math

import pytest

from tzinacan import cli
from tzinacan.core.config import Parametros
from tzinacan.core.deteccion import Evento, es_pulso_valido
from tzinacan.core.raven import (ErrorRaven, comparar_carpeta, leer_tabla_raven,
                                              nombre_grabacion, texto_comparacion)
from sinteticos import escribir_wav, pulso_fm, ruido_blanco, tren_pulsos
from test_ui import esperar

ENCABEZADO = ("Selection\tView\tChannel\tBegin Time (s)\tEnd Time (s)\tLow Freq (Hz)\t"
              "High Freq (Hz)\n")


def _tabla(ruta, recuadros) -> None:
    """Tabla al estilo de Raven: cada selección repetida (oscilograma y espectrograma)."""
    lineas = [ENCABEZADO]
    for k, (t0, t1, f0, f1) in enumerate(recuadros, start=1):
        for vista in ("Waveform 1", "Spectrogram 1"):
            lineas.append(f"{k}\t{vista}\t1\t{t0:.6f}\t{t1:.6f}\t{f0 * 1000:.1f}\t{f1 * 1000:.1f}\n")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("".join(lineas), encoding="utf-8")


@pytest.fixture
def marcadas(tmp_path):
    """Grabación con 8 pulsos FM (t = 0.1, 0.2, … 0.8 s). La tabla marca 6 de
    ellos y un recuadro donde no hay nada; otra tabla vacía es de puro ruido
    y otra no tiene WAV."""
    entrada = tmp_path / "Grabaciones" / "Sitio"
    escribir_wav(entrada / "TADBRA_20261106_191122.wav",
                 tren_pulsos(8, 0.1, pulso_fm(60e3, 28e3, 4), 1.0))
    escribir_wav(entrada / "NOISE_20261106_190000.wav", ruido_blanco(0.8))
    tablas = tmp_path / "Tablas Raven"
    recuadros = [(0.1 + k * 0.1, 0.104 + k * 0.1, 27, 61) for k in range(6)]
    recuadros.append((0.95, 0.96, 27, 61))        # no hay pulso ahí
    _tabla(tablas / "TADBRA_20261106_191122.Table.1.selections.txt", recuadros)
    _tabla(tablas / "NOISE_20261106_190000.Table.1.selections.txt", [])
    _tabla(tablas / "FALTA_20261106_190000.Table.1.selections.txt", [(0.1, 0.2, 20, 30)])
    return tablas, tmp_path / "Grabaciones"


# --- lectura de tablas -------------------------------------------------------

def test_lee_tabla_sin_repetir_vistas(tmp_path):
    ruta = tmp_path / "x.Table.1.selections.txt"
    _tabla(ruta, [(1.0, 1.01, 20, 25), (0.5, 0.52, 22, 30)])
    sel = leer_tabla_raven(ruta)
    assert len(sel) == 2
    assert sel[0].t_inicio_s == pytest.approx(0.5)          # ordenadas por tiempo
    assert sel[0].f_min_khz == pytest.approx(22) and sel[0].f_max_khz == pytest.approx(30)


def test_tabla_sin_frecuencias_y_tabla_invalida(tmp_path):
    ruta = tmp_path / "a.txt"
    ruta.write_text("Selection\tBegin Time (s)\tEnd Time (s)\n1\t0.1\t0.2\n", encoding="latin-1")
    sel = leer_tabla_raven(ruta)
    assert len(sel) == 1 and sel[0].f_min_khz is None
    mala = tmp_path / "b.txt"
    mala.write_text("hola\tmundo\n1\t2\n", encoding="utf-8")
    with pytest.raises(ErrorRaven, match="Raven"):
        leer_tabla_raven(mala)


@pytest.mark.parametrize("nombre, esperado", [
    ("MOLRUF_20261106_191416.Table.1.selections.txt", "MOLRUF_20261106_191416"),
    ("grabación 3.selections.txt", "grabación 3"),
    ("otra.wav.txt", "otra"),
])
def test_nombre_de_la_grabacion(tmp_path, nombre, esperado):
    assert nombre_grabacion(tmp_path / nombre) == esperado


# --- comparación ---------------------------------------------------------------

def test_compara_con_las_tablas(marcadas):
    tablas, grabaciones = marcadas
    c = comparar_carpeta(tablas, grabaciones, Parametros())
    por_nombre = {a.nombre: a for a in c.archivos}
    a = por_nombre["TADBRA_20261106_191122"]
    assert (a.marcados, a.encontrados, a.perdidos, a.falsos) == (7, 6, 1, 2)
    assert a.perdidos_s == [pytest.approx(0.95)]
    assert a.decision == "murcielago"
    ruido = por_nombre["NOISE_20261106_190000"]
    assert (ruido.marcados, ruido.falsos, ruido.decision) == (0, 0, "ruido")
    assert "no se encontró" in por_nombre["FALTA_20261106_190000"].error
    assert any("FALTA" in x for x in c.avisos)
    assert c.sensibilidad() == pytest.approx(6 / 7)
    assert c.precision() == pytest.approx(6 / 8)
    assert "Pulsos marcados: 7" in texto_comparacion(c)


def test_comparar_carpetas_inexistentes(tmp_path):
    with pytest.raises(ErrorRaven, match="tablas"):
        comparar_carpeta(tmp_path / "no", tmp_path, Parametros())
    (tmp_path / "vacia").mkdir()
    with pytest.raises(ErrorRaven, match="No hay tablas"):
        comparar_carpeta(tmp_path / "vacia", tmp_path, Parametros())


def test_cli_raven(marcadas, capsys):
    tablas, grabaciones = marcadas
    assert cli.main(["--raven", str(tablas), "--entrada", str(grabaciones)]) == 0
    texto = capsys.readouterr().out
    assert "RAVEN" in texto and "TADBRA_20261106_191122" in texto
    with pytest.raises(SystemExit):
        cli.main(["--raven", str(tablas)])
    assert "--entrada" in capsys.readouterr().err


# --- criterio de pulso válido ----------------------------------------------------

def _ev(**kw) -> Evento:
    datos = dict(t_inicio_s=0, t_fin_s=0.01, t_pico_s=0.005, dur_ms=8, snr_db=30, f_pico_khz=30,
                 f_max_khz=40, f_min_khz=25, planitud=0.1, contraste_db=20, contraste_fm_db=22,
                 descenso_khz_ms=0.2, actividad_vecina=0.01)
    datos.update(kw)
    return Evento(**datos)


def test_criterio_del_detector_espectrograma():
    p = Parametros()
    assert es_pulso_valido(_ev(), p)
    assert not es_pulso_valido(_ev(contraste_db=10, contraste_fm_db=10), p)
    assert not es_pulso_valido(_ev(descenso_khz_ms=0.0), p)              # plano
    assert not es_pulso_valido(_ev(actividad_vecina=0.3), p)             # rodeado de ruido
    assert not es_pulso_valido(_ev(dur_ms=2), p)
    # barrido FM: poco contraste con las vecinas cercanas, pero baja rápido
    assert es_pulso_valido(_ev(contraste_db=8, contraste_fm_db=25, descenso_khz_ms=3), p)
    assert not es_pulso_valido(_ev(contraste_db=8, contraste_fm_db=25, descenso_khz_ms=0.5), p)
    # un evento del detector clásico (sin esas medidas) no es válido con este detector
    assert not es_pulso_valido(_ev(contraste_db=math.nan, contraste_fm_db=math.nan,
                                   descenso_khz_ms=math.nan, actividad_vecina=math.nan), p)


def test_configuracion_de_version_anterior(tmp_path):
    """Parámetros del detector retirado: se ignoran, y su duración mínima de 1 ms
    (pensada para ese detector) se reemplaza por la actual."""
    ruta = tmp_path / "configuracion_usada.json"
    ruta.write_text(json.dumps({"parametros": {"snr_min_db": 16.5, "dur_min_ms": 1.0,
                                               "modo_fondo": "frecuencia", "pulsos_min": 4}}),
                    encoding="utf-8")
    p = Parametros.cargar_json(ruta)
    assert p.dur_min_ms == Parametros().dur_min_ms and p.pulsos_min == 4
    assert not hasattr(p, "snr_min_db") and not hasattr(p, "detector")
    ruta.write_text(json.dumps({"detector": "espectrograma", "contraste_min_db": 14,
                                "dur_min_ms": 6.0}), encoding="utf-8")
    p = Parametros.cargar_json(ruta)
    assert p.contraste_min_db == 14 and p.dur_min_ms == 6.0
    assert Parametros(umbral_extension_db=20).validar()


# --- interfaz ------------------------------------------------------------------

def test_panel_sin_selector_de_detector(qapp):
    from tzinacan.ui.panel_parametros import PanelParametros
    panel = PanelParametros()  # se conserva la referencia: si no, Qt destruye los controles
    c = panel._controles
    for retirado in ("detector", "snr_min_db", "planitud_max", "modo_fondo",
                     "hueco_union_tramas"):
        assert retirado not in c
    assert c["contraste_min_db"].isEnabled()
    assert c["expansion_temporal"].specialValueText() == "Automático"


def test_dialogo_raven(qapp, marcadas):
    from tzinacan.ui.dialogo_raven import DialogoRaven
    tablas, grabaciones = marcadas
    dlg = DialogoRaven(str(tablas), str(grabaciones), Parametros)
    dlg.show()
    dlg.comparar()
    esperar(lambda: dlg.resultado is not None, 60)
    assert dlg.tabla.rowCount() == 3
    assert "Pulsos marcados: <b>7</b>" in dlg.resumen.text()
    filas = {dlg.tabla.item(i, 0).text(): i for i in range(3)}
    i = filas["TADBRA_20261106_191122"]
    assert dlg.tabla.item(i, 3).text() == "1"
    assert "0.95" in dlg.tabla.item(i, 3).toolTip()
    assert "FALTA" in dlg.avisos.text()
    dlg.close()


def test_ventana_abre_comparacion_raven(qapp, marcadas, tmp_path):
    from PySide6.QtCore import QSettings
    from tzinacan.app import cerrar_ventana
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    tablas, grabaciones = marcadas
    ajustes = QSettings(str(tmp_path / "r.ini"), QSettings.Format.IniFormat)
    ajustes.setValue("tablas_raven", str(tablas))
    v = VentanaPrincipal(ajustes)
    v.sel_entrada.establecer(grabaciones)
    v.comparar_con_raven()
    dlg = v.dialogo_raven
    assert dlg.sel_tablas.ruta() == tablas and dlg.sel_grabaciones.ruta() == grabaciones
    dlg.close()
    assert v.dialogo_raven is None
    cerrar_ventana(v)
