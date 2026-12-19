"""Corrente e correia: percurso em volta das rodas (na ordem da lista), malha que anda junto
com as rodas e as conexões de relação entre as rodas (criadas e mantidas sozinhas).

O percurso fica no plano da primeira roda (normal = eixo dela). Cada roda tem um raio com
sinal: + = a corrente passa por fora (anti-horário em volta da normal), − = passa pelo outro
lado (esticador pelas costas). As retas são as tangentes comuns entre rodas seguidas.

O comprimento é medido numa 'métrica de passo': nas rodas dentadas um radiano vale N·p/2π,
assim os roletes caem exatamente nos dentes; a sobra para fechar um número inteiro de elos
fica distribuída nas retas."""
import math

import bpy
import numpy as np
from bpy.app.handlers import persistent
from mathutils import Vector

from . import gears, solver
from .i18n import tr

_cache = {}        # nome do laço -> dict(sig, topo, path)
_last_q = {}
_busy = False


def is_loop(obj):
    return obj is not None and obj.type == 'MESH' and obj.mech.loop_kind in {'CHAIN', 'BELT'}


def mark_dirty(obj):
    if is_loop(obj):
        update_loop(obj, rebuild=True)


# ------------------------------------------------------------------ rodas

def wheel_axis(o):
    m = o.mech
    a = solver.AXIS_VEC[m.axis if m.axis in solver.AXIS_VEC else 'Z']
    if m.axis_space == 'WORLD':
        return a.copy()
    return (o.matrix_world.to_3x3().normalized() @ a).normalized()


def wheel_params(loop, lw):
    """(raio do percurso, métrica por radiano, nota) para uma roda."""
    o, lm, m = lw.obj, loop.mech, lw.obj.mech
    note = ""
    sc = (o.matrix_world.to_scale())
    scale = (abs(sc.x) + abs(sc.y)) / 2.0
    if lm.loop_kind == 'CHAIN':
        p = lm.ch_pitch
        if m.gen_kind == 'SPROCKET':
            R = gears.sprocket_pitch_radius(m.teeth, p) * scale
            lam = m.teeth * p / (2 * math.pi) * scale
            if abs(m.spr_pitch - p) > 1e-6 * max(p, 1e-9):
                note = tr("%s: wheel pitch (%.4g) different from the chain pitch (%.4g)") % (o.name, m.spr_pitch, p)
        else:
            R = solver.pitch_radius(o) * scale
            lam = R
    else:
        off = lm.bt_thick / 2.0 if lm.bt_profile in {'FLAT', 'TIMING'} else 0.0
        if m.gen_kind == 'PULLEY':
            R = m.radius * scale + off
            if lm.bt_profile == 'TIMING' and m.pl_profile == 'TIMING':
                lam = m.teeth * lm.bt_pitch / (2 * math.pi) * scale
                if abs(m.pl_pitch - lm.bt_pitch) > 1e-6:
                    note = tr("%s: pulley pitch different from the belt pitch") % o.name
            else:
                lam = R
            if (lm.bt_profile == 'TIMING') != (m.pl_profile == 'TIMING') and m.pl_profile != 'FLAT':
                note = note or tr("%s: pulley profile does not match the belt") % o.name
        else:
            R = solver.pitch_radius(o) * scale + off
            lam = R
    if lw.radius > 0:
        R = lw.radius
        lam = lam if m.gen_kind in {'SPROCKET'} and lm.loop_kind == 'CHAIN' else R
    return max(R, 1e-6), max(lam, 1e-9), note


def pattern_pitch(loop):
    lm = loop.mech
    if lm.loop_kind == 'CHAIN':
        return lm.ch_pitch
    if lm.bt_profile == 'TIMING':
        return lm.bt_pitch
    return 0.0


# ------------------------------------------------------------------ percurso

class LoopError(Exception):
    pass


def compute_path(loop):
    lm = loop.mech
    wheels = [lw for lw in lm.loop_wheels if lw.obj is not None]
    if len(wheels) < 2:
        return _free_path(loop, wheels)
    w0 = wheels[0].obj
    n = wheel_axis(w0)
    C0 = w0.matrix_world.translation.copy()
    O = C0 + n * lm.loop_offset
    d = wheels[1].obj.matrix_world.translation - C0
    d = d - n * d.dot(n)
    if d.length < 1e-9:
        d = n.orthogonal()
    e1 = d.normalized()
    e2 = n.cross(e1).normalized()
    notes = []
    circles = []
    for lw in wheels:
        o = lw.obj
        R, lam, note = wheel_params(loop, lw)
        if note:
            notes.append(note)
        C = o.matrix_world.translation
        v = C - C0
        if abs(v.dot(n)) > max(0.05 * R, 1e-4):
            notes.append(tr("%s out of plane (%.3g)") % (o.name, v.dot(n)))
        if abs(wheel_axis(o).dot(n)) < 0.995:
            notes.append(tr("%s with non-parallel axis") % o.name)
        sgn = -1.0 if lw.inside else 1.0
        circles.append(dict(obj=o, c=(v.dot(e1), v.dot(e2)), r=sgn * R, lam=lam, sgn=sgn))
    return _path_from_circles(loop, circles, n, e1, e2, O, notes, wheels)


def _free_path(loop, wheels):
    """Corrente/correia solta (ainda sem rodas): forma oval no plano XY do próprio objeto."""
    lm = loop.mech
    W = loop.matrix_world
    R3 = W.to_3x3().normalized()
    n = (R3 @ Vector((0, 0, 1))).normalized()
    e1 = (R3 @ Vector((1, 0, 0))).normalized()
    e2 = n.cross(e1).normalized()
    O = W.translation.copy()
    R = lm.loop_free_r
    L = max(lm.loop_free_len, 1e-4)
    circles = [dict(obj=None, c=(-L / 2.0, 0.0), r=R, lam=R, sgn=1.0),
               dict(obj=None, c=(L / 2.0, 0.0), r=R, lam=R, sgn=1.0)]
    note = tr("loose: select the wheels and the chain/belt and click 'Link Selected Parts'")
    if wheels:
        note = tr("only 1 wheel (%s): link at least one more") % wheels[0].obj.name
    return _path_from_circles(loop, circles, n, e1, e2, O, [note], [], free=True)


def _path_from_circles(loop, circles, n, e1, e2, O, notes, wheels, free=False):
    lm = loop.mech
    k = len(circles)
    # tangentes
    tang = []
    for i in range(k):
        a, b = circles[i], circles[(i + 1) % k]
        dx, dy = b["c"][0] - a["c"][0], b["c"][1] - a["c"][1]
        L = math.hypot(dx, dy)
        if L < 1e-9:
            raise LoopError(tr("%s and %s are in the same place") % (a["obj"].name, b["obj"].name))
        ux, uy = dx / L, dy / L
        vx, vy = -uy, ux
        al = (a["r"] - b["r"]) / L
        if abs(al) >= 1.0:
            raise LoopError(tr("%s and %s overlap (no tangent)") % (a["obj"].name, b["obj"].name))
        be = -math.sqrt(1.0 - al * al)
        nx, ny = al * ux + be * vx, al * uy + be * vy
        p1 = (a["c"][0] + a["r"] * nx, a["c"][1] + a["r"] * ny)
        p2 = (b["c"][0] + b["r"] * nx, b["c"][1] + b["r"] * ny)
        tang.append((p1, p2))
    segs = []
    for i in range(k):
        c = circles[i]
        p_in = tang[i - 1][1]
        p_out = tang[i][0]
        f_in = math.atan2(p_in[1] - c["c"][1], p_in[0] - c["c"][0])
        f_out = math.atan2(p_out[1] - c["c"][1], p_out[0] - c["c"][0])
        if c["sgn"] > 0:
            sweep = (f_out - f_in) % (2 * math.pi)
        else:
            sweep = (f_in - f_out) % (2 * math.pi)
        segs.append(dict(t='ARC', i=i, c=c["c"], R=abs(c["r"]), sgn=c["sgn"], f0=f_in, sweep=sweep,
                         lam=c["lam"], true=sweep * abs(c["r"])))
        p1, p2 = tang[i]
        segs.append(dict(t='LINE', a=p1, b=p2, true=math.hypot(p2[0] - p1[0], p2[1] - p1[1])))
    # métrica
    P = pattern_pitch(loop)
    arcs_m = sum(s_["sweep"] * s_["lam"] for s_ in segs if s_["t"] == 'ARC')
    lines = sum(s_["true"] for s_ in segs if s_["t"] == 'LINE')
    total_raw = arcs_m + lines
    count = 0
    g = 1.0
    f = 1.0
    if P > 0:
        count = max(3, int(round(total_raw / P)))
        if lm.loop_kind == 'CHAIN' and lm.ch_even and count % 2:
            count += 1 if total_raw / P > count else -1
            count = max(count, 4)
        target = count * P
        if lines > 1e-9 and (target - arcs_m) > 0.3 * lines:
            f = (target - arcs_m) / lines
        else:
            g = target / max(total_raw, 1e-12)
            f = g
    pos = 0.0
    for s_ in segs:
        if s_["t"] == 'ARC':
            s_["lam_eff"] = s_["lam"] * g
            s_["mlen"] = s_["sweep"] * s_["lam_eff"]
        else:
            s_["mlen"] = s_["true"] * f
        s_["start"] = pos
        pos += s_["mlen"]
    return dict(segs=segs, total=pos, count=count, pitch=P, n=n, e1=e1, e2=e2, O=O, circles=circles,
                notes=notes, wheels=wheels, true_len=sum(s_["true"] for s_ in segs), free=free)


def sample(path, s):
    """Posições (N,3) e tangentes (N,3) no mundo para comprimentos s (métrica)."""
    s = np.mod(np.asarray(s, dtype=np.float64), path["total"])
    segs = path["segs"]
    starts = np.array([sg["start"] for sg in segs])
    idx = np.clip(np.searchsorted(starts, s, side='right') - 1, 0, len(segs) - 1)
    x = np.zeros_like(s)
    y = np.zeros_like(s)
    tx = np.zeros_like(s)
    ty = np.zeros_like(s)
    for i, sg in enumerate(segs):
        mk = idx == i
        if not mk.any():
            continue
        u = s[mk] - sg["start"]
        if sg["t"] == 'ARC':
            ang = sg["f0"] + sg["sgn"] * u / max(sg["lam_eff"], 1e-12)
            ca, sa = np.cos(ang), np.sin(ang)
            x[mk] = sg["c"][0] + sg["R"] * ca
            y[mk] = sg["c"][1] + sg["R"] * sa
            tx[mk] = -sa * sg["sgn"]
            ty[mk] = ca * sg["sgn"]
        else:
            fr = u / max(sg["mlen"], 1e-12)
            ax, ay = sg["a"]
            bx, by = sg["b"]
            x[mk] = ax + (bx - ax) * fr
            y[mk] = ay + (by - ay) * fr
            L = max(sg["true"], 1e-12)
            tx[mk] = (bx - ax) / L
            ty[mk] = (by - ay) / L
    O = np.array(path["O"])
    e1 = np.array(path["e1"])
    e2 = np.array(path["e2"])
    P = O[None, :] + x[:, None] * e1[None, :] + y[:, None] * e2[None, :]
    T = tx[:, None] * e1[None, :] + ty[:, None] * e2[None, :]
    return P, T


# ------------------------------------------------------------------ fase (quanto andou)

def _wheel_q(scene, o):
    if solver.dof_kind(o) != 'ROT':
        return 0.0
    if scene.mech.enabled:
        v = solver.get_value(scene, o)
        if v is not None:
            _last_q[o.name] = v
            return v
    if not o.mech.rest_valid:
        return 0.0
    q = solver.extract_q(o, o.matrix_basis, _last_q.get(o.name, 0.0))
    _last_q[o.name] = q
    return q


def phase(scene, path):
    """Comprimento (métrica) que a corrente/correia andou, pela rotação da primeira roda."""
    c0 = path["circles"][0]
    if c0["obj"] is None:                       # solta: anda pelo campo 'Avanço'
        return float(path.get("move", 0.0))
    arc0 = path["segs"][0]
    return _wheel_q(scene, c0["obj"]) * c0["sgn"] * arc0["lam_eff"]


# ------------------------------------------------------------------ malhas

def _solid_arrays(builder):
    import bmesh
    bm = bmesh.new()
    builder(bm)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    V = np.array([v.co[:] for v in bm.verts], dtype=np.float64)
    bm.verts.index_update()
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return V, F


def _plate_outline(p, h, waist=0.72):
    R = h / 2.0
    w = min(max(waist, 0.05), 0.999) * R
    b = math.asin(w / R)
    pts = []
    n = 10
    for i in range(n + 1):
        a = -(math.pi - b) + 2 * (math.pi - b) * i / n
        pts.append((p + R * math.cos(a), R * math.sin(a)))
    for i in range(n + 1):
        a = b + (2 * math.pi - 2 * b) * i / n
        pts.append((R * math.cos(a), R * math.sin(a)))
    return pts


def chain_dims_of(lm):
    """Medidas do elo a partir da corrente (os campos antigos continuam valendo do mesmo jeito)."""
    d = gears.chain_dims(lm.ch_pitch, lm.ch_roller, lm.ch_width, lm.ch_plate_h, lm.ch_plate_t)
    style = getattr(lm, "ch_style", 'ROLLER')
    if style == 'BUSH' and lm.ch_roller <= 0:
        d["d"] = d["pin"] * 1.45                      # bucha: pouco maior que o pino
    d["style"] = style
    d["waist"] = round(getattr(lm, "ch_waist", 0.72), 6)
    d["ho"] = lm.ch_outer_h if getattr(lm, "ch_outer_h", 0.0) > 0 else d["h"]
    d["ext"] = lm.ch_pin_ext if getattr(lm, "ch_pin_ext", 0.0) > 0 else 0.0
    return d


def chain_template(dims):
    """Um elo (rolete + pino no início, duas placas até o próximo rolete). Retorna
    (verts_par, verts_ímpar, faces): os dois têm a mesma topologia, só as placas mudam de lugar."""
    p, d, w, h, t, pin = dims["p"], dims["d"], dims["w"], dims["h"], dims["t"], dims["pin"]
    style = dims.get("style", 'ROLLER')
    waist = dims.get("waist", 0.72)
    ho = dims.get("ho", h)
    gap = 0.55 * t if style == 'ORING' else 0.0      # espaço do O-ring entre a placa interna e a externa
    ext = dims.get("ext", 0.0)
    pin_len = (w + 4.6 * t) if ext <= 0 and gap == 0 else (w + 4 * t + 2 * gap + 2 * (ext if ext > 0 else 0.3 * t))
    parts = []
    parts.append(_solid_arrays(lambda bm: gears._layered_solid(bm, gears._circle(d / 2, 16), None, w * 0.96)))
    parts.append(_solid_arrays(lambda bm: gears._layered_solid(bm, gears._circle(pin / 2, 10), None, pin_len)))
    if gap > 0:
        ring_r = min(h * 0.36, max(pin * 0.95, d * 0.5))
        for sgn in (1, -1):
            V, Fr = _solid_arrays(lambda bm: gears._layered_solid(bm, gears._circle(ring_r, 14),
                                                                  gears._circle(pin * 0.52, 14), gap * 0.95))
            V = V.copy()
            V[:, 2] += sgn * (w / 2 + t + gap / 2)
            parts.append((V, Fr))
    outline = _plate_outline(p, h, waist)
    plate = _solid_arrays(lambda bm: gears._layered_solid(bm, outline, None, t))
    V_e, V_o, F = [], [], []
    off = 0
    for V, Fp in parts:
        V_e.append(V)
        V_o.append(V)
        F += [[i + off for i in f] for f in Fp]
        off += len(V)
    sy = ho / h if h > 0 else 1.0
    for sgn in (1, -1):
        V, Fp = plate
        ve = V.copy()
        ve[:, 2] += sgn * (w / 2 + t / 2)
        vo = V.copy()
        vo[:, 1] *= sy
        vo[:, 2] += sgn * (w / 2 + 1.5 * t + gap)
        V_e.append(ve)
        V_o.append(vo)
        F += [[i + off for i in f] for f in Fp]
        off += len(V)
    return np.vstack(V_e), np.vstack(V_o), F


def chain_verts(scene, loop, path, tmpl):
    Ve, Vo, F = tmpl
    P = path["pitch"]
    n = path["count"]
    ph = phase(scene, path)
    s = ph + P * np.arange(n)
    A, _ = sample(path, s)
    B, _ = sample(path, s + P)
    X = B - A
    c = np.linalg.norm(X, axis=1)
    X = X / np.maximum(c, 1e-12)[:, None]
    Z = np.array(path["n"])
    Y = np.cross(Z[None, :], X)
    par = (np.arange(n) % 2 == 1)
    T = np.where(par[:, None, None], Vo[None], Ve[None])          # (n, m, 3)
    sx = (c / P)[:, None]
    V = (A[:, None, :] + (T[..., 0] * sx)[..., None] * X[:, None, :] + T[..., 1][..., None] * Y[:, None, :]
         + T[..., 2][..., None] * Z[None, None, :])
    m = len(Ve)
    faces = None
    return V.reshape(-1, 3), (n, m), F


def belt_section(lm, j, k):
    """Pontos (u para fora, v ao longo do eixo) da seção da correia no anel j."""
    t, w = lm.bt_thick, lm.bt_width
    pr = lm.bt_profile
    if pr == 'ROUND':
        return [((t / 2) * math.cos(2 * math.pi * i / 12), (t / 2) * math.sin(2 * math.pi * i / 12)) for i in range(12)]
    if pr == 'V':
        wi = max(w - 2 * t * math.tan(math.radians(20)), w * 0.2)
        return [(-t / 2, -wi / 2), (t / 2, -w / 2), (t / 2, w / 2), (-t / 2, wi / 2)]
    if pr == 'POLY_V':
        nr = max(2, lm.bt_ribs)
        rh = min(t * 0.6, w / nr * 0.9)
        base = -t / 2 + rh                             # costas da nervura
        pts = [(t / 2, -w / 2), (t / 2, w / 2)]
        inner_pts = []
        for i in range(nr, -1, -1):                    # de +w/2 para −w/2 pelo lado de dentro
            v = -w / 2 + w * i / nr
            inner_pts.append((base, v))
            if i > 0:
                inner_pts.append((-t / 2, v - w / nr / 2))
        return pts + inner_pts
    inner = -t / 2
    if pr == 'TIMING' and k > 0:
        f = (j % k) / k
        if 0.2 <= f <= 0.5:
            tooth = 1.0
        elif 0.1 < f < 0.2:
            tooth = (f - 0.1) / 0.1
        elif 0.5 < f < 0.6:
            tooth = (0.6 - f) / 0.1
        else:
            tooth = 0.0
        inner -= lm.bt_tooth_h * tooth
    return [(inner, -w / 2), (t / 2, -w / 2), (t / 2, w / 2), (inner, w / 2)]


def belt_verts(scene, loop, path):
    lm = loop.mech
    ph = phase(scene, path)
    if path["pitch"] > 0:
        k = 10
        J = path["count"] * k
        ds = path["pitch"] / k
    else:
        rmin = min(abs(c["r"]) for c in path["circles"])
        J = int(min(4000, max(64, math.ceil(path["total"] / max(rmin * 0.12, 1e-6)))))
        k = 0
        ds = path["total"] / J
    s = ph + ds * np.arange(J)
    Pp, T = sample(path, s)
    Z = np.array(path["n"])
    out = -np.cross(Z[None, :], T)
    secs = np.array([belt_section(lm, j, k) for j in range(J)], dtype=np.float64)   # (J, M, 2)
    V = Pp[:, None, :] + secs[..., 0][..., None] * out[:, None, :] + secs[..., 1][..., None] * Z[None, None, :]
    M = secs.shape[1]
    return V.reshape(-1, 3), (J, M)


def _belt_faces(J, M):
    j = np.arange(J)[:, None]
    m = np.arange(M)[None, :]
    jn = (j + 1) % J
    mn = (m + 1) % M
    quads = np.stack([j * M + m, j * M + mn, jn * M + mn, jn * M + m], axis=-1).reshape(-1)
    return quads.astype(np.int64), np.full(J * M, 4, dtype=np.int64)


def _to_local(loop, V):
    Mi = np.array(loop.matrix_world.inverted())
    return V @ Mi[:3, :3].T + Mi[:3, 3][None, :]


def _faces_np(face_lists):
    sizes = np.array([len(f) for f in face_lists], dtype=np.int64)
    flat = np.array([i for f in face_lists for i in f], dtype=np.int64)
    return flat, sizes


def _write(loop, V, faces, topo, full, recalc=False):
    """faces: (índices em sequência, tamanhos) em numpy."""
    me = loop.data
    V = _to_local(loop, V)
    if full or len(me.vertices) != len(V):
        flat, sizes = faces
        me.clear_geometry()
        me.vertices.add(len(V))
        me.vertices.foreach_set("co", V.astype(np.float32).ravel())
        me.loops.add(len(flat))
        me.loops.foreach_set("vertex_index", flat.astype(np.int32))
        me.polygons.add(len(sizes))
        starts = np.zeros(len(sizes), dtype=np.int32)
        if len(sizes) > 1:
            starts[1:] = np.cumsum(sizes[:-1])
        me.polygons.foreach_set("loop_start", starts)
        try:
            me.polygons.foreach_set("loop_total", sizes.astype(np.int32))
        except (AttributeError, TypeError, RuntimeError):
            pass
        me.update(calc_edges=True)
        if recalc:
            import bmesh
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
            bm.to_mesh(me)
            bm.free()
        gears.smooth_by_angle(me, 40.0)
        me[GEN_FLAG] = True
    else:
        me.vertices.foreach_set("co", V.astype(np.float32).ravel())
    me.update()


GEN_FLAG = "mech_generated"


# ------------------------------------------------------------------ conexões e dentes

def _drop_links(scene, loop):
    """Corrente solta: tira as conexões automáticas que ela tinha."""
    links = scene.mech.links
    gone = False
    for idx in range(len(links) - 1, -1, -1):
        l = links[idx]
        if l.loop_managed and l.loop_owner == loop:
            links.remove(idx)
            gone = True
    if gone:
        solver.invalidate()


def _sync_links(scene, loop, path):
    from .operators import new_link
    circles = path["circles"]
    ref = circles[0]["obj"]
    n = path["n"]
    lam0 = path["segs"][0]["lam_eff"]
    sg0 = circles[0]["sgn"]
    want = {}
    notes = []
    if solver.dof_kind(ref) != 'ROT':
        notes.append(tr("%s does not rotate (part type): no connections") % ref.name)
    else:
        for i, c in enumerate(circles[1:], 1):
            o = c["obj"]
            if o is ref or o.name in want:
                continue
            if solver.dof_kind(o) != 'ROT':
                notes.append(tr("%s does not rotate: it receives no motion") % o.name)
                continue
            lam = path["segs"][2 * i]["lam_eff"]
            ratio = wheel_axis(o).dot(n) * c["sgn"] * sg0 * lam0 / lam
            want[o.name] = (o, ratio)
    links = scene.mech.links
    changed = False
    have = {}
    for idx in range(len(links) - 1, -1, -1):
        l = links[idx]
        if not l.loop_managed:
            continue
        if l.loop_owner is None or not is_loop(l.loop_owner) or l.loop_owner.name not in scene.objects:
            links.remove(idx)
            changed = True
            continue
        if l.loop_owner != loop:
            continue
        key = l.target.name if l.target else None
        if key not in want or l.source != ref or key in have:
            links.remove(idx)
            changed = True
            continue
        have[key] = l
    for name, (o, ratio) in want.items():
        l = have.get(name)
        if l is None:
            l = new_link(scene, 'RATIO', ref, o)
            l.loop_owner = loop
            l.loop_managed = True
            l.name = "%s: %s → %s" % (loop.name, ref.name, o.name)
            changed = True
        if abs(l.ratio - ratio) > 1e-9 or l.offset != 0.0 or l.link_type != 'RATIO':
            l.link_type = 'RATIO'
            l.ratio = ratio
            l.offset = 0.0
            changed = True
    if changed:
        solver.invalidate()
    return notes


def _align_teeth(scene, loop, path):
    """Gira os dentes das rodas dentadas / polias dentadas para encaixarem nos roletes/dentes."""
    P = path["pitch"]
    if P <= 0:
        return
    lm = loop.mech
    ph = 0.0                    # tudo na posição de repouso (onde a simulação começa)
    center = 0.0 if lm.loop_kind == 'CHAIN' else 0.35
    for i, c in enumerate(path["circles"]):
        o = c["obj"]
        m = o.mech
        ok = (lm.loop_kind == 'CHAIN' and m.gen_kind == 'SPROCKET') or \
             (lm.loop_kind == 'BELT' and m.gen_kind == 'PULLEY' and m.pl_profile == 'TIMING')
        if not ok or m.axis != 'Z' or m.teeth < 3:
            continue
        arc = path["segs"][2 * i]
        if arc["mlen"] < 1e-9:
            continue
        first = ph + (math.ceil((arc["start"] - ph) / P - center) + center) * P
        if first > arc["start"] + arc["mlen"]:
            continue
        Pw, _ = sample(path, [first])
        W = o.matrix_world
        if m.rest_valid and solver.dof_kind(o) is not None:
            W = W @ o.matrix_basis.inverted_safe() @ solver.get_rest(o)
        local = W.inverted_safe() @ Vector(Pw[0])
        ang = math.atan2(local.y, local.x)
        step = 2 * math.pi / m.teeth
        new = ang % step
        if abs(((new - m.spr_phase) + step / 2) % step - step / 2) > 1e-5:
            m.spr_phase = new


# ------------------------------------------------------------------ atualização

def _signature(loop, path):
    lm = loop.mech
    sig = [lm.loop_kind, lm.ch_pitch, lm.ch_roller, lm.ch_width, lm.ch_plate_h, lm.ch_plate_t, lm.ch_even,
           lm.bt_profile, lm.bt_width, lm.bt_thick, lm.bt_pitch, lm.bt_tooth_h, path["count"],
           float(path["total"])]
    sig += [lm.ch_style, lm.ch_waist, lm.ch_outer_h, lm.ch_pin_ext, lm.bt_ribs, bool(path.get("free"))]
    for c in path["circles"]:
        sig += [c["obj"].name if c["obj"] is not None else "", float(c["c"][0]), float(c["c"][1]),
                float(c["r"]), float(c["lam"])]
    return tuple(sig)


def _same_sig(a, b):
    if a is None or len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if isinstance(x, float) and isinstance(y, float):
            if abs(x - y) > 1e-5 * (1.0 + abs(x)):
                return False
        elif x != y:
            return False
    return True


def update_loop(loop, rebuild=False, scene=None):
    """Recalcula o percurso e move a malha (refaz a topologia quando muda o número de elos)."""
    global _busy
    if _busy or not is_loop(loop) or loop.data is None:
        return
    scene = scene or bpy.context.scene
    _busy = True
    try:
        lm = loop.mech
        try:
            path = compute_path(loop)
            path["move"] = lm.loop_free_move
        except LoopError as e:
            if lm.loop_status != str(e):
                lm.loop_status = str(e)
            return
        cache = _cache.setdefault(loop.name, {})
        sig = _signature(loop, path)
        changed = rebuild or not _same_sig(cache.get("sig"), sig)
        topo_force = rebuild
        if lm.loop_kind == 'CHAIN':
            dims = chain_dims_of(lm)
            tk = tuple(sorted(dims.items()))
            if cache.get("tkey") != tk or "tmpl" not in cache:
                cache["tmpl"] = chain_template(dims)
                cache["tkey"] = tk
                changed = topo_force = True
            V, topo, F0 = chain_verts(scene, loop, path, cache["tmpl"])
            full = topo_force or cache.get("topo") != topo or len(loop.data.vertices) != len(V) \
                or len(loop.data.polygons) == 0
            faces = None
            if full:
                n, m = topo
                if "tflat" not in cache or cache.get("tflat_key") != tk:
                    cache["tflat"] = _faces_np(cache["tmpl"][2])
                    cache["tflat_key"] = tk
                fl, sz = cache["tflat"]
                faces = ((fl[None, :] + m * np.arange(n)[:, None]).ravel(), np.tile(sz, n))
        else:
            V, topo = belt_verts(scene, loop, path)
            full = topo_force or cache.get("topo") != topo or len(loop.data.vertices) != len(V) \
                or len(loop.data.polygons) == 0
            faces = _belt_faces(*topo) if full else None
        _write(loop, V, faces, topo, full, recalc=lm.loop_kind == 'BELT')
        cache["topo"] = topo
        if changed:
            notes = list(path["notes"])
            _busy = False
            if not path.get("free"):
                notes += _sync_links(scene, loop, path)
                _align_teeth(scene, loop, path)
            else:
                _drop_links(scene, loop)
            _busy = True
            status = (tr("%d links") % path["count"]) if lm.loop_kind == 'CHAIN' else \
                (tr("%d teeth") % path["count"] if path["count"] else tr("belt"))
            status += tr("  ·  length %.4g") % path["true_len"]
            if notes:
                status += "  ·  " + "; ".join(notes)
            if lm.loop_status != status:
                lm.loop_status = status
            cache["sig"] = sig
    except Exception as e:
        print("[Mechanics] error updating %s: %s" % (loop.name, e))
        import traceback
        traceback.print_exc()
    finally:
        _busy = False


def loops_in(scene):
    return [o for o in scene.objects if is_loop(o)]


def cleanup_links(scene):
    """Remove as conexões automáticas de correntes/correias que não existem mais."""
    links = scene.mech.links
    removed = False
    for idx in range(len(links) - 1, -1, -1):
        l = links[idx]
        if l.loop_managed and (l.loop_owner is None or not is_loop(l.loop_owner)
                               or l.loop_owner.name not in scene.objects):
            links.remove(idx)
            removed = True
    if removed:
        solver.invalidate()


# ------------------------------------------------------------------ handlers

@persistent
def _on_frame(scene, *args):
    for o in loops_in(scene):
        update_loop(o, scene=scene)


@persistent
def _on_depsgraph(scene, depsgraph=None):
    if _busy or depsgraph is None:
        return
    try:
        moved = {u.id.name for u in depsgraph.updates
                 if isinstance(u.id, bpy.types.Object) and u.is_updated_transform}
    except ReferenceError:
        return
    if any(l.loop_managed for l in scene.mech.links):
        cleanup_links(scene)
    if not moved or solver._busy_playing():
        return
    for o in loops_in(scene):
        if o.name in moved or any(lw.obj is not None and lw.obj.name in moved for lw in o.mech.loop_wheels):
            update_loop(o, scene=scene)


@persistent
def _on_load(*args):
    _cache.clear()
    try:
        for sc in bpy.data.scenes:
            cleanup_links(sc)
    except Exception:
        pass
    _last_q.clear()


def register():
    bpy.app.handlers.frame_change_post.append(_on_frame)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    bpy.app.handlers.load_post.append(_on_load)


def unregister():
    for lst, fn in ((bpy.app.handlers.frame_change_post, _on_frame),
                    (bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                    (bpy.app.handlers.load_post, _on_load)):
        if fn in lst:
            lst.remove(fn)
