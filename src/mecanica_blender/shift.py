"""Seleção de marchas: trambulador (tambor com canaletas) e garfo seletor.

Trambulador: gira em torno do Z local. Cada canaleta tem um deslocamento (ao longo do eixo do
tambor) para cada posição do tambor (1, N, 2, 3...). Entre duas posições a canaleta faz uma rampa
suave; perto de cada posição ela fica reta (o garfo fica parado enquanto o tambor termina de girar).

Convenções:
  - posição p (pode ser fracionária, 0 = primeira da lista) ↔ giro do tambor q = (p − repouso) · passo
  - o pino do garfo fica parado no mundo, no ângulo 'angle' da canaleta (medido no tambor em repouso);
    com o tambor girado de q, quem passa embaixo do pino é o material que estava em angle − q
  - garfo: desliza ao longo do Z local (eixo da haste); a engrenagem fica em +X local, a fk_dist
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

from .parts import _cyl, _extrude, _finish, _lathe_poles, _ring


# ------------------------------------------------------------------ caminho das canaletas

def labels(m):
    names = [s.strip() for s in (m.dr_labels or "").split(",")]
    n = max(2, m.dr_positions)
    names = (names + [str(i + 1) for i in range(len(names), n)])[:n]
    return names


def neutral(m):
    return min(max(0, m.dr_neutral), max(2, m.dr_positions) - 1)


def offsets(track, n):
    return [track.offsets[i] if i < len(track.offsets) else 0.0 for i in range(n)]


def path_value(m, track, p):
    """Deslocamento da canaleta na posição p (fracionária)."""
    n = max(2, m.dr_positions)
    off = offsets(track, n)
    p = min(max(p, 0.0), n - 1.0)
    k = min(int(math.floor(p)), n - 2)
    f = p - k
    dw = min(max(m.dr_dwell, 0.0), 0.95) / 2.0
    if f <= dw:
        return off[k]
    if f >= 1.0 - dw:
        return off[k + 1]
    t = (f - dw) / max(1.0 - 2.0 * dw, 1e-9)
    s = (1.0 - math.cos(math.pi * t)) / 2.0
    return off[k] + (off[k + 1] - off[k]) * s


def drum_position(m, q):
    """Posição (fracionária) do tambor girado de q radianos a partir do repouso."""
    return neutral(m) + q / max(m.dr_step, 1e-9)


def fork_shift(m, track, q):
    """Quanto o garfo sai do lugar de repouso com o tambor girado de q."""
    return path_value(m, track, drum_position(m, q)) - path_value(m, track, float(neutral(m)))


def _groove_at(m, track, psi):
    """(posição p, profundidade relativa 0..1) da canaleta no ângulo psi do tambor (repouso)."""
    n = max(2, m.dr_positions)
    step = max(m.dr_step, 1e-9)
    nt = neutral(m)
    # ângulo que o tambor precisa girar para este ponto passar embaixo do pino: q = angle − psi
    lo = -nt * step - (2 * math.pi - (n - 1) * step) / 2.0
    q = (track.angle - psi - lo) % (2 * math.pi) + lo
    p = nt + q / step
    fade = 0.25
    if p < 0.0:
        depth = max(0.0, 1.0 + p / fade)
    elif p > n - 1.0:
        depth = max(0.0, 1.0 - (p - (n - 1.0)) / fade)
    else:
        depth = 1.0
    return p, depth


# ------------------------------------------------------------------ malhas

def build_drum(mesh, m, segs=180):
    R = max(m.dr_radius, 1e-4)
    L = max(m.dr_length, 1e-4)
    w = max(m.dr_groove_w, 1e-5)
    d = min(max(m.dr_groove_d, 0.0), R * 0.8)
    tracks = sorted(m.drum_tracks, key=lambda t: t.z)
    bm = bmesh.new()
    cols = []
    for j in range(segs):
        psi = 2 * math.pi * j / segs
        pts = [(R, -L / 2)]
        zprev = -L / 2
        for t in tracks:
            p, k = _groove_at(m, t, psi)
            zc = t.z + path_value(m, t, p)
            a = max(zc - w / 2, zprev)
            b = max(min(zc + w / 2, L / 2), a)
            dd = d * k
            pts += [(R, a), (R - dd, a), (R - dd, b), (R, b)]
            zprev = b
        pts.append((R, L / 2))
        c, s_ = math.cos(psi), math.sin(psi)
        cols.append([bm.verts.new((r * c, r * s_, z)) for r, z in pts])
    nrow = len(cols[0])
    for j in range(segs):
        A, B = cols[j], cols[(j + 1) % segs]
        for i in range(nrow - 1):
            quad = (A[i], B[i], B[i + 1], A[i + 1])
            if len({v.co.to_tuple(9) for v in quad}) < 3:
                continue
            try:
                bm.faces.new(quad)
            except ValueError:
                pass
    for idx, z in ((0, -L / 2), (nrow - 1, L / 2)):
        try:
            bm.faces.new([cols[j][idx] for j in range(segs)])
        except ValueError:
            pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-7)
    # pontas do eixo
    sl = max(m.dr_shaft_len, 0.0)
    if sl > 0 and m.dr_shaft_r > 0:
        for sz in (-1, 1):
            _cyl(bm, min(m.dr_shaft_r, R), sl, Vector((0, 0, sz * (L / 2 + sl / 2))), 'Z', 32)
    # pinos de seleção na ponta +Z (um por posição, no ângulo de cada posição)
    if m.dr_pins and m.dr_pin_r > 0 and m.dr_pin_len > 0:
        n = max(2, m.dr_positions)
        rc = min(m.dr_pin_circle, R - m.dr_pin_r)
        for k in range(n):
            a = (k - neutral(m)) * m.dr_step
            _cyl(bm, m.dr_pin_r, m.dr_pin_len, Vector((rc * math.cos(a), rc * math.sin(a), L / 2 + m.dr_pin_len / 2)),
                 'Z', 12)
    if getattr(m, "dr_star", False):
        _build_star(bm, m)
    if getattr(m, "dr_bearing", 'NONE') != 'NONE':
        from .valvetrain import _bearing
        sr = max(m.dr_shaft_r, 1e-4)
        br = m.dr_brg_r if m.dr_brg_r > 0 else sr * 2.4
        bw = m.dr_brg_w if m.dr_brg_w > 0 else br * 0.45
        for sz in (-1, 1):
            if m.dr_bearing == 'BOTH' or (m.dr_bearing == 'POS') == (sz > 0):
                off = m.dr_brg_off if abs(m.dr_brg_off) > 0 else (sl - bw / 2 if sl > bw else bw / 2)
                z = sz * (L / 2 + off)
                _bearing(bm, z, sr * 0.98, br, bw, sz)
    _finish(bm, mesh, 40.0)


def star_dims(m):
    R = m.dr_radius
    rs = m.dr_star_r if m.dr_star_r > 0 else R * 0.92
    t = m.dr_star_t if m.dr_star_t > 0 else max(R * 0.18, 0.002)
    dep = m.dr_star_depth if m.dr_star_depth > 0 else rs * 0.16
    sgn = 1.0 if m.dr_star_side == 'POS' else -1.0
    zc = sgn * (m.dr_length / 2 + m.dr_star_gap + t / 2)
    return rs, t, dep, zc


def star_valleys(m):
    """Ângulos (no tambor) dos vales: o da posição i fica na direção do limitador quando o tambor está na i."""
    n = max(2, m.dr_positions)
    return [m.dr_stop_dir - (i - neutral(m)) * m.dr_step for i in range(n)]


def star_radius(m, theta):
    """Raio da estrela no ângulo theta (local do tambor). Vale de cada posição na direção do limitador;
    o do neutro pode ser mais raso/estreito. Formato 'pontas' (estrela) ou 'topo redondo'."""
    rs, t, dep, zc = star_dims(m)
    hs = m.dr_step / 2.0
    vals = star_valleys(m)
    nk = neutral(m)
    best_r = rs
    for i, v in enumerate(vals):
        d = abs((theta - v + math.pi) % (2 * math.pi) - math.pi)
        dp = dep * (m.dr_star_n_depth if i == nk else 1.0)
        wf = (m.dr_star_n_width if i == nk else 1.0)
        if m.dr_star_shape == 'ROUND':
            hw = max(min(m.dr_star_vw * m.dr_step * wf, math.radians(80.0)), 1e-3)
            r = rs - dp * max(0.0, 1.0 - (d / hw) ** 2) if d < hw else rs
        else:
            span = max(hs * min(m.dr_star_vw * 2.0 * wf, 1.0), 1e-3)
            r = rs - dp + dp * min(d / span, 1.0) ** max(m.dr_star_tip, 1.0)
        best_r = min(best_r, r)
    return best_r


def _build_star(bm, m):
    from . import gears
    rs, t, dep, zc = star_dims(m)
    n = 360
    pts = []
    for k in range(n):
        a = 2 * math.pi * k / n
        r = star_radius(m, a)
        pts.append((r * math.cos(a), r * math.sin(a)))
    holes = []
    if m.dr_star_holes:
        hc = m.dr_star_hole_circ if m.dr_star_hole_circ > 0 else rs * 0.6
        hr = m.dr_star_hole_r if m.dr_star_hole_r > 0 else rs * 0.11
        for k in range(m.dr_star_holes):
            a = 2 * math.pi * k / m.dr_star_holes + m.dr_stop_dir + m.dr_step / 2.0
            holes.append([(hc * math.cos(a) + hr * math.cos(2 * math.pi * j / 20),
                           hc * math.sin(a) + hr * math.sin(2 * math.pi * j / 20)) for j in range(20)])
    inner = gears._circle(m.dr_star_bore, 24) if m.dr_star_bore > 0 else None
    gears._layered_solid(bm, pts, inner, t, holes=holes, z_center=zc)
    sgn = 1.0 if zc > 0 else -1.0
    if m.dr_star_pins:
        pr = max(m.dr_pin_r, rs * 0.07)
        pl = max(m.dr_pin_len, t)
        rc = m.dr_star_pin_circ if m.dr_star_pin_circ > 0 else rs * 0.55
        for a in star_pin_angles(m):
            _cyl(bm, pr, pl, Vector((rc * math.cos(a), rc * math.sin(a), zc + sgn * (t / 2 + pl / 2))), 'Z', 12)
    if m.dr_star_dowels:
        dr = max(rs * 0.045, 0.0005)
        dc = max(m.dr_star_bore * 1.9, rs * 0.3)
        for k in range(m.dr_star_dowels):
            a = 2 * math.pi * k / m.dr_star_dowels + m.dr_stop_dir + math.pi / 2
            _cyl(bm, dr, t * 1.5, Vector((dc * math.cos(a), dc * math.sin(a), zc + sgn * t * 0.4)), 'Z', 10)


def star_pin_angles(m):
    return [v + m.dr_step / 2.0 for v in star_valleys(m)]


def star_pin_circle(m):
    rs = star_dims(m)[0]
    return m.dr_star_pin_circ if m.dr_star_pin_circ > 0 else rs * 0.55


def _arc(cx, cy, r, a0, a1, n):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


def build_fork(mesh, m):
    bm = bmesh.new()
    hub_r = max(m.fk_hub_r, m.fk_rod_r * 1.05)
    hl = max(m.fk_hub_len, 1e-4)
    _ring(bm, max(m.fk_rod_r, 1e-5), hub_r, hl, 40)
    D = max(m.fk_dist, hub_r * 1.2)
    r_in = max(m.fk_r_in, 1e-4)
    r_out = max(m.fk_r_out, r_in * 1.02)
    t = max(m.fk_t, 1e-5)
    zc = m.fk_z
    half_open = min(max(m.fk_open, 0.0), math.radians(300.0)) / 2.0
    # garra: setor de anel em volta da engrenagem (centro em +X, a D), com a abertura virada para fk_open_dir
    od = m.fk_open_dir
    a0, a1 = od + half_open, od + 2 * math.pi - half_open
    n = 48
    outer = _arc(D, 0.0, r_out, a0, a1, n) + list(reversed(_arc(D, 0.0, r_in, a0, a1, n)))
    _extrude(bm, outer, (), zc - t / 2, zc + t / 2)
    if m.fk_pads:
        rm = (r_in + r_out) / 2
        pad = (r_out - r_in) * 1.05
        for a in (a0, a1):
            c = Vector((D + rm * math.cos(a), rm * math.sin(a), zc))
            Mx = Matrix.Translation(c) @ Matrix.Rotation(a, 4, 'Z')
            sq = [(-pad / 2, -pad * 0.45), (pad / 2, -pad * 0.45), (pad / 2, pad * 0.45), (-pad / 2, pad * 0.45)]
            _extrude(bm, sq, (), -t * 0.8, t * 0.8, Mx)
    # braço: do cubo até o ponto da garra mais perto da haste (ou o meio da garra, se esse ponto
    # cair na abertura)
    aw = max(m.fk_arm_w, 1e-4) / 2.0
    at = max(m.fk_arm_t, 1e-5) / 2.0
    rm = (r_in + r_out) / 2.0
    ang = math.pi
    rel = (ang - od) % (2 * math.pi)
    if rel < half_open or rel > 2 * math.pi - half_open:
        ang = od + math.pi
    tx, ty = D + rm * math.cos(ang), rm * math.sin(ang)
    L = math.hypot(tx, ty)
    if L > hub_r * 0.6:
        ux, uy = tx / L, ty / L
        px, py = -uy, ux
        s0 = hub_r * 0.6
        wb = m.fk_arm_wb / 2.0 if getattr(m, "fk_arm_wb", 0.0) > 0 else aw        # largura na base (cubo)
        wt = m.fk_arm_wt / 2.0 if getattr(m, "fk_arm_wt", 0.0) > 0 else aw * 1.3  # largura na garra
        if getattr(m, "fk_arm_wb", 0.0) > 0:
            s0 = math.sqrt(max(hub_r * hub_r - wb * wb, 0.0)) * 0.9 if wb < hub_r else 0.0
        pts = [(ux * s0 - px * wb, uy * s0 - py * wb), (tx - px * wt, ty - py * wt),
               (tx + px * wt, ty + py * wt), (ux * s0 + px * wb, uy * s0 + py * wb)]
        za = min(max(zc, -hl / 2 + at), hl / 2 - at) if hl > 2 * at else 0.0
        _extrude(bm, pts, (), za - at, za + at)
        if abs(zc - za) > 1e-9:
            # degrau até o plano da garra
            e = aw * 1.3
            blk = [(tx - ux * e - px * e, ty - uy * e - py * e), (tx + ux * e * 0.5 - px * e, ty + uy * e * 0.5 - py * e),
                   (tx + ux * e * 0.5 + px * e, ty + uy * e * 0.5 + py * e), (tx - ux * e + px * e, ty - uy * e + py * e)]
            _extrude(bm, blk, (), min(za, zc) - at, max(za, zc) + at)
    # pino guia (vai dentro da canaleta do trambulador)
    if m.fk_pin_r > 0 and m.fk_pin_len > 0:
        a = m.fk_pin_angle
        dvec = Vector((math.cos(a), math.sin(a), 0.0))
        c = dvec * (hub_r + m.fk_pin_len / 2 - hub_r * 0.1)
        # cilindro ao longo de dvec
        rot = Vector((0, 0, 1)).rotation_difference(dvec).to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=16, radius1=m.fk_pin_r,
                              radius2=m.fk_pin_r, depth=m.fk_pin_len + hub_r * 0.2,
                              matrix=Matrix.Translation(c) @ rot)
    if getattr(m, "fk_origin", 'ROD') == 'CLAW':
        # origem no centro da garra: fica fácil pôr o garfo no canal da engrenagem
        bmesh.ops.translate(bm, verts=bm.verts, vec=Vector((-D, 0.0, -zc)))
    _finish(bm, mesh, 35.0)


def fork_D(m):
    return max(m.fk_dist, max(m.fk_hub_r, m.fk_rod_r * 1.05) * 1.2)


def fork_claw_local(m):
    """Centro da garra no espaço local do garfo (é a origem do objeto se a origem for 'CLAW')."""
    if getattr(m, "fk_origin", 'ROD') == 'CLAW':
        return Vector((0.0, 0.0, 0.0))
    return Vector((fork_D(m), 0.0, m.fk_z))


def fork_hub_local(m):
    """Centro do cubo (eixo da haste) no espaço local do garfo."""
    if getattr(m, "fk_origin", 'ROD') == 'CLAW':
        return Vector((-fork_D(m), 0.0, -m.fk_z))
    return Vector((0.0, 0.0, 0.0))


def pin_tip_distance(m):
    """Distância do eixo da haste até a ponta do pino guia."""
    return max(m.fk_hub_r, m.fk_rod_r * 1.05) + m.fk_pin_len


# ------------------------------------------------------------------ canal do garfo na engrenagem

def gear_radii(m):
    """(raio da ponta, raio da base, raio do furo) aproximados da engrenagem."""
    mod = m.module
    tip = mod * (m.teeth / 2.0 + m.shift + 1.0 + m.gen_head)
    root = mod * (m.teeth / 2.0 + m.shift - 1.0 - m.gen_clearance)
    bore = m.gen_bore
    if m.both_teeth:
        im = m.inner_module if m.inner_module > 0 else mod
        bore = max(bore, im * (m.inner_teeth / 2.0 + 1.0 + m.inner_clearance))
    return tip, max(root, bore + mod * 0.5), bore


def groove_geometry(m):
    """Medidas do canal do garfo: dict(mode, z (centro), w, r_bottom, r_top) em coordenadas locais."""
    tip, root, bore = gear_radii(m)
    t = max(m.thickness, 1e-5)
    w = min(max(m.fg_w, 1e-5), t * 0.9 if m.fg_mode == 'TEETH' else 1e9)
    if m.fg_mode == 'TEETH':
        lo_r = bore + (root - bore) * 0.25
        if m.body_on and (m.body_open or m.bf_pocket > 0 or m.bk_pocket > 0):
            lo_r = max(lo_r, root - min(m.bf_rim, m.bk_rim))      # não abre a parte vazada
        rb = m.fg_r if m.fg_r > 0 else root - max(m.module * 1.0, (root - bore) * 0.15)
        rb = min(max(rb, lo_r), root * 0.999)
        z = min(max(m.fg_pos, -t / 2 + w / 2 + t * 0.05), t / 2 - w / 2 - t * 0.05)
        return dict(mode='TEETH', z=z, w=w, r_bottom=rb, r_top=tip, inner=bore)
    rc = m.fg_collar_r if m.fg_collar_r > 0 else bore + (root - bore) * 0.75
    rc = min(max(rc, bore * 1.05 + 1e-5), tip)
    L = max(m.fg_collar_len, w * 1.6)
    w = min(w, L * 0.8)
    rb = m.fg_r if m.fg_r > 0 else rc - (rc - bore) * 0.35
    rb = min(max(rb, bore * 1.02 + 1e-6), rc * 0.98)
    sgn = 1.0 if m.fg_side == 'FRONT' else -1.0
    zc = sgn * (t / 2 + L / 2) + m.fg_pos
    return dict(mode='COLLAR', z=zc, w=w, r_bottom=rb, r_top=rc, inner=bore, len=L, side=sgn)


def apply_fork_groove(mesh, m):
    g = groove_geometry(m)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    if g['mode'] == 'TEETH':
        _cut_teeth_groove(bm, g['z'] - g['w'] / 2, g['z'] + g['w'] / 2, g['r_bottom'])
    else:
        t = max(m.thickness, 1e-5)
        sgn, L, rc, rb, w, ri = g['side'], g['len'], g['r_top'], g['r_bottom'], g['w'], g['inner']
        z0 = sgn * (t / 2 - t * 0.02)                # entra um pouco na engrenagem (sem fresta)
        z1 = sgn * (t / 2 + L) + m.fg_pos
        zc = g['z']
        za, zb = sorted((zc - w / 2, zc + w / 2))
        lo, hi = sorted((z0, z1))
        za, zb = max(za, lo + (hi - lo) * 0.1), min(zb, hi - (hi - lo) * 0.1)
        prof = [(ri, lo), (rc, lo), (rc, za), (rb, za), (rb, zb), (rc, zb), (rc, hi), (ri, hi)]
        _lathe_poles(bm, prof, 64)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def _cut_teeth_groove(bm, z0, z1, rb, segs=128):
    geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
    for z in (z0, z1):
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-7,
                               plane_co=(0, 0, z), plane_no=(0, 0, 1))
    eps = (z1 - z0) * 1e-3

    def rad(co):
        return math.hypot(co.x, co.y)
    kill = [f for f in bm.faces
            if z0 + eps < f.calc_center_median().z < z1 - eps and rad(f.calc_center_median()) > rb]
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    # vértices soltos que ficaram no meio da faixa
    loose = [v for v in bm.verts if not v.link_faces and z0 + eps < v.co.z < z1 - eps]
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    rings = []
    for z in (z0, z1):
        border = [e for e in bm.edges if e.is_boundary and all(abs(v.co.z - z) < eps and rad(v.co) > rb
                                                                for v in e.verts)]
        circ = [bm.verts.new((rb * math.cos(2 * math.pi * i / segs), rb * math.sin(2 * math.pi * i / segs), z))
                for i in range(segs)]
        cedges = [bm.edges.new((circ[i], circ[(i + 1) % segs])) for i in range(segs)]
        if border:
            bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=border + cedges)
        rings.append(circ)
    a, b = rings
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((a[i], a[j], b[j], b[i]))


# ------------------------------------------------------------------ eixo de troca de marcha (moto)

def _tube_along(bm, pts, r, segs=8):
    """Tubo (arame) passando pelos pontos, com tampas. O referencial de cada anel é 'transportado' do
    anel anterior (não gira de repente), assim o arame não fica torcido nem amassado."""
    import bmesh  # noqa: F401
    q = [pts[0]]
    for P in pts[1:]:
        if (P - q[-1]).length > r * 0.05:
            q.append(P)
    pts = q
    n = len(pts)
    if n < 2:
        return
    rings = []
    u_prev = None
    for i, P in enumerate(pts):
        if i == 0:
            a = pts[1] - pts[0]
        elif i == n - 1:
            a = pts[-1] - pts[-2]
        else:
            a = (pts[i + 1] - pts[i]).normalized() + (pts[i] - pts[i - 1]).normalized()
            if a.length < 1e-9:
                a = pts[i + 1] - pts[i]
        a.normalize()
        if u_prev is None:
            u = a.orthogonal()
        else:
            u = u_prev - a * u_prev.dot(a)
            if u.length < 1e-9:
                u = a.orthogonal()
        u.normalize()
        v = a.cross(u).normalized()
        u_prev = u
        rings.append([bm.verts.new(P + (u * math.cos(2 * math.pi * k / segs) + v * math.sin(2 * math.pi * k / segs)) * r)
                      for k in range(segs)])
    for i in range(n - 1):
        ra, rb = rings[i], rings[i + 1]
        for k in range(segs):
            j = (k + 1) % segs
            bm.faces.new((ra[k], ra[j], rb[j], rb[k]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])


def _dedup(pts, eps=1e-7):
    out = []
    for p in pts:
        if not out or (abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps):
            out.append(p)
    while len(out) > 2 and abs(out[0][0] - out[-1][0]) <= eps and abs(out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out


def _window_outline(shape, cx, cy, ln, wd, corner):
    return _dedup(_window_outline_raw(shape, cx, cy, ln, wd, corner))


def _window_outline_raw(shape, cx, cy, ln, wd, corner):
    n = 10
    if shape == 'ROUND':
        rr = min(ln, wd) / 2.0
        return [(cx + rr * math.cos(2 * math.pi * k / 32), cy + rr * math.sin(2 * math.pi * k / 32)) for k in range(32)]
    if shape == 'RECT':
        return [(cx - ln / 2, cy - wd / 2), (cx + ln / 2, cy - wd / 2), (cx + ln / 2, cy + wd / 2), (cx - ln / 2, cy + wd / 2)]
    if shape == 'ROUNDRECT':
        c = corner if corner > 0 else min(ln, wd) * 0.25
        c = min(c, ln / 2 * 0.999, wd / 2 * 0.999)
        pts = []
        for (ox, oy, a0) in ((ln / 2 - c, -wd / 2 + c, -math.pi / 2), (ln / 2 - c, wd / 2 - c, 0.0),
                             (-ln / 2 + c, wd / 2 - c, math.pi / 2), (-ln / 2 + c, -wd / 2 + c, math.pi)):
            for k in range(n + 1):
                a = a0 + math.pi / 2 * k / n
                pts.append((cx + ox + c * math.cos(a), cy + oy + c * math.sin(a)))
        return pts
    # oblonga
    rr = min(wd, ln) / 2.0
    half = max(ln / 2 - rr, 0.0)
    pts = []
    for k in range(n * 2 + 1):
        a = -math.pi / 2 + math.pi * k / (n * 2)
        pts.append((cx + half + rr * math.cos(a), cy + rr * math.sin(a)))
    for k in range(n * 2 + 1):
        a = math.pi / 2 + math.pi * k / (n * 2)
        pts.append((cx - half + rr * math.cos(a), cy + rr * math.sin(a)))
    return pts


def arm_window_specs(m, al, w2):
    """(centro x, comprimento, largura) de cada janela do braço."""
    n = max(1, m.ss_windows)
    ln = m.ss_win_len if m.ss_win_len > 0 else al * 0.28 / n ** 0.5
    wd = m.ss_win_w if m.ss_win_w > 0 else w2 * 0.9
    gap = m.ss_win_gap if m.ss_win_gap > 0 else ln * 0.35
    total = n * ln + (n - 1) * gap
    c0 = al * m.ss_win_pos - total / 2 + ln / 2
    return [(c0 + k * (ln + gap), ln, wd) for k in range(n)]


def arm_windows(m, al, w2, hub):
    """Janelas do braço (sem tamanho mínimo: o que você digitar vale)."""
    return [_window_outline(m.ss_win_shape, cx, 0.0, ln, wd, m.ss_win_corner)
            for cx, ln, wd in arm_window_specs(m, al, w2)]


def _half_width_at(poly, x):
    """Meia largura (máximo |y|) do contorno na reta vertical x."""
    best = 0.0
    n = len(poly)
    for i in range(n):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
        if (x0 - x) * (x1 - x) <= 0 and abs(x1 - x0) > 1e-12:
            y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
            best = max(best, abs(y))
    return best


def _window_tab(m, al, w2, which, end, width):
    """Lingueta na ponta de uma janela: (x da face de trás, sentido para dentro da janela, largura, x central)."""
    specs = arm_window_specs(m, al, w2)
    k = (which - 1) if which > 0 else len(specs) - 1
    k = max(0, min(k, len(specs) - 1))
    cx, ln, wd = specs[k]
    poly = _window_outline(m.ss_win_shape, cx, 0.0, ln, wd, m.ss_win_corner)
    xs = [p[0] for p in poly]
    tw = min(width, wd * 0.75)
    if end == 'INNER':
        xe, s = min(xs), 1.0
    else:
        xe, s = max(xs), -1.0
    span = max(xs) - min(xs)
    dx = 0.0
    for i in range(1, 201):
        d = span * 0.5 * i / 200
        if _half_width_at(poly, xe + s * d) >= tw / 2:
            dx = d
            break
    return xe, s, dx, tw


def arm_tabs(m, al, w2, r):
    """Orelhas do braço: a da mola de retorno do eixo e a da mola da garra (no plano XY do braço, antes do giro).
    Na janela: lingueta dobrada na ponta da janela (x, y = 0); na borda: lingueta/orelha fora da borda."""
    out = []
    t = max(m.ss_arm_t, 1e-4)
    for kind in ('SPRING', 'CLAW'):
        pre = "ss_stab" if kind == 'SPRING' else "ss_ctab"
        if not getattr(m, pre, False):
            continue
        if kind == 'SPRING':
            sz = m.ss_stab_size if m.ss_stab_size > 0 else max(w2 * 0.55, r * 0.8)
            xpos = m.ss_stab_pos if m.ss_stab_pos > 0 else r * 3.2
            style = m.ss_stab_style
            zdir = 1.0 if m.ss_spring_pos >= m.ss_arm_pos else -1.0
            h = m.ss_stab_h
        else:
            sz = max(w2 * 0.45, r * 0.6)
            xpos = m.ss_ctab_pos if m.ss_ctab_pos > 0 else al * 0.55
            style = 'BENT'
            zdir = 1.0 if getattr(m, "ss_ctab_dir", 'UP') == 'UP' else -1.0
            h = m.ss_ctab_h
        sd = 1.0 if getattr(m, pre + "_side") == 'POS' else -1.0
        where = getattr(m, pre + "_where", 'EDGE')
        if where == 'WINDOW' and m.ss_window:
            xe, s, dx, tw = _window_tab(m, al, w2, getattr(m, pre + "_win"), getattr(m, pre + "_end"), sz * 1.4)
            x0, x1 = xe - s * t * 0.25, xe + s * (dx + t)
            out.append(dict(kind=kind, style='WIN', x=min(x0, x1) if s > 0 else max(x0, x1), y=0.0, x0=min(x0, x1), x1=max(x0, x1),
                            size=tw, side=sd, zdir=zdir, h=h))
        else:
            y = sd * (w2 + (sz * 0.6 if style == 'EAR' else t_half(m)))
            out.append(dict(kind=kind, style=style, x=xpos, y=y, size=sz, side=sd, zdir=zdir, h=h))
    return out


def t_half(m):
    return max(m.ss_arm_t, 1e-4) / 2.0


def build_shift_shaft(mesh, m):
    """Eixo de câmbio ao longo de Z local (z = 0 na ponta de dentro): eixo, ponta estriada do pedal,
    braço com garra (puxa os pinos do trambulador), janela do batente e mola de retorno."""
    import bmesh
    from . import parts, gears
    bm = bmesh.new()
    L, r = max(m.ss_length, 1e-3), max(m.ss_r, 1e-4)
    sl = min(max(m.ss_spl_len, 0.0), L * 0.8)
    # eixo liso
    parts._cyl(bm, r, L - sl, Vector((0, 0, (L - sl) / 2.0)), 'Z', 32)
    # ponta estriada do pedal
    if sl > 1e-5:
        ol = gears.star_loop(gears.section_outline(dict(kind='SPLINE', radius=m.ss_spl_r or r * 1.05,
                                                         count=max(3, m.ss_spl_count),
                                                         depth=m.ss_spl_depth)))
        gears._layered_solid(bm, ol, None, sl, z_center=L - sl / 2.0)
    # braço (chapa) com cubo
    za = m.ss_arm_pos
    t = max(m.ss_arm_t, 1e-4)
    hub = r * 1.8
    al = max(m.ss_arm_len, hub * 1.2)
    w2 = max(m.ss_arm_w, 1e-4) / 2.0
    pts = []
    for k in range(24):
        a = 2 * math.pi * k / 24
        pts.append((hub * math.cos(a), hub * math.sin(a)))
        pts.append((al + w2 * math.cos(a), w2 * math.sin(a)))
    outer = parts._hull(pts)
    holes = []
    if m.ss_window:
        holes += arm_windows(m, al, w2, hub)
    # orelha plana com furo (mola de retorno) no plano do braço
    tabs = arm_tabs(m, al, w2, r)
    for tb in tabs:
        if tb['style'] == 'EAR':
            cx, cy, sz = tb['x'], tb['y'], tb['size']
            ear = [(cx + sz * math.cos(2 * math.pi * k / 20), cy + sz * math.sin(2 * math.pi * k / 20)) for k in range(20)]
            outer = parts._hull(outer + ear + [(cx, cy - tb['side'] * w2 * 0.9)])
            holes.append([(cx + sz * 0.4 * math.cos(2 * math.pi * k / 16), cy + sz * 0.4 * math.sin(2 * math.pi * k / 16))
                          for k in range(16)])
    Rz = Matrix.Rotation(m.ss_arm_angle, 4, 'Z')
    if not append_custom_mesh(bm, getattr(m, "ss_arm_custom", None), Matrix.Translation((0, 0, za)) @ Rz):
        parts._extrude(bm, outer, holes, za - t / 2.0, za + t / 2.0, Rz)
    leg_z = {}
    # garra: dois dedos na ponta, voltados para o trambulador (−Z)
    if m.ss_claw:
        g2, fw, fl = m.ss_claw_gap / 2.0, max(m.ss_claw_w, 1e-4), max(m.ss_claw_len, 1e-4)
        for sg in (1, -1):
            y = sg * (g2 + fw / 2.0)
            sq = [(al - fw / 2, y - fw / 2), (al + fw / 2, y - fw / 2), (al + fw / 2, y + fw / 2),
                  (al - fw / 2, y + fw / 2)]
            parts._extrude(bm, sq, (), za - t / 2.0 - fl, za - t / 2.0 + 1e-5, Rz)
    # mola de retorno
    if m.ss_spring:
        rr, wr, turns = max(m.ss_spring_r, r * 1.2), max(m.ss_spring_wire, 1e-4), max(m.ss_spring_turns, 0.5)
        z0 = m.ss_spring_pos
        pitch = wr * (1.0 + max(getattr(m, "ss_spring_gap", 1.3), 0.0)) * 1.02
        N = int(turns * 24)
        leg = max(m.ss_spring_leg, 1.0)
        z1 = z0 + pitch * turns
        st = [tb for tb in tabs if tb['kind'] == 'SPRING']
        near_arm_first = abs(z0 - za) <= abs(z1 - za)
        if st:
            tb = st[0]
            ang_tab = m.ss_arm_angle + math.atan2(tb['y'], tb['x'])
            len_tab = (math.hypot(tb['x'], tb['y']) - (wr * 0.6 if tb['style'] == 'WIN' else 0.0)) / rr
        else:
            ang_tab = m.ss_arm_angle + math.pi / 2
            len_tab = leg
        # duas pernas que abraçam a orelha (tesoura); 'Abertura das pernas' abre uma para cada lado
        half = m.ss_spring_open / 2.0
        if st:
            off = (tb['size'] / 2.0 if tb['style'] == 'WIN' else t_half(m)) + wr * 0.6
            reach = math.hypot(tb['x'], tb['y']) + (tb['size'] * 0.35 if tb['style'] == 'WIN' else tb['size'] * 0.5)
        else:
            off = wr * 1.5
            reach = 0.0
        L = max(leg * rr, reach) - rr * math.cos(math.asin(min(off / rr, 0.95)))
        if near_arm_first:
            pts3, z1 = torsion_path(rr, z0, pitch, turns, ang_tab, ang_tab - half, L, ang_tab, ang_tab + half, L, off)
        else:
            pts3, z1 = torsion_path(rr, z0, pitch, turns, ang_tab, ang_tab + half, L, ang_tab, ang_tab - half, L, off)
        leg_z['SPRING'] = (z1 if near_arm_first else z0, wr)          # a perna mais longe do braço
        _tube_along(bm, pts3, wr / 2.0, 10)
    # linguetas dobradas (na borda ou na ponta da janela), altas o bastante para a perna da mola
    for tb in tabs:
        if tb['style'] not in ('BENT', 'WIN'):
            continue
        zdir = tb['zdir']
        face = za + zdir * t / 2
        hh = tb['h']
        if hh <= 0:
            hh = tb['size'] * 1.3
            if tb['kind'] in leg_z:
                zl, wr_ = leg_z[tb['kind']]
                if (zl - face) * zdir > 0:
                    hh = abs(zl - face) + wr_ * 1.5
        if tb['style'] == 'WIN':
            sz = tb['size']
            sq = [(tb['x0'], -sz / 2), (tb['x1'], -sz / 2), (tb['x1'], sz / 2), (tb['x0'], sz / 2)]
            z0_, z1_ = (za - t / 2, face + hh) if zdir > 0 else (face - hh, za + t / 2)
        else:
            cx, cy, sz = tb['x'], tb['y'], tb['size']
            sq = [(cx - sz / 2, cy - t / 2), (cx + sz / 2, cy - t / 2), (cx + sz / 2, cy + t / 2), (cx - sz / 2, cy + t / 2)]
            z0_, z1_ = (face - 1e-5, face + hh) if zdir > 0 else (face - hh, face + 1e-5)
        parts._extrude(bm, sq, (), z0_, z1_, Rz)
    # alavanca do pedal na ponta estriada (com a pedaleira)
    if getattr(m, "ss_lever", False):
        lw = max(m.ss_lever_w, 1e-4)
        ll = max(m.ss_lever_len, lw)
        zl = L - sl / 2.0 if sl > 0 else L - lw
        lt = lw * 0.45
        hubl = (m.ss_spl_r or r * 1.05) * 1.8
        pts = []
        for k in range(24):
            a = 2 * math.pi * k / 24
            pts.append((hubl * math.cos(a), hubl * math.sin(a)))
            pts.append((ll + lw / 2 * math.cos(a), lw / 2 * math.sin(a)))
        # giro em volta do eixo e inclinação para fora do plano (em volta do Y da alavanca)
        Rl = Matrix.Translation((0, 0, zl)) @ Matrix.Rotation(m.ss_lever_angle, 4, 'Z') @ \
            Matrix.Rotation(-m.ss_lever_tilt, 4, 'Y')
        parts._extrude(bm, parts._hull(pts), (), -lt / 2.0, lt / 2.0, Rl)
        pl = max(m.ss_peg_len, 1e-3)
        sgp = 1.0 if m.ss_peg_side == 'OUT' else -1.0
        res = bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=lw * 0.42, radius2=lw * 0.42, depth=pl)
        bmesh.ops.transform(bm, verts=res["verts"],
                            matrix=Rl @ Matrix.Translation((ll, 0.0, sgp * (lt / 2.0 + pl / 2.0))))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)   # solda as tampas das extrusões
    parts._finish(bm, mesh, 30.0)


def torsion_path(rr, z0, pitch, turns_min, a_start, d_start, L_start, a_end, d_end, L_end, off=0.0):
    """Mola de torção com duas pernas retas. A espira começa no ângulo a_start (altura z0) e termina em
    a_end (o número de voltas é ajustado para isso). Cada perna sai da espira na direção d_* com comprimento
    L_*; off afasta as pernas para os lados (para abraçar uma orelha). Devolve (pontos, z final)."""
    eps = math.asin(min(max(off / max(rr, 1e-9), 0.0), 0.95))
    a0, a1 = a_start - eps, a_end + eps
    turns = turns_min + (((a1 - (a0 + 2 * math.pi * turns_min)) % (2 * math.pi)) / (2 * math.pi))
    z1 = z0 + pitch * turns
    N = int(turns * 36) + 2

    def U(a):
        return Vector((math.cos(a), math.sin(a), 0.0))
    S = U(a0) * rr + Vector((0, 0, z0))
    E = U(a1) * rr + Vector((0, 0, z1))
    pts = [S + U(d_start) * L_start]
    for k in range(N + 1):
        a = a0 + 2 * math.pi * turns * k / N
        pts.append(U(a) * rr + Vector((0, 0, z0 + pitch * turns * k / N)))
    pts.append(E + U(d_end) * L_end)
    return pts, z1


def _claw_spring_wire(m):
    return m.sc_spring_wire if m.sc_spring_wire > 0 else max(max(m.sc_t, 1e-4) * 0.3, 0.0005)


def claw_lift_auto(m):
    wr = _claw_spring_wire(m)
    pitch = wr * (1.0 + max(m.sc_spring_gap, 0.0)) * 1.02
    return pitch * (max(m.sc_spring_turns, 0.5) + 1.0) + wr * 2.6


def claw_dims(m):
    """Medidas da garra (placa em forma de gancho). Origem = pino da garra; +X = para a ponta do braço."""
    t = max(m.sc_t, 1e-4)
    pr = max(m.sc_pivot_r, 1e-5)
    ri = m.sc_jaw_r if m.sc_jaw_r > 0 else 0.0025 * 1.15 + 0.0004
    band = m.sc_jaw_band if m.sc_jaw_band > 0 else max(ri * 0.75, t, 0.002)
    ro = ri + band
    rb = m.sc_body_r if m.sc_body_r > 0 else max(pr * 2.2, pr + 0.0025)
    xj = m.sc_reach if m.sc_reach > 0 else rb + ro * 0.8 + 0.0015
    lift = m.sc_lift if m.sc_lift > 0 else (claw_lift_auto(m) if m.sc_springs else 0.0008)
    return dict(t=t, pr=pr, ri=ri, band=band, ro=ro, rb=rb, xj=xj, lift=lift)


def claw_pin_target(m):
    """Centro da boca da garra (X, Y locais): onde fica o pino do trambulador."""
    return claw_dims(m)['xj'], 0.0


def claw_outline(m, d=None):
    """Contorno da garra (placa grossa em C, como a peça original): corpo que vai do pino da garra até a boca;
    a boca tem o fundo redondo e abre para a frente (+X); a mandíbula curta fica de um lado e a comprida, com
    a ponta virada para dentro, do outro. O pino do trambulador fica no centro da boca. Anti-horário."""
    d = d or claw_dims(m)
    ri, b, rb, xj = d['ri'], d['band'], d['rb'], d['xj']
    T = ri + b
    xu = m.sc_upper_len if m.sc_upper_len > 0 else ri * 0.7
    xl = m.sc_lower_len if m.sc_lower_len > 0 else ri * 1.9
    th = m.sc_tip_h if m.sc_tip_h > 0 else ri * 0.7
    tw = b * 0.9
    n = 24
    # coordenadas com o centro da boca em (0, 0); depois desloca para o pino da garra ficar na origem
    pts = [(-xj, -rb), (-ri * 0.7, -T), (xl, -T), (xl + tw, -T + b * 0.45),            # embaixo, até a ponta
           (xl + tw * 0.55, -ri + th), (xl - tw * 0.15, -ri + th * 0.85),              # ponta virada para dentro
           (xl - tw * 0.9, -ri)]
    for k in range(n + 1):                                                             # fundo redondo da boca
        a = -math.pi / 2 - math.pi * k / n
        pts.append((ri * math.cos(a), ri * math.sin(a)))
    pts += [(xu, ri), (xu + b * 0.35, (ri + T) / 2), (xu, T)]                          # mandíbula curta
    for k in range(n + 1):                                                             # corpo redondo no pino
        a = math.pi / 2 + math.pi * k / n
        pts.append((-xj + rb * math.cos(a), rb * math.sin(a)))
    pts = [(x + xj, y) for x, y in pts]
    if m.sc_jaw_dir == 'POS':
        pts = [(x, -y) for x, y in pts]
    pts = _dedup(pts)
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
               for i in range(len(pts)))
    return pts if area > 0 else list(reversed(pts))


def append_custom_mesh(bm, obj, matrix=None):
    """Junta a malha de um objeto do usuário (coordenadas locais dele, com a escala do objeto)."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return False
    old = set(bm.verts)
    bm.from_mesh(obj.data)
    new = [v for v in bm.verts if v not in old]
    S = Matrix.Diagonal(obj.scale.to_4d())
    M = (matrix @ S) if matrix is not None else S
    for v in new:
        v.co = M @ v.co
    return True


def _keyed_hole(m, pr, n=32):
    hole = []
    for k in range(n):
        a = 2 * math.pi * k / n
        dd = (a + math.pi) % (2 * math.pi) - math.pi
        rr = pr * 1.45 if (m.sc_key and abs(dd) < math.radians(18)) else pr
        hole.append((rr * math.cos(a), rr * math.sin(a)))
    return hole


def claw_spring_path(m, d=None):
    """Mola de retorno da garra, enrolada no pino entre o braço (−Z) e a garra. Perna 1 vai até a orelha do
    braço; perna 2 (aberta de 'Abertura das pernas') sobe e engancha na borda da garra."""
    d = d or claw_dims(m)
    t, pr, rb, lift = d['t'], d['pr'], d['rb'], d['lift']
    wr = _claw_spring_wire(m)
    sr = m.sc_spring_r if m.sc_spring_r > 0 else max(pr * 1.6, pr + wr * 1.2)
    pitch = wr * (1.0 + max(m.sc_spring_gap, 0.0)) * 1.02
    z0 = -t / 2 - lift + wr * 0.8
    a1 = m.sc_spring_ang
    a2 = a1 + m.sc_spring_open
    L1 = (m.sc_spring_leg if m.sc_spring_leg > 0 else max(sr * 2.5, 0.008)) - sr
    L2 = (m.sc_spring_leg2 if m.sc_spring_leg2 > 0 else rb + wr * 1.5) - sr
    pts, z1 = torsion_path(sr, z0, pitch, max(m.sc_spring_turns, 0.5), a1, a1, max(L1, wr), a2, a2, max(L2, wr))
    end = pts[-1]
    pts.append(Vector((end.x, end.y, t * 0.25)))       # sobe pela borda da garra
    return pts, wr, z0, z1


def build_shift_claw(mesh, m):
    """Garra de seleção: placa grossa em forma de garra (como a peça original), girando num pino na ponta do
    braço, com a mola de retorno entre o braço e a garra."""
    import bmesh
    from . import parts
    bm = bmesh.new()
    d = claw_dims(m)
    t, pr, lift = d['t'], d['pr'], d['lift']
    if not append_custom_mesh(bm, getattr(m, "sc_custom", None)):
        outline = claw_outline(m, d)
        parts._extrude(bm, outline, [_keyed_hole(m, pr)], -t / 2, t / 2)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-8)
    old = set(bm.verts)
    if m.sc_springs:
        path, wr, z0, z1 = claw_spring_path(m, d)
        _tube_along(bm, path, wr / 2.0, 8)
    # pino: da garra até atravessar o braço
    zp0, zp1 = -t / 2 - lift - 0.0035, t / 2 + 0.0008
    parts._cyl(bm, pr * 0.95, zp1 - zp0, Vector((0, 0, (zp0 + zp1) / 2)), 'Z', 16)
    parts._finish(bm, mesh, 35.0)


def stopper_tab_local(m):
    W = max(m.st_w, 1e-4)
    tl = max(m.st_tab_len, 1e-3)
    sd = 1.0 if m.st_tab_side == 'POS' else -1.0
    return Vector((m.st_len * m.st_tab_pos, sd * (W / 2 + tl), 0.0))


def build_stopper(mesh, m):
    """Alavanca limitadora: pivô na origem (furo), braço para +X até o rolete (eixo Z), orelha da mola
    (posição e lado ajustáveis), bucha no meio opcional, braço que pode afinar até o rolete."""
    import bmesh
    from . import parts
    bm = bmesh.new()
    L, W, t = max(m.st_len, 1e-3), max(m.st_w, 1e-4), max(m.st_t, 1e-4)
    bo = max(m.st_boss_r, m.st_hole_r * 1.3)
    we = W / 2 * (1.0 - m.st_taper)
    pts = []
    for k in range(24):
        a = 2 * math.pi * k / 24
        pts.append((bo * math.cos(a), bo * math.sin(a)))
        pts.append((L + max(we, m.st_roll_r * 0.6) * math.cos(a), max(we, m.st_roll_r * 0.6) * math.sin(a)))
    tab = stopper_tab_local(m) if m.st_tab else None
    if tab is not None:
        for k in range(12):
            a = 2 * math.pi * k / 12
            pts.append((tab.x + W * 0.3 * math.cos(a), tab.y + W * 0.3 * math.sin(a)))
    outer = parts._hull(pts)
    holes = [[(m.st_hole_r * math.cos(2 * math.pi * k / 20), m.st_hole_r * math.sin(2 * math.pi * k / 20))
              for k in range(20)]]
    if tab is not None:
        hr = m.st_tab_hole_r if m.st_tab_hole_r > 0 else W * 0.12
        holes.append([(tab.x + hr * math.cos(2 * math.pi * k / 12), tab.y + hr * math.sin(2 * math.pi * k / 12))
                      for k in range(12)])
    parts._extrude(bm, outer, holes, -t / 2, t / 2)
    if m.st_mid_boss:
        br = m.st_mid_boss_r if m.st_mid_boss_r > 0 else W * 0.38
        parts._cyl(bm, br, t * 1.8, Vector((L * m.st_mid_pos, 0, -t * 0.1)), 'Z', 24)
    rw = max(m.st_roll_w, 1e-4)
    parts._cyl(bm, max(m.st_roll_r, 1e-4), rw, Vector((L, 0, t / 2 + rw / 2)), 'Z', 32)
    parts._cyl(bm, max(m.st_roll_r * 0.45, 1e-4), rw + t * 1.5, Vector((L, 0, (rw + t * 1.5) / 2 - t / 2)), 'Z', 12)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-8)
    parts._finish(bm, mesh, 35.0)


def stopper_roller_local(m):
    return Vector((m.st_len, 0.0, m.st_t / 2 + m.st_roll_w / 2))


def detent_angle(drum_rest_w, q_drum, stop_rest_w, m_drum, m_stop, a_prev=0.0):
    """Giro da alavanca limitadora para o rolete encostar na estrela (o tambor girado q_drum)."""
    Di = drum_rest_w.inverted()
    piv = Di @ stop_rest_w.translation
    roll0 = Di @ (stop_rest_w @ stopper_roller_local(m_stop))
    ax = (Di.to_3x3() @ (stop_rest_w.to_3x3() @ Vector((0, 0, 1)))).normalized()
    sc = (drum_rest_w.to_scale().x or 1.0)
    rr = m_stop.st_roll_r * (stop_rest_w.to_scale().x or 1.0) / sc

    def f(a):
        c = piv + Matrix.Rotation(a, 3, ax) @ (roll0 - piv)
        r = math.hypot(c.x, c.y)
        th = math.atan2(c.y, c.x) - q_drum
        return r - (star_radius(m_drum, th) + rr)
    step = math.radians(0.5)
    f0 = f(a_prev)
    if abs(f0) < 1e-9:
        return a_prev
    # procura a raiz mais perto do ângulo anterior
    for k in range(1, 240):
        for sgn in (1, -1):
            a = a_prev + sgn * k * step
            fa = f(a)
            fb = f(a - sgn * step)
            if fa == 0 or (fa > 0) != (fb > 0):
                lo, hi = a - sgn * step, a
                for _ in range(40):
                    mid = (lo + hi) / 2
                    if (f(mid) > 0) == (f(lo) > 0):
                        lo = mid
                    else:
                        hi = mid
                return (lo + hi) / 2
    return a_prev


# ------------------------------------------------------------------ pedal comandando o trambulador

_pedal_cache = {}


def _pedal_fc(ss):
    ad = ss.animation_data
    if ad and ad.action:
        return ad.action.fcurves.find("mech.ss_pedal")
    return None


def pedal_value(ss, frame):
    fc = _pedal_fc(ss)
    v = fc.evaluate(frame) if fc is not None else ss.mech.ss_pedal
    return max(-1.0, min(1.0, v))


def pedal_drum_position(drum, ss, frame, scene=None):
    """Catraca: cada pisada completa (pedal em ±1) passa uma posição; na volta o tambor fica. No meio da
    pisada o tambor gira junto com o pedal. Começa na 'Posição' parada do trambulador."""
    m = drum.mech
    n = max(2, m.dr_positions)
    fc = _pedal_fc(ss)
    start = int(round(min(max(m.dr_pos, 0), n - 1)))
    if fc is None:
        v = pedal_value(ss, frame)
        return start + _partial(v, start, n, 0)
    fs = (scene or bpy.context.scene).frame_start
    sig = (tuple((round(k.co[0], 4), round(k.co[1], 6)) for k in fc.keyframe_points), start, n, fs)
    c = _pedal_cache.get(ss.name)
    if c is None or c["sig"] != sig:
        c = dict(sig=sig, states=[(start, 0)])     # estado no quadro fs: (posição, trava)
        _pedal_cache[ss.name] = c
    st = c["states"]
    f_int = int(math.floor(frame))
    while fs + len(st) - 1 < f_int:
        f = fs + len(st)
        pos, latch = st[-1]
        v = fc.evaluate(f)
        if latch == 1 and v < 0.2:
            latch = 0
        if latch == -1 and v > -0.2:
            latch = 0
        if latch == 0 and v >= 0.999:
            pos = min(pos + 1, n - 1)
            latch = 1
        elif latch == 0 and v <= -0.999:
            pos = max(pos - 1, 0)
            latch = -1
        st.append((pos, latch))
    if f_int < fs:
        pos, latch = start, 0
    else:
        pos, latch = st[f_int - fs]
    v = fc.evaluate(frame)
    return pos + _partial(v, pos, n, latch)


def _partial(v, pos, n, latch):
    if latch != 0:
        return 0.0
    if v > 0 and pos >= n - 1:
        return 0.0
    if v < 0 and pos <= 0:
        return 0.0
    return max(-0.999, min(0.999, v))


def shift_shaft_angle(drum, ss, frame, q_drum):
    """Giro do eixo de câmbio durante a troca: vai até o curso e volta quando o tambor muda de posição.
    O sentido segue o sentido da troca (subir ou descer marcha)."""
    m = drum.mech
    if getattr(m, "dr_drive", 'POS') == 'PEDAL' and m.dr_pedal == ss:
        a = pedal_value(ss, frame) * ss.mech.ss_stroke
        return -a if ss.mech.ss_invert else a
    p = drum_position(m, q_drum)
    f = p - math.floor(p)
    if f < 1e-6:
        return 0.0
    sgn = 1.0
    try:
        ad = drum.animation_data
        fc = ad.action.fcurves.find("mech.dr_pos") if ad and ad.action else None
        if fc is not None:
            sgn = 1.0 if fc.evaluate(frame) >= fc.evaluate(frame - 1) else -1.0
    except Exception:
        pass
    if ss.mech.ss_invert:
        sgn = -sgn
    return sgn * ss.mech.ss_stroke * math.sin(math.pi * f)
