"""Pré-visualização (laranja) da malha que vai substituir a da peça ativa, e cálculos de
posição para engrenar uma peça nova na peça ativa."""
import math

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import gears, parts, solver
from .solver import AXIS_VEC, ZERO_DIR, pitch_radius, gear_ext, gear_int

_pcache = {"key": None, "verts": None, "tris": None, "edges": None, "batches": None}   # malha a trocar
_handle = None
_pending = False


# ---------------------------------------------------------------- posição da peça nova

def _frame_rotation(axis_label, n, u):
    third = n.cross(u).normalized()
    cols = [None, None, None]
    idx = {'X': 0, 'Y': 1, 'Z': 2}
    cols[idx[axis_label]] = n
    zl = ZERO_DIR[axis_label]
    cols[idx['X' if zl.x else ('Y' if zl.y else 'Z')]] = u
    for i in range(3):
        if cols[i] is None:
            cols[i] = third
    return Matrix((cols[0], cols[1], cols[2])).transposed()


def _world_frame(obj):
    W = obj.matrix_world
    R = W.to_3x3().normalized()
    n = (R @ AXIS_VEC[obj.mech.axis]).normalized()
    u = (R @ ZERO_DIR[obj.mech.axis]).normalized()
    if obj.mech.axis_space == 'WORLD':
        u = u - AXIS_VEC[obj.mech.axis] * u.dot(AXIS_VEC[obj.mech.axis])
        u = u.normalized() if u.length > 1e-9 else ZERO_DIR[obj.mech.axis].copy()
        n = AXIS_VEC[obj.mech.axis].copy()
    s = W.to_scale()
    return W.translation.copy(), n, u, (abs(s.x) + abs(s.y) + abs(s.z)) / 3.0


def engaged_matrix(active, teeth, module, internal, angle, rack_offset=0.0, inside=False, shift=0.0):
    """Matriz no mundo para uma engrenagem nova (eixo Z, dente 0 em +X) engrenada na peça ativa.
    inside=True: dentro dos dentes internos da ativa. Retorna None se não der para engrenar."""
    if active is None or active.mech.role not in {'GEAR', 'RACK'} or teeth < 3:
        return None
    c1, n1, u1, s1 = _world_frame(active)
    tau2 = 2 * math.pi / teeth
    r2 = (teeth / 2.0 + (0.0 if internal else shift)) * module
    if active.mech.role == 'RACK':
        if internal:
            return None
        p = math.pi * active.mech.module * s1
        dR, up = n1, u1
        normal = dR.cross(up).normalized()
        k = round(rack_offset / p) if p > 0 else 0
        center = c1 + dR * (k * p) + up * r2
        R = Matrix.Rotation(-math.pi / 2.0 + tau2 / 2.0, 3, normal) @ _frame_rotation('Z', normal, dR)
        return Matrix.LocRotScale(center, R, None)
    v1 = n1.cross(u1).normalized()
    ga_ext, ga_int = gear_ext(active), gear_int(active)
    direction = u1 * math.cos(angle) + v1 * math.sin(angle)
    base = _frame_rotation('Z', n1, u1)
    if internal:                                        # coroa nova em volta do pinhão ativo
        if not ga_ext:
            return None
        tau1, r1 = 2 * math.pi / ga_ext[0], ga_ext[2] * s1
        if r2 <= r1:
            return None
        center = c1 - direction * (r2 - r1)
        theta = angle - tau2 * ((angle / tau1) % 1.0)
    elif ga_int and (inside or not ga_ext):             # pinhão dentro dos dentes internos da ativa
        tau1, r1 = 2 * math.pi / ga_int[0], ga_int[2] * s1
        if r2 >= r1:
            return None
        center = c1 + direction * (r1 - r2)
        theta = angle - tau2 * ((angle / tau1) % 1.0)
    elif ga_ext:                                        # externa com externa
        tau1, r1 = 2 * math.pi / ga_ext[0], ga_ext[2] * s1
        center = c1 + direction * (r1 + r2)
        theta = angle + math.pi - tau2 * (0.5 - (angle / tau1) % 1.0)
    else:
        return None
    return Matrix.LocRotScale(center, Matrix.Rotation(theta, 3, n1) @ base, None)


def shaft_frame(shaft):
    """(centro, eixo) de um eixo/peça rotativa para montar rolamento."""
    if shaft is None:
        return None
    if shaft.mech.role != 'NONE':
        c, a, _, _ = _world_frame(shaft)
    else:
        W = shaft.matrix_world
        c, a = W.translation.copy(), (W.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
    return c, a


def pending_adjust(m, mesh):
    """Ajuste aplicado à malha nova (centralizar, escala, girar)."""
    A = Matrix.Identity(4)
    if m.pending_center and mesh is not None and len(mesh.vertices):
        lo = Vector((min(v.co.x for v in mesh.vertices), min(v.co.y for v in mesh.vertices),
                     min(v.co.z for v in mesh.vertices)))
        hi = Vector((max(v.co.x for v in mesh.vertices), max(v.co.y for v in mesh.vertices),
                     max(v.co.z for v in mesh.vertices)))
        A = Matrix.Translation(-(lo + hi) / 2)
    rot = {'X90': ('X', 90), 'Y90': ('Y', 90), 'Z90': ('Z', 90), 'X-90': ('X', -90), 'Y-90': ('Y', -90)}
    if m.pending_rotate in rot:
        ax, deg = rot[m.pending_rotate]
        A = Matrix.Rotation(math.radians(deg), 4, ax) @ A
    return Matrix.Scale(m.pending_scale, 4) @ A


def _pending_key(context):
    o = context.active_object
    if o is None or o.mech.pending_mesh is None:
        return None
    me = o.mech.pending_mesh
    return (o.name, me.name, len(me.vertices), len(me.polygons))


def _refresh_pending(context):
    key = _pending_key(context)
    if key == _pcache["key"]:
        return
    if key is None:
        _pcache.update(key=None, verts=None, tris=None, edges=None, batches=None)
        return
    me = context.active_object.mech.pending_mesh
    me.calc_loop_triangles()
    _pcache.update(key=key, verts=[tuple(v.co) for v in me.vertices],
                   tris=[tuple(t.vertices) for t in me.loop_triangles],
                   edges=[tuple(e.vertices) for e in me.edges], batches=None)


def refresh(context=None):
    """Recalcula a pré-visualização da malha a trocar."""
    global _pending
    _pending = False
    context = context or bpy.context
    if getattr(context, "scene", None) is None:
        return None
    try:
        _refresh_pending(context)
    except Exception as ex:
        print("[Mecânica] pré-visualização da malha:", ex)
    _redraw()
    return None


def schedule_refresh():
    global _pending
    if _pending:
        return
    _pending = True
    try:
        bpy.app.timers.register(refresh, first_interval=0.0)
    except Exception:
        _pending = False


def _redraw():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


# ---------------------------------------------------------------- desenho

def _shader():
    for name in ('UNIFORM_COLOR', '3D_UNIFORM_COLOR'):
        try:
            return gpu.shader.from_builtin(name)
        except Exception:
            continue
    return None


def _draw_cache(cache, sh, M, face_rgba, line_rgba):
    if cache["batches"] is None:
        cache["batches"] = (
            batch_for_shader(sh, 'TRIS', {"pos": cache["verts"]}, indices=cache["tris"]),
            batch_for_shader(sh, 'LINES', {"pos": cache["verts"]}, indices=cache["edges"]))
    tri_b, line_b = cache["batches"]
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_mask_set(False)
    gpu.state.depth_test_set('LESS_EQUAL')
    with gpu.matrix.push_pop():
        gpu.matrix.multiply_matrix(M)
        sh.bind()
        sh.uniform_float("color", face_rgba)
        tri_b.draw(sh)
        gpu.state.depth_test_set('NONE')
        sh.uniform_float("color", line_rgba)
        line_b.draw(sh)
    gpu.state.depth_test_set('NONE')
    gpu.state.depth_mask_set(True)
    gpu.state.blend_set('NONE')


def _draw():
    try:
        context = bpy.context
        if context.mode != 'OBJECT':
            return
        if _pending_key(context) != _pcache["key"]:
            schedule_refresh()
        if not _pcache["verts"]:
            return
        o = context.active_object
        if o is None or o.mech.pending_mesh is None:
            return
        sh = _shader()
        if sh is None:
            return
        M = o.matrix_world @ pending_adjust(o.mech, o.mech.pending_mesh)
        _draw_cache(_pcache, sh, M, (1.0, 0.55, 0.1, 0.25), (1.0, 0.6, 0.15, 0.6))
    except Exception as e:
        print("[Mecânica] desenho da pré-visualização:", e)


def register():
    global _handle
    if _handle is None and not bpy.app.background:
        _handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
    _pcache.update(key=None, verts=None, tris=None, edges=None, batches=None)
