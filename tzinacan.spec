# -*- mode: python ; coding: utf-8 -*-
# Especificación de PyInstaller: ejecutable de Windows en modo carpeta (--onedir),
# sin consola. Generar con:  python -m PyInstaller --noconfirm --clean tzinacan.spec

# Sin acentos ni espacios: el descompresor de Windows y algunas memorias USB
# estropean los acentos en los nombres de archivo.
NOMBRE = "Tzinacan"

# Módulos que la aplicación no usa: se excluyen para reducir el tamaño.
# (No excluir «unittest»: scipy importa numpy.testing, que lo necesita.)
EXCLUIR = [
    "tkinter", "pydoc_data", "pytest", "_pytest", "IPython",
    "matplotlib.backends.backend_qtagg", "matplotlib.backends.backend_qt",
    "matplotlib.backends.backend_tkagg", "matplotlib.backends.backend_webagg",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras", "PySide6.QtQuick",
    "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.QtLocation", "PySide6.QtPositioning", "PySide6.QtBluetooth",
    "PySide6.QtNfc", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtUiTools", "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtStateMachine", "PySide6.QtHttpServer", "PySide6.QtNetworkAuth",
    "pyqtgraph.opengl", "pyqtgraph.examples", "pyqtgraph.jupyter", "OpenGL",
]

a = Analysis(
    ["lanzador.py"],
    pathex=["."],
    datas=[("tzinacan/recursos", "tzinacan/recursos")],
    hiddenimports=["PySide6.QtMultimedia"],
    excludes=EXCLUIR,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NOMBRE,
    icon="tzinacan/recursos/icono.ico",
    console=False,
    upx=False,          # UPX aumenta las alertas de antivirus
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NOMBRE, upx=False)
