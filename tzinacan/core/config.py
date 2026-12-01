"""Parámetros de Tzinacan y su lectura/escritura en JSON."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

# Valores válidos de las opciones de texto
OPCIONES_ESPECTROGRAMAS = ("ninguno", "revisar", "revisar_y_ruido", "todos")
# Parámetros del detector de versiones anteriores (energía de toda la banda),
# que ya no existen: se ignoran al leer configuraciones viejas
PARAMETROS_RETIRADOS = ("detector", "snr_min_db", "planitud_max", "hueco_union_tramas",
                        "modo_fondo")


def _param(valor: Any, etiqueta: str, ayuda: str, minimo: float | None = None,
           maximo: float | None = None, paso: float | None = None,
           avanzado: bool = False, especial: str | None = None) -> Any:
    """Declara un campo con metadatos que usa la interfaz (etiqueta, tooltip,
    límites). ``especial`` es el texto que se muestra cuando vale el mínimo."""
    return field(default=valor, metadata={
        "etiqueta": etiqueta, "ayuda": ayuda, "min": minimo, "max": maximo,
        "paso": paso, "avanzado": avanzado, "especial": especial,
    })


@dataclass
class Parametros:
    """Parámetros de detección y de salida. Todos son editables desde la interfaz."""

    # --- Grabaciones ---
    expansion_temporal: float = _param(
        0.0, "Expansión temporal (×)",
        "Para detectores que graban en expansión temporal (p. ej. Pettersson D240x): "
        "el WAV dice 44.1 kHz pero el sonido real es 10 veces más agudo; pon 10. "
        "«Automático» usa el campo TE de los metadatos GUANO y, si no lo hay, toma "
        "la grabación como de tiempo real (lo normal en los detectores de espectro "
        "completo: Echo Meter, Song Meter, AudioMoth, Anabat, Batlogger, Pettersson "
        "M500…). Los tiempos se muestran en tiempo real.",
        0, 100, 1, especial="Automático")

    # --- Banda de búsqueda ---
    f_min_khz: float = _param(
        9.0, "Frecuencia mínima (kHz)",
        "Límite inferior de la banda donde se buscan pulsos. 9 kHz incluye a "
        "molósidos de llamada grave como Eumops perotis; subirlo a 15 kHz reduce "
        "ruido de insectos y voces.", 1, 200, 0.5)
    f_max_khz: float = _param(
        125.0, "Frecuencia máxima (kHz)",
        "Límite superior de la banda. Se recorta automáticamente a 0.98 × Nyquist "
        "(125 kHz para grabaciones a 256 kHz).", 2, 250, 0.5)

    # --- Detección de eventos ---
    umbral_db: float = _param(
        12.0, "Umbral de actividad (dB)",
        "Decibeles sobre el ruido de fondo para que algo cuente como evento (y "
        "aparezca en la tabla de eventos, aunque no sea pulso válido). Más bajo = "
        "detecta eventos más débiles pero también más ruido.",
        1, 60, 0.5)
    contraste_min_db: float = _param(
        16.0, "Contraste mínimo del pulso (dB)",
        "Cuánto debe sobresalir el pulso, a la vez, de su ruido de fondo y de las "
        "frecuencias vecinas en ese instante. El ruido de banda ancha (golpes, voces, "
        "lluvia) no sobresale de sus vecinas. Es el parámetro principal para calibrar.",
        1, 80, 0.5)
    # --- Criterios de pulso válido ---
    dur_min_ms: float = _param(
        4.0, "Duración mínima (ms)",
        "Eventos más cortos se descartan (clics, gotas de lluvia).", 0.1, 100, 0.1)
    dur_max_ms: float = _param(
        50.0, "Duración máxima (ms)",
        "Eventos más largos se descartan (tonos electrónicos, cantos continuos).",
        1, 1000, 1)
    descenso_min_khz_ms: float = _param(
        0.02, "Descenso mínimo (kHz/ms)",
        "Los pulsos de ecolocalización bajan de frecuencia (aunque sea poco: los de "
        "molósidos ~0.1–0.3 kHz/ms; los FM, varios kHz/ms). Los fragmentos de canto "
        "de insecto, de voz o de zumbidos son planos o suben. 0 desactiva el criterio "
        "(por ejemplo, para murciélagos de frecuencia constante como Pteronotus).",
        -5, 50, 0.01)
    actividad_vecina_max: float = _param(
        0.05, "Actividad vecina máxima",
        "Fracción del espectrograma (±10 ms alrededor del evento, toda la banda) que "
        "está activa sin ser parte del evento. Un pulso suele estar aislado; un "
        "fragmento de ruido, rodeado de más ruido. Subirlo recupera pulsos que se "
        "encimaron con ruido u otros murciélagos, a cambio de aceptar más ruido. "
        "1 desactiva el criterio.", 0, 1, 0.01)
    # --- Decisión por archivo ---
    pulsos_min: int = _param(
        3, "Pulsos para \"murciélago\"",
        "Número mínimo de pulsos válidos para clasificar el archivo como murciélago.",
        1, 1000, 1)
    pulsos_revisar: int = _param(
        1, "Pulsos para \"revisar\"",
        "Con al menos este número de pulsos (pero menos que los de \"murciélago\") "
        "el archivo se manda a revisar.", 1, 1000, 1)
    max_fraccion_activa: float = _param(
        0.5, "Fracción activa máxima",
        "Si más de esta fracción del archivo está activa, se considera ruido "
        "continuo o saturación y se manda a revisar.", 0.01, 1, 0.01)
    planitud_fondo_min: float = _param(
        0.1, "Planitud mínima del fondo",
        "Si la planitud mediana del archivo es menor (fondo casi tonal: zumbido "
        "electrónico, chicharras) y hay pocos pulsos, se manda a revisar.",
        0, 1, 0.01)
    detectar_insectos: bool = _param(
        True, "Sospechar de insectos",
        "Si un archivo saldría «murciélago» pero sus pulsos son fragmentos de sonidos "
        "continuos largos, o son de banda estrecha (sin barrido FM) y forman un tren "
        "rápido y muy regular, como la estridulación de chicharritas y saltamontes, "
        "se manda a revisar. Nunca se manda a ruido por este motivo.")

    # --- Avanzados ---
    ventana_ms: float = _param(
        2.0, "Ventana de la FFT (ms)",
        "Duración de cada trama del espectrograma de detección. 2 ms separa bien las "
        "frecuencias de los pulsos largos de banda angosta; con barridos FM muy "
        "cortos (< 3 ms) puede convenir 1 ms.", 0.5, 8, 0.5, avanzado=True)
    contraste_khz: float = _param(
        10.0, "Vecindad en frecuencia (kHz)",
        "Ancho de la ventana de frecuencias con que se compara cada punto para medir "
        "el contraste (mediana de las vecinas).", 2, 60, 1, avanzado=True)
    umbral_extension_db: float = _param(
        7.0, "Umbral para extender el pulso (dB)",
        "Una vez encontrado, el pulso se extiende a los puntos vecinos que sobresalen "
        "al menos esto; así sale completo y no en pedazos.", 1, 40, 0.5, avanzado=True)
    filtro_paso_alto: bool = _param(
        True, "Filtro pasa-altas en f_min",
        "Atenúa 60 dB lo que está por debajo de 0.7 × f_min antes del análisis, "
        "para que el ruido grave intenso (viento, voces, manipulación) no se "
        "\"filtre\" hacia la banda por la ventana corta de la FFT.", avanzado=True)
    banda_estrecha_khz: float = _param(
        3.0, "Banda estrecha (kHz)",
        "Un pulso con ancho de banda menor que este valor (frecuencia máxima − mínima "
        "de sus tramas fuertes) se considera de banda estrecha (tipo CF/QCF).",
        0.5, 30, 0.5, avanzado=True)
    hueco_llamada_ms: float = _param(
        3.0, "Hueco entre llamadas (ms)",
        "Eventos separados por menos de este tiempo se consideran fragmentos de una "
        "misma llamada (o sonido). Se usa para medir el intervalo entre llamadas y "
        "reconocer sonidos largos. Debe ser menor que los intervalos del zumbido de "
        "alimentación (≈ 4–6 ms).", 0.1, 50, 0.5, avanzado=True)
    fraccion_largos_min: float = _param(
        0.5, "Insecto: fracción en sonidos largos",
        "Si al menos esta fracción de los pulsos válidos son fragmentos de sonidos "
        "continuos más largos que la duración máxima (p. ej. el canto de un "
        "saltamontes de 300 ms), el archivo se manda a revisar.",
        0.05, 1, 0.05, avanzado=True)
    fraccion_estrecha_min: float = _param(
        0.8, "Insecto: fracción estrecha",
        "Fracción mínima de llamadas de banda estrecha para sospechar de un tren de "
        "insecto.",
        0.1, 1, 0.05, avanzado=True)
    intervalo_insecto_ms: float = _param(
        40.0, "Insecto: intervalo máx. (ms)",
        "Se sospecha de insecto solo si el intervalo mediano entre pulsos es menor "
        "(trenes rápidos). Los murciélagos de pulso estrecho suelen superar 50 ms.",
        1, 1000, 1, avanzado=True)
    dispersion_insecto_max: float = _param(
        0.2, "Insecto: dispersión máx.",
        "Rango intercuartílico del intervalo dividido entre su mediana. Por debajo de "
        "este valor el tren es muy regular (típico de insectos).",
        0.01, 2, 0.01, avanzado=True)

    # --- Salidas ---
    copiar_archivos: bool = _param(
        True, "Copiar archivos por categoría",
        "Copia las grabaciones a murcielago/, revisar/, ruido/ y error/ dentro de la "
        "carpeta de salida. Los originales nunca se modifican.")
    espectrogramas: str = _param(
        "revisar", "Espectrogramas PNG",
        "Para qué categorías generar imágenes: ninguno, revisar, revisar_y_ruido o todos.")

    def validar(self) -> list[str]:
        """Devuelve una lista de problemas (vacía si los parámetros son coherentes)."""
        errores: list[str] = []
        if self.f_min_khz >= self.f_max_khz:
            errores.append("La frecuencia mínima debe ser menor que la máxima.")
        if self.dur_min_ms >= self.dur_max_ms:
            errores.append("La duración mínima debe ser menor que la máxima.")
        if self.pulsos_revisar > self.pulsos_min:
            errores.append("\"Pulsos para revisar\" no puede ser mayor que \"pulsos para murciélago\".")
        if self.pulsos_min < 1 or self.pulsos_revisar < 1:
            errores.append("Los números de pulsos deben ser al menos 1.")
        if self.umbral_extension_db > self.contraste_min_db:
            errores.append("El umbral para extender el pulso no puede ser mayor que el "
                           "contraste mínimo.")
        if self.espectrogramas not in OPCIONES_ESPECTROGRAMAS:
            errores.append(f"Opción de espectrogramas no válida: {self.espectrogramas!r}.")
        return errores

    def a_dict(self) -> dict[str, Any]:
        """Convierte los parámetros a un diccionario serializable."""
        return asdict(self)

    @classmethod
    def desde_dict(cls, datos: dict[str, Any]) -> "Parametros":
        """Crea parámetros desde un diccionario; ignora claves desconocidas y
        convierte tipos (por ejemplo, 3.0 -> 3 en los enteros)."""
        base = cls()
        for f in fields(cls):
            if f.name not in datos:
                continue
            tipo = type(getattr(base, f.name))
            valor = datos[f.name]
            setattr(base, f.name, tipo(valor) if tipo is not bool else bool(valor))
        return base

    def guardar_json(self, ruta: str | Path) -> None:
        """Guarda los parámetros en un archivo JSON (UTF-8)."""
        Path(ruta).write_text(json.dumps(self.a_dict(), indent=2, ensure_ascii=False),
                              encoding="utf-8")

    @classmethod
    def cargar_json(cls, ruta: str | Path) -> "Parametros":
        """Lee parámetros desde JSON. Acepta también el formato de
        configuracion_usada.json, que los guarda bajo la clave "parametros"."""
        datos = json.loads(Path(ruta).read_text(encoding="utf-8-sig"))
        if isinstance(datos, dict) and isinstance(datos.get("parametros"), dict):
            datos = datos["parametros"]
        return cls.desde_dict(migrar(datos) if isinstance(datos, dict) else {})


def migrar(datos: dict[str, Any]) -> dict[str, Any]:
    """Adapta parámetros guardados por versiones anteriores. Si se usaron con
    el detector retirado (energía de toda la banda), su duración mínima (1 ms)
    no sirve para el detector actual y se descarta; los parámetros que ya no
    existen se ignoran."""
    datos = dict(datos)
    viejo = datos.get("detector") == "clasico" or (
        "contraste_min_db" not in datos and "snr_min_db" in datos)
    if viejo:
        datos.pop("dur_min_ms", None)
    for clave in PARAMETROS_RETIRADOS:
        datos.pop(clave, None)
    return datos
