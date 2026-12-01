"""Interfaz principal (sin mostrar ventanas: QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from tzinacan.core.config import Parametros
from tzinacan.ui.estilos import texto_categoria
from tzinacan.ui.modelo_resultados import (CLAVES, ROL_ORDEN, FiltroResultados,
                                                        ModeloResultados)
from tzinacan.ui.panel_parametros import PanelParametros


def esperar(condicion, limite_s: float = 120) -> None:
    """Procesa eventos de Qt hasta que se cumpla la condición."""
    t0 = time.monotonic()
    while not condicion():
        QApplication.processEvents()
        time.sleep(0.01)
        if time.monotonic() - t0 > limite_s:
            raise TimeoutError("la interfaz no terminó a tiempo")


@pytest.fixture
def ventana(qapp, tmp_path):
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    ajustes = QSettings(str(tmp_path / "ajustes.ini"), QSettings.Format.IniFormat)
    v = VentanaPrincipal(ajustes)
    yield v
    if v._ejecutando():
        v._trabajador.cancelar()
    if v._hilo is not None:
        v._hilo.wait()
    from tzinacan.app import cerrar_ventana
    cerrar_ventana(v)


def _filas():
    base = dict(ruta_relativa="", decision="", decision_manual="", motivo="",
                sospecha_insecto=False, n_pulsos_validos=None)
    return [
        {**base, "archivo": "a.wav", "ruta_relativa": "s1/a.wav", "decision": "murcielago",
         "n_pulsos_validos": 12},
        {**base, "archivo": "b.wav", "ruta_relativa": "s1/b.wav", "decision": "ruido",
         "n_pulsos_validos": 0, "decision_manual": "ruido"},
        {**base, "archivo": "c.wav", "ruta_relativa": "s2/c.wav", "decision": "revisar",
         "n_pulsos_validos": 2, "decision_manual": "murcielago"},
        {**base, "archivo": "d.wav", "ruta_relativa": "d.wav", "decision": "murcielago",
         "n_pulsos_validos": 3, "sospecha_insecto": True},
        {**base, "archivo": "e.wav", "ruta_relativa": "e.wav", "decision": "error"},
    ]


def test_modelo_y_filtros(qapp):
    m = ModeloResultados()
    m.establecer_filas(_filas())
    f = FiltroResultados()
    f.setSourceModel(m)
    assert f.rowCount() == 5

    # la decisión vigente usa la manual; el indicador acompaña al color
    assert m.data(m.index(2, 0)) == texto_categoria("murcielago") == "✔ murciélago"
    assert m.data(m.index(2, 0), Qt.ItemDataRole.BackgroundRole) is not None
    assert m.data(m.index(2, CLAVES.index("carpeta"))) == "s2"

    f.filtrar_categorias({"murcielago"})
    assert f.rowCount() == 3
    f.filtrar_categorias(None)
    f.filtrar_otros("revisados")
    assert f.rowCount() == 2
    f.filtrar_otros("sin_revisar")
    assert f.rowCount() == 3
    f.filtrar_otros("insecto")
    assert f.rowCount() == 1
    f.filtrar_otros("todos")
    f.filtrar_texto("S1/")
    assert f.rowCount() == 2
    f.filtrar_texto("")

    # orden numérico (12 después de 3, vacío al principio)
    col = CLAVES.index("n_pulsos_validos")
    f.sort(col, Qt.SortOrder.AscendingOrder)
    valores = [f.index(i, col).data(ROL_ORDEN) for i in range(f.rowCount())]
    assert valores == sorted(valores) and valores[-1] == 12

    # actualizar una fila existente no la duplica
    nueva = dict(_filas()[1], decision_manual="murcielago")
    m.agregar_o_actualizar(nueva)
    assert m.rowCount() == 5 and m.fila(1)["decision_manual"] == "murcielago"


def test_panel_parametros(qapp):
    panel = PanelParametros()
    assert panel.parametros() == Parametros()
    p = Parametros(contraste_min_db=18.5, pulsos_min=5, expansion_temporal=10,
                   filtro_paso_alto=False, espectrogramas="todos", copiar_archivos=False)
    panel.establecer(p)
    assert panel.parametros() == p
    panel.restaurar()
    r = panel.parametros()
    assert r.contraste_min_db == 16 and r.expansion_temporal == 0
    assert r.espectrogramas == "todos" and r.copiar_archivos is False  # opciones de salida se conservan


def test_depurar_desde_la_ventana(ventana, grabaciones, tmp_path):
    salida = tmp_path / "Salida ó"
    ventana.sel_entrada.establecer(grabaciones)
    ventana.sel_salida.establecer(salida)
    ventana.combo_png.setCurrentIndex(ventana.combo_png.findData("todos"))
    ventana.spin_procesos.setValue(2)
    assert ventana.boton_depurar.isEnabled()

    ventana.depurar()
    assert not ventana.boton_depurar.isEnabled()  # bloqueado mientras corre
    esperar(lambda: ventana.ultimo_resumen is not None)

    r = ventana.ultimo_resumen
    assert r.conteos == {"murcielago": 2, "revisar": 1, "ruido": 1, "error": 1}
    assert ventana.modelo.rowCount() == 5
    assert "Resumen" in ventana.ultimo_mensaje.windowTitle()
    assert "«Revisión»" in ventana.ultimo_mensaje.text()
    assert ventana.boton_depurar.isEnabled() and not ventana.boton_cancelar.isEnabled()
    assert ventana.barra.value() == 5

    # filtros desde los controles
    ventana.combo_decision.setCurrentText(texto_categoria("murcielago"))
    assert ventana.filtro.rowCount() == 2
    ventana.combo_decision.setCurrentText("Todas")
    ventana.campo_buscar.setText("sitio b")
    assert ventana.filtro.rowCount() == 2
    ventana.campo_buscar.clear()

    # seleccionar una fila emite la señal y abre el archivo en el visor
    elegidas = []
    ventana.archivo_seleccionado.connect(elegidas.append)
    ventana.tabla.selectRow(0)
    assert elegidas and elegidas[-1]["ruta_relativa"]
    assert elegidas[-1]["ruta_relativa"] in ventana.visor.titulo.text()

    # la configuración elegida se guardó
    assert Parametros.cargar_json(salida / "configuracion_usada.json").espectrogramas == "todos"


def test_reabrir_resultados(ventana, grabaciones, tmp_path, qapp):
    from tzinacan.core.lote import depurar
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    salida = tmp_path / "s"
    depurar(grabaciones, salida, Parametros(contraste_min_db=17, espectrogramas="ninguno"), procesos=1)

    ventana.abrir_resultados(salida)
    assert ventana.modelo.rowCount() == 5
    assert ventana.panel.parametros().contraste_min_db == 17
    assert ventana.combo_png.currentData() == "ninguno"
    assert ventana.sel_entrada.ruta() == grabaciones.resolve()
    assert ventana.sel_salida.ruta() == salida


def test_cancelar_desde_la_ventana(ventana, grabaciones, tmp_path):
    ventana.sel_entrada.establecer(grabaciones)
    ventana.sel_salida.establecer(tmp_path / "s")
    ventana.spin_procesos.setValue(1)
    ventana._trabajador = None
    ventana.depurar()
    ventana._trabajador.progreso.connect(lambda *_: ventana.cancelar())
    esperar(lambda: ventana.ultimo_resumen is not None)
    assert ventana.ultimo_resumen.cancelado
    assert ventana.ultimo_resumen.procesados < 5


def test_hilo_termina_sin_ciclo_de_eventos(qapp, grabaciones, tmp_path):
    """Regresión: esperar el hilo apenas llega el resultado no debe colgarse."""
    from tzinacan.ui.trabajador import Trabajador, lanzar
    hecho = []
    t = Trabajador(grabaciones, tmp_path / "s", Parametros(espectrogramas="ninguno"), 1)
    t.terminado.connect(hecho.append)
    hilo = lanzar(t)
    esperar(lambda: bool(hecho))
    assert hilo.wait(10_000), "el hilo no terminó"
    assert t.thread() is qapp.thread()  # el trabajador volvió al hilo principal


def test_datos_invalidos_no_lanzan(ventana, tmp_path, monkeypatch):
    avisos = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning",
                        lambda *a, **k: avisos.append(a[2]))
    ventana.sel_entrada.establecer(tmp_path / "no existe")
    ventana.sel_salida.establecer(tmp_path / "s")
    ventana.depurar()
    assert avisos and "no existe" in avisos[0]
    assert not ventana._ejecutando()


def test_ajustes_se_recuerdan(qapp, tmp_path, grabaciones):
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    ajustes = QSettings(str(tmp_path / "a.ini"), QSettings.Format.IniFormat)
    v = VentanaPrincipal(ajustes)
    v.sel_entrada.establecer(grabaciones)
    v.panel.establecer(Parametros(umbral_db=10))
    v._guardar_ajustes()
    v2 = VentanaPrincipal(ajustes)
    assert v2.sel_entrada.ruta() == grabaciones
    assert v2.sel_salida.ruta() == grabaciones.parent / f"{grabaciones.name}_depuracion"
    assert v2.panel.parametros().umbral_db == 10
    from tzinacan.app import cerrar_ventana
    cerrar_ventana(v)
    cerrar_ventana(v2)


def test_ventana_cabe_en_pantallas_chicas(qapp, tmp_path):
    # ajustes guardados en un monitor grande que ya no está, o ventana mayor que la pantalla
    from PySide6.QtCore import QRect
    from tzinacan.app import cerrar_ventana
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    v = VentanaPrincipal(QSettings(str(tmp_path / "g.ini"), QSettings.Format.IniFormat))
    v.setGeometry(QRect(5000, 3000, 4000, 3000))
    v._ajustar_a_pantalla()
    disponible = v.screen().availableGeometry()
    assert v.width() <= max(disponible.width(), v.minimumSizeHint().width())
    assert v.height() <= max(disponible.height(), v.minimumSizeHint().height())
    assert disponible.contains(v.frameGeometry().topLeft())
    cerrar_ventana(v)
