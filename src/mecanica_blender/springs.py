"""Mola helicoidal que comprime/estica de verdade.

A mola fica parada no lugar dela (base na origem, eixo = Z local) e a ponta de cima segue um ponto
de outra peça (ex.: o prato da válvula). A cada frame a malha é refeita com o comprimento atual
(mesma quantidade de vértices, só as posições mudam: é rápido).
"""
import math

import bpy
import numpy as np
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

_SEG = 10         # lados do arame
_PER_TURN = 28    # pontos por volta


def target_point(obj):
    m = obj.mech
    t = m.sp_target
    if t is None:
        return None
    return t.matrix_world @ Vector((getattr(m, "sp_target_x", 0.0), getattr(m, "sp_target_y", 0.0), m.sp_target_z))


def anchor_world(obj):
    """Ponto (mundo) da ponta fixa, ou None se a ponta fixa não é posicionada."""
    m = obj.mech
    if not getattr(m, "sp_anchor_on", False):
        return None
    p = Vector((m.sp_anchor_x, m.sp_anchor_y, m.sp_anchor_z))
    if m.sp_anchor is not None and m.sp_anchor != obj:
        return m.sp_anchor.matrix_world @ p
    return p


def set_anchor_world(obj, w):
    """Escreve as coordenadas da ponta fixa para ficar no ponto w (mundo)."""
    m = obj.mech
    a = m.sp_anchor if (m.sp_anchor is not None and m.sp_anchor != obj) else None
    p = a.matrix_world.inverted() @ w if a is not None else w
    # escreve direto (sem disparar os updates)
    m["sp_anchor_x"], m["sp_anchor_y"], m["sp_anchor_z"] = p.x, p.y, p.z
    obj["mech_sp_anchor_w"] = list(w)


def aim(obj):
    """Coloca a base da mola na ponta fixa e vira o eixo Z para a ponta que se move."""
    b = anchor_world(obj)
    if b is None:
        return
    obj["mech_sp_anchor_w"] = list(b)
    mw = obj.matrix_world
    R = mw.to_3x3()
    sc = mw.to_scale()
    p = target_point(obj)
    if p is None:
        z = (R @ Vector((0, 0, 1))).normalized()
    else:
        z = p - b
        if z.length < 1e-9:
            return
        z.normalize()
    x = (R @ Vector((1, 0, 0))).normalized()
    x = x - z * x.dot(z)
    if x.length < 1e-6:
        x = z.orthogonal()
    x.normalize()
    y = z.cross(x)
    M = Matrix.Translation(b) @ Matrix((x, y, z)).transposed().to_4x4() @ Matrix.Diagonal((sc.x, sc.y, sc.z, 1.0))
    if max(abs(M[i][j] - mw[i][j]) for i in range(4) for j in range(4)) > 1e-7:
        obj.matrix_world = M


def current_length(obj):
    m = obj.mech
    p = target_point(obj)
    if p is None:
        return max(m.sp_free, 1e-4)
    loc = obj.matrix_world.inverted() @ p
    return max(loc.z, m.sp_wire * max(m.sp_turns, 1.0) * 1.02)


def _helix(m, length):
    """Pontos do eixo do arame: espiras fechadas nas pontas e passo uniforme no meio."""
    turns = max(m.sp_turns, 1.0)
    dead = min(max(m.sp_dead, 0.0), turns / 3.0)
    n = int(turns * _PER_TURN)
    w = max(m.sp_wire, 1e-5)
    r = max(m.sp_r, w)
    z_dead = w * dead                     # altura ocupada pelas espiras fechadas de cada ponta
    active = max(turns - 2 * dead, 1e-3)
    span = max(length - w - 2 * z_dead, 0.0)
    pts = []
    for k in range(n + 1):
        t = turns * k / n
        if t < dead:
            z = w / 2 + w * t
        elif t > turns - dead:
            z = length - w / 2 - w * (turns - t)
        else:
            z = w / 2 + z_dead + span * (t - dead) / active
        a = 2 * math.pi * t
        pts.append((r * math.cos(a), r * math.sin(a), z))
    if getattr(m, "sp_hooks", False):
        # ganchos: um laço em cada ponta (mola de tração)
        def hook(z0, sgn, a_end):
            """Laço de raio r num plano que passa pelo eixo, começando na ponta da última espira."""
            ca, sa = math.cos(a_end), math.sin(a_end)
            cz = z0 + sgn * 1.3 * r
            out = []
            for k in range(13):
                u = math.radians(270.0) * k / 12
                x = r * math.cos(u)
                zz = cz + sgn * r * math.sin(u)
                out.append((x * ca, x * sa, zz))
            return out
        a0 = 0.0
        a1 = 2 * math.pi * turns
        bot = hook(pts[0][2], -1.0, a0)
        top = hook(pts[-1][2], 1.0, a1)
        pts = list(reversed(bot)) + pts + top
    return np.array(pts)


def _tube_verts(path, rad):
    """Anéis do arame com referencial transportado de um ponto ao outro (sem torção nem viradas)."""
    n = len(path)
    out = np.zeros((n * _SEG, 3))
    ang = np.array([2 * math.pi * k / _SEG for k in range(_SEG)])
    ca, sa = np.cos(ang)[:, None], np.sin(ang)[:, None]
    u_prev = None
    for i in range(n):
        a = path[min(i + 1, n - 1)] - path[max(i - 1, 0)]
        a = a / (np.linalg.norm(a) or 1.0)
        if u_prev is None:
            u = np.cross(a, (0.0, 0.0, 1.0))
            if np.linalg.norm(u) < 1e-6:
                u = np.cross(a, (1.0, 0.0, 0.0))
        else:
            u = u_prev - a * np.dot(u_prev, a)
            if np.linalg.norm(u) < 1e-9:
                u = np.cross(a, (1.0, 0.0, 0.0))
        u = u / np.linalg.norm(u)
        v = np.cross(a, u)
        u_prev = u
        out[i * _SEG:(i + 1) * _SEG] = path[i] + (u[None, :] * ca + v[None, :] * sa) * rad
    return out


def build_spring(mesh, m, length=None):
    """Malha completa (chamada pelo gerador)."""
    import bmesh
    from . import parts
    L = length if length is not None else max(m.sp_free, 1e-4)
    path = _helix(m, L)
    V = _tube_verts(path, max(m.sp_wire, 1e-5) / 2.0)
    bm = bmesh.new()
    vs = [bm.verts.new(tuple(v)) for v in V]
    n = len(path)
    for i in range(n - 1):
        for k in range(_SEG):
            j = (k + 1) % _SEG
            bm.faces.new((vs[i * _SEG + k], vs[i * _SEG + j], vs[(i + 1) * _SEG + j], vs[(i + 1) * _SEG + k]))
    bm.faces.new([vs[k] for k in reversed(range(_SEG))])
    bm.faces.new([vs[(n - 1) * _SEG + k] for k in range(_SEG)])
    parts._finish(bm, mesh, 60.0)


def update_spring(obj, force=False):
    """Só move os vértices para o comprimento atual."""
    m = obj.mech
    aim(obj)
    L = current_length(obj)
    if not force and abs(obj.get("mech_sp_len", -1.0) - L) < 1e-7:
        return
    path = _helix(m, L)
    V = _tube_verts(path, max(m.sp_wire, 1e-5) / 2.0)
    me = obj.data
    if len(me.vertices) != len(V):
        from . import generate
        generate.regenerate(obj)
        return
    me.vertices.foreach_set("co", V.ravel())
    me.update()
    obj["mech_sp_len"] = L


def springs(scene):
    return [o for o in scene.objects if o.type == 'MESH' and o.mech.gen_kind == 'SPRING']


@persistent
def _on_frame(scene, *args):
    for o in springs(scene):
        try:
            update_spring(o)
        except Exception as e:
            print("[Mechanics] spring %s: %s" % (o.name, e))


@persistent
def _on_depsgraph(scene, depsgraph):
    if not any(u.is_updated_transform for u in depsgraph.updates):
        return
    for o in springs(scene):
        try:
            update_spring(o)
        except Exception:
            pass


def register():
    bpy.app.handlers.frame_change_post.append(_on_frame)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    for lst, fn in ((bpy.app.handlers.frame_change_post, _on_frame),
                    (bpy.app.handlers.depsgraph_update_post, _on_depsgraph)):
        if fn in lst:
            lst.remove(fn)
