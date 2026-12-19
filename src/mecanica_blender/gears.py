"""Geração de malhas: engrenagem evolvente (externa e interna), cremalheira e furos.

O perfil do dente usa o gerador `pygears` (FreeCAD gears, LGPL), o mesmo usado pelo
addon PrecisionGears Lite: suporta deslocamento de perfil, rebaixo (undercut),
folga de fundo, adendo extra e folga entre dentes.
Os tipos de furo seguem os do PrecisionGears (redondo, plano em D, chaveta, hexágono,
quadrado, cruz), mas são gerados como contorno 2D, sem operações booleanas.
"""
import math

import bmesh
import numpy as np
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

try:
    from pygears.involute_tooth import InvoluteTooth      # extensão (Blender 4.2+): vem do wheel
except ImportError:
    from .pygears.involute_tooth import InvoluteTooth     # zip clássico (Blender 3.x a 4.1): pasta junto
from .i18n import tr

BORE_ITEMS = [
    ('NONE', "No bore", ""),
    ('ROUND', "Round", "Cylindrical bore"),
    ('D_FLAT', "Round with flat (D)", "Shaft with a flat face, as in small motors"),
    ('KEYWAY', "With keyway", "Round bore with a rectangular slot"),
    ('HEX', "Hexagonal", "Hexagonal bore"),
    ('SQUARE', "Square", "Square bore"),
    ('CROSS', "Cross", "Cross-shaped bore (LEGO style)"),
]


# ------------------------------------------------------------------ perfis

def gear_profile(teeth, module, pressure_deg=20.0, samples=8, clearance=0.25, backlash=0.0,
                 shift=0.0, head=0.0, undercut=False):
    """Contorno 2D (lista de (x, y)) de uma engrenagem externa com o dente 0 apontando para +X.
    backlash: folga total em unidades de comprimento, medida no círculo primitivo."""
    rp = module * teeth / 2.0
    tooth = InvoluteTooth(
        m=module, z=teeth, pressure_angle=math.radians(pressure_deg), clearance=clearance,
        shift=shift, beta=0.0, undercut=undercut,
        backlash=2.0 * backlash / rp,  # pygears gira cada flanco por backlash/4 (radianos)
        head=head, properties_from_tool=False)
    segs = tooth.points(num=max(3, samples))
    one = [tuple(map(float, p)) for seg in segs for p in seg]
    if any(math.isnan(c) for p in one for c in p):
        raise ValueError(tr("Impossible gear parameters (try another profile shift or more teeth)"))
    pts = []
    tau = 2.0 * math.pi / teeth
    for k in range(teeth):
        c, s = math.cos(k * tau), math.sin(k * tau)
        for x, y in one:
            q = (x * c - y * s, x * s + y * c)
            if not pts or abs(pts[-1][0] - q[0]) > 1e-9 or abs(pts[-1][1] - q[1]) > 1e-9:
                pts.append(q)
    if abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        pts.pop()
    return pts


def internal_gear_profile(teeth, module, pressure_deg=20.0, samples=8, backlash=0.0, clearance=0.25,
                          head=0.0):
    """Contorno interno de uma coroa: o 'negativo' de uma engrenagem externa.
    O vão 0 aponta para +X (encaixa num pinhão cujo dente 0 aponta para +X)."""
    pts = gear_profile(teeth, module, pressure_deg, samples, clearance=clearance, backlash=backlash, head=head)
    rp = module * teeth / 2.0
    tau = 2.0 * math.pi / teeth
    out = []
    for x, y in pts:
        r = math.hypot(x, y)
        a = math.atan2(y, x) + tau / 2.0
        r2 = 2.0 * rp - r
        out.append((r2 * math.cos(a), r2 * math.sin(a)))
    return out


def slotted_bore(teeth, r_in, r_out, wfrac=0.5, angle=0.0, segs=128):
    """Dentes internos retos (estrias): furo de raio r_in com rasgos retos até r_out.
    wfrac = largura do rasgo em fração do passo. O rasgo 0 aponta para +X (+ angle)."""
    n = max(1, int(teeth))
    q = 2 * math.pi / n
    w = max(0.05, min(wfrac, 0.95)) * q
    m = max(2, segs // n)
    pts = []
    for k in range(n):
        c = angle + k * q
        a0, a1 = c - w / 2, c + w / 2
        # parede reta do rasgo (paralela ao raio do meio do rasgo)
        hw = r_in * math.sin(w / 2)
        pts.append((r_in * math.cos(a0), r_in * math.sin(a0)))
        ca, sa = math.cos(c), math.sin(c)
        xo = math.sqrt(max(r_out * r_out - hw * hw, 0.0))
        pts.append((xo * ca + hw * sa, xo * sa - hw * ca))
        pts.append((xo * ca - hw * sa, xo * sa + hw * ca))
        pts.append((r_in * math.cos(a1), r_in * math.sin(a1)))
        for i in range(1, m):
            a = a1 + (q - w) * i / m
            pts.append((r_in * math.cos(a), r_in * math.sin(a)))
    return pts


def _circle(radius, segments, start=0.0):
    return [(radius * math.cos(start + 2 * math.pi * i / segments),
             radius * math.sin(start + 2 * math.pi * i / segments)) for i in range(segments)]


def bore_loop(kind, size, segments=32, param=0.0):
    """Contorno do furo. size = raio (ou meia largura). param: ajuste do tipo
    (D: profundidade do plano; chaveta: largura; cruz: largura do braço)."""
    if kind == 'NONE' or size <= 0:
        return None
    if kind == 'ROUND':
        return _circle(size, segments)
    if kind == 'HEX':
        return _circle(size, 6, math.pi / 6)
    if kind == 'SQUARE':
        return _circle(size * math.sqrt(2.0), 4, math.pi / 4)
    if kind == 'D_FLAT':
        flat = size - (param if param > 0 else size * 0.2)      # plano em x = flat
        a0 = math.acos(max(-1.0, min(1.0, flat / size)))
        n = max(8, segments)
        arc = [(size * math.cos(a0 + (2 * math.pi - 2 * a0) * i / n),
                size * math.sin(a0 + (2 * math.pi - 2 * a0) * i / n)) for i in range(n + 1)]
        return arc
    if kind == 'KEYWAY':
        w = (param if param > 0 else size * 0.5) / 2.0
        depth = size * 0.35
        a0 = math.asin(min(w / size, 0.99))
        n = max(8, segments)
        arc = [(size * math.cos(a0 + (2 * math.pi - 2 * a0) * i / n),
                size * math.sin(a0 + (2 * math.pi - 2 * a0) * i / n)) for i in range(n + 1)]
        x_in = size * math.cos(a0)
        return arc + [(size + depth, -w), (size + depth, w)] if x_in < size + depth else arc
    if kind == 'CROSS':
        w = (param if param > 0 else size * 0.35) / 2.0
        L = size
        return [(L, -w), (L, w), (w, w), (w, L), (-w, L), (-w, w), (-L, w), (-L, -w),
                (-w, -w), (-w, -L), (w, -L), (w, -w)]
    return _circle(size, segments)


# ------------------------------------------------------------------ sólidos

def window_holes(n, R0, R1, spoke=0.0, corner=0.0, phase=0.0):
    """Janelas entre o cubo (R0) e o aro (R1), separadas por n braços de largura 'spoke', com os cantos
    arredondados (raio 'corner'). Cada janela é a região a uma distância 'corner' de um setor menor
    (soma de Minkowski), então os cantos são arcos de verdade."""
    if n < 1 or R1 - R0 <= 1e-6:
        return []
    band = R1 - R0
    a = math.pi / n                                   # meia abertura entre dois braços
    sw = spoke if spoke > 0 else max(min(band * 0.55, 2 * R0 * math.sin(a) * 0.6), band * 0.15)
    c = corner if corner > 0 else band * 0.28
    c = min(c, band * 0.45)
    d = sw / 2.0 + c                                  # distância do setor menor até a linha de centro do braço
    r_in, r_out = R0 + c, R1 - c
    if r_in <= d or math.asin(min(d / r_in, 1.0)) >= a - 1e-4 or r_out - r_in < 1e-6:
        return []
    phi_o = a - math.asin(d / r_out)
    phi_i = a - math.asin(d / r_in)
    out = []
    for k in range(n):
        rot = phase + 2 * math.pi * k / n + a         # janela no meio entre dois braços

        def P(r, t):
            return (r * math.cos(t + rot), r * math.sin(t + rot))

        def corner_arc(cr, ct, t0, t1, steps=6):
            cx, cy = cr * math.cos(ct), cr * math.sin(ct)
            res = []
            for j in range(steps + 1):
                t = t0 + (t1 - t0) * j / steps
                x, y = cx + c * math.cos(t), cy + c * math.sin(t)
                rr, tt = math.hypot(x, y), math.atan2(y, x)
                res.append(P(rr, tt))
            return res
        pts = []
        no = max(4, int(24 * phi_o / math.pi) + 4)
        for j in range(no + 1):                        # aro (de −φ a +φ)
            pts.append(P(R1, -phi_o + 2 * phi_o * j / no))
        pts += corner_arc(r_out, phi_o, phi_o, a + math.pi / 2)[1:]
        pts += corner_arc(r_in, phi_i, a + math.pi / 2, phi_i + math.pi)
        ni = max(3, int(24 * phi_i / math.pi) + 3)
        for j in range(1, ni):                         # cubo (de +φ a −φ)
            pts.append(P(R0, phi_i - 2 * phi_i * j / ni))
        pts += corner_arc(r_in, -phi_i, math.pi - phi_i, 1.5 * math.pi - a)
        pts += corner_arc(r_out, -phi_o, 1.5 * math.pi - a, 2 * math.pi - phi_o)[:-1]
        out.append(pts)
    return out


def star_loop(pts):
    """Deixa o contorno 'estrelado' em volta da origem: o ângulo polar (acumulado) nunca volta
    para trás. Trechos que cruzam o próprio contorno (dentes com parâmetros extremos) são
    removidos, o que evita faces sobrepostas."""
    pts = [p for p in pts if math.hypot(p[0], p[1]) > 1e-12]
    n = len(pts)
    if n < 3:
        return list(pts)
    # ângulo acumulado (passos sempre entre -π e π)
    unwrapped = [math.atan2(pts[0][1], pts[0][0])]
    for k in range(1, n):
        a = math.atan2(pts[k][1], pts[k][0])
        d = (a - unwrapped[-1] + math.pi) % (2 * math.pi) - math.pi
        unwrapped.append(unwrapped[-1] + d)
    total = unwrapped[-1] - unwrapped[0]
    a_last = math.atan2(pts[0][1], pts[0][0])
    d_close = (a_last - unwrapped[-1] + math.pi) % (2 * math.pi) - math.pi
    total += d_close
    if abs(total) < math.pi:            # não dá a volta na origem (ex.: furo fora do centro): deixa como está
        return list(pts)
    if total < 0:                       # contorno no sentido horário: inverte
        return star_loop(list(reversed(pts)))
    start = unwrapped[0]
    out, last = [], start - 1e-12
    x0, y0 = pts[0]
    for (x, y), a in zip(pts, unwrapped):
        if a >= start + 2 * math.pi - 1e-9:
            # já deu a volta: só fica um ponto exatamente no ângulo do primeiro, em outro raio
            # (parede reta na emenda, ex.: estrias); repetições do primeiro ponto e sobras saem
            if a > start + 2 * math.pi + 1e-9 or math.hypot(x - x0, y - y0) < 1e-9:
                continue
        if a >= last - 1e-12:
            if out and abs(x - out[-1][0]) < 1e-12 and abs(y - out[-1][1]) < 1e-12:
                continue
            out.append((x, y))
            last = max(last, a)
    return out


def _angles(loop, a0):
    out = []
    for x, y in loop:
        out.append((math.atan2(y, x) - a0) % (2 * math.pi))
    return out


def _zipper(outer, inner):
    """Triângulos ligando dois contornos estrelados (índices (laço, i)). O laço externo é 0."""
    nA, nB = len(outer), len(inner)
    a0 = math.atan2(outer[0][1], outer[0][0])
    angA = _angles(outer, a0)
    angB = _angles(inner, a0)
    j0 = min(range(nB), key=lambda j: angB[j])
    B = list(range(j0, nB)) + list(range(0, j0))
    angB = [angB[j] for j in B]
    # sentinelas da volta completa
    angA_ext = angA + [2 * math.pi + angA[0]]
    angB_ext = angB + [2 * math.pi + angB[0]]
    tris = []
    i = j = 0
    while i < nA or j < nB:
        take_a = j >= nB or (i < nA and angA_ext[i + 1] <= angB_ext[j + 1])
        if take_a:
            tris.append(((0, i % nA), (0, (i + 1) % nA), (1, B[j % nB])))
            i += 1
        else:
            tris.append(((0, i % nA), (1, B[(j + 1) % nB]), (1, B[j % nB])))
            j += 1
    return tris


def _layered_solid(bm, outer, inner, thickness, layers=1, twist=None, scale=None, zoff=None, cap_ring=0.0,
                   holes=None, z_center=0.0, rings=None, fixed_inner=False):
    """Sólido a partir de um contorno externo e (opcional) um interno, em camadas ao longo de Z.
    twist(z) -> ângulo, scale(z) -> fator, zoff(x, y) -> deslocamento em Z (crown).
    As tampas são ligadas 'em zíper' (sem preenchimento automático)."""
    outer = star_loop(outer)
    inner = star_loop(inner) if inner else None
    h = thickness / 2.0
    if rings:
        # camadas explícitas (z, escala): permitem paredes retas (dois anéis no mesmo z)
        zs = [z for z, _ in rings]
        scs = [sc for _, sc in rings]
    else:
        n_layers0 = max(1, layers)
        zs = [z_center - h + thickness * k / n_layers0 for k in range(n_layers0 + 1)]
        scs = [scale(z) if scale else 1.0 for z in zs]
    n_layers = len(zs) - 1
    loops = [outer] + ([inner] if inner else []) + [list(hl) for hl in (holes or [])]
    verts = []      # verts[camada][laço][i]
    for z, sc_out in zip(zs, scs):
        ang = twist(z) if twist else 0.0
        layer = []
        for li, loop in enumerate(loops):
            fixed = fixed_inner and li > 0
            sc = 1.0 if fixed else sc_out
            c, s_ = (1.0, 0.0) if fixed else (math.cos(ang), math.sin(ang))
            row = []
            for x, y in loop:
                X, Y = (x * c - y * s_) * sc, (x * s_ + y * c) * sc
                row.append(bm.verts.new((X, Y, z + (zoff(x, y) if zoff else 0.0))))
            layer.append(row)
        verts.append(layer)
    # paredes
    for L in range(n_layers):
        for li, loop in enumerate(loops):
            a, b = verts[L][li], verts[L + 1][li]
            n = len(loop)
            for i in range(n):
                k = (i + 1) % n
                bm.faces.new((a[i], a[k], b[k], b[i]))
    # tampas: triangulação do Blender sobre os contornos já limpos (com furo, se houver).
    # cap_ring > 0: um anel extra divide a tampa (dentes | miolo), para o crown não gerar
    # triângulos atravessando a peça.
    r_inner_max = max((math.hypot(x, y) for x, y in inner), default=0.0) if inner else 0.0
    use_ring = cap_ring > r_inner_max * 1.02 and cap_ring > 0
    ring = _circle(cap_ring, max(48, min(256, len(outer) // 2))) if use_ring else None
    others = list(range(1, len(loops)))
    regions = [[0, 'R'], ['R'] + others] if use_ring else [[0] + others]
    for L, flip in ((0, True), (n_layers, False)):
        lay = verts[L]
        z = zs[L]
        ring_v = None
        if use_ring:
            ang = twist(z) if twist else 0.0
            sc = scs[L]
            c, s_ = math.cos(ang), math.sin(ang)
            ring_v = [bm.verts.new(((x * c - y * s_) * sc, (x * s_ + y * c) * sc, z)) for x, y in ring]
        for reg in regions:
            src = [ring if li == 'R' else loops[li] for li in reg]
            vv = [ring_v if li == 'R' else lay[li] for li in reg]
            tris = _cap_triangles(src)
            if tris == 'FAN':
                center = bm.verts.new((0.0, 0.0, z))
                lp = vv[0]
                tris_v = [(lp[i], lp[(i + 1) % len(lp)], center) for i in range(len(lp))]
            else:
                tris_v = [[vv[a][i] for a, i in t] for t in tris]
            for vs in tris_v:
                if len(set(vs)) < 3:
                    continue
                try:
                    bm.faces.new(list(reversed(vs)) if flip else vs)
                except ValueError:
                    pass
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])


def _tess_valid(src, tris):
    """Cada aresta do contorno usada por exatamente 1 triângulo e nenhuma interna por mais de 2."""
    from collections import Counter
    cnt = Counter()
    for t in tris:
        for k in range(3):
            a, b = t[k], t[(k + 1) % 3]
            cnt[(a, b) if a <= b else (b, a)] += 1
    for li, loop in enumerate(src):
        n = len(loop)
        for i in range(n):
            a, b = (li, i), (li, (i + 1) % n)
            if cnt.get((a, b) if a <= b else (b, a), 0) != 1:
                return False
    return all(c <= 2 for c in cnt.values())


def _zipper(outer, inner):
    """Triangula o anel entre dois contornos estrelados em volta da origem (o de dentro todo
    dentro do menor raio do de fora), avançando pelo ângulo."""
    def prep(loop):
        n = len(loop)
        angs = [math.atan2(y, x) % (2 * math.pi) for x, y in loop]
        s0 = min(range(n), key=lambda i: angs[i])
        order = [(s0 + k) % n for k in range(n)]
        un = []
        for i in order:
            a = angs[i]
            while un and a < un[-1] - 1e-12:
                a += 2 * math.pi
            un.append(a)
        return order, un
    oo, oa = prep(outer)
    io, ia = prep(inner)
    no, ni = len(oo), len(io)
    oa.append(oa[0] + 2 * math.pi)
    ia.append(ia[0] + 2 * math.pi)
    i = j = 0
    tris = []
    while i < no or j < ni:
        if j >= ni or (i < no and oa[i + 1] <= ia[j + 1]):
            tris.append(((0, oo[i % no]), (0, oo[(i + 1) % no]), (1, io[j % ni])))
            i += 1
        else:
            tris.append(((0, oo[i % no]), (1, io[(j + 1) % ni]), (1, io[j % ni])))
            j += 1
    return tris


def _cap_triangles(src):
    """Triangulação da tampa: lista de triângulos ((laço, índice), ...). Usa a do Blender e confere;
    se ela sobrepuser triângulos (contornos muito finos), tenta de outro ponto de partida, depois
    um 'zíper' entre o contorno e o furo, e por fim um leque a partir do centro ('FAN')."""
    for shift in (0, 7, 13, 29):
        rot = []
        for loop in src:
            n = len(loop)
            k = (shift * max(1, n // 31)) % n if n else 0
            rot.append((k, loop[k:] + loop[:k]))
        flat = [(a, (i + rot[a][0]) % len(src[a])) for a in range(len(src)) for i in range(len(src[a]))]
        raw = tessellate_polygon([[Vector((x, y, 0.0)) for x, y in loop] for _, loop in rot])
        tris = [tuple(flat[k] for k in t) for t in raw]
        tris = [t for t in tris if len(set(t)) == 3]
        if _tess_valid(src, tris):
            return tris
    if len(src) == 2:
        rmin = min(math.hypot(x, y) for x, y in src[0])
        rmax = max(math.hypot(x, y) for x, y in src[1])
        if rmax < rmin:
            tris = _zipper(src[0], src[1])
            if _tess_valid(src, tris):
                return tris
    if len(src) == 1:
        return 'FAN'
    return tris


def _extrude_loops(bm, loops, thickness):
    """Compatibilidade: contorno externo + no máximo um furo."""
    _layered_solid(bm, loops[0], loops[1] if len(loops) > 1 else None, thickness)


def smooth_by_angle(mesh, angle_deg=30.0):
    """Sombreamento suave com arestas vivas (compatível com Blender 3.x e 4.x)."""
    for p in mesh.polygons:
        p.use_smooth = True
    if hasattr(mesh, "use_auto_smooth"):          # Blender <= 4.0
        mesh.use_auto_smooth = True
        mesh.auto_smooth_angle = math.radians(angle_deg)
    elif hasattr(mesh, "set_sharp_from_angle"):   # Blender >= 4.1
        mesh.set_sharp_from_angle(angle=math.radians(angle_deg))


SIDE_ITEMS = [
    ('DOGS', "Dogs (side teeth)", "Teeth coming out of the face that fit into the slots of another part"),
    ('SLOTS', "Side slots", "Collar on the face with slots where the dogs of another part fit"),
]


def _sector_prism(bm, r_in, r_out, a0, a1, z0, z1, segs=6):
    """Bloco separado em forma de setor de anel (não precisa ligar com a engrenagem)."""
    n = max(2, segs)
    outer = [(r_out * math.cos(a0 + (a1 - a0) * i / n), r_out * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]
    inner = [(r_in * math.cos(a1 - (a1 - a0) * i / n), r_in * math.sin(a1 - (a1 - a0) * i / n)) for i in range(n + 1)]
    loop = outer + inner
    bot = [bm.verts.new((x, y, z0)) for x, y in loop]
    top = [bm.verts.new((x, y, z1)) for x, y in loop]
    m = len(loop)
    # tampas em tiras (quads) entre o arco externo e o interno: sem n-ágonos côncavos
    for k in range(n):
        o0, o1 = k, k + 1
        i0, i1 = m - 1 - k, m - 2 - k
        bm.faces.new((bot[o1], bot[o0], bot[i0], bot[i1]))
        bm.faces.new((top[o0], top[o1], top[i1], top[i0]))
    for k in range(m):
        q = (k + 1) % m
        bm.faces.new((bot[k], bot[q], top[q], top[k]))


def add_side_features(bm, mode, count, height, r_in, r_out, width_frac, face_sign, face_z, segs=6):
    """Garras (blocos saindo da face) ou colar com entalhes, numa face (face_sign = +1 ou −1).
    As garras ficam centradas em k·passo e os entalhes também, para encaixarem entre si."""
    if mode not in {'DOGS', 'SLOTS'} or count < 1 or height <= 0:
        return
    if r_out < r_in:
        r_in, r_out = r_out, r_in
    if r_out - r_in < 1e-6:
        return
    pitch = 2 * math.pi / count
    z0, z1 = (face_z - 1e-4, face_z + height) if face_sign > 0 else (face_z - height, face_z + 1e-4)
    if mode == 'DOGS':
        w = max(0.05, min(width_frac, 0.9)) * pitch
        for k in range(count):
            c = k * pitch
            _sector_prism(bm, r_in, r_out, c - w / 2, c + w / 2, z0, z1, segs)
    else:
        gap = max(0.08, min(width_frac + 0.08, 0.95)) * pitch
        for k in range(count):
            a0 = k * pitch + gap / 2
            a1 = (k + 1) * pitch - gap / 2
            _sector_prism(bm, r_in, r_out, a0, a1, z0, z1, max(segs, int(12 * (a1 - a0) / pitch) + 2))


def build_gear(mesh, teeth, module, thickness, bore=0.0, pressure_deg=20.0, internal=False, rim=0.0,
               backlash=None, bore_type='ROUND', bore_param=0.0, shift=0.0, head=0.0, undercut=False,
               clearance=0.25, samples=8, both=False, inner_teeth=0, inner_module=0.0,
               inner_pressure=None, inner_backlash=None, inner_clearance=None, inner_head=0.0,
               inner_profile='INVOLUTE', inner_slot=0.5, inner_angle=0.0, skew=0.0, cone=0.0, crown=0.0, front=None, back=None, base=0.0, body=None, **_ignored):
    """Engrenagem: externa, interna (coroa) ou externa + interna, com furo, hélice (skew, rad),
    ângulo cônico (cone, rad), crown (deslocamento axial das pontas) e dentes/entalhes laterais
    por face: front/back = dict(mode, count, height, r_in, r_out, width)."""
    if backlash is None:
        backlash = 0.05 * module
    bm = bmesh.new()
    rp = module * teeth / 2.0
    if internal:
        inner = internal_gear_profile(teeth, module, pressure_deg, samples, backlash, clearance, head)
        r_tooth_root = max(math.hypot(x, y) for x, y in inner)
        outer_r = r_tooth_root + max(rim, module * 1.0)
        outer = _circle(outer_r, max(96, teeth * 3))
        r_lo, r_hi = r_tooth_root, outer_r
        ref_r, tip_r, root_r = rp, rp - module, r_tooth_root
    else:
        outer = gear_profile(teeth, module, pressure_deg, samples, clearance, backlash, shift, head, undercut)
        rf = min(math.hypot(x, y) for x, y in outer)
        ra = max(math.hypot(x, y) for x, y in outer)
        inner = None
        r_lo, r_hi = 0.0, rf
        ref_r, tip_r, root_r = rp, ra, rf
        if both:
            im = inner_module if inner_module > 0 else module
            it = max(6, inner_teeth)
            ip = pressure_deg if inner_pressure is None else inner_pressure
            ib = (backlash * im / module) if inner_backlash is None else inner_backlash
            ic = clearance if inner_clearance is None else inner_clearance
            if inner_profile == 'STRAIGHT':
                rpi = it * im / 2.0
                r_tip_i = max(rpi - im * (1.0 + inner_head), im * 0.05)
                r_root_i = rpi + im * (1.0 + ic)
                if r_root_i <= r_tip_i + 1e-6:
                    r_root_i = r_tip_i + im * 0.1
                inner = slotted_bore(it, r_tip_i, r_root_i, inner_slot, inner_angle, max(96, it * 8))
            else:
                inner = internal_gear_profile(it, im, ip, samples, ib, ic, inner_head)
                if abs(inner_angle) > 1e-9:
                    c, s_ = math.cos(inner_angle), math.sin(inner_angle)
                    inner = [(x * c - y * s_, x * s_ + y * c) for x, y in inner]
            r_inner_root = max(math.hypot(x, y) for x, y in inner)
            if r_inner_root > rf - 0.3 * module:
                raise ValueError(tr("The internal teeth do not fit: reduce the internal teeth or the internal module (internal root %.4g, external root %.4g)") % (r_inner_root, rf))
            r_lo = r_inner_root
        else:
            hole = bore_loop(bore_type, bore, max(24, teeth), bore_param)
            if hole is not None:
                r_hole = max(math.hypot(x, y) for x, y in hole)
                if r_hole < rf * 0.95:
                    inner = hole
                    r_lo = r_hole
            if base > 0 and not body and rf - base > r_lo + 1e-4:
                # 'Base' como no Add Gear: o disco vira um aro com essa espessura embaixo dos dentes
                inner = _circle(rf - base, max(64, teeth * 3))
                r_lo = rf - base

    # hélice, cone e crown
    layers, twist, scale, zoff = 1, None, None, None
    h = thickness / 2.0
    if abs(skew) > 1e-6:
        layers = max(layers, 8)
        t = math.tan(skew)
        twist = (lambda z, t=t: t * z / max(ref_r, 1e-9))
    if abs(cone) > 1e-6:
        layers = max(layers, 4)
        tc = math.tan(cone)
        scale = (lambda z, tc=tc: max(0.05, 1.0 - (z + h) * tc / max(ref_r, 1e-9)))
    if abs(crown) > 1e-9 and tip_r != root_r:
        span = tip_r - root_r

        def zoff(x, y, crown=crown, span=span, root_r=root_r):
            f = (math.hypot(x, y) - root_r) / span
            return crown * max(0.0, min(1.0, f))
    ring_r = root_r * 0.97 if (zoff is not None and not internal) else 0.0
    face_fn = {1: (lambda r: 0.0), -1: (lambda r: 0.0)}   # quanto cada face sai (+) ou afunda (−) no raio r
    if body and not internal:
        face_fn = _build_body(bm, body, outer, inner, rf, r_lo, module, teeth, thickness, layers, twist, scale, zoff)
    else:
        _layered_solid(bm, outer, inner, thickness, layers, twist, scale, zoff, ring_r)

    # laterais (blocos separados, um ajuste para cada face); ficam em cima do ponto mais alto da faixa
    info = {"face_f": 0.0, "face_b": 0.0}
    for spec, sign, key in ((front, 1, "face_f"), (back, -1, "face_b")):
        if spec and spec.get("mode") in {'DOGS', 'SLOTS'}:
            ri = max(min(spec["r_in"], spec["r_out"]), r_lo + 0.02 * module)
            ro = min(max(spec["r_in"], spec["r_out"]), r_hi - 0.02 * module)
            if ro > ri:
                f = face_fn[sign]
                off = max(f(ri + (ro - ri) * k / 16.0) for k in range(17))
                info[key] = off
                add_side_features(bm, spec["mode"], spec["count"], spec["height"], ri, ro,
                                  spec["width"], sign, sign * (h + off))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh)
    return info


def _side_layout(sd, r_bore, rim_limit, rf, module):
    """Raios e alturas de uma face do corpo, já limitados ao que cabe.
    O degrau pode ser mais fino ou mais largo que o cubo (flange na ponta), até rim_limit."""
    eps = 0.01 * module
    rim_in = min(max(rf - max(sd["rim"], eps), r_bore + 2 * eps), rf - eps)
    hub_r = sd["hub_r"]
    if hub_r > 0:
        hub_r = min(max(hub_r, r_bore + eps), rim_in - eps)
        if hub_r <= r_bore + 1e-9:
            hub_r = 0.0
    step_r = sd["step_r"] if hub_r > 0 else 0.0
    if step_r > 0:
        step_r = min(max(step_r, r_bore + eps), rim_limit if rim_limit else rf)
        if step_r <= r_bore + 1e-9 or abs(step_r - hub_r) < 1e-9:
            step_r = 0.0
    return dict(rim_in=rim_in, hub_r=hub_r, step_r=step_r, pocket=max(sd["pocket"], 0.0),
                hub_len=sd["hub_len"] if hub_r > 0 else 0.0,
                step_len=sd["step_len"] if step_r > 0 else 0.0)


def _face_fn(L):
    """Altura da face no raio r (com cubo e degrau): onde ficam as garras laterais."""
    def f(r, L=L):
        if L["step_r"] > 0 and r < L["step_r"] and L["step_len"] > 0:
            return L["hub_len"] + L["step_len"]
        if L["hub_r"] > 0 and r < L["hub_r"]:
            return L["hub_len"]
        if r >= L["rim_in"]:
            return 0.0
        return -L["pocket"]
    return f


def _band_fn(L):
    """Altura das faixas do corpo (sem cubo e degrau, que são sólidos à parte)."""
    def f(r, L=L):
        if r >= L["rim_in"] or (L["hub_r"] > 0 and r < L["hub_r"]):
            return 0.0
        return -L["pocket"]
    return f


def _notched_circle(R, n, depth, wfrac, angle, segs=96):
    """Círculo com n entalhes retos na borda (largura em fração do passo, profundidade radial)."""
    n = max(1, int(n))
    q = 2 * math.pi / n
    w = max(0.05, min(wfrac, 0.95)) * q
    rd = max(R - depth, R * 0.05)
    m = max(2, segs // n)
    pts = []
    for k in range(n):
        c = angle + k * q
        a0, a1 = c - w / 2, c + w / 2
        pts.append((R * math.cos(a0), R * math.sin(a0)))
        for i in range(m // 2 + 1):
            a = a0 + (a1 - a0) * i / max(m // 2, 1)
            pts.append((rd * math.cos(a), rd * math.sin(a)))
        pts.append((R * math.cos(a1), R * math.sin(a1)))
        for i in range(1, m):
            a = a1 + (q - w) * i / m
            pts.append((R * math.cos(a), R * math.sin(a)))
    return pts


def _boss(bm, R, inner, z0, z1, sd, target, nseg, r_bore, r_max, module):
    """Cubo ou degrau (cilindro de z0 a z1), com dentes para fora ou entalhes para dentro na borda."""
    if z1 - z0 < 1e-7 or R <= 0:
        return
    n = sd.get("lug_count", 0)
    feat = n > 0 and sd.get("lug_on", 'HUB') == target
    mode = sd.get("lug_mode", 'LUGS')
    Ln = (z1 - z0) if sd.get("lug_len", 0.0) <= 0 else min(sd["lug_len"], z1 - z0)
    if feat and mode == 'NOTCHES':
        margin = max(r_bore * 1.05 + 0.01 * module, R * 0.08)
        depth = min(sd["lug_h"], R - margin)
        if depth > 1e-6:
            zm = z1 - Ln
            if zm - z0 > 1e-7:
                _layered_solid(bm, _circle(R, nseg), inner, zm - z0, z_center=(z0 + zm) / 2)
            _layered_solid(bm, _notched_circle(R, n, depth, sd["lug_w"], sd.get("lug_angle", 0.0), nseg),
                           inner, z1 - zm, z_center=(zm + z1) / 2)
            return
    _layered_solid(bm, _circle(R, nseg), inner, z1 - z0, z_center=(z0 + z1) / 2)
    if feat and mode == 'LUGS':
        ri = R * 0.999
        ro = min(R + sd["lug_h"], r_max)
        if ro > ri:
            q = 2 * math.pi / n
            w = max(0.05, min(sd["lug_w"], 0.95)) * q
            for k in range(n):
                c = sd.get("lug_angle", 0.0) + k * q
                _sector_prism(bm, ri, ro, c - w / 2, c + w / 2, z1 - Ln, z1, 4)


def _build_body(bm, body, outer, inner, rf, r_bore, module, teeth, thickness, layers, twist, scale, zoff):
    """Corpo detalhado, com medidas próprias para a frente e para trás: aro, rebaixo, cubo com degrau,
    ressaltos em volta do cubo, nervuras e furos de alívio. Cada faixa de raio é um sólido fechado."""
    h = thickness / 2.0
    r_tip = max(math.hypot(x, y) for x, y in outer)
    Lf = _side_layout(body["front"], r_bore, r_tip, rf, module)
    Lb = _side_layout(body["back"], r_bore, r_tip, rf, module)
    # o rebaixo das duas faces juntas não pode atravessar a peça
    min_web = max(0.02 * thickness, 0.001)
    tot = Lf["pocket"] + Lb["pocket"]
    if tot > thickness - min_web:
        k = (thickness - min_web) / tot
        Lf["pocket"] *= k
        Lb["pocket"] *= k
    ff, fb = _face_fn(Lf), _face_fn(Lb)
    bf, bb = _band_fn(Lf), _band_fn(Lb)
    nseg = max(64, min(256, teeth * 3))
    rc = max(Lf["rim_in"], Lb["rim_in"])
    # aro com os dentes (largura toda)
    _layered_solid(bm, outer, _circle(rc, nseg), thickness, layers, twist, scale, zoff, 0.0)
    # faixas concêntricas entre o furo e o aro
    cuts = {r_bore, rc}
    for L in (Lf, Lb):
        for k in ("rim_in", "hub_r"):
            if r_bore < L[k] < rc:
                cuts.add(L[k])
    cuts = sorted(cuts)
    web_lo = max(Lf["hub_r"], Lb["hub_r"], r_bore)
    web_hi = min(Lf["rim_in"], Lb["rim_in"])
    open_web = body.get("open", False) and web_hi > web_lo
    if open_web and web_lo <= r_bore + 1e-9:
        # sem cubo: deixa um anel em volta do furo para as nervuras se apoiarem
        web_lo = r_bore + max(0.25 * (web_hi - r_bore), 0.02 * module)
        web_lo = min(web_lo, web_hi - 0.01 * module)
        cuts = sorted(set(cuts) | {web_lo})
    for i in range(len(cuts) - 1):
        r0, r1 = cuts[i], cuts[i + 1]
        if r1 - r0 < 1e-7:
            continue
        rm = (r0 + r1) / 2.0
        if open_web and r0 >= web_lo - 1e-9 and r1 <= web_hi + 1e-9:
            continue                                   # vazado: só as nervuras ligam o cubo ao aro
        zt, zb = h + bf(rm), -h - bb(rm)
        if zt - zb < 1e-6:
            continue
        hole_in = (inner if inner is not None else None) if i == 0 else _circle(r0, nseg)
        r_out = r1 * 1.0005 if r1 >= rc else r1          # encosta um pouco no aro para não deixar fresta
        holes = []
        if body["holes"] > 0 and body.get("hole_shape", 'ROUND') == 'WINDOW' and \
                r0 >= web_lo - 1e-9 and r1 <= web_hi + 1e-9:
            gap = max(0.02 * module, 0.04 * (r1 - r0))
            holes += window_holes(body["holes"], r0 + gap, r1 * math.cos(math.pi / nseg) - gap,
                                  body.get("hole_spoke", 0.0), body.get("hole_corner", 0.0),
                                  body.get("hole_angle", 0.0))
        elif body["holes"] > 0 and r0 >= web_lo - 1e-9 and r1 <= web_hi + 1e-9:
            hr = body["hole_r"]
            pos = body["hole_pos"] if body["hole_pos"] > 0 else rm
            gap = max(0.02 * module, 0.03 * (r1 - r0))
            apart = body["holes"] < 2 or 2 * pos * math.sin(math.pi / body["holes"]) > 2 * hr + gap
            if apart and pos - hr > r0 + gap and pos + hr < r1 * math.cos(math.pi / nseg) - gap:
                for k in range(body["holes"]):
                    a = 2 * math.pi * (k + 0.5) / body["holes"]
                    cx, cy = pos * math.cos(a), pos * math.sin(a)
                    holes.append([(cx + hr * math.cos(2 * math.pi * j / 32), cy + hr * math.sin(2 * math.pi * j / 32))
                                  for j in range(32)])
        if i == 0 and inner is None and r0 <= 1e-9:
            hole_in = None
        _layered_solid(bm, _circle(r_out, nseg), hole_in, zt - zb, holes=holes, z_center=(zt + zb) / 2.0)
    # nervuras: do cubo até o aro, enchendo os rebaixos
    if body["ribs"] > 0 and web_hi > web_lo:
        r0, r1 = web_lo * 0.999 if web_lo > 0 else 0.0, web_hi * 1.001
        mid = (r0 + r1) / 2.0
        w = body["rib_w"] / max(mid, 1e-9)
        for k in range(body["ribs"]):
            c = 2 * math.pi * k / body["ribs"]
            _sector_prism(bm, max(r0, 1e-4), r1, c - w / 2, c + w / 2, -h, h, 2)
    # cubo e degrau de cada face (sólidos à parte), com dentes/entalhes na borda
    for sd, L, sign in ((body["front"], Lf, 1), (body["back"], Lb, -1)):
        if L["hub_r"] <= 0:
            continue
        under = h - (L["pocket"] if L["rim_in"] > L["hub_r"] else 0.0)
        spans = []
        if L["hub_len"] > 0 or (sd.get("lug_on", 'HUB') == 'HUB' and sd.get("lug_count", 0) > 0
                                and sd.get("lug_mode", 'LUGS') == 'LUGS'):
            # cubo: do fundo do rebaixo (ou da face) até a ponta
            top = h + L["hub_len"]
            spans.append((L["hub_r"], under if sd.get("lug_mode", 'LUGS') == 'LUGS' else h, top, 'HUB'))
        if L["step_r"] > 0 and L["step_len"] > 0:
            z0 = h + L["hub_len"]
            spans.append((L["step_r"], z0, z0 + L["step_len"], 'STEP'))
        for R, z0, z1, target in spans:
            if target == 'HUB' and L["hub_len"] <= 0:
                # cubo rente à face: só os dentes, do fundo do rebaixo até a face
                if sd.get("lug_count", 0) > 0 and sd.get("lug_mode", 'LUGS') == 'LUGS' and z1 - z0 > 1e-7:
                    q = 2 * math.pi / sd["lug_count"]
                    w = max(0.05, min(sd["lug_w"], 0.95)) * q
                    ro = min(R + sd["lug_h"], r_tip)
                    zz0 = z0 if sd["lug_len"] <= 0 else max(z0, z1 - sd["lug_len"])
                    for k in range(sd["lug_count"]):
                        c = sd.get("lug_angle", 0.0) + k * q
                        a0, a1 = (zz0, z1) if sign > 0 else (-z1, -zz0)
                        _sector_prism(bm, R * 0.999, ro, c - w / 2, c + w / 2, a0, a1, 4)
                continue
            n_before = len(bm.verts)
            _boss(bm, R, inner, z0, z1, sd, target, nseg, r_bore,
                  r_tip, module)
            if sign < 0:
                bm.verts.ensure_lookup_table()
                new = [bm.verts[i] for i in range(n_before, len(bm.verts))]
                bmesh.ops.scale(bm, vec=(1, 1, -1), verts=new)
                bmesh.ops.reverse_faces(bm, faces=list({f for v in new for f in v.link_faces}))
    return {1: ff, -1: fb}


def build_rack(mesh, teeth, module, thickness, height=None, pressure_deg=20.0, backlash=None,
               clearance=0.25, head=0.0):
    """Cremalheira ao longo de X, linha primitiva em y=0, dentes apontando para +Y, espessura em Z.
    O dente 0 fica centrado em x=0."""
    if height is None:
        height = module * 3.0
    if backlash is None:
        backlash = 0.05 * module
    p = math.pi * module
    t = math.tan(math.radians(pressure_deg))
    add, ded = module * (1.0 + head), module * (1.0 + clearance)
    half_pitch_w = max(p / 4.0 - backlash / 2.0, 0.02 * p)
    # topo do dente nunca com largura negativa (pressão/adendo extremos)
    top_half = max(half_pitch_w - add * t, 0.01 * p)
    bot_half = min(half_pitch_w + ded * t, p / 2.0 - 0.01 * p)
    n0 = -(teeth // 2)
    bottom_y = -ded - height
    x_start = (n0 - 0.5) * p
    x_end = (n0 + teeth - 0.5) * p
    # cada dente é uma fatia vertical (base + dente) ligada à vizinha: só quads, sem n-ágonos côncavos
    bm = bmesh.new()
    hz = thickness / 2.0
    cols = []          # colunas de pontos (x, y_topo)
    for k in range(n0, n0 + teeth):
        c = k * p
        cols += [(c - p / 2.0, -ded), (c - bot_half, -ded), (c - top_half, add), (c + top_half, add),
                 (c + bot_half, -ded)]
    cols.append((x_end, -ded))
    xs_seen, clean = set(), []
    for x, y in cols:
        if clean and abs(clean[-1][0] - x) < 1e-12:
            continue
        clean.append((x, y))
    front, back = [], []
    for z, store in ((hz, front), (-hz, back)):
        for x, y in clean:
            store.append((bm.verts.new((x, y, z)), bm.verts.new((x, bottom_y, z))))
    n = len(clean)
    for i in range(n - 1):
        (ft0, fb0), (ft1, fb1) = front[i], front[i + 1]
        (bt0, bb0), (bt1, bb1) = back[i], back[i + 1]
        bm.faces.new((fb0, fb1, ft1, ft0))          # frente
        bm.faces.new((bb1, bb0, bt0, bt1))          # trás
        bm.faces.new((ft0, ft1, bt1, bt0))          # perfil dos dentes
        bm.faces.new((fb1, fb0, bb0, bb1))          # base
    for idx in (0, n - 1):                          # pontas
        (ft, fb), (bt, bb) = front[idx], back[idx]
        bm.faces.new((fb, ft, bt, bb))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh)
    return teeth * p


# ------------------------------------------------------------------ eixo por seções

def _keyway_outline(r, w, d, n=48):
    """Círculo com um rasgo reto de largura w e profundidade d (lado +X)."""
    w = min(max(w, 1e-5), 1.6 * r)
    a1 = math.asin(min(w / 2.0 / r, 0.999))
    d = min(max(d, 1e-5), r * 0.9)
    pts = []
    m = max(16, n)
    for i in range(m + 1):
        a = a1 + (2 * math.pi - 2 * a1) * i / m
        pts.append((r * math.cos(a), r * math.sin(a)))
    xb = r * math.cos(a1) - d
    pts.append((xb, -w / 2.0))
    pts.append((xb, w / 2.0))
    return pts


def _thread_outline(r, depth, n=64):
    """Contorno de uma volta de rosca (dente triangular); a hélice vem da torção ao longo do eixo."""
    pts = []
    for i in range(n):
        t = i / n
        tri = 1.0 - abs(2.0 * t - 1.0)          # 0 na crista, 1 no fundo
        rr = r - depth * tri
        a = 2 * math.pi * t
        pts.append((rr * math.cos(a), rr * math.sin(a)))
    return pts


def section_outline(sec):
    k = sec["kind"]
    r = sec["radius"]
    if k in {'CYL', 'CONE', 'GROOVE', 'RING'}:
        return _circle(r, 48)
    if k == 'HEX':
        return _circle(r, 6, math.pi / 6)
    if k == 'SQUARE':
        return _circle(r * math.sqrt(2.0), 4, math.pi / 4)
    if k == 'FLAT':
        return bore_loop('D_FLAT', r, 48, max(sec.get("depth", 0.0), 1e-4))
    if k == 'KEYWAY':
        return _keyway_outline(r, sec.get("width", 0.03), sec.get("depth", 0.02))
    if k == 'THREAD':
        return _thread_outline(r, min(max(sec.get("depth", 0.0), 1e-5), r * 0.5))
    if k == 'SPLINE':
        n = max(3, sec.get("count", 8))
        d = min(max(sec.get("depth", 0.0), 0.0), r * 0.8)
        q = math.pi / n
        k = max(1, int(math.ceil(q / math.radians(6.0))))      # topo e fundo em arco
        pts = []
        for i in range(n):
            a = 2 * math.pi * i / n
            for j in range(k + 1):                                # topo da estria
                aa = a - q * 0.5 + q * j / k
                pts.append((r * math.cos(aa), r * math.sin(aa)))
            if d > 1e-9:
                for j in range(k + 1):                            # fundo até a próxima estria
                    aa = a + q * 0.5 + q * j / k
                    pts.append(((r - d) * math.cos(aa), (r - d) * math.sin(aa)))
        return star_loop(pts)
    if k == 'GEAR':
        m = sec["module"]
        return star_loop(gear_profile(sec["teeth"], m, sec.get("pressure", 20.0), sec.get("g_samples", 6),
                                      clearance=sec.get("g_clearance", 0.25),
                                      backlash=m * sec.get("g_backlash", 5.0) / 100.0,
                                      shift=sec.get("g_shift", 0.0), head=sec.get("g_head", 0.0),
                                      undercut=sec.get("g_undercut", False)))
    return _circle(r, 48)


def section_radius(sec):
    """Raio usado pelo addon (rolamentos, engrenamento) para a seção."""
    if sec["kind"] == 'GEAR':
        return (sec["teeth"] / 2.0 + sec.get("g_shift", 0.0)) * sec["module"]
    return sec["radius"]


def _section_rings(sec, z0, L, r_nom, r_min_allowed):
    """Camadas (z, raio) do trecho: cone, chanfro/arredondado nas bordas e canal."""
    k = sec["kind"]
    z1 = z0 + L
    cone_k = 1.0
    if k == 'CONE' and sec["radius"] > 0:
        cone_k = sec.get("radius_end", sec["radius"]) / sec["radius"]
    if k == 'GEAR' and abs(sec.get("g_cone", 0.0)) > 1e-6:
        rp = max(section_radius(sec), 1e-9)
        cone_k = max(0.1, 1.0 - math.tan(sec["g_cone"]) * L / rp)

    def base_r(z):
        return r_nom * (1.0 + (cone_k - 1.0) * (z - z0) / L)

    # bordas
    room = max(min(r_nom, r_nom * cone_k) - r_min_allowed, 0.0)
    es = min(sec.get("edge_start_size", 0.0), L * 0.45, room) if sec.get("edge_start", 'NONE') != 'NONE' else 0.0
    ee = min(sec.get("edge_end_size", 0.0), L * 0.45, room) if sec.get("edge_end", 'NONE') != 'NONE' else 0.0

    def edge_red(z):
        red = 0.0
        for size, kind, dist in ((es, sec.get("edge_start"), z - z0), (ee, sec.get("edge_end"), z1 - z)):
            if size > 1e-9 and dist < size:
                if kind == 'CHAMFER':
                    red = max(red, size - dist)
                else:
                    red = max(red, size - math.sqrt(max(size * size - (size - dist) ** 2, 0.0)))
        return red

    # canal (entalhe / anel)
    gw = gd = 0.0
    zc = z0 + L / 2.0
    shape = 'SQUARE'
    if k in {'GROOVE', 'RING'}:
        gw = min(max(sec.get("width", 0.0), 1e-5), L * 0.98)
        gd = min(max(sec.get("depth", 0.0), 0.0), max(min(r_nom, r_nom * cone_k) - r_min_allowed, 0.0))
        zc = z0 + gw / 2 + (L - gw) * min(max(sec.get("position", 0.5), 0.0), 1.0)
        shape = sec.get("groove_shape", 'SQUARE') if k == 'GROOVE' else 'SQUARE'

    def groove_red(z):
        if gd <= 0:
            return 0.0
        t = abs(z - zc) / (gw / 2.0)
        if t >= 1.0:
            return 0.0
        if shape == 'V':
            return gd * (1.0 - t)
        if shape == 'ROUND':
            return gd * math.sqrt(max(1.0 - t * t, 0.0))
        return gd

    zs = {z0, z1}
    for size, kind, sign, ref in ((es, sec.get("edge_start"), 1, z0), (ee, sec.get("edge_end"), -1, z1)):
        if size > 1e-9:
            n = 1 if kind == 'CHAMFER' else 8
            for i in range(1, n + 1):
                if kind == 'CHAMFER':
                    zs.add(ref + sign * size)
                else:
                    zs.add(ref + sign * size * (1 - math.cos((math.pi / 2) * i / n)))
    if k == 'CONE':
        for i in range(1, 4):
            zs.add(z0 + L * i / 4)
    rings = []
    if gd > 0:
        a, b = zc - gw / 2, zc + gw / 2
        if shape == 'SQUARE':
            for z in sorted(zs):
                if z < a:
                    rings.append((z, base_r(z) - edge_red(z)))
            rings.append((a, base_r(a) - edge_red(a)))
            rings.append((a, base_r(a) - edge_red(a) - gd))
            rings.append((b, base_r(b) - edge_red(b) - gd))
            rings.append((b, base_r(b) - edge_red(b)))
            for z in sorted(zs):
                if z > b:
                    rings.append((z, base_r(z) - edge_red(z)))
            return rings, (zc, gw, gd)
        n = 2 if shape == 'V' else 12
        for i in range(n + 1):
            zs.add(a + (b - a) * i / n)
    for z in sorted(zs):
        rings.append((z, base_r(z) - max(edge_red(z), 0.0) - groove_red(z)))
    return rings, (zc, gw, gd)


def build_shaft_sections(mesh, sections, axis='Z', bore=0.0):
    """Eixo montado por trechos ao longo do eixo local (cada trecho é um sólido separado).
    sections: lista de dicts (kind, length, radius, ... width, groove_shape, position, pitch, left,
    edge_start, edge_start_size, edge_end, edge_end_size)."""
    from mathutils import Matrix
    bm = bmesh.new()
    total = sum(max(s_["length"], 1e-4) for s_ in sections)
    z = -total / 2.0
    for sec in sections:
        L = max(sec["length"], 1e-4)
        k = sec["kind"]
        outline = section_outline(sec)
        r_nom = max(math.hypot(x, y) for x, y in outline)
        r_low = min(math.hypot(x, y) for x, y in outline)
        if k == 'CONE':
            r_low = min(r_low, r_low * sec.get("radius_end", sec["radius"]) / max(sec["radius"], 1e-9))
        if k == 'GEAR' and abs(sec.get("g_cone", 0.0)) > 1e-6:
            r_low = r_low * max(0.1, min(1.0, 1.0 - math.tan(sec["g_cone"]) * L / max(section_radius(sec), 1e-9)))
        b = bore if 0 < bore < r_low * 0.95 else 0.0
        margin = max(b * 1.05, r_nom * 0.05, 1e-5)
        rings, groove = _section_rings(sec, z, L, r_nom, margin + (r_nom - r_low))
        rings = [(zz, max(rr, margin) / r_nom) for zz, rr in rings]
        twist = None
        if k == 'GEAR' and abs(sec.get("skew", 0.0)) > 1e-6:
            t = math.tan(sec["skew"])
            rp = section_radius(sec)
            zc = z + L / 2
            twist = (lambda zz, t=t, rp=rp, zc=zc: t * (zz - zc) / max(rp, 1e-9))
        if k == 'THREAD':
            pitch = max(sec.get("pitch", 0.02), 1e-4)
            sgn = 1.0 if sec.get("left") else -1.0
            twist = (lambda zz, p=pitch, sg=sgn, z0=z: sg * 2 * math.pi * (zz - z0) / p)
            # camadas finas para a hélice
            n = min(2000, max(8, int(math.ceil(L / pitch * 12))))
            extra = {z + L * i / n for i in range(n + 1)}
            base = dict(rings)
            zs_sorted = sorted(set(zz for zz, _ in rings) | extra)

            def sc_at(zz):
                # interpola a escala das bordas
                pts = sorted(base.items())
                for (za, sa), (zb, sb) in zip(pts, pts[1:]):
                    if za <= zz <= zb:
                        return sa if zb - za < 1e-12 else sa + (sb - sa) * (zz - za) / (zb - za)
                return pts[-1][1]
            rings = [(zz, sc_at(zz)) for zz in zs_sorted]
        # tira camadas repetidas (mesmo z e mesma escala)
        clean = []
        for zz, sc in rings:
            if clean and abs(clean[-1][0] - zz) < 1e-9 and abs(clean[-1][1] - sc) < 1e-9:
                continue
            clean.append((zz, sc))
        inner = _circle(b, 32) if b > 0 else None
        _layered_solid(bm, outline, inner, L, rings=clean, twist=twist, fixed_inner=True)
        if k == 'RING' and groove[2] > 0:
            zc, gw, gd = groove
            r_in = r_nom - gd
            r_out = sec.get("radius_end", 0.0)
            if r_out <= r_nom + 1e-6:
                r_out = r_nom + max(gd, r_nom * 0.15)
            _layered_solid(bm, _circle(r_out, 48), _circle(r_in * 1.001, 48), gw * 0.96, z_center=zc)
        z += L
    rot = {'X': Matrix.Rotation(math.pi / 2, 4, 'Y'), 'Y': Matrix.Rotation(-math.pi / 2, 4, 'X')}.get(axis)
    if rot is not None:
        bmesh.ops.transform(bm, matrix=rot, verts=bm.verts[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh, 35.0)
    return total


# ------------------------------------------------------------------ corrente e correia: rodas

def chain_dims(pitch, roller=0.0, width=0.0, plate_h=0.0, plate_t=0.0):
    """Medidas da corrente de rolos (proporções da norma ANSI quando 0 = automático)."""
    p = pitch
    return dict(p=p, d=roller if roller > 0 else 0.625 * p, w=width if width > 0 else 0.62 * p,
                h=plate_h if plate_h > 0 else 0.9 * p, t=plate_t if plate_t > 0 else 0.12 * p, pin=0.31 * p)


def sprocket_pitch_radius(teeth, pitch):
    return pitch / (2.0 * math.sin(math.pi / max(teeth, 3)))


def sprocket_outline(teeth, pitch, roller, phase=0.0, arc_samples=8):
    """Contorno da roda dentada para corrente de rolos: assento redondo para o rolete, flancos
    retos tangentes ao assento e ponta no diâmetro externo. Assentos em phase + k·2π/N."""
    N = max(int(teeth), 3)
    p = pitch
    d = roller if roller > 0 else 0.625 * p
    Rp = sprocket_pitch_radius(N, p)
    rs = 0.505 * d + 0.01 * p
    Ro = 0.5 * p * (0.6 + 1.0 / math.tan(math.pi / N))
    Ro = max(Ro, Rp + 0.15 * p)
    alpha = math.radians(max(12.0, 35.0 - 120.0 / N))
    sa, ca = math.sin(alpha), math.cos(alpha)
    pts = []

    def to_world(theta, lx, ly):
        c, s_ = math.cos(theta), math.sin(theta)
        x, y = Rp + lx, ly
        return (x * c - y * s_, x * s_ + y * c)

    def reach(theta, px, py, dx, dy):
        # ponto da reta (px,py)+t(dx,dy) (local) onde o raio global = Ro
        X0, Y0 = Rp + px, py
        b = 2 * (X0 * dx + Y0 * dy)
        cc = X0 * X0 + Y0 * Y0 - Ro * Ro
        disc = max(b * b - 4 * cc, 0.0)
        t = (-b + math.sqrt(disc)) / 2.0
        return to_world(theta, px + t * dx, py + t * dy)

    gaps = []
    for k in range(N):
        th = phase + 2 * math.pi * k / N
        lt = (-rs * sa, -rs * ca)
        rt = (-rs * sa, rs * ca)
        left_far = reach(th, lt[0], lt[1], ca, -sa)
        right_far = reach(th, rt[0], rt[1], ca, sa)
        seg = [left_far, to_world(th, *lt)]
        a0, a1 = 1.5 * math.pi - alpha, 0.5 * math.pi + alpha
        for i in range(1, arc_samples):
            a = a0 + (a1 - a0) * i / arc_samples
            seg.append(to_world(th, rs * math.cos(a), rs * math.sin(a)))
        seg += [to_world(th, *rt), right_far]
        gaps.append(seg)
    for k in range(N):
        pts += gaps[k]
        a_from = math.atan2(gaps[k][-1][1], gaps[k][-1][0])
        a_to = math.atan2(gaps[(k + 1) % N][0][1], gaps[(k + 1) % N][0][0])
        span = (a_to - a_from) % (2 * math.pi)
        if span < math.pi:
            for i in range(1, 3):
                a = a_from + span * i / 3
                pts.append((Ro * math.cos(a), Ro * math.sin(a)))
    return pts


def build_sprocket(mesh, teeth, pitch, roller, thickness, bore=0.0, bore_type='ROUND', bore_param=0.0, phase=0.0,
                   opts=None):
    """Roda dentada para corrente (no plano XY, largura ao longo de Z). Retorna o raio primitivo."""
    bm = bmesh.new()
    outer = sprocket_outline(teeth, pitch, roller, phase)
    hole = bore_loop(bore_type, bore, max(24, teeth), bore_param)
    rmin = min(math.hypot(x, y) for x, y in star_loop(outer))
    if hole is not None and max(math.hypot(x, y) for x, y in hole) > rmin * 0.9:
        hole = None
    # chanfro leve nos dentes (como as rodas reais): camadas com escala menor nas faces
    h = thickness / 2.0
    ch = min(0.08 * pitch, h * 0.4)
    k = max(0.0, 1.0 - ch / max(rmin, 1e-9) * 0.6)
    rings = [(-h, k), (-h + ch, 1.0), (h - ch, 1.0), (h, k)] if ch > 1e-6 else None
    if wheel_active(opts):
        default = bore_loop(bore_type, bore, max(24, teeth), bore_param)
        build_wheel_body(bm, outer, rmin, thickness, default, opts, rim_rings=rings)
    else:
        _layered_solid(bm, outer, hole, thickness, rings=rings, fixed_inner=True)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh, 30.0)
    return sprocket_pitch_radius(teeth, pitch)


def timing_outline(teeth, pitch, r_tip, depth, phase=0.0):
    """Polia dentada (sincronizadora): canais trapezoidais em phase + k·2π/N."""
    N = max(int(teeth), 6)
    rb = max(r_tip - depth, r_tip * 0.3)
    pts = []
    for k in range(N):
        c = phase + 2 * math.pi * k / N
        q = 2 * math.pi / N
        for f, r in ((-0.30, r_tip), (-0.18, rb), (0.18, rb), (0.30, r_tip)):
            a = c + f * q
            pts.append((r * math.cos(a), r * math.sin(a)))
        for f in (0.40, 0.5, 0.6):
            a = c + f * q
            pts.append((r_tip * math.cos(a), r_tip * math.sin(a)))
    return pts


def build_pulley(mesh, profile, radius, width, groove, flange, bore=0.0, bore_type='ROUND', bore_param=0.0,
                 teeth=20, phase=0.0, opts=None):
    """Polia: plana, canal em V, canal redondo ou dentada. 'radius' é onde fica o meio da correia
    (plana/dentada: a superfície)."""
    bm = bmesh.new()
    h = width / 2.0
    R = radius
    hole = bore_loop(bore_type, bore, 32, bore_param)
    segs = 96
    if profile == 'TIMING':
        outer = timing_outline(teeth, 0.0, R, groove, phase)
        rmin = R - groove
        if hole is not None and max(math.hypot(x, y) for x, y in hole) > rmin * 0.9:
            hole = None
        if wheel_active(opts):
            build_wheel_body(bm, outer, rmin, width, bore_loop(bore_type, bore, 32, bore_param), opts)
        else:
            _layered_solid(bm, outer, hole, width)
        if flange > 0:
            ft = min(width * 0.12, flange)
            for zc in (-h - ft / 2, h + ft / 2):
                _layered_solid(bm, _circle(R + flange, segs), _circle(rmin * 0.98, segs), ft, z_center=zc)
    else:
        if profile == 'V':
            ro = R + groove * 0.5
            wt = min(h * 0.85, groove * 0.9)
            wb = max(wt - groove * math.tan(math.radians(19)), wt * 0.2)
            prof = [(-h, ro), (-wt, ro), (-wb, ro - groove), (wb, ro - groove), (wt, ro), (h, ro)]
        elif profile == 'ROUND':
            gr = min(groove, h * 0.95)
            ro = R + gr * 0.7
            a0 = math.acos(-0.7)
            prof = [(-h, ro)]
            for i in range(17):
                a = -a0 + 2 * a0 * i / 16
                prof.append((gr * math.sin(a), R - gr * math.cos(a)))
            prof.append((h, ro))
        else:
            ro = R
            prof = [(-h, R), (h, R)]
            if flange > 0:
                ft = min(width * 0.12, flange)
                prof = [(-h, R + flange), (-h + ft, R + flange), (-h + ft, R), (h - ft, R), (h - ft, R + flange),
                        (h, R + flange)]
        rmax = max(r for _, r in prof)
        rmin = min(r for _, r in prof)
        if hole is not None and max(math.hypot(x, y) for x, y in hole) > rmin * 0.9:
            hole = None
        clean = []
        for z, r in sorted(prof, key=lambda t: t[0]) if profile != 'FLAT' else prof:
            clean.append((z, r / rmax))
        if wheel_active(opts):
            build_wheel_body(bm, _circle(rmax, segs), rmin, width, bore_loop(bore_type, bore, 32, bore_param), opts,
                             rim_rings=clean)
        else:
            _layered_solid(bm, _circle(rmax, segs), hole, width, rings=clean, fixed_inner=True)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh, 35.0)


# ------------------------------------------------------------------ roda dentada / polia: furo, cubo e disco

def wheel_opts(m):
    """Personalização de roda dentada/polia lida do objeto (tudo desligado = como antes)."""
    return dict(inner=m.wh_inner, inner_profile=m.inner_profile, inner_teeth=m.inner_teeth,
                inner_module=m.inner_module, inner_slot=m.inner_slot, inner_angle=m.inner_angle,
                inner_clearance=m.inner_clearance, inner_head=m.inner_head,
                hub_r=m.wh_hub_r, hub_len=m.wh_hub_len, hub_off=m.wh_hub_off,
                web_t=m.wh_web_t, web_off=m.wh_web_off, rim=m.wh_rim,
                holes=m.wh_holes, hole_r=m.wh_hole_r, hole_pos=m.wh_hole_pos, hole_shape=m.wh_hole_shape,
                bolts=m.wh_bolts, bolt_r=m.wh_bolt_r, bolt_pcd=m.wh_bolt_pcd)


def wheel_active(o):
    return bool(o) and (o["inner"] or o["hub_r"] > 0 or o["web_t"] > 0 or o["holes"] > 0 or o["bolts"] > 0)


def wheel_bore(o, r_lim, default_hole):
    """Furo da roda: dentes internos (estrias ou evolvente) ou o furo comum."""
    if not o["inner"]:
        return default_hole
    it = max(3, int(o["inner_teeth"]))
    head, clr = o["inner_head"], o["inner_clearance"]
    im = o["inner_module"]
    if im <= 0:                                   # automático: dentes no meio do espaço disponível
        im = 2.0 * r_lim * 0.6 / (it + 2.0 * (1.0 + clr))
    if o["inner_profile"] == 'STRAIGHT':
        rpi = it * im / 2.0
        r_tip = max(rpi - im * (1.0 + head), im * 0.05)
        r_root = max(rpi + im * (1.0 + clr), r_tip + im * 0.1)
        loop = slotted_bore(it, r_tip, r_root, o["inner_slot"], o["inner_angle"], max(96, it * 8))
    else:
        loop = internal_gear_profile(it, im, 20.0, 6, im * 0.05, clr, head)
        a = o["inner_angle"]
        if abs(a) > 1e-9:
            c, s_ = math.cos(a), math.sin(a)
            loop = [(x * c - y * s_, x * s_ + y * c) for x, y in loop]
    r_root = max(math.hypot(x, y) for x, y in loop)
    if r_root > r_lim * 0.97:
        raise ValueError(tr("The internal teeth do not fit (root %.4g, space up to %.4g): reduce the internal teeth or the internal module, or enlarge the hub") % (r_root, r_lim))
    return loop


def _hole_ring(n, pos, r, shape='ROUND', r_in=0.0, r_out=0.0, phase=0.5):
    out = []
    for k in range(n):
        a = 2 * math.pi * (k + phase) / n
        if shape == 'SECTOR' and r_out > r_in > 0:
            # janela em forma de setor (como nas coroas de moto)
            half = math.pi / n * 0.62
            pts = []
            for j in range(13):
                t = a - half + 2 * half * j / 12
                pts.append((r_out * math.cos(t), r_out * math.sin(t)))
            for j in range(13):
                t = a + half - 2 * half * j / 12
                pts.append((r_in * math.cos(t), r_in * math.sin(t)))
            out.append(pts)
        else:
            cx, cy = pos * math.cos(a), pos * math.sin(a)
            out.append([(cx + r * math.cos(2 * math.pi * j / 32), cy + r * math.sin(2 * math.pi * j / 32))
                        for j in range(32)])
    return out


def build_wheel_body(bm, rim_outline, rmin, thickness, hole, o, rim_rings=None, rim_builder=None):
    """Roda com aro (dentes/canal), disco (pode ser mais fino, com furos de alívio e de parafuso) e cubo.
    rmin = raio do pé dos dentes / fundo do canal. hole = furo comum (ou None). Retorna o furo usado.
    rim_builder(bm, r_in) desenha o aro (polias com perfil); senão usa rim_outline/rim_rings."""
    h = thickness / 2.0
    hub_r = o["hub_r"]
    r_lim = (hub_r if hub_r > 0 else rmin) * 0.95
    bore = wheel_bore(o, r_lim, hole)
    r_b = max((math.hypot(x, y) for x, y in bore), default=0.0) if bore else 0.0
    if hub_r > 0 and hub_r <= r_b * 1.02:
        hub_r = 0.0
    if hub_r >= rmin * 0.97:
        hub_r = 0.0
    hub_len = o["hub_len"] if o["hub_len"] > 0 else thickness
    web = (o["web_t"] > 0 and o["web_t"] < thickness) or o["holes"] > 0 or o["bolts"] > 0
    rim_in = rmin - (o["rim"] if o["rim"] > 0 else max(rmin * 0.12, thickness * 0.3))
    r_web_in = hub_r if hub_r > 0 else r_b
    if web and rim_in <= r_web_in * 1.05 + 1e-5:
        web = False                                   # não há espaço para disco: fica maciça

    def rim(r_in_loop):
        if rim_builder is not None:
            rim_builder(bm, r_in_loop)
        else:
            _layered_solid(bm, rim_outline, r_in_loop, thickness, rings=rim_rings, fixed_inner=True)

    nseg = 96
    if web:
        rim(_circle(rim_in, nseg))
        wt = o["web_t"] if 0 < o["web_t"] < thickness else thickness
        zc = max(-h + wt / 2.0, min(h - wt / 2.0, o["web_off"]))
        holes = []
        span_in, span_out = r_web_in, rim_in
        gap = max((span_out - span_in) * 0.08, 1e-4)
        if o["holes"] > 0:
            n = int(o["holes"])
            if o["hole_shape"] == 'SECTOR':
                a_in = span_in + gap * 1.5
                a_out = span_out - gap * 1.5
                if a_out > a_in:
                    holes += _hole_ring(n, 0, 0, 'SECTOR', a_in, a_out)
            else:
                pos = o["hole_pos"] if o["hole_pos"] > 0 else (span_in + span_out) / 2.0
                hr = o["hole_r"] if o["hole_r"] > 0 else min((span_out - span_in) / 2.0 - gap,
                                                             pos * math.sin(math.pi / n) * 0.8)
                if hr > 0 and pos - hr > span_in + gap * 0.5 and pos + hr < span_out - gap * 0.5 and \
                        (n < 2 or 2 * pos * math.sin(math.pi / n) > 2 * hr + gap * 0.5):
                    holes += _hole_ring(n, pos, hr)
        if o["bolts"] > 0:
            n = int(o["bolts"])
            pcd = o["bolt_pcd"] if o["bolt_pcd"] > 0 else span_in + (span_out - span_in) * 0.25
            br = o["bolt_r"] if o["bolt_r"] > 0 else max((span_out - span_in) * 0.06, 1e-4)
            if pcd - br > span_in + 1e-5 and pcd + br < span_out - 1e-5:
                holes += _hole_ring(n, pcd, br, phase=0.0)
        inner_loop = _circle(hub_r, nseg) if hub_r > 0 else bore
        _layered_solid(bm, _circle(rim_in * 1.0005, nseg), inner_loop, wt, holes=holes, z_center=zc)
    else:
        rim(_circle(hub_r, nseg) if hub_r > 0 else bore)
    if hub_r > 0:
        _layered_solid(bm, _circle(hub_r * 1.0005, nseg), bore, hub_len, z_center=o["hub_off"])
    return bore
