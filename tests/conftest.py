import os
import sys
from pathlib import Path

import pytest

# Permite importar el paquete y el módulo de señales sintéticas sin instalar
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# La interfaz se prueba sin mostrar ventanas
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from sinteticos import escribir_wav, pulso_fm, ruido_blanco, texto_guano, tren_pulsos  # noqa: E402


@pytest.fixture
def grabaciones(tmp_path) -> Path:
    """Carpeta de entrada con acentos y espacios, subcarpetas y nombres repetidos.

    Resultado esperado: 2 murciélago, 1 revisar, 1 ruido, 1 error.
    """
    e = tmp_path / "Práctica de campo" / "Grabaciones ñandú"
    fm = pulso_fm(60e3, 28e3, 4)
    escribir_wav(e / "Sitio A" / "TADBRA_20261105_190202.wav", tren_pulsos(8, 0.1, fm, 1.0),
                 guano=texto_guano(**{"Species Auto ID": "TADBRA"}), relleno_guano=False)
    escribir_wav(e / "Sitio B" / "TADBRA_20261105_190202.wav", ruido_blanco(0.8),
                 guano=texto_guano(**{"Species Auto ID": "TADBRA"}))
    escribir_wav(e / "Sitio B" / "NOISE_20261105_190300.wav", tren_pulsos(5, 0.1, fm, 0.7),
                 guano=texto_guano(**{"Species Auto ID": ""}))
    x = ruido_blanco(0.8)
    x[int(0.3 * 384000):][:len(fm)] += fm
    escribir_wav(e / "un_pulso.WAV", x, guano=texto_guano())
    (e / "roto.wav").write_bytes(b"no soy un wav")
    (e / "notas.txt").write_text("no es audio", encoding="utf-8")
    return e


@pytest.fixture(scope="session")
def qapp():
    """QApplication única para las pruebas de la interfaz."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setOrganizationName("Pruebas Tzinacan")
    app.setApplicationName("Pruebas Tzinacan")
    yield app
    # cerrar y destruir las ventanas antes de que Python destruya la aplicación
    from PySide6.QtCore import QCoreApplication, QEvent
    for w in app.topLevelWidgets():
        w.close()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
