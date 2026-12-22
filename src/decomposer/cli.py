"""Command line: `decomposer analyze | serve | groove-apply | synth | eval | data`.

English by default, Spanish with `--lang es` (or DECOMPOSER_LANG / the shell's locale). Help texts are written when
this module loads, before the options are parsed, so their language comes from the command line itself (_help_lang).
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import typer
from rich.console import Console
from rich.table import Table

from decomposer import i18n
from decomposer.i18n import t


def _help_lang(argv: list[str]) -> i18n.Lang:
    """--lang es / --lang=es on the command line, else the environment's language."""
    for i, arg in enumerate(argv):
        if arg == "--lang" and i + 1 < len(argv):
            return i18n.parse(argv[i + 1])
        if arg.startswith("--lang="):
            return i18n.parse(arg.split("=", 1)[1])
    return i18n.from_env()


HELP_LANG = _help_lang(sys.argv[1:])


def h(en: str, es: str) -> str:
    """A help text, in the language of this command line."""
    return es if HELP_LANG == "es" else en


app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help=h(
        "Song Decomposer: analyse songs the way a producer hears them.",
        "Song Decomposer: analiza canciones como un productor.",
    ),
)
eval_app = typer.Typer(
    no_args_is_help=True,
    help=h("Evaluation against known truth.", "Evaluación contra verdad conocida."),
)
data_app = typer.Typer(no_args_is_help=True, help="Datasets.")
app.add_typer(eval_app, name="eval")
app.add_typer(data_app, name="data")
console = Console()


@app.callback()
def _main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
    lang: Annotated[
        str,
        typer.Option(
            "--lang",
            show_default=False,
            help=h(
                "Language of the output and the reports: en | es. Default: DECOMPOSER_LANG, else the locale",
                "Idioma de la salida y los reportes: en | es. Default: DECOMPOSER_LANG, si no el locale",
            ),
        ),
    ] = HELP_LANG,
) -> None:
    if lang not in i18n.LANGS:
        raise typer.BadParameter(h("choose en or es", "elige en o es"), param_hint="--lang")
    i18n.set_lang(lang)
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING, format="%(name)s: %(message)s"
    )


@app.command(
    help=h(
        "Analyse a song and write the report, MIDI files and groove.",
        "Analiza una canción y escribe reporte, MIDIs y groove.",
    )
)
def analyze(
    audio: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="WAV / FLAC / MP3")],
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            "-o",
            help=h(
                "Output folder (default out/<name>)", "Carpeta de salida (default out/<nombre>)"
            ),
        ),
    ] = None,
    separator: Annotated[
        str,
        typer.Option(
            help=h(
                "auto | hpss | demucs | passthrough (the file is already drums)",
                "auto | hpss | demucs | passthrough (el archivo ya es batería)",
            )
        ),
    ] = "auto",
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
) -> None:
    """Analyse a song and write the report, MIDI files and groove."""
    from decomposer.pipeline import analyze_file

    if separator not in ("auto", "hpss", "demucs", "passthrough"):
        raise typer.BadParameter(
            t(
                "separator must be auto, hpss, demucs or passthrough",
                "separator debe ser auto, hpss, demucs o passthrough",
            )
        )
    with console.status(t("Analysing {name}…", "Analizando {name}…", name=audio.name)):
        res = analyze_file(audio, out, separator, use_cache=not no_cache)  # type: ignore[arg-type]
    console.print(t("[green]Done[/green] → {out}", "[green]Listo[/green] → {out}", out=res.out_dir))
    report = i18n.report_name(i18n.current(), "md")
    for name in (report, *res.report.artifacts.values()):
        console.print(f"  · {res.out_dir / name}")
    timings = res.result.timings
    if timings:
        console.print(
            t("  timings: ", "  tiempos: ") + ", ".join(f"{k} {v:.1f}s" for k, v in timings.items())
        )


@app.command(
    help=h(
        "Open the web app: drop a track and get the analysis, the stems and the MIDI files.",
        "Abre la app web: arrastra un tema y obtén el análisis, los stems y los MIDI.",
    )
)
def serve(
    host: Annotated[
        str,
        typer.Option(
            help=h(
                "0.0.0.0 to open it on the local network (asks for a key)",
                "0.0.0.0 para abrirlo en la red local (pide una clave)",
            )
        ),
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option()] = 8000,
    data: Annotated[
        Path | None,
        typer.Option(
            help=h(
                "Analysis folder (default ~/.local/share/song-decomposer)",
                "Carpeta de análisis (default ~/.local/share/song-decomposer)",
            )
        ),
    ] = None,
    separator: Annotated[
        str | None,
        typer.Option(
            help=h(
                "auto | demucs | hpss (default: $DECOMPOSER_SEPARATOR or auto)",
                "auto | demucs | hpss (default: $DECOMPOSER_SEPARATOR o auto)",
            )
        ),
    ] = None,
    open_browser: Annotated[bool, typer.Option("--open/--no-open")] = True,
) -> None:
    """Open the web app."""
    try:
        import uvicorn

        from decomposer.api.access import lan_address, new_key
        from decomposer.api.app import Settings, create_app
    except ImportError as e:
        raise typer.Exit(
            console.print(
                t(
                    "[red]The app extra is missing[/red] ({e}). Install it with: uv sync --extra app",
                    "[red]Falta el extra de la app[/red] ({e}). Instala con: uv sync --extra app",
                    e=e,
                )
            )
            or 1
        ) from e
    try:
        settings = Settings()
    except ValueError as e:  # a key too short to protect anything
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    if separator is not None:
        settings.separator = separator
    if data is not None:
        settings.data_dir = data
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}"
    if settings.web_dir is None:
        console.print(
            t(
                "[yellow]The UI is not built[/yellow]: cd web && npm install && npm run build",
                "[yellow]La UI no está compilada[/yellow]: cd web && npm install && npm run build",
            )
        )
    # In Docker the app always listens on every address; docker-compose.yml decides who can reach it.
    published = os.environ.get("DECOMPOSER_PUBLISHED_LOCALLY") == "1"
    on_network = host not in ("127.0.0.1", "localhost", "::1") and not published
    if on_network and settings.access_key is None:
        settings.access_key = new_key()
    from decomposer.api.lock import LibraryInUse, LibraryLock

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = LibraryLock(settings.data_dir)
    try:
        lock.acquire()
    except LibraryInUse as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    console.print(
        t(
            "Song Decomposer at [bold]{url}[/bold]  (data in {data})",
            "Song Decomposer en [bold]{url}[/bold]  (datos en {data})",
            url=url,
            data=settings.data_dir,
        )
    )
    if on_network:
        address = lan_address() if host in ("0.0.0.0", "::") else host  # noqa: S104
        console.print(
            t(
                "From another device on your network: [bold]http://{address}:{port}[/bold]\n"
                "Access key: [bold]{key}[/bold]\n"
                "[yellow]Only on a network you trust[/yellow]: the connection is not encrypted.",
                "Desde otro aparato de tu red: [bold]http://{address}:{port}[/bold]\n"
                "Clave de acceso: [bold]{key}[/bold]\n"
                "[yellow]Solo en una red de confianza[/yellow]: la conexión no va cifrada.",
                address=address or t("<IP of this computer>", "<IP de esta computadora>"),
                port=port,
                key=settings.access_key,
            )
        )
    if settings.access_key:
        # After the #, a browser does not send it anywhere; the page uses it and removes it.
        url += f"/#clave={quote(settings.access_key)}"
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(
        create_app(settings, lock=lock),
        host=host,
        port=port,
        log_level="warning",
        limit_concurrency=100,
    )


@app.command(
    "groove-apply",
    help=h(
        "Apply a song's groove to your own MIDI (works in FL Studio and any DAW).",
        "Aplica el groove de una canción a tus propios MIDI (sirve en FL Studio y cualquier DAW).",
    ),
)
def groove_apply(
    midi: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    groove: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            help=h("groove.json from an analysis", "groove.json de un análisis"),
        ),
    ],
    out: Annotated[Path, typer.Option("--out", "-o")],
    amount: Annotated[
        float,
        typer.Option(
            min=0.0,
            max=1.0,
            help=h("How far to move the timing (0-1)", "Cuánto mover el timing (0-1)"),
        ),
    ] = 1.0,
    velocity: Annotated[
        float,
        typer.Option(
            min=0.0,
            max=1.0,
            help=h("How much of the accents to apply (0-1)", "Cuánto aplicar los acentos (0-1)"),
        ),
    ] = 0.0,
) -> None:
    """Apply a song's groove to your own MIDI."""
    from decomposer.exporters.midi import apply_groove
    from decomposer.pipeline import load_groove

    n = apply_groove(midi, load_groove(groove), out, timing=amount, velocity=velocity)
    console.print(
        t(
            "[green]{n} notes moved[/green] → {out}",
            "[green]{n} notas movidas[/green] → {out}",
            n=n,
            out=out,
        )
    )


@app.command(
    help=h(
        "Render a synthetic scenario with known truth.",
        "Renderiza un escenario sintético con verdad conocida.",
    )
)
def synth(
    scenario: Annotated[
        str,
        typer.Argument(
            help=h(
                "Scenario name (see `decomposer synth --list x`)",
                "Nombre del escenario (ver `decomposer synth --list x`)",
            )
        ),
    ],
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("synth.wav"),
    drums_only: Annotated[bool, typer.Option("--drums-only")] = False,
    list_: Annotated[
        bool, typer.Option("--list", help=h("List scenarios", "Listar escenarios"))
    ] = False,
) -> None:
    """Render a synthetic scenario."""
    from decomposer.audio import save_audio
    from decomposer.eval.synth import SCENARIOS, generate, render

    if list_ or scenario not in SCENARIOS:
        for name, spec in SCENARIOS.items():
            console.print(f"  {name}: {spec.pattern} @ {spec.bpm} BPM")
        if scenario not in SCENARIOS and not list_:
            raise typer.Exit(1)
        return
    r = render(generate(SCENARIOS[scenario]))
    save_audio(out, r.drums if drums_only else r.mix)
    console.print(t("[green]Written[/green] {out}", "[green]Escrito[/green] {out}", out=out))


def _print_cases(results, title: str) -> None:
    table = Table(title=title, show_lines=False)
    table.add_column(t("Case", "Caso"))
    table.add_column("OK")
    table.add_column(t("Failures", "Fallas"))
    for r in results:
        fails = [f"{c.name}={c.value} ({c.limit})" for c in r.checks if not c.passed]
        table.add_row(
            r.name, "[green]✓[/green]" if r.passed else "[red]✗[/red]", "; ".join(fails) or "—"
        )
    console.print(table)


@eval_app.command(
    "synthetic",
    help=h(
        "Evaluate every synthetic scenario against thresholds.yaml.",
        "Evalúa todos los escenarios sintéticos contra thresholds.yaml.",
    ),
)
def eval_synthetic(
    scenario: Annotated[list[str] | None, typer.Option("--scenario", "-s")] = None,
    detail: Annotated[bool, typer.Option("--detail")] = False,
) -> None:
    """Evaluate every synthetic scenario."""
    from decomposer.eval.harness import run_synthetic, save_results

    with console.status(
        t("Rendering and analysing scenarios…", "Renderizando y analizando escenarios…")
    ):
        results = run_synthetic(scenario)
    _print_cases(results, t("Synthetic eval", "Eval sintético"))
    if detail:
        for r in results:
            console.print(f"[bold]{r.name}[/bold] ({r.seconds:.1f}s)")
            for c in r.checks:
                console.print(f"   {'✓' if c.passed else '✗'} {c.name}: {c.value} ({c.limit})")
    path = save_results("synthetic", results)
    console.print(t("Results: {path}", "Resultados: {path}", path=path))
    if not all(r.passed for r in results):
        raise typer.Exit(1)


@eval_app.command(
    "golden",
    help=h(
        "Compare the current reports with what you marked by ear in the QA.",
        "Compara los reportes actuales con lo que marcaste a oído en la QA.",
    ),
)
def eval_golden(
    data: Annotated[
        Path,
        typer.Option(
            help=h("The app's library with your reviews", "Biblioteca de la app con tus revisiones")
        ),
    ] = Path("data"),
) -> None:
    """Compare the reports with your reviews by ear."""
    from decomposer.api.annotations import claim_label
    from decomposer.eval.golden import by_claim, evaluate

    checks = evaluate(data)
    if not checks:
        console.print(
            t(
                "No reviews yet. Open the app and mark ✓ / ✗ on your tracks (docs/qa.md).",
                "Todavía no hay revisiones. Abre la app y marca ✓ / ✗ en tus temas (docs/qa.md).",
            )
        )
        raise typer.Exit()
    table = Table(title=t("Against your ears", "Contra tus oídos"))
    for col in (t("Claim", "Afirmación"), t("Right", "Aciertos"), "%"):
        table.add_column(col)
    for claim, (ok, n) in by_claim(checks).items():
        table.add_row(claim_label(claim), f"{ok}/{n}", f"{100 * ok / n:.0f}")
    console.print(table)
    for song, claim, want, got, ok in checks:
        if not ok:
            console.print(
                t(
                    "  ✗ {song} · {claim}: it is {want}, the report says {got}",
                    "  ✗ {song} · {claim}: es {want}, el reporte dice {got}",
                    song=song,
                    claim=claim_label(claim),
                    want=want,
                    got=got,
                )
            )


@eval_app.command(
    "gmd",
    help=h(
        "Evaluate microtiming with real performances from the Groove MIDI Dataset.",
        "Evalúa microtiming con interpretaciones reales del Groove MIDI Dataset.",
    ),
)
def eval_gmd(
    limit: Annotated[
        int,
        typer.Option(
            help=h(
                "Number of grooves (balanced by style)", "Número de grooves (balanceado por estilo)"
            )
        ),
    ] = 40,
) -> None:
    """Evaluate microtiming on GMD."""
    from decomposer.eval.harness import evaluate_gmd, save_results

    with console.status(t("Evaluating {n} GMD grooves…", "Evaluando {n} grooves de GMD…", n=limit)):
        results, agg = evaluate_gmd(limit)
    summary = agg["summary"]
    table = Table(title=t("GMD: real human performances", "GMD: interpretaciones humanas reales"))
    for col in ("Groove", "F1 k/s/h", "MAE ms", "offset err ms", "human err ms", "tempo err"):
        table.add_column(col)
    for r in results:
        m = r.metrics
        if "skipped" in m:
            table.add_row(r.name, t("skipped", "omitido"), m["skipped"], "", "", "")
            continue
        f1 = "/".join(
            f"{m[f'onset_{i}']['f1']:.2f}" if m[f"onset_{i}"]["n_ref"] else "—"
            for i in ("kick", "snare", "hihat")
        )
        maes = [
            m[f"onset_{i}"]["timing_mae_ms"]
            for i in ("kick", "snare", "hihat")
            if m[f"onset_{i}"]["n_ref"]
        ]
        offs = [
            v for k, v in m["groove_errors"].items() if k.startswith("offset_") and v is not None
        ]
        table.add_row(
            r.name,
            f1,
            f"{max(maes):.2f}" if maes else "—",
            f"{max(offs):.1f}" if offs else "—",
            f"{m['groove_errors']['humanization']:.1f}"
            if m["groove_errors"]["humanization"] is not None
            else "—",
            f"{m['tempo_err_bpm']:.2f}",
        )
    console.print(table)
    console.print(
        {
            k: (round(v, 3) if isinstance(v, float) else v)
            for k, v in agg.items()
            if k not in ("summary", "targets")
        }
    )
    for case in (summary, agg["targets"]):
        _print_cases([case], case.name)
    path = save_results("gmd", [*results, summary], agg)
    console.print(t("Results: {path}", "Resultados: {path}", path=path))
    if not summary.passed:
        raise typer.Exit(1)


@eval_app.command(
    "fit-key",
    help=h(
        "Fit the key profiles on the design half of the key sets and measure on the other half.",
        "Ajusta los perfiles de tonalidad con la mitad de diseño de los conjuntos y mide en la otra.",
    ),
)
def eval_fit_key() -> None:
    """Fit the key profiles."""
    from decomposer.eval.fit import fit_and_save

    console.print(fit_and_save())


@eval_app.command(
    "reliability",
    help=h(
        "Measure how often each claim is right, with music and drummers that were not used to design it.",
        "Mide cuánto acierta cada dato con música y bateristas que no se usaron para diseñarlo.",
    ),
)
def eval_reliability(
    per_genre: Annotated[
        int | None, typer.Option(help=h("Songs per genre", "Canciones por género"))
    ] = None,
    save: Annotated[bool, typer.Option("--save/--no-save")] = False,
) -> None:
    """Measure how often each claim is right."""
    from decomposer.eval.reliability import measure
    from decomposer.eval.reliability import save as write

    with console.status(t("Analysing songs and drummers…", "Analizando canciones y bateristas…")):
        found = measure(per_genre)
    table = Table(title=t("Reliability", "Fiabilidad"))
    for col in (
        t("Claim", "Dato"),
        t("Cases", "Casos"),
        t("Right", "Acierta"),
        t("Says", "Dice"),
        t("By confidence level", "Por nivel de confianza"),
    ):
        table.add_column(col)
    for claim, m in found.items():
        steps = "  ".join(
            f"{lv['from']:.2f}+: {lv['right']:.0%} ({lv['n']})" for lv in m.get("levels", [])
        )
        said = f"{m['said']:.0%}" if "said" in m else "—"
        table.add_row(claim, str(m["n"]), f"{m['right']:.0%}", said, steps)
    console.print(table)
    if save:
        console.print(t("Saved to {path}", "Guardado en {path}", path=write(found)))


@data_app.command(
    "fetch",
    help=h(
        "Download an evaluation set and check its size and checksum (0.9–1.5 GB each).",
        "Descarga un conjunto de evaluación y comprueba su tamaño y su huella (0,9–1,5 GB cada uno).",
    ),
)
def fetch_dataset(
    name: Annotated[str, typer.Argument(help="gtzan | giantsteps | ballroom | babyslakh")],
) -> None:
    """Download an evaluation set."""
    from decomposer.eval.datasets import SOURCES, fetch

    if name not in SOURCES:
        raise typer.BadParameter(t("choose from {x}", "elige entre {x}", x=", ".join(SOURCES)))
    with console.status(t("Downloading {name}…", "Descargando {name}…", name=name)):
        path = fetch(name)
    console.print(
        t(
            "[green]{name} ready[/green]: {path}",
            "[green]{name} listo[/green]: {path}",
            name=name,
            path=path,
        )
    )


@data_app.command(
    "fetch-gmd",
    help=h(
        "Download the Groove MIDI Dataset (MIDI only, ~4 MB, CC BY 4.0).",
        "Descarga el Groove MIDI Dataset (solo MIDI, ~4 MB, CC BY 4.0).",
    ),
)
def fetch_gmd_cmd(force: Annotated[bool, typer.Option("--force")] = False) -> None:
    """Download the Groove MIDI Dataset."""
    from decomposer.eval.gmd import fetch_gmd, load_index

    with console.status(t("Downloading Groove MIDI Dataset…", "Descargando Groove MIDI Dataset…")):
        root = fetch_gmd(force)
    console.print(
        t(
            "[green]GMD ready[/green]: {root} ({n} performances)",
            "[green]GMD listo[/green]: {root} ({n} interpretaciones)",
            root=root,
            n=len(load_index(root)),
        )
    )


if __name__ == "__main__":
    app()
