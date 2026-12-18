bl_info = {
    "name": "Mecânica Automática (Engrenagens e Mecanismos)",
    "author": "Claude",
    "version": (1, 22, 0),
    "blender": (3, 4, 0),
    "location": "Vista 3D > Adicionar (Shift+A) > Mecânica  e  Barra lateral (N) > Mecânica",
    "description": "Automatiza o movimento de peças mecânicas: engrenagens, eixos, cremalheiras, "
                   "virabrequim, pistões, bielas, comando de válvulas, rolamentos, correntes, correias, câmbio, "
                   "rodas e pneus, peças presas e peças que se empurram por contato",
    "doc_url": "",
    "warning": "",
    "category": "Animation",
}

import sys

# Ao reinstalar/atualizar o addon com o Blender aberto, os submódulos da versão anterior
# continuam em memória. Remove-os para que a versão nova seja carregada por inteiro.
for _name in [n for n in list(sys.modules) if n.startswith(__name__ + ".")]:
    del sys.modules[_name]

import bpy

from . import (properties, solver, loops, generate, springs, operators, operators_engine, operators_position, operators_add,
               operators_loops, operators_library, operators_clutch, operators_shift, operators_vehicle, preview, ui)

_modules = (properties, operators, operators_engine, operators_position, operators_add, operators_loops, operators_library, operators_clutch, operators_shift, operators_vehicle, preview, ui)


def register():
    for m in _modules:
        m.register()
    solver.register()
    loops.register()
    generate.register()
    springs.register()


def unregister():
    springs.unregister()
    generate.unregister()
    loops.unregister()
    solver.unregister()
    for m in reversed(_modules):
        m.unregister()


if __name__ == "__main__":
    register()
