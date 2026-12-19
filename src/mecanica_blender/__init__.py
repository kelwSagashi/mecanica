bl_info = {
    "name": "Mecânica Automática (Gears and Mechanisms)",
    "author": "Claude",
    "version": (1, 22, 0),
    "blender": (3, 4, 0),
    "location": "3D View > Add (Shift+A) > Mechanics  and  Sidebar (N) > Mechanics",
    "description": "Automates the motion of mechanical parts: gears, shafts, racks, crankshafts, pistons, connecting rods, valvetrains, bearings, chains, belts, gearboxes, wheels and tires, attached parts and parts that push each other by contact",
    "doc_url": "",
    "warning": "",
    "category": "Animation",
}

from . import (i18n, properties, solver, loops, generate, springs, operators, operators_engine, operators_position, operators_add,
               operators_loops, operators_library, operators_clutch, operators_shift, operators_vehicle, preview, ui)

_modules = (properties, operators, operators_engine, operators_position, operators_add, operators_loops, operators_library, operators_clutch, operators_shift, operators_vehicle, preview, ui)


def register():
    i18n.register()
    for m in _modules:
        m.register()
    solver.register()
    loops.register()
    springs.register()


def unregister():
    springs.unregister()
    loops.unregister()
    solver.unregister()
    for m in reversed(_modules):
        m.unregister()
    i18n.unregister()


if __name__ == "__main__":
    register()
