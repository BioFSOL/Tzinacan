"""Visor, reproducción y revisión manual desde la interfaz."""

from __future__ import annotations

import wave

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest

from tzinacan.core.config import Parametros
from tzinacan.core.lote import depurar, leer_resultados
from tzinacan.ui.modelo_resultados import ROL_FILA
from test_ui import esperar

A_TADBRA = "Sitio A/TADBRA_20261105_190202.wav"
B_TADBRA = "Sitio B/TADBRA_20261105_190202.wav"


@pytest.fixture
def ventana(qapp, grabaciones, tmp_path):
    from tzinacan.app import cerrar_ventana
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    salida = tmp_path / "s"
    depurar(grabaciones, salida, Parametros(), procesos=1)
    v = VentanaPrincipal(QSettings(str(tmp_path / "a.ini"), QSettings.Format.IniFormat))
    v.resize(1400, 900)
    v.show()
    v.abrir_resultados(salida)
    v.tabla.sortByColumn(2, Qt.SortOrder.AscendingOrder)  # por carpeta: orden predecible
    yield v
    v.visor.detener()
    v.visor._pool.waitForDone()
    cerrar_ventana(v)


def _seleccionar(v, rel):
    assert v.seleccionar(rel)
    return v.tabla.selectionModel().currentIndex().data(ROL_FILA)


def _actual(v):
    return v.tabla.selectionModel().currentIndex().data(ROL_FILA)["ruta_relativa"]


def test_visor_muestra_archivo_y_eventos(ventana):
    fila = _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    assert A_TADBRA in visor.titulo.text()
    assert visor.tabla.rowCount() == fila["n_eventos"] >= 8
    esperar(lambda: visor.imagen.image is not None, 30)
    esp = visor.ultimo_espectrograma
    assert esp.f_khz[-1] == pytest.approx(192)          # eje en kHz hasta Nyquist
    assert esp.t_s[-1] <= 1.0 + 1e-6                    # eje en segundos
    assert len(visor.puntos_validos.data) == fila["n_pulsos_validos"]

    # zoom: se recalcula solo el tramo visible
    visor.vista.setXRange(0.1, 0.2, padding=0)
    esperar(lambda: visor.ultimo_espectrograma.t_s[0] >= 0.09, 30)
    assert visor.ultimo_espectrograma.t_s[-1] <= 0.21

    # elegir un evento hace zoom a su alrededor
    visor.tabla.selectRow(0)
    (x0, x1), _ = visor.vista.viewRange()
    e = visor._eventos[0]
    assert x0 <= e.t_inicio_s and x1 >= e.t_fin_s and (x1 - x0) < 0.2

    # contraste: el usuario fija niveles y se conservan al hacer zoom
    visor.histograma.item.setLevels(5, 25)
    visor.vista.setXRange(0.0, 0.5, padding=0)
    esperar(lambda: visor.ultimo_espectrograma.t_s[-1] > 0.45, 30)
    assert tuple(round(v) for v in visor.imagen.getLevels()) == (5, 25)
    visor.contraste_automatico()
    assert tuple(round(v) for v in visor.imagen.getLevels()) != (5, 25)

    # al cambiar de archivo la vista y los ejes muestran el archivo completo
    visor.vista.setXRange(0.30, 0.31, padding=0)
    _seleccionar(ventana, B_TADBRA)
    (x0, x1), _ = visor.vista.viewRange()
    assert (x0, x1) == pytest.approx((0.0, 0.8), abs=0.01)
    assert tuple(visor.grafico.getAxis("bottom").range) == pytest.approx((0.0, 0.8), abs=0.01)


def test_barras_y_zoom_por_eje(ventana):
    _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    esperar(lambda: visor.imagen.image is not None, 30)
    (x0, x1), (y0, y1) = visor.vista.viewRange()
    # acercar solo en el tiempo: la frecuencia no cambia
    visor.zoom_eje(0, 0.5)
    (a0, a1), (b0, b1) = visor.vista.viewRange()
    assert (a1 - a0) == pytest.approx((x1 - x0) / 2, rel=0.01)
    assert (b0, b1) == pytest.approx((y0, y1))
    # la barra horizontal refleja el tramo visible y lo mueve
    barra = visor.barra_tiempo
    assert barra.isEnabled() and barra.pageStep() == pytest.approx(5000, abs=20)
    barra.setValue(barra.maximum())
    (a0, a1), _ = visor.vista.viewRange()
    assert a1 == pytest.approx(visor._duracion, abs=0.01)
    # acercar solo en frecuencia y mover con la barra vertical
    visor.zoom_eje(1, 0.25)
    (_, _), (b0, b1) = visor.vista.viewRange()
    assert (b1 - b0) == pytest.approx((y1 - y0) / 4, rel=0.01)
    visor.barra_frecuencia.setValue(0)
    assert visor.vista.viewRange()[1][0] == pytest.approx(0, abs=0.1)
    # se recalcula solo la banda visible (con margen)
    esperar(lambda: visor.ultimo_espectrograma.f_khz[-1] < 100, 30)
    visor.ver_todo()


def test_resolucion_y_colores(ventana):
    _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    esperar(lambda: visor.imagen.image is not None, 30)
    visor.vista.setXRange(0.1, 0.3, padding=0)
    visor.combo_resolucion.setCurrentText("Frecuencia muy alta")
    visor.combo_suavizado.setCurrentText("Suavizado ×2")
    esperar(lambda: not visor._calculando and visor.ultimo_espectrograma.ventana_ms > 5, 30)
    esp = visor.ultimo_espectrograma
    # a 384 kHz la ventana corta es de 256 muestras: ×16 = 4096, y con relleno ×2, FFT de 8192
    assert esp.f_khz[1] - esp.f_khz[0] == pytest.approx(384 / 8192, rel=0.01)
    assert "Ventana" in visor.etiqueta_resolucion.text()
    visor.combo_mapa.setCurrentText("Rainbow")
    colores = visor.histograma.gradient.colorMap().getColors()
    assert tuple(colores[0][:3]) == (0, 0, 131) and tuple(colores[-1][:3]) == (128, 0, 0)
    # pocos selectores en todas las paletas; el gris tiene uno medio
    for nombre, n in (("Gris", 3), ("Rainbow", 6), ("Inferno", 8), ("Viridis", 8)):
        visor.combo_mapa.setCurrentText(nombre)
        assert len(visor.histograma.gradient.ticks) == n, nombre
    visor.combo_mapa.setCurrentText("Gris")
    assert (128, 128, 128) in [tuple(c[:3]) for c in
                               visor.histograma.gradient.colorMap().getColors()]
    visor.combo_resolucion.setCurrentText("Equilibrada")
    visor.combo_suavizado.setCurrentText("Sin suavizar")


def test_columnas_se_ajustan_al_contenido(ventana):
    from tzinacan.ui.modelo_resultados import CLAVES
    cab = ventana.tabla.horizontalHeader()
    # columnas numéricas angostas, texto largo con tope; siguen siendo ajustables
    assert ventana.tabla.columnWidth(CLAVES.index("n_pulsos_validos")) < 110
    assert all(ventana.tabla.columnWidth(j) <= 320 for j in range(cab.count() - 1))
    assert cab.sectionResizeMode(0) == cab.ResizeMode.Interactive
    _seleccionar(ventana, A_TADBRA)
    tv = ventana.visor.tabla
    assert tv.columnWidth(1) <= 140 and tv.horizontalHeader().sectionResizeMode(1) == \
        cab.ResizeMode.Interactive


@pytest.mark.parametrize("factor", [1, 2, 4, 5])
def test_factores_de_expansion_nuevos(ventana, factor):
    _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    visor.combo_factor.setCurrentIndex(visor.combo_factor.findData(factor))
    ruta, _, f = visor.preparar_audio()
    assert f == factor
    with wave.open(str(ruta)) as w:
        # más de 48 kHz se remuestrea (muchas tarjetas de sonido no lo reproducen)
        assert w.getframerate() == min(48_000, 384_000 // factor)
        # la duración del audio es la del tramo multiplicada por el factor
        assert w.getnframes() / w.getframerate() == pytest.approx(1.0 * factor, rel=0.01)


def test_descartados_ocultos_y_contraste(ventana):
    _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    esperar(lambda: visor.imagen.image is not None and not visor._calculando, 30)
    assert not visor.puntos_descartados.isVisible() and visor.puntos_validos.isVisible()
    visor.chk_descartados.setChecked(True)
    assert visor.puntos_descartados.isVisible()
    visor.chk_descartados.setChecked(False)
    # el botón de contraste solo se activa si el usuario cambió los niveles
    assert not visor.boton_contraste.isEnabled()
    visor.histograma.item.setLevels(5, 25)
    assert visor.boton_contraste.isEnabled()
    visor.contraste_automatico()
    assert not visor.boton_contraste.isEnabled()


def test_vista_rapida_y_cancelable(ventana):
    """Las peticiones viejas se descartan y la imagen no pasa de ~2 filas por píxel."""
    _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    esperar(lambda: visor.imagen.image is not None and not visor._calculando, 30)
    visor.combo_resolucion.setCurrentText("Frecuencia muy alta")
    visor.combo_suavizado.setCurrentText("Suavizado ×4")
    for x1 in (0.9, 0.8, 0.7, 0.6, 0.5):   # muchos cambios seguidos
        visor.vista.setXRange(0.0, x1, padding=0)
        visor._recalcular_vista()
    esperar(lambda: not visor._calculando, 60)
    assert visor.ultimo_espectrograma.t_s[-1] <= 0.55
    filas = visor.imagen.image.shape[1]
    assert filas <= max(200, 2 * visor.vista.height()) + 1
    visor.combo_resolucion.setCurrentText("Equilibrada")
    visor.combo_suavizado.setCurrentText("Sin suavizar")


def test_audio_con_expansion_y_seleccion(ventana):
    _seleccionar(ventana, A_TADBRA)
    visor = ventana.visor
    visor.combo_factor.setCurrentIndex(visor.combo_factor.findData(16))
    visor.chk_seleccion.setChecked(True)
    visor.region.setRegion((0.2, 0.45))
    visor.chk_filtro.setChecked(True)
    ruta, t0, factor = visor.preparar_audio()
    assert factor == 16 and t0 == pytest.approx(0.2)
    with wave.open(str(ruta)) as w:
        assert w.getframerate() == 384_000 // 16
        assert w.getnframes() == pytest.approx(0.25 * 384_000, abs=2)
    # todo el archivo
    visor.chk_seleccion.setChecked(False)
    ruta, t0, _ = visor.preparar_audio()
    with wave.open(str(ruta)) as w:
        assert w.getnframes() == pytest.approx(1.0 * 384_000, abs=2)
    # el reproductor se crea y se detiene sin errores
    visor.reproducir()
    assert visor._reproductor is not None
    visor.detener()


def test_decidir_con_teclas_y_avanzar(ventana):
    salida = ventana.revision.salida
    ventana.tabla.sortByColumn(2, Qt.SortOrder.DescendingOrder)  # «Sitio B» arriba: hay siguiente
    _seleccionar(ventana, B_TADBRA)
    siguiente_esperado = ventana.filtro.index(
        ventana.tabla.selectionModel().currentIndex().row() + 1, 0).data(ROL_FILA)["ruta_relativa"]
    ventana.activateWindow()
    assert QTest.qWaitForWindowActive(ventana, 3000)
    ventana.tabla.setFocus()
    QTest.keyClick(ventana.tabla, Qt.Key.Key_1)

    fila = ventana.revision.fila(B_TADBRA)
    assert fila["decision_manual"] == "murcielago"
    assert _actual(ventana) == siguiente_esperado            # avanzó solo
    assert (salida / "murcielago" / B_TADBRA).is_file()        # la copia se movió
    assert not (salida / "ruido" / B_TADBRA).exists()
    guardada = {f["ruta_relativa"]: f for f in leer_resultados(salida)}[B_TADBRA]
    assert guardada["decision_manual"] == "murcielago"
    assert "1 de 5" in ventana.etiqueta_revisados.text()

    # en el buscador, la tecla 1 escribe en lugar de decidir
    ventana.campo_buscar.setFocus()
    QTest.keyClick(ventana.campo_buscar, Qt.Key.Key_1)
    assert ventana.campo_buscar.text() == "1"
    assert ventana.revision.conteos()["revisados"] == 1
    ventana.campo_buscar.clear()


def test_decidir_sin_avanzar_y_quitar(ventana):
    ventana.visor.chk_avanzar.setChecked(False)
    _seleccionar(ventana, A_TADBRA)
    ventana.aplicar_decision("ruido")
    assert _actual(ventana) == A_TADBRA
    assert "revisión manual" in ventana.visor.titulo.text()
    ventana.aplicar_decision("")
    assert ventana.revision.fila(A_TADBRA)["decision_manual"] == ""
    assert (ventana.revision.salida / "murcielago" / A_TADBRA).is_file()


def test_avanzar_con_filtro_activo(ventana):
    """Con el filtro «ruido», al corregir la fila desaparece y se pasa a la siguiente."""
    ventana.combo_decision.setCurrentText("Revisar y ruido")
    assert ventana.filtro.rowCount() == 2
    ventana.tabla.selectRow(0)
    primero = _actual(ventana)
    ventana.aplicar_decision("murcielago")
    assert ventana.filtro.rowCount() == 1
    assert _actual(ventana) != primero


def test_columnas_nuevas_y_filtro_de_insectos(ventana):
    from tzinacan.ui.modelo_resultados import CLAVES
    fila = _seleccionar(ventana, A_TADBRA)
    col = CLAVES.index("tipo_pulso")
    assert ventana.tabla.selectionModel().currentIndex().siblingAtColumn(col).data() == "FM"
    assert fila["n_llamadas"] == 8
    # la tabla de eventos del visor muestra Fc y tipo
    encabezados = [ventana.visor.tabla.encabezado(j)
                   for j in range(ventana.visor.tabla.columnCount())]
    assert "Fc" in encabezados and "Tipo" in encabezados
    j = encabezados.index("Tipo")
    tipos = {ventana.visor.tabla.texto(i, j) for i in range(ventana.visor.tabla.rowCount())}
    assert "FM" in tipos
    ventana.combo_otros.setCurrentIndex(ventana.combo_otros.findData("insecto"))
    assert ventana.filtro.rowCount() == 0


def test_dialogo_evaluar_y_calibrar(ventana):
    assert ventana.accion_calibrar.isEnabled()
    ventana.visor.chk_avanzar.setChecked(False)
    for rel, d in (("un_pulso.WAV", "murcielago"), (B_TADBRA, "ruido"), (A_TADBRA, "murcielago")):
        _seleccionar(ventana, rel)
        ventana.aplicar_decision(d)
    ventana.evaluar_y_calibrar()
    dlg = ventana.dialogo_calibracion
    assert dlg.isVisible()
    assert "Revisados a mano: <b>3</b>" in dlg.resumen.text()
    assert dlg.matriz.item(0, 1).text() == "1"   # tú: murciélago, auto: revisar
    dlg.buscar()
    esperar(lambda: dlg.calibracion is not None, 60)
    assert dlg.tabla.rowCount() >= 2
    mejor = dlg.calibracion.mejor
    assert mejor.parametros.pulsos_min == 1
    recibido = []
    dlg.parametros_elegidos.connect(recibido.append)
    dlg.tabla.selectRow(0)
    assert dlg.boton_usar.isEnabled()
    dlg.usar()
    assert recibido and recibido[0]["pulsos_min"] == 1
    assert ventana.panel.parametros().pulsos_min == 1
    ventana.ultimo_mensaje.close()
    dlg.close()


def test_reabrir_conserva_y_exporta(ventana, tmp_path, qapp):
    from tzinacan.app import cerrar_ventana
    from tzinacan.ui.ventana_principal import VentanaPrincipal
    _seleccionar(ventana, B_TADBRA)
    ventana.aplicar_decision("revisar")
    salida = ventana.revision.salida

    otra = VentanaPrincipal(QSettings(str(tmp_path / "b.ini"), QSettings.Format.IniFormat))
    otra.abrir_resultados(salida)
    assert otra.revision.fila(B_TADBRA)["decision_manual"] == "revisar"
    destino = otra.revision.exportar(tmp_path / "exportado.csv")
    assert "decision_final" in destino.read_text(encoding="utf-8-sig")
    cerrar_ventana(otra)
