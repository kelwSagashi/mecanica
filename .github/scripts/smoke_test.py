"""Teste rápido da extensão instalada (roda dentro do Blender, com a extensão já instalada e ativada).

Uso:
    blender -b --python-exit-code 1 --python .github/scripts/smoke_test.py
"""
import re

import bpy

ACCENT = re.compile(r"[ãõçáéíóúâêô]", re.I)
PACKAGE = next(k for k in bpy.context.preferences.addons.keys() if k.endswith("mecanica_blender"))

# o pygears tem de vir do wheel, e não de dentro do addon
import pygears.involute_tooth as involute  # noqa: E402
print("addon:", PACKAGE, "| pygears:", involute.__file__)
assert "site-packages" in involute.__file__, involute.__file__

# cria cada tipo de peça e o exemplo
bpy.ops.mech.demo()
for item in bpy.ops.mech.add_part.get_rna_type().properties["kind"].enum_items:
    before = len(bpy.data.objects)
    assert bpy.ops.mech.add_part(kind=item.identifier) == {"FINISHED"}, item.identifier
    assert len(bpy.data.objects) > before, item.identifier
for op in ("add_drum", "add_stopper", "add_shift_shaft", "add_fork", "add_wheel", "add_camshaft", "add_valve", "add_spring"):
    if op == "add_stopper":
        drum = next(o for o in bpy.data.objects if o.mech.gen_kind == "DRUM")
        bpy.context.view_layer.objects.active = drum
        drum.select_set(True)
    assert getattr(bpy.ops.mech, op)() == {"FINISHED"}, op
bpy.context.scene.mech.enabled = True
for frame in (1, 5, 10):
    bpy.context.scene.frame_set(frame)
broken = [o.name for o in bpy.data.objects if o.get("mech_gen_error")]
assert not broken, broken

# textos: inglês por padrão, português pela tradução do Blender
texts = set()
for base in (bpy.types.Operator, bpy.types.PropertyGroup, bpy.types.Menu, bpy.types.Panel):
    for cls in base.__subclasses__():
        if not cls.__module__.startswith(PACKAGE):
            continue
        texts.update((getattr(cls, "bl_label", ""), cls.bl_rna.description if issubclass(cls, bpy.types.Operator) else ""))
        for p in cls.bl_rna.properties:
            texts.update((p.name, p.description))
            if p.type == "ENUM":
                texts.update(t for e in p.enum_items for t in (e.name, e.description))
foreign = sorted(t for t in texts if ACCENT.search(t))
assert not foreign, foreign
view = bpy.context.preferences.view
view.language = "pt_BR"
view.use_translate_interface = view.use_translate_tooltips = True
assert bpy.app.translations.pgettext_iface("Connecting Rod") == "Biela"
assert bpy.app.translations.pgettext_iface("Pulley", "Operator") == "Polia"
view.language = "en_US"

bpy.ops.preferences.addon_disable(module=PACKAGE)
bpy.ops.preferences.addon_enable(module=PACKAGE)
assert PACKAGE in bpy.context.preferences.addons
print("OK:", len(texts), "textos,", len(bpy.data.objects), "objetos")
