"""Pruebas del arranque de la aplicación (migración de ajustes del nombre anterior)."""

from PySide6.QtCore import QSettings

from tzinacan.app import migrar_ajustes


def _ajustes(ruta):
    return QSettings(str(ruta), QSettings.Format.IniFormat)


def test_migra_ajustes_del_nombre_anterior(tmp_path):
    anteriores = _ajustes(tmp_path / "anterior.ini")
    anteriores.setValue("rutas/entrada", "D:/Grabaciones")
    anteriores.setValue("visor/descartados", False)
    nuevos = _ajustes(tmp_path / "nuevo.ini")
    assert migrar_ajustes(nuevos, anteriores)
    assert nuevos.value("rutas/entrada") == "D:/Grabaciones"
    assert anteriores.value("rutas/entrada") == "D:/Grabaciones"  # no se borran


def test_no_sobrescribe_ajustes_nuevos(tmp_path):
    anteriores = _ajustes(tmp_path / "anterior.ini")
    anteriores.setValue("rutas/entrada", "D:/Viejo")
    nuevos = _ajustes(tmp_path / "nuevo.ini")
    nuevos.setValue("rutas/entrada", "D:/Nuevo")
    assert not migrar_ajustes(nuevos, anteriores)
    assert nuevos.value("rutas/entrada") == "D:/Nuevo"
