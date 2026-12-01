"""Espectrogramas PNG para revisión visual (matplotlib, sin interfaz).

Se usa ``Figure`` + ``FigureCanvasAgg`` directamente (sin ``pyplot``) para no
tocar el estado global de matplotlib: es seguro en procesos paralelos y
dentro de la aplicación Qt.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from .deteccion import Evento, Espectrograma


def limites_contraste(db: np.ndarray, bajo: float = 50, alto: float = 99.9) -> tuple[float, float]:
    """Percentiles para el contraste: el 50 % más débil queda en blanco (como en R)."""
    lo, hi = np.percentile(db, [bajo, alto])
    if hi <= lo:
        hi = lo + 1
    return float(lo), float(hi)


def quitar_fondo(db: np.ndarray) -> np.ndarray:
    """Resta a cada frecuencia su mediana en el tiempo (solo para visualizar).

    Así las bandas de ruido constante (insectos, ruido electrónico) quedan en
    blanco y los pulsos resaltan aunque estén en la misma frecuencia.
    """
    return db - np.median(db, axis=0, keepdims=True)


def guardar_espectrograma(esp: Espectrograma, eventos: list[Evento], ruta_png: str | Path,
                          titulo: str) -> Path:
    """Dibuja el espectrograma con los pulsos válidos (círculo rojo) y los eventos
    descartados (X azul) y lo guarda como PNG de 1500 × 620 px."""
    ruta_png = Path(ruta_png)
    ruta_png.parent.mkdir(parents=True, exist_ok=True)

    fig = Figure(figsize=(15, 6.2), dpi=100)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    db = quitar_fondo(esp.db)
    lo = 3.0  # dB sobre el fondo de cada frecuencia
    hi = max(lo + 10, float(np.percentile(db, 99.9)))
    dt = esp.t_s[1] - esp.t_s[0] if len(esp.t_s) > 1 else 0.001
    df = esp.f_khz[1] - esp.f_khz[0] if len(esp.f_khz) > 1 else 1.0
    ax.imshow(db.T, origin="lower", aspect="auto", cmap="gray_r", vmin=lo, vmax=hi,
              interpolation="nearest",
              extent=(esp.t_s[0] - dt / 2, esp.t_s[-1] + dt / 2,
                      esp.f_khz[0] - df / 2, esp.f_khz[-1] + df / 2))

    validos = [e for e in eventos if e.valido]
    descartados = [e for e in eventos if not e.valido]
    if validos:
        ax.scatter([e.t_pico_s for e in validos], [e.f_pico_khz for e in validos],
                   s=90, facecolors="none", edgecolors="red", linewidths=1.8, zorder=3)
    if descartados:
        ax.scatter([e.t_pico_s for e in descartados], [e.f_pico_khz for e in descartados],
                   s=70, marker="x", color="dodgerblue", linewidths=1.8, zorder=3)

    ax.set_xlabel("Tiempo (s)")
    ax.set_ylabel("Frecuencia (kHz)")
    ax.text(0.005, 0.99, "contraste: dB sobre el fondo de cada frecuencia", transform=ax.transAxes,
            va="top", fontsize=8, color="0.35")
    ax.set_title("\n".join(textwrap.wrap(titulo, 170)), fontsize=10)
    leyenda = [
        Line2D([], [], marker="o", ls="", markerfacecolor="none", markeredgecolor="red",
               markeredgewidth=1.8, markersize=9, label=f"pulso válido ({len(validos)})"),
        Line2D([], [], marker="x", ls="", color="dodgerblue", markeredgewidth=1.8,
               markersize=8, label=f"evento descartado ({len(descartados)})"),
    ]
    ax.legend(handles=leyenda, loc="upper right", framealpha=0.9, fontsize=9)
    fig.tight_layout()
    fig.savefig(ruta_png, format="png")
    return ruta_png
