"""Solver cinemático do addon.

Cada peça mecânica tem 1 grau de liberdade (q) relativo à sua pose de repouso:
  - peças que giram (Engrenagem, Peça rotativa): q = ângulo (radianos) em torno do eixo local
  - peças que deslizam (Cremalheira, Peça deslizante): q = deslocamento ao longo do eixo local

A cada quadro os motores definem seus q, e as conexões propagam os valores pelo mecanismo.
Conexões de contato e engates verificáveis dependem do histórico, por isso a simulação é
refeita a partir do quadro inicial quando a linha do tempo volta.
"""
import math

import bpy
import numpy as np
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector, Quaternion, Euler
from mathutils.bvhtree import BVHTree
from .i18n import tr

AXIS_VEC = {'X': Vector((1, 0, 0)), 'Y': Vector((0, 1, 0)), 'Z': Vector((0, 0, 1))}
ZERO_DIR = {'Z': Vector((1, 0, 0)), 'X': Vector((0, 1, 0)), 'Y': Vector((0, 0, 1))}

ROT_ROLES = {'GEAR', 'ROTOR'}
STATIC_ROLES = {'FIXED'}
LIN_ROLES = {'RACK', 'SLIDER'}
KINEMATIC = {'GEAR', 'GEAR_INTERNAL', 'COAXIAL', 'BELT', 'RACK', 'WORM', 'RATIO', 'DOG', 'CLUTCH'}
TRANSFORM_PATHS = ('location', 'rotation_euler', 'rotation_quaternion', 'rotation_axis_angle', 'scale')
INVERTIBLE = {'GEAR', 'GEAR_INTERNAL', 'COAXIAL', 'BELT', 'RACK', 'RATIO', 'DOG', 'CLUTCH'}


# ---------------------------------------------------------------- utilidades

def is_mech(obj):
    return obj is not None and obj.mech.role != 'NONE'


def dof_kind(obj):
    if obj is None:
        return None
    r = obj.mech.role
    if r in ROT_ROLES:
        return 'ROT'
    if r in LIN_ROLES:
        return 'LIN'
    return None


def user_to_internal(obj, v):
    """Graus -> radianos para peças rotativas; unidades sem mudança para deslizantes."""
    return math.radians(v) if dof_kind(obj) == 'ROT' else v


def internal_to_user(obj, v):
    return math.degrees(v) if dof_kind(obj) == 'ROT' else v


def get_rest(obj):
    m = obj.mech.rest_matrix
    return Matrix((m[0:4], m[4:8], m[8:12], m[12:16]))


def set_rest(obj, mat):
    obj.mech.rest_matrix = [v for row in mat for v in row]
    obj.mech.rest_valid = True


def capture_rest(obj):
    set_rest(obj, obj.matrix_basis.copy())


def parent_matrix(obj, fe=None):
    """Matriz do espaço do pai (onde vive o matrix_basis) para o mundo."""
    if obj.parent is None:
        return Matrix.Identity(4)
    pw = fe.world(obj.parent) if fe is not None else obj.parent.matrix_world
    return pw @ obj.matrix_parent_inverse


def axis_in_parent(obj, fe=None):
    """Direção do grau de liberdade no espaço do pai (unitária)."""
    ax = AXIS_VEC[obj.mech.axis]
    if obj.mech.axis_space == 'WORLD':
        if obj.parent is None:
            return ax.copy()
        return (parent_matrix(obj, fe).to_3x3().inverted_safe() @ ax).normalized()
    return (get_rest(obj).to_3x3().normalized() @ ax).normalized()


def basis_for(obj, q, fe=None):
    """matrix_basis da peça na posição q (relativa ao repouso), presa ao seu único eixo.
    Peça rotativa empurrada por um garfo: anda também ao longo do próprio eixo (fe.slide)."""
    B = _basis_for(obj, q, fe)
    slide = getattr(fe, "slide", None)
    if slide:
        sl = slide.get(obj.name)
        if sl:
            B = Matrix.Translation(axis_in_parent(obj, fe) * sl) @ B
    return B


def _basis_for(obj, q, fe=None):
    rest = get_rest(obj)
    kind = dof_kind(obj)
    if kind == 'ROT':
        # o ângulo acumulado (q) fica em precisão dupla no solver; para montar a matriz
        # (precisão simples no Blender) usa só a parte dentro de uma volta
        q = math.remainder(q, 2.0 * math.pi)
        if obj.mech.axis_space == 'LOCAL':
            return rest @ Matrix.Rotation(q, 4, AXIS_VEC[obj.mech.axis])
        d = axis_in_parent(obj, fe)
        loc = rest.translation
        return Matrix.Translation(loc) @ Matrix.Rotation(q, 4, d) @ Matrix.Translation(-loc) @ rest
    if kind == 'LIN':
        return Matrix.Translation(axis_in_parent(obj, fe) * q) @ rest
    return rest


def _unwrap(a, ref):
    return a + 2.0 * math.pi * round((ref - a) / (2.0 * math.pi))


def extract_q(obj, basis, ref=0.0, fe=None):
    """Inverso de basis_for: projeta uma transformação qualquer no único movimento permitido."""
    rest = get_rest(obj)
    kind = dof_kind(obj)
    if kind == 'LIN':
        return axis_in_parent(obj, fe).dot(basis.translation - rest.translation)
    if kind == 'ROT':
        if obj.mech.axis_space == 'LOCAL':
            rel = (rest.to_3x3().normalized().inverted_safe() @ basis.to_3x3().normalized()).to_quaternion()
            d = AXIS_VEC[obj.mech.axis]
        else:
            rel = (basis.to_3x3().normalized() @ rest.to_3x3().normalized().inverted_safe()).to_quaternion()
            d = axis_in_parent(obj, fe)
        a = 2.0 * math.atan2(Vector((rel.x, rel.y, rel.z)).dot(d), rel.w)
        return _unwrap(a, ref)
    return 0.0


def world_axis(fe, obj, override=None):
    """Direção do eixo da peça no mundo."""
    if obj.mech.axis_space == 'WORLD':
        return AXIS_VEC[obj.mech.axis].copy()
    W = fe.world(obj, override)
    return (W.to_3x3().normalized() @ AXIS_VEC[obj.mech.axis]).normalized()


def pitch_radius(obj):
    """Raio de operação (para engrenagem: dos dentes externos; coroa: dos internos)."""
    m = obj.mech
    if m.role == 'GEAR':
        return (m.teeth / 2.0 + (0.0 if m.internal else m.shift)) * m.module
    return m.radius


def gear_ext(obj):
    """Dentes externos (dentes, módulo, raio) ou None."""
    m = obj.mech
    if m.role != 'GEAR' or m.internal:
        return None
    return m.teeth, m.module, (m.teeth / 2.0 + m.shift) * m.module


def gear_int(obj):
    """Dentes internos (dentes, módulo, raio) ou None."""
    m = obj.mech
    if m.role != 'GEAR':
        return None
    if m.internal:
        return m.teeth, m.module, m.teeth * m.module / 2.0
    if m.both_teeth and m.inner_profile == 'INVOLUTE':
        im = m.inner_module if m.inner_module > 0 else m.module
        return m.inner_teeth, im, m.inner_teeth * im / 2.0
    return None


def toothings(obj):
    """Dentaduras da peça: dentes externos/internos de uma engrenagem e seções 'engrenagem
    embutida' de um eixo. z = posição ao longo do eixo da peça (local)."""
    m = obj.mech
    out = []
    if m.role == 'GEAR':
        e, i = gear_ext(obj), gear_int(obj)
        if e:
            out.append(dict(ext=True, teeth=e[0], module=e[1], radius=e[2], z=0.0, width=m.thickness))
        if i:
            out.append(dict(ext=False, teeth=i[0], module=i[1], radius=i[2], z=0.0, width=m.thickness))
    elif m.role == 'ROTOR' and len(m.shaft_sections):
        total = sum(max(sec.length, 1e-4) for sec in m.shaft_sections)
        z = -total / 2.0
        for sec in m.shaft_sections:
            L = max(sec.length, 1e-4)
            if sec.kind == 'GEAR':
                out.append(dict(ext=True, teeth=sec.teeth, module=sec.module,
                                radius=(sec.teeth / 2.0 + sec.g_shift) * sec.module,
                                z=z + L / 2.0, width=L))
            z += L
    elif m.gen_kind == 'BALANCER':
        if m.bal_teeth >= 3:
            out.append(dict(ext=True, teeth=m.bal_teeth, module=m.bal_module, radius=m.bal_teeth * m.bal_module / 2.0,
                            z=m.bal_gear_pos, width=m.bal_gear_w))
    elif m.gen_kind == 'BASKET':
        # engrenagens atrás da campana (origem na face de dentro do fundo)
        from . import clutch
        for teeth, module, shift, zc, w in clutch.basket_gears(clutch.raw_spec(m)):
            out.append(dict(ext=True, teeth=teeth, module=module, radius=(teeth / 2.0 + shift) * module,
                            z=zc, width=w))
    return out


def _tooth_center(fe, obj, t):
    W = fe.world(obj)
    if abs(t["z"]) < 1e-12:
        return W.translation.copy()
    ax = AXIS_VEC[obj.mech.axis]
    if obj.mech.axis_space == 'WORLD':
        return W.translation + ax * t["z"] * _mean_scale(W)
    return W @ (ax * t["z"])


def internal_pair(a, b, sa=1.0, sb=1.0, dist=None):
    """Para contato por dentro: (coroa, pinhão). Escolhe a combinação que bate com a distância."""
    opts = []
    for ring, pin, sr, sp in ((a, b, sa, sb), (b, a, sb, sa)):
        gi, ge = gear_int(ring), gear_ext(pin)
        if gi and ge and gi[2] * sr > ge[2] * sp:
            opts.append((abs((dist or 0.0) - (gi[2] * sr - ge[2] * sp)) if dist is not None else 0.0, ring, pin))
    if not opts:
        return None, None
    opts.sort(key=lambda x: x[0])
    return opts[0][1], opts[0][2]


def side_feature(obj, sign):
    """(tipo, altura) da lateral na face +Z (sign=1) ou −Z (sign=-1), ou (None, 0)."""
    m = obj.mech
    p = "sf" if sign > 0 else "sb"
    if m.role != 'GEAR':
        return None, 0.0
    if not getattr(m, p + "_on"):
        # corpo vazado com nervuras: as janelas entre as nervuras recebem as garras da outra peça
        return ('WINDOWS', 0.0) if has_windows(obj) else (None, 0.0)
    return getattr(m, p + "_mode"), getattr(m, p + "_height")


def has_windows(obj):
    m = obj.mech
    return (m.role == 'GEAR' and getattr(m, "body_on", False) and getattr(m, "body_open", False)
            and getattr(m, "rib_count", 0) >= 2)


def face_offset(obj, sign):
    """Quanto a lateral está além da face (cubo saliente ou rebaixo), pela última malha gerada."""
    f = obj.get("mech_face")
    try:
        return float(f[0] if sign > 0 else f[1]) if f is not None else 0.0
    except (TypeError, IndexError, ValueError):
        return 0.0


def facing_signs(fe, a, b):
    aa, ca, _ = fe.axis_center(a)
    ab, cb, _ = fe.axis_center(b)
    sa = 1 if (cb - ca).dot(aa) >= 0 else -1
    sb = -1 if (ca - cb).dot(ab) < 0 else 1
    return sa, sb


def has_sides(obj):
    return obj.mech.role == 'GEAR' and (obj.mech.sf_on or obj.mech.sb_on or has_windows(obj))


def facing_features(fe, a, b):
    """Laterais das faces de a e b que estão viradas uma para a outra."""
    aa, ca, _ = fe.axis_center(a)
    ab, cb, _ = fe.axis_center(b)
    d = (cb - ca).dot(aa)
    sa = 1 if d >= 0 else -1                       # face de a virada para b
    sb = -1 if (ca - cb).dot(ab) < 0 else 1        # face de b virada para a
    return side_feature(a, sa), side_feature(b, sb)


def _mean_scale(mat):
    s = mat.to_scale()
    return (abs(s.x) + abs(s.y) + abs(s.z)) / 3.0


def _sign(x):
    return -1.0 if x < 0 else 1.0


def _fcurve(obj, path, index=0):
    ad = obj.animation_data
    act = ad.action if ad else None
    if act is None:
        return None
    for fc in act.fcurves:
        if fc.data_path == path and fc.array_index == index:
            return fc
    return None


def animated_basis(obj, frame):
    """matrix_basis do objeto no quadro pedido (avalia keyframes de transformação)."""
    ad = obj.animation_data
    act = ad.action if ad else None
    if act is None:
        return obj.matrix_basis.copy()
    loc = list(obj.location)
    scl = list(obj.scale)
    eul = list(obj.rotation_euler)
    quat = list(obj.rotation_quaternion)
    aa = list(obj.rotation_axis_angle)
    found = False
    for fc in act.fcurves:
        dp, i = fc.data_path, fc.array_index
        if dp == 'location':
            loc[i] = fc.evaluate(frame); found = True
        elif dp == 'scale':
            scl[i] = fc.evaluate(frame); found = True
        elif dp == 'rotation_euler':
            eul[i] = fc.evaluate(frame); found = True
        elif dp == 'rotation_quaternion':
            quat[i] = fc.evaluate(frame); found = True
        elif dp == 'rotation_axis_angle':
            aa[i] = fc.evaluate(frame); found = True
    if not found:
        return obj.matrix_basis.copy()
    mode = obj.rotation_mode
    if mode == 'QUATERNION':
        rot = Quaternion(quat).normalized().to_matrix()
    elif mode == 'AXIS_ANGLE':
        rot = Matrix.Rotation(aa[0], 3, Vector(aa[1:4]))
    else:
        rot = Euler(eul, mode).to_matrix()
    return Matrix.LocRotScale(Vector(loc), rot, Vector(scl))


def drive_value_at(obj, frame):
    fc = _fcurve(obj, 'mech.drive_value')
    if fc is not None:
        return fc.evaluate(frame)
    return obj.mech.drive_value


# ---------------------------------------------------------------- cache de malhas

_mesh_cache = {}


def _mesh_data(obj, use_eval):
    key = (obj.name, bool(use_eval))
    d = _mesh_cache.get(key)
    if d is not None:
        return d
    if obj.type != 'MESH' and not use_eval:
        return None
    me = None
    owner = None
    if use_eval:
        try:
            dg = bpy.context.evaluated_depsgraph_get()
            owner = obj.evaluated_get(dg)
            me = owner.to_mesh()
        except Exception:
            me, owner = None, None
    if me is None:
        if obj.type != 'MESH':
            return None
        me = obj.data
    n = len(me.vertices)
    if n == 0 or len(me.polygons) == 0:
        if owner is not None:
            owner.to_mesh_clear()
        return None
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    polys = [tuple(p.vertices) for p in me.polygons]
    if owner is not None:
        owner.to_mesh_clear()
    radius = float(np.sqrt((co ** 2).sum(axis=1)).max())
    tree = BVHTree.FromPolygons(co.tolist(), polys)
    # pontos de amostra (vértices + centros das faces) para o teste "está dentro"
    centers = np.array([co[list(p)].mean(axis=0) for p in polys])
    samples = np.vstack((co, centers))
    d = (co, polys, radius, tree, samples)
    _mesh_cache[key] = d
    return d


# ---------------------------------------------------------------- estado

class SimState:
    def __init__(self):
        self.drag_values = {}   # peças arrastadas com o mouse: nome -> q (não é zerado no reset)
        self.written = {}       # última matrix_basis escrita pelo addon (para reconhecer edições do usuário)
        self.reset()

    def reset(self):
        self.last_frame = None
        self.values = {}        # nome do objeto -> q
        self.offsets = {}       # uid da conexão -> deslocamento (None = desengatada)
        self.status = {}        # uid -> texto
        self.free_basis = {}    # bielas etc: nome -> matrix_basis
        self.hist = None        # (quadro, valores) do último quadro calculado
        self.strobe = None      # (peça, graus por quadro, passo dos dentes em graus) ou None


_states = {}


def get_state(scene):
    st = _states.get(scene.name)
    if st is None:
        st = SimState()
        _states[scene.name] = st
    return st


def get_status(scene, uid):
    return get_state(scene).status.get(uid, "")


def get_value(scene, obj):
    return get_state(scene).values.get(obj.name)


# ---------------------------------------------------------------- avaliação de um quadro

class FrameEval:
    def __init__(self, scene, frame, st):
        self.scene = scene
        self.frame = frame
        self.st = st
        self.B = {}
        self.q = {}
        self.determined = set()
        self.contact_driven = set()
        self.written = set()
        self.link_targets = set()
        self.auto_links = []
        self.slide = {}          # peça rotativa -> deslocamento ao longo do próprio eixo (garfo)
        self.shift_done = set()  # conexões de seleção de marchas já resolvidas neste quadro

    # transformações
    def basis(self, obj, override=None):
        if override and obj.name in override:
            return override[obj.name]
        b = self.B.get(obj.name)
        if b is None:
            b = animated_basis(obj, self.frame)
            self.B[obj.name] = b
        return b

    def world(self, obj, override=None):
        b = self.basis(obj, override)
        if obj.parent is not None:
            return self.world(obj.parent, override) @ obj.matrix_parent_inverse @ b
        return b

    def axis_center(self, obj):
        W = self.world(obj)
        return world_axis(self, obj), W.translation.copy(), _mean_scale(W)

    def set_q(self, obj, q):
        q = clamp_limits(obj, q)
        self.q[obj.name] = q
        self.B[obj.name] = basis_for(obj, q, self)
        self.determined.add(obj.name)
        self.written.add(obj.name)

    def set_basis(self, obj, basis):
        """Define a transformação completa (peça presa a outra)."""
        self.B[obj.name] = basis
        if dof_kind(obj) is not None:
            self.q[obj.name] = extract_q(obj, basis, self.q.get(obj.name, 0.0), self)
        else:
            self.st.free_basis[obj.name] = basis
        self.determined.add(obj.name)
        self.written.add(obj.name)

    def ready(self, obj):
        if obj.name in self.determined:
            return True
        return not is_mech(obj) and obj.name not in self.link_targets


def clamp_limits(obj, q):
    m = obj.mech
    if m.use_limits:
        lo = user_to_internal(obj, m.limit_min)
        hi = user_to_internal(obj, m.limit_max)
        q = min(max(q, min(lo, hi)), max(lo, hi))
    return q


def _status(fe, link, text):
    fe.st.status[link.uid] = text


# ---- relação das conexões cinemáticas ------------------------------------

def _gear_sign(fe, a, b):
    a1, _, _ = fe.axis_center(a)
    a2, _, _ = fe.axis_center(b)
    d = a1.dot(a2)
    return _sign(d) if abs(d) > 0.9 else 1.0


def _engaged_gears(fe, link, internal):
    s, t = link.source, link.target
    a1, c1, sc1 = fe.axis_center(s)
    a2, c2, sc2 = fe.axis_center(t)
    if abs(a1.dot(a2)) < 0.98:
        return True  # eixos não paralelos (cônicas): não verifica
    v = c2 - c1
    axial = v.dot(a1)
    d = (v - a1 * axial).length
    if internal:
        ring, pin = internal_pair(s, t, sc1, sc2, d)
        if ring is None:
            r1, r2 = pitch_radius(s) * sc1, pitch_radius(t) * sc2
            expected = abs(r1 - r2)
        else:
            sr, sp = (sc1, sc2) if ring is s else (sc2, sc1)
            expected = gear_int(ring)[2] * sr - gear_ext(pin)[2] * sp
    else:
        e1, e2 = gear_ext(s), gear_ext(t)
        r1 = (e1[2] if e1 else pitch_radius(s)) * sc1
        r2 = (e2[2] if e2 else pitch_radius(t)) * sc2
        expected = r1 + r2
    if abs(d - expected) > link.tolerance:
        return False
    w = (s.mech.thickness * sc1 + t.mech.thickness * sc2) / 2.0
    if w > 0 and abs(axial) > w + link.tolerance * 0.5:
        return False
    return True


def _engaged_toothing(fe, link, ta=None, tb=None):
    s, t = link.source, link.target
    ta = ta if ta is not None else link.ta
    tb = tb if tb is not None else link.tb
    a1, _, sc1 = fe.axis_center(s)
    a2, _, sc2 = fe.axis_center(t)
    if abs(a1.dot(a2)) < 0.98:
        return True
    v = _tooth_center(fe, t, tb) - _tooth_center(fe, s, ta)
    axial = v.dot(a1)
    d = (v - a1 * axial).length
    ra, rb = ta["radius"] * sc1, tb["radius"] * sc2
    expected = ra + rb if (ta["ext"] and tb["ext"]) else abs(ra - rb)
    if abs(d - expected) > link.tolerance:
        return False
    return abs(axial) <= (ta["width"] * sc1 + tb["width"] * sc2) / 2.0 + link.tolerance * 0.5


def _engaged_dog(fe, link):
    """Embreagem de garras: peças no mesmo eixo, com as faces perto o bastante para as garras
    entrarem nos entalhes (ou nas garras da outra)."""
    s, t = link.source, link.target
    a1, c1, sc1 = fe.axis_center(s)
    a2, c2, sc2 = fe.axis_center(t)
    if abs(a1.dot(a2)) < 0.995:
        return False
    v = c2 - c1
    axial = v.dot(a1)
    if (v - a1 * axial).length > max(link.tolerance, 1e-4):
        return False
    gap = abs(axial) - (s.mech.thickness * sc1 + t.mech.thickness * sc2) / 2.0
    sa, sb = facing_signs(fe, s, t)
    (ma, ha), (mb, hb) = facing_features(fe, s, t)
    # laterais na ponta do cubo; janelas de corpo vazado ficam na face do aro
    gap -= ((0.0 if ma == 'WINDOWS' else face_offset(s, sa)) * sc1
            + (0.0 if mb == 'WINDOWS' else face_offset(t, sb)) * sc2)
    if ma is None or mb is None or 'DOGS' not in (ma, mb):
        return False                    # as duas faces precisam de laterais, com garras em pelo menos uma
    h = ha * sc1 + hb * sc2                              # garras + profundidade dos entalhes
    if h <= 0:
        return False
    return gap < h * 0.98


def _rack_geometry(fe, link):
    """Retorna (pinhão, cremalheira, sinal, engatado)."""
    s, t = link.source, link.target
    if dof_kind(s) == 'ROT':
        pin, rack = s, t
    else:
        pin, rack = t, s
    aP, cP, scP = fe.axis_center(pin)
    dR, oR, scR = fe.axis_center(rack)
    v = cP - oR
    along = v.dot(dR)
    axial = v.dot(aP)
    perp = v - dR * along - aP * axial
    rp = pitch_radius(pin) * scP
    sign = 1.0
    if perp.length > 1e-9:
        contact = -perp.normalized() * rp
        vel = aP.cross(contact)
        sign = _sign(vel.dot(dR))
    engaged = True
    if link.check_engagement:
        half = rack.mech.rack_length * scR / 2.0
        w = (pin.mech.thickness * scP + rack.mech.thickness * scR) / 2.0
        engaged = (abs(along) <= half + link.tolerance and abs(perp.length - rp) <= link.tolerance
                   and (w <= 0 or abs(axial) <= w + link.tolerance * 0.5))
    return pin, rack, sign, engaged


def _manual_pair(fe, link):
    """Dentaduras que engrenam numa conexão manual quando uma das peças não é uma engrenagem
    simples (campana com 1 ou 2 engrenagens, eixo com engrenagem embutida). Antes a relação era
    feita pelo raio, e com dentes de passo diferente os dentes 'escorregavam' uns nos outros."""
    s, t = link.source, link.target
    if s is None or t is None or (s.mech.role == 'GEAR' and t.mech.role == 'GEAR'):
        return None
    key = (link.uid if hasattr(link, "uid") else id(link), s.name, t.name, link.link_type)
    cache = fe.__dict__.setdefault("_pairs", {}) if hasattr(fe, "__dict__") else {}
    if key in cache:
        return cache[key]
    best = None
    try:
        tas, tbs = toothings(s), toothings(t)
        if tas and tbs:
            a1, _, sc1 = fe.axis_center(s)
            _, _, sc2 = fe.axis_center(t)
            internal = link.link_type == 'GEAR_INTERNAL'
            for ta in tas:
                pa = _tooth_center(fe, s, ta)
                for tb in tbs:
                    if internal == (ta["ext"] and tb["ext"]) or (not ta["ext"] and not tb["ext"]):
                        continue
                    v = _tooth_center(fe, t, tb) - pa
                    axial = v.dot(a1)
                    d = (v - a1 * axial).length
                    ra, rb = ta["radius"] * sc1, tb["radius"] * sc2
                    expected = ra + rb if not internal else abs(ra - rb)
                    over = max(0.0, abs(axial) - (ta["width"] * sc1 + tb["width"] * sc2) / 2.0)
                    score = abs(d - expected) + over
                    if best is None or score < best[0]:
                        best = (score, ta, tb)
    except Exception:
        best = None
    res = (best[1], best[2]) if best else None
    cache[key] = res
    return res


def module_mismatch(fe, link):
    """(módulo origem, módulo alvo) se as dentaduras de um engrenamento manual têm passo
    diferente (os dentes não encaixam de verdade), senão None."""
    if link.link_type not in ('GEAR', 'GEAR_INTERNAL'):
        return None
    pair = _manual_pair(fe, link)
    if pair is not None:
        ma, mb = pair[0]["module"], pair[1]["module"]
    else:
        e1, e2 = gear_ext(link.source), gear_ext(link.target)
        if not e1 or not e2 or link.link_type != 'GEAR':
            return None
        ma, mb = e1[1], e2[1]
    try:
        ma *= fe.axis_center(link.source)[2]
        mb *= fe.axis_center(link.target)[2]
    except Exception:
        pass
    if ma > 0 and mb > 0 and abs(ma - mb) > 0.02 * max(ma, mb):
        return ma, mb
    return None


def _kinematic_ratio(fe, link):
    """(k, engatado): q_alvo = off + k * q_origem (unidades internas)."""
    s, t = link.source, link.target
    lt = link.link_type
    engaged = True
    k = 1.0
    if lt == 'DOG':
        k = _gear_sign(fe, s, t)
        engaged = _engaged_dog(fe, link)
    elif lt in ('GEAR', 'GEAR_INTERNAL') and getattr(link, "ta", None) is not None:
        sg = _gear_sign(fe, s, t)
        k = (sg if lt == 'GEAR_INTERNAL' else -sg) * link.ta["teeth"] / link.tb["teeth"]
        engaged = _engaged_toothing(fe, link)
    elif lt in ('GEAR', 'GEAR_INTERNAL') and _manual_pair(fe, link) is not None:
        # campana / eixo com engrenagem embutida: relação pelos dentes da dentadura que engrena
        ta, tb = _manual_pair(fe, link)
        sg = _gear_sign(fe, s, t)
        k = (sg if lt == 'GEAR_INTERNAL' else -sg) * ta["teeth"] / tb["teeth"]
        if link.check_engagement:
            engaged = _engaged_toothing(fe, link, ta, tb)
    elif lt in ('GEAR', 'GEAR_INTERNAL'):
        if lt == 'GEAR_INTERNAL':
            ring, pin = internal_pair(s, t)
            ns = (gear_int(s) if s is ring else gear_ext(s) or (None,))[0] if ring else None
            nt = (gear_int(t) if t is ring else gear_ext(t) or (None,))[0] if ring else None
        else:
            es, et = gear_ext(s), gear_ext(t)
            ns, nt = (es[0] if es else None), (et[0] if et else None)
        ratio = (ns / nt) if (ns and nt) else pitch_radius(s) / pitch_radius(t)
        sg = _gear_sign(fe, s, t)
        k = (sg if lt == 'GEAR_INTERNAL' else -sg) * ratio
        if link.check_engagement:
            engaged = _engaged_gears(fe, link, lt == 'GEAR_INTERNAL')
    elif lt == 'COAXIAL':
        k = _gear_sign(fe, s, t)
    elif lt == 'CLUTCH':
        k = _gear_sign(fe, s, t)
        engaged = _animated_link_value(fe, link, "clutch_engaged", True)
    elif lt == 'BELT':
        k = _gear_sign(fe, s, t) * pitch_radius(s) / pitch_radius(t)
        if link.crossed:
            k = -k
    elif lt == 'RACK':
        pin, rack, sign, engaged = _rack_geometry(fe, link)
        rp = pitch_radius(pin) * fe.axis_center(pin)[2]
        k = sign * rp if s is pin else sign / rp
    elif lt == 'WORM':
        nt = t.mech.teeth if t.mech.role == 'GEAR' else 30
        k = link.worm_starts / nt
    elif lt == 'RATIO':
        f_s = math.degrees(1.0) if dof_kind(s) == 'ROT' else 1.0
        f_t = math.radians(1.0) if dof_kind(t) == 'ROT' else 1.0
        k = link.ratio * f_s * f_t
    if getattr(link, "reverse", False) and reverse_allowed(fe, link):
        k = -k
    return k, engaged


# Conexões em que o sentido é imposto pela física: "Inverter sentido" não vale (projetos antigos
# que tinham isso ligado passam a girar certo, sem precisar mexer nos dados).
RIGID_SENSE = {'COAXIAL', 'CLUTCH', 'DOG'}


def reverse_allowed(fe, link):
    """'Inverter sentido' só vale onde o sentido não é definido pela geometria: cônicas (eixos não
    paralelos), relação livre, correia, cremalheira, sem-fim. Peças no mesmo eixo e engrenagens de
    eixos paralelos sempre giram no sentido físico."""
    lt = link.link_type
    if lt in RIGID_SENSE:
        return False
    if lt in ('GEAR', 'GEAR_INTERNAL') and link.source is not None and link.target is not None:
        try:
            a1 = fe.axis_center(link.source)[0]
            a2 = fe.axis_center(link.target)[0]
        except Exception:
            return True
        return abs(a1.dot(a2)) <= 0.9
    return True


def _animated_link_value(fe, link, prop, default):
    """Valor de uma propriedade da conexão no quadro sendo calculado (lê a animação direto,
    porque o solver roda antes do Blender avaliar as curvas e também recalcula quadros passados)."""
    v = getattr(link, prop, default)
    ad = fe.scene.animation_data
    if ad is None or ad.action is None or not hasattr(link, "path_from_id"):
        return v
    try:
        path = link.path_from_id(prop)
    except (ValueError, TypeError):
        return v
    fc = ad.action.fcurves.find(path)
    if fc is None:
        return v
    val = fc.evaluate(fe.frame)
    return bool(val >= 0.5) if isinstance(v, bool) else val


def _checks(link):
    """A conexão só transmite quando há contato (e guarda a posição relativa ao engatar)?"""
    return link.check_engagement or link.link_type in ('DOG', 'CLUTCH')


def _static_offset(link):
    if link.link_type == 'RATIO':
        return user_to_internal(link.target, link.offset)
    return 0.0


def _do_kinematic(fe, link, forward):
    s, t = link.source, link.target
    if dof_kind(s) is None or dof_kind(t) is None:
        _status(fe, link, "Error: source and target must be parts that rotate or slide")
        return
    if link.link_type == 'RACK' and {dof_kind(s), dof_kind(t)} != {'ROT', 'LIN'}:
        _status(fe, link, "Error: needs one rotating part and one sliding part")
        return
    if abs(pitch_radius(t)) < 1e-12 or abs(pitch_radius(s)) < 1e-12:
        _status(fe, link, "Error: zero radius")
        return
    k, engaged = _kinematic_ratio(fe, link)
    uid = link.uid
    if not engaged:
        fe.st.offsets[uid] = None
        if link.link_type == 'CLUTCH':
            # livre: fica onde parou (a posição guardada é reaplicada, inclusive ao voltar no tempo)
            if t.name not in fe.determined:
                fe.B[t.name] = basis_for(t, fe.q.get(t.name, 0.0), fe)
                fe.written.add(t.name)
            _status(fe, link, "Disengaged")
        else:
            _status(fe, link, "Out of mesh (no contact)")
        return
    if _checks(link):
        off = fe.st.offsets.get(uid, "new")
        if off is None or off == "new":
            qs = fe.q.get(s.name, 0.0)
            qt = fe.q.get(t.name, 0.0)
            off = qt - k * qs if off is None else _static_offset(link)
        fe.st.offsets[uid] = off
    else:
        off = _static_offset(link)
    if forward:
        fe.set_q(t, off + k * fe.q.get(s.name, 0.0))
    else:
        if abs(k) < 1e-12:
            return
        fe.set_q(s, (fe.q.get(t.name, 0.0) - off) / k)
    mm = module_mismatch(fe, link)
    if mm:
        _status(fe, link, tr("Warning: different modules (%.2f × %.2f mm): the teeth do not mesh")
                % (mm[0] * 1000.0, mm[1] * 1000.0))
        return
    _status(fe, link, "Meshed" if _checks(link) else "OK")


# ---- biela-manivela ---------------------------------------------------------

def _do_crank(fe, link):
    crank, piston = link.source, link.target
    if dof_kind(crank) != 'ROT' or dof_kind(piston) != 'LIN':
        _status(fe, link, "Error: the source must rotate (crank) and the target must slide (piston)")
        return
    a, C, _ = fe.axis_center(crank)
    q_c = fe.q.get(crank.name, 0.0)
    rest_over = {crank.name: basis_for(crank, 0.0, fe), piston.name: basis_for(piston, 0.0, fe)}

    Wp_rest = fe.world(piston, rest_over)
    D = world_axis(fe, piston, rest_over)
    wrist_off = Vector()
    if link.wrist_object is not None:
        wrist_off = fe.world(link.wrist_object).translation - fe.world(piston).translation
    S0 = Wp_rest.translation + wrist_off

    if link.pin_object is not None:
        pin_now = fe.world(link.pin_object).translation.copy()
        pin_rest = fe.world(link.pin_object, rest_over).translation.copy()
    else:
        C_rest = fe.world(crank, rest_over).translation
        to_p = S0 - C_rest
        to_p = to_p - a * to_p.dot(a)
        if to_p.length < 1e-9:
            to_p = a.orthogonal()
        base_dir = Matrix.Rotation(link.crank_angle, 3, a) @ to_p.normalized()
        pin_rest = C_rest + base_dir * link.crank_radius
        pin_now = C + (Matrix.Rotation(q_c, 3, a) @ base_dir) * link.crank_radius

    L = link.rod_length if link.rod_length > 0 else (S0 - pin_rest).length
    w0 = S0 - pin_rest
    b0 = D.dot(w0)
    c0 = w0.dot(w0) - L * L
    disc0 = max(b0 * b0 - c0, 0.0)
    r_plus, r_minus = -b0 + math.sqrt(disc0), -b0 - math.sqrt(disc0)
    sigma = 1.0 if abs(r_plus) <= abs(r_minus) else -1.0

    w = S0 - pin_now
    b = D.dot(w)
    c = w.dot(w) - L * L
    disc = b * b - c
    if disc < 0:
        _status(fe, link, "Warning: connecting rod too short for this position")
        disc = 0.0
    else:
        _status(fe, link, "OK")
    t = -b + sigma * math.sqrt(disc)
    fe.set_q(piston, t)

    rod = link.rod
    if rod is not None and rod not in (crank, piston):
        if not rod.mech.rest_valid:
            capture_rest(rod)
        S = S0 + D * fe.q[piston.name]
        d0 = S0 - pin_rest
        d1 = S - pin_now
        if d0.length > 1e-9 and d1.length > 1e-9:
            R = d0.rotation_difference(d1).to_matrix().to_4x4()
        else:
            R = Matrix.Identity(4)
        Wr0 = fe.world(rod, {rod.name: get_rest(rod), **rest_over})
        new_w = Matrix.Translation(pin_now) @ R @ Matrix.Translation(-pin_rest) @ Wr0
        if rod.parent is not None:
            P = fe.world(rod.parent) @ rod.matrix_parent_inverse
            new_b = P.inverted_safe() @ new_w
        else:
            new_b = new_w
        fe.B[rod.name] = new_b
        fe.st.free_basis[rod.name] = new_b
        fe.determined.add(rod.name)
        fe.written.add(rod.name)


# ---- contato ----------------------------------------------------------------

def _any_inside(tree, points, eps):
    for p in points:
        loc, nor, _, _ = tree.find_nearest(p)
        if loc is None:
            continue
        if (Vector(p) - loc).dot(nor) < -eps:
            return True
    return False


def _do_contact(fe, link, precision):
    src, tgt = link.source, link.target
    kind = dof_kind(tgt)
    if kind is None:
        _status(fe, link, "Error: the target must be a part that rotates or slides")
        return
    sd = _mesh_data(src, link.use_evaluated)
    td = _mesh_data(tgt, link.use_evaluated)
    if sd is None or td is None:
        _status(fe, link, "Error: source and target must have a mesh")
        return
    s_co, s_polys, s_rad, _, s_samples = sd
    _, _, t_rad, t_tree, t_samples = td
    eps = 1e-5 * max(s_rad, t_rad, 1e-6)

    Ws = fe.world(src)
    q_prev = fe.q.get(tgt.name, 0.0)
    spring = link.contact_mode == 'SPRING'

    if kind == 'ROT':
        step = math.radians(link.contact_step)
        travel = math.radians(link.max_travel)
    else:
        step = link.contact_step
        travel = link.max_travel

    Wt0 = fe.world(tgt, {tgt.name: basis_for(tgt, q_prev, fe)})
    reach = s_rad * _mean_scale(Ws) * 1.75 + t_rad * _mean_scale(Wt0) * 1.75
    if kind == 'LIN':
        reach += travel
    if (Ws.translation - Wt0.translation).length > reach:
        q = 0.0 if spring else q_prev
        fe.set_q(tgt, q)
        fe.contact_driven.add(tgt.name)
        _status(fe, link, "No contact")
        return

    def overlaps(q):
        Wt = fe.world(tgt, {tgt.name: basis_for(tgt, q, fe)})
        M = np.array(Wt.inverted_safe() @ Ws)
        R, T = M[:3, :3], M[:3, 3]
        pts = s_co @ R.T + T
        tree = BVHTree.FromPolygons(pts.tolist(), s_polys)
        if t_tree.overlap(tree):
            return True
        # faces coincidentes não geram interseção de triângulos: testa pontos dentro do volume
        return (_any_inside(t_tree, (s_samples @ R.T + T).tolist(), eps)
                or _any_inside(tree, t_samples.tolist(), eps))

    def boundary(lo, hi):
        """lo: posição com colisão, hi: livre -> devolve a posição livre mais próxima de lo."""
        for _ in range(precision):
            mid = (lo + hi) / 2.0
            if overlaps(mid):
                lo = mid
            else:
                hi = mid
        return hi

    q = q_prev
    status = "No contact"
    if overlaps(q):
        # 1) empurra para fora da peça motora
        dirs = {'AUTO': (1.0, -1.0), 'POS': (1.0,), 'NEG': (-1.0,)}[link.contact_dir]
        n = max(1, int(math.ceil(travel / step)))
        result = None
        for i in range(1, n + 1):
            dist = min(i * step, travel)
            prev = min((i - 1) * step, travel)
            for sg in dirs:
                cand = q_prev + sg * dist
                if not overlaps(cand):
                    result = boundary(q_prev + sg * prev, cand)
                    break
            if result is not None:
                break
        if result is None:
            status = "Stuck (no free position found within the travel)"
        else:
            q = result
            status = "Pushing"
    elif spring and abs(q) > 1e-12:
        # 2) mola: volta em direção ao repouso até encostar de novo
        sg = -1.0 if q > 0 else 1.0
        last_free = q
        while True:
            cand = last_free + sg * step
            if (sg < 0 and cand <= 0.0) or (sg > 0 and cand >= 0.0):
                cand = 0.0
            if overlaps(cand):
                q = boundary(cand, last_free)
                status = "Touching (spring)"
                break
            last_free = cand
            if cand == 0.0:
                q = 0.0
                break
    fe.set_q(tgt, q)
    _status(fe, link, status)
    fe.contact_driven.add(tgt.name)


# ---- prender / rolamento ----------------------------------------------------

def attach_rel_matrix(link):
    m = link.attach_rel
    return Matrix((m[0:4], m[4:8], m[8:12], m[12:16]))


def _carrier_real(src, mode):
    """Referencial da origem usado pela conexão Prender, a partir das matrizes atuais do Blender."""
    if mode == 'CARRIER' and dof_kind(src) == 'ROT' and src.mech.rest_valid:
        return parent_matrix(src) @ basis_for(src, 0.0)
    return src.matrix_world


def capture_attach(link):
    """Grava a posição relativa atual do alvo em relação à origem."""
    if link.source is None or link.target is None:
        return
    rel = _carrier_real(link.source, link.attach_mode).inverted_safe() @ link.target.matrix_world
    link.attach_rel = [v for row in rel for v in row]
    link.attach_valid = True


def _do_attach(fe, link):
    src, tgt = link.source, link.target
    if not link.attach_valid:
        capture_attach(link)
    if link.attach_mode == 'CARRIER' and dof_kind(src) == 'ROT':
        Ws = fe.world(src, {src.name: basis_for(src, 0.0, fe)})   # sem o giro próprio da origem
    else:
        Ws = fe.world(src)
    W = Ws @ attach_rel_matrix(link)
    fe.set_basis(tgt, parent_matrix(tgt, fe).inverted_safe() @ W)
    _status(fe, link, "Attached")


def _do_bearing(fe, link):
    inner, cage, outer = link.source, link.target, link.bearing_outer
    if dof_kind(inner) != 'ROT' or dof_kind(cage) != 'ROT':
        _status(fe, link, "Error: inner ring and cage must be rotating parts")
        return
    g = link.bearing_ratio
    qi = fe.q.get(inner.name, 0.0) * _gear_sign(fe, inner, cage)
    qo = 0.0
    if outer is not None and dof_kind(outer) == 'ROT':
        qo = fe.q.get(outer.name, 0.0) * _gear_sign(fe, outer, cage)
    q = ((1.0 - g) * qi + (1.0 + g) * qo) / 2.0
    fe.set_q(cage, -q if link.reverse else q)
    _status(fe, link, "OK")


# ---- engrenamento automático -------------------------------------------------

class AutoLink:
    """Conexão virtual criada a cada quadro entre engrenagens que se tocam."""
    __slots__ = ("uid", "link_type", "source", "target", "enabled", "reverse", "check_engagement",
                 "tolerance", "ratio", "offset", "crossed", "worm_starts", "name", "ta", "tb")

    def __init__(self, link_type, source, target, tolerance):
        self.uid = "auto:%s|%s" % (source.name, target.name)
        self.name = "%s ↔ %s" % (source.name, target.name)
        self.link_type = link_type
        self.source, self.target = source, target
        self.enabled = True
        self.reverse = False
        self.check_engagement = True
        self.tolerance = tolerance
        self.ratio, self.offset, self.crossed, self.worm_starts = 1.0, 0.0, False, 1
        self.ta = self.tb = None


def auto_gear_links(fe, objs, manual_links):
    """Pares engrenagem-engrenagem e engrenagem-cremalheira próximos o bastante para engrenar
    (o teste exato de contato é feito a cada quadro pela própria conexão)."""
    taken = set()
    for l in manual_links:
        taken.add(frozenset((l.source.name, l.target.name)))
    gears_ = [o for o in objs if o.mech.role == 'GEAR' and o.mech.rest_valid]
    racks = [o for o in objs if o.mech.role == 'RACK' and o.mech.rest_valid]
    out = []
    info = {o.name: fe.axis_center(o) for o in gears_ + racks}
    toothed = [(o, toothings(o)) for o in objs if o.mech.rest_valid and o.mech.role in {'GEAR', 'ROTOR'}]
    toothed = [(o, ts) for o, ts in toothed if ts]
    for o, _ in toothed:
        if o.name not in info:
            info[o.name] = fe.axis_center(o)
    for i, (a, tas) in enumerate(toothed):
        aa, ca, sa = info[a.name]
        for b, tbs in toothed[i + 1:]:
            if frozenset((a.name, b.name)) in taken:
                continue
            ab, cb, sb = info[b.name]
            if abs(aa.dot(ab)) < 0.98:
                continue
            best = None
            for ta in tas:
                pa = _tooth_center(fe, a, ta)
                for tb in tbs:
                    if ta["ext"] is False and tb["ext"] is False:
                        continue
                    ma, mb = ta["module"] * sa, tb["module"] * sb
                    if abs(ma - mb) > 0.02 * max(ma, mb):
                        continue
                    v = _tooth_center(fe, b, tb) - pa
                    axial = v.dot(aa)
                    if abs(axial) > (ta["width"] * sa + tb["width"] * sb) / 2.0 + ma:
                        continue
                    d = (v - aa * axial).length
                    ra, rb = ta["radius"] * sa, tb["radius"] * sb
                    if ta["ext"] and tb["ext"]:
                        expected, lt = ra + rb, 'GEAR'
                    else:
                        ring_r, pin_r = (ra, rb) if not ta["ext"] else (rb, ra)
                        if ring_r <= pin_r:
                            continue
                        expected, lt = ring_r - pin_r, 'GEAR_INTERNAL'
                    err = abs(d - expected)
                    if err <= 2.0 * ma and (best is None or err < best[0]):
                        best = (err, lt, ma, ta, tb)
            if best is not None:
                al = AutoLink(best[1], a, b, 0.5 * best[2])
                al.ta, al.tb = best[3], best[4]
                out.append(al)
    # embreagem de garras: peças no mesmo eixo com dentes/entalhes laterais
    sided = [o for o in objs if has_sides(o) and dof_kind(o) == 'ROT' and o.mech.rest_valid]
    for o in sided:
        if o.name not in info:
            info[o.name] = fe.axis_center(o)
    for i, a in enumerate(sided):
        aa, ca, sa = info[a.name]
        for b in sided[i + 1:]:
            if frozenset((a.name, b.name)) in taken:
                continue
            ab, cb, sb = info[b.name]
            if abs(aa.dot(ab)) < 0.995:
                continue
            v = cb - ca
            axial = v.dot(aa)
            size = max(pitch_radius(a) * sa, pitch_radius(b) * sb, 1e-6)
            if (v - aa * axial).length > 0.02 * size:
                continue
            (ma, ha), (mb, hb) = facing_features(fe, a, b)
            if ma is None or mb is None or 'DOGS' not in (ma, mb):
                continue
            reach = (a.mech.thickness * sa + b.mech.thickness * sb) / 2.0 + 3.0 * (ha * sa + hb * sb)
            if abs(axial) > reach:
                continue
            out.append(AutoLink('DOG', a, b, 0.02 * size))
    return out


# ---- passo principal ----------------------------------------------------------

def motor_value(obj, t, frame, st=None):
    m = obj.mech
    rot = dof_kind(obj) == 'ROT'
    conv = math.radians if rot else (lambda x: x)
    if m.motor_mode == 'CONSTANT':
        v = m.speed * 2.0 * math.pi / 60.0 if rot else m.speed
        return conv(m.phase) + v * t
    if m.motor_mode == 'OSCILLATE':
        return conv(m.phase) + conv(m.amplitude) * math.sin(2.0 * math.pi * m.frequency * t)
    if m.motor_mode == 'DRAG':
        return st.drag_values.get(obj.name, 0.0) if st is not None else 0.0
    return conv(drive_value_at(obj, frame))


def mech_objects(scene):
    return [o for o in scene.objects if o.mech.role != 'NONE']


def solve_frame(scene, frame, st):
    settings = scene.mech
    fe = FrameEval(scene, frame, st)
    objs = mech_objects(scene)
    for o in objs:
        if not o.mech.rest_valid:
            capture_rest(o)
        if dof_kind(o) is not None:
            q = st.values.get(o.name, 0.0)
            fe.q[o.name] = q
            fe.B[o.name] = basis_for(o, q, fe)
        elif o.mech.role in STATIC_ROLES:
            fe.B[o.name] = get_rest(o)
            fe.determined.add(o.name)
            fe.written.add(o.name)
        else:
            fe.B[o.name] = st.free_basis.get(o.name, get_rest(o))
    # peças comuns presas a outras: partem da última posição calculada
    for name, b in st.free_basis.items():
        if name not in fe.B and name in scene.objects:
            fe.B[name] = b

    fps = scene.render.fps / (scene.render.fps_base or 1.0)
    t = (frame - scene.frame_start) / fps * getattr(settings, "time_scale", 1.0)
    for o in objs:
        if o.mech.is_motor and dof_kind(o) is not None:
            fe.set_q(o, motor_value(o, t, frame, st))
        elif o.mech.gen_kind == 'DRUM' and o.mech.dr_command and dof_kind(o) == 'ROT':
            fe.set_q(o, drum_command_q(o, frame))

    links = [l for l in settings.links
             if l.enabled and l.source is not None and l.target is not None and l.source != l.target]
    for l in settings.links:
        if not l.enabled:
            st.status[l.uid] = "Disabled"
        elif l.source is None or l.target is None:
            st.status[l.uid] = "Choose source and target"

    # seleção de marchas antes de tudo: o trambulador põe os garfos no lugar e os garfos levam as
    # engrenagens deslizantes; assim os engates (garras, engrenamentos) já veem as peças no lugar
    for lt in ('SHIFT_DRUM', 'FORK_SLIDE', 'SHIFT_SHAFT', 'DETENT'):
        for l in links:
            if l.link_type == lt and l.source.name in fe.determined:
                _do_shift(fe, l)

    if settings.auto_gears:
        autos = auto_gear_links(fe, objs, links)
        fe.auto_links = autos
        links = links + autos
    fe.link_targets = {l.target.name for l in links if not isinstance(l, AutoLink)}
    for l in links:
        if l.link_type == 'CRANK' and l.rod is not None:
            fe.link_targets.add(l.rod.name)
    pending = list(links)
    while pending:
        progress = False
        for l in list(pending):
            if _try_link(fe, l, settings.precision):
                pending.remove(l)
                progress = True
        if progress:
            continue
        # nada avançou: peças sem acionamento ficam paradas e passam a valer como "prontas"
        freed = False
        for l in pending:
            for o in (l.source, l.target):
                if (is_mech(o) or o.name in fe.link_targets) and o.name not in fe.determined:
                    fe.determined.add(o.name)
                    freed = True
                    break
            if freed:
                break
        if not freed:
            break

    st.values = dict(fe.q)
    _check_strobe(scene, st, frame, fe.q)
    return fe


def pattern_pitch(obj):
    """Ângulo (rad) entre dentes/garras/rasgos iguais da peça: se ela girar perto disso (ou mais)
    por quadro, na tela os dentes parecem parados ou girando ao contrário."""
    n = 0
    try:
        for t in toothings(obj):
            n = max(n, int(t["teeth"]))
    except Exception:
        pass
    m = obj.mech
    for attr in ("cl_tab_count", "cl_spl_count"):
        v = getattr(m, attr, 0) if m.gen_kind in {'BASKET', 'FRICTION', 'SEPARATOR', 'CLUTCH_HUB'} else 0
        n = max(n, int(v or 0))
    return (2.0 * math.pi / n) if n >= 3 else None


def _check_strobe(scene, st, frame, q):
    prev = st.hist
    st.hist = (frame, dict(q))
    if prev is None or prev[0] != frame - 1:
        return
    worst = None
    for name, v in q.items():
        if name not in prev[1]:
            continue
        o = scene.objects.get(name)
        if o is None or dof_kind(o) != 'ROT' or not o.visible_get():
            continue
        pitch = pattern_pitch(o)
        if not pitch:
            continue
        step = abs(v - prev[1][name])
        if step > 0.4 * pitch:
            r = step / pitch
            if worst is None or r > worst[3]:
                worst = (name, math.degrees(step), math.degrees(pitch), r)
    st.strobe = worst


def strobe_suggestion(scene):
    """Câmera lenta sugerida para o pior caso (dentes andando no máx. 1/4 de passo por quadro)."""
    st = _states.get(scene.name)
    if st is None or not getattr(st, "strobe", None):
        return None
    name, step, pitch, r = st.strobe
    return name, step, pitch, scene.mech.time_scale * 0.25 / r


def _try_link(fe, l, precision):
    s, t = l.source, l.target
    lt = l.link_type
    if lt in SHIFT_LINKS:
        if l.uid in fe.shift_done:
            return True
        if not fe.ready(s):
            return False
        _do_shift(fe, l)
        return True
    if lt in KINEMATIC:
        s_ready = fe.ready(s)
        t_ready = fe.ready(t)
        if s_ready and not t_ready:
            _do_kinematic(fe, l, True)
            return True
        if lt in INVERTIBLE and t_ready and not s_ready:
            _do_kinematic(fe, l, False)
            return True
        if s_ready and t_ready:
            if lt in INVERTIBLE or _checks(l):
                # já definidas: só atualiza o estado de engate / status
                k, engaged = _kinematic_ratio(fe, l)
                if not engaged:
                    fe.st.offsets[l.uid] = None
                    _status(fe, l, "Out of mesh (no contact)")
                elif _checks(l) and fe.st.offsets.get(l.uid) is None:
                    fe.st.offsets[l.uid] = fe.q.get(t.name, 0.0) - k * fe.q.get(s.name, 0.0)
                    _status(fe, l, "Meshed")
                else:
                    _status(fe, l, "Meshed" if _checks(l) else "OK (defined by another connection)")
            else:
                _status(fe, l, "Ignored: target already driven by another part")
            return True
        return False
    if lt == 'CRANK':
        if not fe.ready(s):
            return False
        if t.name in fe.determined:
            _status(fe, l, "Ignored: piston already driven by another part")
            return True
        _do_crank(fe, l)
        return True
    if lt == 'ATTACH':
        if not fe.ready(s):
            return False
        if t.mech.is_motor and t.mech.role != 'NONE':
            _status(fe, l, "Warning: the target is a motor; the Attach connection takes priority")
        _do_attach(fe, l)
        return True
    if lt == 'BEARING':
        if not fe.ready(s):
            return False
        o = l.bearing_outer
        if o is not None and dof_kind(o) is not None and not fe.ready(o):
            return False
        _do_bearing(fe, l)
        return True
    if lt == 'CONTACT':
        if not fe.ready(s):
            return False
        if t.name in fe.determined and t.name not in fe.contact_driven:
            _status(fe, l, "Ignored: target already driven by a motor/gear")
            return True
        _do_contact(fe, l, precision)
        return True
    return True


SHIFT_LINKS = {'SHIFT_DRUM', 'FORK_SLIDE', 'SHIFT_SHAFT', 'CAM', 'ROCKER', 'DETENT'}


_DETENT_PREV = {}


def drum_command_q(obj, frame):
    """Giro do trambulador comandado pelo valor 'Posição' (animável)."""
    m = obj.mech
    from . import shift
    if getattr(m, "dr_drive", 'POS') == 'PEDAL' and m.dr_pedal is not None:
        v = shift.pedal_drum_position(obj, m.dr_pedal, frame)
        return (v - shift.neutral(m)) * m.dr_step
    fc = _fcurve(obj, "mech.dr_pos")
    v = fc.evaluate(frame) if fc is not None else m.dr_pos
    return (v - shift.neutral(m)) * m.dr_step


def _do_shift(fe, l):
    s, t = l.source, l.target
    fe.shift_done.add(l.uid)
    lt = l.link_type
    if lt == 'SHIFT_SHAFT':
        from . import shift
        if s.mech.gen_kind != 'DRUM':
            _status(fe, l, "The source must be a shift drum")
            return
        if dof_kind(t) != 'ROT':
            _status(fe, l, "The target must rotate (shift shaft)")
            return
        a = shift.shift_shaft_angle(s, t, fe.frame, fe.q.get(s.name, 0.0))
        fe.set_q(t, a)
        _status(fe, l, tr("Pedal %.0f°") % math.degrees(a))
        return
    if lt == 'DETENT':
        from . import shift
        if s.mech.gen_kind != 'DRUM' or not s.mech.dr_star:
            _status(fe, l, "The source must be a shift drum with the star enabled")
            return
        if dof_kind(t) != 'ROT':
            _status(fe, l, "The target must rotate (detent lever)")
            return
        try:
            dr = parent_matrix(s, fe) @ get_rest(s)
            sr = parent_matrix(t, fe) @ get_rest(t)
        except Exception:
            dr, sr = s.matrix_world, t.matrix_world
        a = shift.detent_angle(dr, fe.q.get(s.name, 0.0), sr, s.mech, t.mech, _DETENT_PREV.get(l.uid, 0.0))
        _DETENT_PREV[l.uid] = a
        fe.set_q(t, a)
        _status(fe, l, tr("Detent %.1f°") % math.degrees(a))
        return
    if lt == 'CAM':
        from . import valvetrain
        valvetrain.do_cam_link(fe, l)
        return
    if lt == 'ROCKER':
        from . import valvetrain
        valvetrain.do_rocker_link(fe, l)
        return
    if lt == 'SHIFT_DRUM':
        from . import shift
        m = s.mech
        if m.gen_kind != 'DRUM':
            _status(fe, l, "The source must be a shift drum")
            return
        if dof_kind(t) != 'LIN':
            _status(fe, l, "The target must be a sliding part (fork)")
            return
        if not len(m.drum_tracks):
            _status(fe, l, "The shift drum has no grooves")
            return
        k = min(max(l.drum_track, 0), len(m.drum_tracks) - 1)
        q = fe.q.get(s.name, 0.0)
        dz = shift.fork_shift(m, m.drum_tracks[k], q)
        ad, af = world_axis(fe, s), world_axis(fe, t)
        dot = ad.dot(af)
        sc_d = _mean_scale(fe.world(s))
        sc_f = _mean_scale(parent_matrix(t, fe)) or 1.0
        fe.set_q(t, dz * sc_d / sc_f * (1.0 if dot >= 0 else -1.0))
        names = shift.labels(m)
        p = shift.drum_position(m, q)
        i = int(round(min(max(p, 0), len(names) - 1)))
        txt = tr("Position %s") % names[i] if abs(p - round(p)) < 0.02 else tr("Shifting (%s → %s)") % (
            names[int(math.floor(min(max(p, 0), len(names) - 1)))], names[int(math.ceil(min(max(p, 0), len(names) - 1)))])
        if abs(dot) < 0.9:
            txt = tr("Warning: the drum and fork axes are not parallel. ") + txt
        _status(fe, l, txt)
        return
    # FORK_SLIDE: a engrenagem anda junto com o garfo ao longo do próprio eixo
    qf = fe.q.get(s.name, 0.0)
    af = world_axis(fe, s) if dof_kind(s) == 'LIN' else None
    if af is None:
        _status(fe, l, "The source must be a sliding part (fork)")
        return
    sc_f = _mean_scale(parent_matrix(s, fe)) or 1.0
    move = af * qf * sc_f * l.ratio                  # deslocamento do garfo no mundo
    kind = dof_kind(t)
    if kind == 'ROT':
        ag = world_axis(fe, t)
        sc_t = _mean_scale(parent_matrix(t, fe)) or 1.0
        fe.slide[t.name] = move.dot(ag) / sc_t
        fe.B[t.name] = basis_for(t, fe.q.get(t.name, 0.0), fe)
        fe.written.add(t.name)
        _status(fe, l, tr("OK (slides %.4g)") % fe.slide[t.name])
    elif kind == 'LIN':
        al = world_axis(fe, t)
        sc_t = _mean_scale(parent_matrix(t, fe)) or 1.0
        fe.set_q(t, move.dot(al) / sc_t)
        _status(fe, l, "OK")
    else:
        _status(fe, l, "The target must be a part that rotates or slides")


WRAP_ANGLES = True   # False durante o bake (keyframes precisam de ângulos contínuos)


def _wrap_euler(e):
    two_pi = 2.0 * math.pi
    for i in range(3):
        if abs(e[i]) > two_pi:
            e[i] = math.remainder(e[i], two_pi)
    return e


def _apply(fe):
    for name in fe.written:
        obj = fe.scene.objects.get(name)
        if obj is None:
            continue
        B = fe.B[name]
        fe.st.written[name] = B.copy()
        cur = obj.matrix_basis
        if all(abs(cur[i][j] - B[i][j]) < 1e-7 for i in range(4) for j in range(4)):
            continue
        mode = obj.rotation_mode
        if mode == 'AXIS_ANGLE':
            obj.matrix_basis = B
            continue
        loc, rot, scl = B.decompose()
        obj.location = loc
        obj.scale = scl
        if mode == 'QUATERNION':
            prev = Quaternion(obj.rotation_quaternion)
            if prev.dot(rot) < 0:
                rot.negate()
            obj.rotation_quaternion = rot
        else:
            e = rot.to_euler(mode, obj.rotation_euler)
            obj.rotation_euler = _wrap_euler(e) if WRAP_ANGLES else e


def simulate_to(scene, frame, force_reset=False):
    st = get_state(scene)
    settings = scene.mech
    start = scene.frame_start
    sub = max(1, settings.substeps)
    frames = []
    if (force_reset or st.last_frame is None or frame < st.last_frame or frame <= start
            or frame - st.last_frame > settings.max_resim):
        st.reset()
        if start < frame and frame - start <= settings.max_resim:
            frames.append(float(start))
            first = start + 1
        else:
            frames.append(float(frame))
            first = None
    else:
        first = st.last_frame + 1
    if first is not None:
        for f in range(first, frame + 1):
            for s in range(1, sub + 1):
                frames.append(f - 1 + s / sub)
    fe = None
    for ff in frames:
        fe = solve_frame(scene, ff, st)
    st.last_frame = frame
    if fe is not None:
        _apply(fe)
    return fe


# ---------------------------------------------------------------- integração com o Blender

def invalidate(clear_meshes=True):
    if clear_meshes:
        _mesh_cache.clear()
    for st in _states.values():
        st.last_frame = None
    _schedule_refresh()


_refresh_pending = False


def _refresh():
    global _refresh_pending
    _refresh_pending = False
    try:
        scene = bpy.context.scene
    except Exception:
        return None
    if scene is not None and scene.mech.enabled:
        simulate_to(scene, scene.frame_current)
    return None


def _schedule_refresh():
    global _refresh_pending
    if _refresh_pending:
        return
    _refresh_pending = True
    try:
        bpy.app.timers.register(_refresh, first_interval=0.05)
    except Exception:
        _refresh_pending = False


def on_enable_toggle(scene):
    if scene.mech.enabled:
        for o in mech_objects(scene):
            if not o.mech.rest_valid:
                capture_rest(o)
        for l in scene.mech.links:
            if l.link_type == 'ATTACH' and not l.attach_valid:
                capture_attach(l)
        _mesh_cache.clear()
        simulate_to(scene, scene.frame_current, force_reset=True)


def restore_rest(scene):
    st = get_state(scene)
    for o in mech_objects(scene):
        if o.mech.rest_valid:
            o.matrix_basis = get_rest(o)
            st.written[o.name] = get_rest(o)
    # peças presas voltam junto com a peça onde estão presas
    attach = [l for l in scene.mech.links
              if l.link_type == 'ATTACH' and l.enabled and l.attach_valid and l.source and l.target]
    for _ in range(3):
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
        for l in attach:
            l.target.matrix_world = _carrier_real(l.source, l.attach_mode) @ attach_rel_matrix(l)
    for l in attach:
        st.written[l.target.name] = l.target.matrix_basis.copy()
    st.reset()
    st.drag_values.clear()


def require_sim_off(scene, report=None):
    """Ação que precisa da simulação desligada. No modo automático desliga e marca para religar
    no Play; no modo manual avisa e retorna False."""
    s = scene.mech
    if not s.enabled:
        return True
    if s.auto_pause:
        s.enabled = False
        s.auto_paused = True
        return True
    if report is not None:
        report({'WARNING'}, tr("Turn off the Live Simulation to do this (or enable 'Pause Automatically to Edit')"))
    return False


def _resume_if_paused(scene):
    s = scene.mech
    if s.auto_paused and not s.enabled and s.auto_pause:
        s.auto_paused = False
        s.enabled = True          # chama on_enable_toggle


@persistent
def _on_playback_start(scene, *args):
    try:
        _resume_if_paused(scene)
    except Exception as e:
        print("[Mechanics] on play:", e)


@persistent
def _on_frame_change(scene, *args):
    if scene.mech.auto_paused and not scene.mech.enabled and _busy_playing():
        _resume_if_paused(scene)
        return
    if scene.mech.enabled:
        try:
            simulate_to(scene, scene.frame_current)
        except Exception as e:  # nunca travar a reprodução
            print("[Mechanics] simulation error:", e)


_in_drag = False


def _close(a, b, tol=1e-4):
    return all(abs(a[i][j] - b[i][j]) <= tol * (1.0 + abs(b[i][j])) for i in range(4) for j in range(4))


def _has_transform_anim(obj):
    ad = obj.animation_data
    if not (ad and ad.action):
        return False
    return any(fc.data_path in TRANSFORM_PATHS for fc in ad.action.fcurves)


def _busy_playing():
    try:
        scr = bpy.context.screen
        if scr is not None and scr.is_animation_playing:
            return True
    except Exception:
        pass
    try:
        return bpy.app.is_job_running('RENDER')
    except Exception:
        return False


def rebase(scene, obj):
    """O usuário moveu/girou a peça: a nova posição vira o repouso, mantendo o movimento atual."""
    st = get_state(scene)
    m = obj.mech
    M = obj.matrix_basis.copy()
    if m.role != 'NONE' and m.rest_valid:
        kind = dof_kind(obj)
        q = st.values.get(obj.name, 0.0)
        ax = AXIS_VEC[m.axis]
        if kind == 'ROT':
            if m.axis_space == 'LOCAL':
                rest = M @ Matrix.Rotation(-q, 4, ax)
            else:
                d = axis_in_parent(obj)
                loc = M.translation
                rest = Matrix.Translation(loc) @ Matrix.Rotation(-q, 4, d) @ Matrix.Translation(-loc) @ M
        elif kind == 'LIN':
            if m.axis_space == 'LOCAL':
                d = (M.to_3x3().normalized() @ ax).normalized()
            else:
                d = axis_in_parent(obj)
            rest = Matrix.Translation(-d * q) @ M
        elif m.role == 'FIXED':
            rest = M
        else:
            rest = None
        if rest is not None:
            set_rest(obj, rest)
    for l in scene.mech.links:
        if l.link_type == 'ATTACH' and l.enabled and l.source and l.target is obj:
            capture_attach(l)
    st.written[obj.name] = M
    _mesh_cache.pop((obj.name, True), None)
    _mesh_cache.pop((obj.name, False), None)


@persistent
def _on_depsgraph(scene, depsgraph=None):
    """Reage ao que o usuário faz na Vista 3D:
    - peça em modo 'Arrastar': lê o movimento, prende ao eixo e leva o mecanismo junto;
    - qualquer outra peça movida/girada à mão: a nova posição vira o repouso dela
      (assim dá para montar e ajustar com a simulação ligada)."""
    global _in_drag
    if _in_drag or depsgraph is None:
        return
    try:
        updated = []
        for upd in depsgraph.updates:
            if upd.is_updated_transform and isinstance(upd.id, bpy.types.Object):
                o = scene.objects.get(upd.id.name)
                if o is not None:
                    updated.append(o)
    except ReferenceError:
        return
    if not updated or _busy_playing():
        return
    st = get_state(scene)
    live = scene.mech.enabled
    attach_targets = {l.target.name for l in scene.mech.links
                      if l.link_type == 'ATTACH' and l.enabled and l.source and l.target}
    dragged, edited = [], []
    for o in updated:
        m = o.mech
        piece = m.role != 'NONE' and m.rest_valid
        if not piece and o.name not in attach_targets:
            continue
        if m.role == 'ROD' or _has_transform_anim(o):
            continue
        w = st.written.get(o.name)
        if w is None:
            w = get_rest(o) if piece else None
        if w is not None and _close(o.matrix_basis, w):
            continue
        if live and piece and m.is_motor and m.motor_mode == 'DRAG' and dof_kind(o) is not None:
            dragged.append(o)
        elif w is not None:
            edited.append(o)
    if not dragged and not edited:
        return
    _in_drag = True
    try:
        for o in edited:
            rebase(scene, o)
        changed = bool(edited)
        for o in dragged:
            prev = st.drag_values.get(o.name, 0.0)
            q = clamp_limits(o, extract_q(o, o.matrix_basis, prev))
            st.drag_values[o.name] = q
            changed = True
        if live and changed:
            fe = solve_frame(scene, scene.frame_current, st)
            for o in dragged:
                fe.written.add(o.name)
            _apply(fe)
    except Exception as e:
        print("[Mechanics] error updating the part:", e)
    finally:
        _in_drag = False


@persistent
def _on_load(*args):
    _states.clear()
    _mesh_cache.clear()


def register():
    if hasattr(bpy.app.handlers, "animation_playback_pre"):
        bpy.app.handlers.animation_playback_pre.append(_on_playback_start)
    bpy.app.handlers.frame_change_pre.append(_on_frame_change)
    bpy.app.handlers.load_post.append(_on_load)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    if hasattr(bpy.app.handlers, "animation_playback_pre"):
        lst = bpy.app.handlers.animation_playback_pre
        while _on_playback_start in lst:
            lst.remove(_on_playback_start)
    for lst, fn in ((bpy.app.handlers.frame_change_pre, _on_frame_change),
                    (bpy.app.handlers.load_post, _on_load),
                    (bpy.app.handlers.depsgraph_update_post, _on_depsgraph)):
        while fn in lst:
            lst.remove(fn)
