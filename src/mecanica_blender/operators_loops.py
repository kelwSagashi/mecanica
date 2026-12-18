"""Criar rodas dentadas, polias, correntes e correias, e editar as rodas de um laço."""
import math

import bpy
from bpy.props import EnumProperty, IntProperty
from mathutils import Matrix, Vector

from . import generate, gears, loops, solver

GEN_FLAG = generate.GEN_FLAG


def _new_mesh_object(context, name):
    me = bpy.data.meshes.new(name)
    me[GEN_FLAG] = True
    obj = bpy.data.objects.new(name, me)
    context.collection.objects.link(obj)
    return obj


def _finish_piece(context, obj, matrix):
    generate.regenerate(obj, force=True)
    obj.matrix_world = matrix
    context.view_layer.update()
    if obj.mech.role != 'NONE':
        solver.capture_rest(obj)
        solver.get_state(context.scene).written[obj.name] = obj.matrix_basis.copy()


def make_sprocket(context, teeth, pitch, width=0.0, bore=0.05, roller=0.0, matrix=None, motor=False, speed=20.0):
    obj = _new_mesh_object(context, "Roda_corrente_%dd" % teeth)
    m = obj.mech
    generate._busy.add(obj.name)
    try:
        m.teeth = teeth
        m.spr_pitch = pitch
        m.spr_roller = roller
        dims = gears.chain_dims(pitch, roller)
        m.thickness = width if width > 0 else dims["w"] * 0.85
        m.gen_bore = bore
        m.gen_bore_type = 'ROUND' if bore > 0 else 'NONE'
        m.gen_kind, m.axis, m.role = 'SPROCKET', 'Z', 'ROTOR'
        m.radius = gears.sprocket_pitch_radius(teeth, pitch)
        if motor:
            m.is_motor, m.speed = True, speed
    finally:
        generate._busy.discard(obj.name)
    _finish_piece(context, obj, matrix or Matrix())
    return obj


def make_pulley(context, profile, radius, width, groove, flange, bore=0.05, teeth=0, pitch=0.05, matrix=None,
                motor=False, speed=20.0):
    obj = _new_mesh_object(context, "Polia")
    m = obj.mech
    generate._busy.add(obj.name)
    try:
        m.pl_profile = profile
        m.radius = radius
        m.thickness = width
        m.pl_groove = groove
        m.pl_flange = flange
        m.pl_pitch = pitch
        m.teeth = teeth if teeth > 0 else max(6, int(round(2 * math.pi * radius / pitch)))
        m.gen_bore = bore
        m.gen_bore_type = 'ROUND' if bore > 0 else 'NONE'
        m.gen_kind, m.axis, m.role = 'PULLEY', 'Z', 'ROTOR'
        if motor:
            m.is_motor, m.speed = True, speed
    finally:
        generate._busy.discard(obj.name)
    _finish_piece(context, obj, matrix or Matrix())
    return obj


def make_loop(context, kind, wheels, params, matrix=None):
    """Cria o objeto da corrente/correia passando pelas rodas (na ordem dada)."""
    name = "Corrente" if kind == 'CHAIN' else "Correia"
    obj = _new_mesh_object(context, name)
    m = obj.mech
    loops._busy = True
    try:
        m.loop_kind = kind
        for k, v in params.items():
            setattr(m, k, v)
        for w, inside in wheels:
            lw = m.loop_wheels.add()
            lw.obj = w
            lw.inside = inside
        m.gen_kind = kind
    finally:
        loops._busy = False
    if matrix is None:
        matrix = Matrix.Translation(wheels[0][0].matrix_world.translation) if wheels else Matrix()
    obj.matrix_world = matrix
    context.view_layer.update()
    loops.update_loop(obj, rebuild=True, scene=context.scene)
    return obj


def order_wheels(wheels, ref):
    """Ordena as rodas em volta do centro (sentido anti-horário no plano da roda de referência),
    começando pela de referência."""
    n = loops.wheel_axis(ref)
    cs = [w.matrix_world.translation for w in wheels]
    ctr = sum(cs, Vector()) / len(cs)
    e1 = (ref.matrix_world.translation - ctr)
    e1 -= n * e1.dot(n)
    if e1.length < 1e-9:
        e1 = n.orthogonal()
    e1.normalize()
    e2 = n.cross(e1)

    def ang(w):
        v = w.matrix_world.translation - ctr
        return math.atan2(v.dot(e2), v.dot(e1)) % (2 * math.pi)
    return sorted(wheels, key=lambda w: (0 if w is ref else 1, ang(w)))


def _wheel_like(o):
    return o is not None and o.type == 'MESH' and not loops.is_loop(o) and \
        (o.mech.role in {'ROTOR', 'GEAR', 'FIXED'} or o.mech.gen_kind in {'SPROCKET', 'PULLEY'})


class MECH_OT_loop_from_selected(bpy.types.Operator):
    """Cria uma corrente ou correia passando pelas rodas selecionadas (a ativa é a primeira).
    As rodas são ligadas por conexões de relação que se ajustam sozinhas"""
    bl_idname = "mech.loop_from_selected"
    bl_label = "Corrente/correia nas selecionadas"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Tipo", items=[('CHAIN', "Corrente", ""), ('BELT', "Correia", "")], default='CHAIN')

    @classmethod
    def poll(cls, context):
        return sum(1 for o in context.selected_objects if _wheel_like(o)) >= 2

    def invoke(self, context, event):
        sel = [o for o in context.selected_objects if _wheel_like(o)]
        if any(o.mech.gen_kind == 'PULLEY' for o in sel) and not any(o.mech.gen_kind == 'SPROCKET' for o in sel):
            self.kind = 'BELT'
        return self.execute(context)

    def execute(self, context):
        sel = [o for o in context.selected_objects if _wheel_like(o)]
        ref = context.active_object if context.active_object in sel else sel[0]
        wheels = order_wheels(sel, ref)
        params = {}
        if self.kind == 'CHAIN':
            spr = [o for o in wheels if o.mech.gen_kind == 'SPROCKET']
            if spr:
                params["ch_pitch"] = spr[0].mech.spr_pitch
                params["ch_roller"] = spr[0].mech.spr_roller
        else:
            pul = [o for o in wheels if o.mech.gen_kind == 'PULLEY']
            if pul:
                pm = pul[0].mech
                prof = pm.pl_profile
                params["bt_profile"] = prof
                params["bt_width"] = pm.thickness * 0.8
                if prof == 'V':
                    params["bt_thick"] = pm.pl_groove
                elif prof == 'ROUND':
                    params["bt_thick"] = pm.pl_groove * 2
                elif prof == 'TIMING':
                    params["bt_pitch"] = pm.pl_pitch
                    params["bt_tooth_h"] = pm.pl_groove * 0.9
        loop = make_loop(context, self.kind, [(w, False) for w in wheels], params)
        for o in context.view_layer.objects:
            o.select_set(False)
        loop.select_set(True)
        context.view_layer.objects.active = loop
        if loop.mech.loop_status and ("sobrep" in loop.mech.loop_status or "Adicione" in loop.mech.loop_status):
            self.report({'WARNING'}, loop.mech.loop_status)
        return {'FINISHED'}


def _active_loop(context):
    o = context.active_object
    return o if loops.is_loop(o) else None


class MECH_OT_loop_wheel_add(bpy.types.Operator):
    """Acrescenta as peças selecionadas (rodas) ao percurso, depois da roda escolhida na lista"""
    bl_idname = "mech.loop_wheel_add"
    bl_label = "Adicionar rodas selecionadas"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _active_loop(context) is not None

    def execute(self, context):
        loop = _active_loop(context)
        m = loop.mech
        have = {lw.obj for lw in m.loop_wheels}
        new = [o for o in context.selected_objects if o is not loop and _wheel_like(o) and o not in have]
        if not new:
            self.report({'WARNING'}, "Selecione as rodas (com Ctrl) e deixe a corrente/correia ativa")
            return {'CANCELLED'}
        loops._busy = True
        try:
            at = min(m.loop_active + 1, len(m.loop_wheels))
            for o in new:
                lw = m.loop_wheels.add()
                lw.obj = o
                m.loop_wheels.move(len(m.loop_wheels) - 1, at)
                at += 1
            m.loop_active = at - 1
        finally:
            loops._busy = False
        loops.update_loop(loop, rebuild=True, scene=context.scene)
        return {'FINISHED'}


class MECH_OT_loop_wheel_remove(bpy.types.Operator):
    """Tira a roda escolhida do percurso"""
    bl_idname = "mech.loop_wheel_remove"
    bl_label = "Tirar roda"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = _active_loop(context)
        return o is not None and len(o.mech.loop_wheels) > 0

    def execute(self, context):
        loop = _active_loop(context)
        m = loop.mech
        loops._busy = True
        try:
            m.loop_wheels.remove(m.loop_active)
            m.loop_active = max(0, min(m.loop_active, len(m.loop_wheels) - 1))
        finally:
            loops._busy = False
        loops.update_loop(loop, rebuild=True, scene=context.scene)
        return {'FINISHED'}


class MECH_OT_loop_wheel_move(bpy.types.Operator):
    """Muda a ordem da roda no percurso"""
    bl_idname = "mech.loop_wheel_move"
    bl_label = "Mover roda"
    bl_options = {'REGISTER', 'UNDO'}

    direction: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        o = _active_loop(context)
        return o is not None and len(o.mech.loop_wheels) > 1

    def execute(self, context):
        loop = _active_loop(context)
        m = loop.mech
        j = m.loop_active + self.direction
        if 0 <= j < len(m.loop_wheels):
            loops._busy = True
            try:
                m.loop_wheels.move(m.loop_active, j)
                m.loop_active = j
            finally:
                loops._busy = False
            loops.update_loop(loop, rebuild=True, scene=context.scene)
        return {'FINISHED'}


class MECH_OT_loop_reorder(bpy.types.Operator):
    """Põe as rodas em ordem em volta do centro (a primeira continua sendo a primeira)"""
    bl_idname = "mech.loop_reorder"
    bl_label = "Ordenar rodas"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = _active_loop(context)
        return o is not None and len(o.mech.loop_wheels) > 2

    def execute(self, context):
        loop = _active_loop(context)
        m = loop.mech
        items = [(lw.obj, lw.inside, lw.radius) for lw in m.loop_wheels if lw.obj is not None]
        order = order_wheels([w for w, _, _ in items], items[0][0])
        info = {w.name: (ins, r) for w, ins, r in items}
        loops._busy = True
        try:
            m.loop_wheels.clear()
            for w in order:
                lw = m.loop_wheels.add()
                lw.obj = w
                lw.inside, lw.radius = info[w.name]
        finally:
            loops._busy = False
        loops.update_loop(loop, rebuild=True, scene=context.scene)
        return {'FINISHED'}


class MECH_OT_loop_refresh(bpy.types.Operator):
    """Recalcula o percurso, as conexões e o encaixe dos dentes"""
    bl_idname = "mech.loop_refresh"
    bl_label = "Recalcular corrente/correia"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _active_loop(context) is not None

    def execute(self, context):
        loops.update_loop(_active_loop(context), rebuild=True, scene=context.scene)
        return {'FINISHED'}


class MECH_UL_loop_wheels(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.label(text="%d." % (index + 1))
        row.prop(item, "obj", text="")
        row.prop(item, "inside", text="", icon='ARROW_LEFTRIGHT' if item.inside else 'CURVE_PATH',
                 toggle=True)


class MECH_OT_loop_add_free(bpy.types.Operator):
    """Cria uma corrente ou correia solta (sem rodas) no cursor 3D. Depois posicione as rodas, engrenagens ou
    polias, selecione-as e a corrente/correia por último e use 'Ligar peças selecionadas'"""
    bl_idname = "mech.loop_add_free"
    bl_label = "Corrente/correia solta"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Tipo", items=[('CHAIN', "Corrente", ""), ('BELT', "Correia", "")], default='CHAIN')

    def execute(self, context):
        cur = context.scene.cursor
        M = Matrix.Translation(cur.location) @ cur.rotation_euler.to_matrix().to_4x4()
        if self.kind == 'CHAIN':
            params = dict(loop_free_len=0.3, loop_free_r=0.04)
            loop = make_loop(context, 'CHAIN', [], params, matrix=M)
            loop.mech.ch_preset = '428'
        else:
            params = dict(loop_free_len=0.3, loop_free_r=0.05, bt_width=0.02, bt_thick=0.005)
            loop = make_loop(context, 'BELT', [], params, matrix=M)
        for o in context.view_layer.objects:
            o.select_set(False)
        loop.select_set(True)
        context.view_layer.objects.active = loop
        loops.update_loop(loop, rebuild=True, scene=context.scene)
        return {'FINISHED'}


class MECH_OT_loop_link_selected(bpy.types.Operator):
    """Liga as peças selecionadas (rodas dentadas, engrenagens, polias) à corrente/correia selecionada.
    A ordem do percurso é feita pela posição das peças em volta do centro"""
    bl_idname = "mech.loop_link_selected"
    bl_label = "Ligar peças selecionadas"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(loops.is_loop(o) for o in context.selected_objects)

    def execute(self, context):
        act = context.active_object
        loop = act if loops.is_loop(act) else None
        if loop is None:
            ls = [o for o in context.selected_objects if loops.is_loop(o)]
            if len(ls) != 1:
                self.report({'WARNING'}, "Selecione uma corrente/correia só (de preferência por último)")
                return {'CANCELLED'}
            loop = ls[0]
        m = loop.mech
        have = [lw.obj for lw in m.loop_wheels if lw.obj is not None]
        new = [o for o in context.selected_objects if o is not loop and _wheel_like(o) and o not in have]
        if not new:
            self.report({'WARNING'}, "Selecione as rodas/engrenagens/polias junto com a corrente/correia")
            return {'CANCELLED'}
        allw = have + new
        if len(have) < 2 and m.loop_kind == 'CHAIN' and m.ch_preset == 'CUSTOM':
            spr = [o for o in allw if o.mech.gen_kind == 'SPROCKET']
            if spr:
                m.ch_pitch = spr[0].mech.spr_pitch
                m.ch_roller = spr[0].mech.spr_roller
        inside = {lw.obj.name: lw.inside for lw in m.loop_wheels if lw.obj is not None}
        radius = {lw.obj.name: lw.radius for lw in m.loop_wheels if lw.obj is not None}
        ref = have[0] if have else (act if act in new else new[0])
        ordered = order_wheels(allw, ref) if len(allw) > 2 else ([ref] + [o for o in allw if o is not ref])
        loops._busy = True
        try:
            m.loop_wheels.clear()
            for o in ordered:
                lw = m.loop_wheels.add()
                lw.obj = o
                lw.inside = inside.get(o.name, False)
                lw.radius = radius.get(o.name, 0.0)
            m.loop_active = 0
        finally:
            loops._busy = False
        loops.update_loop(loop, rebuild=True, scene=context.scene)
        st = m.loop_status
        if any(w in st for w in ("sobrep", "mesmo lugar", "fora do plano", "não paralelo")):
            self.report({'WARNING'}, st)
        else:
            self.report({'INFO'}, "%d peças ligadas: %s" % (len(ordered), st))
        return {'FINISHED'}


_classes = (MECH_OT_loop_add_free, MECH_OT_loop_link_selected, MECH_OT_loop_from_selected, MECH_OT_loop_wheel_add, MECH_OT_loop_wheel_remove,
            MECH_OT_loop_wheel_move, MECH_OT_loop_reorder, MECH_OT_loop_refresh, MECH_UL_loop_wheels)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
