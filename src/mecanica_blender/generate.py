"""Malhas geradas pelo addon (engrenagem, cremalheira, eixo) que se refazem quando os
valores da peça mudam no painel."""
import math

import bpy
from bpy.app.handlers import persistent

from . import gears, parts

GEN_FLAG = "mech_generated"
_busy = set()


def is_generated(obj):
    """A malha do objeto é do addon (e não uma malha própria escolhida pelo usuário)?"""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return False
    if obj.data.get(GEN_FLAG):
        return True
    if obj.data.get("mech_custom"):
        return False
    # cenas feitas com versões anteriores: malhas geradas tinham estes nomes
    m = obj.mech
    if m.gen_kind == 'NONE' and m.role in {'GEAR', 'RACK'}:
        name = obj.data.name
        if name.startswith(("Engrenagem_", "Coroa_", "Cremalheira")):
            return True
    return False


def kind_for(obj):
    m = obj.mech
    if m.gen_kind != 'NONE':
        return m.gen_kind
    if m.role == 'GEAR':
        return 'GEAR'
    if m.role == 'RACK':
        return 'RACK'
    return 'NONE'


def side_spec(m, p):
    if not getattr(m, p + "_on"):
        return None
    return dict(mode=getattr(m, p + "_mode"), count=getattr(m, p + "_count"), height=getattr(m, p + "_height"),
                r_in=getattr(m, p + "_r_in"), r_out=getattr(m, p + "_r_out"), width=getattr(m, p + "_width"))


def gear_kwargs(m):
    """Parâmetros de build_gear a partir das propriedades da peça (ou de um operador com os mesmos nomes)."""
    return dict(
        teeth=m.teeth, module=m.module, thickness=max(m.thickness, 1e-4), bore=m.gen_bore,
        pressure_deg=m.gen_pressure, internal=m.internal, rim=m.gen_rim,
        backlash=m.module * m.gen_backlash / 100.0, bore_type=m.gen_bore_type, bore_param=m.gen_bore_param,
        shift=0.0 if m.internal else m.shift, head=m.gen_head, undercut=m.gen_undercut,
        clearance=m.gen_clearance, samples=m.gen_samples,
        both=m.both_teeth and not m.internal, inner_teeth=m.inner_teeth, inner_module=m.inner_module,
        inner_pressure=m.inner_pressure,
        inner_backlash=(m.inner_module or m.module) * m.inner_backlash / 100.0,
        inner_clearance=m.inner_clearance, inner_head=m.inner_head,
        inner_profile=m.inner_profile, inner_slot=m.inner_slot, inner_angle=m.inner_angle,
        skew=m.gen_skew, cone=m.gen_cone, crown=m.gen_crown,
        front=side_spec(m, "sf"), back=side_spec(m, "sb"), base=m.gen_base, body=body_spec(m))


def body_spec(m):
    if not m.body_on:
        return None
    from .properties import BODY_SIDE_KEYS

    def side(prefix):
        return {k: getattr(m, prefix + "_" + k) for k in BODY_SIDE_KEYS}
    front = side("bf")
    return dict(front=front, back=dict(front) if m.body_mirror else side("bk"), open=m.body_open,
                ribs=m.rib_count, rib_w=m.rib_width, holes=m.hole_count, hole_r=m.hole_radius, hole_pos=m.hole_pos,
                hole_shape=m.hole_shape, hole_spoke=m.hole_spoke_w, hole_corner=m.hole_corner, hole_angle=m.hole_angle)


SECTION_KEYS = ("kind", "length", "radius", "radius_end", "count", "depth", "teeth", "module", "pressure", "skew",
                "width", "groove_shape", "position", "pitch", "left", "edge_start", "edge_start_size",
                "edge_end", "edge_end_size", "g_dim_mode", "g_head", "g_clearance", "g_backlash", "g_shift",
                "g_undercut", "g_samples", "g_cone")


def sections_of(m):
    return [{k: getattr(s_, k) for k in SECTION_KEYS} for s_ in m.shaft_sections]


def build(mesh, obj, kind):
    m = obj.mech
    if kind == 'GEAR':
        info = gears.build_gear(mesh, **gear_kwargs(m)) or {}
        faces = [float(info.get("face_f", 0.0)), float(info.get("face_b", 0.0))]
        if list(obj.get("mech_face", [0.0, 0.0])) != faces:
            obj["mech_face"] = faces      # onde ficam as laterais (para a embreagem de garras)
        if m.fg_on and not m.internal:
            from . import shift
            shift.apply_fork_groove(mesh, m)
    elif kind == 'RACK':
        length = gears.build_rack(mesh, m.teeth, m.module, max(m.thickness, 1e-4), m.gen_height,
                                  m.gen_pressure, backlash=m.module * m.gen_backlash / 100.0,
                                  clearance=m.gen_clearance, head=m.gen_head)
        if abs(m.rack_length - length) > 1e-9:
            m.rack_length = length
    elif kind == 'SHAFT':
        if len(m.shaft_sections):
            total = gears.build_shaft_sections(mesh, sections_of(m), m.axis, m.shaft_bore)
            if abs(m.thickness - total) > 1e-9:
                m.thickness = total
        elif m.shaft_bore > 0:
            gears.build_shaft_sections(mesh, [dict(kind='CYL', length=max(m.thickness, 1e-4), radius=m.radius)],
                                       m.axis, m.shaft_bore)
        else:
            parts.build_shaft(mesh, m.radius, max(m.thickness, 1e-4), m.axis)
    elif kind == 'SPROCKET':
        rp = gears.build_sprocket(mesh, m.teeth, m.spr_pitch, m.spr_roller, max(m.thickness, 1e-4), m.gen_bore,
                                  m.gen_bore_type, m.gen_bore_param, m.spr_phase, opts=gears.wheel_opts(m))
        if abs(m.radius - rp) > 1e-9:
            m.radius = rp
    elif kind == 'PULLEY':
        if m.pl_profile == 'TIMING':
            r = m.teeth * m.pl_pitch / (2 * math.pi)
            if abs(m.radius - r) > 1e-9:
                m.radius = r
        gears.build_pulley(mesh, m.pl_profile, m.radius, max(m.thickness, 1e-4), m.pl_groove, m.pl_flange,
                           m.gen_bore, m.gen_bore_type, m.gen_bore_param, m.teeth, m.spr_phase,
                           opts=gears.wheel_opts(m))
    elif kind in {'CLUTCH_HUB', 'FRICTION', 'SEPARATOR', 'BASKET', 'PRESSURE'}:
        from . import clutch
        clutch.build(mesh, kind, m)
        if kind == 'BASKET' and m.cl_gear_on:
            r = (m.cl_gear_teeth / 2.0 + m.cl_gear_shift) * m.cl_gear_module
            if abs(m.radius - r) > 1e-12:
                m.radius = r                      # raio primitivo (para conexões de engrenagem)
    elif kind == 'BALANCER':
        parts.build_balancer(mesh, max(m.bal_length, 1e-4), m.bal_shaft_r, m.bal_weights, m.bal_w_r, m.bal_w_span,
                             m.bal_w_t, m.bal_w_gap, m.bal_w_off, m.bal_phase, m.bal_teeth, m.bal_module,
                             m.bal_gear_w, m.bal_gear_pos, m.bal_gear_rot, no_shaft=m.bal_hide_shaft)
        if m.bal_teeth >= 3:
            r = m.bal_teeth * m.bal_module / 2.0
            if abs(m.radius - r) > 1e-12:
                m.radius = r
    elif kind in {'SHIFT_CLAW', 'STOPPER'}:
        from . import shift
        (shift.build_shift_claw if kind == 'SHIFT_CLAW' else shift.build_stopper)(mesh, m)
    elif kind in {'DRUM', 'FORK', 'SHIFT_SHAFT'}:
        from . import shift
        if kind == 'DRUM':
            shift.build_drum(mesh, m)
        elif kind == 'FORK':
            shift.build_fork(mesh, m)
        else:
            shift.build_shift_shaft(mesh, m)
            if abs(m.radius - m.ss_r) > 1e-12:
                m.radius = m.ss_r
    elif kind in {'CAMSHAFT', 'VALVE', 'ROCKER', 'PUSHROD'}:
        from . import valvetrain
        {'CAMSHAFT': valvetrain.build_camshaft, 'VALVE': valvetrain.build_valve,
         'ROCKER': valvetrain.build_rocker, 'PUSHROD': valvetrain.build_pushrod}[kind](mesh, m)
    elif kind == 'SPRING':
        from . import springs
        springs.build_spring(mesh, m, springs.current_length(obj))
    elif kind in {'TIRE', 'RIM'}:
        from . import wheels
        if kind == 'TIRE':
            wheels.build_tire(mesh, m)
        else:
            wheels.build_rim(mesh, m)
        r = wheels.outer_radius(m)
        if abs(m.radius - r) > 1e-12:
            m.radius = r
    elif kind in {'CHAIN', 'BELT'}:
        from . import loops
        loops.update_loop(obj, rebuild=True)
    else:
        return False
    mesh[GEN_FLAG] = True
    return True


def regenerate(obj, force=False):
    """Refaz a malha do objeto com os valores atuais. Retorna True se refez."""
    if obj is None or obj.name in _busy:
        return False
    if not force and not is_generated(obj):
        return False
    kind = kind_for(obj)
    if kind == 'NONE':
        return False
    _busy.add(obj.name)
    try:
        m = obj.mech
        if m.gen_kind != kind:
            m.gen_kind = kind
        if kind == 'GEAR':
            r = (m.teeth / 2.0 + (0.0 if m.internal else m.shift)) * m.module
            if abs(m.radius - r) > 1e-9:
                m.radius = r
        mesh = obj.data
        if mesh is None or obj.type != 'MESH':
            return False
        if mesh.library is not None:
            return False
        build(mesh, obj, kind)
        mesh["mech_rev"] = MESH_REV
        if "mech_gen_error" in obj:
            del obj["mech_gen_error"]
        from . import solver
        solver._mesh_cache.clear()
        return True
    except Exception as e:  # parâmetros impossíveis: mantém a malha anterior e mostra o aviso
        obj["mech_gen_error"] = str(e)
        print("[Mecânica] não foi possível refazer a malha de %s: %s" % (obj.name, e))
        return False
    finally:
        _busy.discard(obj.name)


def new_generated_mesh(obj, kind):
    """Cria uma malha nova gerada pelo addon para o objeto (ex.: voltar de uma malha própria)."""
    mesh = bpy.data.meshes.new(obj.name)
    obj.mech.gen_kind = kind
    old = obj.data
    obj.data = mesh
    regenerate(obj, force=True)
    if old is not None and old.users == 0:
        bpy.data.meshes.remove(old)
    return mesh


# ------------------------------------------------------------------ correção de malhas antigas

MESH_REV = 2      # 2: estrias do eixo fechando certo na emenda (antes a última estria saía torta)


def fix_old_meshes():
    """Refaz, uma vez, as malhas geradas por versões antigas que tinham defeito (eixo estriado)."""
    fixed = []
    for obj in bpy.data.objects:
        try:
            if obj.type != 'MESH' or obj.data is None or obj.data.library is not None:
                continue
            if obj.data.get("mech_rev", 0) >= MESH_REV or not is_generated(obj):
                continue
            if kind_for(obj) == 'SHAFT' and any(s_.kind == 'SPLINE' for s_ in obj.mech.shaft_sections):
                if regenerate(obj):
                    fixed.append(obj.name)
            obj.data["mech_rev"] = MESH_REV
        except Exception as e:
            print("[Mecânica] correção de malha de %s: %s" % (obj.name, e))
    if fixed:
        print("[Mecânica] malhas corrigidas: %s" % ", ".join(fixed))
    return fixed


@persistent
def _fix_on_load(*args):
    fix_old_meshes()


def register():
    bpy.app.handlers.load_post.append(_fix_on_load)


def unregister():
    if _fix_on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_fix_on_load)
