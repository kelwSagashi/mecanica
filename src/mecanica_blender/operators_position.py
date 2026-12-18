"""Posicionar peças: passos fixos (mover/girar no mundo ou local), mover/girar no eixo da peça
com o mouse, e os atalhos de teclado."""
import math
import os

import bmesh
import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Vector

from . import solver
from .solver import AXIS_VEC

AXIS3 = [('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", ""),
         ('PIECE', "Eixo da peça", "O eixo de giro/deslizamento definido na peça")]


def _top_level(objs):
    sel = set(objs)
    out = []
    for o in objs:
        p, nested = o.parent, False
        while p is not None:
            if p in sel:
                nested = True
                break
            p = p.parent
        if not nested:
            out.append(o)
    return out


def piece_axis_world(obj):
    """Eixo da peça no mundo (eixo definido no addon, ou Z local para objetos comuns)."""
    m = obj.mech
    if m.role != 'NONE' and m.axis_space == 'WORLD':
        return AXIS_VEC[m.axis].copy()
    label = m.axis if m.role != 'NONE' else 'Z'
    return (obj.matrix_world.to_3x3().normalized() @ AXIS_VEC[label]).normalized()


def step_axis_world(obj, axis, space):
    if axis == 'PIECE':
        return piece_axis_world(obj)
    if space == 'LOCAL':
        return (obj.matrix_world.to_3x3().normalized() @ AXIS_VEC[axis]).normalized()
    return AXIS_VEC[axis].copy()


def _attach_children(scene):
    out = {}
    for l in scene.mech.links:
        if l.enabled and l.link_type == 'ATTACH' and l.source and l.target:
            out.setdefault(l.source.name, []).append(l.target)
    return out


class MECH_OT_step(bpy.types.Operator):
    """Move ou gira as peças selecionadas um passo (ajuste o tamanho do passo no painel Posicionar).
    Peças com movimento restrito só andam no próprio eixo"""
    bl_idname = "mech.step"
    bl_label = "Passo"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Ação", items=[('MOVE', "Mover", ""), ('ROTATE', "Girar", "")], default='MOVE')
    axis: EnumProperty(name="Eixo", items=AXIS3, default='X')
    direction: IntProperty(name="Sentido", default=1, min=-1, max=1)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    @classmethod
    def description(cls, context, props):
        acao = "Move" if props.mode == 'MOVE' else "Gira"
        eixo = "no eixo da peça" if props.axis == 'PIECE' else "em %s" % props.axis
        return "%s um passo %s (%s)" % (acao, eixo, "+" if props.direction >= 0 else "-")

    def execute(self, context):
        scene = context.scene
        s = scene.mech
        live = s.enabled
        amount = (s.move_step if self.mode == 'MOVE' else s.rotate_step) * (1 if self.direction >= 0 else -1)
        st = solver.get_state(scene)
        warnings = []
        drag_changed = False
        moved = {}

        objs = _top_level(list(context.selected_objects))
        needs_off = live and any(o.mech.role != 'NONE' and not (
            o.mech.is_motor and o.mech.motor_mode == 'DRAG') for o in objs)
        if needs_off:
            if not solver.require_sim_off(scene, self.report):
                return {'CANCELLED'}
            live = False
        for o in objs:
            m = o.mech
            v = step_axis_world(o, self.axis, s.step_space)
            if live and m.role not in {'NONE'}:
                kind = solver.dof_kind(o)
                if m.is_motor and m.motor_mode == 'DRAG' and kind is not None:
                    a = piece_axis_world(o)
                    same_kind = (kind == 'ROT') == (self.mode == 'ROTATE')
                    if not same_kind or abs(a.dot(v)) < 0.9:
                        warnings.append("%s só pode %s em %s" % (
                            o.name, "girar" if kind == 'ROT' else "deslizar", m.axis))
                        continue
                    q = st.drag_values.get(o.name, 0.0) + amount * (1 if a.dot(v) > 0 else -1)
                    st.drag_values[o.name] = solver.clamp_limits(o, q)
                    drag_changed = True
                    continue
                warnings.append("%s faz parte do mecanismo: desligue a simulação (Voltar ao repouso) "
                                "para posicioná-la, ou restrinja-a com 'Arrastar'" % o.name)
                continue
            W = o.matrix_world.copy()
            if self.mode == 'MOVE':
                D = Matrix.Translation(v * amount)
            else:
                p = W.translation
                D = Matrix.Translation(p) @ Matrix.Rotation(amount, 4, v) @ Matrix.Translation(-p)
            o.matrix_world = D @ W
            moved[o.name] = (o, D)

        # leva junto as peças presas (com a simulação ligada o próprio solver faz isso)
        if moved and not live and s.carry_attached:
            children = _attach_children(scene)
            queue = list(moved.values())
            while queue:
                src, D = queue.pop()
                for t in children.get(src.name, []):
                    if t.name in moved:
                        continue
                    anc, inside = t.parent, False
                    while anc is not None:
                        if anc.name in moved:
                            inside = True
                            break
                        anc = anc.parent
                    if not inside:
                        t.matrix_world = D @ t.matrix_world
                    moved[t.name] = (t, D)
                    queue.append((t, D))

        if moved and not live:
            context.view_layer.update()
            names = set(moved)
            for name in names:
                o = moved[name][0]
                stack = [o]
                while stack:                         # peça e filhos (ex.: partes de um rolamento)
                    x = stack.pop()
                    if x.mech.role != 'NONE':
                        solver.capture_rest(x)
                    stack.extend(x.children)
            for l in s.links:
                if l.link_type == 'ATTACH' and l.source and l.target and (
                        l.source.name in names or l.target.name in names):
                    solver.capture_attach(l)
            solver.invalidate()

        if drag_changed:
            fe = solver.solve_frame(scene, scene.frame_current, st)
            solver._apply(fe)
        if moved and live:
            solver.invalidate(clear_meshes=False)
        for w in warnings[:3]:
            self.report({'WARNING'}, w)
        return {'FINISHED'} if (moved or drag_changed) else {'CANCELLED'}


class MECH_OT_transform_on_axis(bpy.types.Operator):
    """Move ou gira a peça ativa com o mouse, preso ao eixo da peça (clique para confirmar)"""
    bl_idname = "mech.transform_on_axis"
    bl_label = "Mover/girar no eixo da peça"

    mode: EnumProperty(name="Ação", items=[('MOVE', "Mover", ""), ('ROTATE', "Girar", "")], default='MOVE')
    axis: EnumProperty(name="Eixo", items=AXIS3, default='PIECE')

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None

    def invoke(self, context, event):
        o = context.active_object
        m = o.mech
        if self.axis == 'PIECE':
            label = m.axis if m.role != 'NONE' else 'Z'
            orient = 'GLOBAL' if (m.role != 'NONE' and m.axis_space == 'WORLD') else 'LOCAL'
        else:
            label = self.axis
            orient = 'LOCAL' if context.scene.mech.step_space == 'LOCAL' else 'GLOBAL'
        ca = (label == 'X', label == 'Y', label == 'Z')
        if self.mode == 'MOVE':
            bpy.ops.transform.translate('INVOKE_DEFAULT', constraint_axis=ca, orient_type=orient)
        else:
            bpy.ops.transform.rotate('INVOKE_DEFAULT', orient_axis=label, constraint_axis=ca, orient_type=orient)
        return {'FINISHED'}

    def execute(self, context):
        return {'CANCELLED'}


class MECH_OT_copy_to_selected(bpy.types.Operator):
    """Copia as configurações mecânicas da peça ativa (tipo, eixo, dentes, módulo, motor, limites...)
    para todas as outras peças selecionadas"""
    bl_idname = "mech.copy_to_selected"
    bl_label = "Copiar configuração para selecionadas"
    bl_options = {'REGISTER', 'UNDO'}

    SKIP = {"rest_valid", "rest_matrix", "rna_type", "name", "pending_mesh", "pending_scale",
            "pending_center", "pending_rotate", "gen_kind"}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and len(context.selected_objects) >= 2

    def execute(self, context):
        src = context.active_object.mech
        keys = [p.identifier for p in src.bl_rna.properties if p.identifier not in self.SKIP]
        n = 0
        for o in context.selected_objects:
            if o is context.active_object:
                continue
            from . import generate
            generate._busy.add(o.name)
            try:
                for k in keys:
                    if k == 'gen_kind':
                        continue
                    try:
                        setattr(o.mech, k, getattr(src, k))
                    except Exception:
                        pass
            finally:
                generate._busy.discard(o.name)
            generate.regenerate(o)
            if not o.mech.rest_valid and o.mech.role != 'NONE':
                solver.capture_rest(o)
            n += 1
        solver.invalidate()
        self.report({'INFO'}, "Configuração copiada para %d peça(s)" % n)
        return {'FINISHED'}


class MECH_OT_generate_mesh(bpy.types.Operator):
    """Troca a malha da peça por uma malha gerada pelo addon com os valores do painel
    (depois disso, mudar dentes, módulo etc. refaz a malha na hora)"""
    bl_idname = "mech.generate_mesh"
    bl_label = "Usar malha gerada pelo addon"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.mech.role in {'GEAR', 'RACK', 'ROTOR', 'FIXED'}

    def execute(self, context):
        from . import generate
        o = context.active_object
        kind = {'GEAR': 'GEAR', 'RACK': 'RACK'}.get(o.mech.role, 'SHAFT')
        generate.new_generated_mesh(o, kind)
        solver.invalidate()
        return {'FINISHED'}


IMPORTERS = {
    ".obj": (("wm", "obj_import"), ("import_scene", "obj")),
    ".stl": (("wm", "stl_import"), ("import_mesh", "stl")),
    ".ply": (("wm", "ply_import"), ("import_mesh", "ply")),
    ".fbx": (("import_scene", "fbx"),),
    ".glb": (("import_scene", "gltf"),),
    ".gltf": (("import_scene", "gltf"),),
}


def import_mesh_file(filepath):
    """Importa um arquivo e devolve UMA malha (todas as malhas do arquivo juntas, já com as
    transformações aplicadas). Os objetos importados são apagados."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in IMPORTERS:
        raise ValueError("Formato não suportado: %s" % ext)
    before = set(bpy.data.objects)
    before_meshes = set(bpy.data.meshes)
    ok, last_err = False, None
    for mod, name in IMPORTERS[ext]:
        try:
            getattr(getattr(bpy.ops, mod), name)(filepath=filepath)
            ok = True
            break
        except Exception as e:
            last_err = e
    if not ok:
        raise RuntimeError("Não foi possível importar (%s). Verifique se o importador desse formato "
                           "está ativo em Preferences > Add-ons." % last_err)
    new = [o for o in bpy.data.objects if o not in before]
    bm = bmesh.new()
    for o in new:
        if o.type == 'MESH' and o.data is not None:
            tmp = o.data.copy()
            tmp.transform(o.matrix_world)
            bm.from_mesh(tmp)
            bpy.data.meshes.remove(tmp)
    name = os.path.splitext(os.path.basename(filepath))[0]
    result = bpy.data.meshes.new(name)
    bm.to_mesh(result)
    bm.free()
    result["mech_imported"] = True
    for o in new:
        bpy.data.objects.remove(o, do_unlink=True)
    try:
        bpy.context.view_layer.update()     # sincroniza a cena antes de mexer na seleção
    except Exception:
        pass
    for me in list(bpy.data.meshes):
        if me not in before_meshes and me is not result and me.users == 0:
            bpy.data.meshes.remove(me)
    if not len(result.vertices):
        bpy.data.meshes.remove(result)
        raise ValueError("O arquivo não tem malha")
    return result


def _clear_pending(obj):
    me = obj.mech.pending_mesh
    obj.mech.pending_mesh = None
    if me is not None and me.get("mech_imported") and me.users == 0:
        bpy.data.meshes.remove(me)


class MECH_OT_import_mesh(bpy.types.Operator, ImportHelper):
    """Importa uma malha de arquivo (OBJ, STL, FBX, glTF, PLY) para a peça ativa.
    Ela aparece em pré-visualização (laranja) antes de você aplicar"""
    bl_idname = "mech.import_mesh"
    bl_label = "Importar malha"
    bl_options = {'REGISTER', 'UNDO'}

    filter_glob: StringProperty(default="*.obj;*.stl;*.fbx;*.glb;*.gltf;*.ply", options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def execute(self, context):
        from . import preview
        target_name = context.active_object.name
        sel = [o.name for o in context.selected_objects]
        try:
            me = import_mesh_file(self.filepath)
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        target = bpy.data.objects.get(target_name)
        vl = context.view_layer
        vl.update()
        for name in sel:
            o = bpy.data.objects.get(name)
            if o is not None and o.name in vl.objects:
                o.select_set(True)
        if target.name in vl.objects:
            vl.objects.active = target
        _clear_pending(target)
        target.mech.pending_mesh = me
        preview.refresh(context)
        self.report({'INFO'}, "Malha '%s' carregada: confira a pré-visualização e clique em Aplicar" % me.name)
        return {'FINISHED'}


class MECH_OT_apply_pending(bpy.types.Operator):
    """Coloca a nova malha na peça (com centralizar/escala/girar)"""
    bl_idname = "mech.apply_pending"
    bl_label = "Aplicar malha"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.mech.pending_mesh is not None

    def execute(self, context):
        from . import preview
        o = context.active_object
        src = o.mech.pending_mesh
        new = src.copy()
        new.transform(preview.pending_adjust(o.mech, src))
        for k in ("mech_generated", "mech_imported"):
            if k in new:
                del new[k]
        new["mech_custom"] = True
        new.name = src.name
        old = o.data
        o.data = new
        if old is not None and old.users == 0:
            bpy.data.meshes.remove(old)
        _clear_pending(o)
        o.mech.gen_kind = 'NONE'
        solver._mesh_cache.clear()
        solver.invalidate()
        preview.refresh(context)
        return {'FINISHED'}


class MECH_OT_cancel_pending(bpy.types.Operator):
    """Descarta a malha em pré-visualização"""
    bl_idname = "mech.cancel_pending"
    bl_label = "Cancelar"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from . import preview
        o = context.active_object
        if o is not None:
            _clear_pending(o)
        preview.refresh(context)
        return {'FINISHED'}


_classes = (MECH_OT_step, MECH_OT_transform_on_axis, MECH_OT_copy_to_selected, MECH_OT_generate_mesh,
            MECH_OT_import_mesh, MECH_OT_apply_pending, MECH_OT_cancel_pending)


# ---------------------------------------------------------------- menus (clicáveis)

def _step_items(layout, mode):
    for ax in ('X', 'Y', 'Z'):
        row = layout.row(align=True)
        for d, sym in ((1, "+"), (-1, "−")):
            op = row.operator("mech.step", text="%s %s %s" % ("Mover" if mode == 'MOVE' else "Girar", ax, sym),
                              icon='TRIA_RIGHT' if d > 0 else 'TRIA_LEFT')
            op.mode, op.axis, op.direction = mode, ax, d
    row = layout.row(align=True)
    for d, sym in ((1, "+"), (-1, "−")):
        op = row.operator("mech.step", text="No eixo da peça %s" % sym)
        op.mode, op.axis, op.direction = mode, 'PIECE', d


class MECH_MT_rotate(bpy.types.Menu):
    bl_label = "Girar peça"
    bl_idname = "MECH_MT_rotate"

    def draw(self, context):
        layout = self.layout
        op = layout.operator("mech.transform_on_axis", text="Girar no eixo da peça (mouse)", icon='DRIVER_ROTATIONAL_DIFFERENCE')
        op.mode, op.axis = 'ROTATE', 'PIECE'
        for ax in ('X', 'Y', 'Z'):
            op = layout.operator("mech.transform_on_axis", text="Girar em %s (mouse)" % ax)
            op.mode, op.axis = 'ROTATE', ax
        layout.separator()
        layout.label(text="Um passo (%.0f°):" % math.degrees(context.scene.mech.rotate_step))
        _step_items(layout, 'ROTATE')


class MECH_MT_move_axis(bpy.types.Menu):
    bl_label = "Mover no eixo"
    bl_idname = "MECH_MT_move_axis"

    def draw(self, context):
        layout = self.layout
        op = layout.operator("mech.transform_on_axis", text="Mover no eixo da peça (mouse)", icon='MOUSE_MOVE')
        op.mode, op.axis = 'MOVE', 'PIECE'
        for ax in ('X', 'Y', 'Z'):
            op = layout.operator("mech.transform_on_axis", text="Mover só em %s (mouse)" % ax)
            op.mode, op.axis = 'MOVE', ax


class MECH_MT_step(bpy.types.Menu):
    bl_label = "Posicionar no mundo (passo)"
    bl_idname = "MECH_MT_step"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mech
        layout.label(text="Passo: %.4g (%s)" % (s.move_step, "mundo" if s.step_space == 'WORLD' else "local"))
        _step_items(layout, 'MOVE')


class MECH_MT_main(bpy.types.Menu):
    bl_label = "Mecânica"
    bl_idname = "MECH_MT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mech
        layout.prop(s, "enabled", text="Simulação ao vivo")
        layout.separator()
        layout.menu("MECH_MT_rotate", icon='DRIVER_ROTATIONAL_DIFFERENCE')
        layout.menu("MECH_MT_move_axis", icon='EMPTY_SINGLE_ARROW')
        layout.menu("MECH_MT_step", icon='GRID')
        layout.separator()
        layout.operator("mech.mesh_with_active", icon='SNAP_ON')
        layout.operator("mech.attach", icon='PINNED')
        layout.operator("mech.bearing_to_shaft", icon='MESH_TORUS')
        layout.operator("mech.detach", icon='UNPINNED')
        layout.operator("mech.copy_to_selected", icon='COPYDOWN')
        layout.operator("mech.import_mesh", text="Importar malha para a peça...", icon='IMPORT')
        layout.separator()
        layout.operator("mech.capture_rest", text="Gravar repouso (selecionadas)", icon='PINNED').selected_only = True
        layout.operator("mech.restore_rest", icon='LOOP_BACK')


def _context_menu(self, context):
    self.layout.separator()
    self.layout.menu("MECH_MT_main", icon='MOD_BUILD')


def _header_menu(self, context):
    if context.mode == 'OBJECT':
        self.layout.menu("MECH_MT_main")


_menus = (MECH_MT_rotate, MECH_MT_move_axis, MECH_MT_step, MECH_MT_main)


def register():
    for c in _classes + _menus:
        bpy.utils.register_class(c)
    bpy.types.VIEW3D_MT_object_context_menu.append(_context_menu)
    bpy.types.VIEW3D_MT_editor_menus.append(_header_menu)


def unregister():
    bpy.types.VIEW3D_MT_editor_menus.remove(_header_menu)
    bpy.types.VIEW3D_MT_object_context_menu.remove(_context_menu)
    for c in reversed(_classes + _menus):
        bpy.utils.unregister_class(c)
