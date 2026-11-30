#!/usr/bin/env python3
"""Configuracion en un solo paso: guarda la llave y comprueba que todo responde.

    python3 revision_manuscrito/configurar.py

Pide la llave de la API sin mostrarla en pantalla, la guarda en el .env de la
raiz del repositorio y enseguida llama a cada despliegue para confirmar que
funciona. Si ya hay una llave guardada, solo verifica; para reemplazarla:

    python3 revision_manuscrito/configurar.py --cambiar-llave
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import ciclo_revision as ciclo  # noqa: E402
from foundry import RAIZ, Cliente, ErrorFoundry, cargar_dotenv  # noqa: E402

ENV = RAIZ / ".env"
CLAVE = "AZURE_FOUNDRY_API_KEY"


def guardar_llave(llave: str) -> None:
    """Escribe o reemplaza la llave en .env, dejando el resto del archivo igual."""
    lineas = (
        ENV.read_text(encoding="utf-8", errors="replace").splitlines()
        if ENV.is_file()
        else []
    )
    salida = [ln for ln in lineas if not ln.strip().startswith(f"{CLAVE}=")]
    while salida and not salida[-1].strip():
        salida.pop()
    salida += ["", "# Llave del recurso de Foundry mf-mz-mindtrack-resource.", f"{CLAVE}={llave}"]
    ENV.write_text("\n".join(salida) + "\n", encoding="utf-8")
    try:
        ENV.chmod(0o600)
    except OSError:
        pass  # En NTFS los permisos POSIX no aplican; no es un error.


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cambiar-llave", action="store_true", help="Reemplazar la llave guardada.")
    p.add_argument("--jueces", nargs="+", default=ciclo.JUECES_POR_DEFECTO)
    p.add_argument("--modelo-autor", default=ciclo.AUTOR_POR_DEFECTO)
    args = p.parse_args(argv)

    cargar_dotenv()
    hay_llave = bool(os.environ.get(CLAVE))

    if args.cambiar_llave or not hay_llave:
        print("\nLlave de la API del proyecto en Foundry.")
        print("Esta en la pagina de inicio del proyecto, campo 'API key', con su")
        print("boton de copiar. No se vera mientras la pegas: eso es normal.\n")
        try:
            llave = getpass.getpass("Pega la llave y presiona Enter: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelado.")
            return 130
        if not llave:
            print("No se recibio ninguna llave.", file=sys.stderr)
            return 2
        if len(llave) < 20:
            print("Eso no parece una llave: es demasiado corta.", file=sys.stderr)
            return 2
        guardar_llave(llave)
        os.environ[CLAVE] = llave
        print(f"\nGuardada en {ENV} (ese archivo ya esta en .gitignore).")
    else:
        print(f"\nYa hay una llave en {ENV}. Para cambiarla: --cambiar-llave")

    print("\nProbando los despliegues...\n")
    try:
        cliente = Cliente()
    except ErrorFoundry as e:
        print(e, file=sys.stderr)
        return 1

    faltan: list[str] = []
    vistos: set[str] = set()
    papeles = [("autor", args.modelo_autor)]
    papeles += [(f"juez {ciclo.etiqueta(i)}", m) for i, m in enumerate(args.jueces)]
    for papel, modelo in papeles:
        if modelo in vistos:
            print(f"  ok      {papel:<9} {modelo:<16} (ya probado)")
            continue
        vistos.add(modelo)
        sirve, detalle = cliente.probar(modelo)
        print(f"  {'ok  ' if sirve else 'FALLA'}    {papel:<9} {modelo:<16} {detalle}")
        if not sirve:
            faltan.append(modelo)

    if faltan:
        print(
            "\nNo respondieron: " + ", ".join(faltan) + "\n"
            "Casi siempre es que el despliegue no existe todavia. Creralo en\n"
            "Foundry: Build > Models > Deployments > Deploy a base model, busca\n"
            "el modelo por su nombre y deja las opciones por defecto (Global\n"
            "Standard). Un despliegue no cuesta nada mientras no se use.\n"
        )
        return 1

    print(
        "\nTodo listo. Siguiente paso:\n\n"
        "  python3 revision_manuscrito/ciclo_revision.py --manuscrito TU_BORRADOR.md\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
