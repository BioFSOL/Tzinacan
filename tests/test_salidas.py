"""Salidas del lote (CSV, copias, PNG, JSON) y línea de comandos."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tzinacan.core.config import Parametros
from tzinacan.core.lote import (ErrorLote, colocar_copia, depurar,
                                             escribir_csv, leer_pulsos, leer_resultados)
from sinteticos import escribir_wav, pulso_fm, ruido_blanco, texto_guano, tren_pulsos

RAIZ = Path(__file__).resolve().parents[1]


def _hash(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _leer_csv(ruta: Path) -> list[dict]:
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("procesos", [1, 2])
def test_salidas_completas(grabaciones, tmp_path, procesos):
    salida = tmp_path / "Depuración"
    originales = {r: _hash(r) for r in grabaciones.rglob("*") if r.is_file()}
    p = Parametros(espectrogramas="todos")
    avances = []
    resumen = depurar(grabaciones, salida, p, procesos=procesos, progreso=avances.append)

    assert resumen.total == resumen.procesados == 5
    assert [a.hechos for a in avances] == [1, 2, 3, 4, 5]
    assert resumen.conteos == {"murcielago": 2, "revisar": 1, "ruido": 1, "error": 1}

    # CSV con BOM, columnas en español y una fila por archivo
    crudo = (salida / "resultados_depuracion.csv").read_bytes()
    assert crudo.startswith(b"\xef\xbb\xbf")
    filas = {f["ruta_relativa"]: f for f in _leer_csv(salida / "resultados_depuracion.csv")}
    assert set(filas) == {"Sitio A/TADBRA_20261105_190202.wav", "Sitio B/TADBRA_20261105_190202.wav",
                          "Sitio B/NOISE_20261105_190300.wav", "un_pulso.WAV", "roto.wav"}
    assert "autoid_echometer" not in filas["roto.wav"] and "posible_falso_positivo" not in filas["roto.wav"]
    assert filas["roto.wav"]["decision"] == "error"
    assert filas["un_pulso.WAV"]["decision_manual"] == ""
    assert filas["Sitio A/TADBRA_20261105_190202.wav"]["fecha_hora"] == "2026-11-05 19:02:02-0600"

    pulsos = leer_pulsos(salida)
    assert sum(1 for f in pulsos if f["ruta_relativa"].startswith("Sitio A") and f["valido"]) == 8

    # copias conservando subcarpetas (dos archivos con el mismo nombre no chocan)
    assert (salida / "murcielago" / "Sitio A" / "TADBRA_20261105_190202.wav").is_file()
    assert (salida / "ruido" / "Sitio B" / "TADBRA_20261105_190202.wav").is_file()
    assert (salida / "revisar" / "un_pulso.WAV").is_file()
    assert (salida / "error" / "roto.wav").is_file()
    assert _hash(salida / "murcielago" / "Sitio A" / "TADBRA_20261105_190202.wav") == \
        originales[grabaciones / "Sitio A" / "TADBRA_20261105_190202.wav"]

    # PNG de todos los legibles
    pngs = sorted(p.relative_to(salida / "espectrogramas").as_posix()
                  for p in (salida / "espectrogramas").rglob("*.png"))
    assert pngs == ["Sitio A/TADBRA_20261105_190202.png", "Sitio B/NOISE_20261105_190300.png",
                    "Sitio B/TADBRA_20261105_190202.png", "un_pulso.png"]
    assert (salida / "espectrogramas" / "un_pulso.png").read_bytes()[:4] == b"\x89PNG"

    # configuración usada
    cfg = json.loads((salida / "configuracion_usada.json").read_text(encoding="utf-8"))
    assert cfg["parametros"]["espectrogramas"] == "todos"
    assert Parametros.cargar_json(salida / "configuracion_usada.json") == p

    # originales intactos y nada nuevo en la entrada
    assert {r: _hash(r) for r in grabaciones.rglob("*") if r.is_file()} == originales


def test_salida_dentro_de_entrada_se_excluye(grabaciones):
    salida = grabaciones / "depuracion"
    depurar(grabaciones, salida, Parametros(), procesos=1)
    r2 = depurar(grabaciones, salida, Parametros(), procesos=1)
    assert r2.total == 5  # las copias de la primera corrida no se vuelven a analizar


def test_carpetas_invalidas(grabaciones, tmp_path):
    with pytest.raises(ErrorLote):
        depurar(grabaciones, grabaciones, Parametros(), procesos=1)
    with pytest.raises(ErrorLote):
        depurar(grabaciones, grabaciones.parent, Parametros(), procesos=1)
    with pytest.raises(ErrorLote, match="No encontré"):
        (tmp_path / "vacia").mkdir()
        depurar(tmp_path / "vacia", tmp_path / "s", Parametros(), procesos=1)
    with pytest.raises(ErrorLote):
        depurar(grabaciones, tmp_path / "s", Parametros(pulsos_revisar=5, pulsos_min=3))


def test_espectrogramas_segun_opcion(grabaciones, tmp_path):
    salida = tmp_path / "s"
    depurar(grabaciones, salida, Parametros(espectrogramas="todos"), procesos=1)
    depurar(grabaciones, salida, Parametros(espectrogramas="revisar"), procesos=1)
    pngs = [p.name for p in (salida / "espectrogramas").rglob("*.png")]
    assert pngs == ["un_pulso.png"]  # los de otras categorías se borraron
    depurar(grabaciones, salida, Parametros(espectrogramas="ninguno", copiar_archivos=False),
            procesos=1)
    assert not list((salida / "espectrogramas").rglob("*.png"))


def test_reejecutar_conserva_decision_manual(grabaciones, tmp_path):
    salida = tmp_path / "s"
    depurar(grabaciones, salida, Parametros(), procesos=1)
    filas = leer_resultados(salida)
    for f in filas:
        if f["ruta_relativa"] == "Sitio B/TADBRA_20261105_190202.wav":
            f["decision_manual"] = "murcielago"
    from tzinacan.core.lote import COLUMNAS_RESULTADOS
    escribir_csv(salida / "resultados_depuracion.csv", filas, COLUMNAS_RESULTADOS)

    resumen = depurar(grabaciones, salida, Parametros(), procesos=1)
    f = {x["ruta_relativa"]: x for x in leer_resultados(salida)}["Sitio B/TADBRA_20261105_190202.wav"]
    assert f["decision"] == "ruido" and f["decision_manual"] == "murcielago"
    assert resumen.conteos["murcielago"] == 3
    assert (salida / "murcielago" / "Sitio B" / "TADBRA_20261105_190202.wav").is_file()
    assert not (salida / "ruido" / "Sitio B").exists()  # copia vieja y carpeta vacía eliminadas


def test_colocar_copia_mueve_sin_original(tmp_path):
    salida = tmp_path / "s"
    vieja = salida / "ruido" / "x" / "a.wav"
    vieja.parent.mkdir(parents=True)
    vieja.write_bytes(b"123")
    destino = colocar_copia(None, salida, "x/a.wav", "murcielago")
    assert destino.read_bytes() == b"123" and not vieja.exists()


def test_cancelar(grabaciones, tmp_path):
    vistos = []
    resumen = depurar(grabaciones, tmp_path / "s", Parametros(), procesos=1,
                      progreso=vistos.append, cancelado=lambda: len(vistos) >= 2)
    assert resumen.cancelado and resumen.procesados == 2
    assert len(leer_resultados(tmp_path / "s")) == 2


def test_csv_bloqueado_se_guarda_con_otro_nombre(tmp_path, monkeypatch):
    destino = tmp_path / "resultados_depuracion.csv"
    real = os.replace

    def bloqueado(a, b):
        if Path(b) == destino:
            raise PermissionError("en uso")
        return real(a, b)

    monkeypatch.setattr(os, "replace", bloqueado)
    escrito = escribir_csv(destino, [{"a": 1}], ["a"])
    assert escrito != destino and escrito.exists()


def _cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(RAIZ), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "tzinacan.cli", *args],
                          capture_output=True, text=True, encoding="utf-8", cwd=cwd, env=env)


def test_cli(grabaciones, tmp_path):
    salida = tmp_path / "Salida con espacios y acentos ó"
    r = _cli("--entrada", str(grabaciones), "--salida", str(salida),
             "--contraste-min-db", "17", "--pulsos-min", "4", "--espectrogramas", "ninguno",
             "--procesos", "2", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "RESUMEN" in r.stdout and "[5/5]" in r.stdout
    cfg = json.loads((salida / "configuracion_usada.json").read_text(encoding="utf-8"))
    assert cfg["parametros"]["contraste_min_db"] == 17 and cfg["parametros"]["pulsos_min"] == 4
    assert not (salida / "espectrogramas").exists()


def test_cli_guardar_y_cargar_config(tmp_path, grabaciones):
    j = tmp_path / "mi configuración.json"
    r = _cli("--entrada", "x", "--salida", "y", "--guardar-config", str(j),
             "--umbral-db", "10", "--sin-filtro", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    p = Parametros.cargar_json(j)
    assert p.umbral_db == 10 and p.filtro_paso_alto is False
    r = _cli("--entrada", str(grabaciones), "--salida", str(tmp_path / "s"), "--config", str(j),
             "--silencioso", "--procesos", "1", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "[1/" not in r.stdout
    assert Parametros.cargar_json(tmp_path / "s" / "configuracion_usada.json").umbral_db == 10


def test_cli_error_de_carpeta(tmp_path):
    r = _cli("--entrada", str(tmp_path / "no existe"), "--salida", str(tmp_path / "s"), cwd=tmp_path)
    assert r.returncode == 1
    assert "No existe la carpeta" in r.stderr
