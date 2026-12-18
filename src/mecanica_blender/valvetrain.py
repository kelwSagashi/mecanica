"""Comando de válvulas: eixos de comando com ressaltos, válvulas e a conexão came → válvula.

Convenções
- Eixo de comando: gira em torno do Z local. Cada ressalto tem o 'nariz' no ângulo `angle`
  (plano XY local, a partir de +X) com o eixo em repouso.
- Válvula: desliza ao longo do Z local; +Z vai da cabeça para a ponta da haste (para o comando).
  Abrir = andar para −Z (para dentro do cilindro).
- Levantamento: cos² dentro da duração (em graus do comando), igual ao raio do ressalto desenhado.
"""
import math

import bpy
from mathutils import Matrix, Vector

from . import solver


# ------------------------------------------------------------------ perfil

def bump(phi, duration):
    """0..1: forma do ressalto em função do ângulo phi (rad) a partir do nariz."""
    half = max(duration, 1e-3) / 2.0
    phi = (phi + math.pi) % (2 * math.pi) - math.pi
    if abs(phi) >= half:
        return 0.0
    c = math.cos(math.pi * phi / (2 * half))
    return c * c


def lobe_outline(base_r, lift, duration, angle, samples=96):
    pts = []
    for k in range(samples):
        a = 2 * math.pi * k / samples
        r = base_r + lift * bump(a - angle, duration)
        pts.append((r * math.cos(a), r * math.sin(a)))
    return pts


# ------------------------------------------------------------------ geometria

def cam_dims(m):
    """Medidas automáticas das pontas do comando."""
    base = max((lb.base_r for lb in m.cam_lobes), default=m.cam_r * 1.6)
    brg_r = m.cam_brg_r if m.cam_brg_r > 0 else max(base * 1.3, m.cam_r * 2.6)
    brg_w = m.cam_brg_w if m.cam_brg_w > 0 else brg_r * 0.42
    fl_r = m.cam_fl_r if m.cam_fl_r > 0 else max(base * 1.15, m.cam_r * 2.2)
    fl_t = m.cam_fl_t if m.cam_fl_t > 0 else max(m.cam_r * 0.6, 0.002)
    nose_r = m.cam_nose_r if m.cam_nose_r > 0 else m.cam_r * 0.8
    nose_len = m.cam_nose_len if m.cam_nose_len > 0 else m.cam_r * 2.5
    return dict(base=base, brg_r=brg_r, brg_w=brg_w, fl_r=fl_r, fl_t=fl_t, nose_r=nose_r, nose_len=nose_len)


def _bearing(bm, z, r_in, r_out, w, sign):
    """Rolamento de esferas (anel interno, externo e esferas) centrado em z."""
    import bmesh
    from . import gears
    ring = (r_out - r_in)
    rb = ring * 0.22
    rm = (r_in + r_out) / 2.0
    gears._layered_solid(bm, gears._circle(rm - rb * 0.55, 48), gears._circle(r_in, 48), w, z_center=z)
    gears._layered_solid(bm, gears._circle(r_out, 64), gears._circle(rm + rb * 0.55, 64), w, z_center=z)
    nb = max(6, int(2 * math.pi * rm / (rb * 2.6)))
    for k in range(nb):
        a = 2 * math.pi * k / nb
        res = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=rb)
        bmesh.ops.translate(bm, verts=res["verts"], vec=Vector((rm * math.cos(a), rm * math.sin(a), z)))


def _cam_end(bm, m, kind, z_end, sign, d):
    """Ponta do comando. z_end = face da ponta; sign = −1 (frente) ou +1 (trás): o lado de fora."""
    from . import gears, parts
    r = m.cam_r
    if kind == 'PLAIN':
        return
    if kind in {'BEARING', 'FLANGE_BEARING'}:
        w = d['brg_w']
        zc = z_end - sign * w / 2.0
        if kind == 'FLANGE_BEARING':
            zc -= sign * (d['fl_t'] + w * 0.15)
        _bearing(bm, zc, r * 0.98, d['brg_r'], w, sign)
    if kind == 'JOURNAL':
        parts._cyl(bm, max(m.cam_journal_r, r), m.cam_journal_w, Vector((0, 0, z_end - sign * m.cam_journal_w / 2)),
                   'Z', 40)
    if kind in {'FLANGE', 'FLANGE_BEARING'}:
        t = d['fl_t']
        R = d['fl_r']
        holes = []
        if m.cam_fl_holes:
            hr = max(R * 0.09, 0.0008)
            holes += [[(R * 0.62 * math.cos(a0) + hr * math.cos(2 * math.pi * j / 16),
                        R * 0.62 * math.sin(a0) + hr * math.sin(2 * math.pi * j / 16)) for j in range(16)]
                      for a0 in [2 * math.pi * k / m.cam_fl_holes for k in range(m.cam_fl_holes)]]
        inner = gears._circle(m.cam_bore, 24) if m.cam_bore > 0 else None
        gears._layered_solid(bm, gears._circle(R, 64), inner, t, holes=holes, z_center=z_end - sign * t / 2.0)
        n = m.cam_fl_pins
        for k in range(n):
            a = 2 * math.pi * (k + 0.5) / max(n, 1) + (math.pi / max(m.cam_fl_holes, 1) if m.cam_fl_holes else 0)
            pr = max(R * 0.07, 0.0007)
            parts._cyl(bm, pr, t * 1.4, Vector((R * 0.62 * math.cos(a), R * 0.62 * math.sin(a), z_end + sign * t * 0.5)),
                       'Z', 16)
    if kind == 'KEYWAY':
        nr, nl = d['nose_r'], d['nose_len']
        kw = nr * 0.45
        pts = []
        n = 48
        a_k = math.asin(min(kw / 2.0 / nr, 0.99))
        for i in range(n + 1):
            a = a_k + (2 * math.pi - 2 * a_k) * i / n
            pts.append((nr * math.cos(a), nr * math.sin(a)))
        kd = nr * 0.35
        pts += [(nr - kd, -kw / 2.0), (nr - kd, kw / 2.0)]
        pts = [pts[-1]] + pts[:-1]
        hole = gears._circle(m.cam_bore, 24) if m.cam_bore > 0 else None
        gears._layered_solid(bm, pts, hole, nl, z_center=z_end + sign * nl / 2.0)


def build_camshaft(mesh, m):
    import bmesh
    from . import parts, gears
    bm = bmesh.new()
    L = max(m.cam_length, 1e-3)
    ext = max(m.cam_front_ext, 0.0)
    z0, z1 = -L / 2 - ext, L / 2 + max(getattr(m, "cam_back_ext", 0.0), 0.0)
    parts._cyl(bm, max(m.cam_r, 1e-4), z1 - z0, Vector((0, 0, (z0 + z1) / 2)), 'Z', 32)
    nj = max(0, m.cam_journals)
    if nj:
        for k in range(nj):
            z = -L / 2 + m.cam_journal_w / 2 + (L - m.cam_journal_w) * (k / (nj - 1) if nj > 1 else 0.5)
            parts._cyl(bm, max(m.cam_journal_r, m.cam_r), m.cam_journal_w, Vector((0, 0, z)), 'Z', 40)
    for lb in m.cam_lobes:
        ol = lobe_outline(lb.base_r, lb.lift, lb.duration, lb.angle)
        gears._layered_solid(bm, ol, None, max(lb.width, 1e-4), z_center=lb.z)
    d = cam_dims(m)
    _cam_end(bm, m, m.cam_end_front, z0, -1.0, d)
    _cam_end(bm, m, m.cam_end_back, z1, 1.0, d)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-8)
    parts._finish(bm, mesh, 30.0)


def bucket_dims(m):
    br = m.vl_bucket_r if m.vl_bucket_r > 0 else max(m.vl_head_r * 0.78, m.vl_stem_r * 4.0)
    bh = br * 0.9
    top = m.vl_stem_len + bh * 0.12
    return br, bh, top


def valve_tip_z(m):
    """Altura (Z local) onde o comando/balancim encosta."""
    return bucket_dims(m)[2] if m.vl_bucket else m.vl_stem_len


def retainer_z(m):
    rs = max(m.vl_stem_r, 1e-5)
    return m.vl_stem_len - rs * 2.2 - rs * 0.7      # face de baixo do prato (onde a mola encosta)


def build_valve(mesh, m):
    """Válvula com a cabeça em z = 0 (face de baixo em −t/2) e a haste para +Z; prato, mola e tucho opcionais."""
    import bmesh
    from . import parts
    bm = bmesh.new()
    rh, t = max(m.vl_head_r, 1e-4), max(m.vl_head_t, 1e-5)
    rs, ls = max(m.vl_stem_r, 1e-5), max(m.vl_stem_len, 1e-3)
    prof = [(0.0, -t / 2), (rh, -t / 2), (rh, -t / 2 + t * 0.35), (rh - t * 0.65, t / 2),
            (rs * 1.6, t / 2 + rh * 0.35), (rs, t / 2 + rh * 0.7), (rs, ls), (0.0, ls)]
    _lathe(bm, prof, 40)
    if m.vl_retainer:
        rr = rs * 3.2
        parts._cyl(bm, rr, rs * 1.4, Vector((0, 0, ls - rs * 2.2)), 'Z', 32)
    if m.vl_spring:
        from .shift import _tube_along
        rr = rs * 2.8
        wr = max(rs * 0.55, 1e-4)
        z0, z1 = ls * 0.35, ls - rs * 2.9
        turns = max(m.vl_spring_turns, 1.0)
        N = int(turns * 20)
        pts = [Vector((rr * math.cos(2 * math.pi * turns * k / N), rr * math.sin(2 * math.pi * turns * k / N),
                       z0 + (z1 - z0) * k / N)) for k in range(N + 1)]
        _tube_along(bm, pts, wr / 2.0)
    if m.vl_bucket:
        br, bh, top = bucket_dims(m)
        prof = [(0.0, top), (br, top), (br, top - bh), (br * 0.88, top - bh), (br * 0.88, top - bh * 0.18),
                (0.0, top - bh * 0.18)]
        _lathe(bm, list(reversed(prof)), 40)
    parts._finish(bm, mesh, 35.0)


def build_rocker(mesh, m):
    """Balancim: cubo no eixo (Z local), braço A (comando/vareta) com sapata e braço B (válvula) com regulador."""
    import bmesh
    from . import parts
    bm = bmesh.new()
    w = max(m.rk_w, 1e-4)
    t = max(m.rk_t, 1e-4)
    hub = max(m.rk_shaft_r * 1.8, t * 0.7)
    for L, a, pad, hk in ((m.rk_arm_a, m.rk_angle_a, True, 1.0), (m.rk_arm_b, m.rk_angle_b, False, 0.985)):
        ex, ey = L * math.cos(a), L * math.sin(a)
        pts = []
        for k in range(20):
            q = 2 * math.pi * (k + 0.25 * (hk < 1)) / 20
            pts.append((hub * hk * math.cos(q), hub * hk * math.sin(q)))
            pts.append((ex + t * 0.5 * math.cos(q), ey + t * 0.5 * math.sin(q)))
        _prism_convex(bm, parts._hull(pts), -w / 2, w / 2)
        if pad:
            parts._cyl(bm, t * 0.62, w * 1.05, Vector((ex, ey, 0)), 'Z', 20)
    parts._cyl(bm, m.rk_shaft_r, w * 1.6, Vector((0, 0, 0)), 'Z', 24)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-8)
    parts._finish(bm, mesh, 35.0)


def _prism_convex(bm, outline, z0, z1):
    """Prisma de um contorno convexo (anti-horário): tampas com uma face só."""
    a = [bm.verts.new((x, y, z0)) for x, y in outline]
    b = [bm.verts.new((x, y, z1)) for x, y in outline]
    bm.faces.new(list(reversed(a)))
    bm.faces.new(b)
    n = len(outline)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((a[i], a[j], b[j], b[i]))


def build_pushrod(mesh, m):
    """Vareta ao longo de Z local (z = 0 embaixo, no tucho): tucho cilíndrico, haste e ponta esférica."""
    import bmesh
    from . import parts
    bm = bmesh.new()
    r = max(m.pr_r, 1e-4)
    L = max(m.pr_len, 1e-3)
    parts._cyl(bm, r, L, Vector((0, 0, L / 2)), 'Z', 16)
    parts._cyl(bm, r * 2.6, r * 7, Vector((0, 0, r * 3.5)), 'Z', 24)      # tucho
    res = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=r * 1.5)
    bmesh.ops.translate(bm, verts=res["verts"], vec=Vector((0, 0, L)))
    parts._finish(bm, mesh, 40.0)


def _lathe(bm, prof, segs):
    """Sólido de revolução de um perfil aberto (r, z) que começa e termina no eixo."""
    rings = []
    for r, z in prof:
        if r <= 1e-12:
            rings.append([bm.verts.new((0.0, 0.0, z))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / segs), r * math.sin(2 * math.pi * i / segs), z))
                          for i in range(segs)])
    for a in range(len(rings) - 1):
        ra, rb = rings[a], rings[a + 1]
        if len(ra) == 1 and len(rb) == 1:
            continue
        for i in range(segs):
            j = (i + 1) % segs
            if len(ra) == 1:
                bm.faces.new((ra[0], rb[j], rb[i]))
            elif len(rb) == 1:
                bm.faces.new((ra[i], ra[j], rb[0]))
            else:
                bm.faces.new((ra[i], ra[j], rb[j], rb[i]))


# ------------------------------------------------------------------ simulação

def follower_angle(cam_world, point):
    """Ângulo (no plano XY local do eixo de comando) da direção do eixo até o ponto."""
    p = cam_world.inverted() @ point
    return math.atan2(p.y, p.x)


def do_rocker_link(fe, l):
    """Balancim gira conforme a válvula: ângulo = deslocamento da válvula × k (k vem da montagem)."""
    s, t = l.source, l.target
    if solver.dof_kind(s) != 'LIN' or solver.dof_kind(t) != 'ROT':
        solver._status(fe, l, "Origem = válvula (desliza), alvo = balancim (gira)")
        return
    k = l.get("rk_k")
    if k is None:
        k = 1.0 / max(t.mech.rk_arm_b, 1e-4)
    a = -fe.q.get(s.name, 0.0) * k * l.ratio
    fe.set_q(t, a)
    solver._status(fe, l, "Balancim %.1f°" % math.degrees(a))


def do_cam_link(fe, l):
    s, t = l.source, l.target
    m = s.mech
    if m.gen_kind != 'CAMSHAFT' or not len(m.cam_lobes):
        solver._status(fe, l, "A origem precisa ser um eixo de comando com ressaltos")
        return
    if solver.dof_kind(t) != 'LIN':
        solver._status(fe, l, "O alvo precisa ser uma peça deslizante (válvula)")
        return
    k = min(max(l.drum_track, 0), len(m.cam_lobes) - 1)
    lb = m.cam_lobes[k]
    psi = l.get("cam_psi")
    if psi is None:
        try:
            rest = solver.parent_matrix(s, fe) @ solver.get_rest(s)
            psi = follower_angle(rest, fe.world(t).translation)
        except Exception:
            psi = 0.0
    q = fe.q.get(s.name, 0.0)
    lift = lb.lift * bump(lb.angle + q - psi, lb.duration) * l.ratio
    sgn = l.get("cam_sign")
    if sgn is None:
        av = solver.world_axis(fe, t)
        to_cam = fe.world(s).translation - fe.world(t).translation
        sgn = 1.0 if av.dot(to_cam) >= 0 else -1.0
    sc_t = solver._mean_scale(solver.parent_matrix(t, fe)) or 1.0
    fe.set_q(t, -sgn * lift / sc_t)
    solver._status(fe, l, "Ressalto %d: %.2f mm" % (k + 1, lift * 1000))


# ------------------------------------------------------------------ montagem no motor

def _valve_split(n):
    """(admissão, escape) por cilindro."""
    return {2: (1, 1), 3: (2, 1), 4: (2, 2), 5: (3, 2)}.get(n, (1, 1))


def _cycle_offsets(g):
    """Ângulo do virabrequim (0..4π) do PMS de admissão de cada cilindro, distribuídos no ciclo de 720°."""
    throws, cyls = g['throws'], g['cyls']
    q0 = []
    for j, (x, beta, ti) in enumerate(cyls):
        th = throws[ti][1]
        q0.append(((beta - th) % (2 * math.pi), j))
    q0.sort()
    out = {}
    for k, (q, j) in enumerate(q0):
        out[j] = q + 2 * math.pi * (k % 2)
    return out


def valvetrain_dims(p, g):
    """Todas as medidas do comando (automáticas ou do painel)."""
    from .operators_engine import piston_options
    b = p.bore
    n_in, n_ex = _valve_split(p.vt_valves)
    head_in = p.vt_head_r if p.vt_head_r > 0 else b * {1: 0.19, 2: 0.145, 3: 0.105}[n_in]
    head_ex = head_in * 0.85 if n_ex == n_in else head_in * {1: 1.0, 2: 1.15}.get(n_ex, 1.0) * 0.85
    stem_r = p.vt_stem_r if p.vt_stem_r > 0 else max(b * 0.032, 0.002)
    stem_len = p.vt_stem_len if p.vt_stem_len > 0 else b * 1.05
    lift = p.vt_lift if p.vt_lift > 0 else b * 0.10
    base = p.vt_cam_base if p.vt_cam_base > 0 else b * 0.16
    va = p.vt_angle if p.vt_type != 'OHV' else 0.0
    po = piston_options(p)
    top = po['top'] + (po['crown_h'] if po['crown'] == 'DOME' else 0.0)
    head_max = max(head_in, head_ex)
    spread = p.vt_spread if p.vt_spread > 0 else head_max * 1.1
    spread = min(spread, b * 0.48 - head_max * math.cos(va))
    if n_in > 1 or n_ex > 1:
        spread = max(spread, head_max * 0.9)
    dur = p.vt_duration / 2.0
    r, L = g['r'], p.rod_length
    # cabeçote: a válvula aberta nunca encosta no pistão (ciclo inteiro)
    need = 0.0
    for kind, hr in (('IN', head_in), ('EX', head_ex)):
        t = hr * 0.16
        low = t * math.cos(va) + hr * math.sin(va)
        peak = p.vt_lsa if kind == 'IN' else -p.vt_lsa
        for i in range(0, 721):
            q = math.radians(i - 360)
            s_ = r * math.cos(q) + math.sqrt(max(L * L - (r * math.sin(q)) ** 2, 0.0))
            lf = lift * bump((q - peak) / 2.0, dur)
            need = max(need, s_ + top + lf * math.cos(va) + low)
    deck = need + p.vt_clear
    return dict(n_in=n_in, n_ex=n_ex, head_in=head_in, head_ex=head_ex, stem_r=stem_r, stem_len=stem_len,
                lift=lift, base=base, va=va, spread=spread, deck=deck, dur=dur, lw=b * 0.14)


def build_engine_valvetrain(context, root, p, g, new, place, crank):
    """Cria eixos de comando, válvulas, molas, balancins/varetas, as conexões e o acionamento 2:1."""
    from . import generate, parts
    from .operators import new_link
    scene = context.scene
    D = valvetrain_dims(p, g)
    bore = p.bore
    stem_len, stem_r, va = D['stem_len'], D['stem_r'], D['va']
    lift, base, lw = D['lift'], D['base'], D['lw']
    cyc = _cycle_offsets(g)
    X = Vector((1, 0, 0))
    T = root.matrix_world
    rockers = p.vt_type in {'SOHC', 'OHV'} and p.vt_rockers
    banks = {}
    for j, (x, beta, ti) in enumerate(g['cyls']):
        banks.setdefault(round(beta, 4), []).append(j)

    def part(kind, name, key, values, local, role):
        me = bpy.data.meshes.new(name)
        me[generate.GEN_FLAG] = True
        o = new(name, me, key)
        m = o.mech
        generate._busy.add(o.name)
        try:
            m.gen_kind = kind
            m.axis = 'Z'
            for k, v in values.items():
                if isinstance(v, (list, tuple)):
                    continue
                setattr(m, k, v)
            m.role = role
        finally:
            generate._busy.discard(o.name)
        o["mech_auto"] = {k: v for k, v in values.items() if isinstance(v, (int, float, bool, str))}
        generate.regenerate(o, force=True)
        place(o, local)
        return o

    def frame_z(z_axis):
        """Matriz (só rotação) com Z local = z_axis e Y local = X do motor."""
        z = z_axis.normalized()
        y = X - z * X.dot(z)
        y = y.normalized() if y.length > 1e-6 else Vector((0, 1, 0))
        x = y.cross(z)
        return Matrix((x, y, z)).transposed().to_4x4()

    valves, cams_made, extra_links = [], {}, []
    for bk, js in banks.items():
        beta = g['cyls'][js[0]][1]
        d = parts.dir_yz(beta)
        e = parts.dir_yz(beta + math.pi / 2)
        xs = [g['cyls'][j][0] for j in js]
        span = (max(xs) - min(xs)) + bore * 1.1
        xc = (min(xs) + max(xs)) / 2.0
        bank_id = "%d" % len(cams_made)
        for kind, sg in (('IN', 1.0), ('EX', -1.0)):
            a_v = (d * math.cos(va) + e * sg * math.sin(va)).normalized()
            nv = D['n_in'] if kind == 'IN' else D['n_ex']
            hr = D['head_in'] if kind == 'IN' else D['head_ex']
            sp = hr * 2.2
            for j in js:
                xj = g['cyls'][j][0]
                for k in range(nv):
                    vx = xj + (k - (nv - 1) / 2.0) * sp
                    P = X * vx + d * D['deck'] + e * sg * D['spread']
                    vals = dict(vl_head_r=hr, vl_head_t=hr * 0.16, vl_stem_r=stem_r, vl_stem_len=stem_len,
                                vl_retainer=p.vt_springs, vl_spring=False, vl_bucket=(p.vt_type == 'DOHC'))
                    name = "Valvula_%s_%d_%d" % ("adm" if kind == 'IN' else "esc", j + 1, k + 1)
                    o = part('VALVE', name, "valve_%s_%d_%d" % (kind, j, k), vals,
                             Matrix.Translation(P) @ frame_z(a_v), 'SLIDER')
                    tipz = valve_tip_z(o.mech)
                    valves.append(dict(obj=o, kind=kind, j=j, x=vx, P=P, a=a_v, sg=sg, tip=P + a_v * tipz,
                                       bank=bank_id, d=d, e=e))
        # comandos
        bv = [v for v in valves if v['bank'] == bank_id]
        gap = p.vt_cam_gap
        if p.vt_type == 'DOHC':
            for kind in ('IN', 'EX'):
                vs = [v for v in bv if v['kind'] == kind]
                c = vs[0]['tip'] + vs[0]['a'] * (base + 0.0003 + gap)
                cams_made[(bank_id, kind)] = dict(c=Vector((xc, c.y, c.z)), js=js, kinds={kind}, span=span, d=d, e=e)
        elif p.vt_type == 'SOHC':
            hgt = sum(v['tip'].dot(d) for v in bv) / len(bv)
            c = d * (hgt + base * (0.15 if rockers else 1.0) + gap) + e * p.vt_cam_side
            cams_made[(bank_id, 'ALL')] = dict(c=Vector((xc, c.y, c.z)), js=js, kinds={'IN', 'EX'}, span=span, d=d, e=e)
        else:   # OHV: no bloco
            from .operators_engine import crank_sweep
            R = crank_sweep(p, g) + base + lift + bore * 0.05
            side = 1.0 if p.vt_cam_side >= 0 else -1.0
            c = d * (R * 0.55 + gap) + e * (R * 0.85 * side + p.vt_cam_side)
            cams_made[(bank_id, 'ALL')] = dict(c=Vector((xc, c.y, c.z)), js=js, kinds={'IN', 'EX'}, span=span, d=d, e=e)

    # balancins/varetas e o ponto de contato com o comando de cada válvula
    cam_objs = {}
    for (bank_id, kind), cd in cams_made.items():
        mine = [v for v in valves if v['bank'] == bank_id and v['kind'] in cd['kinds']]
        c, d, e = cd['c'], cd['d'], cd['e']
        for v in mine:
            v['ratio'] = 1.0
            cpt = Vector((v['x'], c.y, c.z))           # centro do comando na altura desta válvula
            if not rockers:
                v['contact'] = v['tip']
                continue
            T_ = v['tip']
            if p.vt_type == 'SOHC':
                u = (T_ - cpt)
                u.x = 0
                u.normalize()
                Cc = cpt + u * base
                Pv = Cc + d * (base * 1.1) + u * (base * 0.25)
                v['contact'] = Cc
            else:  # OHV: balancim ao lado da ponta da válvula, vareta descendo até o comando
                toward = e if (c - T_).dot(e) > 0 else -e
                arm = bore * 0.28
                Pv = T_ + toward * arm + d * (stem_r * 3.0)
                Aend = Pv + toward * arm
                low = cpt + (Aend - cpt).normalized() * base
                v['contact'] = low
                v['pushrod'] = (low, Aend)
                Cc = Aend
            arm_a = (Cc - Pv)
            arm_b = (T_ - Pv)
            la, lb_ = arm_a.length, arm_b.length
            v['ratio'] = lb_ / max(la, 1e-6)
            v['pivot'] = Pv
            # ângulos dos braços no espaço local do balancim (Z local = X do motor)
            Rm = frame_z(X).to_3x3()
            ia = Rm.inverted() @ arm_a
            ib = Rm.inverted() @ arm_b
            v['rk'] = dict(rk_arm_a=la, rk_arm_b=lb_, rk_angle_a=math.atan2(ia.y, ia.x),
                           rk_angle_b=math.atan2(ib.y, ib.x), rk_w=max(stem_r * 3.2, bore * 0.09),
                           rk_t=max(stem_r * 2.4, bore * 0.07), rk_shaft_r=max(stem_r * 1.6, bore * 0.05))
            # k: ângulo do balancim por metro que a válvula desce
            vel = X.cross(arm_b)
            v['rk_k'] = 1.0 / (vel.dot(-v['a']) or 1e-6)

    # engrenagens diretas (OHV): o comando gira ao contrário do virabrequim
    cam_dir = -1.0 if (p.vt_drive == 'GEARS' and p.vt_type == 'OHV' and len(cams_made) == 1) else 1.0
    drive_end = {'MOTO': 'FLANGE_BEARING', 'CAR': 'KEYWAY'}.get(p.vt_cam_style, 'PLAIN')
    free_end = {'MOTO': 'BEARING', 'CAR': 'JOURNAL'}.get(p.vt_cam_style, 'PLAIN')
    pos_side = getattr(p, "vt_drive_side", 'NEG') == 'POS' and p.vt_drive != 'DIRECT'
    ends = (free_end, drive_end) if pos_side else (drive_end, free_end)
    for (bank_id, kind), cd in cams_made.items():
        name = "Comando" + ({'IN': "_admissao", 'EX': "_escape"}.get(kind, "")) + \
            ("_%s" % bank_id if len(banks) > 1 else "")
        local = Matrix.Translation(cd['c']) @ parts._X_FROM_Z
        world = T @ local
        mine = [v for v in valves if v['bank'] == bank_id and v['kind'] in cd['kinds']]
        vals = dict(cam_length=cd['span'], cam_r=max(base * 0.5, stem_r * 2), cam_journal_r=base * 0.85,
                    cam_journal_w=bore * 0.1, cam_journals=0 if p.vt_cam_style == 'MOTO' else max(2, len(cd['js']) + 1),
                    cam_end_front=ends[0], cam_end_back=ends[1],
                    cam_bore=max(base * 0.18, 0.001) if p.vt_cam_style != 'PLAIN' else 0.0)
        o = part('CAMSHAFT', name, "cam_%s_%s" % (bank_id, kind), vals, local, 'ROTOR')
        m = o.mech
        generate._busy.add(o.name)
        try:
            m.cam_lobes.clear()
            used = {}
            for v in mine:
                z = v['x'] - cd['c'].x
                if len(cd['kinds']) > 1:
                    z += (lw * 0.6) * (1 if v['kind'] == 'IN' else -1)
                qI = cyc[v['j']]
                peak = qI + p.vt_lsa if v['kind'] == 'IN' else qI - p.vt_lsa
                psi = follower_angle(world, T @ v['contact'])
                lb = m.cam_lobes.add()
                lb.name = "%s cil. %d" % ("Adm." if v['kind'] == 'IN' else "Esc.", v['j'] + 1)
                lb.z = z
                lb.angle = (psi - cam_dir * 0.5 * peak) % (2 * math.pi)
                lb.lift = lift / v['ratio']
                lb.duration = D['dur']
                lb.base_r = base
                lb.width = lw
                v['lobe'] = len(m.cam_lobes) - 1
                v['psi'] = psi
                v['cam'] = o
        finally:
            generate._busy.discard(o.name)
        generate.regenerate(o, force=True)
        cam_objs[(bank_id, kind)] = o
    context.view_layer.update()

    # molas, balancins, varetas
    for v in valves:
        o = v['obj']
        vm = o.mech
        if p.vt_springs:
            z_seat = stem_len * 0.40
            sp_vals = dict(sp_r=stem_r * 2.8, sp_wire=max(stem_r * 0.55, 0.0006), sp_turns=6.0, sp_dead=0.75,
                           sp_target_z=retainer_z(vm), sp_free=retainer_z(vm) - z_seat)
            spn = o.name.replace("Valvula", "Mola")
            so = part('SPRING', spn, "vt_spring_%s" % o.get("mech_engine_key"), sp_vals,
                      Matrix.Translation(v['P'] + v['a'] * z_seat) @ frame_z(v['a']), 'NONE')
            so.mech.sp_target = o
        if 'rk' in v:
            rk = part('ROCKER', o.name.replace("Valvula", "Balancim"), "vt_rocker_%s" % o.get("mech_engine_key"),
                      v['rk'], Matrix.Translation(v['pivot']) @ frame_z(X), 'ROTOR')
            v['rocker'] = rk
        if 'pushrod' in v:
            lo, hi = v['pushrod']
            axis = (lo - hi).normalized()                  # +Z da vareta aponta para o comando
            pr = part('PUSHROD', o.name.replace("Valvula", "Vareta"), "vt_pushrod_%s" % o.get("mech_engine_key"),
                      dict(pr_len=(hi - lo).length, pr_r=max(stem_r * 0.9, 0.0015)),
                      Matrix.Translation(hi) @ frame_z(axis), 'SLIDER')
            v['pushrod_obj'] = pr
    context.view_layer.update()
    for v in valves:
        solver.capture_rest(v['obj'])
        for k in ('rocker', 'pushrod_obj'):
            if k in v:
                solver.capture_rest(v[k])
    for o in cam_objs.values():
        solver.capture_rest(o)

    # conexões
    for v in valves:
        o = v['obj']
        l = new_link(scene, 'CAM', v['cam'], o)
        l.name = "%s → %s" % (v['cam'].name, o.name)
        l.drum_track = v['lobe']
        l.ratio = v['ratio']
        l["cam_psi"] = v['psi']
        l["cam_sign"] = 1.0              # +Z da válvula vai da cabeça para a ponta: abrir = −Z
        if 'pushrod_obj' in v:
            pr = v['pushrod_obj']
            l = new_link(scene, 'CAM', v['cam'], pr)
            l.name = "%s → %s" % (v['cam'].name, pr.name)
            l.drum_track = v['lobe']
            l.ratio = 1.0
            l["cam_psi"] = v['psi']
            l["cam_sign"] = 1.0
        if 'rocker' in v:
            l = new_link(scene, 'ROCKER', o, v['rocker'])
            l.name = "%s → %s" % (o.name, v['rocker'].name)
            l["rk_k"] = v['rk_k']
    cams_list = list(cam_objs.values())
    if p.vt_drive == 'DIRECT' or not cams_list:
        for o in cams_list:
            l = new_link(scene, 'RATIO', crank, o)
            l.name = "Comando (2:1) %s" % o.name
            l.ratio = 0.5
        return
    _timing_drive(context, root, p, g, new, place, part, crank, cams_list)


def drive_dims(p):
    from .properties import CHAIN_PRESETS
    b = p.bore
    k_sc = max(1.0, b / 0.06)
    belt = p.vt_drive == 'BELT'
    if not belt and p.vt_chain != 'AUTO' and p.vt_chain in CHAIN_PRESETS:
        v = CHAIN_PRESETS[p.vt_chain]
        pitch, roller, width = v[1] / 1000.0, v[2] / 1000.0, v[3] / 1000.0
    else:
        pitch = (0.00635 if not belt else 0.005) * k_sc
        roller, width = 0.004 * k_sc, 0.0035 * k_sc
    nt = p.vt_crank_teeth if p.vt_crank_teeth > 0 else (16 if not belt else 18)
    wt = p.vt_wheel_t if p.vt_wheel_t > 0 else (width * 0.9 if not belt else b * 0.2)
    return dict(pitch=pitch, roller=roller, width=width, nt=nt, wt=wt, belt=belt, k_sc=k_sc)


def _timing_drive(context, root, p, g, new, place, part, crank, cams):
    from . import gears, loops, parts
    from .operators import new_link
    from .operators_loops import make_loop, order_wheels
    from .operators_engine import ENGINE_TAG, ENGINE_KEY, _set_parent_keep
    scene = context.scene
    bore = p.bore
    dd = drive_dims(p)
    pos_side = getattr(p, "vt_drive_side", 'NEG') == 'POS'
    if pos_side:
        x = g['x_max'] + max(g['rj'] * 0.6, bore * 0.08) + p.vt_drive_x
    else:
        x = g['x_min'] - max(g['rj'] * 0.6, bore * 0.08) + p.vt_drive_x
    T = root.matrix_world
    gears_mode = p.vt_drive == 'GEARS'
    if gears_mode and (p.vt_type != 'OHV' or len(cams) != 1):
        gears_mode = False
        root["mech_vt_note"] = "Engrenagens diretas só no OHV (um comando): usei corrente"
    elif "mech_vt_note" in root:
        del root["mech_vt_note"]

    def wheel(name, key, teeth, local, module=None):
        if gears_mode:
            vals = dict(teeth=teeth, module=module, thickness=max(dd['wt'], bore * 0.12), gen_bore_type='NONE')
            return part('GEAR', name, key, vals, local, 'GEAR')
        if dd['belt']:
            vals = dict(teeth=teeth, gen_bore_type='NONE', pl_profile='TIMING', pl_pitch=dd['pitch'],
                        radius=teeth * dd['pitch'] / (2 * math.pi), thickness=dd['wt'], pl_groove=dd['pitch'] * 0.3,
                        pl_flange=dd['pitch'] * 0.25)
            return part('PULLEY', name, key, vals, local, 'ROTOR')
        vals = dict(teeth=teeth, gen_bore_type='NONE', spr_pitch=dd['pitch'], spr_roller=dd['roller'],
                    radius=gears.sprocket_pitch_radius(teeth, dd['pitch']), thickness=dd['wt'])
        return part('SPROCKET', name, key, vals, local, 'ROTOR')

    module = None
    if gears_mode:
        c = (T.inverted() @ cams[0].matrix_world).translation
        dist = math.hypot(c.y, c.z)
        module = 2 * dist / (3 * dd['nt'])
    cw = wheel("Roda_comando_virabrequim" if not gears_mode else "Engrenagem_comando_virabrequim",
               "vt_wheel_crank", dd['nt'], Matrix.Translation((x, 0, 0)) @ parts._X_FROM_Z, module)
    context.view_layer.update()
    solver.capture_rest(cw)
    l = new_link(scene, 'COAXIAL', crank, cw)
    l.name = "Roda do comando no virabrequim"
    wheels = [cw]
    for k, c in enumerate(cams):
        cl = T.inverted() @ c.matrix_world
        cpos = cl.translation
        o = wheel(("Roda_comando_%d" if not gears_mode else "Engrenagem_comando_%d") % (k + 1),
                  "vt_wheel_cam_%d" % k, dd['nt'] * 2, Matrix.Translation((x, cpos.y, cpos.z)) @ parts._X_FROM_Z,
                  module)
        context.view_layer.update()
        solver.capture_rest(o)
        # o comando cresce na frente até a roda
        cm = c.mech
        if pos_side:
            ext = (x - dd['wt'] / 2.0) - (cpos.x + cm.cam_length / 2.0)
            prop = "cam_back_ext"
        else:
            ext = (cpos.x - cm.cam_length / 2.0) - (x + dd['wt'] / 2.0)
            prop = "cam_front_ext"
        if ext > 0:
            setattr(cm, prop, ext)
            c["mech_auto"] = dict(c.get("mech_auto", {}), **{prop: ext})
        l = new_link(scene, 'COAXIAL', o, c)
        l.name = "Comando na roda %s" % o.name
        wheels.append(o)
    if gears_mode:
        l = new_link(scene, 'GEAR', cw, wheels[1])
        l.name = "Engrenagens do comando"
        return
    ws = order_wheels(wheels, cw) if len(wheels) > 2 else wheels
    params = dict(ch_pitch=dd['pitch'], ch_roller=dd['roller'], ch_width=dd['width'], ch_style='BUSH') \
        if not dd['belt'] else dict(bt_profile='TIMING', bt_pitch=dd['pitch'], bt_width=bore * 0.17,
                                     bt_thick=0.0015 * dd['k_sc'], bt_tooth_h=0.0012 * dd['k_sc'])
    lp = make_loop(context, 'BELT' if dd['belt'] else 'CHAIN', [(w, False) for w in ws], params,
                   matrix=T @ Matrix.Translation((x, 0, 0)))
    lp[ENGINE_TAG] = root.name
    lp[ENGINE_KEY] = "vt_loop"
    lp.name = "Correia_comando" if dd['belt'] else "Corrente_comando"
    _set_parent_keep(lp, root)
    loops.update_loop(lp, rebuild=True, scene=scene)
