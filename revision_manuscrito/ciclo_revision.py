#!/usr/bin/env python3
"""Ciclo automatico autor / jueces para un manuscrito.

Un agente autor, con todo el contexto del proyecto, produce una version. Un
panel de jueces independientes, cada uno en un modelo distinto y sin ningun
contexto previo, la evalua por separado. El autor atiende todos los informes
y produce la siguiente version mas su carta de respuesta. El ciclo se repite
hasta que todos los jueces aprueban, o hasta agotar el maximo de rondas.

Los jueces son independientes de verdad: cada evaluacion es una llamada nueva
cuyo contenido es solo la consigna de juez mas el texto del manuscrito. No
reciben el contexto del proyecto, ni las versiones previas, ni el informe de
otro juez, ni su propio informe anterior, ni la carta de respuesta.

Tres formas de usarlo:

    # 1. Todo automatico: el autor tambien es un modelo de Azure.
    python3 revision_manuscrito/ciclo_revision.py --manuscrito borrador.md

    # 2. Solo el panel: evalua un texto y escribe los informes. Sirve cuando
    #    el autor es otra cosa (por ejemplo Claude) y solo quieren los jueces.
    python3 revision_manuscrito/ciclo_revision.py --manuscrito v3.md --solo-jueces

    # 3. Verificar que los despliegues responden, sin gastar casi nada.
    python3 revision_manuscrito/ciclo_revision.py --probar
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from foundry import Cliente, ErrorFoundry, Respuesta  # noqa: E402

AUTOR_POR_DEFECTO = "gpt-6.2-astra"
JUECES_POR_DEFECTO = ["gpt-6.2-astra", "Kimi-K3.1-Pro"]

EXTENSIONES_CONTEXTO = {".md", ".txt", ".markdown", ".rst", ".csv", ".json"}

MARCA_MANUSCRITO = "===MANUSCRITO==="
MARCA_FIN_MANUSCRITO = "===FIN MANUSCRITO==="
MARCA_CARTA = "===CARTA==="
MARCA_FIN_CARTA = "===FIN CARTA==="

# Veredictos que cuentan como aprobacion para cerrar el ciclo.
APRUEBAN = {"aceptar", "revision menor"}
VEREDICTOS = ["aceptar", "revision menor", "revision mayor", "rechazar"]


# --------------------------------------------------------------------------
# Consignas
# --------------------------------------------------------------------------

AUTOR_SISTEMA = """Eres el autor principal de un manuscrito cientifico. Conoces \
el proyecto a fondo: su pregunta, sus metodos, sus datos y sus limitaciones.

Escribes prosa academica sobria: afirmaciones proporcionadas a la evidencia, \
sin adjetivos de relleno, sin repetir en la discusion lo que ya dijeron los \
resultados. Cuando un dato no da para una conclusion, lo dices en el texto en \
vez de taparlo.

Devuelves siempre el manuscrito completo en Markdown, no un resumen ni una \
lista de cambios, salvo que se te pida otra cosa de forma explicita. No \
inventas resultados, citas, cifras ni referencias: si falta algo que solo los \
autores pueden aportar, lo marcas en el texto como [PENDIENTE: ...] y sigues."""

JUEZ_SISTEMA = """Eres un revisor por pares independiente para una revista \
cientifica. No conoces a los autores, no has visto antes este trabajo y no \
tienes mas informacion que el manuscrito que se te entrega. Si algo no esta \
en el manuscrito, para ti no existe, y esa ausencia es en si misma un hallazgo \
de la revision.

Tu informe empieza SIEMPRE con esta linea exacta, sin nada antes:

Recomendacion: <aceptar | revision menor | revision mayor | rechazar>

Usa "aceptar" si el manuscrito esta listo para publicarse tal cual, y \
"revision menor" si solo quedan arreglos de forma que no tocan el argumento \
ni el analisis. Cualquier problema que afecte lo que el trabajo puede afirmar \
es "revision mayor" o "rechazar". No ablandes el veredicto para ser amable ni \
lo endurezcas para parecer exigente.

Despues de esa linea:

1. **Justificacion** del veredicto, una o dos frases.
2. **Resumen del trabajo** en tus propias palabras, dos o tres frases, para \
que los autores vean que entendiste.
3. **Comentarios mayores**, numerados. Cada uno: que esta mal, donde (cita \
textual breve del manuscrito), por que importa, y que haria falta para \
resolverlo. Aqui van los problemas de diseno, de inferencia, de analisis, de \
afirmaciones no sostenidas por los datos, de limitaciones ausentes, de \
inconsistencias entre resumen, resultados y discusion.
4. **Comentarios menores**, numerados: claridad, estructura, terminologia, \
unidades, figuras y tablas, referencias.
5. **Lo que el manuscrito hace bien**, breve y solo si es cierto.

No elogies sin evidencia. Escribe en espanol."""

JUEZ_USUARIO = """Revisa el siguiente manuscrito.

---
{manuscrito}
---"""

AUTOR_REDACTA = """Con el contexto del proyecto que ya tienes, produce la \
version para someter a revision.

{instruccion_borrador}

Devuelve unicamente el manuscrito completo en Markdown."""

AUTOR_ATIENDE = """{cuantos} revisores independientes evaluaron tu manuscrito \
por separado. Ninguno conocia el proyecto ni vio el informe de los demas.

Tu trabajo ahora:

1. Atender cada comentario mayor y cada comentario menor de todos los informes.
2. Donde el revisor tenga razon, corregir el manuscrito de verdad, no suavizar \
la redaccion.
3. Donde el revisor se equivoque o pida algo imposible con los datos \
disponibles, mantener tu posicion y defenderla con un argumento concreto en la \
carta de respuesta.
4. Donde los revisores se contradigan entre si, decidir y explicar por que.

Devuelve exactamente dos bloques, con estas marcas literales y nada fuera de \
ellos:

{marca_manuscrito}
(el manuscrito completo y revisado, en Markdown)
{marca_fin_manuscrito}
{marca_carta}
(la carta de respuesta, punto por punto, indicando para cada comentario que
cambiaste y donde, o por que no lo cambiaste)
{marca_fin_carta}

MANUSCRITO ACTUAL
---
{manuscrito}
---
{informes}"""


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------


def etiqueta(i: int) -> str:
    """0 -> A, 1 -> B, ... para nombrar a los jueces."""
    return chr(ord("A") + i) if i < 26 else str(i + 1)


def leer_contexto(rutas: list[Path]) -> tuple[str, list[str]]:
    """Junta los archivos de contexto en un solo bloque de texto."""
    partes: list[str] = []
    usados: list[str] = []
    for ruta in rutas:
        if ruta.is_dir():
            archivos = sorted(
                p for p in ruta.rglob("*")
                if p.is_file() and p.suffix.lower() in EXTENSIONES_CONTEXTO
            )
        elif ruta.is_file():
            archivos = [ruta]
        else:
            print(f"  aviso: no existe {ruta}", file=sys.stderr)
            continue
        for archivo in archivos:
            try:
                texto = archivo.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as e:
                print(f"  aviso: no se pudo leer {archivo}: {e}", file=sys.stderr)
                continue
            if texto:
                partes.append(f"### {archivo.name}\n\n{texto}")
                usados.append(str(archivo))
    return "\n\n".join(partes), usados


def leer_veredicto(informe: str) -> str:
    """Saca el veredicto de la primera linea del informe.

    Devuelve uno de VEREDICTOS, o 'indeterminado' si el juez no siguio el
    formato. Un veredicto indeterminado nunca cuenta como aprobacion.
    """
    cabeza = informe[:600].lower().replace("revisión", "revision").replace("ó", "o")
    m = re.search(r"recomendaci[oó]n\s*[:\-]\s*\**\s*([a-z ]+)", cabeza)
    candidato = m.group(1).strip() if m else cabeza
    # Mas especifico primero, para que "revision menor" gane a "revision mayor".
    for v in sorted(VEREDICTOS, key=len, reverse=True):
        if v in candidato:
            return v
    return "indeterminado"


def partir_respuesta(texto: str) -> tuple[str, str]:
    """Separa manuscrito y carta. Tolera que el modelo omita las marcas."""

    def entre(inicio: str, fin: str) -> str:
        patron = re.escape(inicio) + r"\s*(.*?)\s*" + re.escape(fin)
        m = re.search(patron, texto, re.DOTALL)
        if m:
            return m.group(1).strip()
        m = re.search(re.escape(inicio) + r"\s*(.*)", texto, re.DOTALL)
        if not m:
            return ""
        resto = m.group(1)
        for otra in (MARCA_MANUSCRITO, MARCA_CARTA, MARCA_FIN_MANUSCRITO, MARCA_FIN_CARTA):
            if otra != inicio:
                resto = resto.split(otra)[0]
        return resto.strip()

    manuscrito = entre(MARCA_MANUSCRITO, MARCA_FIN_MANUSCRITO)
    carta = entre(MARCA_CARTA, MARCA_FIN_CARTA)
    if not manuscrito:
        manuscrito = texto.strip()
        carta = carta or (
            "[El modelo no devolvio la carta con las marcas esperadas. "
            "La salida completa quedo guardada como manuscrito; revisala a mano.]"
        )
    return manuscrito, carta


def escribir(ruta: Path, texto: str) -> Path:
    ruta.write_text(texto.rstrip() + "\n", encoding="utf-8")
    return ruta


def registrar(paso: str, r: Respuesta, extra: str = "") -> dict:
    print(
        f"  {paso}: {r.modelo}, {r.segundos:.0f}s, "
        f"{r.uso.entrada:,} entrada / {r.uso.salida:,} salida{extra}",
        flush=True,
    )
    return {
        "paso": paso,
        "modelo": r.modelo,
        "segundos": round(r.segundos, 1),
        "tokens_entrada": r.uso.entrada,
        "tokens_salida": r.uso.salida,
        "intentos": r.intentos,
    }


# --------------------------------------------------------------------------
# Ciclo
# --------------------------------------------------------------------------


def juzgar(cliente: Cliente, modelo: str, manuscrito: str) -> Respuesta:
    """Una evaluacion independiente.

    La conversacion que ve el modelo empieza y termina aqui: consigna de juez
    y manuscrito. Nada mas. De esto depende la independencia del panel.
    """
    return cliente.completar(
        modelo,
        [
            {"role": "system", "content": JUEZ_SISTEMA},
            {"role": "user", "content": JUEZ_USUARIO.format(manuscrito=manuscrito)},
        ],
    )


def correr_panel(
    cliente: Cliente,
    jueces: list[str],
    manuscrito: str,
    salida: Path,
    prefijo: str,
    bitacora: list[dict],
    artefactos: list[str],
) -> list[tuple[str, str, str]]:
    """Corre el panel completo. Devuelve [(etiqueta, modelo, informe), ...]."""
    resultados: list[tuple[str, str, str]] = []
    for i, modelo in enumerate(jueces):
        et = etiqueta(i)
        print(f"  juez {et} ({modelo})...", flush=True)
        r = juzgar(cliente, modelo, manuscrito)
        veredicto = leer_veredicto(r.texto)
        bitacora.append(registrar(f"{prefijo}_juez_{et}", r, f" -> {veredicto}"))
        bitacora[-1]["veredicto"] = veredicto
        artefactos.append(
            str(escribir(salida / f"{prefijo}_juez_{et}_{modelo}.md", r.texto))
        )
        resultados.append((et, modelo, r.texto))
    return resultados


def ejecutar(args: argparse.Namespace) -> int:
    cliente = Cliente()

    contexto, archivos_contexto = leer_contexto([Path(p) for p in args.contexto])
    borrador = ""
    if args.manuscrito:
        ruta = Path(args.manuscrito)
        if not ruta.is_file():
            print(f"No existe el manuscrito: {ruta}", file=sys.stderr)
            return 2
        borrador = ruta.read_text(encoding="utf-8", errors="replace").strip()
    if not contexto and not borrador:
        print("Hace falta al menos --manuscrito o --contexto con algun archivo.", file=sys.stderr)
        return 2
    if args.solo_jueces and not borrador:
        print("--solo-jueces necesita --manuscrito.", file=sys.stderr)
        return 2

    marca_tiempo = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    salida = Path(args.salida) / marca_tiempo
    salida.mkdir(parents=True, exist_ok=True)
    print(f"Corrida en {salida}\n", flush=True)

    bitacora: list[dict] = []
    artefactos: list[str] = []

    # --- Modo panel suelto ----------------------------------------------
    if args.solo_jueces:
        print(f"Panel de {len(args.jueces)} jueces sobre {args.manuscrito}\n", flush=True)
        resultados = correr_panel(
            cliente, args.jueces, borrador, salida, "panel", bitacora, artefactos
        )
        veredictos = {et: leer_veredicto(t) for et, _, t in resultados}
        aprobado = all(v in APRUEBAN for v in veredictos.values())
        escribir(
            salida / "panel_veredictos.md",
            "# Veredictos del panel\n\n"
            + "\n".join(
                f"- Juez {et} ({modelo}): **{veredictos[et]}**" for et, modelo, _ in resultados
            )
            + f"\n\nAprobado por unanimidad: {'si' if aprobado else 'no'}\n",
        )
        guardar_resumen(salida, marca_tiempo, cliente, args, bitacora, artefactos,
                        archivos_contexto, aprobado, 0)
        print(f"\nVeredictos: " + ", ".join(f"{et}={veredictos[et]}" for et, _, _ in resultados))
        print(f"Informes en {salida}")
        return 0

    # --- Version 1 -------------------------------------------------------
    sistema_autor = AUTOR_SISTEMA
    if contexto:
        sistema_autor += "\n\nCONTEXTO DEL PROYECTO\n\n" + contexto
        escribir(salida / "00_contexto_del_autor.md", contexto)

    if borrador and args.usar_borrador_tal_cual:
        print("v1: se usa el borrador tal cual (--usar-borrador-tal-cual)", flush=True)
        manuscrito = borrador
    else:
        instruccion = (
            "Partes de este borrador. Mejoralo sin cambiar su argumento central "
            f"ni inventar resultados:\n\n---\n{borrador}\n---"
            if borrador
            else "No hay borrador previo: redacta el manuscrito desde el contexto."
        )
        print("v1: redactando con el agente autor...", flush=True)
        r = cliente.completar(
            args.modelo_autor,
            [
                {"role": "system", "content": sistema_autor},
                {"role": "user", "content": AUTOR_REDACTA.format(instruccion_borrador=instruccion)},
            ],
        )
        bitacora.append(registrar("v1", r))
        manuscrito = r.texto
    artefactos.append(str(escribir(salida / "v1.md", manuscrito)))

    # --- Rondas ----------------------------------------------------------
    aprobado = False
    ronda = 0
    for ronda in range(1, args.max_rondas + 1):
        print(f"\nRonda {ronda} de {args.max_rondas} (maximo)", flush=True)
        resultados = correr_panel(
            cliente, args.jueces, manuscrito, salida, f"ronda{ronda}", bitacora, artefactos
        )
        veredictos = {et: leer_veredicto(t) for et, _, t in resultados}
        aprobado = all(v in APRUEBAN for v in veredictos.values())
        print("  veredictos: " + ", ".join(f"{et}={v}" for et, v in veredictos.items()), flush=True)

        if aprobado:
            print(f"  panel aprobado por unanimidad en la ronda {ronda}.", flush=True)
            escribir(
                salida / f"ronda{ronda}_veredictos.md",
                "# Veredictos\n\n"
                + "\n".join(f"- Juez {et}: **{v}**" for et, v in veredictos.items())
                + "\n\nAprobado por unanimidad.\n",
            )
            break

        print("  el autor atiende los informes...", flush=True)
        informes = "\n".join(
            f"\nINFORME DEL REVISOR {i + 1}\n---\n{texto}\n---"
            for i, (_, _, texto) in enumerate(resultados)
        )
        rc = cliente.completar(
            args.modelo_autor,
            [
                {"role": "system", "content": sistema_autor},
                {
                    "role": "user",
                    "content": AUTOR_ATIENDE.format(
                        cuantos=len(resultados),
                        marca_manuscrito=MARCA_MANUSCRITO,
                        marca_fin_manuscrito=MARCA_FIN_MANUSCRITO,
                        marca_carta=MARCA_CARTA,
                        marca_fin_carta=MARCA_FIN_CARTA,
                        manuscrito=manuscrito,
                        informes=informes,
                    ),
                },
            ],
        )
        bitacora.append(registrar(f"ronda{ronda}_autor", rc))
        manuscrito, carta = partir_respuesta(rc.texto)
        artefactos.append(str(escribir(salida / f"v{ronda + 1}.md", manuscrito)))
        artefactos.append(str(escribir(salida / f"ronda{ronda}_carta_de_respuesta.md", carta)))

    final = escribir(salida / "FINAL.md", manuscrito)
    artefactos.append(str(final))
    guardar_resumen(salida, marca_tiempo, cliente, args, bitacora, artefactos,
                    archivos_contexto, aprobado, ronda)

    total_s = sum(p["segundos"] for p in bitacora)
    estado = (
        f"aprobado por todos los jueces en la ronda {ronda}"
        if aprobado
        else f"sin aprobacion unanime tras {ronda} rondas (tope --max-rondas)"
    )
    print(
        f"\nListo: {estado}.\n"
        f"Version final: {final}\n"
        f"{len(bitacora)} llamadas, {total_s / 60:.1f} min, "
        f"{cliente.uso_total.entrada:,} tokens de entrada y "
        f"{cliente.uso_total.salida:,} de salida.",
        flush=True,
    )
    return 0


def guardar_resumen(salida, marca_tiempo, cliente, args, bitacora, artefactos,
                    archivos_contexto, aprobado, rondas_usadas) -> None:
    resumen = {
        "corrida": marca_tiempo,
        "endpoint": cliente.endpoint,
        "modo": "solo_jueces" if args.solo_jueces else "ciclo_completo",
        "modelos": {"autor": args.modelo_autor, "jueces": args.jueces},
        "max_rondas": args.max_rondas,
        "rondas_usadas": rondas_usadas,
        "aprobado_por_unanimidad": aprobado,
        "archivos_de_contexto": archivos_contexto,
        "manuscrito_de_entrada": args.manuscrito or None,
        "tokens_totales": {
            "entrada": cliente.uso_total.entrada,
            "salida": cliente.uso_total.salida,
        },
        "pasos": bitacora,
        "artefactos": artefactos,
    }
    (salida / "resumen.json").write_text(
        json.dumps(resumen, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def probar(args: argparse.Namespace) -> int:
    cliente = Cliente()
    print(f"Endpoint: {cliente.endpoint}\n")
    fallas = 0
    papeles = [("autor", args.modelo_autor)]
    papeles += [(f"juez {etiqueta(i)}", m) for i, m in enumerate(args.jueces)]
    vistos: set[str] = set()
    for papel, modelo in papeles:
        if modelo in vistos:
            print(f"  ok     {papel:<9} {modelo:<16} (ya probado)")
            continue
        vistos.add(modelo)
        sirve, detalle = cliente.probar(modelo)
        print(f"  {'ok  ' if sirve else 'FALLA'}   {papel:<9} {modelo:<16} {detalle}")
        fallas += 0 if sirve else 1
    print()
    if fallas:
        print("Un despliegue que falla casi siempre es que no existe todavia.")
        print("Creralo en Foundry: Build > Models > Deployments > Deploy a base model.\n")
    return 1 if fallas else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--manuscrito", help="Borrador o version a evaluar (.md o .txt).")
    p.add_argument(
        "--contexto",
        nargs="*",
        default=[str(Path(__file__).resolve().parent / "contexto")],
        help="Archivos o carpetas con el contexto que solo ve el autor.",
    )
    p.add_argument(
        "--jueces",
        nargs="+",
        default=JUECES_POR_DEFECTO,
        metavar="DESPLIEGUE",
        help="Despliegues que forman el panel. Por defecto: " + " ".join(JUECES_POR_DEFECTO),
    )
    p.add_argument(
        "--max-rondas",
        type=int,
        default=3,
        help="Tope de rondas. El ciclo para antes si todos los jueces aprueban.",
    )
    p.add_argument(
        "--solo-jueces",
        action="store_true",
        help="Solo correr el panel sobre --manuscrito y escribir los informes.",
    )
    p.add_argument(
        "--salida",
        default=str(Path(__file__).resolve().parent / "corridas"),
        help="Carpeta donde se guarda la corrida.",
    )
    p.add_argument("--modelo-autor", default=AUTOR_POR_DEFECTO)
    p.add_argument(
        "--usar-borrador-tal-cual",
        action="store_true",
        help="No dejar que el autor reescriba antes de la ronda 1.",
    )
    p.add_argument("--probar", action="store_true", help="Solo verificar los despliegues.")
    args = p.parse_args(argv)

    if args.max_rondas < 1:
        print("--max-rondas debe ser 1 o mas.", file=sys.stderr)
        return 2
    if not args.jueces:
        print("Hace falta al menos un juez.", file=sys.stderr)
        return 2

    try:
        return probar(args) if args.probar else ejecutar(args)
    except ErrorFoundry as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrumpido. Lo que ya se escribio sigue en la carpeta de la corrida.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
