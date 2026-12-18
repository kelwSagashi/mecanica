"""Geometria das peças de motor e de transmissão: virabrequim, contrapeso, pistão, biela,
camisa de cilindro, rolamento de esferas e eixo.

Convenções (coordenadas locais):
  - virabrequim: gira em torno do X local; um moente no ângulo θ fica na direção
    u(θ) = (0, -sen θ, cos θ)  (θ = 0 aponta para +Z)
  - pistão: origem no pino do pistão, Z local = direção do cilindro (topo para +Z)
  - biela: origem no centro do olhal maior (moente), X local = eixo do moente,
    Z local aponta para o pino do pistão
  - rolamento e eixo gerados: eixo de giro = Z local (eixo: o escolhido)
"""
import math

import bmesh
from mathutils import Matrix, Vector

from .gears import smooth_by_angle

_TO_AXIS = {
    'X': Matrix.Rotation(math.pi / 2, 4, 'Y'),    # Z -> X
    'Y': Matrix.Rotation(-math.pi / 2, 4, 'X'),   # Z -> Y
    'Z': Matrix.Identity(4),
}


def dir_yz(angle):
    """Direção no plano YZ para um ângulo medido a partir de +Z (convenção do virabrequim)."""
    return Vector((0.0, -math.sin(angle), math.cos(angle)))


def _cyl(bm, radius, length, center, axis='X', segs=32, r2=None):
    M = Matrix.Translation(center) @ _TO_AXIS[axis]
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs,
                          radius1=radius, radius2=radius if r2 is None else r2, depth=length, matrix=M)


def _box(bm, size, matrix=None):
    S = Matrix.Diagonal(Vector((size[0], size[1], size[2], 1.0)))
    M = (matrix if matrix is not None else Matrix.Identity(4)) @ S
    bmesh.ops.create_cube(bm, size=1.0, matrix=M)


def _ring(bm, r_in, r_out, width, segs=48, matrix=None):
    """Anel (tubo) ao longo de Z, centrado em z=0."""
    M = matrix if matrix is not None else Matrix.Identity(4)
    h = width / 2.0
    rings = []
    for r, z in ((r_out, -h), (r_out, h), (r_in, h), (r_in, -h)):
        rings.append([bm.verts.new(M @ Vector((r * math.cos(2 * math.pi * i / segs),
                                                r * math.sin(2 * math.pi * i / segs), z)))
                      for i in range(segs)])
    for a in range(4):
        ra, rb = rings[a], rings[(a + 1) % 4]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((ra[i], ra[j], rb[j], rb[i]))


def _prism_x(bm, loop_yz, x0, x1):
    """Prisma convexo: contorno no plano YZ extrudado de x0 a x1."""
    a = [bm.verts.new((x0, y, z)) for y, z in loop_yz]
    b = [bm.verts.new((x1, y, z)) for y, z in loop_yz]
    n = len(loop_yz)
    bm.faces.new(list(reversed(a)))
    bm.faces.new(b)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((a[i], a[j], b[j], b[i]))


def _finish(bm, mesh, smooth_angle=35.0):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh, smooth_angle)


# ------------------------------------------------------------------ utilidades de sólidos

def _extrude(bm, outer, holes=(), z0=0.0, z1=1.0, matrix=None):
    """Prisma a partir de um contorno no plano XY (pode ser côncavo e ter furos), de z0 a z1.
    matrix leva o resultado para o lugar (ex.: para extrudar ao longo de X)."""
    M = matrix if matrix is not None else Matrix.Identity(4)
    loops = [list(outer)] + [list(h) for h in holes]
    for z in (z0, z1):
        edges = []
        for lp in loops:
            vs = [bm.verts.new(M @ Vector((x, y, z))) for x, y in lp]
            for i in range(len(vs)):
                edges.append(bm.edges.new((vs[i], vs[(i + 1) % len(vs)])))
        bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=True, edges=edges)
    for lp in loops:
        a = [bm.verts.new(M @ Vector((x, y, z0))) for x, y in lp]
        b = [bm.verts.new(M @ Vector((x, y, z1))) for x, y in lp]
        n = len(lp)
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((a[i], a[j], b[j], b[i]))


def _circle(cx, cy, r, segs=32, a0=0.0):
    return [(cx + r * math.cos(a0 + 2 * math.pi * i / segs), cy + r * math.sin(a0 + 2 * math.pi * i / segs))
            for i in range(segs)]


def _hull(points):
    """Fecho convexo (cadeia monótona), sentido anti-horário."""
    pts = sorted(set((round(x, 9), round(y, 9)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _lathe_poles(bm, profile, segs=48):
    """Sólido de revolução em torno de Z a partir de um perfil fechado [(r, z)]; pontos com r = 0
    viram um vértice só (polo), sem faces degeneradas."""
    rows = []
    for r, z in profile:
        if r < 1e-9:
            rows.append(bm.verts.new((0.0, 0.0, z)))
        else:
            rows.append([bm.verts.new((r * math.cos(2 * math.pi * i / segs), r * math.sin(2 * math.pi * i / segs), z))
                         for i in range(segs)])
    n = len(rows)
    for k in range(n):
        A, B = rows[k], rows[(k + 1) % n]
        pa, pb = not isinstance(A, list), not isinstance(B, list)
        if pa and pb:
            continue
        for i in range(segs):
            j = (i + 1) % segs
            if pa:
                bm.faces.new((A, B[i], B[j]))
            elif pb:
                bm.faces.new((A[i], A[j], B))
            else:
                bm.faces.new((A[i], A[j], B[j], B[i]))


def _hexa(bm, z0, z1, xa, ya, xb, yb, cx=0.0, cy=0.0):
    """Bloco com seção retangular que muda de (±xa, ±ya) em z0 para (±xb, ±yb) em z1."""
    v = []
    for z, hx, hy in ((z0, xa, ya), (z1, xb, yb)):
        v.append([bm.verts.new((cx + sx * hx, cy + sy * hy, z)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    a, b = v
    bm.faces.new(list(reversed(a)))
    bm.faces.new(b)
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((a[i], a[j], b[j], b[i]))


_X_FROM_Z = Matrix.Rotation(math.pi / 2, 4, 'Y')   # (x, y, z) local -> z vira X


def _merge_gear(bm, teeth, module, width, z_center, rot=0.0, bore=0.0, axis_matrix=None):
    """Junta uma engrenagem (gerada pelo módulo de engrenagens) ao bmesh."""
    import bpy
    from . import gears
    tmp = bpy.data.meshes.new("_tmp_gear")
    try:
        gears.build_gear(tmp, teeth=teeth, module=module, thickness=width, bore=bore, bore_type='ROUND'
                         if bore > 0 else 'NONE')
        M = (axis_matrix if axis_matrix is not None else Matrix.Identity(4)) @ \
            Matrix.Translation((0, 0, z_center)) @ Matrix.Rotation(rot, 4, 'Z')
        tmp.transform(M)
        bm.from_mesh(tmp)
    finally:
        bpy.data.meshes.remove(tmp)


# ------------------------------------------------------------------ motor

def build_crankshaft(mesh, throws, r, rj, rpin, wt, x_min, x_max, opt=None):
    """throws: lista de (x_centro, ângulo θ, comprimento do moente).
    opt: formato dos braços, furos, moente oco, ponta, flange e engrenagem do balanceiro."""
    o = dict(web='RECT', web_w=rpin * 2.7, web_r=0.0, holes=0, hole_r=0.0, pin_bore=0.0,
             nose_r=rj * 0.7, nose_len=rj * 1.4, flange=True, flange_r=rj * 2.4, flange_t=wt, gear=None)
    o.update(opt or {})
    bm = bmesh.new()
    occupied = []
    for x, th, pl in throws:
        u = dir_yz(th)
        R = Matrix.Rotation(th, 4, 'X')          # leva +Z para u
        # moente (maciço ou oco)
        c = Vector((x, 0, 0)) + u * r
        if o['pin_bore'] > 0.0 and o['pin_bore'] < rpin * 0.95:
            _ring(bm, o['pin_bore'], rpin, pl + wt * 0.6, 32, Matrix.Translation(c) @ _TO_AXIS['X'])
        else:
            _cyl(bm, rpin, pl + wt * 0.6, c, 'X')
        # braços (webs)
        for sx in (-1, 1):
            xc = x + sx * (pl / 2 + wt / 2)
            if o['web'] == 'RECT':
                s0, s1 = -rj * 1.05, r + rpin * 1.25
                cc = Vector((xc, 0, 0)) + u * ((s0 + s1) / 2)
                _box(bm, (wt, o['web_w'], s1 - s0), Matrix.Translation(cc) @ R)
                continue
            if o['web'] == 'ROUND':
                Rd = o['web_r'] or (r + rpin * 1.6)
                outer_yz = [(d.y * Rd, d.z * Rd) for d in (dir_yz(2 * math.pi * i / 64) for i in range(64))]
            else:   # TEARDROP
                Rj = o['web_r'] or (rj * 1.7)
                Rp = o['web_w'] / 2.0 if o['web_w'] > 0 else rpin * 1.35
                pts = []
                for i in range(48):
                    d = dir_yz(2 * math.pi * i / 48)
                    pts.append((d.y * Rj, d.z * Rj))
                    pts.append((u.y * r + d.y * Rp, u.z * r + d.z * Rp))
                outer_yz = _hull(pts)
            holes = []
            n = o['holes']
            if n > 0:
                hr = o['hole_r'] or rpin * 0.55
                # furos de alívio do lado do moente, nos dois lados dele, no mesmo raio
                gap = math.asin(min(0.99, (rpin + hr + rpin * 0.25) / max(r, 1e-9)))
                step = math.asin(min(0.99, (hr * 2.3) / max(2 * r, 1e-9))) * 2
                for k in range(n):
                    side = 1 if k % 2 == 0 else -1
                    a = th + side * (gap + step * (k // 2))
                    d = dir_yz(a)
                    holes.append([(d.y * r + p[0], d.z * r + p[1]) for p in _circle(0, 0, hr, 20)])
            # contornos YZ -> plano do prisma (prisma ao longo de X)
            M = Matrix.Translation((xc, 0, 0)) @ _X_FROM_Z
            conv = lambda lp: [(-zz, yy) for yy, zz in lp]
            _extrude(bm, conv(outer_yz), [conv(h) for h in holes], -wt / 2, wt / 2, M)
        occupied.append((x - pl / 2 - wt, x + pl / 2 + wt))
    occupied.sort()
    # munhões (mancais) entre os braços
    cur = x_min
    for a, b in occupied + [(x_max, x_max)]:
        if a - cur > 1e-6:
            _cyl(bm, rj, a - cur, Vector(((a + cur) / 2, 0, 0)), 'X')
        cur = max(cur, b)
    # ponta dianteira e flange do volante
    _cyl(bm, o['nose_r'], o['nose_len'], Vector((x_min - o['nose_len'] / 2, 0, 0)), 'X')
    if o['flange']:
        _cyl(bm, o['flange_r'], o['flange_t'], Vector((x_max + o['flange_t'] / 2, 0, 0)), 'X', segs=48)
    g = o['gear']
    if g:
        _merge_gear(bm, g['teeth'], g['module'], g['width'], 0.0, g.get('rot', 0.0), 0.0,
                    Matrix.Translation((g['x'], 0, 0)) @ _TO_AXIS['X'])
    _finish(bm, mesh)


def build_counterweight(mesh, x_list, angle, radius, width, span_deg=130.0, segs=16):
    """Contrapeso em setor circular, oposto ao moente (ângulo do moente + 180°)."""
    bm = bmesh.new()
    phi0 = angle + math.pi
    half = math.radians(span_deg) / 2
    loop = [(0.0, 0.0)]
    for i in range(segs + 1):
        a = phi0 - half + 2 * half * i / segs
        d = dir_yz(a)
        loop.append((d.y * radius, d.z * radius))
    # sentido anti-horário no plano YZ para normais consistentes
    area = sum(loop[i][0] * loop[(i + 1) % len(loop)][1] - loop[(i + 1) % len(loop)][0] * loop[i][1]
               for i in range(len(loop)))
    if area < 0:
        loop.reverse()
    widths = list(width) if isinstance(width, (list, tuple)) else [width] * len(x_list)
    if span_deg > 180.0:      # setor maior que meia volta não é convexo
        for x, w in zip(x_list, widths):
            _extrude(bm, [(-z, y) for y, z in loop], (), -w / 2, w / 2,
                     Matrix.Translation((x, 0, 0)) @ _X_FROM_Z)
    else:
        for x, w in zip(x_list, widths):
            _prism_x(bm, loop, x - w / 2, x + w / 2)
    _finish(bm, mesh, 30.0)


def piston_profile(bore, opt=None):
    """Perfil (r, z) do pistão (z = 0 no pino, topo para +Z) e medidas usadas."""
    o = dict(top=bore * 0.45, skirt=bore * 0.30, crown='FLAT', crown_h=bore * 0.08, hollow=False,
             wall=bore * 0.06, crown_t=bore * 0.10, rings=0, ring_w=bore * 0.03, ring_d=bore * 0.04,
             ring_land=bore * 0.04, ring_top=bore * 0.06)
    o.update(opt or {})
    R = bore / 2 * 0.97
    top, bot = o['top'], -o['skirt']
    prof = []
    k = 10
    Rc = R * 0.88
    if o['crown'] == 'FLAT':
        prof.append((0.0, top))
    else:
        h = min(o['crown_h'], (top - bot) * 0.4)
        sgn = 1.0 if o['crown'] == 'DOME' else -1.0
        for i in range(k + 1):
            rr = Rc * i / k
            prof.append((rr, top + sgn * h * (1 - (rr / Rc) ** 2)))
    prof.append((R, top))
    z = top - o['ring_top']
    d = min(o['ring_d'], R * 0.3)
    for i in range(o['rings']):
        if z - o['ring_w'] <= bot + o['ring_w']:
            break
        prof += [(R, z), (R - d, z), (R - d, z - o['ring_w']), (R, z - o['ring_w'])]
        z -= o['ring_w'] + o['ring_land']
    prof.append((R, bot))
    under = top - o['crown_t']
    if o['crown'] == 'DISH':
        under -= min(o['crown_h'], (top - bot) * 0.4)
    if o['hollow'] and under > bot + 1e-6:
        wall = min(o['wall'], R * 0.5)
        prof += [(R - wall, bot), (R - wall, under), (0.0, under)]
    else:
        prof.append((0.0, bot))
    info = dict(o)
    info.update(R=R, top=top, bot=bot, under=under)
    return prof, info


def build_piston(mesh, bore, pin_radius, segs=40, opt=None, pin_len=None):
    bm = bmesh.new()
    prof, info = piston_profile(bore, opt)
    _lathe_poles(bm, prof, segs)
    R = info['R']
    if info['hollow'] and info['under'] > info['bot']:
        # apoios do pino (ressaltos internos que seguram o pino), ligados à cabeça
        wall = min(info['wall'], R * 0.5)
        inner = R - wall
        boss_len = inner * 0.42
        z0, z1 = -pin_radius * 1.4, info['under']
        for sx in (-1, 1):
            xc = sx * (inner - boss_len / 2 + wall * 0.3)
            _box(bm, (boss_len + wall * 0.6, pin_radius * 2.8, z1 - z0),
                 Matrix.Translation((xc, 0, (z0 + z1) / 2)))
    _cyl(bm, pin_radius, pin_len if pin_len else bore * 0.9, Vector((0, 0, 0)), 'X', 20)
    _finish(bm, mesh)


def build_rod(mesh, length, rpin, wrist_r, width, opt=None):
    o = dict(big_r=rpin * 1.45, small_r=wrist_r * 1.7, big_w=width, small_w=width * 0.8, open=False,
             beam='RECT', beam_w=rpin * 0.9, beam_t=width * 0.55, taper=1.0, flute=0.35, bolts=False, bolt_r=0.0)
    o.update(opt or {})
    bm = bmesh.new()
    big_r, small_r = o['big_r'], o['small_r']
    if o['open']:
        _ring(bm, rpin * 1.01, big_r, o['big_w'], 40, _TO_AXIS['X'])
        _ring(bm, wrist_r * 1.01, small_r, o['small_w'], 28, Matrix.Translation((0, 0, length)) @ _TO_AXIS['X'])
    else:
        _cyl(bm, big_r, o['big_w'], Vector((0, 0, 0)), 'X', 32)
        _cyl(bm, small_r, o['small_w'], Vector((0, 0, length)), 'X', 24)
    # haste: de dentro do olhal maior até dentro do olhal menor
    if o['open']:
        z0 = big_r * 0.92
        z1 = length - small_r * 0.92
    else:
        z0, z1 = 0.0, length
    t = o['beam_t'] / 2.0
    wa = o['beam_w'] / 2.0
    wb = wa * o['taper']
    if o['beam'] == 'RECT':
        _hexa(bm, z0, z1, t, wa, t, wb)
    elif o['beam'] == 'I':
        # abas (bordas da haste) com espessura cheia e alma fina no meio: rebaixos nas faces ±X
        f = min(o['flute'], 0.45)
        fl_a, fl_b = wa * 0.28, wb * 0.28
        for sy in (-1, 1):
            _flange(bm, z0, z1, t, wa, wb, fl_a, fl_b, sy)
        _hexa(bm, z0, z1, t * (1 - 2 * f), wa - fl_a * 0.9, t * (1 - 2 * f), wb - fl_b * 0.9)
    else:   # 'H': rebaixos nas faces ±Y
        f = min(o['flute'], 0.45)
        fx = t * 0.28
        for sx in (-1, 1):
            _hexa(bm, z0, z1, fx / 2, wa, fx / 2, wb, sx * (t - fx / 2), 0.0)
        _hexa(bm, z0, z1, t - fx * 0.9, wa * (1 - 2 * f), t - fx * 0.9, wb * (1 - 2 * f))
    if o['bolts']:
        br = o['bolt_r'] or rpin * 0.22
        yb = big_r * 0.88
        for sy in (-1, 1):
            # ressalto do parafuso e cabeça do parafuso (por baixo da capa)
            _box(bm, (o['big_w'] * 0.75, br * 3.2, big_r * 1.4), Matrix.Translation((0, sy * yb, -big_r * 0.15)))
            _cyl(bm, br * 1.7, br * 1.3, Vector((0, sy * yb, -big_r * 0.85 - br * 0.65)), 'Z', 6)
    _finish(bm, mesh)


def _flange(bm, z0, z1, t, wa, wb, fl_a, fl_b, sy):
    """Aba de uma haste em perfil I (borda em ±Y, espessura cheia em X)."""
    v = []
    for z, w, fl in ((z0, wa, fl_a), (z1, wb, fl_b)):
        y_in, y_out = sy * (w - fl), sy * w
        v.append([bm.verts.new((x, y, z)) for x, y in ((-t, y_in), (t, y_in), (t, y_out), (-t, y_out))])
    a, b = v
    bm.faces.new(list(reversed(a)))
    bm.faces.new(b)
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((a[i], a[j], b[j], b[i]))


def build_balancer(mesh, length, shaft_r, weights=1, w_r=0.035, w_span=160.0, w_t=0.02, w_gap=0.06,
                   w_off=0.0, phase=0.0, teeth=0, module=0.002, gear_w=0.012, gear_pos=0.0, gear_rot=0.0,
                   no_shaft=False):
    """Eixo balanceiro ao longo de Z local: eixo + contrapesos excêntricos (+ engrenagem opcional).
    O contrapeso aponta para o ângulo 'phase' (a partir de +X local)."""
    bm = bmesh.new()
    if not no_shaft:
        _cyl(bm, shaft_r, length, Vector((0, 0, 0)), 'Z', 32)
    half = math.radians(min(max(w_span, 10.0), 340.0)) / 2
    segs = 24
    loop = [(0.0, 0.0)] if w_span <= 180.0 else []
    for i in range(segs + 1):
        a = phase - half + 2 * half * i / segs
        loop.append((w_r * math.cos(a), w_r * math.sin(a)))
    if w_span > 180.0:
        # setor grande: inclui um arco pequeno em volta do eixo do outro lado
        for i in range(9):
            a = phase + half + (2 * math.pi - 2 * half) * i / 8
            loop.append((shaft_r * 1.6 * math.cos(a), shaft_r * 1.6 * math.sin(a)))
    n = max(1, weights)
    for k in range(n):
        zc = w_off + (k - (n - 1) / 2.0) * w_gap
        _extrude(bm, loop, (), zc - w_t / 2, zc + w_t / 2)
    if teeth >= 3:
        _merge_gear(bm, teeth, module, gear_w, gear_pos, gear_rot, 0.0)
    _finish(bm, mesh, 30.0)


def build_liner(mesh, r_in, r_out, z0, z1, segs=48):
    bm = bmesh.new()
    _ring(bm, r_in, r_out, z1 - z0, segs, Matrix.Translation((0, 0, (z0 + z1) / 2)))
    _finish(bm, mesh)


# ------------------------------------------------------------------ rolamento / eixo

def _lathe(bm, profile, segs=64):
    """Sólido de revolução em torno de Z a partir de um perfil fechado [(r, z), ...] (sentido anti-horário)."""
    rings = []
    for r, z in profile:
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / segs), r * math.sin(2 * math.pi * i / segs), z))
                      for i in range(segs)])
    n = len(rings)
    for a in range(n):
        ra, rb = rings[a], rings[(a + 1) % n]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((ra[i], ra[j], rb[j], rb[i]))


def bearing_dims(r_in, r_out, width, n_balls=0):
    """Dimensões de um rolamento rígido de esferas.
    Retorna dict com raio da esfera, raio primitivo, ombros e nº de esferas."""
    gap = r_out - r_in
    Rp = (r_in + r_out) / 2.0
    rb = min(gap * 0.24, width * 0.42)
    rg = rb * 1.03                          # raio da pista (um pouco maior que a esfera)
    shoulder = rb * 0.72                    # distância radial do centro da esfera ao ombro dos anéis
    if n_balls <= 0:
        n_balls = max(6, int(2 * math.pi * Rp / (2 * rb * 1.45)))
    n_balls = min(n_balls, int(2 * math.pi * Rp / (2 * rb * 1.05)))
    return dict(rb=rb, rg=rg, Rp=Rp, Rs_in=Rp - shoulder, Rs_out=Rp + shoulder, n=n_balls)


def _race_profile(r_face, r_shoulder, Rp, rg, width, inner, samples=10):
    """Perfil (r, z) de um anel com pista circular. inner=True: anel interno (pista na face externa)."""
    h = width / 2.0
    c = abs(Rp - r_shoulder) / rg
    phi0 = math.acos(max(-1.0, min(1.0, c)))
    zc = rg * math.sin(phi0)
    arc = []
    for k in range(samples + 1):
        phi = -phi0 + 2 * phi0 * k / samples
        if inner:
            arc.append((Rp - rg * math.cos(phi), rg * math.sin(phi)))
        else:
            arc.append((Rp + rg * math.cos(phi), -rg * math.sin(phi)))
    if inner:
        # furo -> face lateral inferior -> ombro -> pista -> ombro -> face superior
        return [(r_face, h), (r_face, -h), (r_shoulder, -h)] + arc + [(r_shoulder, h)]
    return [(r_face, -h), (r_face, h), (r_shoulder, h)] + arc + [(r_shoulder, -h)]


def build_bearing(inner_mesh, outer_mesh, balls_mesh, r_in, r_out, width, n_balls=0):
    """Três malhas (anel interno, anel externo, esferas + gaiola), eixo de giro = Z.
    Retorna (nº de esferas, Ø esfera / Ø primitivo)."""
    d = bearing_dims(r_in, r_out, width, n_balls)
    rb, rg, Rp, n = d['rb'], d['rg'], d['Rp'], d['n']
    bm = bmesh.new()
    _lathe(bm, _race_profile(r_in, d['Rs_in'], Rp, rg, width, True), 72)
    _finish(bm, inner_mesh, 40)
    bm = bmesh.new()
    _lathe(bm, _race_profile(r_out, d['Rs_out'], Rp, rg, width, False), 72)
    _finish(bm, outer_mesh, 40)
    bm = bmesh.new()
    for i in range(n):
        a = 2 * math.pi * i / n
        bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=10, radius=rb,
                                  matrix=Matrix.Translation((Rp * math.cos(a), Rp * math.sin(a), 0)))
    # gaiola: duas placas finas, uma de cada lado das esferas
    t = rb * 0.12
    for zs in (-1, 1):
        _ring(bm, Rp - rb * 0.45, Rp + rb * 0.45, t, 72, Matrix.Translation((0, 0, zs * rb * 0.72)))
    _finish(bm, balls_mesh, 60)
    return n, rb / Rp


def build_shaft(mesh, radius, length, axis='Z', segs=32):
    bm = bmesh.new()
    _cyl(bm, radius, length, Vector((0, 0, 0)), axis, segs)
    _finish(bm, mesh)
