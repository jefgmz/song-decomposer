# Song Decomposer

[![CI](https://github.com/jefgmz/song-decomposer/actions/workflows/ci.yml/badge.svg)](https://github.com/jefgmz/song-decomposer/actions/workflows/ci.yml)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

[English](README.md) · **Español**

Arrastra un tema y recibe lo que un productor querría saber de él, más material para trabajar: el groove y su
microtiming, qué papel cumple cada instrumento en la mezcla, cómo está armado el arreglo y cómo suena. Además
entrega la batería y el bajo en MIDI, los stems y un proyecto de Ableton Live listo.

Cada dato dice qué tan probable es que sea correcto. Esas probabilidades se ajustan y se comprueban con conjuntos
de datos públicos, y la app dice claramente lo que no se ha podido medir.

![Página de un tema: arreglo, stems y groove](docs/img/track.png)

## Qué hace

- **Groove y microtiming:** BPM, swing, dónde se sienta cada instrumento contra el kick, humanización, patrón
  (four-on-the-floor, dembow, one drop, backbeat…), clap vs percusión, pocket bajo/kick.
- **Cualquier ritmo:** 4/4 y 3/4, binario o ternario, con o sin batería. Si el patrón tiene nombre lo dice; si no,
  describe qué toca cada pieza.
- **Arreglo:** secciones (intro, build, drop, breakdown, outro / verso, estribillo…), qué entra y qué sale, y
  transiciones (kick out, risers, filtros, fills).
- **Roles en la mezcla:** quién manda en cada sección y quién ocupa el sub.
- **Sonido:** balance espectral, ancho estéreo, sub en mono, sidechain (profundidad y release), pegada.
- **Para el DAW:** stems (Demucs), `drums.mid` y `bass.mid` con tempo map, plantilla de groove para el Groove Pool de
  Ableton, "aplicar groove" a tus propios MIDI (sirve en FL Studio) y un proyecto `.als` con stems, MIDI y un locator
  por sección.
- **Comparar con una referencia:** A/B a la misma loudness, saltando al mismo drop en los dos temas, y qué cambiar
  primero en el tuyo.
- **Receta:** los pasos para recrear el tema en tu DAW.
- **Revisar a oído:** marca cada dato ✓ / ✗ / ?; tus revisiones se guardan como golden set y la app mide su precisión
  "según tus oídos". Guía (en inglés): [docs/qa.md](docs/qa.md).
- **Inglés o español:** la interfaz, los reportes y la línea de comandos hablan los dos.

## Qué tan preciso es

Medido con material que los modelos no vieron al ajustarse (`decomposer eval reliability`; el detalle, y cada intento
que no funcionó, en [docs/eval-notes.md](docs/eval-notes.md), en inglés):

| Dato | Acierta | Medido con |
|---|---|---|
| Tempo | 81% exacto, 93% contando doble/mitad · electrónica 88% / 95% | 210 fragmentos de GTZAN (10 géneros) · 189 temas de Beatport |
| Compás (4/4, 3/4) | 93% | GTZAN |
| Tonalidad | 62% exacta, 82% exacta o vecina · electrónica 72% / 89% | 173 fragmentos de GTZAN · 220 temas de Beatport |
| Sensación del groove | 97% | 101 interpretaciones de bateristas reales (Groove MIDI Dataset) |
| Nombre del patrón | 78% cuando nombra uno | bateristas reales |
| Golpes de batería (kick, caja, hats) | F1 0,83 | bateristas reales |
| Notas del bajo, a través de la separación | F1 0,51 | temas generados desde MIDI (BabySlakh) |

La confianza es una probabilidad calibrada: cuando la app dice ≥ 90% en el tempo acierta el 94% de las veces; en el
compás 1, el 90%; en la tonalidad, el 90%.

![Qué tan confiable es cada dato](docs/img/reliability.png)

## Abrir la app

### Opción A: Docker (lo más fácil de instalar)

Necesitas Docker Desktop u OrbStack, y ~4 GB libres para la imagen.

```bash
docker compose up --build
```

Abre <http://localhost:8000> y arrastra un tema. Tus análisis quedan en `./data` (la misma biblioteca que usa
`make app`, así que puedes alternar entre Docker y nativo).

En una Mac, Docker no puede usar la GPU de Apple: la separación de stems corre en CPU (~4–6 min por tema de 6 min).
Para una imagen más liviana, sin Demucs (separación DSP, menos precisa): `make docker-light`.

### Opción B: nativo en la Mac (más rápido, usa la GPU)

Necesitas [uv](https://docs.astral.sh/uv/) y Node 20+.

```bash
make setup   # Python + Demucs + compila la UI
make app     # abre http://localhost:8000
```

Un tema de 6 minutos tarda ~1:40 en un M1. La app abre en el idioma de tu navegador; se cambia arriba a la derecha.

![Biblioteca](docs/img/library.png)

## En el DAW

Desde la página de cada tema, **Descargar para mi DAW** trae un .zip con los MIDI, los stems en FLAC y un `LEEME.txt`.
**Todo empieza en el compás 1**: crea un proyecto al BPM del tema y arrastra MIDI y stems al compás 1; quedan
alineados sin mover nada.

- **Ableton Live, lo más rápido:** abre el `.als` del paquete: tempo, stems, MIDI y un locator por sección ya puestos.
  Necesita tempo constante y Ableton instalado en la Mac (`make app` copia su plantilla a `./data`, y Docker la usa).
- **Ableton Live, a mano:** stems con Warp apagado (o Warp con el tempo del proyecto igual al del tema). Para robar el
  groove, arrastra `groove_template.mid` a un clip y usa *clic derecho → Extract Groove(s)*.
- **FL Studio:** *File → Import → MIDI file*. Para aplicar el groove a tus patrones usa **Aplicar groove** en la app
  (o `decomposer groove-apply` en la terminal).

## Línea de comandos

```bash
uv run decomposer --lang es analyze ~/Music/track.wav   # → out/<nombre>/ (reporte en español, MIDIs, groove)
uv run decomposer analyze drums.wav --separator passthrough   # el archivo ya es un stem de batería
uv run decomposer groove-apply mi_patron.mid out/track/groove.json --amount 0.8 -o mi_patron_groove.mid
uv run decomposer serve                              # la app web
uv run decomposer eval synthetic                     # evaluación contra verdad conocida
uv run decomposer data fetch-gmd && uv run decomposer eval gmd --limit 40
uv run decomposer data fetch giantsteps              # conjuntos de evaluación (0,9-1,5 GB c/u): gtzan, giantsteps, ballroom, babyslakh
uv run decomposer eval reliability --save            # qué tan confiable es cada dato, con todo lo descargado
```

Con `DECOMPOSER_LANG=es` (o un sistema en español) la línea de comandos habla español sin poner `--lang`.

## Cómo está hecho

- **Un grafo de analyzers** (`src/decomposer/core/graph.py`): cada analyzer declara lo que necesita y tiene versión y
  configuración. Los resultados se guardan en caché por huella del contenido: cambiar un analyzer solo vuelve a correr
  ese y lo que depende de él. Las decisiones están en [docs/adr/](docs/adr/).
- **Cada valor es un `Measured[T]`:** el valor más la probabilidad de que sea correcto, ajustada con datos.
- **Medido, no adivinado:** escenarios sintéticos con verdad exacta, bateristas reales (GMD) y otros cuatro conjuntos
  públicos de música, cada uno con una mitad `dev` para diseñar y una `test` solo para reportar.
- **Seguro por defecto** ([ADR-0005](docs/adr/0005-security.md)): tu música no sale de tu computadora. Cada análisis
  corre en su propio proceso encerrado (Seatbelt en macOS, Landlock + seccomp en Linux), sin red y sin acceso al resto
  del disco; los modelos se cargan solo con su huella; la caché se niega a ejecutar código; los decodificadores de
  audio pasan por fuzzing. En la red de casa la app pide una clave de acceso.
- **App:** backend FastAPI con cola de trabajos en disco e interfaz React + Vite + TypeScript sin librerías de UI
  ([docs/design.md](docs/design.md)). El contrato backend ↔ interfaz está en [docs/api.md](docs/api.md).

Para abrirla desde el teléfono o una tablet en tu red de casa:

```bash
uv run decomposer serve --data ./data --host 0.0.0.0
```

La terminal muestra la dirección y una **clave de acceso**, que se pide una vez por aparato. Solo en una red de
confianza, y nunca abierta a internet.

## Desarrollo

```bash
uv sync --extra app --extra separation
uv run pytest -q             # tests rápidos
uv run ruff check src tests
cd web && npm run dev        # UI con recarga en vivo (proxy /api → localhost:8000)
cd web && npm run dev:mock   # UI con datos de ejemplo, sin backend
```

La caché de análisis (stems separados, ~500 MB por tema) se limita con `DECOMPOSER_CACHE_GB` (3 GB por defecto); lo
menos usado se borra primero. Un texto nuevo para el usuario se escribe en los dos idiomas:
`t("English", "Español")` en Python (`decomposer.i18n`) y en `web/src/i18n/` en la interfaz.

## Estado y próximos pasos

Primero una herramienta personal, pensada para volverse producto. Lo que sigue: el QA a oído del autor y su golden
set; mejor transcripción del bajo a través de la separación (la separación cuesta ~16 puntos de F1 en notas); un
conjunto de reggaetón grabado para ajustar el umbral del dembow; la versión en la nube.

## Hecho con

Diseñado y construido por Jeferson Gómez (desarrollador y productor musical) con
[Claude Code](https://claude.com/claude-code) como compañero de programación; [CLAUDE.md](CLAUDE.md) tiene las reglas
con las que trabaja. Los modelos, librerías y datos están acreditados en [THIRD_PARTY.md](THIRD_PARTY.md).

## Licencia

[MIT](LICENSE)
