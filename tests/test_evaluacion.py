"""Evaluación contra decisiones manuales y calibración de parámetros."""

from __future__ import annotations

import json

import pytest

from tzinacan import cli
from tzinacan.core.config import Parametros
from tzinacan.core.evaluacion import (ErrorEvaluacion, calibrar, cargar_archivos,
                                                   evaluar, evaluar_carpeta, redecidir)
from tzinacan.core.lote import depurar, leer_resultados
from tzinacan.core.revision import Revision

A_TADBRA = "Sitio A/TADBRA_20261105_190202.wav"
B_TADBRA = "Sitio B/TADBRA_20261105_190202.wav"
NOISE = "Sitio B/NOISE_20261105_190300.wav"
UN_PULSO = "un_pulso.WAV"


@pytest.fixture
def salida(grabaciones, tmp_path):
    s = tmp_path / "salida"
    depurar(grabaciones, s, Parametros(), procesos=1)
    return s


def _revisar(salida, decisiones: dict[str, str]) -> None:
    r = Revision.abrir(salida)
    for rel, d in decisiones.items():
        r.establecer_decision(rel, d)


def test_matriz_de_confusion():
    ev = evaluar([("murcielago", "murcielago"), ("murcielago", "ruido"), ("ruido", "murcielago"),
                  ("ruido", "ruido"), ("revisar", "revisar"), ("", "murcielago")])
    assert ev.revisados == 5
    assert ev.referencias == 4
    assert ev.perdidos == 1 and ev.falsos == 1 and ev.aciertos == 2
    assert ev.sensibilidad() == 0.5 and ev.especificidad() == 0.5
    assert "manual" in ev.texto()


def test_evaluar_sin_decisiones_manuales_avisa(salida):
    with pytest.raises(ErrorEvaluacion, match="decisiones manuales"):
        evaluar_carpeta(salida)


def test_evaluar_carpeta(salida):
    # el archivo de un solo pulso (auto: revisar) es murciélago según la persona,
    # y el ruido blanco (auto: ruido) es ruido
    _revisar(salida, {UN_PULSO: "murcielago", B_TADBRA: "ruido", A_TADBRA: "murcielago"})
    ev = evaluar_carpeta(salida)
    assert ev.revisados == 3
    assert ev.celda("murcielago", "revisar") == 1
    assert ev.celda("ruido", "ruido") == 1
    assert ev.celda("murcielago", "murcielago") == 1


def test_redecidir_reproduce_la_decision_guardada(salida):
    archivos, avisos = cargar_archivos(salida)
    assert not avisos
    nuevas = redecidir(archivos, Parametros())
    assert nuevas == [a.automatica for a in archivos]


def test_calibrar_encuentra_parametros_mejores(salida):
    # con pulsos_min = 1 el archivo de un pulso sería murciélago: si la persona dice
    # que lo es, la calibración debe preferir bajar el número de pulsos
    _revisar(salida, {UN_PULSO: "murcielago", B_TADBRA: "ruido", A_TADBRA: "murcielago",
                      NOISE: "murcielago"})
    cal = calibrar(salida, Parametros())
    assert cal.actual.evaluacion.a_revisar == 1
    assert cal.mejor.evaluacion.costo < cal.actual.evaluacion.costo
    assert cal.mejor.parametros.pulsos_min < 3
    assert any("archivos de referencia" in a for a in cal.avisos)   # pocos casos
    # las combinaciones están ordenadas por costo y no se repiten resultados
    costos = [c.evaluacion.costo for c in cal.combinaciones]
    assert costos == sorted(costos)


def test_calibrar_sin_referencias(salida):
    _revisar(salida, {UN_PULSO: "revisar"})
    with pytest.raises(ErrorEvaluacion, match="murciélago o ruido"):
        calibrar(salida, Parametros())


def test_calibrar_cancelado(salida):
    _revisar(salida, {A_TADBRA: "murcielago"})
    with pytest.raises(ErrorEvaluacion, match="cancelada"):
        calibrar(salida, Parametros(), cancelado=lambda: True)


def test_cli_evaluar_y_calibrar(salida, tmp_path, capsys):
    _revisar(salida, {UN_PULSO: "murcielago", B_TADBRA: "ruido"})
    destino = tmp_path / "mejor.json"
    codigo = cli.main(["--evaluar", str(salida), "--calibrar", "--guardar-config", str(destino)])
    salida_texto = capsys.readouterr().out
    assert codigo == 0
    assert "EVALUACIÓN" in salida_texto and "CALIBRACIÓN" in salida_texto
    datos = json.loads(destino.read_text(encoding="utf-8"))
    assert datos["pulsos_min"] < 3
    # las decisiones manuales no cambian al evaluar
    assert {f["ruta_relativa"]: f["decision_manual"] for f in leer_resultados(salida)}[UN_PULSO] \
        == "murcielago"


def test_cli_exige_carpetas(capsys):
    with pytest.raises(SystemExit):
        cli.main([])
    assert "--entrada" in capsys.readouterr().err


def test_cli_calibrar_sin_evaluar(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--calibrar"])
