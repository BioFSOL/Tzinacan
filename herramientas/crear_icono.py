"""Genera el icono de la aplicación (tzinacan/recursos/icono.ico y .png).

Uso:  .venv\\Scripts\\python.exe herramientas\\crear_icono.py
Dibuja la silueta de un murciélago sobre la luna llena, en un fondo azul
nocturno con estrellas. Requiere Pillow (se instala junto con matplotlib).
"""

from pathlib import Path

from PIL import Image, ImageDraw

LADO = 1024
DESTINO = Path(__file__).resolve().parents[1] / "tzinacan" / "recursos"

# mitad derecha de la silueta (x, y en fracciones del lado): de la punta de la
# oreja, por el borde superior del ala, el borde festoneado inferior, hasta la cola
MITAD = [
    (0.545, 0.39), (0.56, 0.47), (0.62, 0.45), (0.74, 0.40), (0.86, 0.38), (0.94, 0.44),
    (0.89, 0.55), (0.83, 0.52), (0.78, 0.61), (0.72, 0.56), (0.66, 0.66), (0.60, 0.60),
    (0.56, 0.70), (0.50, 0.74),
]


NOCHE = (15, 27, 61, 255)
LUNA = (246, 212, 122, 255)
ESTRELLA = (201, 212, 242, 255)
# estrellas: (x, y, radio en píxeles)
ESTRELLAS = [(0.20, 0.20, 7), (0.80, 0.16, 6), (0.86, 0.78, 6), (0.15, 0.74, 5), (0.30, 0.86, 4)]


def silueta(cx: float = 0.5, cy: float = 0.56, escala: float = 1.0) -> list[tuple[float, float]]:
    """Contorno cerrado: muesca entre orejas → mitad derecha → cola → mitad izquierda,
    centrado en (cx, cy) (fracciones del lado)."""
    izquierda = [(1 - x, y) for x, y in reversed(MITAD[:-1])]
    puntos = [(0.50, 0.445)] + MITAD + izquierda
    return [(((x - 0.5) * escala + cx) * LADO, ((y - 0.56) * escala + cy) * LADO)
            for x, y in puntos]


def dibujar() -> Image.Image:
    img = Image.new("RGBA", (LADO, LADO), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((32, 32, LADO - 32, LADO - 32), radius=190, fill=NOCHE)
    for x, y, r in ESTRELLAS:
        d.ellipse((x * LADO - r, y * LADO - r, x * LADO + r, y * LADO + r), fill=ESTRELLA)
    # luna llena
    cx, cy, r = 0.5 * LADO, 0.48 * LADO, 0.33 * LADO
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=LUNA)
    # murciélago (silueta y cuerpo) sobre la luna
    bx, by, escala = 0.5, 0.50, 0.66
    d.polygon(silueta(bx, by, escala), fill=NOCHE)
    x0, y0 = ((0.445 - 0.5) * escala + bx) * LADO, ((0.44 - 0.56) * escala + by) * LADO
    x1, y1 = ((0.555 - 0.5) * escala + bx) * LADO, ((0.70 - 0.56) * escala + by) * LADO
    d.ellipse((x0, y0, x1, y1), fill=NOCHE)
    return img


if __name__ == "__main__":
    DESTINO.mkdir(parents=True, exist_ok=True)
    img = dibujar()
    img.resize((256, 256), Image.Resampling.LANCZOS).save(DESTINO / "icono.png")
    img.save(DESTINO / "icono.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                                          (128, 128), (256, 256)])
    print(f"Icono guardado en {DESTINO}")
