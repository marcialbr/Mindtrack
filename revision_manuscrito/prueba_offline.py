#!/usr/bin/env python3
"""Prueba del ciclo sin tocar la red ni gastar tokens.

Sustituye la llamada al modelo por una funcion falsa y verifica lo que
importa:

- que los jueces sean de verdad independientes: en su llamada no aparece el
  contexto del proyecto, ni el informe de otro juez, ni su propio informe
  anterior, ni la carta de respuesta, ni hay historial de conversacion;
- que el ciclo se detenga solo en cuanto todos los jueces aprueban;
- que funcione con cualquier numero de jueces;
- que se lean bien los veredictos, incluso mal formateados;
- que queden todos los artefactos y que el manuscrito no se mezcle con la
  carta de respuesta.

    python3 revision_manuscrito/prueba_offline.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import foundry  # noqa: E402
import ciclo_revision as ciclo  # noqa: E402

SECRETO = "DATO-SOLO-DEL-AUTOR-884213"
HUELLA = {"juez-A": "HUELLA-A-001", "juez-B": "HUELLA-B-002", "juez-C": "HUELLA-C-003"}

llamadas: list[dict] = []
ronda_actual = {"n": 0}
fallas: list[str] = []


def revisa(condicion: bool, mensaje: str) -> None:
    if not condicion:
        fallas.append(mensaje)


def completar_falso(self, modelo, mensajes, max_tokens_salida=None):
    texto = "\n".join(m["content"] for m in mensajes)
    llamadas.append({"modelo": modelo, "mensajes": mensajes, "texto": texto})

    if ciclo.JUEZ_SISTEMA[:60] in texto:
        # Ronda 1 rechaza, ronda 2 aprueba: el ciclo debe parar en la 2.
        veredicto = "revision mayor" if ronda_actual["n"] == 0 else "revision menor"
        if texto.count(ciclo.JUEZ_SISTEMA[:60]) and modelo == "juez-A":
            ronda_actual["n"] += 0  # el contador lo mueve el autor
        cuerpo = (
            f"Recomendacion: {veredicto}\n\n{HUELLA.get(modelo, '?')}\n\n"
            "1. Falta el tamano de muestra."
        )
    elif ciclo.MARCA_MANUSCRITO in texto:
        ronda_actual["n"] += 1  # paso una ronda completa con revision del autor
        cuerpo = (
            f"{ciclo.MARCA_MANUSCRITO}\n# Manuscrito revisado\n\nTexto atendido.\n"
            f"{ciclo.MARCA_FIN_MANUSCRITO}\n"
            f"{ciclo.MARCA_CARTA}\nR1.1 Corregido en Metodos.\n{ciclo.MARCA_FIN_CARTA}"
        )
    else:
        cuerpo = "# Manuscrito v1\n\nPrimera version del autor."

    self.uso_total = self.uso_total + foundry.Uso(10, 20)
    return foundry.Respuesta(texto=cuerpo, modelo=modelo, uso=foundry.Uso(10, 20), segundos=0.01)


def probar_veredictos() -> None:
    casos = [
        ("Recomendacion: aceptar\n\nTodo bien.", "aceptar"),
        ("Recomendación: revisión menor\n...", "revision menor"),
        ("**Recomendacion:** revision mayor", "revision mayor"),
        ("Recomendacion: rechazar", "rechazar"),
        ("No puse la linea de recomendacion.", "indeterminado"),
        ("Recomendacion: revision menor, casi aceptar", "revision menor"),
    ]
    for texto, esperado in casos:
        obtenido = ciclo.leer_veredicto(texto)
        revisa(obtenido == esperado, f"veredicto: {texto[:40]!r} dio {obtenido!r}, se esperaba {esperado!r}")


def probar_ciclo(tmp: Path) -> None:
    (tmp / "contexto").mkdir()
    (tmp / "contexto" / "proyecto.md").write_text(
        f"El proyecto mide X con Y. {SECRETO}", encoding="utf-8"
    )
    (tmp / "borrador.md").write_text("# Borrador\n\nTexto inicial.", encoding="utf-8")

    codigo = ciclo.main([
        "--manuscrito", str(tmp / "borrador.md"),
        "--contexto", str(tmp / "contexto"),
        "--max-rondas", "5",
        "--salida", str(tmp / "corridas"),
        "--modelo-autor", "modelo-autor",
        "--jueces", "juez-A", "juez-B", "juez-C",
    ])
    revisa(codigo == 0, f"el ciclo devolvio codigo {codigo}")

    corrida = next((tmp / "corridas").iterdir())
    for nombre in [
        "00_contexto_del_autor.md", "v1.md", "v2.md", "FINAL.md",
        "ronda1_juez_A_juez-A.md", "ronda1_juez_B_juez-B.md", "ronda1_juez_C_juez-C.md",
        "ronda1_carta_de_respuesta.md",
        "ronda2_juez_A_juez-A.md", "ronda2_juez_C_juez-C.md",
        "ronda2_veredictos.md", "resumen.json",
    ]:
        revisa((corrida / nombre).is_file(), f"falta el artefacto {nombre}")

    # Paro solo al aprobar: no debe haber v3 ni carta de la ronda 2.
    revisa(not (corrida / "v3.md").exists(), "siguio despues de la aprobacion (hay v3.md)")
    revisa(
        not (corrida / "ronda2_carta_de_respuesta.md").exists(),
        "el autor trabajo de mas tras la aprobacion",
    )

    resumen = json.loads((corrida / "resumen.json").read_text(encoding="utf-8"))
    revisa(resumen["aprobado_por_unanimidad"] is True, "no registro la aprobacion unanime")
    revisa(resumen["rondas_usadas"] == 2, f"rondas_usadas={resumen['rondas_usadas']}, se esperaba 2")
    revisa(len(resumen["modelos"]["jueces"]) == 3, "no quedaron los tres jueces en el resumen")

    # --- independencia de los jueces ------------------------------------
    informes = [c for c in llamadas if ciclo.JUEZ_SISTEMA[:60] in c["texto"]]
    revisa(len(informes) == 6, f"se esperaban 6 evaluaciones (3 jueces x 2 rondas), hubo {len(informes)}")
    for i, c in enumerate(informes, 1):
        revisa(SECRETO not in c["texto"], f"evaluacion {i}: recibio el contexto del proyecto")
        revisa(len(c["mensajes"]) == 2, f"evaluacion {i}: la conversacion traia historial")
        revisa(
            not any(h in c["texto"] for h in HUELLA.values()),
            f"evaluacion {i}: vio un informe previo, propio o ajeno",
        )
        revisa("carta de respuesta" not in c["texto"].lower(), f"evaluacion {i}: vio la carta")
        revisa(
            ciclo.MARCA_MANUSCRITO not in c["texto"],
            f"evaluacion {i}: le llegaron las marcas internas del autor",
        )

    # --- el autor si debe tener el contexto ------------------------------
    del_autor = [c for c in llamadas if c["modelo"] == "modelo-autor"]
    revisa(len(del_autor) == 2, f"se esperaban 2 llamadas del autor, hubo {len(del_autor)}")
    for i, c in enumerate(del_autor, 1):
        revisa(SECRETO in c["texto"], f"llamada {i} del autor: le falto el contexto")

    # --- separacion de manuscrito y carta --------------------------------
    final = (corrida / "FINAL.md").read_text(encoding="utf-8")
    carta = (corrida / "ronda1_carta_de_respuesta.md").read_text(encoding="utf-8")
    revisa(ciclo.MARCA_MANUSCRITO not in final and "R1.1" not in final,
           "FINAL.md quedo contaminado con marcas o con la carta")
    revisa("R1.1" in carta, "la carta de respuesta no se separo bien")


def probar_solo_jueces(tmp: Path) -> None:
    (tmp / "v3.md").write_text("# Version 3\n\nTexto.", encoding="utf-8")
    antes = len(llamadas)
    codigo = ciclo.main([
        "--manuscrito", str(tmp / "v3.md"),
        "--solo-jueces",
        "--salida", str(tmp / "panel"),
        "--jueces", "juez-A", "juez-B",
    ])
    revisa(codigo == 0, f"--solo-jueces devolvio codigo {codigo}")
    revisa(len(llamadas) - antes == 2, "--solo-jueces hizo mas llamadas que los jueces")
    corrida = next((tmp / "panel").iterdir())
    for nombre in ["panel_juez_A_juez-A.md", "panel_juez_B_juez-B.md",
                   "panel_veredictos.md", "resumen.json"]:
        revisa((corrida / nombre).is_file(), f"--solo-jueces: falta {nombre}")
    revisa(not (corrida / "FINAL.md").exists(), "--solo-jueces no deberia escribir FINAL.md")


def main() -> int:
    foundry.Cliente.completar = completar_falso
    foundry.Cliente.__post_init__ = lambda self: setattr(self, "endpoint", "falso") or None

    probar_veredictos()
    with tempfile.TemporaryDirectory() as t:
        probar_ciclo(Path(t))
        ronda_actual["n"] = 9  # el panel suelto no depende de la ronda
        probar_solo_jueces(Path(t))

    print()
    if fallas:
        for f in fallas:
            print(f"  FALLA: {f}")
        print(f"\n{len(fallas)} fallas.")
        return 1
    print("  Todo bien: jueces independientes, paro al aprobar, panel de N jueces,")
    print("  veredictos bien leidos, artefactos completos y carta separada.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
