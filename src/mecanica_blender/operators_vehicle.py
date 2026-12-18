"""Criar pneus, aros, rodas completas, eixo de comando e válvula avulsos."""
import math

import bpy
from bpy.props import EnumProperty
from mathutils import Matrix

from . import generate, solver
from .operators import new_link
from .wheels import INCH, TIRE_PRESETS

# roda completa: (rótulo, medida do pneu, desenho, valores do aro)
WHEEL_PRESETS = {
    'MOTO150_F': ("Moto 150 dianteira (80/100-18, raiada, tambor)", 'M80_100_18', 'MOTO_TRAIL',
                  dict(rm_kind='MOTO', rm_w=1.6 * INCH, rm_flange_h=0.011, rm_thick=0.0025, rm_well=0.009,
                       rm_style='WIRE', rm_spokes=36, rm_spoke_w=0.0035, rm_cross=3, rm_offset=0.0,
                       rm_hub_r=0.026, rm_hub_w=0.10, rm_bore=0.006, rm_lugs=0, rm_drum=True,
                       rm_drum_side='NEG', rm_drum_r=0.062, rm_drum_w=0.032, rm_drum_fins=3)),
    'MOTO150_R': ("Moto 150 traseira (90/90-18, raiada, tambor)", 'M90_90_18', 'MOTO_TRAIL',
                  dict(rm_kind='MOTO', rm_w=1.85 * INCH, rm_flange_h=0.011, rm_thick=0.0025, rm_well=0.009,
                       rm_style='WIRE', rm_spokes=36, rm_spoke_w=0.0038, rm_cross=3, rm_offset=0.0,
                       rm_hub_r=0.028, rm_hub_w=0.12, rm_bore=0.0075, rm_lugs=0, rm_drum=True,
                       rm_drum_side='POS', rm_drum_r=0.07, rm_drum_w=0.038, rm_drum_fins=4)),
    'MOTO_SPORT_F': ("Moto esportiva dianteira (120/70 R17, liga, disco)", 'M120_70_17', 'MOTO_SPORT',
                     dict(rm_kind='MOTO', rm_w=3.5 * INCH, rm_flange_h=0.0125, rm_thick=0.003, rm_well=0.012,
                          rm_style='CAST', rm_spokes=5, rm_spoke_w=0.032, rm_spoke_t=0.012, rm_spoke_curve=0.35,
                          rm_split=True, rm_offset=0.0, rm_hub_r=0.035, rm_hub_w=0.09, rm_bore=0.0125,
                          rm_lugs=0, rm_disc=True, rm_disc_side='POS', rm_disc_r=0.15, rm_disc_t=0.005,
                          rm_disc_holes=24)),
    'MOTO_SPORT_R': ("Moto esportiva traseira (180/55 R17, liga, disco)", 'M180_55_17', 'MOTO_SPORT',
                     dict(rm_kind='MOTO', rm_w=5.5 * INCH, rm_flange_h=0.0125, rm_thick=0.003, rm_well=0.014,
                          rm_style='CAST', rm_spokes=5, rm_spoke_w=0.038, rm_spoke_t=0.014, rm_spoke_curve=0.35,
                          rm_split=True, rm_offset=0.0, rm_hub_r=0.045, rm_hub_w=0.12, rm_bore=0.0125,
                          rm_lugs=0, rm_disc=True, rm_disc_side='NEG', rm_disc_r=0.11, rm_disc_t=0.005,
                          rm_disc_holes=16)),
    'CAR15': ("Carro aro 15 (185/65 R15, liga 5 raios, 4×100)", 'C185_65_15', 'BLOCK',
              dict(rm_kind='CAR', rm_w=6.0 * INCH, rm_style='CAST', rm_spokes=5, rm_spoke_w=0.05, rm_spoke_t=0.018,
                   rm_offset=0.038, rm_hub_r=0.07, rm_hub_w=0.016, rm_bore=0.0281, rm_lugs=4, rm_pcd=0.100)),
    'CAR17': ("Carro aro 17 (225/45 R17, liga 5 raios em Y, 5×112)", 'C225_45_17', 'DIRECTIONAL',
              dict(rm_kind='CAR', rm_w=7.5 * INCH, rm_style='CAST', rm_spokes=5, rm_spoke_w=0.05, rm_spoke_t=0.02,
                   rm_split=True, rm_spoke_curve=0.0, rm_offset=0.045, rm_hub_r=0.075, rm_hub_w=0.018,
                   rm_bore=0.0286, rm_lugs=5, rm_pcd=0.112)),
    'STEEL13': ("Carro aro 13 (175/70 R13, roda de aço)", 'C175_70_13', 'BLOCK',
                dict(rm_kind='CAR', rm_w=5.0 * INCH, rm_style='DISC', rm_spokes=8, rm_spoke_t=0.004,
                     rm_offset=0.035, rm_hub_r=0.065, rm_hub_w=0.008, rm_bore=0.028, rm_lugs=4, rm_pcd=0.100)),
    'SUV16': ("Caminhonete aro 16 (265/70 R16, cravos, 6×139,7)", 'C265_70_16', 'OFFROAD',
              dict(rm_kind='CAR', rm_w=7.0 * INCH, rm_style='CAST', rm_spokes=6, rm_spoke_w=0.06, rm_spoke_t=0.022,
                   rm_offset=0.02, rm_hub_r=0.09, rm_hub_w=0.02, rm_bore=0.055, rm_lugs=6, rm_pcd=0.1397,
                   rm_lug_r=0.0075)),
}


def _make(context, kind, values, matrix, name):
    me = bpy.data.meshes.new(name)
    me[generate.GEN_FLAG] = True
    obj = bpy.data.objects.new(name, me)
    context.collection.objects.link(obj)
    m = obj.mech
    generate._busy.add(obj.name)
    try:
        m.gen_kind = kind
        m.axis = 'Z'
        m.axis_space = 'LOCAL'
        for k, v in values.items():
            setattr(m, k, v)
    finally:
        generate._busy.discard(obj.name)
    generate.regenerate(obj, force=True)
    obj.matrix_world = matrix
    context.view_layer.update()
    m.role = 'ROTOR' if kind != 'VALVE' else 'SLIDER'
    solver.capture_rest(obj)
    return obj


def tire_values(preset, pattern=None):
    v = TIRE_PRESETS[preset]
    moto = v[1] == 'MOTO'
    W = v[2] / 1000.0
    d = dict(ty_kind=v[1], ty_width=W, ty_aspect=float(v[3]), ty_rim_d=v[4] * INCH,
             ty_crown=0.85 if moto else 0.15, ty_wall=0.006 if moto else 0.011,
             ty_depth=0.004 if moto else 0.007, ty_groove_w=W * (0.06 if moto else 0.045),
             ty_grooves=0 if moto else (4 if W > 0.22 else 3), ty_pitches=48 if moto else 64)
    if pattern:
        d["ty_pattern"] = pattern
        if pattern == 'OFFROAD':
            d.update(ty_depth=0.012, ty_wall=0.016, ty_pitches=36)
        if pattern == 'MOTO_TRAIL':
            d.update(ty_depth=0.006, ty_wall=0.008, ty_pitches=36)
    return d


def _cursor_matrix(context, stand=True):
    cur = context.scene.cursor
    M = Matrix.Translation(cur.location) @ cur.rotation_euler.to_matrix().to_4x4()
    if stand:
        M = M @ Matrix.Rotation(math.pi / 2, 4, 'Y')      # roda em pé, eixo ao longo de X
    return M


def _select(context, objs, active):
    for o in context.selected_objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    context.view_layer.objects.active = active


class MECH_OT_add_wheel(bpy.types.Operator):
    """Roda completa: aro (com cubo, raios e freio) + pneu montado, já ligados (giram juntos)"""
    bl_idname = "mech.add_wheel"
    bl_label = "Roda com pneu"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Roda", items=[(k, v[0], "") for k, v in WHEEL_PRESETS.items()], default='MOTO150_F')

    def execute(self, context):
        label, tp, pat, rim = WHEEL_PRESETS[self.preset]
        M = _cursor_matrix(context)
        tv = tire_values(tp, pat)
        rv = dict(rim)
        rv["rm_d"] = tv["ty_rim_d"]
        r = _make(context, 'RIM', rv, M, "Aro")
        tv["ty_bead_w"] = rv["rm_w"] * 0.98
        t = _make(context, 'TIRE', tv, M, "Pneu")
        t.mech.ty_preset = tp
        l = new_link(context.scene, 'COAXIAL', r, t)
        l.name = "Pneu no aro"
        _select(context, [r, t], r)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_tire(bpy.types.Operator):
    """Pneu com medida comercial (carro ou moto) e desenho da banda personalizável"""
    bl_idname = "mech.add_tire"
    bl_label = "Pneu"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Medida", items=[(k, v[0], "") for k, v in TIRE_PRESETS.items()], default='C205_55_16')

    def execute(self, context):
        tv = tire_values(self.preset)
        t = _make(context, 'TIRE', tv, _cursor_matrix(context), "Pneu")
        t.mech.ty_preset = self.preset
        _select(context, [t], t)
        return {'FINISHED'}


class MECH_OT_add_rim(bpy.types.Operator):
    """Aro/roda: liga, raiada ou de aço, com cubo e freio"""
    bl_idname = "mech.add_rim"
    bl_label = "Aro (roda)"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Estilo", items=[(k, v[0], "") for k, v in WHEEL_PRESETS.items()], default='CAR15')

    def execute(self, context):
        label, tp, pat, rim = WHEEL_PRESETS[self.preset]
        rv = dict(rim)
        rv["rm_d"] = TIRE_PRESETS[tp][4] * INCH
        r = _make(context, 'RIM', rv, _cursor_matrix(context), "Aro")
        _select(context, [r], r)
        return {'FINISHED'}


class MECH_OT_tire_fit_rim(bpy.types.Operator):
    """Ajusta o pneu ativo ao aro selecionado: mesmo diâmetro, talão na tala do aro, mesma posição, e liga os dois"""
    bl_idname = "mech.tire_fit_rim"
    bl_label = "Montar pneu no aro"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        sel = context.selected_objects
        return any(o.mech.gen_kind == 'TIRE' for o in sel) and any(o.mech.gen_kind == 'RIM' for o in sel)

    def execute(self, context):
        t = [o for o in context.selected_objects if o.mech.gen_kind == 'TIRE'][0]
        r = [o for o in context.selected_objects if o.mech.gen_kind == 'RIM'][0]
        tm, rm = t.mech, r.mech
        tm.ty_preset = 'CUSTOM'
        generate._busy.add(t.name)
        try:
            tm.ty_rim_d = rm.rm_d
            tm.ty_bead_w = rm.rm_w * 0.98
        finally:
            generate._busy.discard(t.name)
        generate.regenerate(t)
        t.matrix_world = r.matrix_world.copy()
        context.view_layer.update()
        solver.capture_rest(t)
        have = [l for l in context.scene.mech.links if {l.source, l.target} == {r, t}]
        if not have:
            l = new_link(context.scene, 'COAXIAL', r, t)
            l.name = "Pneu no aro"
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_camshaft(bpy.types.Operator):
    """Eixo de comando avulso (2 ressaltos de exemplo). Ligue às válvulas com a conexão 'Came → válvula'"""
    bl_idname = "mech.add_camshaft"
    bl_label = "Eixo de comando"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        cur = context.scene.cursor
        o = _make(context, 'CAMSHAFT', {}, Matrix.Translation(cur.location), "Comando")
        m = o.mech
        for i, (z, a) in enumerate(((-0.02, 0.0), (0.02, math.radians(110)))):
            lb = m.cam_lobes.add()
            lb.name = "Ressalto %d" % (i + 1)
            lb.z = z
            lb.angle = a
        generate.regenerate(o, force=True)
        _select(context, [o], o)
        return {'FINISHED'}


class MECH_OT_add_valve(bpy.types.Operator):
    """Válvula (cabeça, haste, prato e mola). Desliza ao longo do Z local; abre para −Z"""
    bl_idname = "mech.add_valve"
    bl_label = "Válvula"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        cur = context.scene.cursor
        o = _make(context, 'VALVE', {}, Matrix.Translation(cur.location), "Valvula")
        _select(context, [o], o)
        return {'FINISHED'}


class MECH_OT_add_spring(bpy.types.Operator):
    """Mola que comprime de verdade: a base fica no cursor 3D e a ponta de cima segue a peça selecionada
    (ex.: um prato de válvula, um pistão, um garfo)"""
    bl_idname = "mech.add_spring"
    bl_label = "Mola"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        tgt = context.active_object if context.active_object in context.selected_objects else None
        cur = context.scene.cursor
        M = Matrix.Translation(cur.location) @ cur.rotation_euler.to_matrix().to_4x4()
        o = _make(context, 'SPRING', dict(sp_free=0.04), M, "Mola")
        o.mech.role = 'NONE'
        if tgt is not None and tgt is not o:
            o.mech.sp_target = tgt
            o.mech.sp_target_z = 0.0
        _select(context, [o], o)
        return {'FINISHED'}


class MECH_OT_cam_lobe_add(bpy.types.Operator):
    """Novo ressalto no eixo de comando"""
    bl_idname = "mech.cam_lobe_add"
    bl_label = "Adicionar ressalto"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind == 'CAMSHAFT'

    def execute(self, context):
        m = context.active_object.mech
        lb = m.cam_lobes.add()
        lb.name = "Ressalto %d" % len(m.cam_lobes)
        if len(m.cam_lobes) > 1:
            prev = m.cam_lobes[len(m.cam_lobes) - 2]
            for k in ("lift", "duration", "base_r", "width"):
                setattr(lb, k, getattr(prev, k))
            lb.z = prev.z + prev.width * 2.5
        m.cam_lobe_active = len(m.cam_lobes) - 1
        generate.regenerate(context.active_object)
        return {'FINISHED'}


class MECH_OT_cam_lobe_remove(bpy.types.Operator):
    """Remove o ressalto escolhido"""
    bl_idname = "mech.cam_lobe_remove"
    bl_label = "Remover ressalto"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind == 'CAMSHAFT' and len(o.mech.cam_lobes) > 0

    def execute(self, context):
        m = context.active_object.mech
        m.cam_lobes.remove(m.cam_lobe_active)
        m.cam_lobe_active = max(0, min(m.cam_lobe_active, len(m.cam_lobes) - 1))
        generate.regenerate(context.active_object)
        return {'FINISHED'}


class MECH_MT_add_wheels(bpy.types.Menu):
    bl_idname = "MECH_MT_add_wheels"
    bl_label = "Rodas e pneus"

    def draw(self, context):
        layout = self.layout
        for k, v in WHEEL_PRESETS.items():
            layout.operator("mech.add_wheel", text=v[0], icon='MESH_TORUS').preset = k
        layout.separator()
        layout.operator_menu_enum("mech.add_tire", "preset", text="Só o pneu", icon='MESH_TORUS')
        layout.operator_menu_enum("mech.add_rim", "preset", text="Só o aro", icon='MESH_CIRCLE')
        layout.operator("mech.tire_fit_rim", icon='LINKED')


_classes = (MECH_OT_add_wheel, MECH_OT_add_tire, MECH_OT_add_rim, MECH_OT_tire_fit_rim, MECH_OT_add_camshaft,
            MECH_OT_add_valve, MECH_OT_add_spring, MECH_OT_cam_lobe_add, MECH_OT_cam_lobe_remove, MECH_MT_add_wheels)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
