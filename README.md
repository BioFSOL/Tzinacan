# Tzinacan

*Tzinacan* significa «murciélago» en náhuatl.

Aplicación de escritorio para **depurar grabaciones ultrasónicas de murciélagos** antes
de la revisión manual en un software de análisis acústico. Funciona con grabaciones **WAV o FLAC de cualquier
detector**: Echo Meter y Song Meter (Wildlife Acoustics), AudioMoth, Anabat (Titley),
Pettersson, Batlogger (Elekon), Batcorder y otros, en tiempo real o en **expansión
temporal**. Revisa cada archivo, busca pulsos reales de ecolocalización y lo clasifica
como:

| Categoría | Significado |
|---|---|
| ✔ **murciélago** | tiene suficientes pulsos de ecolocalización válidos |
| ? **revisar** | pocos pulsos, ruido continuo o fondo tonal: hay que revisarlo |
| ✖ **ruido** | no tiene pulsos válidos (el detector se disparó con ruido) |
| ⚠ **error** | el archivo no se pudo leer (el mensaje explica por qué) |

No usa las identificaciones automáticas de especie de los detectores ni de otros programas:
solo el audio.

> **Los archivos originales nunca se mueven, renombran, modifican ni borran.** Todo lo que
> genera el programa queda en la carpeta de salida que tú eliges.

![Visor y revisión manual](docs/capturas/visor.png)

---

## 1. Instalación

### Opción A: ejecutable (recomendada, también para otras computadoras)

**Requisitos de la computadora:** Windows 10 (versión 1809 o posterior) u 11, de 64 bits
(en Windows 11 ARM funciona mediante emulación); unos 300 MB libres; de preferencia 8 GB
de RAM y 4 núcleos o más. **No** hace falta instalar Python ni ningún otro programa, ni
permisos de administrador, ni internet: el ejecutable trae su propio Python, Qt y las
bibliotecas de Visual C++. No funciona en Windows 7/8, Windows de 32 bits, macOS ni Linux.

1. **Descarga** **`Tzinacan_<versión>_Windows.zip`** (≈130 MB) de la página de
   [Releases](https://github.com/TU_USUARIO/tzinacan/releases) del repositorio, en la
   sección *Assets* de la versión más reciente. Si compilaste el programa tú mismo, el ZIP
   está en `dist\`; cópialo a la otra computadora por USB, Google Drive, OneDrive…
2. Descomprímelo completo (*clic derecho → Extraer todo…*) en una carpeta del usuario,
   por ejemplo `Documentos`. No lo abras desde dentro del ZIP. Funciona en rutas con
   espacios y acentos.
3. Abre **`Tzinacan.exe`** dentro de la carpeta `Tzinacan`.
   No lo saques de su carpeta (necesita `_internal\`); para tenerlo a mano crea un acceso
   directo en el escritorio. Para desinstalar, borra la carpeta.

El ZIP incluye **`LEEME.txt`** con estos pasos y qué hacer si Windows lo bloquea:

- **SmartScreen** («Windows protegió su PC»): *Más información → Ejecutar de todas
  formas* (el ejecutable no está firmado digitalmente).
- Si el ZIP se descargó de internet o de un correo: antes de descomprimir, *clic derecho →
  Propiedades → Desbloquear*.
- Algunos **antivirus** marcan por error los programas hechos con Python: restaurarlo y
  agregar la carpeta como excepción.
- El **Control inteligente de aplicaciones** de Windows 11 (solo en algunas instalaciones
  nuevas) bloquea todo programa sin firma, sin excepciones; la única salida sería firmar
  el ejecutable con un certificado de firma de código (de pago).

Los ajustes (carpetas, parámetros) se guardan por usuario en el registro de Windows, así
que cada persona y cada computadora empiezan con los valores por defecto.

### Opción B: desde el código fuente

Requiere **Python 3.14 (64 bits)** para Windows (desde python.org, con el lanzador `py`).

```bat
build.bat
```

`build.bat` crea el entorno virtual `.venv`, instala las dependencias fijadas en
`requirements.txt`, corre las pruebas y, si todas pasan, genera el ejecutable en
`dist\Tzinacan\` y el ZIP para otras computadoras
(`herramientas\empaquetar.py`, que agrega `LEEME.txt` y este manual).

Para usar el programa sin compilar, haz doble clic en **`Abrir Tzinacan.bat`** (usa el
Python de `.venv`, sin dejar una consola abierta), o desde una terminal:

```bat
.venv\Scripts\python.exe -m tzinacan.app
```

> Si haces doble clic en `lanzador.py`, Windows puede abrirlo con otro Python instalado
> (por ejemplo 3.15) que no tiene las bibliotecas. El lanzador lo detecta y se vuelve a
> abrir con el de `.venv`; si `.venv` no existe, muestra un mensaje explicando qué hacer.

---

## 2. Uso paso a paso

### 2.1 Depurar

![Ventana principal](docs/capturas/principal.png)

1. **Grabaciones**: elige la carpeta con los `.wav` o `.flac`. Se buscan también en todas
   las subcarpetas (sin importar mayúsculas).
2. **Salida**: carpeta donde se guardarán los resultados. Se propone automáticamente
   `<carpeta>_depuracion` junto a la de grabaciones. Puede estar dentro de la carpeta de
   grabaciones (se excluye de la búsqueda), pero no puede ser la misma.
3. **Parámetros**: los valores por defecto son un buen inicio. Pasa el ratón sobre cada
   uno para ver qué hace. *Parámetros avanzados* se despliega con la flecha.
   *Guardar…* / *Cargar…* guardan y leen la configuración en JSON;
   *Restaurar valores por defecto* vuelve a empezar.
   - **Expansión temporal**: déjalo en *Automático* con detectores de espectro completo
     (lo normal). Si tu detector graba en expansión temporal (por ejemplo un Pettersson
     D240x: el WAV dice 44.1 kHz pero el sonido real es 10 veces más agudo), pon el factor
     (10). Si una grabación tiene una frecuencia de muestreo menor de 96 kHz, el motivo lo
     avisa.
4. **Opciones de salida**: copiar las grabaciones a carpetas por categoría, qué
   espectrogramas PNG generar y cuántos núcleos del procesador usar.
5. Presiona **Depurar**. La barra muestra «archivo X de N» y la tabla se va llenando.
   La ventana no se congela; **Cancelar** detiene el lote y guarda lo ya procesado.
6. Al terminar aparece un **resumen** con los conteos por categoría.

### 2.2 Revisar

- **Tabla de resultados** (arriba): haz clic en un encabezado para ordenar. Filtra por
  decisión, por *sin revisar / ya revisados a mano*, por sospecha de insecto o escribe
  parte del nombre o de la carpeta. Cada fila tiene color **y** símbolo según su decisión.
  Las columnas se ajustan solas al ancho de su contenido (el *Motivo* y el *Archivo*
  largos se ven completos al pasar el ratón); se pueden ensanchar o angostar arrastrando
  el borde del encabezado.
- Columnas de decisión: **Automática** es la del programa; **Revisión** queda vacía
  hasta que revises el archivo tú (ver *Decidir*, abajo); **Decisión** (la primera) es la
  vigente: tu revisión si existe, si no la automática.
- Al seleccionar una fila, el archivo se abre en el **visor** (abajo):
  - **Espectrograma**: la rueda del ratón hace zoom en tiempo y frecuencia a la vez;
    **Ctrl + rueda** solo en el tiempo y **Mayús + rueda** solo en la frecuencia. Arrastrar
    desplaza. Debajo hay una **barra de desplazamiento horizontal** (tiempo) y a la derecha
    una **vertical** (frecuencia); los botones **+ / −** de sus extremos acercan o alejan
    solo ese eje. *Ver todo* (tecla *Inicio*) vuelve al archivo completo. Al hacer zoom se
    recalcula con todo el detalle, solo para el tramo y la banda visibles, en segundo
    plano: si te mueves antes de que termine, el cálculo anterior se cancela.
  - **Contraste**: se ajusta solo cada vez que cambias de archivo o haces zoom (los
    colores van del fondo al pulso más fuerte visible). Puedes cambiarlo arrastrando los
    bordes del área sombreada en la barra de la derecha; ese ajuste se conserva al moverte
    y *Contraste automático* (que solo se activa en ese caso) vuelve al automático.
    *Quitar fondo* borra las bandas de ruido constante (insectos, ruido electrónico) para
    que resalten los pulsos.
  - **Resolución**: duración de la ventana de la FFT, de *Tiempo* (≈0.5 ms) a *Frecuencia
    muy alta* (≈8 ms). Cada paso duplica la resolución en frecuencia y divide a la mitad la
    de tiempo: con 8 ms se distinguen frecuencias separadas por ~0.25 kHz, pero los
    barridos FM rápidos se ven borrosos. *Suavizado ×2 / ×4* calcula el espectro en más
    puntos (relleno con ceros): la imagen se ve más fina y los picos mejor ubicados, aunque
    no separa frecuencias más cercanas que la ventana. Abajo a la derecha se ven la ventana,
    la resolución y los kHz por fila. Lo más útil para ver la forma de un pulso angosto es
    acercarse en frecuencia y usar *Frecuencia alta* con *Suavizado ×2*.
  - **Colores**: Gris (blanco, gris medio y negro), Rainbow (de azul a rojo intenso),
    Inferno o Viridis. Cada paleta tiene pocos selectores en la barra de
    contraste (3 a 8), que se pueden arrastrar para cambiar los colores.
    El programa recuerda la paleta, la resolución, la expansión y las marcas elegidas.
  - **Marcas**: ○ rojo = pulso válido; líneas verdes = banda de búsqueda. Los eventos
    descartados (× azul) solo se marcan con *Mostrar descartados*. La tabla de la derecha muestra las medidas de cada evento; al elegir uno se
    hace zoom a su alrededor.
  - **Escuchar**: *Reproducir* (barra espaciadora) con expansión temporal 1/1 (tiempo
    real), 1/2, 1/4, 1/5, 1/8, 1/10, 1/16 o 1/20: el sonido se reproduce más lento y más
    grave (a 1/10, un pulso de 40 kHz suena a 4 kHz). A 1/1 los ultrasonidos no se oyen;
    para pulsos de 20–30 kHz basta 1/2–1/5. Si la reproducción pasaría de 48 kHz (1/1 a
    1/5 con grabaciones de 256–384 kHz), el audio se remuestrea a 48 kHz, porque muchas
    tarjetas de sonido no reproducen más; lo que se pierde (más de 24 kHz) no se oye.
    - **Solo la selección**: aparece un intervalo naranja sobre el espectrograma;
      arrástralo o ajusta sus bordes y al reproducir se oye solo ese tramo (un pulso, una
      secuencia). Sin marcar se reproduce el archivo completo.
    - **Pasa-banda**: al reproducir deja pasar solo las frecuencias entre los dos valores
      (kHz reales de la grabación) y quita el resto, para oír los pulsos sin el ruido
      grave (viento, voces) ni el de otras bandas (insectos). No cambia el análisis.
- **Decidir** (*Revisión manual*): después de ver y escuchar el archivo, teclas **1**
  murciélago, **2** ruido, **3** revisar, **0** quitar tu decisión (o los botones bajo el
  espectrograma). Con
  *Avanzar al siguiente archivo* se pasa solo al siguiente de la tabla, respetando el
  filtro: filtra «revisar» y revisa todos seguidos.
  - La decisión aparece en la columna **Revisión** y se guarda al instante en la
    columna `decision_manual` del CSV. Mientras no la uses, esa columna queda vacía.
  - Si había copias, la **copia** de la grabación se mueve a la carpeta correcta (nunca el
    original).
  - Si el CSV está abierto en Excel no se puede guardar: el programa avisa y la decisión no
    se aplica. Cierra Excel y repite.
- *Ver → Panel de configuración* (**Ctrl+H**) oculta el panel izquierdo para dar más espacio
  al visor.
- *Archivo → Exportar decisiones…* guarda la tabla con una columna `decision_final` (la
  manual si existe; si no, la automática).
- El filtro *Solo sospecha de insecto* muestra los archivos que se mandaron a revisar
  porque sus pulsos parecen de insecto (ver §4).
- *Herramientas → Evaluar y calibrar…* (**Ctrl+E**) compara tus decisiones manuales con
  las automáticas y busca los parámetros que menos fallan (ver «Cómo calibrar», §5).
- *Herramientas → Comparar con tablas de Raven…* (**Ctrl+R**) compara, pulso por pulso, el
  detector con los pulsos que marcaste en Raven Pro (ver §5).

### 2.3 Continuar otro día

*Archivo → Abrir resultados existentes…* y elige la carpeta de salida. Se recuperan la tabla,
las decisiones manuales, los parámetros y las carpetas. La barra de estado muestra
«Revisados a mano: X de N». Volver a depurar sobre la misma carpeta de salida **conserva**
las decisiones manuales.

Si revisas en otra computadora sin las grabaciones originales, el visor usa las copias de
la carpeta de salida.

### 2.4 Línea de comandos

El núcleo funciona sin interfaz (desde el código fuente):

```bat
.venv\Scripts\python.exe -m tzinacan.cli --entrada "D:\Grabaciones" --salida "D:\Depuración"
```

Opciones útiles: `--config mi.json`, `--guardar-config mi.json`, `--espectrogramas todos`,
`--sin-copias`, `--procesos 4`, `--expansion-temporal 10`,
`--sin-filtro`, `--sin-insectos`,
`--silencioso` y cualquier parámetro con su nombre (`--contraste-min-db 18 --pulsos-min 4`).
`--help` las lista todas.

Comparar el detector con tus tablas de Raven (ver §5):

```bat
.venv\Scripts\python.exe -m tzinacan.cli --raven "D:\Tablas Raven" --entrada "D:\Grabaciones"
```

Evaluar una depuración ya revisada a mano y buscar mejores parámetros (guarda la mejor
combinación en un JSON que luego se usa con `--config`):

```bat
.venv\Scripts\python.exe -m tzinacan.cli --evaluar "D:\Depuración" --calibrar --guardar-config calibrado.json
```

---

## 3. Qué genera

En la carpeta de salida:

| Archivo o carpeta | Contenido |
|---|---|
| `resultados_depuracion.csv` | una fila por archivo: archivo, ruta relativa, fecha/hora (de los metadatos GUANO, del comentario de AudioMoth o del nombre del archivo), coordenadas (GUANO), duración real, fs real, fs, número de eventos y de pulsos válidos, medianas de los pulsos (frecuencia de pico, máxima, mínima, **Fc**, **ancho de banda**, **pendiente**, duración), **tipo de pulso** predominante, **número de llamadas**, duración de llamada, **intervalo entre llamadas** y su **dispersión**, fracción de llamadas de banda estrecha, fracción de pulsos en sonidos largos, **sospecha de insecto**, fracción activa, planitud del fondo, fracción saturada, **decision**, **motivo** y **decision_manual** (tu revisión) |
| `pulsos_detectados.csv` | una fila por evento: tiempos, duración, SNR, frecuencias de pico, máxima y mínima, planitud, frecuencia inicial y final, ancho de banda, Fc, pendiente, tipo, **contraste** (y contraste FM), **descenso** de frecuencia, **actividad vecina** y si fue válido |
| `murcielago/`, `revisar/`, `ruido/`, `error/` | **copias** de las grabaciones, con las mismas subcarpetas que el origen |
| `espectrogramas/` | PNG de las categorías elegidas (○ rojo = pulso válido, × azul = descartado) |
| `configuracion_usada.json` | parámetros y datos de la corrida, para reproducirla |

Los CSV están en UTF-8 con BOM (Excel en Windows muestra bien los acentos). Los valores
sí/no se escriben como `sí` / `no`. Si un CSV está abierto en Excel al terminar la
depuración, se guarda con otro nombre y el resumen lo avisa.

---

## 4. Cómo funciona

Empezó como versión en Python del script validado `depurar_grabaciones.R`, pero su
detector de pulsos es otro (ver «Diferencias con el script en R»).

1. **Lectura**: WAV de 8/16/24/32 bits o punto flotante y FLAC de 16/24 bits, mono o
   estéreo (se usa el primer canal), de cualquier marca. De los metadatos solo se usan:
   - **fecha y hora**: del bloque **GUANO** (estándar abierto que escriben Wildlife
     Acoustics, Titley/Anabat, Pettersson y otros), del comentario que escribe
     **AudioMoth** o, si no hay, del **nombre del archivo** (`20261106_191416`,
     `SITIO_20261106T191416`, `2026-11-06 19-14-16`…);
   - **coordenadas**: de GUANO;
   - **expansión temporal**: el parámetro *Expansión temporal*; en *Automático*, el campo
     `TE` de GUANO y, si no lo hay, tiempo real. La frecuencia de muestreo y los tiempos
     se convierten a tiempo real.
2. **Filtro pasa-altas** en `f_min` (Chebyshev II, −60 dB por debajo de 0.7 × `f_min`), para
   que el ruido grave intenso no «se cuele» en la banda.
3. **Detección de eventos.** Se procesa por bloques, así que funciona con grabaciones de
   varios minutos. El detector busca *manchas* en el espectrograma, no instantes con mucha
   energía:
   1. Espectrograma con ventana Hann de `ventana_ms` (2 ms; 512 muestras a 256 kHz) y salto
      de ¼ de ventana, suavizado en 3 tramas, en la banda `f_min`–`f_max`.
   2. Para cada punto (tiempo, frecuencia) se mide cuánto sobresale de **su fondo** (la
      mediana de esa frecuencia en todo el archivo) y de **sus frecuencias vecinas** en ese
      instante (mediana en `contraste_khz`, 10 kHz). El **contraste** es el menor de los
      dos. Un golpe, una voz, la lluvia o el viento suben muchas frecuencias a la vez:
      sobresalen de su fondo, pero no de sus vecinas, y su contraste es bajo. Un pulso
      sobresale de ambos.
   3. **Eventos** = zonas conectadas del espectrograma con contraste >
      `umbral_extension_db` (7 dB) que llegan a `umbral_db` (12 dB). Así cada pulso sale
      entero aunque su energía fluctúe, y un pulso a 26 kHz se detecta aunque al mismo
      tiempo haya ruido a 12 kHz.
   4. **Pulso válido** si cumple todo:
      - duración entre `dur_min_ms` y `dur_max_ms` (4–50 ms);
      - contraste ≥ `contraste_min_db` (16 dB);
      - **descenso** de frecuencia ≥ `descenso_min_khz_ms` (0.02 kHz/ms; pendiente de la
        recta ajustada a la frecuencia de máxima energía). Los pulsos de ecolocalización
        bajan, aunque sea poco (molósidos ~0.1–0.3 kHz/ms). Los fragmentos de canto de
        insecto, de voz o de zumbidos son planos;
      - **actividad vecina** ≤ `actividad_vecina_max` (0.05): a ±10 ms del evento casi
        nada más del espectrograma está activo. Un pulso suele estar aislado; un fragmento
        de ruido, rodeado de más ruido.
   5. **Barridos FM rápidos** (*Myotis*, *Eptesicus*…): en 2 ms un barrido de 8 kHz/ms
      ocupa ~16 kHz y no sobresale de sus vecinas cercanas. Para ellos el contraste se mide
      también con una vecindad de 40 kHz, que solo cuenta si la frecuencia baja al menos
      1 kHz/ms (el ruido de banda media no baja).

   Los umbrales se ajustaron con **449 pulsos marcados a mano en Raven Pro** en 15
   grabaciones de Tulancingo (molósidos y *Tadarida*, más 3 de puro ruido). El detector
   encontró 68 % de los pulsos marcados (el del script en R, 17 %), y el 79 % de sus pulsos
   válidos cayó en un recuadro (el del script en R marcaba más de 1 200 sonidos fuera de
   los recuadros).
4. **Forma de cada pulso**: con la frecuencia de máxima energía de sus tramas fuertes (a
   menos de 15 dB del máximo), interpolada entre bins de la FFT, se miden la frecuencia
   inicial y final, el **ancho de banda**, la **pendiente** media del barrido (kHz/ms) y la
   **frecuencia característica Fc** (frecuencia al final del tramo más plano que abarca el
   40 % del pulso). **Tipo**: *CF/QCF* si el ancho de banda es menor que
   `banda_estrecha_khz`; *FM-QCF* si barre y termina en un tramo casi constante
   (< 1 kHz/ms); *FM* en otro caso. La forma de los pulsos válidos se mide con una
   ventana corta (≈0.5 ms), solo en el tramo y la banda del pulso.
5. **Llamadas**: un pulso real a veces se fragmenta en varios eventos cuando su energía
   fluctúa. Los eventos separados por menos de `hueco_llamada_ms` (3 ms) se agrupan en una
   llamada; el **intervalo** se mide entre llamadas (se ignoran pausas de más de 1 s) y
   su **dispersión** = rango intercuartílico / mediana (0 = perfectamente regular).
6. **Sospecha de insecto** (desactivable con *Sospechar de insectos*). Un archivo es
    sospechoso si:
    - al menos `fraccion_largos_min` (50 %) de sus pulsos válidos son fragmentos de
      **sonidos continuos más largos que `dur_max_ms`**: cantos de saltamontes y grillos,
      que el detector corta en pedazos que, sueltos, parecen pulsos; o
    - al menos `fraccion_estrecha_min` (80 %) de sus llamadas son de **banda estrecha**
      (sin barrido FM) y forman un **tren rápido** (intervalo < `intervalo_insecto_ms`,
      40 ms) **y muy regular** (dispersión ≤ `dispersion_insecto_max`, 0.2). Los
      murciélagos de pulso estrecho (molósidos, CF) emiten con intervalos más largos o más
      variables, y los trenes rápidos de murciélago (zumbido de alimentación) son FM.
7. **Decisión por archivo**, en este orden:
    1. fracción activa > `max_fraccion_activa` → **revisar** (ruido constante o saturación);
    2. menos de `pulsos_min` pulsos y fondo casi tonal (planitud mediana <
       `planitud_fondo_min`) → **revisar** (ruido electrónico o insectos que podrían ocultar
       pulsos);
    3. ≥ `pulsos_min` pulsos pero **sospecha de insecto** → **revisar** (nunca se manda a
       ruido por este motivo);
    4. ≥ `pulsos_min` pulsos → **murciélago**;
    5. ≥ `pulsos_revisar` pulsos → **revisar**;
    6. si no → **ruido**, con el motivo (poco contraste, sin descenso de frecuencia,
       rodeados de ruido, demasiado largos o cortos, o sin actividad).
8. Si la frecuencia de muestreo real es menor de 96 kHz, el motivo avisa que quizá la
   grabación está en expansión temporal.

### Diferencias con el script en R

- `f_min` por defecto es **9 kHz** (en R, 15 kHz) para incluir molósidos de llamada grave
  como *Eumops perotis*.
- **Filtro pasa-altas** antes del análisis (nuevo). Sin él, un tono fuerte de 7 kHz «fuga» a
  la banda de 9–10 kHz y el archivo parece tener fondo tonal.
- **Lector RIFF tolerante**: algunos grabadores (el Echo Meter para Android, por ejemplo)
  escriben el bloque `guan` de tamaño impar **sin** el byte de relleno obligatorio (362 de
  463 archivos de prueba).
- **Cualquier marca, FLAC y expansión temporal** (nuevo): ya no se usan las etiquetas de
  especie del Echo Meter ni de Kaleidoscope (columnas, `id.csv` y «posibles falsos +/−»
  se quitaron).
- **Otro detector** (paso 3). El del script en R medía la energía de *toda la banda* en
  cada trama (ventana de ≈0.5 ms) y aceptaba como pulso los tramos con SNR ≥ 15 dB y
  planitud espectral ≤ 0.35. Un pulso angosto (molósidos) apenas sube la energía total y
  se perdía o se partía en pedazos, mientras que el ruido de banda ancha la subía mucho;
  por eso se retiró, junto con sus parámetros (SNR mínima, planitud máxima, estimación
  del fondo, hueco para unir eventos). Con las 459 grabaciones de prueba, el detector del
  script en R dio 212 murciélago / 161 revisar / 86 ruido y el actual 99 / 208 / 152.
  Los archivos que el identificador automático del Echo Meter había etiquetado con especie
  y que el nuevo manda a ruido que se revisaron eran coros de insectos y tonos continuos
  planos, sin pulsos.
- **Medidas de forma, llamadas y sospecha de insecto** (pasos 4–6, nuevos).
- Se corrigieron choques de nombres (dos archivos iguales en carpetas distintas) en copias
  y tablas.

Para reproducir los resultados del script en R hay que usar la versión 0.3.0 del programa
o el propio script (las configuraciones guardadas con su detector se leen ignorando los
parámetros que ya no existen).

---

## 5. Parámetros

| Parámetro | Por defecto | Significado |
|---|---|---|
| Expansión temporal | Automático | factor de expansión de las grabaciones (10 para un Pettersson D240x en ×10); *Automático* = campo `TE` de GUANO o, si no hay, tiempo real |
| Frecuencia mínima / máxima | 9 / 125 kHz | banda donde se buscan pulsos (la máxima se recorta a 0.98 × Nyquist) |
| Umbral de actividad | 12 dB | dB sobre el fondo para que algo cuente como evento |
| Contraste mínimo del pulso | 16 dB | cuánto debe sobresalir el pulso de su fondo y de sus frecuencias vecinas; el principal para calibrar |
| Duración mínima / máxima | 4 / 50 ms | duración aceptada de un pulso |
| Descenso mínimo | 0.02 kHz/ms | la frecuencia del pulso debe bajar al menos esto; 0 lo desactiva (p. ej. para *Pteronotus*, de frecuencia constante) |
| Actividad vecina máxima | 0.05 | fracción del espectrograma activa a ±10 ms; súbela si se pierden pulsos de pases con varios murciélagos o con ruido; 1 la desactiva |
| Pulsos para «murciélago» | 3 | pulsos válidos para clasificar como murciélago |
| Pulsos para «revisar» | 1 | pulsos válidos para mandar a revisar |
| Fracción activa máxima | 0.5 | más actividad que esto se considera ruido continuo |
| Planitud mínima del fondo | 0.1 | por debajo, el fondo se considera tonal |
| Sospechar de insectos | activado | manda a revisar los archivos cuyos pulsos parecen de insecto (§4, paso 6) |
| *Avanzado:* ventana de la FFT | 2 ms | duración de las tramas del espectrograma de detección |
| *Avanzado:* vecindad en frecuencia | 10 kHz | ancho de las frecuencias vecinas con que se mide el contraste |
| *Avanzado:* umbral para extender el pulso | 7 dB | el pulso se extiende a los puntos vecinos que sobresalen al menos esto |
| *Avanzado:* filtro pasa-altas | activado | ver «Cómo funciona» |
| *Avanzado:* banda estrecha | 3 kHz | pulsos (o llamadas) con menos ancho de banda son de banda estrecha (CF/QCF) |
| *Avanzado:* hueco entre llamadas | 3 ms | eventos más cercanos se agrupan en una llamada |
| *Avanzado:* insecto: fracción en sonidos largos | 0.5 | ver §4, paso 6 |
| *Avanzado:* insecto: fracción estrecha | 0.8 | ver §4, paso 6 |
| *Avanzado:* insecto: intervalo máx. | 40 ms | ver §4, paso 6 |
| *Avanzado:* insecto: dispersión máx. | 0.2 | ver §4, paso 6 |

### Comparar con tablas de Raven (pulso por pulso)

La forma más precisa de ajustar la detección es compararla con pulsos marcados a mano:

1. Elige **15–30 grabaciones variadas**: con ruido humano o golpes, con pulsos débiles, con
   pulsos claros, de distintas especies (también FM) y 2–3 de puro ruido.
2. En Raven Pro abre cada una (*File → Open Sound Files…*). Pon la ventana del espectrograma
   en 512 muestras, tipo Hann, y acerca la vista a 0–60 kHz y a tramos de 1–2 s.
3. Marca con un recuadro **cada** pulso de murciélago (inicio y fin, frecuencia más baja y
   más alta) y presiona *Enter*. Marca **todos** los del archivo, también los débiles, y
   no marques el ruido: lo que no tiene recuadro se toma como «no es pulso». Si dudas de
   un pulso, déjalo sin marcar. En los archivos de puro ruido no marques nada.
4. Guarda cada tabla con *File → Save Selection Table As…* en una misma carpeta, con el
   nombre que propone Raven (`MOLRUF_20261106_191416.Table.1.selections.txt`): el nombre
   del WAV debe ir al principio.
5. En el programa: *Herramientas → Comparar con tablas de Raven…* (**Ctrl+R**). Elige la
   carpeta de tablas y la de grabaciones (se buscan los WAV del mismo nombre en todas las
   subcarpetas) y presiona *Comparar con los parámetros actuales*.
6. Para cada grabación se ve cuántos recuadros **encontró** el detector, cuántos **perdió** y
   cuántos pulsos válidos marcó **fuera** de los recuadros (pasa el ratón por la celda para
   ver sus tiempos), y cómo clasificaría el archivo.
7. Cambia parámetros en el panel (sobre todo contraste mínimo, descenso mínimo y actividad
   vecina) y vuelve a comparar. No hace falta depurar: se vuelve a analizar solo el audio
   de las grabaciones marcadas.

Si un pulso «fuera de los recuadros» resulta ser un pulso real que se te pasó, agrégalo a
la tabla en Raven: las cifras mejoran solas.

### Cómo calibrar

Los valores por defecto funcionan con las grabaciones de prueba, pero cada equipo, sitio y
temporada es distinto. Además de la comparación con Raven, puedes ajustar las decisiones
por archivo con tus revisiones en el visor:

1. Elige **unas 30 grabaciones ya revisadas a mano** en Raven Pro. Que haya de todo:
   murciélagos claros, llamadas débiles o lejanas, ruido de lluvia, insectos y archivos
   vacíos.
2. Cópialas a una carpeta aparte y depúralas con los valores por defecto.
3. Marca en el visor tu decisión real de cada una (teclas 1/2/3). Usa **1 (murciélago)**
   o **2 (ruido)** siempre que puedas: «revisar» no sirve de referencia.
4. *Herramientas → Evaluar y calibrar…* muestra la **matriz de confusión** (tu decisión
   contra la automática), el porcentaje de murciélagos y de ruido reconocidos, los
   murciélagos perdidos y los falsos murciélagos.
5. *Buscar los parámetros que menos fallan* vuelve a decidir los archivos revisados con
   cientos de combinaciones de contraste mínimo, actividad vecina máxima y número de pulsos
   usando
   los pulsos ya medidos (tarda segundos; no relee el audio). Las ordena por
   **costo** = perdidos × 2 + falsos × 1 + mandados a revisar × 0.2: perder un murciélago
   se considera el peor error. Elige una fila y *Usar la combinación elegida*.
   - Con menos de 30 archivos de referencia, o con una sola clase, el programa avisa: los
     valores pueden ajustarse demasiado a esos casos.
   - Los parámetros que cambian la detección misma (umbral, banda, ventana, filtro) no se
     calibran así: hay que volver a depurar (o usar la comparación con Raven).
6. También puedes ajustar a mano, sobre todo:
   - **Contraste mínimo**: súbelo (18–20 dB) si mucho ruido pasa como pulso; bájalo
     (13–14 dB) si se pierden pulsos débiles.
   - **Actividad vecina máxima**: súbela (0.08–0.12) si se pierden pulsos en pases con
     varios murciélagos o con ruido alrededor.
   - **`pulsos_min`**: súbelo (4–5) si los insectos o clics sueltos pasan como murciélago;
     bájalo (2) si te interesan los pases muy breves.
   - Si se pierden molósidos de llamada grave, revisa `f_min_khz`.
7. Vuelve a depurar **en la misma carpeta de salida** (tus decisiones manuales se
   conservan) y compara otra vez. Guarda la configuración final con *Guardar…*.

---

## 6. Limitaciones

- Es un **filtro de apoyo, no un identificador de especies**.
- No lee formatos de **cruce por cero** (Anabat `.zc`/`#`) ni comprimidos propietarios
  (`.w4v`, `.wac`): conviértelos a WAV con el software del fabricante (Kaleidoscope,
  Anabat Insight…).
- En **expansión temporal** el factor es el mismo para todas las grabaciones de una
  corrida: si mezclas detectores, depúralos por separado.
- La **sospecha de insecto** es una regla simple, no un clasificador: los cantos de
  insecto con pulsos FM o irregulares pueden pasar como murciélagos, y un archivo con un
  murciélago real y un insecto cantando encima puede ir a «revisar». Por eso nunca manda
  archivos a ruido.
- El **tipo de pulso** (FM, FM-QCF, CF/QCF) y la **Fc** son orientativos: se miden con la
  frecuencia de máxima energía, sin separar armónicos ni ecos.
- Los **filostómidos** casi no se registran acústicamente por sus llamadas de baja
  intensidad: su ausencia en las grabaciones no significa ausencia en el sitio.
- Las **medidas son aproximadas**: a 256 kHz la frecuencia se mide en pasos de 2 kHz y la
  duración en pasos de 0.25 ms. Las medidas definitivas se toman en Raven Pro.
- El detector se ajustó con molósidos y *Tadarida* de Tulancingo. Los
  **barridos FM** se probaron solo con señales sintéticas: compáralo con algunas tablas de
  Raven de especies FM antes de confiar en él. Los murciélagos de **frecuencia constante**
  (*Pteronotus*) no bajan de frecuencia: pon el descenso mínimo en 0 si los esperas.
- Los pulsos **encimados con ruido u otro murciélago** pueden descartarse por la actividad
  vecina; los **muy débiles** (que en Raven apenas se ven) se pierden. Con las tablas de
  prueba, el detector encontró ~2 de cada 3 pulsos marcados: basta para clasificar el
  archivo, no para contar pulsos.
- El detector es más lento que el del script en R (~2 s por grabación de 15 s y núcleo;
  unas 5 veces más).
- **Revisa siempre una muestra de la carpeta `ruido/`** (y todos los «revisar») antes de
  descartar archivos.

---

## 7. Para desarrolladores

```
tzinacan/
  core/           # sin dependencias de Qt
    wav_guano.py      lectura de WAV/FLAC y metadatos (GUANO, AudioMoth, nombre)
    deteccion.py      detector, medidas de forma, llamadas, decisión
    evaluacion.py     matriz de confusión y calibración (sin releer el audio)
    raven.py          comparación con tablas de selección de Raven Pro
    lote.py           búsqueda, procesamiento en paralelo, CSV, copias
    graficos.py       espectrogramas PNG (matplotlib)
    revision.py       espectrograma del visor, audio, decisiones manuales
    config.py         parámetros (dataclass) y JSON
  ui/             # PySide6 + pyqtgraph
  recursos/       # icono
  cli.py          # línea de comandos
  app.py          # interfaz gráfica
tests/            # pytest con grabaciones sintéticas
herramientas/     # crear_icono.py
build.bat, tzinacan.spec, lanzador.py, requirements.txt
```

- Pruebas: `.venv\Scripts\python.exe -m pytest -q` (más de 150 pruebas, ≈1.5 min).
  Incluyen las 9 clasificaciones sintéticas que pasaban con el script en R, las medidas de forma y la sospecha de insecto, la evaluación y calibración,
  la comparación con tablas de Raven, los lectores WAV/FLAC y de fechas, la expansión
  temporal, que los originales no cambian (hashes), las salidas, la línea de comandos y
  la interfaz (sin mostrar ventanas).
- Verificar el ejecutable sin abrir ventanas:
  `"Tzinacan.exe" --autoprueba <grabaciones> <salida> informe.txt`
  depura con la interfaz real, abre el visor, prepara audio y escribe un informe
  (código de salida 0 si todo funcionó). Sirve también para comprobar el programa en
  otra computadora.
- Dependencias: numpy, scipy, PySide6 (Essentials + Addons), pyqtgraph, matplotlib,
  soundfile (solo para FLAC), pytest y PyInstaller (versiones fijadas en
  `requirements.txt`). Los WAV se leen con un lector RIFF propio, que además lee el bloque
  GUANO, que `soundfile` no expone.
- El icono se regenera con `.venv\Scripts\python.exe herramientas\crear_icono.py`.

---

## 8. Marcas y software de terceros

Raven Pro es software del K. Lisa Yang Center for Conservation Bioacoustics del Cornell
Lab of Ornithology (Cornell University). Tzinacan no está afiliado ni respaldado por
ellos; solo lee el formato de texto de sus tablas de selección, y Raven Pro se usó para
marcar a mano los pulsos con los que se ajustó el detector.

Los demás nombres de detectores y programas que aparecen en este manual son marcas de
sus respectivos dueños y se mencionan solo para indicar compatibilidad.

El ejecutable incluye estas bibliotecas de código abierto, cada una con su propia
licencia:

| Biblioteca | Licencia |
|---|---|
| Python | PSF License |
| NumPy, SciPy | BSD-3-Clause |
| PySide6 (Qt for Python) y Qt | LGPL-3.0 |
| pyqtgraph | MIT |
| matplotlib | Matplotlib License (basada en la PSF) |
| soundfile / libsndfile | BSD-3-Clause / LGPL-2.1 |
| PyInstaller (cargador del ejecutable) | GPL-2.0 con excepción que permite distribuir el ejecutable |

Qt y libsndfile se distribuyen como bibliotecas dinámicas separadas (carpeta
`_internal\`), así que pueden reemplazarse por otras versiones, como pide la LGPL.

---

## 9. Autoría y licencia

Desarrollado por Fernando Solís Cámara y Domínguez · Facultad de Estudios Superiores Zaragoza, UNAM.

Tzinacan es software libre bajo la [licencia MIT](LICENSE): puedes usarlo, copiarlo,
modificarlo y distribuirlo, también con fines comerciales, siempre que conserves el aviso
de derechos de autor y la licencia. Se ofrece **sin garantía** de ningún tipo.
