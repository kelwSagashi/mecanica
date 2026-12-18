import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from . import gears, generate, parts, solver
from .properties import LINK_ITEMS, AXIS_ITEMS
from .solver import AXIS_VEC, ZERO_DIR, pitch_radius

AXIS_INDEX = {'X': 0, 'Y': 1, 'Z': 2}


# ---------------------------------------------------------------- utilidades

def _new_object(context, name, mesh):
    obj = bpy.data.objects.new(name, mesh)
    context.collection.objects.link(obj)
    obj.location = context.scene.cursor.location
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def _world_frame(obj):
    """(centro, eixo, direção do dente 0, escala média) no mundo."""
    W = obj.matrix_world
    R = W.to_3x3().normalized()
    n = (R @ AXIS_VEC[obj.mech.axis]).normalized()
    u = (R @ ZERO_DIR[obj.mech.axis]).normalized()
    if obj.mech.axis_space == 'WORLD':
        u = (u - AXIS_VEC[obj.mech.axis] * u.dot(AXIS_VEC[obj.mech.axis]))
        u = u.normalized() if u.length > 1e-9 else ZERO_DIR[obj.mech.axis].copy()
        n = AXIS_VEC[obj.mech.axis].copy()
    s = W.to_scale()
    return W.translation.copy(), n, u, (abs(s.x) + abs(s.y) + abs(s.z)) / 3.0


def _frame_rotation(axis_label, n, u):
    """Rotação 3x3 que leva o eixo local -> n e a direção zero local -> u."""
    third = n.cross(u).normalized()
    cols = [None, None, None]
    cols[AXIS_INDEX[axis_label]] = n
    zl = ZERO_DIR[axis_label]
    cols[AXIS_INDEX['X' if zl.x else ('Y' if zl.y else 'Z')]] = u
    for i in range(3):
        if cols[i] is None:
            cols[i] = third
    return Matrix((cols[0], cols[1], cols[2])).transposed()


def _find_link(scene, a, b):
    for l in scene.mech.links:
        if {l.source, l.target} == {a, b}:
            return l
    return None


def new_link(scene, link_type, source, target):
    s = scene.mech
    l = s.links.add()
    l.uid = s.next_uid
    s.next_uid += 1
    l.link_type = link_type
    l.source = source
    l.target = target
    l.name = "Conexão %d" % l.uid
    s.active_link = len(s.links) - 1
    return l


def _set_world_keep_scale(obj, loc, rot3):
    sc = obj.matrix_world.to_scale()
    obj.matrix_world = Matrix.LocRotScale(loc, rot3, sc)


# ---------------------------------------------------------------- geração de peças

class MECH_OT_add_gear(bpy.types.Operator):
    """Cria uma engrenagem de dentes evolventes já configurada"""
    bl_idname = "mech.add_gear"
    bl_label = "Adicionar engrenagem"
    bl_options = {'REGISTER', 'UNDO'}

    teeth: IntProperty(name="Dentes", default=20, min=6, max=400)
    module: FloatProperty(name="Módulo", default=0.1, min=0.001, precision=4, unit='LENGTH')
    thickness: FloatProperty(name="Largura da face", default=0.2, min=0.001, unit='LENGTH')
    bore: FloatProperty(name="Raio do furo", default=0.1, min=0.0, unit='LENGTH')
    pressure: FloatProperty(name="Ângulo de pressão", default=20.0, min=10.0, max=35.0)
    internal: BoolProperty(name="Coroa interna (dentes por dentro)", default=False)
    rim: FloatProperty(name="Aro externo (coroa)", default=0.2, min=0.0, unit='LENGTH')
    backlash: FloatProperty(name="Folga (% do módulo)", default=5.0, min=0.0, max=40.0,
                            description="Folga entre dentes, como nas engrenagens reais. 0 = dentes se tocando")
    bore_type: EnumProperty(name="Tipo de furo", items=gears.BORE_ITEMS, default='ROUND')
    bore_param: FloatProperty(name="Ajuste do furo", default=0.0, min=0.0, unit='LENGTH',
                              description="D: profundidade do plano. Chaveta/cruz: largura. 0 = automático")
    shift: FloatProperty(name="Deslocamento de perfil (x)", default=0.0, soft_min=-0.5, soft_max=1.0,
                         description="Desloca o perfil do dente (evita rebaixo em engrenagens com poucos dentes)")
    head: FloatProperty(name="Adendo extra", default=0.0, soft_min=-0.3, soft_max=0.3,
                        description="Aumenta ou diminui a altura da cabeça do dente (fração do módulo)")
    clearance: FloatProperty(name="Folga de fundo", default=0.25, min=0.0, max=0.6,
                             description="Folga entre a cabeça de um dente e o fundo do outro (fração do módulo)")
    undercut: BoolProperty(name="Rebaixo (undercut)", default=False,
                           description="Gera o rebaixo da raiz como numa engrenagem usinada (útil com poucos dentes)")
    samples: IntProperty(name="Qualidade do perfil", default=8, min=3, max=30)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, context):
        col = self.layout.column()
        for p in ("teeth", "module", "thickness", "pressure", "backlash"):
            col.prop(self, p)
        col.prop(self, "internal")
        if self.internal:
            col.prop(self, "rim")
        else:
            box = col.box()
            box.label(text="Furo")
            box.prop(self, "bore_type", text="")
            if self.bore_type != 'NONE':
                box.prop(self, "bore", text="Raio / tamanho")
                if self.bore_type in {'D_FLAT', 'KEYWAY', 'CROSS'}:
                    box.prop(self, "bore_param")
            box = col.box()
            box.label(text="Perfil avançado (PrecisionGears / pygears)")
            box.prop(self, "shift")
            box.prop(self, "head")
            box.prop(self, "undercut")
        col.prop(self, "clearance")
        col.prop(self, "samples")

    def execute(self, context):
        name = "Coroa_%dd" % self.teeth if self.internal else "Engrenagem_%dd" % self.teeth
        me = bpy.data.meshes.new(name)
        try:
            gears.build_gear(me, self.teeth, self.module, self.thickness, self.bore,
                             self.pressure, self.internal, self.rim,
                             backlash=self.module * self.backlash / 100.0,
                             bore_type=self.bore_type, bore_param=self.bore_param,
                             shift=0.0 if self.internal else self.shift, head=self.head,
                             undercut=self.undercut, clearance=self.clearance, samples=self.samples)
        except ValueError as e:
            bpy.data.meshes.remove(me)
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        me[generate.GEN_FLAG] = True
        obj = _new_object(context, name, me)
        m = obj.mech
        generate._busy.add(obj.name)          # só grava os valores; a malha já foi feita
        try:
            m.teeth = self.teeth
            m.module = self.module
            m.thickness = self.thickness
            m.internal = self.internal
            m.shift = 0.0 if self.internal else self.shift
            m.radius = (self.teeth / 2.0 + m.shift) * self.module
            m.gen_bore, m.gen_bore_type, m.gen_bore_param = self.bore, self.bore_type, self.bore_param
            m.gen_pressure, m.gen_backlash, m.gen_clearance = self.pressure, self.backlash, self.clearance
            m.gen_head, m.gen_undercut, m.gen_samples, m.gen_rim = self.head, self.undercut, self.samples, self.rim
            m.gen_kind = 'GEAR'
            m.axis = 'Z'
            m.role = 'GEAR'
        finally:
            generate._busy.discard(obj.name)
        solver.capture_rest(obj)
        return {'FINISHED'}


class MECH_OT_add_rack(bpy.types.Operator):
    """Cria uma cremalheira (desliza no eixo X, dentes para +Y, linha primitiva em Y=0)"""
    bl_idname = "mech.add_rack"
    bl_label = "Adicionar cremalheira"
    bl_options = {'REGISTER', 'UNDO'}

    teeth: IntProperty(name="Dentes", default=20, min=2, max=1000)
    module: FloatProperty(name="Módulo", default=0.1, min=0.001, precision=4, unit='LENGTH')
    thickness: FloatProperty(name="Largura da face", default=0.2, min=0.001, unit='LENGTH')
    height: FloatProperty(name="Altura da base", default=0.3, min=0.001, unit='LENGTH')
    pressure: FloatProperty(name="Ângulo de pressão", default=20.0, min=10.0, max=35.0)
    backlash: FloatProperty(name="Folga (% do módulo)", default=5.0, min=0.0, max=40.0)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        me = bpy.data.meshes.new("Cremalheira")
        length = gears.build_rack(me, self.teeth, self.module, self.thickness, self.height, self.pressure,
                                  backlash=self.module * self.backlash / 100.0)
        me[generate.GEN_FLAG] = True
        obj = _new_object(context, "Cremalheira", me)
        m = obj.mech
        generate._busy.add(obj.name)
        try:
            m.teeth = self.teeth
            m.module = self.module
            m.thickness = self.thickness
            m.rack_length = length
            m.gen_height, m.gen_pressure, m.gen_backlash = self.height, self.pressure, self.backlash
            m.gen_kind = 'RACK'
            m.axis = 'X'
            m.role = 'RACK'
        finally:
            generate._busy.discard(obj.name)
        solver.capture_rest(obj)
        return {'FINISHED'}


# ---------------------------------------------------------------- engrenar

class MECH_OT_mesh_with_active(bpy.types.Operator):
    """Posiciona e gira as engrenagens selecionadas para que os dentes encaixem na peça ATIVA
    (engrenagem externa, coroa interna ou cremalheira) e cria a conexão"""
    bl_idname = "mech.mesh_with_active"
    bl_label = "Engrenar selecionadas na ativa"
    bl_options = {'REGISTER', 'UNDO'}

    angle: FloatProperty(name="Direção", default=0.0, subtype='ANGLE',
                         description="Direção, a partir do dente 0 da ativa, onde a nova engrenagem será colocada")
    rack_offset: FloatProperty(name="Posição na cremalheira", default=0.0, unit='LENGTH',
                               description="Distância ao longo da cremalheira (ajustada para o dente mais próximo)")
    create_link: BoolProperty(name="Criar conexão", default=True)
    check_engagement: BoolProperty(name="Só transmite se tocar", default=False)

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return a is not None and a.mech.role in {'GEAR', 'RACK'} and len(context.selected_objects) >= 2

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        active = context.active_object
        others = [o for o in context.selected_objects if o != active and o.mech.role == 'GEAR']
        if not others:
            self.report({'ERROR'}, "Selecione engrenagens (tipo Engrenagem) e por último a peça de referência")
            return {'CANCELLED'}
        if not active.mech.rest_valid:
            solver.capture_rest(active)
        enabled = context.scene.mech.enabled
        context.scene.mech.enabled = False
        c1, n1, u1, s1 = _world_frame(active)

        for i, g in enumerate(others):
            phi = self.angle + i * math.radians(360.0 / max(len(others), 1)) * (active.mech.role != 'RACK')
            _, _, _, s2 = _world_frame(g)
            tau2 = 2 * math.pi / g.mech.teeth
            r2 = pitch_radius(g) * s2

            if active.mech.role == 'RACK':
                p = math.pi * active.mech.module * s1
                dR = n1
                up = u1
                normal = dR.cross(up).normalized()
                k = round(self.rack_offset / p) if p > 0 else 0
                if i:
                    k += i * max(2, int(math.ceil(2.2 * r2 / p)))
                center = c1 + dR * (k * p) + up * r2
                theta = -math.pi / 2.0 + tau2 / 2.0
                R = Matrix.Rotation(theta, 3, normal) @ _frame_rotation(g.mech.axis, normal, dR)
                link_type = 'RACK'
            else:
                v1 = n1.cross(u1).normalized()
                tau1 = 2 * math.pi / active.mech.teeth
                r1 = pitch_radius(active) * s1
                u_phase = (phi / tau1) % 1.0
                direction = u1 * math.cos(phi) + v1 * math.sin(phi)
                if active.mech.internal:
                    if r2 >= r1:
                        self.report({'ERROR'}, "%s é grande demais para caber na coroa" % g.name)
                        continue
                    center = c1 + direction * (r1 - r2)
                    theta = phi - tau2 * u_phase
                    link_type = 'GEAR_INTERNAL'
                else:
                    center = c1 + direction * (r1 + r2)
                    theta = phi + math.pi - tau2 * (0.5 - u_phase)
                    link_type = 'GEAR'
                R = Matrix.Rotation(theta, 3, n1) @ _frame_rotation(g.mech.axis, n1, u1)

            _set_world_keep_scale(g, center, R)
            context.view_layer.update()
            solver.capture_rest(g)
            if self.create_link and _find_link(context.scene, active, g) is None:
                l = new_link(context.scene, link_type, active, g)
                l.check_engagement = self.check_engagement
        solver.capture_rest(active)
        context.scene.mech.enabled = enabled
        return {'FINISHED'}


class MECH_OT_detect(bpy.types.Operator):
    """Procura engrenagens e cremalheiras que estão encostadas e cria as conexões automaticamente"""
    bl_idname = "mech.detect"
    bl_label = "Detectar engrenamentos"
    bl_options = {'REGISTER', 'UNDO'}

    only_selected: BoolProperty(name="Só selecionadas", default=False)
    tolerance: FloatProperty(name="Tolerância", default=0.02, min=0.0, unit='LENGTH')
    coaxial: BoolProperty(name="Unir peças do mesmo eixo", default=False,
                          description="Peças rotativas com eixos colineares viram 'Mesmo eixo (solidárias)'")

    def execute(self, context):
        scene = context.scene
        pool = context.selected_objects if self.only_selected else scene.objects
        gears_ = [o for o in pool if o.mech.role == 'GEAR']
        racks = [o for o in pool if o.mech.role == 'RACK']
        rotors = [o for o in pool if o.mech.role in {'GEAR', 'ROTOR'}]
        tol = self.tolerance
        made = 0

        def add(t, a, b):
            nonlocal made
            if _find_link(scene, a, b) is not None:
                return
            if b.mech.is_motor and not a.mech.is_motor:
                a, b = b, a
            new_link(scene, t, a, b)
            made += 1

        for i, a in enumerate(gears_):
            ca, na, _, sa = _world_frame(a)
            for b in gears_[i + 1:]:
                cb, nb, _, sb = _world_frame(b)
                if abs(na.dot(nb)) < 0.98:
                    continue
                v = cb - ca
                ax = v.dot(na)
                d = (v - na * ax).length
                w = (a.mech.thickness * sa + b.mech.thickness * sb) / 2.0
                if w > 0 and abs(ax) > w:
                    continue
                ra, rb = pitch_radius(a) * sa, pitch_radius(b) * sb
                if (a.mech.internal or b.mech.internal) and abs(d - abs(ra - rb)) <= tol and d > tol:
                    add('GEAR_INTERNAL', a, b)
                elif not (a.mech.internal or b.mech.internal) and abs(d - (ra + rb)) <= tol:
                    add('GEAR', a, b)
        for r in racks:
            cr, dr, _, sr = _world_frame(r)
            for g in gears_:
                cg, ng, _, sg = _world_frame(g)
                v = cg - cr
                along = v.dot(dr)
                axial = v.dot(ng)
                perp = (v - dr * along - ng * axial).length
                if (abs(along) <= r.mech.rack_length * sr / 2 + tol
                        and abs(perp - pitch_radius(g) * sg) <= tol
                        and abs(axial) <= (r.mech.thickness * sr + g.mech.thickness * sg) / 2 + tol):
                    add('RACK', g, r)
        if self.coaxial:
            for i, a in enumerate(rotors):
                ca, na, _, _ = _world_frame(a)
                for b in rotors[i + 1:]:
                    cb, nb, _, _ = _world_frame(b)
                    if abs(na.dot(nb)) < 0.999:
                        continue
                    v = cb - ca
                    if (v - na * v.dot(na)).length <= tol:
                        add('COAXIAL', a, b)
        self.report({'INFO'}, "%d conexão(ões) criada(s)" % made)
        solver.invalidate()
        return {'FINISHED'}


# ---------------------------------------------------------------- conexões

class MECH_OT_add_link(bpy.types.Operator):
    """Cria conexão(ões): a peça ATIVA é a origem (motora) e cada outra selecionada é um alvo"""
    bl_idname = "mech.add_link"
    bl_label = "Adicionar conexão"
    bl_options = {'REGISTER', 'UNDO'}

    link_type: EnumProperty(name="Tipo", items=LINK_ITEMS, default='GEAR')

    def execute(self, context):
        scene = context.scene
        active = context.active_object
        others = [o for o in context.selected_objects if o != active]
        if active is None:
            new_link(scene, self.link_type, None, None)
        elif not others:
            new_link(scene, self.link_type, active, None)
        else:
            for o in others:
                l = new_link(scene, self.link_type, active, o)
                if self.link_type == 'ATTACH':
                    context.view_layer.update()
                    solver.capture_attach(l)
                if self.link_type == 'CRANK':
                    for cand in (active, o):
                        if not cand.mech.rest_valid:
                            solver.capture_rest(cand)
        for o in [active] + others:
            if o is not None and o.mech.role != 'NONE' and not o.mech.rest_valid:
                solver.capture_rest(o)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_remove_link(bpy.types.Operator):
    """Remove a conexão selecionada na lista"""
    bl_idname = "mech.remove_link"
    bl_label = "Remover conexão"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.mech
        if 0 <= s.active_link < len(s.links):
            s.links.remove(s.active_link)
            s.active_link = min(s.active_link, len(s.links) - 1)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_crank_markers(bpy.types.Operator):
    """Cria Empties para marcar o moente (filho da manivela) e o pino do pistão (filho do pistão)
    da conexão biela-manivela ativa. Mova-os para os pontos exatos"""
    bl_idname = "mech.add_crank_markers"
    bl_label = "Criar marcadores de pino"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.mech
        if not (0 <= s.active_link < len(s.links)):
            return {'CANCELLED'}
        l = s.links[s.active_link]
        if l.link_type != 'CRANK' or l.source is None or l.target is None:
            self.report({'ERROR'}, "Selecione uma conexão Biela-manivela com origem e alvo")
            return {'CANCELLED'}
        crank, piston = l.source, l.target
        a = (crank.matrix_world.to_3x3().normalized() @ AXIS_VEC[crank.mech.axis]).normalized()
        C = crank.matrix_world.translation
        S = piston.matrix_world.translation
        to_p = S - C
        to_p -= a * to_p.dot(a)
        if to_p.length < 1e-9:
            to_p = a.orthogonal()
        pin_world = C + (Matrix.Rotation(l.crank_angle, 3, a) @ to_p.normalized()) * l.crank_radius

        def make(name, parent, world_pos):
            e = bpy.data.objects.new(name, None)
            e.empty_display_type = 'SPHERE'
            e.empty_display_size = max(l.crank_radius * 0.15, 0.02)
            context.collection.objects.link(e)
            e.parent = parent
            e.matrix_parent_inverse = parent.matrix_world.inverted()
            e.matrix_world = Matrix.Translation(world_pos)
            return e

        if l.pin_object is None:
            l.pin_object = make("Moente_" + crank.name, crank, pin_world)
        if l.wrist_object is None:
            l.wrist_object = make("PinoPistao_" + piston.name, piston, S.copy())
        solver.invalidate()
        return {'FINISHED'}


# ---------------------------------------------------------------- repouso / simulação

class MECH_OT_capture_rest(bpy.types.Operator):
    """Grava a posição atual como posição de repouso (posição 0) das peças"""
    bl_idname = "mech.capture_rest"
    bl_label = "Gravar repouso"
    bl_options = {'REGISTER', 'UNDO'}

    selected_only: BoolProperty(name="Só selecionadas", default=True)

    def execute(self, context):
        objs = context.selected_objects if self.selected_only else context.scene.objects
        n = 0
        for o in objs:
            if o.mech.role != 'NONE':
                solver.capture_rest(o)
                n += 1
        # bielas usadas em conexões também precisam de repouso
        for l in context.scene.mech.links:
            if l.rod is not None and (not self.selected_only or l.rod.select_get()):
                solver.capture_rest(l.rod)
        # peças presas: grava a nova posição relativa
        context.view_layer.update()
        for l in context.scene.mech.links:
            if l.link_type == 'ATTACH' and l.source and l.target and (
                    not self.selected_only or l.source.select_get() or l.target.select_get()):
                solver.capture_attach(l)
        st = solver.get_state(context.scene)
        st.reset()
        solver.invalidate()
        self.report({'INFO'}, "Repouso gravado em %d peça(s)" % n)
        return {'FINISHED'}


class MECH_OT_restore_rest(bpy.types.Operator):
    """Desliga a simulação e devolve todas as peças à posição de repouso (para editar a montagem)"""
    bl_idname = "mech.restore_rest"
    bl_label = "Voltar ao repouso"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        context.scene.mech.enabled = False
        solver.restore_rest(context.scene)
        for l in context.scene.mech.links:
            if l.rod is not None and l.rod.mech.rest_valid:
                l.rod.matrix_basis = solver.get_rest(l.rod)
        return {'FINISHED'}


class MECH_OT_refresh(bpy.types.Operator):
    """Recalcula o mecanismo no quadro atual (desde o início)"""
    bl_idname = "mech.refresh"
    bl_label = "Recalcular"

    def execute(self, context):
        solver._mesh_cache.clear()
        solver.simulate_to(context.scene, context.scene.frame_current, force_reset=True)
        return {'FINISHED'}


class MECH_OT_set_time_scale(bpy.types.Operator):
    """Deixa a animação mais lenta (as RPM continuam as reais) para os dentes não parecerem girar ao contrário"""
    bl_idname = "mech.set_time_scale"
    bl_label = "Ajustar câmera lenta"
    bl_options = {'REGISTER', 'UNDO'}
    value: bpy.props.FloatProperty(default=1.0, min=0.001, max=10.0)

    def execute(self, context):
        context.scene.mech.time_scale = self.value
        solver.simulate_to(context.scene, context.scene.frame_current, force_reset=True)
        return {'FINISHED'}


def _baked_objects(scene):
    objs = set(solver.mech_objects(scene))
    for l in scene.mech.links:
        if l.link_type == 'CRANK' and l.rod is not None:
            objs.add(l.rod)
        if l.link_type == 'ATTACH' and l.target is not None:
            objs.add(l.target)
    return [o for o in objs if o.mech.role != 'FIXED']


def _transform_paths(obj):
    rot = {'QUATERNION': 'rotation_quaternion', 'AXIS_ANGLE': 'rotation_axis_angle'}.get(
        obj.rotation_mode, 'rotation_euler')
    return ('location', rot, 'scale')


def _clear_transform_keys(objs):
    for o in objs:
        ad = o.animation_data
        if ad and ad.action:
            for fc in list(ad.action.fcurves):
                if fc.data_path in ('location', 'rotation_euler', 'rotation_quaternion',
                                    'rotation_axis_angle', 'scale'):
                    ad.action.fcurves.remove(fc)


def has_transform_keys(obj):
    ad = obj.animation_data
    if not (ad and ad.action):
        return False
    return any(fc.data_path in ('location', 'rotation_euler', 'rotation_quaternion',
                                'rotation_axis_angle', 'scale') for fc in ad.action.fcurves)


class MECH_OT_bake(bpy.types.Operator):
    """Grava o movimento em keyframes (para renderizar em outro computador, exportar ou ajustar à mão)"""
    bl_idname = "mech.bake"
    bl_label = "Bake para keyframes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        objs = _baked_objects(scene)
        scene.mech.enabled = False
        _clear_transform_keys(objs)
        for o in solver.mech_objects(scene):
            if not o.mech.rest_valid:
                solver.capture_rest(o)
        cur = scene.frame_current
        solver._mesh_cache.clear()
        solver.get_state(scene).reset()
        # calcula quadro a quadro sem trocar de quadro (evita que keyframes recém-criados sobrescrevam)
        solver.WRAP_ANGLES = False
        try:
            for f in range(scene.frame_start, scene.frame_end + 1):
                solver.simulate_to(scene, f)
                for o in objs:
                    for p in _transform_paths(o):
                        o.keyframe_insert(p, frame=f, group="Mecanica")
        finally:
            solver.WRAP_ANGLES = True
        for o in objs:
            ad = o.animation_data
            if ad and ad.action:
                for fc in ad.action.fcurves:
                    if fc.data_path in _transform_paths(o):
                        for kp in fc.keyframe_points:
                            kp.interpolation = 'LINEAR'
        scene.frame_set(cur)
        self.report({'INFO'}, "Bake concluído (%d objetos). Simulação ao vivo desligada." % len(objs))
        return {'FINISHED'}


class MECH_OT_clear_bake(bpy.types.Operator):
    """Apaga os keyframes de transformação das peças mecânicas e volta ao repouso"""
    bl_idname = "mech.clear_bake"
    bl_label = "Apagar bake"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        _clear_transform_keys(_baked_objects(scene))
        solver.restore_rest(scene)
        return {'FINISHED'}


class MECH_OT_demo(bpy.types.Operator):
    """Monta uma cena de demonstração: trem de engrenagens, coroa interna, cremalheira,
    biela-manivela e um bloco empurrado por contato"""
    bl_idname = "mech.demo"
    bl_label = "Criar cena de exemplo"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        scene.mech.enabled = False
        coll = bpy.data.collections.new("Mecanica_Exemplo")
        scene.collection.children.link(coll)
        layer_coll = context.view_layer.layer_collection.children[coll.name]
        context.view_layer.active_layer_collection = layer_coll
        cursor = scene.cursor.location.copy()

        def sel(objs, act):
            for o in context.view_layer.objects:
                o.select_set(o in objs)
            context.view_layer.objects.active = act

        def gear(n, loc, internal=False):
            scene.cursor.location = loc
            bpy.ops.mech.add_gear(teeth=n, module=0.1, thickness=0.2, bore=0.08, internal=internal)
            return context.active_object

        # trem de engrenagens: motor -> intermediária -> saída
        motor = gear(24, Vector((0, 0, 0)))
        motor.name = "Motor_24d"
        motor.mech.is_motor = True
        motor.mech.speed = 8.0
        idler = gear(12, Vector((0, 0, 0)))
        out = gear(36, Vector((0, 0, 0)))
        sel([motor, idler], motor)
        bpy.ops.mech.mesh_with_active(angle=0.0)
        sel([idler, out], idler)
        bpy.ops.mech.mesh_with_active(angle=math.radians(-30))

        # cremalheira acionada por um pinhão coaxial à engrenagem de saída
        pinion = gear(10, out.matrix_world.translation + Vector((0, 0, 0.3)))
        new_link(scene, 'COAXIAL', out, pinion)
        scene.cursor.location = pinion.matrix_world.translation + Vector((0, -0.5 - 0.6, 0))
        bpy.ops.mech.add_rack(teeth=40, module=0.1, thickness=0.2)
        rack = context.active_object
        sel([rack, pinion], rack)
        bpy.ops.mech.mesh_with_active()

        # coroa interna com satélite, acionada pelo motor via correia
        ring = gear(48, Vector((-6, 0, 0)), internal=True)
        ring.name = "Coroa_48d"
        sat = gear(16, Vector((-6, 0, 0)))
        sel([ring, sat], ring)
        bpy.ops.mech.mesh_with_active(angle=math.radians(45))
        new_link(scene, 'BELT', motor, ring)

        # biela-manivela no eixo do motor
        scene.cursor.location = motor.matrix_world.translation + Vector((0, 0, -0.5))
        bpy.ops.mesh.primitive_cylinder_add(radius=0.45, depth=0.15, location=scene.cursor.location)
        crank = context.active_object
        crank.name = "Manivela"
        crank.mech.role = 'ROTOR'
        new_link(scene, 'COAXIAL', motor, crank)
        base = crank.matrix_world.translation
        bpy.ops.mesh.primitive_cylinder_add(radius=0.2, depth=0.4, location=base + Vector((0, 1.6, 0)),
                                            rotation=(math.pi / 2, 0, 0))
        piston = context.active_object
        piston.name = "Pistao"
        piston.mech.role = 'SLIDER'
        piston.mech.axis = 'Z'          # o cilindro foi girado: seu Z local aponta para +Y do mundo
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=base + Vector((0, 0.975, 0.12)))
        rod = context.active_object
        rod.name = "Biela"
        rod.scale = (0.08, 1.3, 0.05)
        rod.mech.role = 'ROD'
        context.view_layer.update()
        for o in (crank, piston, rod):
            solver.capture_rest(o)
        l = new_link(scene, 'CRANK', crank, piston)
        l.crank_radius = 0.35
        l.rod = rod
        l.rod_length = 0.0

        # bloco empurrado pela cremalheira (contato)
        rack_end = rack.matrix_world @ Vector((rack.mech.rack_length / 2 + 0.3, -0.2, 0))
        bpy.ops.mesh.primitive_cube_add(size=0.4, location=rack_end)
        block = context.active_object
        block.name = "Bloco_empurrado"
        block.mech.role = 'SLIDER'
        block.mech.axis = 'X'
        solver.capture_rest(block)
        c = new_link(scene, 'CONTACT', rack, block)
        c.contact_mode = 'STAY'
        c.max_travel = 3.0
        c.contact_step = 0.05

        scene.cursor.location = cursor
        if scene.frame_end < 240:
            scene.frame_end = 240
        scene.frame_set(scene.frame_start)
        scene.mech.enabled = True
        self.report({'INFO'}, "Exemplo criado. Aperte Play (barra de espaço).")
        return {'FINISHED'}


_classes = (
    MECH_OT_demo,
    MECH_OT_add_gear, MECH_OT_add_rack, MECH_OT_mesh_with_active, MECH_OT_detect,
    MECH_OT_add_link, MECH_OT_remove_link, MECH_OT_add_crank_markers,
    MECH_OT_capture_rest, MECH_OT_restore_rest, MECH_OT_refresh, MECH_OT_set_time_scale, MECH_OT_bake, MECH_OT_clear_bake,
)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
