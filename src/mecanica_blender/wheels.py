"""Pneus e aros (carro e moto). Tudo em metros; eixo de giro = Z local, centro da roda na origem.

Pneu: seção de verdade (largura, perfil = altura/largura, diâmetro do aro), ombro quadrado (carro) ou
banda redonda (moto), parede com espessura e sulcos desenhados afundando a banda de rodagem.
Aro: perfil com flange, assento do talão e canal; raios de liga (retos/curvos/em Y), raiado de arame ou
disco; cubo com furação; tambor de freio (com aletas) e disco de freio para motos.
"""
import math

from mathutils import Matrix, Vector

INCH = 0.0254

# (rótulo, tipo, largura mm, perfil %, aro pol.)
TIRE_PRESETS = {
    'M275_18': ("2.75-18 (moto, diagonal)", 'MOTO', 69.85, 100, 18),
    'M80_100_18': ("80/100-18 (moto 125–160, dianteiro)", 'MOTO', 80, 100, 18),
    'M90_90_18': ("90/90-18 (moto 125–160, traseiro)", 'MOTO', 90, 90, 18),
    'M100_80_18': ("100/80-18 (moto, traseiro)", 'MOTO', 100, 80, 18),
    'M110_80_17': ("110/80-17 (moto)", 'MOTO', 110, 80, 17),
    'M120_70_17': ("120/70 R17 (moto esportiva, dianteiro)", 'MOTO', 120, 70, 17),
    'M140_70_17': ("140/70-17 (moto, traseiro)", 'MOTO', 140, 70, 17),
    'M180_55_17': ("180/55 R17 (moto esportiva, traseiro)", 'MOTO', 180, 55, 17),
    'C175_70_13': ("175/70 R13 (carro)", 'CAR', 175, 70, 13),
    'C185_65_15': ("185/65 R15 (carro)", 'CAR', 185, 65, 15),
    'C205_55_16': ("205/55 R16 (carro)", 'CAR', 205, 55, 16),
    'C225_45_17': ("225/45 R17 (carro)", 'CAR', 225, 45, 17),
    'C245_40_18': ("245/40 R18 (carro esportivo)", 'CAR', 245, 40, 18),
    'C265_70_16': ("265/70 R16 (caminhonete/SUV)", 'CAR', 265, 70, 16),
}
TIRE_PRESET_ITEMS = [('CUSTOM', "Personalizado", "Medidas digitadas")] + \
    [(k, v[0], "%s: largura %d mm, perfil %d%%, aro %d\"" % ((("Moto" if v[1] == 'MOTO' else "Carro"),) + v[2:]))
     for k, v in TIRE_PRESETS.items()]

TREAD_ITEMS = [
    ('NONE', "Liso (slick)", "Sem sulcos"),
    ('CIRC', "Sulcos circulares", "Canais em volta do pneu"),
    ('BLOCK', "Blocos", "Canais em volta + canais de lado (pneu de rua)"),
    ('DIRECTIONAL', "Direcional (em V)", "Sulcos em V que escoam a água para fora"),
    ('MOTO_SPORT', "Moto esportivo", "Sulcos inclinados alternados nos lados (pneu de moto de rua)"),
    ('MOTO_TRAIL', "Moto misto (trail)", "Blocos grandes alternados, uso misto"),
    ('OFFROAD', "Cravos (off-road)", "Cravos altos separados (trilha/lama)"),
]


def tire_dims(m):
    W = max(m.ty_width, 1e-3)
    H = W * max(m.ty_aspect, 1.0) / 100.0
    Rb = max(m.ty_rim_d, 1e-3) / 2.0
    return W, H, Rb


def outer_radius(m):
    if m.gen_kind == 'TIRE':
        W, H, Rb = tire_dims(m)
        return Rb + H
    return m.rm_d / 2.0 + m.rm_flange_h


# ------------------------------------------------------------------ pneu

def _tire_outer_curve(m, n_side=18, n_crown=64):
    """Contorno de fora (r, z) do talão de trás até o talão da frente, e de quais pontos são da banda."""
    W, H, Rb = tire_dims(m)
    moto = m.ty_kind == 'MOTO'
    bw = (m.ty_bead_w if m.ty_bead_w > 0 else W * (0.62 if moto else 0.75)) / 2.0
    hc = H * (0.42 if moto else 0.45)          # altura da largura máxima
    top = H - hc
    n = 2.2 + 3.8 * (1.0 - min(max(m.ty_crown, 0.0), 1.0))   # superelipse: 2.2 redondo, 6 quadrado
    pts, tread = [], []
    # costado de trás: do talão (−bw) até a largura máxima (−W/2)
    for k in range(n_side + 1):
        s = k / n_side
        z = -(bw + (W / 2.0 - bw) * math.sin(s * math.pi / 2) ** 0.8)
        r = Rb + hc * (1 - math.cos(s * math.pi / 2))
        pts.append((r, z))
        tread.append(False)
    # banda e ombros: metade de cima da superelipse, de −W/2 até +W/2
    tw = (m.ty_tread_w if m.ty_tread_w > 0 else W * (0.95 if moto else 0.84)) / 2.0
    for k in range(1, n_crown):
        t = math.pi - math.pi * k / n_crown
        c, s_ = math.cos(t), math.sin(t)
        z = (W / 2.0) * math.copysign(abs(c) ** (2.0 / n), c)
        r = Rb + hc + top * abs(s_) ** (2.0 / n)
        pts.append((r, z))
        tread.append(abs(z) <= tw + 1e-9 and r > Rb + hc + top * 0.25)
    # costado da frente
    for k in range(n_side, -1, -1):
        s = k / n_side
        z = bw + (W / 2.0 - bw) * math.sin(s * math.pi / 2) ** 0.8
        r = Rb + hc * (1 - math.cos(s * math.pi / 2))
        pts.append((r, z))
        tread.append(False)
    return pts, tread, tw


def _offset_inward(pts, d):
    """Desloca a curva aberta para dentro (lado do centro da seção)."""
    out = []
    n = len(pts)
    for i in range(n):
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, n - 1)]
        tr, tz = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tr, tz) or 1.0
        # normal para dentro (tangente girada 90°): (−tz, tr)
        r, z = pts[i]
        out.append((r + d * (-tz / L), z + d * (tr / L)))
    return out


def groove_mask(m, theta, z, half):
    """1 = sulco (banda afundada) no ponto (θ, z) da banda de rodagem."""
    pat = m.ty_pattern
    if pat == 'NONE' or half <= 0:
        return 0.0
    u = z / half                                  # −1..1 através da banda
    au = abs(u)
    npitch = max(1, m.ty_pitches)
    ph = theta * npitch / (2 * math.pi)
    gw = m.ty_groove_w / half                     # largura do canal em relação à meia banda
    lw = min(max(m.ty_lat_w, 0.02), 0.9)
    sweep = m.ty_sweep

    def circ():
        nc = max(0, m.ty_grooves)
        if nc == 0:
            return False
        for k in range(nc):
            zc = -1.0 + 2.0 * (k + 1) / (nc + 1)
            zc *= 0.8
            if abs(u - zc) < gw / 2.0:
                return True
        return False

    if pat == 'CIRC':
        return 1.0 if circ() else 0.0
    if pat == 'BLOCK':
        if circ():
            return 1.0
        f = (ph + 0.5 * (int(au * max(1, m.ty_grooves + 1)) % 2)) % 1.0
        return 1.0 if f < lw and au > 0.05 else 0.0
    if pat == 'DIRECTIONAL':
        if circ() and m.ty_grooves:
            return 1.0
        f = (ph - au * sweep) % 1.0
        return 1.0 if f < lw and 0.12 < au < 0.98 else 0.0
    if pat == 'MOTO_SPORT':
        k = int(math.floor(ph))
        side = 1 if k % 2 == 0 else -1
        if u * side < 0.12 or au > 0.92:
            return 0.0
        f = (ph - au * sweep) % 1.0
        return 1.0 if f < lw * 0.6 else 0.0
    if pat == 'MOTO_TRAIL':
        k = int(math.floor(ph * 2))
        f = (ph * 2) % 1.0
        stag = 0.5 if k % 2 else 0.0
        row = int(math.floor((u + 1.0) / 2.0 * 3 + stag))
        inside = 0.15 < f < 0.85 and ((row + k) % 2 == 0)
        return 0.0 if inside else 1.0
    if pat == 'OFFROAD':
        k = int(math.floor(ph))
        f = ph % 1.0
        rows = 3
        stag = 0.5 if k % 2 else 0.0
        v = (u + 1.0) / 2.0 * rows + stag
        fv = v % 1.0
        knob = f < 0.55 and 0.15 < fv < 0.85
        return 0.0 if knob else 1.0
    return 0.0


def build_tire(mesh, m):
    import bmesh
    from . import parts
    W, H, Rb = tire_dims(m)
    pts, tread, tw = _tire_outer_curve(m, 16, max(24, int(m.ty_quality_x)))
    wall = max(min(m.ty_wall, H * 0.4), 1e-4)
    inner = _offset_inward(pts, wall)
    depth = min(max(m.ty_depth, 0.0), wall * 0.85)
    # tampa do talão: a curva de dentro volta pelo talão (fechando o anel)
    prof = [(r, z, tr) for (r, z), tr in zip(pts, tread)]
    prof += [(r, z, False) for (r, z) in reversed(inner)]
    segs = max(48, int(m.ty_quality))
    bm = bmesh.new()
    rings = []
    for (r, z, tr) in prof:
        ring = []
        for i in range(segs):
            th = 2 * math.pi * i / segs
            rr = r
            if tr and depth > 0:
                rr = r - depth * groove_mask(m, th, z, tw)
            ring.append(bm.verts.new((rr * math.cos(th), rr * math.sin(th), z)))
        rings.append(ring)
    n = len(rings)
    for a in range(n):
        ra, rb = rings[a], rings[(a + 1) % n]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((ra[i], ra[j], rb[j], rb[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    parts._finish(bm, mesh, 40.0)


# ------------------------------------------------------------------ aro

def rim_profile(m):
    """Perfil fechado (r, z) do aro (flanges, assentos do talão e canal central)."""
    Rs = m.rm_d / 2.0
    w = max(m.rm_w, 1e-3)
    fh = max(m.rm_flange_h, 0.0)
    t = max(m.rm_thick, 1e-4)
    dd = max(m.rm_well, 0.0)
    h = w / 2.0
    seat = w * 0.16
    outer = [(Rs + fh, -h), (Rs + fh * 0.35, -h + t * 0.8), (Rs, -h + t * 1.3), (Rs, -h + seat),
             (Rs - dd, -h + seat + dd * 0.9), (Rs - dd, h - seat - dd * 0.9), (Rs, h - seat), (Rs, h - t * 1.3),
             (Rs + fh * 0.35, h - t * 0.8), (Rs + fh, h)]
    inner = [(Rs + fh - t * 0.3, h - t), (Rs - t, h - t * 1.4), (Rs - t, h - seat + t * 0.3),
             (Rs - dd - t, h - seat - dd * 0.9 + t * 0.3), (Rs - dd - t, -h + seat + dd * 0.9 - t * 0.3),
             (Rs - t, -h + seat - t * 0.3), (Rs - t, -h + t * 1.4), (Rs + fh - t * 0.3, -h + t)]
    return outer + inner, Rs - dd - t


def _lathe_closed(bm, prof, segs):
    rings = [[bm.verts.new((r * math.cos(2 * math.pi * i / segs), r * math.sin(2 * math.pi * i / segs), z))
              for i in range(segs)] for r, z in prof]
    n = len(rings)
    for a in range(n):
        ra, rb = rings[a], rings[(a + 1) % n]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((ra[i], ra[j], rb[j], rb[i]))


def _ring_holes(n, pos, r, phase=0.0, seg=20):
    return [[(pos * math.cos(phase + 2 * math.pi * k / n) + r * math.cos(2 * math.pi * j / seg),
              pos * math.sin(phase + 2 * math.pi * k / n) + r * math.sin(2 * math.pi * j / seg)) for j in range(seg)]
            for k in range(n)]


def _circle(r, n=64):
    return [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def build_rim(mesh, m):
    import bmesh
    from . import parts
    from .shift import _tube_along
    bm = bmesh.new()
    prof, r_in = rim_profile(m)
    _lathe_closed(bm, prof, max(48, int(m.rm_quality)))
    moto = m.rm_kind == 'MOTO'
    hub_r = max(m.rm_hub_r, 1e-3)
    hub_w = max(m.rm_hub_w, 1e-3)
    zc = m.rm_offset                               # plano dos raios / face do cubo
    st = m.rm_style
    # cubo
    holes = []
    if m.rm_lugs > 0 and not moto:
        holes = _ring_holes(m.rm_lugs, m.rm_pcd / 2.0, m.rm_lug_r)
    bore = _circle(max(m.rm_bore, 1e-4), 40) if m.rm_bore > 0 else None
    from . import gears
    if moto:
        gears._layered_solid(bm, _circle(hub_r, 48), bore, hub_w, z_center=0.0)
    else:
        gears._layered_solid(bm, _circle(hub_r, 64), bore, hub_w, holes=holes, z_center=zc)
    # raios
    n = max(1, m.rm_spokes)
    if st == 'CAST':
        sw, stt = max(m.rm_spoke_w, 1e-4), max(m.rm_spoke_t, 1e-4)
        r0, r1 = hub_r * 0.92, r_in * 1.02
        curve = m.rm_spoke_curve
        arms = [0.0] if not m.rm_split else [-1.0, 1.0]
        for k in range(n):
            a0 = 2 * math.pi * k / n
            for sp in arms:
                left, right = [], []
                N = 10
                for i in range(N + 1):
                    s = i / N
                    rr = r0 + (r1 - r0) * s
                    w = sw * (1.0 - 0.35 * s) if not m.rm_split else sw * 0.6
                    split = sp * (sw * 0.55) * (0.2 + 0.8 * s * s) if m.rm_split else 0.0
                    a = a0 + curve * s * s + (split / max(rr, 1e-6))
                    da = (w / 2.0) / max(rr, 1e-6)
                    left.append((rr * math.cos(a - da), rr * math.sin(a - da)))
                    right.append((rr * math.cos(a + da), rr * math.sin(a + da)))
                outline = left + list(reversed(right))
                parts._extrude(bm, outline, (), zc - stt / 2.0, zc + stt / 2.0)
    elif st == 'DISC':
        holes = _ring_holes(n, (hub_r + r_in) / 2.0, min((r_in - hub_r) * 0.28, math.pi * (hub_r + r_in) / 2 / n * 0.4),
                            math.pi / n)
        gears._layered_solid(bm, _circle(r_in * 1.01, 96), _circle(hub_r * 0.95, 64), max(m.rm_spoke_t, 1e-4),
                             holes=holes, z_center=zc)
    else:  # WIRE: raiado
        fl_r = hub_r * 1.45
        fz = hub_w * 0.42
        for sg in (-1, 1):
            parts._cyl(bm, fl_r, max(hub_w * 0.06, 0.0015), Vector((0, 0, sg * fz)), 'Z', 40)
        cross = max(0, m.rm_cross)
        half = max(1, n // 2)
        for k in range(n):
            sg = 1 if k % 2 == 0 else -1
            a = 2 * math.pi * k / n
            lead = 1 if (k // 2) % 2 == 0 else -1
            a_rim = a + lead * cross * 2 * math.pi / half
            P0 = Vector((fl_r * 0.88 * math.cos(a), fl_r * 0.88 * math.sin(a), sg * fz))
            P1 = Vector((r_in * 1.01 * math.cos(a_rim), r_in * 1.01 * math.sin(a_rim), sg * m.rm_w * 0.08))
            _tube_along(bm, [P0, P1], max(m.rm_spoke_w, 1e-4) / 2.0, 6)
    # freio a tambor (moto): tambor com aletas num lado do cubo
    if m.rm_drum:
        sd = 1.0 if m.rm_drum_side == 'POS' else -1.0
        dr, dw = max(m.rm_drum_r, hub_r * 1.05), max(m.rm_drum_w, 1e-3)
        zd = sd * (hub_w / 2.0 - dw / 2.0)
        parts._cyl(bm, dr, dw, Vector((0, 0, zd)), 'Z', 64)
        nf = max(0, m.rm_drum_fins)
        for f in range(nf):
            z = zd - dw / 2.0 + dw * (f + 0.5) / nf
            parts._cyl(bm, dr * 1.07, dw / max(nf, 1) * 0.35, Vector((0, 0, z)), 'Z', 64)
    # disco de freio
    if m.rm_disc:
        sd = 1.0 if m.rm_disc_side == 'POS' else -1.0
        dt = max(m.rm_disc_t, 1e-4)
        z = sd * (hub_w / 2.0 + dt / 2.0 + 0.001)
        R = max(m.rm_disc_r, hub_r * 1.5)
        inner_r = max(hub_r * 1.1, R * 0.55)
        hn = max(0, m.rm_disc_holes)
        holes = _ring_holes(hn, (inner_r + R) / 2.0, (R - inner_r) * 0.09) if hn else []
        gears._layered_solid(bm, _circle(R, 96), _circle(inner_r, 64), dt, holes=holes, z_center=z)
        # suporte do disco (estrela) até o cubo
        for k in range(5):
            a = 2 * math.pi * k / 5
            w = hub_r * 0.35
            pts = []
            for rr in (hub_r * 0.9, inner_r * 1.05):
                da = w / 2.0 / rr
                pts += [(rr * math.cos(a - da), rr * math.sin(a - da)), (rr * math.cos(a + da), rr * math.sin(a + da))]
            pts = [pts[0], pts[2], pts[3], pts[1]]
            parts._extrude(bm, pts, (), z - dt / 2.0, z + dt / 2.0)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)   # solda as tampas das extrusões
    parts._finish(bm, mesh, 35.0)
