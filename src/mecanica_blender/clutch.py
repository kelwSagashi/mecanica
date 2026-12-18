"""Peças de embreagem (multidisco, como em motos): cubo, disco de fricção, disco separador,
campana e platô. Medidas em m (escala real). Todas no plano XY, eixo Z.

Alinhamento dos dentes (para montar sem girar nada):
- cubo: estrias de fora com o dente k em k·passo; separador: dentes internos entre eles;
- campana: rasgo k em k·passo; disco de fricção: orelha k em k·passo."""
import math

import bmesh

from .gears import (_circle, _layered_solid, _notched_circle, _sector_prism, bore_loop, gear_profile,
                    slotted_bore, smooth_by_angle, star_loop)


def _offset_circle(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _finish(bm, mesh, angle=35.0):
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    smooth_by_angle(mesh, angle)


def _bore(m, segs=48):
    """Furo do centro: com estrias (spl_count > 0, só no cubo) ou redondo."""
    if m.get("bore_r", 0.0) <= 0:
        return None
    return bore_loop('ROUND', m["bore_r"], segs, 0.0)


def splined_outer(r_tip, n, h, w):
    """Contorno com estrias por fora (dentes centrados em k·passo, largura w do passo)."""
    q = 2 * math.pi / max(n, 1)
    return _notched_circle(r_tip, n, h, 1.0 - w, q / 2.0, max(96, n * 8))


def build_friction_disc(mesh, m):
    """Disco de fricção: chapa com orelhas por fora + material de fricção nas duas faces,
    dividido por canais radiais."""
    bm = bmesh.new()
    t = m["thickness"]
    eps = m["_eps"]
    r_out = m["r_out"]
    r_in = min(m["r_in"], r_out * 0.95)
    core = t * (1.0 - m["pad_ratio"])
    pad = (t - core) / 2.0
    n = m["tab_count"]
    if n > 0 and m["tab_h"] > 0:
        q = 2 * math.pi / n
        outer = _notched_circle(r_out + m["tab_h"], n, m["tab_h"], 1.0 - m["tab_w"], q / 2.0, max(96, n * 10))
        outer = star_loop(outer)
    else:
        outer = _circle(r_out, 96)
    hole = _circle(r_in, 96) if r_in > 0 else None
    _layered_solid(bm, outer, hole, max(core, 1e-5))
    p_in = min(max(m["pad_in"], r_in + eps), r_out * 0.98)
    p_out = r_out * 0.995
    if pad > 1e-7 and p_out > p_in:
        G = m["groove_count"]
        for sign in (1, -1):
            z0, z1 = (core / 2 - 1e-6, t / 2) if sign > 0 else (-t / 2, -core / 2 + 1e-6)
            if G > 0 and m["groove_w"] > 0:
                gw = m["groove_w"] / ((p_in + p_out) / 2)
                q = 2 * math.pi / G
                if gw < q * 0.9:
                    for k in range(G):
                        a0 = k * q + gw / 2 + q / 2
                        _sector_prism(bm, p_in, p_out, a0, a0 + q - gw, z0, z1, max(4, int(64 / G)))
                    continue
            _layered_solid(bm, _circle(p_out, 96), _circle(p_in, 96), z1 - z0, z_center=(z0 + z1) / 2)
    _finish(bm, mesh)


def build_separator(mesh, m):
    """Disco separador (aço): anel liso com dentes internos que entram nas estrias do cubo."""
    bm = bmesh.new()
    n = m["spl_count"]
    r_out = m["r_out"]
    r_in = min(max(m["r_in"], r_out * 0.1), r_out * 0.95)
    m = dict(m)
    m["spl_h"] = min(m["spl_h"], (r_out - r_in) * 0.8)
    if n > 0 and m["spl_h"] > m["_eps"]:
        # rasgos (onde ficam os dentes do cubo) em k·passo; os dentes do separador ficam entre eles
        hole = slotted_bore(n, r_in, r_in + m["spl_h"], min(0.95, (1.0 - m["spl_w"])), 0.0, max(96, n * 8))
        hole = star_loop(hole)
    else:
        hole = _circle(r_in, 96)
    _layered_solid(bm, _circle(r_out, 128), hole, max(m["thickness"], 1e-5))
    _finish(bm, mesh)


def build_clutch_hub(mesh, m):
    """Cubo de embreagem: tambor com estrias por fora, bucha central com furo estriado, flange
    (fundo) atrás e torres das molas. Origem na face de trás (z = 0), comprimento para +Z."""
    bm = bmesh.new()
    L = m["depth"]
    R = m["r_out"]
    eps = m["_eps"]
    n, h, w = m["tab_count"], min(m["tab_h"], m["r_out"] * 0.5), m["tab_w"]
    root = R - (h if n > 0 else 0.0)
    wall = m["wall"]
    boss = min(m["boss_r"], root * 0.9)
    base = min(m["base"], L)
    # furo do centro, com estrias
    br = min(m["bore_r"], root * 0.7)
    spl_h = min(m["spl_h"], root * 0.8 - br)
    bore = None
    if br > eps:
        if m["spl_count"] > 0 and spl_h > eps:
            bore = star_loop(slotted_bore(m["spl_count"], br, br + spl_h, 1.0 - m["spl_w"], 0.0,
                                          max(64, m["spl_count"] * 8)))
        else:
            bore = _circle(br, 48)
    bore_max = max((math.hypot(x, y) for x, y in bore), default=0.0) if bore else 0.0
    outer = splined_outer(R, n, h, w) if n > 0 and h > 0 else _circle(R, 128)
    boss = max(boss, bore_max + eps * 2)
    if wall <= 0 or root - wall <= boss + eps * 2:
        _layered_solid(bm, outer, bore, L, z_center=L / 2)
    else:
        inner_r = root - wall
        _layered_solid(bm, outer, _circle(inner_r * 1.001, 128), L, z_center=L / 2)       # tambor
        _layered_solid(bm, _circle(boss, 64), bore, L, z_center=L / 2)                  # bucha
        if base > 0:                                                                     # fundo
            _layered_solid(bm, _circle(inner_r * 1.002, 128), _circle(boss * 0.999, 64), base, z_center=base / 2)
        k, pos, pr = _fit_posts(m["post_count"], m["post_pos"], m["post_r"], boss, inner_r)
        if k > 0 and m["post_h"] > 0:
            for j in range(k):
                a = 2 * math.pi * (j + 0.5) / k
                cx, cy = pos * math.cos(a), pos * math.sin(a)
                hole = _offset_circle(cx, cy, m["post_hole"], 16) if eps < m["post_hole"] < pr * 0.85 else None
                z0 = max(base, 0.0) - 1e-6
                _layered_solid(bm, _offset_circle(cx, cy, pr, 24), hole, m["post_h"],
                               z_center=z0 + m["post_h"] / 2)
    _hub_flange(bm, m, L, bore, bore_max)
    _finish(bm, mesh)


def _hub_flange(bm, m, L, bore, bore_max):
    """Flange (disco grande) numa ponta do cubo, com rebaixo na face de fora e furos."""
    eps = m["_eps"]
    R = m["hf_r"]
    t = m["hf_t"]
    if R <= bore_max + eps * 4:
        return
    back = m["hf_side"] == 'BACK'
    # face de fora: atrás = z mais baixo; na frente = z mais alto
    z_in, z_out = (0.0, -t) if back else (L, L + t)
    sgn = -1.0 if back else 1.0
    rr = m["hf_recess_r"] if bore_max + eps * 4 < m["hf_recess_r"] < R - eps * 4 else 0.0
    rd = min(m["hf_recess_d"], t * 0.8) if rr else 0.0
    holes_out, holes_in = [], []
    k = m["hf_holes"]
    if k > 0 and m["hf_hole_r"] > 0:
        kk, pos, hr = _fit_posts(k, m["hf_hole_pos"], m["hf_hole_r"], bore_max, R)
        if kk:
            hs = _ring_holes(kk, pos, hr)
            if rr and pos + hr < rr - eps:
                holes_in = hs
            elif not rr or pos - hr > rr + eps:
                holes_out = hs
    zc = (z_in + z_out) / 2
    if rr:
        _layered_solid(bm, _circle(R, 128), _circle(rr * 0.999, 128), t, holes=holes_out, z_center=zc)
        ti = t - rd
        zi = z_in + sgn * ti / 2
        _layered_solid(bm, _circle(rr, 128), bore, ti, holes=holes_in, z_center=zi)
    else:
        _layered_solid(bm, _circle(R, 128), bore, t, holes=holes_out, z_center=zc)


def _gear_outline(m, g):
    mod = m[g + "_module"]
    return star_loop(gear_profile(m[g + "_teeth"], mod, m[g + "_pressure"], m[g + "_samples"],
                                  clearance=m[g + "_clear"], backlash=mod * m[g + "_backlash"] / 100.0,
                                  shift=m[g + "_shift"], head=m[g + "_head"], undercut=m[g + "_undercut"]))


def basket_stack(m):
    """Posições ao longo do eixo (z, a partir da face de dentro do fundo) das peças de trás:
    [(tipo, z_frente, z_trás, extra)]. Usado pela malha e pelo engrenamento automático."""
    z = -m["base"]
    out = []
    for g in ("gear", "gear2"):
        if not m[g + "_on"] or m[g + "_teeth"] < 6:
            continue
        gap, w = m[g + "_gap"], m[g + "_w"]
        if gap > 0:
            out.append(("hub", z, z - gap, g))
        out.append((g, z - gap, z - gap - w, None))
        z = z - gap - w
        if g == "gear" and m["dplate_on"]:
            out.append(("plate", z, z - m["dplate_t"], None))
            z -= m["dplate_t"]
    return out, z


def basket_gears(m):
    """[(dentes, módulo, deslocamento, z_centro, largura)] das engrenagens da campana."""
    m = sanitize(m)
    out = []
    stack, _ = basket_stack(m)
    for kind, z0, z1, _x in stack:
        if kind in ("gear", "gear2"):
            out.append((m[kind + "_teeth"], m[kind + "_module"], m[kind + "_shift"], (z0 + z1) / 2.0, z0 - z1))
    return out


def _lobed(R, lobes, n=192):
    if lobes <= 0:
        return _circle(R, n)
    pts = []
    for k in range(n):
        a = 2 * math.pi * k / n
        r = R * (0.86 + 0.14 * math.cos(lobes * a))
        pts.append((r * math.cos(a), r * math.sin(a)))
    return pts


def _ring_holes(count, pos, r, start=0.5):
    return [_offset_circle(pos * math.cos(2 * math.pi * (j + start) / count),
                           pos * math.sin(2 * math.pi * (j + start) / count), r, 24) for j in range(count)]


def build_basket(mesh, m):
    """Campana: fundo + parede com rasgos (onde entram as orelhas dos discos de fricção). Atrás:
    engrenagem primária (com todas as opções), placa com rebites, segunda engrenagem e bucha
    central. A parede pode ser maior ou menor que a engrenagem. Origem na face de dentro do fundo."""
    bm = bmesh.new()
    eps = m["_eps"]
    R_in = max(m["r_in"], eps * 10)
    wall = max(m["wall"], eps)
    R_out = R_in + wall
    base = max(m["base"], eps)
    D = m["depth"]
    br = min(m["bore_r"], R_out * 0.85)
    hole = _circle(br, 48) if br > eps else None
    base_r = m["base_r"] if m["base_r"] > br + eps * 4 else R_out
    _layered_solid(bm, _circle(base_r, 128), hole, base, z_center=-base / 2)              # fundo
    n = m["tab_count"]
    sd = m["slot_d"] if m["slot_d"] > 0 else D - min(D * 0.1, 0.003)
    sd = min(max(sd, 0.0), D)
    plain = D - sd if n > 0 else D
    if plain > 1e-6:
        _layered_solid(bm, _circle(R_out, 128), _circle(R_in, 128), plain + 1e-6, z_center=(plain - 1e-6) / 2)
    if n > 0 and sd > 1e-6:
        q = 2 * math.pi / n
        sw = m["tab_w"] * q
        for k in range(n):
            a0 = k * q + sw / 2
            _sector_prism(bm, R_in, R_out, a0, a0 + q - sw, plain, D, max(4, int(96 / n)))
    stack, z_end = basket_stack(m)
    prev_root = base_r
    for kind, z0, z1, g in stack:
        if kind in ("gear", "gear2"):
            outer = _gear_outline(m, kind)
            rmin = min(math.hypot(x, y) for x, y in outer)
            gh = hole if hole is not None and br < rmin * 0.9 else None
            holes = []
            k = m[kind + "_holes"]
            if k > 0 and m[kind + "_hole_r"] > 0:
                lo = (br if gh else 0.0) + eps * 4
                kk, pos, hr = _fit_posts(k, m[kind + "_hole_pos"] or (lo + rmin) / 2, m[kind + "_hole_r"], lo,
                                         rmin * 0.92)
                if kk:
                    holes = _ring_holes(kk, pos, hr)
            twist = None
            if abs(m[kind + "_helix"]) > 1e-6:
                rp = max(m[kind + "_teeth"] * m[kind + "_module"] / 2, 1e-9)
                tn = math.tan(m[kind + "_helix"])
                zc = (z0 + z1) / 2
                twist = (lambda z, tn=tn, rp=rp, zc=zc: tn * (z - zc) / rp)
                _layered_solid(bm, outer, gh, z0 - z1 + 1e-6, layers=max(2, int(abs(tn) * (z0 - z1) / rp * 20) + 2),
                               twist=twist, holes=holes, z_center=(z0 + z1) / 2)
            else:
                _layered_solid(bm, outer, gh, z0 - z1 + 1e-6, holes=holes, z_center=(z0 + z1) / 2)
            prev_root = rmin
        elif kind == "hub":
            nxt = [s_ for s_ in stack if s_[0] == g][0]
            outer_next = _gear_outline(m, g)
            rmin_next = min(math.hypot(x, y) for x, y in outer_next)
            hr = m[g + "_hub"] or min(prev_root, rmin_next) * 0.8
            hr = min(hr, prev_root * 0.98, rmin_next * 0.98)
            if hr > br + eps * 2:
                _layered_solid(bm, _circle(hr, 64), hole, z0 - z1 + 2e-6, z_center=(z0 + z1) / 2)
        elif kind == "plate":
            R = m["dplate_r"] if m["dplate_r"] > br + eps * 4 else prev_root * 0.8
            R = min(R, prev_root * 1.5)
            if m["dplate_lobes"] > 0:
                R = max(R, (br + eps * 4) / 0.72)        # o vale das pétalas (72% do raio) não pode cortar o furo
            _layered_solid(bm, _lobed(R, m["dplate_lobes"]), hole, z0 - z1 + 1e-6, z_center=(z0 + z1) / 2)
            nr = m["rivets"]
            if nr > 0 and m["rivet_r"] > 0:
                kk, pos, rr = _fit_posts(nr, m["rivet_pos"] or R * 0.75, m["rivet_r"], br, R * 0.86)
                for j in range(kk):
                    a = 2 * math.pi * (j + 0.5) / kk
                    cx, cy = pos * math.cos(a), pos * math.sin(a)
                    hh = max(rr * 0.6, eps)
                    _layered_solid(bm, _offset_circle(cx, cy, rr, 16), None, hh, z_center=z1 - hh / 2 + 1e-6)
                    if m["rivets_inside"] and pos + rr < R_in:
                        # cabeça do rebite no fundo, do lado de dentro da campana
                        _layered_solid(bm, _offset_circle(cx, cy, rr * 1.3, 16), None, hh, z_center=hh / 2 - 1e-6)
    if m["sleeve_r"] > br + eps * 2:
        z_far = z_end - m["sleeve_len"]
        _layered_solid(bm, _circle(m["sleeve_r"], 48), hole, -z_far, z_center=z_far / 2)
    _finish(bm, mesh)


def plate_elevation(m):
    """Altura da face do platô no raio r: borda plana, rampa e miolo elevado (ou afundado)."""
    r_out = m["r_out"]
    rb = max(r_out - m["p_rim"], 0.0)
    ra = max(rb - m["p_slope"], 0.0)
    e = m["p_dish"]

    def f(r):
        if r >= rb:
            return 0.0
        if r <= ra or rb - ra < 1e-12:
            return e
        return e * (rb - r) / (rb - ra)
    return f, ra, rb


def build_pressure_plate(mesh, m):
    """Platô: disco com borda plana, rampa e miolo elevado/afundado, furo do centro (redondo,
    sextavado...), copos das molas para frente ou para trás (com fundo furado ou abertos),
    nervuras radiais na borda e furos de alívio. Origem na face de trás da borda (z = 0)."""
    bm = bmesh.new()
    eps = m["_eps"]
    t = m["thickness"]
    r_out = m["r_out"]
    r_in = m["r_in"]
    elev, ra, rb = plate_elevation(m)

    def zoff(x, y):
        return elev(math.hypot(x, y))
    center = None
    if m["center_type"] != 'NONE' and r_in > eps:
        center = bore_loop(m["center_type"], r_in, 64, r_in * 0.3)
    c_max = max((math.hypot(x, y) for x, y in center), default=0.0) if center else 0.0
    # furos: copos (furo = interior do copo) e furos de alívio
    feats = []            # (cx, cy, raio do furo, é copo)
    wall = m["p_cup_wall"]
    k, pos, pr = _fit_posts(m["post_count"], m["post_pos"], m["post_r"], c_max + wall, r_out - wall)
    if k > 0 and m["p_cup_dir"] != 'NONE':
        k2, pos2, pr2 = _fit_posts(k, pos, pr + wall, c_max, r_out)
        if not k2 or abs(pos2 - pos) > 1e-9:
            k = 0
    for j in range(k):
        a = 2 * math.pi * (j + 0.5) / k
        feats.append((pos * math.cos(a), pos * math.sin(a), pr, True))
    kh = m["p_holes"]
    if kh > 0 and m["p_hole_r"] > 0:
        kk, hp, hr = _fit_posts(kh, m["p_hole_pos"], m["p_hole_r"], c_max, r_out)
        clash = any(abs(hp - pos) < hr + pr + wall for _ in range(1)) if k else False
        if kk and not clash:
            for j in range(kk):
                a = 2 * math.pi * j / kk
                feats.append((hp * math.cos(a), hp * math.sin(a), hr, False))
    # faixas: cortes nas mudanças de inclinação (a rampa é dividida), sem cortar furos
    cuts = {c_max if center else 0.0, r_out}
    if ra > 0:
        cuts.add(ra)
    if rb < r_out:
        cuts.add(rb)
    if rb - ra > 1e-9 and abs(m["p_dish"]) > 1e-9:
        for i in range(1, 6):
            cuts.add(ra + (rb - ra) * i / 6)
    busy = [(math.hypot(cx, cy) - r - eps * 3, math.hypot(cx, cy) + r + eps * 3) for cx, cy, r, _ in feats]
    if center:
        busy.append((0.0, c_max + eps * 3))
    start = c_max if center else 0.0
    inner_cuts = sorted(c for c in cuts if start < c < r_out and not any(lo < c < hi for lo, hi in busy))
    cuts = [start] + inner_cuts + [r_out]
    # furos que encostam numa divisa que não pode sair: ficam fora
    feats = [f_ for f_ in feats if any(a <= math.hypot(f_[0], f_[1]) - f_[2] and math.hypot(f_[0], f_[1]) + f_[2] <= b
                                       for a, b in zip(cuts, cuts[1:]))]
    for i in range(len(cuts) - 1):
        r0, r1 = cuts[i], cuts[i + 1]
        if r1 - r0 < 1e-9:
            continue
        inner = center if i == 0 and center else (_circle(r0, 128) if r0 > 1e-9 else None)
        hs = [_offset_circle(cx, cy, r, 24) for cx, cy, r, _ in feats
              if r0 < math.hypot(cx, cy) - r and math.hypot(cx, cy) + r < r1]
        _layered_solid(bm, _circle(r1 * (1.0005 if r1 < r_out else 1.0), 128), inner, t, holes=hs,
                       z_center=t / 2, zoff=zoff)
    # copos
    h = m["post_h"]
    if h > 0:
        for cx, cy, r, cup in feats:
            if not cup:
                continue
            e = elev(math.hypot(cx, cy))
            ring_out = _offset_circle(cx, cy, r + wall, 24)
            ring_in = _offset_circle(cx, cy, r, 24)
            if m["p_cup_dir"] == 'UP':
                z0, z1 = e + t - 1e-6, e + t + h
                cap_z = z1 - min(wall, h) / 2
            else:
                z0, z1 = e - h, e + 1e-6
                cap_z = z0 + min(wall, h) / 2
            _layered_solid(bm, ring_out, ring_in, z1 - z0, z_center=(z0 + z1) / 2)
            ch = m["p_cup_hole"]
            if ch > 0:
                cap_hole = _offset_circle(cx, cy, min(ch, r * 0.9), 24) if ch < r * 0.95 else None
                if cap_hole is not None:
                    _layered_solid(bm, _offset_circle(cx, cy, r * 1.001, 24), cap_hole, min(wall, h),
                                   z_center=cap_z)
    # nervuras radiais na borda
    nr = m["p_ribs"]
    if nr > 0 and m["p_rib_h"] > 0 and m["p_rib_w"] > 0 and m["p_rib_len"] > 0:
        ro = r_out * 0.995
        ri = max(ro - m["p_rib_len"], (c_max if center else 0.0) + eps * 4)
        if ro > ri:
            es = [elev(ri + (ro - ri) * j / 8) for j in range(9)]
            zb = min(es) + t - 1e-6
            zt = max(es) + t + m["p_rib_h"]
            w = m["p_rib_w"] / ((ri + ro) / 2)
            for j in range(nr):
                c = 2 * math.pi * j / nr
                _sector_prism(bm, ri, ro, c - w / 2, c + w / 2, zb, zt, 2)
    _finish(bm, mesh)


BUILDERS = {
    'CLUTCH_HUB': build_clutch_hub, 'FRICTION': build_friction_disc, 'SEPARATOR': build_separator,
    'BASKET': build_basket, 'PRESSURE': build_pressure_plate,
}

def _keys():
    from .properties import MECH_ObjectProps
    return tuple(k[3:] for k in MECH_ObjectProps.__annotations__
                 if k.startswith("cl_") and not k.endswith(("_radius", "_addendum", "_dedendum")))


KEYS = _keys()


def raw_spec(m):
    d = {k: getattr(m, "cl_" + k) for k in KEYS}
    d["thickness"] = m.thickness
    return d


def spec_of(m):
    return sanitize(raw_spec(m))


def sanitize(d):
    """Limita as medidas para a peça nunca ficar degenerada (raios zero, furo maior que a peça,
    furos se sobrepondo...). Medidas impossíveis viram o valor possível mais próximo."""
    d = dict(d)
    big = max(d["r_out"], d["r_in"], d["boss_r"], 1e-3)
    eps = big * 0.002
    d["thickness"] = max(d["thickness"], eps)
    d["r_out"] = max(d["r_out"], eps * 10)
    d["r_in"] = min(max(d["r_in"], 0.0), d["r_out"] - eps * 2)
    if d["r_in"] < eps:
        d["r_in"] = 0.0
    for k in ("tab_h", "spl_h", "groove_w", "wall", "base", "post_r", "post_h", "post_hole", "bore_r", "slot_d"):
        d[k] = max(d[k], 0.0)
    d["depth"] = max(d["depth"], eps * 2)
    if d["tab_h"] < eps:
        d["tab_count"] = 0
    if d["spl_h"] < eps:
        d["spl_count"] = 0
    if d["post_r"] < eps:
        d["post_count"] = 0
    if d["post_hole"] < eps or d["post_hole"] >= d["post_r"] * 0.85:
        d["post_hole"] = 0.0
    if d["bore_r"] < eps:
        d["bore_r"] = 0.0
    for g in ("gear", "gear2"):
        d[g + "_module"] = max(d[g + "_module"], eps * 0.25)
        d[g + "_w"] = max(d[g + "_w"], eps)
        for k in ("_gap", "_hub", "_hole_r", "_hole_pos"):
            d[g + k] = max(d[g + k], 0.0)
        if d[g + "_hole_r"] < eps * 3:
            d[g + "_holes"] = 0
    for k in ("sleeve_r", "sleeve_len", "base_r", "dplate_r", "dplate_t", "rivet_r", "rivet_pos", "hf_r", "hf_t",
              "hf_recess_r", "hf_recess_d", "hf_hole_r", "hf_hole_pos", "p_rim", "p_slope", "p_cup_wall",
              "p_cup_hole", "p_rib_h", "p_rib_w", "p_rib_len", "p_hole_r", "p_hole_pos"):
        d[k] = max(d[k], 0.0)
    d["dplate_t"] = max(d["dplate_t"], eps)
    if d["rivet_r"] < eps * 2:
        d["rivets"] = 0
    if d["p_hole_r"] < eps * 3:
        d["p_holes"] = 0
    if d["hf_hole_r"] < eps * 3:
        d["hf_holes"] = 0
    d["hf_t"] = max(d["hf_t"], eps)
    d["_eps"] = eps
    return d


def _fit_posts(k, pos, pr, r_lo, r_hi):
    """Posição e raio das torres/furos para caberem entre r_lo e r_hi sem se encostarem."""
    if k <= 0 or pr <= 0 or r_hi - r_lo <= 0:
        return 0, 0.0, 0.0
    pr = min(pr, (r_hi - r_lo) / 2 * 0.8)
    pos = min(max(pos, r_lo + pr * 1.15), r_hi - pr * 1.15)
    if k > 1:
        pr = min(pr, pos * math.sin(math.pi / k) * 0.85)
    if pr <= (r_hi - r_lo) * 0.01 or pos - pr <= r_lo or pos + pr >= r_hi:
        return 0, 0.0, 0.0
    return k, pos, pr


def build(mesh, kind, m):
    BUILDERS[kind](mesh, spec_of(m))
