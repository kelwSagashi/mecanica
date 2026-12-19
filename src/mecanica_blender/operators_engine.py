"""Operadores de motor (virabrequim, pistões, bielas, contrapesos), rolamentos, eixos,
prender peças e restringir movimento a um eixo."""
import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from . import generate, loops, parts, solver
from .operators import new_link, _find_link, _world_frame
from .properties import AXIS_ITEMS, AXIS_SPACE_ITEMS
from .solver import AXIS_VEC
from .i18n import PROP_CTX, tr

INLINE_ANGLES = {
    1: [0], 2: [0, 180], 3: [0, 120, 240], 4: [0, 180, 180, 0], 5: [0, 144, 288, 72, 216],
    6: [0, 120, 240, 240, 120, 0], 8: [0, 180, 90, 270, 270, 90, 180, 0],
}


def throw_angles(n):
    return INLINE_ANGLES.get(n) or [i * 360.0 / n for i in range(n)]


def _link_obj(coll, name, data=None):
    obj = bpy.data.objects.new(name, data)
    coll.objects.link(obj)
    return obj


def _set_parent_keep(child, parent):
    mw = child.matrix_world.copy()
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()
    child.matrix_world = mw


def _new_collection(context, name):
    coll = bpy.data.collections.new(name)
    context.scene.collection.children.link(coll)
    return coll


def make_bearing(context, coll, r_in, r_out, width, matrix_world, n_balls=0, name="Bearing"):
    """Cria rolamento de esferas: Empty raiz + anel interno (gira) + anel externo (fixo) + esferas/gaiola.
    Retorna (raiz, interno, externo, esferas)."""
    me_i = bpy.data.meshes.new(name + "_Inner")
    me_o = bpy.data.meshes.new(name + "_Outer")
    me_b = bpy.data.meshes.new(name + "_Balls")
    n, gamma = parts.build_bearing(me_i, me_o, me_b, r_in, r_out, width, n_balls)
    root = _link_obj(coll, name)
    root.empty_display_type = 'CIRCLE'
    root.empty_display_size = r_out * 1.1
    root.matrix_world = matrix_world
    root["mech_bearing"] = True
    root["mech_r_in"] = r_in
    root["mech_r_out"] = r_out
    root["mech_width"] = width
    root["mech_n_balls"] = n_balls
    objs = []
    for me, tag, role in ((me_i, 'INNER', 'ROTOR'), (me_o, 'OUTER', 'FIXED'), (me_b, 'BALLS', 'ROTOR')):
        o = _link_obj(coll, me.name, me)
        o.parent = root
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_basis = Matrix.Identity(4)
        o["mech_bearing_part"] = tag
        o.mech.axis = 'Z'
        o.mech.radius = r_in if tag == 'INNER' else (r_out if tag == 'OUTER' else (r_in + r_out) / 2)
        o.mech.thickness = width
        o.mech.role = role
        objs.append(o)
    inner, outer, balls = objs
    context.view_layer.update()
    for o in objs:
        solver.capture_rest(o)
    l = new_link(context.scene, 'BEARING', inner, balls)
    l.bearing_outer = outer
    l.bearing_ratio = gamma
    l.name = name + " (balls)"
    return root, inner, outer, balls


def bearing_root(obj):
    while obj is not None:
        if obj.get("mech_bearing"):
            return obj
        obj = obj.parent
    return None


def bearing_part(root, tag):
    for c in root.children:
        if c.get("mech_bearing_part") == tag:
            return c
    return None


def bearing_link(scene, inner):
    for l in scene.mech.links:
        if l.link_type == 'BEARING' and l.source == inner:
            return l
    return None


def rebuild_bearing(context, root, r_in, r_out=None, width=None):
    """Refaz as malhas do rolamento com novas medidas (ex.: para caber no eixo)."""
    if r_out is None:
        r_out = r_in * root.get("mech_r_out", 2 * r_in) / max(root.get("mech_r_in", r_in), 1e-9)
    if width is None:
        width = root.get("mech_width", r_in)
    parts_by_tag = {t: bearing_part(root, t) for t in ('INNER', 'OUTER', 'BALLS')}
    if any(o is None for o in parts_by_tag.values()):
        return False
    meshes = {t: bpy.data.meshes.new(o.data.name) for t, o in parts_by_tag.items()}
    n, gamma = parts.build_bearing(meshes['INNER'], meshes['OUTER'], meshes['BALLS'],
                                   r_in, r_out, width, int(root.get("mech_n_balls", 0)))
    for t, o in parts_by_tag.items():
        old = o.data
        o.data = meshes[t]
        if old.users == 0:
            bpy.data.meshes.remove(old)
        o.mech.thickness = width
    parts_by_tag['INNER'].mech.radius = r_in
    parts_by_tag['OUTER'].mech.radius = r_out
    root["mech_r_in"], root["mech_r_out"], root["mech_width"] = r_in, r_out, width
    root.empty_display_size = r_out * 1.1
    l = bearing_link(context.scene, parts_by_tag['INNER'])
    if l is not None:
        l.bearing_ratio = gamma
    solver.invalidate()
    return True


def shaft_radius(shaft, point=None):
    """Raio do eixo: o da seção que fica em 'point' (eixo por seções), o valor do addon
    (eixo/peça rotativa) ou medido na malha em volta do eixo."""
    m = shaft.mech
    if m.role in {'ROTOR', 'FIXED'} and len(m.shaft_sections):
        from .gears import section_radius
        from .generate import sections_of
        secs = sections_of(m)
        W = shaft.matrix_world
        sc = (abs(W.to_scale().x) + abs(W.to_scale().y) + abs(W.to_scale().z)) / 3.0
        z_local = 0.0
        if point is not None:
            ax = AXIS_VEC[m.axis]
            z_local = ax.dot(W.inverted_safe() @ Vector(point))
        total = sum(max(s_["length"], 1e-4) for s_ in secs)
        z = -total / 2.0
        pick = secs[0]
        for sec in secs:
            L = max(sec["length"], 1e-4)
            if z - 1e-9 <= z_local <= z + L + 1e-9:
                pick = sec
                break
            z += L
        else:
            pick = secs[0] if z_local < 0 else secs[-1]
        if pick["kind"] == 'GEAR':
            return (pick["teeth"] / 2.0 - 1.25) * pick["module"] * sc
        return pick["radius"] * sc
    if m.role in {'ROTOR', 'FIXED'} and m.radius > 0:
        return m.radius
    if shaft.type != 'MESH' or not shaft.data.vertices:
        return None
    ax = AXIS_VEC[m.axis] if m.role != 'NONE' else Vector((0, 0, 1))
    s = shaft.matrix_world.to_scale()
    best = 0.0
    for v in shaft.data.vertices:
        c = Vector((v.co.x * s.x, v.co.y * s.y, v.co.z * s.z))
        best = max(best, (c - ax * c.dot(ax)).length)
    return best or None


def mount_bearing(context, shaft, root):
    """Monta o rolamento no eixo: o rolamento inteiro acompanha o eixo sem girar junto,
    o anel interno gira com o eixo e as esferas giram na velocidade da gaiola."""
    scene = context.scene
    inner = bearing_part(root, 'INNER')
    # remove montagens antigas deste rolamento
    for i in reversed(range(len(scene.mech.links))):
        l = scene.mech.links[i]
        if l.link_type in {'ATTACH', 'COAXIAL'} and (l.target in (root, inner)):
            scene.mech.links.remove(i)
    l = new_link(scene, 'ATTACH', shaft, root)
    l.name = "%s on %s" % (root.name, shaft.name)
    l.attach_mode = 'CARRIER'
    context.view_layer.update()
    solver.capture_attach(l)
    if inner is not None and solver.dof_kind(shaft) == 'ROT':
        c = new_link(scene, 'COAXIAL', shaft, inner)
        c.name = "%s rotates with %s" % (inner.name, shaft.name)
    scene.mech.active_link = len(scene.mech.links) - 1
    return l


def attach(context, base, part):
    """Prende `part` a `base` mantendo a posição atual. Retorna a conexão."""
    l = _find_link(context.scene, base, part)
    if l is None or l.link_type != 'ATTACH':
        l = new_link(context.scene, 'ATTACH', base, part)
        l.name = "%s attached to %s" % (part.name, base.name)
    context.view_layer.update()
    solver.capture_attach(l)
    return l


class _PauseSim:
    def __init__(self, scene):
        self.scene = scene

    def __enter__(self):
        self.was = self.scene.mech.enabled
        self.scene.mech.enabled = False

    def __exit__(self, *a):
        self.scene.mech.enabled = self.was


# ------------------------------------------------------------------ motor

ENGINE_TAG = "mech_engine_root"


def engine_root(obj):
    """Empty raiz do motor ao qual o objeto pertence (ou None)."""
    if obj is None:
        return None
    if obj.mech_engine.is_engine:
        return obj
    name = obj.get(ENGINE_TAG)
    if name:
        r = bpy.data.objects.get(name)
        if r is not None and r.mech_engine.is_engine:
            return r
    return None


def engine_layout(p):
    """Calcula moentes e cilindros. Funciona com qualquer número de cilindros (1 a 16),
    em linha, em V ou boxer (com número ímpar, o último moente fica com um cilindro só)."""
    N, bore = p.cylinders, p.bore
    r = p.stroke / 2.0
    rj = max(r * 0.45, bore * 0.16)
    if getattr(p, "crank_journal_r", 0.0) > 0.0:
        rj = p.crank_journal_r
    rpin = p.crank_pin_r if getattr(p, "crank_pin_r", 0.0) > 0.0 else rj * 0.85
    wt = p.crank_web_t if getattr(p, "crank_web_t", 0.0) > 0.0 else bore * 0.13
    rod_w = bore * 0.22
    spacing = bore * 1.3
    throws, cyls = [], []
    if p.layout_type == 'INLINE':
        for i, a in enumerate(throw_angles(N)):
            throws.append((i * spacing, math.radians(a), rod_w * 1.2))
            cyls.append((i * spacing, 0.0, i))
    elif p.layout_type == 'V':
        half = p.bank_angle / 2
        nt = (N + 1) // 2
        for i, a in enumerate(throw_angles(nt)):
            x = i * spacing
            throws.append((x, math.radians(a), rod_w * 2.5))
            cyls.append((x - rod_w * 0.62, half, i))
            if len(cyls) < N:
                cyls.append((x + rod_w * 0.62, -half, i))
    else:  # BOXER
        k = 0
        for a in throw_angles((N + 1) // 2):
            for beta, extra in ((math.pi / 2, 0.0), (-math.pi / 2, math.pi)):
                if len(cyls) >= N:
                    break
                x = k * spacing * 0.62
                throws.append((x, math.radians(a) + extra, rod_w * 1.2))
                cyls.append((x, beta, k))
                k += 1
    first, last = throws[0], throws[-1]
    jl = max(wt * 2.2, spacing * 0.28)
    if getattr(p, "crank_journal_len", 0.0) > 0.0:
        jl = p.crank_journal_len
    x_min = first[0] - first[2] / 2 - wt - jl
    x_max = last[0] + last[2] / 2 + wt + jl
    x0 = (x_min + x_max) / 2
    return dict(
        throws=[(x - x0, th, pl) for x, th, pl in throws], cyls=[(x - x0, b, i) for x, b, i in cyls],
        x_min=x_min - x0, x_max=x_max - x0, r=r, rj=rj, rpin=rpin, wt=wt, rod_w=rod_w,
        wrist_r=p.pis_pin_r if getattr(p, "pis_pin_r", 0.0) > 0.0 else rpin * 0.55, jl=jl)


def _auto(v, default):
    return v if v > 0.0 else default


def crank_options(p, g):
    """Opções de forma do virabrequim a partir do Empty do motor (0 = automático)."""
    rj, rpin, wt, r = g['rj'], g['rpin'], g['wt'], g['r']
    return dict(web=p.crank_web, web_w=_auto(p.crank_web_w, rpin * 2.7 if p.crank_web == 'RECT' else 0.0),
                web_r=p.crank_web_r, holes=p.crank_holes, hole_r=p.crank_hole_r, pin_bore=p.crank_pin_bore,
                nose_r=_auto(p.crank_nose_r, rj * 0.7), nose_len=_auto(p.crank_nose_len, rj * 1.4),
                flange=p.crank_flange, flange_r=_auto(p.crank_flange_r, rj * 2.4),
                flange_t=_auto(p.crank_flange_t, wt))


def counterweight_places(p, x, pl, wt, rod_w=0.0):
    """Centros (x) e espessura dos contrapesos de um moente: no braço, dentro, fora ou dos dois lados.
    Dentro: a espessura automática deixa livre o espaço da biela no meio do moente."""
    side = getattr(p, "cw_side", 'WEB')
    if side == 'WEB':
        t = _auto(p.cw_t, wt * 1.04)
        return [x - (pl / 2 + wt / 2), x + (pl / 2 + wt / 2)], t
    t_out = _auto(p.cw_t, wt * 0.6)
    t_in = t_out
    if side in {'INSIDE', 'BOTH'}:
        free = max((pl - rod_w) / 2.0 * 0.9, pl * 0.05)     # entre o braço e a biela
        if p.cw_t <= 0:
            t_in = min(t_in, free)
        t_in = min(t_in, pl / 2.0 * 0.98)
    xs, ts = [], []
    for sg in (-1.0, 1.0):
        if side in {'INSIDE', 'BOTH'}:
            xs.append(x + sg * (pl / 2 - t_in / 2))       # face de dentro do braço
            ts.append(t_in)
        if side in {'OUTSIDE', 'BOTH'}:
            xs.append(x + sg * (pl / 2 + wt + t_out / 2))  # face de fora do braço
            ts.append(t_out)
    return xs, ts


def crank_sweep(p, g):
    """Raio até onde o virabrequim (braços e contrapesos) chega ao girar."""
    r, rpin, rj = g['r'], g['rpin'], g['rj']
    if p.crank_web == 'ROUND':
        R = _auto(p.crank_web_r, r + rpin * 1.6)
    elif p.crank_web == 'TEARDROP':
        R = max(_auto(p.crank_web_r, rj * 1.7), r + _auto(p.crank_web_w / 2.0, rpin * 1.35))
    else:
        R = math.hypot(r + rpin * 1.25, _auto(p.crank_web_w, rpin * 2.7) / 2)
    if p.counterweights:
        R = max(R, _auto(p.cw_r, r + rpin * 0.35))
    return R


def piston_options(p):
    b = p.bore
    return dict(top=_auto(p.pis_top, b * 0.45), skirt=_auto(p.pis_skirt, b * 0.30), crown=p.pis_crown,
                crown_h=_auto(p.pis_crown_h, b * 0.08), hollow=p.pis_hollow, wall=_auto(p.pis_wall, b * 0.06),
                crown_t=_auto(p.pis_crown_t, b * 0.10), rings=p.pis_rings, ring_w=_auto(p.pis_ring_w, b * 0.03),
                ring_d=_auto(p.pis_ring_d, b * 0.04), ring_land=_auto(p.pis_ring_land, b * 0.04),
                ring_top=_auto(p.pis_ring_top, b * 0.06))


def rod_options(p, g):
    rpin, wrist_r, w = g['rpin'], g['wrist_r'], g['rod_w']
    return dict(big_r=_auto(p.rod_big_r, rpin * 1.45), small_r=_auto(p.rod_small_r, wrist_r * 1.7),
                big_w=_auto(p.rod_big_w, w), small_w=_auto(p.rod_small_w, w * 0.8), open=p.rod_open,
                beam=p.rod_beam, beam_w=_auto(p.rod_beam_w, rpin * 0.9), beam_t=_auto(p.rod_beam_t, w * 0.55),
                taper=p.rod_taper, flute=p.rod_flute, bolts=p.rod_bolts, bolt_r=p.rod_bolt_r)


def balancer_layout(p, g, copt):
    """Onde fica o balanceiro e com que medidas: paralelo ao virabrequim, a uma distância que
    não bate nos braços nem nos contrapesos, girando 1:1 ao contrário (por um par de engrenagens
    iguais, uma no virabrequim e outra no balanceiro)."""
    bore = p.bore
    sweep = crank_sweep(p, g)
    w_r = bore * 0.32
    dist = p.bal_dist if p.bal_dist > 0.0 else sweep + w_r + bore * 0.06
    teeth = max(8, p.bal_teeth)
    module = dist / teeth                      # duas engrenagens iguais: a = m · z
    gear_w = g['wt'] * 1.2
    # engrenagem na ponta dianteira (onde fica a ponta do virabrequim)
    gear_x = g['x_min'] - copt['nose_len'] * 0.5 + getattr(p, "bal_gear_x", 0.0)
    # contrapeso do balanceiro no meio dos moentes (onde está a massa que ele cancela)
    w_t = g['wt'] * 2.2
    xs = [t[0] for t in g['throws']] or [0.0]
    w_x = (min(xs) + max(xs)) / 2.0 + getattr(p, "bal_axial", 0.0)
    x0 = min(gear_x - gear_w / 2 - g['rj'] * 0.2, w_x - w_t / 2 - g['rj'] * 0.2)
    x1 = max(g['x_max'], gear_x + gear_w / 2 + g['rj'] * 0.2, w_x + w_t / 2 + g['rj'] * 0.2)
    length = x1 - x0
    xc = (x0 + x1) / 2
    d = parts.dir_yz(p.bal_angle)
    centre = Vector((xc, 0, 0)) + d * dist
    # eixo Z local do balanceiro = X do motor; X local aponta para o virabrequim
    zl = Vector((1, 0, 0))
    xl = -d
    yl = zl.cross(xl)
    R = Matrix((xl, yl, zl)).transposed().to_4x4()
    M = Matrix.Translation(centre) @ R
    # contrapeso: com o pistão no PMS (repouso), aponta para o lado oposto ao cilindro,
    # igual aos contrapesos do virabrequim (os dois juntos cancelam a vibração vertical)
    want = parts.dir_yz(math.pi)
    loc = R.to_3x3().transposed() @ want
    phase = math.atan2(loc.y, loc.x)
    # dentes alinhados: no virabrequim um dente na linha de centros, no balanceiro um vão
    pitch = 2 * math.pi / teeth
    th_line = p.bal_angle                        # direção (ângulo do virabrequim) da linha de centros
    # a engrenagem do virabrequim é feita no plano XY e deitada no eixo X: o ângulo α da engrenagem
    # vira o ângulo θ = α − 180° do virabrequim (convenção dir_yz). Dente (α = 0) na linha de centros:
    crank_gear_rot = th_line + math.pi
    bal_gear_rot = pitch / 2.0                   # no balanceiro a linha de centros é o +X local: um vão
    props = dict(bal_length=length, bal_shaft_r=g['rj'] * 0.6, bal_weights=1, bal_w_r=w_r, bal_w_span=170.0,
                 bal_w_t=w_t, bal_w_gap=g['wt'] * 3, bal_w_off=w_x - xc, bal_phase=phase,
                 bal_teeth=0, bal_module=module, bal_gear_w=gear_w,
                 bal_gear_pos=gear_x - xc)          # engrenagens: peças separadas
    props["bal_gear_rot"] = bal_gear_rot
    return dict(matrix=M, props=props, gear=p.bal_gears, teeth=teeth, module=module, gear_w=gear_w,
                gear_x=gear_x, gear_pos=gear_x - xc, crank_gear_rot=crank_gear_rot, bal_gear_rot=bal_gear_rot,
                opposite=True, nose_r=copt['nose_r'])


def _engine_key(o, root):
    if o is not None and o.get(ENGINE_TAG) == root.name:
        return o.get(ENGINE_KEY) or o.name
    return None


def save_user_ties(scene, root):
    """Guarda as conexões e os filhos que o usuário ligou às peças do motor, para refazer
    depois que o motor for recriado (mudar cilindros, curso...)."""
    from . import serial
    objs = [o for o in bpy.data.objects if o.get(ENGINE_TAG) == root.name]
    names = {o.name for o in objs}
    links = []
    for l in scene.mech.links:
        if l.get(ENGINE_TAG) == root.name:
            continue
        refs = [getattr(l, k, None) for k in ("source", "target", "rod", "pin_object", "wrist_object", "bearing_outer")]
        if not any(o is not None and o.name in names for o in refs):
            continue

        def ref(o):
            k = _engine_key(o, root)
            return {"engine": k} if k else (o.name if o is not None else None)
        links.append(serial.to_dict(l, ref))
    children = []
    for o in bpy.data.objects:
        if o.parent is not None and o.parent.name in names and o.name not in names:
            children.append((o.name, _engine_key(o.parent, root), o.matrix_world.copy()))
    return dict(links=links, children=children)


def restore_user_ties(context, root, saved):
    from . import serial
    scene = context.scene
    mine = [o for o in bpy.data.objects if o.get(ENGINE_TAG) == root.name]
    by_key = {o.get(ENGINE_KEY): o for o in mine}
    by_name = {o.name: o for o in mine}

    def resolve(ref):
        if isinstance(ref, dict):
            k = ref.get("engine")
            return by_key.get(k) or by_name.get(k)       # motores antigos: chave = nome
        return bpy.data.objects.get(ref) if ref else None
    lost = 0
    for d in saved.get("links", []):
        l = scene.mech.links.add()
        serial.from_dict(l, d, resolve)
        if l.source is None or l.target is None:
            scene.mech.links.remove(len(scene.mech.links) - 1)
            lost += 1
    context.view_layer.update()
    for name, key, M in saved.get("children", []):
        o = bpy.data.objects.get(name)
        par = by_key.get(key) or by_name.get(key)
        if o is not None and par is not None:
            o.parent = par
            o.matrix_parent_inverse = par.matrix_world.inverted()
            o.matrix_world = M
    if lost:
        print("[Mechanics] %d connection(s) could not be restored (the engine part no longer exists)" % lost)
    return lost


def clear_engine(context, root):
    """Apaga as peças geradas do motor (e as conexões delas), mantendo o Empty raiz."""
    scene = context.scene
    objs = [o for o in bpy.data.objects if o.get(ENGINE_TAG) == root.name]
    names = {o.name for o in objs}
    for i in reversed(range(len(scene.mech.links))):
        l = scene.mech.links[i]
        refs = [l.source, l.target, l.rod, l.pin_object, l.wrist_object, l.bearing_outer]
        if any(o is not None and o.name in names for o in refs):
            scene.mech.links.remove(i)
    scene.mech.active_link = min(scene.mech.active_link, len(scene.mech.links) - 1)
    meshes = [o.data for o in objs if o.type == 'MESH']
    st = solver.get_state(scene)
    for o in objs:
        st.written.pop(o.name, None)
        st.drag_values.pop(o.name, None)
        bpy.data.objects.remove(o, do_unlink=True)
    for me in meshes:
        if me.users == 0:
            bpy.data.meshes.remove(me)
    solver._mesh_cache.clear()


def build_engine(context, root):
    """Gera virabrequim, contrapesos, bielas, pistões, camisas e rolamentos a partir dos
    parâmetros guardados no Empty raiz. Tudo fica filho da raiz (mover a raiz move o motor)."""
    scene = context.scene
    p = root.mech_engine
    g = engine_layout(p)
    throws, cyls = g['throws'], g['cyls']
    r, rj, rpin, wt, rod_w, wrist_r = g['r'], g['rj'], g['rpin'], g['wt'], g['rod_w'], g['wrist_r']
    bore, L = p.bore, p.rod_length
    coll = root.users_collection[0] if root.users_collection else scene.collection
    context.view_layer.update()
    T = root.matrix_world.copy()
    made = []

    n_links0 = len(scene.mech.links)

    def new(name, data=None, key=None):
        o = _link_obj(coll, name, data)
        o[ENGINE_TAG] = root.name
        o[ENGINE_KEY] = key or name
        made.append(o)
        return o

    def place(o, local, parent=root):
        o.matrix_world = T @ local
        _set_parent_keep(o, parent)

    copt = crank_options(p, g)
    bal = balancer_layout(p, g, copt) if p.bal_on else None
    me = bpy.data.meshes.new("Crankshaft")
    parts.build_crankshaft(me, throws, r, rj, rpin, wt, g['x_min'], g['x_max'], copt)
    crank = new("Crankshaft", me, "crank")
    place(crank, Matrix.Identity(4))
    crank.mech.axis = 'X'
    crank.mech.radius = rj
    crank.mech.role = 'ROTOR'
    crank.mech.is_motor = True
    crank.mech.motor_mode = 'CONSTANT'
    crank.mech.speed = p.rpm
    context.view_layer.update()
    solver.capture_rest(crank)

    if p.counterweights:
        for i, (x, th, pl) in enumerate(throws):
            me = bpy.data.meshes.new("Counterweight_%d" % (i + 1))
            xs_cw, t_cw = counterweight_places(p, x, pl, wt, rod_options(p, g)['big_w'])
            parts.build_counterweight(me, xs_cw, th, _auto(p.cw_r, r + rpin * 0.35), t_cw, p.cw_span)
            cw = new(me.name, me, "cw_%d" % (i + 1))
            place(cw, Matrix.Identity(4))
            context.view_layer.update()
            attach(context, crank, cw)

    for j, (x, beta, ti) in enumerate(cyls):
        th = throws[ti][1]
        d = parts.dir_yz(beta)
        p_yz = parts.dir_yz(th) * r
        along = p_yz.dot(d)
        s = along + math.sqrt(max(L * L - (p_yz.length_squared - along * along), 0.0))
        P = Vector((x, 0, 0)) + p_yz
        S = Vector((x, 0, 0)) + d * s
        n = j + 1
        marker = new("Crankpin_%d" % n, None, "pin_%d" % n)
        marker.empty_display_type = 'SPHERE'
        marker.empty_display_size = rpin * 0.6
        place(marker, Matrix.Translation(P), crank)

        me = bpy.data.meshes.new("Piston_%d" % n)
        parts.build_piston(me, bore, wrist_r, opt=piston_options(p), pin_len=p.pis_pin_len or None)
        piston = new(me.name, me, "piston_%d" % n)
        place(piston, Matrix.Translation(S) @ Matrix.Rotation(beta, 4, 'X'))
        piston.mech.axis = 'Z'
        piston.mech.thickness = bore
        piston.mech.role = 'SLIDER'

        w = S - P
        me = bpy.data.meshes.new("Rod_%d" % n)
        parts.build_rod(me, w.length, rpin, wrist_r, rod_w, rod_options(p, g))
        rod = new(me.name, me, "rod_%d" % n)
        place(rod, Matrix.Translation(P) @ Matrix.Rotation(math.atan2(-w.y, w.z), 4, 'X'))
        rod.mech.role = 'ROD'

        if p.liners:
            me = bpy.data.meshes.new("Liner_%d" % n)
            parts.build_liner(me, bore / 2, bore / 2 * 1.12, L - r - bore * 0.05, L + r + bore * 0.55)
            liner = new(me.name, me, "liner_%d" % n)
            place(liner, Matrix.Translation((x, 0, 0)) @ Matrix.Rotation(beta, 4, 'X'))
            liner.display_type = 'WIRE'
            liner.mech.role = 'FIXED'

        context.view_layer.update()
        for o in (piston, rod):
            solver.capture_rest(o)
        l = new_link(scene, 'CRANK', crank, piston)
        l.name = "Cylinder %d" % n
        l.pin_object = marker
        l.rod = rod
        l.rod_length = 0.0

    if p.bearings:
        width = min(wt * 1.6, g['jl'] * 0.8)
        for k, xb in enumerate((g['x_min'] + width / 2 + g['jl'] * 0.1, g['x_max'] - width / 2 - g['jl'] * 0.1)):
            M = T @ Matrix.Translation((xb, 0, 0)) @ Matrix.Rotation(math.pi / 2, 4, 'Y')
            broot, inner, outer, balls = make_bearing(context, coll, rj, rj * 2.0, width, M,
                                                      name="Main_bearing_%d" % (k + 1))
            for o, part in ((broot, "root"), (inner, "inner"), (outer, "outer"), (balls, "balls")):
                if o is None:
                    continue
                o[ENGINE_TAG] = root.name
                o[ENGINE_KEY] = "bearing_%d_%s" % (k + 1, part)
                made.append(o)
            _set_parent_keep(broot, root)
            context.view_layer.update()
            mount_bearing(context, crank, broot)
    if bal is not None:
        me = bpy.data.meshes.new("Balancer Shaft")
        me[generate.GEN_FLAG] = True
        bo = new("Balancer Shaft", me, "balancer")
        m = bo.mech
        generate._busy.add(bo.name)
        try:
            m.gen_kind = 'BALANCER'
            m.axis = 'Z'
            for k, v in bal['props'].items():
                setattr(m, k, v)
            m.role = 'ROTOR'
        finally:
            generate._busy.discard(bo.name)
        generate.regenerate(bo, force=True)
        place(bo, bal['matrix'])
        context.view_layer.update()
        solver.capture_rest(bo)
        if bal['gear']:
            # par de engrenagens como peças separadas: virabrequim → engrenagem → engrenagem → balanceiro
            def gear_part(name, key, local, bore):
                me = bpy.data.meshes.new(name)
                me[generate.GEN_FLAG] = True
                go = new(name, me, key)
                gm = go.mech
                generate._busy.add(go.name)
                try:
                    gm.gen_kind = 'GEAR'
                    gm.axis = 'Z'
                    gm.teeth = bal['teeth']
                    gm.module = bal['module']
                    gm.thickness = bal['gear_w']
                    gm.gen_bore_type = 'ROUND'
                    gm.gen_bore = bore
                    gm.role = 'GEAR'
                finally:
                    generate._busy.discard(go.name)
                go["mech_auto_bore"] = bore              # furo automático (acompanha o eixo)
                generate.regenerate(go, force=True)
                place(go, local)
                return go
            cg = gear_part("Balancer_gear_crankshaft", "bal_gear_crank",
                           Matrix.Translation((bal['gear_x'], 0, 0)) @ parts._X_FROM_Z @
                           Matrix.Rotation(bal['crank_gear_rot'], 4, 'Z'), bal['nose_r'])
            bg = gear_part("Balancer_gear", "bal_gear_bal",
                           bal['matrix'] @ Matrix.Translation((0, 0, bal['gear_pos'])) @
                           Matrix.Rotation(bal['bal_gear_rot'], 4, 'Z'), bal['props']['bal_shaft_r'])
            context.view_layer.update()
            for go in (cg, bg):
                solver.capture_rest(go)
            l = new_link(scene, 'COAXIAL', crank, cg)
            l.name = "Balancer gear on the crankshaft"
            l = new_link(scene, 'GEAR', cg, bg)
            l.name = "Balancer gears"
            l = new_link(scene, 'COAXIAL', bg, bo)
            l.name = "Balancer on the gear"
        else:
            l = new_link(scene, 'RATIO', crank, bo)
            l.name = "Balancer (1:1 reversed)"
            l.ratio = -1.0 if bal['opposite'] else 1.0
        shaft = p.bal_shaft_obj
        if shaft is not None and shaft.name in scene.objects and shaft.get(ENGINE_TAG) != root.name:
            place_user_shaft(context, root, bo, shaft, p.bal_shaft_off)
            bo.mech.bal_hide_shaft = True
            l = new_link(scene, 'COAXIAL', bo, shaft)
            l.name = "Chosen shaft on the balancer"
    if getattr(p, "vt_on", False):
        from . import valvetrain
        try:
            valvetrain.build_engine_valvetrain(context, root, p, g, new, place, crank)
        except Exception as e:
            import traceback
            traceback.print_exc()
            root["mech_vt_error"] = str(e)
        else:
            if "mech_vt_error" in root:
                del root["mech_vt_error"]
    for o in made:
        if o.mech.role not in {'NONE', 'ROD'}:
            solver.capture_rest(o)
        st = solver.get_state(scene)
        st.written[o.name] = o.matrix_basis.copy()
    for l in list(scene.mech.links)[n_links0:]:
        l[ENGINE_TAG] = root.name                 # conexões do próprio motor (refeitas junto)
    return crank


BAL_USER_KEYS = ("bal_shaft_r", "bal_weights", "bal_w_r", "bal_w_span", "bal_w_t", "bal_w_gap")
# (bal_w_off agora vem do motor: 'Deslocamento ao longo do eixo', centrado no virabrequim)


GEAR_USER_PREFIX = ("gen_", "inner_", "sf_", "sb_", "body_", "bf_", "bk_", "rib_", "hole_", "fg_", "wh_")
GEAR_USER_KEYS = ("both_teeth", "thickness", "shift")


def _gear_user_props(o):
    out = {}
    for prop in o.mech.bl_rna.properties:
        k = prop.identifier
        if prop.type in {'POINTER', 'COLLECTION'} or prop.is_readonly:
            continue
        if k.startswith(GEAR_USER_PREFIX) or k in GEAR_USER_KEYS:
            v = getattr(o.mech, k)
            out[k] = tuple(v) if hasattr(v, "__len__") and not isinstance(v, str) else v
    return out


VT_KEY_PREFIX = ("valve_", "cam_", "vt_wheel_", "vt_spring_", "vt_rocker_", "vt_pushrod_")
VT_PROP_PREFIX = ("gen_", "inner_", "sf_", "sb_", "body_", "bf_", "bk_", "rib_", "hole_", "fg_", "wh_",
                  "vl_", "cam_", "sp_", "rk_", "pr_", "spr_", "pl_")
VT_SKIP = {"cam_lobes", "cam_lobe_active", "cam_length", "cam_front_ext", "cam_back_ext", "sp_target", "sp_free", "gen_kind"}


def _user_changes(o):
    """O que o usuário mudou direto na peça (diferente do que o motor colocou ou do padrão)."""
    auto = o.get("mech_auto", {})
    out = {}
    for prop in o.mech.bl_rna.properties:
        k = prop.identifier
        if prop.type in {'POINTER', 'COLLECTION'} or prop.is_readonly or k in VT_SKIP:
            continue
        if not (k.startswith(VT_PROP_PREFIX) or k in ("thickness", "both_teeth")):
            continue
        if getattr(prop, "is_array", False):
            continue
        v = getattr(o.mech, k)
        ref = auto[k] if k in auto else getattr(prop, "default", None)
        if isinstance(v, float) and isinstance(ref, (int, float)):
            if abs(v - ref) > 1e-9:
                out[k] = v
        elif v != ref:
            out[k] = v
    return out


def _selection_keys(context, root):
    """Peças do motor selecionadas / ativa (pela chave), para selecionar de novo depois de refazer."""
    try:
        act = context.view_layer.objects.active
        sel = [o for o in context.view_layer.objects if o.select_get()]
    except Exception:
        return None
    return dict(active=_engine_key(act, root) if act is not None and act != root else None,
                active_root=act == root, active_name=act.name if act is not None else None,
                selected=[_engine_key(o, root) for o in sel if _engine_key(o, root)],
                others=[o.name for o in sel if not _engine_key(o, root)])


def _restore_selection(context, root, keys):
    if not keys:
        return
    vl = context.view_layer
    by_key = {o.get(ENGINE_KEY): o for o in bpy.data.objects if o.get(ENGINE_TAG) == root.name}
    try:
        for k in keys["selected"]:
            o = by_key.get(k)
            if o is not None and o.name in vl.objects:
                o.select_set(True)
        for n in keys["others"]:
            o = bpy.data.objects.get(n)
            if o is not None and o.name in vl.objects:
                o.select_set(True)
        act = root if keys["active_root"] else (by_key.get(keys["active"]) if keys["active"] else
                                                 bpy.data.objects.get(keys["active_name"] or ""))
        if act is not None and act.name in vl.objects:
            vl.objects.active = act
            act.select_set(True)
    except Exception as e:
        print("[Mechanics] selection after rebuilding the engine:", e)


def place_user_shaft(context, root, bo, shaft, offset=0.0):
    """Põe um eixo feito pelo usuário no lugar do eixo do balanceiro: eixo de giro alinhado com o do
    balanceiro e o meio do eixo no meio do balanceiro (+ deslocamento)."""
    sm = shaft.mech
    a_loc = solver.AXIS_VEC[sm.axis if sm.axis in solver.AXIS_VEC else 'Z'].normalized()
    # meio da peça ao longo do eixo dela (pela caixa da malha)
    cs = [Vector(c) for c in shaft.bound_box]
    ts = [c.dot(a_loc) for c in cs]
    mid = a_loc * ((min(ts) + max(ts)) / 2.0)
    Wb = bo.matrix_world
    Zb = (Wb.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
    if shaft.parent is not None:
        shaft.matrix_world = shaft.matrix_world.copy()
    W = shaft.matrix_world
    R = W.to_3x3().normalized()
    S = W.to_scale()
    cur = (R @ a_loc).normalized()
    q = cur.rotation_difference(Zb)
    Rn = q.to_matrix() @ R
    M = Matrix.Translation(Vector()) @ Rn.to_4x4() @ Matrix.Diagonal(S).to_4x4()
    target = Wb.translation + Zb * offset
    M.translation = target - (M.to_3x3() @ mid)
    shaft.matrix_world = M
    _set_parent_keep(shaft, root)
    if sm.role == 'NONE':
        sm.role = 'ROTOR'
    context.view_layer.update()
    solver.capture_rest(shaft)


# nomes (em português) das peças de motores antigos, de quando ainda não havia a chave ENGINE_KEY
_LEGACY_NAMES = (("Virabrequim", "crank"), ("Contrapeso_", "cw_"), ("Moente_", "pin_"), ("Pistao_", "piston_"),
                 ("Biela_", "rod_"), ("Camisa_", "liner_"))


def _name_key(o):
    k = o.get(ENGINE_KEY)
    if k:
        return k
    base = o.name.split(".")[0]
    for old, key in _LEGACY_NAMES:
        if base.startswith(old):
            return key + base[len(old):] if key.endswith("_") else key
    return None


def _keep_part_names(root, names):
    """As peças refeitas ficam com o nome que já tinham no projeto (inclusive os nomes em português
    de projetos antigos e os que o usuário trocou)."""
    for o in bpy.data.objects:
        if o.get(ENGINE_TAG) == root.name:
            name = names.get(_name_key(o))
            if name and o.name != name:
                loops._cache.pop(name, None)
                o.name = name


def rebuild_engine(context, root):
    scene = context.scene
    sel_keys = _selection_keys(context, root)
    with _PauseSim(scene):
        saved = save_user_ties(scene, root)
        # engrenagens do balanceiro: o que o usuário personalizou e o deslocamento ao longo do eixo
        gear_saved = {}
        vt_saved = {}
        for o in bpy.data.objects:
            if o.get(ENGINE_TAG) == root.name and str(o.get(ENGINE_KEY) or "").startswith(VT_KEY_PREFIX):
                ch = _user_changes(o)
                if ch:
                    vt_saved[o.get(ENGINE_KEY)] = ch
        for o in bpy.data.objects:
            if o.get(ENGINE_TAG) == root.name and o.get(ENGINE_KEY) in ("bal_gear_crank", "bal_gear_bal"):
                d = _gear_user_props(o)
                if abs(d.get("gen_bore", 0.0) - o.get("mech_auto_bore", -1.0)) < 1e-9:
                    d.pop("gen_bore", None)              # furo não foi mudado à mão: segue o eixo
                gear_saved[o.get(ENGINE_KEY)] = d
        # medidas do balanceiro que o usuário mudou no objeto dele (o resto vem do motor)
        bal_saved = None
        for o in bpy.data.objects:
            if o.get(ENGINE_TAG) == root.name and o.get(ENGINE_KEY) == "balancer":
                bal_saved = {k: getattr(o.mech, k) for k in BAL_USER_KEYS}
        names = {_name_key(o): o.name for o in bpy.data.objects if o.get(ENGINE_TAG) == root.name}
        clear_engine(context, root)
        crank = build_engine(context, root)
        _keep_part_names(root, names)
        if bal_saved:
            for o in bpy.data.objects:
                if o.get(ENGINE_TAG) == root.name and o.get(ENGINE_KEY) == "balancer":
                    generate._busy.add(o.name)
                    try:
                        for k, v in bal_saved.items():
                            setattr(o.mech, k, v)
                    finally:
                        generate._busy.discard(o.name)
                    generate.regenerate(o)
                    for g in bpy.data.objects:          # furo da engrenagem acompanha o eixo
                        if g.get(ENGINE_TAG) == root.name and g.get(ENGINE_KEY) == "bal_gear_bal" and \
                                "gen_bore" not in gear_saved.get("bal_gear_bal", {}):
                            g.mech.gen_bore = o.mech.bal_shaft_r
                            g["mech_auto_bore"] = o.mech.bal_shaft_r
        for o in bpy.data.objects:
            k = o.get(ENGINE_KEY)
            if o.get(ENGINE_TAG) == root.name and k in gear_saved:
                generate._busy.add(o.name)
                try:
                    for kk, v in gear_saved[k].items():
                        try:
                            setattr(o.mech, kk, v)
                        except Exception:
                            pass
                finally:
                    generate._busy.discard(o.name)
                generate.regenerate(o)
        for o in bpy.data.objects:
            k = o.get(ENGINE_KEY)
            if o.get(ENGINE_TAG) == root.name and k in vt_saved:
                generate._busy.add(o.name)
                try:
                    for kk, v in vt_saved[k].items():
                        try:
                            setattr(o.mech, kk, v)
                        except Exception:
                            pass
                finally:
                    generate._busy.discard(o.name)
                generate.regenerate(o)
        restore_user_ties(context, root, saved)
    _restore_selection(context, root, sel_keys)
    solver.get_state(scene).reset()
    solver.invalidate()
    return crank


_pending_rebuilds = set()
_suspend_rebuild = set()


def _run_rebuilds():
    names = list(_pending_rebuilds)
    _pending_rebuilds.clear()
    for name in names:
        root = bpy.data.objects.get(name)
        if root is not None and root.mech_engine.is_engine:
            try:
                rebuild_engine(bpy.context, root)
            except Exception as e:
                print("[Mechanics] error rebuilding the engine:", e)
    return None


def engine_rpm_changed(root):
    """Mudar a rotação só muda a velocidade do virabrequim (não refaz o motor)."""
    for o in bpy.data.objects:
        if o.get(ENGINE_TAG) == root.name and o.get(ENGINE_KEY, "crank" if o.name.startswith(("Crankshaft", "Virabrequim")) else "") == "crank":
            if abs(o.mech.speed - root.mech_engine.rpm) > 1e-12:
                o.mech.speed = root.mech_engine.rpm
    solver.invalidate()


def schedule_engine_rebuild(name):
    """Chamado quando um parâmetro do motor muda no painel: refaz logo em seguida."""
    if name in _suspend_rebuild:
        return
    if not _pending_rebuilds:
        try:
            bpy.app.timers.register(_run_rebuilds, first_interval=0.05)
        except Exception:
            return
    _pending_rebuilds.add(name)


ENGINE_KEY = "mech_engine_key"

ENGINE_KEYS = ("cylinders", "layout_type", "bank_angle", "bore", "stroke", "rod_length", "rpm",
               "counterweights", "liners", "bearings")


def create_engine(context, params, location=None):
    """Cria o Empty 'Motor' com os parâmetros e gera as peças. Retorna a raiz."""
    scene = context.scene
    coll = _new_collection(context, "Engine")
    root = _link_obj(coll, "Engine")
    root.empty_display_type = 'ARROWS'
    root.empty_display_size = params.get("bore", 0.8)
    root.location = scene.cursor.location if location is None else location
    _suspend_rebuild.add(root.name)
    try:
        p = root.mech_engine
        p.is_engine = True
        for k, v in params.items():
            setattr(p, k, v)
    finally:
        _suspend_rebuild.discard(root.name)
    with _PauseSim(scene):
        build_engine(context, root)
    return root


class MECH_OT_add_engine(bpy.types.Operator):
    """Creates a procedural engine starting with 1 cylinder. Then, in the Engine panel, add/remove cylinders and change layout and dimensions: the engine rebuilds itself"""
    bl_idname = "mech.add_engine"
    bl_label = "Add Engine (crankshaft)"
    bl_options = {'REGISTER', 'UNDO'}

    cylinders: IntProperty(name="Cylinders", default=1, min=1, max=16)
    layout_type: EnumProperty(name="Layout", items=[
        ('INLINE', "Inline", ""), ('V', "V", ""), ('BOXER', "Boxer (opposed)", "")], default='INLINE', **PROP_CTX)
    bank_angle: FloatProperty(name="V Angle", default=math.radians(90), min=math.radians(10),
                              max=math.radians(170), subtype='ANGLE')
    bore: FloatProperty(name="Piston Diameter", default=0.8, min=0.01, unit='LENGTH')
    stroke: FloatProperty(name="Piston Stroke", default=0.8, min=0.01, unit='LENGTH', **PROP_CTX)
    rod_length: FloatProperty(name="Connecting Rod Length", default=1.5, min=0.01, unit='LENGTH')
    rpm: FloatProperty(name="Rotation (RPM)", default=120.0)
    counterweights: BoolProperty(name="Counterweights", default=True)
    liners: BoolProperty(name="Cylinder Liners (fixed)", default=True)
    bearings: BoolProperty(name="Main Bearings", default=True)

    def execute(self, context):
        if self.rod_length <= self.stroke / 2 * 1.2:
            self.report({'ERROR'}, tr("The connecting rod must be much longer than the crank radius (stroke/2)"))
            return {'CANCELLED'}
        scene = context.scene
        root = create_engine(context, {k: getattr(self, k) for k in ENGINE_KEYS})
        scene.mech.enabled = True
        solver.invalidate()
        for o in context.view_layer.objects:
            o.select_set(False)
        root.select_set(True)
        context.view_layer.objects.active = root
        self.report({'INFO'}, tr("Engine created with %d cylinder(s). Use + / − in the Engine panel.") % self.cylinders)
        return {'FINISHED'}


class MECH_OT_engine_cylinders(bpy.types.Operator):
    """Adds or removes an engine cylinder (the crankshaft and the parts are rebuilt)"""
    bl_idname = "mech.engine_cylinders"
    bl_label = "Engine Cylinders"
    bl_options = {'REGISTER', 'UNDO'}

    delta: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        return engine_root(context.active_object) is not None

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        root = engine_root(context.active_object)
        p = root.mech_engine
        n = max(1, min(16, p.cylinders + self.delta))
        if n == p.cylinders:
            return {'CANCELLED'}
        _suspend_rebuild.add(root.name)
        try:
            p.cylinders = n
        finally:
            _suspend_rebuild.discard(root.name)
        rebuild_engine(context, root)
        for o in context.view_layer.objects:
            o.select_set(False)
        root.select_set(True)
        context.view_layer.objects.active = root
        self.report({'INFO'}, tr("Engine with %d cylinder(s)") % n)
        return {'FINISHED'}


class MECH_OT_engine_rebuild(bpy.types.Operator):
    """Rebuilds the engine with the current parameters"""
    bl_idname = "mech.engine_rebuild"
    bl_label = "Rebuild Engine"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return engine_root(context.active_object) is not None

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        rebuild_engine(context, engine_root(context.active_object))
        return {'FINISHED'}


# ------------------------------------------------------------------ rolamento / eixo

class MECH_OT_add_bearing(bpy.types.Operator):
    """Creates a ball bearing: inner ring, outer ring (fixed) and balls with a cage rotating at the correct speed"""
    bl_idname = "mech.add_bearing"
    bl_label = "Add Bearing"
    bl_options = {'REGISTER', 'UNDO'}

    r_in: FloatProperty(name="Bore Radius (shaft)", default=0.1, min=0.001, unit='LENGTH')
    r_out: FloatProperty(name="Outer Radius", default=0.22, min=0.002, unit='LENGTH')
    width: FloatProperty(name="Width", default=0.08, min=0.001, unit='LENGTH')
    n_balls: IntProperty(name="Balls (0 = auto)", default=0, min=0, max=60)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        if self.r_out <= self.r_in * 1.15:
            self.report({'ERROR'}, tr("The outer radius must be larger than the bore radius"))
            return {'CANCELLED'}
        with _PauseSim(context.scene):
            root, inner, outer, balls = make_bearing(
                context, context.collection, self.r_in, self.r_out, self.width,
                Matrix.Translation(context.scene.cursor.location), self.n_balls)
            for o in context.view_layer.objects:
                o.select_set(False)
            root.select_set(True)
            context.view_layer.objects.active = root
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_shaft(bpy.types.Operator):
    """Creates a shaft (cylinder) that rotates or stays fixed"""
    bl_idname = "mech.add_shaft"
    bl_label = "Add Shaft"
    bl_options = {'REGISTER', 'UNDO'}

    radius: FloatProperty(name="Radius", default=0.1, min=0.001, unit='LENGTH')
    length: FloatProperty(name="Length", default=2.0, min=0.001, unit='LENGTH')
    axis: EnumProperty(name="Axis", items=AXIS_ITEMS, default='Z', **PROP_CTX)
    fixed: BoolProperty(name="Fixed Shaft (does not rotate)", default=False)
    motor: BoolProperty(name="Is a Motor", default=False)
    rpm: FloatProperty(name="RPM", default=30.0)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        me = bpy.data.meshes.new("Fixed_shaft" if self.fixed else "Shaft")
        parts.build_shaft(me, self.radius, self.length, self.axis)
        obj = bpy.data.objects.new(me.name, me)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location
        me[generate.GEN_FLAG] = True
        generate._busy.add(obj.name)
        try:
            obj.mech.axis = self.axis
            obj.mech.radius = self.radius
            obj.mech.thickness = self.length
            obj.mech.gen_kind = 'SHAFT'
            obj.mech.role = 'FIXED' if self.fixed else 'ROTOR'
        finally:
            generate._busy.discard(obj.name)
        if self.motor and not self.fixed:
            obj.mech.is_motor = True
            obj.mech.speed = self.rpm
        context.view_layer.update()
        solver.capture_rest(obj)
        for o in context.view_layer.objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        solver.invalidate()
        return {'FINISHED'}


# ------------------------------------------------------------------ prender

class MECH_OT_attach(bpy.types.Operator):
    """Attaches the selected parts to the ACTIVE part: they follow all of its motion (as if they were bolted to it). Click the base part last"""
    bl_idname = "mech.attach"
    bl_label = "Attach Selected to Active"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and len(context.selected_objects) >= 2

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        base = context.active_object
        n = 0
        with _PauseSim(context.scene):
            for o in context.selected_objects:
                if o is base:
                    continue
                root = bearing_root(o)
                if root is not None and root is not base:
                    mount_bearing(context, base, root)
                else:
                    attach(context, base, o)
                n += 1
        solver.invalidate()
        self.report({'INFO'}, tr("%d part(s) attached to %s") % (n, base.name))
        return {'FINISHED'}


class MECH_OT_detach(bpy.types.Operator):
    """Detaches the active part: removes the 'Attach' connections in which it is the target"""
    bl_idname = "mech.detach"
    bl_label = "Detach Part"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        s = context.scene.mech
        targets = set(context.selected_objects)
        for o in list(targets):
            r = bearing_root(o)
            if r is not None:
                targets.add(r)
                targets.add(bearing_part(r, 'INNER'))
        for i in reversed(range(len(s.links))):
            l = s.links[i]
            if l.target in targets and (l.link_type == 'ATTACH' or (
                    l.link_type == 'COAXIAL' and l.target.get("mech_bearing_part") == 'INNER')):
                s.links.remove(i)
        s.active_link = min(s.active_link, len(s.links) - 1)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_bearing_to_shaft(bpy.types.Operator):
    """Fits the selected bearings on the ACTIVE shaft: aligns, centers on the shaft line (keeping the position along it), fits the bore to the shaft diameter and mounts it (the bearing follows the shaft, the inner ring rotates with it)"""
    bl_idname = "mech.bearing_to_shaft"
    bl_label = "Attach Bearing to Shaft"
    bl_options = {'REGISTER', 'UNDO'}

    fit_bore: BoolProperty(name="Fit Bore to the Shaft", default=True,
                           description="Rebuilds the bearing so that its bore has exactly the shaft radius")

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and len(context.selected_objects) >= 2

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        shaft = context.active_object
        roots = []
        for o in context.selected_objects:
            r = bearing_root(o)
            if r is not None and r is not shaft and r not in roots:
                roots.append(r)
        if not roots:
            self.report({'ERROR'}, tr("Select bearing(s) created by the add-on and, last, the shaft"))
            return {'CANCELLED'}
        if shaft.mech.role != 'NONE':
            c, a, _, _ = _world_frame(shaft)
        else:
            W = shaft.matrix_world
            c, a = W.translation.copy(), (W.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
        radius = None
        with _PauseSim(context.scene):
            for root in roots:
                Wr = root.matrix_world
                b = (Wr.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
                target = a if b.dot(a) >= 0 else -a
                rot = b.rotation_difference(target).to_matrix() @ Wr.to_3x3().normalized()
                e = Wr.translation
                e2 = c + a * (e - c).dot(a)
                root.matrix_world = Matrix.LocRotScale(e2, rot, Wr.to_scale())
                radius = shaft_radius(shaft, e2) if self.fit_bore else None
                if radius:
                    sc = (abs(Wr.to_scale().x) + abs(Wr.to_scale().y)) / 2 or 1.0
                    rebuild_bearing(context, root, radius / sc)
                context.view_layer.update()
                for o in root.children:
                    if o.mech.role != 'NONE':
                        solver.capture_rest(o)
                mount_bearing(context, shaft, root)
        solver.invalidate()
        self.report({'INFO'}, tr("%d bearing(s) mounted on %s%s") % (
            len(roots), shaft.name, tr(" (bore adjusted: radius %.4g)") % radius if radius else ""))
        return {'FINISHED'}


# ------------------------------------------------------------------ restringir movimento

class MECH_OT_restrict(bpy.types.Operator):
    """Restricts the selected parts to a single motion: rotate OR slide on X, Y or Z"""
    bl_idname = "mech.restrict"
    bl_label = "Restrict Motion"
    bl_options = {'REGISTER', 'UNDO'}

    motion: EnumProperty(name="Motion", items=[
        ('ROT', "Rotate", "Can only rotate around the axis"),
        ('LIN', "Slide", "Can only slide along the axis"),
    ], default='LIN', **PROP_CTX)
    axis: EnumProperty(name="Axis", items=AXIS_ITEMS, default='X', **PROP_CTX)
    space: EnumProperty(name="Space", items=AXIS_SPACE_ITEMS, default='WORLD')
    drag: BoolProperty(name="Move with the Mouse (G / R)", default=True,
                       description="The part becomes a 'Drag' motor: you move it with G or R and it only travels along the chosen axis, carrying the mechanism with it")
    use_limits: BoolProperty(name="Limit Travel", default=False)
    limit_min: FloatProperty(name="Min", default=-1.0, **PROP_CTX)
    limit_max: FloatProperty(name="Max", default=1.0, **PROP_CTX)

    def execute(self, context):
        n = 0
        for o in context.selected_objects:
            m = o.mech
            if self.motion == 'ROT':
                role = m.role if m.role in {'GEAR', 'ROTOR'} else 'ROTOR'
            else:
                role = m.role if m.role in {'RACK', 'SLIDER'} else 'SLIDER'
            m.axis = self.axis
            m.axis_space = self.space
            m.role = role
            m.use_limits = self.use_limits
            if self.use_limits:
                m.limit_min, m.limit_max = self.limit_min, self.limit_max
            if self.drag:
                m.is_motor = True
                m.motor_mode = 'DRAG'
            solver.capture_rest(o)
            solver.get_state(context.scene).drag_values.pop(o.name, None)
            n += 1
        solver.invalidate()
        if self.drag and not context.scene.mech.enabled:
            context.scene.mech.enabled = True
        self.report({'INFO'}, tr("%d part(s) restricted to %s on %s") % (
            n, tr("rotate") if self.motion == 'ROT' else tr("slide"), self.axis))
        return {'FINISHED'}


_classes = (MECH_OT_add_engine, MECH_OT_engine_cylinders, MECH_OT_engine_rebuild, MECH_OT_add_bearing, MECH_OT_add_shaft, MECH_OT_attach,
            MECH_OT_detach, MECH_OT_bearing_to_shaft, MECH_OT_restrict)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
