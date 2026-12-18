"""Operadores do balanceiro, do trambulador e do garfo seletor, e a montagem automática
da seleção de marchas (trambulador + garfos + conexões) a partir das engrenagens deslizantes."""
import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from . import generate, shift, solver
from .operators import new_link

NAMES = {'BALANCER': "Balanceiro", 'DRUM': "Trambulador", 'FORK': "Garfo_seletor", 'SHIFT_SHAFT': "Eixo_cambio",
         'SHIFT_CLAW': "Garra_selecao", 'STOPPER': "Alavanca_limitadora"}
ROLES = {'BALANCER': 'ROTOR', 'DRUM': 'ROTOR', 'FORK': 'SLIDER', 'SHIFT_SHAFT': 'ROTOR', 'SHIFT_CLAW': 'ROTOR',
         'STOPPER': 'ROTOR'}


def make_part(context, kind, values=None, matrix=None, name=None, coll=None):
    coll = coll or context.collection
    me = bpy.data.meshes.new(name or NAMES[kind])
    me[generate.GEN_FLAG] = True
    obj = bpy.data.objects.new(name or NAMES[kind], me)
    coll.objects.link(obj)
    m = obj.mech
    generate._busy.add(obj.name)
    try:
        m.gen_kind = kind
        m.axis = 'Z'
        m.axis_space = 'LOCAL'
        for k, v in (values or {}).items():
            setattr(m, k, v)
        if kind == 'FORK' and 'fk_origin' not in (values or {}):
            m.fk_origin = 'CLAW'                      # garfo novo: origem no centro da garra
        if kind == 'DRUM' and not len(m.drum_tracks):
            # exemplo de caixa de 5 marchas (1-N-2-3-4-5): um garfo para 1ª/3ª, um para 2ª, um para 4ª/5ª
            demo = ((-0.025, (-0.005, 0, 0, 0.005, 0, 0)), (0.0, (0, 0, 0.005, 0, 0, 0)),
                    (0.025, (0, 0, 0, 0, -0.005, 0.005)))
            for i, (z, offs) in enumerate(demo):
                t = m.drum_tracks.add()
                t.name = "Garfo %d" % (i + 1)
                t.z = z
                t.angle = math.radians(-60.0 * i)
                for k, v in enumerate(offs):
                    t.offsets[k] = v
    finally:
        generate._busy.discard(obj.name)
    generate.regenerate(obj, force=True)
    if matrix is not None:
        obj.matrix_world = matrix
    context.view_layer.update()
    m.role = ROLES[kind]
    solver.capture_rest(obj)
    return obj


class _AddBase:
    bl_options = {'REGISTER', 'UNDO'}
    kind = 'BALANCER'

    def execute(self, context):
        for o in context.selected_objects:
            o.select_set(False)
        M = Matrix.Translation(context.scene.cursor.location)
        obj = make_part(context, self.kind, matrix=M)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_balancer(_AddBase, bpy.types.Operator):
    """Eixo balanceiro: contrapeso excêntrico que gira para cancelar a vibração do motor"""
    bl_idname = "mech.add_balancer"
    bl_label = "Balanceiro"
    kind = 'BALANCER'


class MECH_OT_add_drum(_AddBase, bpy.types.Operator):
    """Trambulador: tambor com canaletas que movem os garfos seletores conforme a marcha"""
    bl_idname = "mech.add_drum"
    bl_label = "Trambulador"
    kind = 'DRUM'


def _drum_of(context):
    o = context.active_object
    if o is not None and o.mech.gen_kind == 'DRUM':
        return o
    ds = [o for o in context.selected_objects if o.mech.gen_kind == 'DRUM']
    return ds[0] if len(ds) == 1 else None


def _star_end(drum):
    """Ponta do tambor onde ficam os pinos/estrela (+1 = +Z)."""
    m = drum.mech
    return 1.0 if (not m.dr_star or m.dr_star_side == 'POS') else -1.0


def _end_face(drum):
    """Z (local) da face onde a garra trabalha: além da estrela, se houver."""
    from . import shift
    m = drum.mech
    sg = _star_end(drum)
    z = sg * m.dr_length / 2.0
    if m.dr_star:
        rs, t, dep, zc = shift.star_dims(m)
        z = zc + sg * t / 2.0
    return z


def _pins(drum):
    """(raio do círculo dos pinos, raio do pino, comprimento, ângulos) na ponta de trabalho do tambor."""
    from . import shift
    dm = drum.mech
    if dm.dr_star and dm.dr_star_pins:
        rs, t, dep, zc = shift.star_dims(dm)
        return shift.star_pin_circle(dm), max(dm.dr_pin_r, rs * 0.07), max(dm.dr_pin_len, t), shift.star_pin_angles(dm)
    n = max(2, dm.dr_positions)
    rc = min(dm.dr_pin_circle, dm.dr_radius - dm.dr_pin_r)
    return rc, dm.dr_pin_r, dm.dr_pin_len, [(k - shift.neutral(dm)) * dm.dr_step for k in range(n)]


def shaft_angle_for(drum):
    """Ângulo (local do tambor) onde fica o eixo de câmbio: alinhado com um pino, para a frente da garra
    (dobra da chapa) chegar nesse pino."""
    rc, pr, pl, angs = _pins(drum)
    cand = [((a + math.pi) % (2 * math.pi) - math.pi) for a in (angs or [0.0])]
    return min(cand, key=abs)


def claw_lift_default():
    """Altura padrão da garra acima do braço (espaço da mola da garra)."""
    import types
    from . import shift
    return shift.claw_lift_auto(types.SimpleNamespace(sc_spring_wire=0.0, sc_t=0.0025, sc_spring_gap=0.15,
                                                      sc_spring_turns=2.5))


def make_claw(context, shaft, drum=None):
    """Garra de seleção: placa em forma de garra no pino da ponta do braço, do mesmo lado do braço que a mola
    de retorno do eixo (como na peça original). A boca da garra abraça um pino do trambulador; a mola da garra
    fica entre o braço e a garra, com uma perna na orelha do braço e a outra na garra."""
    import types
    from . import shift, generate
    sm = shaft.mech
    SW = shaft.matrix_world
    t = 0.0025
    at = max(sm.ss_arm_t, 1e-4)
    w2 = sm.ss_arm_w / 2.0
    pr_claw = 0.0025
    cs = 1.0 if sm.ss_spring_pos >= sm.ss_arm_pos else -1.0      # lado da garra (o mesmo da mola)
    pin_r = 0.0025
    rc = None
    if drum is not None:
        rc, pin_r, pl, angs = _pins(drum)
    ri = pin_r * 1.15 + 0.0004
    lift = claw_lift_default()
    vals = dict(sc_t=t, sc_pivot_r=pr_claw, sc_jaw_r=ri, sc_lift=lift)
    tmp = types.SimpleNamespace(sc_t=t, sc_pivot_r=pr_claw, sc_jaw_r=ri, sc_jaw_band=0.0, sc_body_r=0.0,
                                sc_reach=0.0, sc_lift=lift, sc_springs=True)
    d = shift.claw_dims(tmp)
    xj, rb = d['xj'], d['rb']
    if drum is not None:
        # braço apontando para o pino do trambulador; o centro da boca fica em cima do pino
        dl = SW.inverted() @ drum.matrix_world.translation
        dxy = Vector((dl.x, dl.y))
        Dp = dxy.length - rc
        sm.ss_arm_angle = math.atan2(dxy.y, dxy.x)
        piv_d = Dp - xj
        sm.ss_arm_len = max(piv_d, sm.ss_r * 3.0)
    else:
        piv_d = sm.ss_arm_len
    al = sm.ss_arm_len
    Ra = Matrix.Rotation(sm.ss_arm_angle, 4, 'Z')
    arm_dir = (Ra @ Vector((1, 0, 0))).normalized()
    # janelas no braço (se não tiver), entre o cubo e a garra
    x_a = sm.ss_r * 1.8 + 0.003
    x_b = piv_d - rb - 0.003
    tot = x_b - x_a
    if not sm.ss_window and tot > 0.006:
        sm.ss_window = True
        n = 2 if tot > 0.016 else 1
        gap = 0.003
        sm.ss_windows = n
        sm.ss_win_gap = gap
        sm.ss_win_len = (tot - gap * (n - 1)) / n
        sm.ss_win_w = sm.ss_arm_w * 0.5
        sm.ss_win_pos = (x_a + x_b) / 2.0 / max(al, 1e-6)
    sm.ss_claw = False
    sm.ss_stab = True
    sm.ss_stab_where = 'WINDOW'
    sm.ss_stab_win = 1
    sm.ss_stab_end = 'INNER'
    sm.ss_ctab = True
    sm.ss_ctab_where = 'WINDOW'
    sm.ss_ctab_win = 0
    sm.ss_ctab_end = 'OUTER'
    sm.ss_ctab_dir = 'UP' if cs > 0 else 'DOWN'
    if not sm.ss_window:
        sm.ss_ctab_where = 'EDGE'
        sm.ss_ctab_side = 'NEG'
        sm.ss_ctab_pos = max(piv_d - rb - 0.006, sm.ss_r * 3.0)
    ct = [tb for tb in shift.arm_tabs(sm, al, w2, sm.ss_r) if tb['kind'] == 'CLAW']
    # referencial da garra: X = braço, Z = para o lado da mola, origem no pino (logo acima do braço)
    za_c = sm.ss_arm_pos + cs * (at / 2.0 + lift + t / 2.0)
    piv = arm_dir * piv_d + Vector((0, 0, za_c))
    X = arm_dir
    Z = Vector((0, 0, cs))
    Y = Z.cross(X)
    Ml = Matrix.Translation(piv) @ Matrix((X, Y, Z)).transposed().to_4x4()
    if ct:
        tl = Ra @ Vector((ct[0]['x'], ct[0]['y'], 0.0))
        loc = Ml.inverted() @ Vector((tl.x, tl.y, za_c))
        vals["sc_spring_ang"] = math.atan2(loc.y, loc.x)
        vals["sc_spring_leg"] = max(Vector((loc.x, loc.y)).length + 0.001, 0.004)
    claw = make_part(context, 'SHIFT_CLAW', values=vals, matrix=SW @ Ml)
    # orelha da mola da garra: sobe do braço até a perna 1
    path, wr, z0, z1 = shift.claw_spring_path(claw.mech)
    sm.ss_ctab_h = max(z0 + t / 2.0 + lift + wr * 1.5, 0.0015)
    generate.regenerate(shaft)
    l = new_link(context.scene, 'ATTACH', shaft, claw)
    l.name = "%s preso em %s" % (claw.name, shaft.name)
    return claw


class MECH_OT_refresh_custom_mesh(bpy.types.Operator):
    """Refaz a peça com a malha própria atual (use depois de editar a sua malha)"""
    bl_idname = "mech.refresh_custom_mesh"
    bl_label = "Atualizar com a malha própria"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from . import generate
        o = context.active_object
        if o is None or o.mech.gen_kind not in ('SHIFT_CLAW', 'SHIFT_SHAFT'):
            return {'CANCELLED'}
        generate.regenerate(o, force=True)
        return {'FINISHED'}


class MECH_OT_add_shift_shaft(bpy.types.Operator):
    """Eixo de troca de marcha (moto): ponta estriada do pedal, braço, garra de seleção (peça), janela do
    batente e mola de retorno. Com o trambulador selecionado, fica na ponta dos pinos/estrela e já ligado
    (o trambulador mexe o pedal e, escolhendo 'Pedal' no trambulador, o pedal troca as marchas)"""
    bl_idname = "mech.add_shift_shaft"
    bl_label = "Eixo de câmbio (pedal)"
    bl_options = {'REGISTER', 'UNDO'}

    claw: bpy.props.BoolProperty(name="Garra de seleção como peça", default=True)
    stopper: bpy.props.BoolProperty(name="Alavanca limitadora com mola", default=True)

    def execute(self, context):
        drum = _drum_of(context)
        for o in context.selected_objects:
            o.select_set(False)
        if drum is not None:
            dm = drum.mech
            DW = drum.matrix_world
            sc = DW.to_scale().x or 1.0
            sg = _star_end(drum)
            arm = max(0.045, dm.dr_radius * 2.05) / sc
            th = shaft_angle_for(drum)
            v = {"ss_arm_len": arm, "ss_arm_angle": math.pi}
            rc, pr, pl, angs = _pins(drum)
            face = _end_face(drum)
            # garra na altura dos pinos; braço logo acima dela; eixo com a ponta de dentro antes do braço
            # garra na altura dos pinos; o braço fica depois dela (mais longe do tambor) e o eixo corre ao lado
            # do tambor (a garra e a mola ficam do mesmo lado do braço, como na peça original)
            claw_z = face + sg * (pl * 0.6)
            arm_z = claw_z + sg * (0.0025 / 2 + claw_lift_default() + 0.003 / 2)
            z_org = arm_z + sg * 0.010                     # ss_arm_pos padrão = 10 mm
            Ml = Matrix.Rotation(th, 4, 'Z') @ Matrix.Translation((arm, 0.0, z_org))
            if sg > 0:
                Ml = Ml @ Matrix.Rotation(math.pi, 4, 'X')
            obj = make_part(context, 'SHIFT_SHAFT', values=v, matrix=DW @ Ml)
            l = new_link(context.scene, 'SHIFT_SHAFT', drum, obj)
            l.name = "%s → %s" % (drum.name, obj.name)
            dm.dr_pedal = obj
            if self.claw:
                make_claw(context, obj, drum)
            if self.stopper:
                make_stopper(context, drum)
        else:
            obj = make_part(context, 'SHIFT_SHAFT', matrix=Matrix.Translation(context.scene.cursor.location))
            if self.claw:
                make_claw(context, obj)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        solver.invalidate()
        return {'FINISHED'}


def make_stopper(context, drum):
    """Alavanca limitadora: rolete no vale da posição atual (no plano da estrela), pivô por fora da estrela
    (o braço não passa por cima dos pinos), mola de tração puxando o rolete para dentro."""
    from . import shift, generate
    dm = drum.mech
    if not dm.dr_star:
        dm.dr_star = True
        generate.regenerate(drum)
    DW = drum.matrix_world
    rs, t, dep, zc = shift.star_dims(dm)
    st_t = max(t * 0.8, 0.002)
    # a placa fica entre o tambor e a estrela (a garra trabalha por fora, nos pinos)
    if dm.dr_star_gap < st_t + 0.0008:
        dm.dr_star_gap = st_t + 0.0008
        generate.regenerate(drum)
        rs, t, dep, zc = shift.star_dims(dm)
    sg = 1.0 if zc > 0 else -1.0
    roll_r = max(rs * 0.22, 0.002)
    L = max(rs * 1.35, 0.012)
    W = max(roll_r * 2.6, 0.006)
    vals = dict(st_len=L, st_w=W, st_t=st_t, st_boss_r=W * 0.7, st_hole_r=W * 0.3, st_roll_r=roll_r,
                st_roll_w=t * 1.05, st_tab_len=W * 0.9)
    d = dm.dr_stop_dir
    rr = shift.star_radius(dm, d) + roll_r
    radial = Vector((math.cos(d), math.sin(d), 0.0))
    tangent = Vector((-math.sin(d), math.cos(d), 0.0))
    roll_c = radial * rr + Vector((0, 0, zc))
    dirp = (tangent * 0.85 + radial * 0.55).normalized()
    piv = roll_c + dirp * L
    piv.z = zc - sg * (vals["st_roll_w"] / 2 + st_t / 2)
    X = (Vector((roll_c.x, roll_c.y, 0)) - Vector((piv.x, piv.y, 0))).normalized()
    Z = Vector((0, 0, sg))                       # rolete (+Z local) sobe da placa para a estrela
    Y = Z.cross(X)
    # orelha do lado de fora (longe do tambor)
    vals["st_tab_side"] = 'POS' if Y.dot(radial) > 0 else 'NEG'
    M = Matrix.Translation(piv) @ Matrix((X, Y, Z)).transposed().to_4x4()
    st = make_part(context, 'STOPPER', values=vals, matrix=DW @ M)
    l = new_link(context.scene, 'DETENT', drum, st)
    l.name = "%s → %s" % (drum.name, st.name)
    # mola: puxa a orelha no sentido que empurra o rolete para dentro da estrela
    tab_l = shift.stopper_tab_local(st.mech)
    tab_w = st.matrix_world @ tab_l
    # para que lado a orelha anda quando o rolete é empurrado para fora (subindo no pico)?
    SWm = st.matrix_world
    pivw = SWm.translation
    zw = (SWm.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
    rollw = SWm @ Vector((L, 0, 0))
    outw = (rollw - DW.translation)
    outw = outw - zw * outw.dot(zw)
    w = 1.0 if zw.cross(rollw - pivw).dot(outw) > 0 else -1.0
    v_tab = (zw.cross(tab_w - pivw) * w).normalized()
    slen = L * 1.3
    base = tab_w - v_tab * slen                  # a mola estica quando o rolete sobe no pico
    zax = (tab_w - base).normalized()
    xax = zax.orthogonal().normalized()
    yax = zax.cross(xax)
    Ms = Matrix.Translation(base) @ Matrix((xax, yax, zax)).transposed().to_4x4()
    from .operators_vehicle import _make
    sp = _make(context, 'SPRING', dict(sp_r=W * 0.22, sp_wire=max(W * 0.06, 0.0004), sp_turns=12.0, sp_dead=0.0,
                                      sp_hooks=True, sp_free=slen), Ms, "Mola_limitador")
    sp.mech.role = 'NONE'
    sp.mech.sp_target = st
    sp.mech.sp_target_x = tab_l.x
    sp.mech.sp_target_y = tab_l.y
    sp.mech.sp_target_z = 0.0
    # ponta fixa posicionável (coordenadas do mundo; dá para escolher a carcaça no painel)
    sp.mech["sp_anchor_on"] = True
    from . import springs
    springs.set_anchor_world(sp, base.copy())
    return st


class MECH_OT_add_stopper(bpy.types.Operator):
    """Alavanca limitadora (deslizador da estrela) com mola: selecione o trambulador e clique. Liga a
    estrela do trambulador se ela estiver desligada"""
    bl_idname = "mech.add_stopper"
    bl_label = "Alavanca limitadora"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _drum_of(context) is not None

    def execute(self, context):
        st = make_stopper(context, _drum_of(context))
        for o in context.selected_objects:
            o.select_set(False)
        st.select_set(True)
        context.view_layer.objects.active = st
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_shift_claw(bpy.types.Operator):
    """Garra de seleção (catraca) presa no braço do eixo de câmbio selecionado"""
    bl_idname = "mech.add_shift_claw"
    bl_label = "Garra de seleção"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind == 'SHIFT_SHAFT'

    def execute(self, context):
        sh = context.active_object
        drum = None
        for l in context.scene.mech.links:
            if l.link_type == 'SHIFT_SHAFT' and l.target == sh:
                drum = l.source
        c = make_claw(context, sh, drum)
        for o in context.selected_objects:
            o.select_set(False)
        c.select_set(True)
        context.view_layer.objects.active = c
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_fork(_AddBase, bpy.types.Operator):
    """Garfo seletor: corre numa haste e empurra a engrenagem deslizante"""
    bl_idname = "mech.add_fork"
    bl_label = "Garfo seletor"
    kind = 'FORK'


def _hub_w(f):
    """Centro do cubo do garfo (eixo da haste) no mundo, seja qual for a origem do objeto."""
    return f.matrix_world @ shift.fork_hub_local(f.mech)


def _place_fork(f, H, u, Zf, dist):
    """Garfo com o cubo em H, braço na direção u, haste ao longo de Zf, distância haste–engrenagem dist."""
    fm = f.mech
    fm.fk_dist = dist
    M = Matrix.Translation(H) @ Matrix((u, Zf.cross(u), Zf)).transposed().to_4x4() @ \
        Matrix.Diagonal(f.matrix_world.to_scale()).to_4x4()
    f.matrix_world = M @ Matrix.Translation(-shift.fork_hub_local(fm))


def _drum(context):
    o = context.active_object
    return o if o is not None and o.mech.gen_kind == 'DRUM' else None


class MECH_OT_drum_track_add(bpy.types.Operator):
    """Nova canaleta no trambulador"""
    bl_idname = "mech.drum_track_add"
    bl_label = "Adicionar canaleta"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _drum(context) is not None

    def execute(self, context):
        o = _drum(context)
        m = o.mech
        t = m.drum_tracks.add()
        t.name = "Garfo %d" % len(m.drum_tracks)
        zs = [x.z for x in m.drum_tracks][:-1]
        t.z = (max(zs) + m.dr_groove_w * 3) if zs else 0.0
        m.drum_active = len(m.drum_tracks) - 1
        generate.regenerate(o)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_drum_track_remove(bpy.types.Operator):
    """Remove a canaleta escolhida"""
    bl_idname = "mech.drum_track_remove"
    bl_label = "Remover canaleta"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = _drum(context)
        return o is not None and len(o.mech.drum_tracks) > 0

    def execute(self, context):
        o = _drum(context)
        m = o.mech
        i = min(max(m.drum_active, 0), len(m.drum_tracks) - 1)
        m.drum_tracks.remove(i)
        m.drum_active = max(0, i - 1)
        generate.regenerate(o)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_drum_goto(bpy.types.Operator):
    """Põe o trambulador nesta posição (com 'Gravar automático' ligado, grava o keyframe)"""
    bl_idname = "mech.drum_goto"
    bl_label = "Ir para a posição"
    bl_options = {'REGISTER', 'UNDO'}
    position: IntProperty(default=0, min=0)

    @classmethod
    def poll(cls, context):
        return _drum(context) is not None

    def execute(self, context):
        o = _drum(context)
        o.mech.dr_pos = float(self.position)
        ts = context.scene.tool_settings
        if ts.use_keyframe_insert_auto:
            o.keyframe_insert("mech.dr_pos", frame=context.scene.frame_current)
        solver.invalidate()
        return {'FINISHED'}


def _partner_dir(g, G, ag):
    """Direção (perpendicular ao eixo) da engrenagem que engrena com g, ou None."""
    best = None
    try:
        tg = solver.toothings(g)
    except Exception:
        tg = []
    if not tg:
        return None
    rg = max(t["radius"] for t in tg if t.get("ext", True)) if any(t.get("ext", True) for t in tg) else None
    if rg is None:
        return None
    sg = g.matrix_world.to_scale().x or 1.0
    for o in bpy.context.scene.objects:
        if o == g or o.mech.role == 'NONE':
            continue
        try:
            to = [t for t in solver.toothings(o) if t.get("ext", True)]
        except Exception:
            continue
        if not to:
            continue
        OW = o.matrix_world
        ao = (OW.to_3x3().normalized() @ solver.AXIS_VEC[o.mech.axis]).normalized()
        if abs(ao.dot(ag)) < 0.95:
            continue
        so = OW.to_scale().x or 1.0
        for t in to:
            c = OW @ (solver.AXIS_VEC[o.mech.axis] * t.get("z", 0.0))
            d = c - G
            ax = d.dot(ag)
            perp = d - ag * ax
            want = rg * sg + t["radius"] * so
            err = abs(perp.length - want)
            if err < max(t["module"], 1e-4) * so * 3 and abs(ax) < (g.mech.thickness * sg + t.get("width", 0.0) * so):
                if best is None or err < best[0]:
                    best = (err, perp.normalized())
    return best[1] if best else None


def _claw_open_dir(fork, g):
    """Abertura da garra: do lado oposto à haste (0), como nos garfos de verdade. Só gira para a
    engrenagem parceira se os dentes dela entrarem no anel da garra (no plano da garra)."""
    fm = fork.mech
    FW = fork.matrix_world
    fsc = FW.to_scale().x or 1.0
    C = FW @ shift.fork_claw_local(fm)
    A = (FW.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
    r_out = fm.fk_r_out * fsc
    half_t = fm.fk_t * fsc / 2.0 * 1.6                     # sapatas são mais grossas
    rg = None
    try:
        rg = max((t["radius"] for t in solver.toothings(g) if t.get("ext", True)), default=None)
    except Exception:
        rg = None
    if rg is None:
        return 0.0
    sg = g.matrix_world.to_scale().x or 1.0
    best = None
    for o in bpy.context.scene.objects:
        if o == g or o.mech.role == 'NONE':
            continue
        try:
            to = [t for t in solver.toothings(o) if t.get("ext", True)]
        except Exception:
            continue
        OW = o.matrix_world
        ao = (OW.to_3x3().normalized() @ solver.AXIS_VEC[o.mech.axis]).normalized()
        if abs(ao.dot(A)) < 0.95:
            continue
        so = OW.to_scale().x or 1.0
        for t in to:
            c = OW @ (solver.AXIS_VEC[o.mech.axis] * t.get("z", 0.0))
            d = c - C
            ax = d.dot(A)
            perp = d - A * ax
            if abs(perp.length - (rg * sg + t["radius"] * so)) > max(t["module"], 1e-4) * so * 3:
                continue                                    # não engrena com esta engrenagem
            if abs(ax) > t.get("width", 0.0) * so / 2.0 + half_t:
                continue                                    # a parceira não chega no plano da garra
            tip = (t["radius"] + t["module"] * 1.1) * so
            if perp.length - tip < r_out and (best is None or perp.length < best[0]):
                best = (perp.length, perp.normalized())
    if best is None:
        return 0.0
    pl = FW.to_3x3().normalized().inverted() @ best[1]
    return math.atan2(pl.y, pl.x)


def _gear_root_radius(obj):
    m = obj.mech
    if m.role == 'GEAR' and not m.internal:
        return max((m.teeth / 2.0 + m.shift - 1.25) * m.module, m.module)
    return max(m.radius * 0.85, 1e-3)


class MECH_OT_shift_setup(bpy.types.Operator):
    """Cria um garfo seletor para cada engrenagem deslizante selecionada, uma canaleta no
    trambulador (objeto ativo) para cada garfo, e as conexões Trambulador → garfo → engrenagem.
    Depois é só preencher, no trambulador, quanto cada garfo anda em cada marcha"""
    bl_idname = "mech.shift_setup"
    bl_label = "Montar seleção de marchas"
    bl_options = {'REGISTER', 'UNDO'}
    make_groove: BoolProperty(name="Criar canal do garfo", default=True,
                              description="Abre o canal do garfo no meio dos dentes das engrenagens que ainda "
                                          "não têm um")

    @classmethod
    def poll(cls, context):
        return _drum(context) is not None and len(context.selected_objects) > 1

    def execute(self, context):
        scene = context.scene
        drum = _drum(context)
        gears = [o for o in context.selected_objects if o != drum and solver.dof_kind(o) == 'ROT']
        if not gears:
            self.report({'ERROR'}, "Selecione as engrenagens deslizantes e, por último, o trambulador")
            return {'CANCELLED'}
        was_on = scene.mech.enabled
        scene.mech.enabled = False
        solver.restore_rest(scene)
        context.view_layer.update()
        dm = drum.mech
        DW = drum.matrix_world
        A = (DW.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
        D = DW.translation.copy()
        sc = (DW.to_scale().x + DW.to_scale().y + DW.to_scale().z) / 3.0 or 1.0
        Rd = dm.dr_radius * sc
        warn = []
        made = 0
        created = []
        gears.sort(key=lambda g: (g.matrix_world.translation - D).dot(A))
        for g in gears:
            GW = g.matrix_world
            G = GW.translation.copy()
            ag = (GW.to_3x3().normalized() @ solver.AXIS_VEC[g.mech.axis]).normalized()
            if abs(ag.dot(A)) < 0.95:
                warn.append("%s: eixo não é paralelo ao do trambulador" % g.name)
                continue
            if g.parent is not None and g.parent.animation_data and g.parent.animation_data.drivers:
                warn.append("%s: o pai (%s) tem drivers de posição; desligue-os para o garfo comandar"
                            % (g.name, g.parent.name))
            v = (G - D) - A * (G - D).dot(A)
            dist = v.length
            if dist < 1e-6:
                warn.append("%s: está no mesmo eixo do trambulador" % g.name)
                continue
            u = v / dist
            gsc = (GW.to_scale().x + GW.to_scale().y + GW.to_scale().z) / 3.0 or 1.0
            gm = g.mech
            if self.make_groove and gm.role == 'GEAR' and not gm.internal and not gm.fg_on:
                gm.fg_on = True
                gm.fg_mode = 'TEETH'
                gm.fg_w = min(max(gm.thickness * 0.3, gm.module * 1.5), gm.thickness * 0.5)
                context.view_layer.update()
            hub_r = max(0.006, Rd * 0.45)
            sgn_ax = 1.0 if ag.dot(A) > 0 else -1.0
            if gm.role == 'GEAR' and gm.fg_on and not gm.internal:
                geo = shift.groove_geometry(gm)
                gz = geo['z'] * gsc * sgn_ax                     # centro do canal, ao longo do tambor
                r_in = geo['r_bottom'] * gsc + 0.0004
                r_out = geo['r_top'] * gsc + max(0.002, geo['r_top'] * gsc * 0.08)
                claw_t = max(geo['w'] * gsc - 0.001, geo['w'] * gsc * 0.6)
            else:
                root = _gear_root_radius(g) * gsc
                gz = 0.0
                r_in, r_out = root * 0.62, root * 0.80
                gw = gm.thickness if gm.thickness > 0 else root * 0.4
                claw_t = min(gw * 0.3, (r_out - r_in) * 1.2)
            axial = (G - D).dot(A) + gz
            fk_dist = r_out + hub_r + 0.002
            s_rod = dist - fk_dist
            pin_len = s_rod - hub_r - (Rd - dm.dr_groove_d * sc * 0.6)
            if pin_len < 0.002:
                warn.append("%s: perto demais do trambulador para caber um garfo (afaste o trambulador uns "
                            "%.0f mm)" % (g.name, (0.002 - pin_len) * 1000 + 1))
                continue
            # abertura da garra virada para a engrenagem que engrena com esta
            yl = A.cross(u)
            open_dir = 0.0
            P = D + u * s_rod + A * axial
            M = Matrix.Translation(P) @ Matrix((u, yl, A)).transposed().to_4x4()
            fork = make_part(context, 'FORK', dict(
                fk_rod_r=hub_r * 0.55, fk_hub_r=hub_r, fk_hub_len=max(claw_t * 3.0, hub_r * 2.4), fk_dist=fk_dist,
                fk_r_in=r_in, fk_r_out=r_out, fk_t=claw_t, fk_open=math.radians(150), fk_open_dir=open_dir,
                fk_arm_w=hub_r * 1.1, fk_arm_t=claw_t, fk_pin_r=hub_r * 0.3, fk_pin_len=pin_len,
                fk_pin_angle=math.pi, fk_origin='ROD'), M, name="Garfo_" + g.name)
            od = _claw_open_dir(fork, g)
            if abs(od) > 1e-9:
                fork.mech.fk_open_dir = od
            t = dm.drum_tracks.add()
            t.name = g.name
            t.z = axial / sc
            # ângulo (no tambor em repouso) em que o pino toca o tambor: direção u
            loc_u = DW.to_3x3().normalized().inverted() @ u
            t.angle = math.atan2(loc_u.y, loc_u.x)
            k = len(dm.drum_tracks) - 1
            l1 = new_link(scene, 'SHIFT_DRUM', drum, fork)
            l1.name = "Trambulador → %s" % fork.name
            l1.drum_track = k
            l2 = new_link(scene, 'FORK_SLIDE', fork, g)
            l2.name = "%s → %s" % (fork.name, g.name)
            created.append((fork, g, t))
            made += 1
        if created:
            # uma haste por eixo, como na moto; depois o pino e a canaleta apontam para o tambor
            context.view_layer.update()
            w2, _i2 = _place_rods(context, scene, drum,
                                  [(f, max(f.mech.fk_hub_r, f.mech.fk_rod_r * 1.05), 1.0, g) for f, g, _t in created])
            warn += w2
            for f, g, t in created:
                FW = f.matrix_world
                v = (D - _hub_w(f)) - A * (D - _hub_w(f)).dot(A)
                vl = FW.to_3x3().normalized().inverted() @ v
                f.mech.fk_pin_angle = math.atan2(vl.y, vl.x)
                cu = DW.to_3x3().normalized().inverted() @ (-v)
                t.angle = math.atan2(cu.y, cu.x)
                od = _claw_open_dir(f, g)
                f.mech.fk_open_dir = od
                generate.regenerate(f)
                solver.capture_rest(f)
                f.mech.fk_origin = 'CLAW'             # origem no centro da garra (não sai do lugar)
        # tambor: as canaletas antigas sem garfo continuam; as novas ficam no fim
        drum.mech.role = 'ROTOR'
        drum.mech.dr_command = True
        dm.dr_pos = float(shift.neutral(dm))
        if dm.dr_length * sc < 1e-6:
            pass
        zs = [abs(t.z) + dm.dr_groove_w for t in dm.drum_tracks]
        if zs and max(zs) * 2 > dm.dr_length:
            dm.dr_length = max(zs) * 2 + dm.dr_groove_w * 2
        generate.regenerate(drum)
        solver.capture_rest(drum)
        scene.mech.enabled = was_on
        solver.invalidate()
        if made:
            self.report({'INFO'}, "%d garfo(s) criado(s). Preencha no trambulador quanto cada garfo anda "
                                  "em cada marcha" % made)
        for w in warn:
            self.report({'WARNING'}, w)
        return {'FINISHED'} if made else {'CANCELLED'}


def _common_rod(context, scene, drum, entries, L_target=None, avoid=(), th_fixed=None, dry=False):
    """Põe todos os garfos na MESMA haste (eixo paralelo ao trambulador), um atrás do outro, como nas
    caixas de moto. entries: lista de (garfo, raio_do_cubo, escala, engrenagem). A haste fica a uma
    distância fixa do eixo do tambor (cubo + pino + alcance); o ângulo é o que deixa o maior braço o
    menor possível sem o cubo bater nos dentes de nenhuma engrenagem. Devolve (avisos, infos)."""
    warn, info = [], []
    dm = drum.mech
    DW = drum.matrix_world
    R3 = DW.to_3x3().normalized()
    A = (R3 @ Vector((0, 0, 1))).normalized()
    D = DW.translation.copy()
    sc = (DW.to_scale().x + DW.to_scale().y + DW.to_scale().z) / 3.0 or 1.0
    reach = dm.dr_radius * sc - dm.dr_groove_d * sc * 0.8     # ponta do pino perto do fundo da canaleta
    e1 = (R3 @ Vector((1, 0, 0))).normalized()
    e2 = A.cross(e1)
    items = []
    for f, hub, fsc, g in entries:
        fm = f.mech
        Zf = (f.matrix_world.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
        Zf = A if Zf.dot(A) > 0 else -A
        Cc = f.matrix_world @ shift.fork_claw_local(fm)
        hc = (Cc - D).dot(A) - Zf.dot(A) * fm.fk_z * fsc        # centro do cubo ao longo da haste
        items.append(dict(f=f, hub=hub, fsc=fsc, g=g, Zf=Zf, Cc=Cc, hc=hc))
    if not items:
        return warn, info
    # mesma distância haste–tambor para todos: pinos iguais (a média do que você configurou)
    hub_max = max(it['hub'] for it in items)
    if L_target is None:
        pins = sorted(it['f'].mech.fk_pin_len * it['fsc'] for it in items)
        L_target = hub_max + pins[len(pins) // 2] + reach
    # cubos não podem se sobrepor ao longo da haste
    items.sort(key=lambda it: it['hc'])
    for a, b in zip(items, items[1:]):
        room = (b['hc'] - a['hc']) - 0.0003
        la = a['f'].mech.fk_hub_len * a['fsc']
        lb = b['f'].mech.fk_hub_len * b['fsc']
        if (la + lb) / 2.0 > room:
            new = max(room, 0.0)
            for it, l in ((a, la), (b, lb)):
                fm = it['f'].mech
                nl = max(min(l, new), fm.fk_arm_t * it['fsc'] * 2.0, fm.fk_t * it['fsc'])
                if nl < l:
                    fm.fk_hub_len = nl / it['fsc']
                    info.append("%s: cubo encurtado para %.1f mm (não cabia ao lado do vizinho)"
                                % (it['f'].name, nl * 1000))
    # engrenagens que podem bater nos cubos
    gears = []
    for o in scene.objects:
        m = o.mech
        if m.role != 'GEAR' or m.internal or not o.visible_get() or m.gen_kind in {'DRUM', 'FORK'}:
            continue
        W = o.matrix_world
        ag = (W.to_3x3().normalized() @ solver.AXIS_VEC[m.axis]).normalized()
        if abs(ag.dot(A)) < 0.95:
            continue
        gs = W.to_scale().x or 1.0
        G = W.translation - D
        gc = G.dot(A)
        t2 = m.thickness * gs / 2.0
        hit = [it for it in items
               if gc + t2 > it['hc'] - it['f'].mech.fk_hub_len * it['fsc'] / 2.0
               and gc - t2 < it['hc'] + it['f'].mech.fk_hub_len * it['fsc'] / 2.0]
        if hit:
            gears.append((G.dot(e1), G.dot(e2), shift.gear_radii(m)[0] * gs + hub_max + 0.0008, o.name))
    for P, r, n in avoid:                                    # outra haste já colocada
        q = P - D
        gears.append((q.dot(e1), q.dot(e2), r + hub_max + 0.0008, n))
    axes = []
    for it in items:
        c = it['Cc'] - D
        axes.append((c.dot(e1), c.dot(e2)))
    if dry:
        out = []
        for k in range(360):
            th = k * math.pi / 180.0
            x, y = L_target * math.cos(th), L_target * math.sin(th)
            short = max([need - math.hypot(x - gx, y - gy) for gx, gy, need, _n in gears] + [0.0])
            arms = max(math.hypot(x - ax, y - ay) for ax, ay in axes)
            out.append((th, D + e1 * x + e2 * y, short, arms))
        return out, hub_max
    best = None
    for k in (range(720) if th_fixed is None else ()):
        th = k * math.pi / 360.0
        x, y = L_target * math.cos(th), L_target * math.sin(th)
        short = max([need - math.hypot(x - gx, y - gy) for gx, gy, need, _n in gears] + [0.0])
        arms = max(math.hypot(x - ax, y - ay) for ax, ay in axes)
        key = (round(short, 5), arms)
        if best is None or key < best[0]:
            best = (key, th, x, y)
    if th_fixed is not None:
        th = th_fixed
        x, y = L_target * math.cos(th), L_target * math.sin(th)
        short = max([need - math.hypot(x - gx, y - gy) for gx, gy, need, _n in gears] + [0.0])
    else:
        (short, _arms), th, x, y = best
    if short > 0:
        who = [n for gx, gy, need, n in gears if need - math.hypot(x - gx, y - gy) > 0]
        warn.append("Não há lugar para a haste sem o cubo encostar em %s (faltam %.1f mm). Afaste o "
                    "trambulador das engrenagens uns %.0f mm" % (", ".join(who), short * 1000, short * 1000 + 1))
    Rp = D + e1 * x + e2 * y
    for it in items:
        f, fsc, fm = it['f'], it['fsc'], it['f'].mech
        v = it['Cc'] - Rp
        v = v - A * v.dot(A)
        arm = v.length
        u = v / arm
        Zf = it['Zf']
        H = it['Cc'] - u * arm - Zf * (fm.fk_z * fsc)
        _place_fork(f, H, u, Zf, arm / fsc)
        fm.fk_pin_len = max((L_target - it['hub'] - reach) / fsc, 1e-4)
        context.view_layer.update()
        solver.capture_rest(f)
        info.append("%s: braço %.1f mm" % (f.name, arm * 1000))
    info.insert(0, "Haste de %s em X %.4f  Y %.4f  Z %.4f" % (", ".join(it['f'].name for it in items),
                                                              Rp.x, Rp.y, Rp.z))
    return warn, info, (Rp, hub_max, "a haste de " + items[0]['f'].name)


def _group_by_shaft(entries, A):
    """Separa os garfos pelo eixo da engrenagem que cada um empurra (uma haste por eixo)."""
    groups = []
    for e in entries:
        g = e[3]
        P = g.matrix_world.translation
        for grp in groups:
            Q = grp[0][3].matrix_world.translation
            v = P - Q
            if (v - A * v.dot(A)).length < 0.002:
                grp.append(e)
                break
        else:
            groups.append([e])
    return groups


def _place_rods(context, scene, drum, entries, pin_gap=0.001, spacing=0.0):
    """Uma haste por eixo, como na moto. As hastes ficam à mesma distância do eixo do tambor (cubo
    quase encostando no tambor: folga pin_gap, pino curto) e, com duas hastes, separadas pela distância
    'spacing' (0 = diâmetro do trambulador). Escolhe a posição sem bater nos dentes e com o maior braço
    o menor possível."""
    dm = drum.mech
    W = drum.matrix_world
    sc = (W.to_scale().x + W.to_scale().y + W.to_scale().z) / 3.0 or 1.0
    A = (W.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
    Rd = dm.dr_radius * sc
    hub_max = max(e[1] for e in entries) if entries else 0.0
    L = hub_max + pin_gap + Rd
    s = spacing if spacing > 0 else 2.0 * Rd
    warn, info = [], []
    groups = _group_by_shaft(entries, A)
    if len(groups) == 2:
        if s >= 2 * L:
            s = 2 * L * 0.999
        dth = 2.0 * math.asin(s / (2.0 * L))
        c0, _h0 = _common_rod(context, scene, drum, groups[0], L_target=L, dry=True)
        c1, _h1 = _common_rod(context, scene, drum, groups[1], L_target=L, dry=True)
        n = len(c1)
        best = None
        for th0, _P0, s0, a0 in c0:
            for sg in (1, -1):
                th1 = th0 + sg * dth
                k = int(round((th1 % (2 * math.pi)) / (2 * math.pi) * n)) % n
                _t, _P1, s1, a1 = c1[k]
                key = (round(max(s0, s1), 5), max(a0, a1) + 0.3 * (a0 + a1))
                if best is None or key < best[0]:
                    best = (key, th0, th1)
        if best[0][0] > 0:
            warn.append("Com as hastes a %.1f mm uma da outra, um cubo encosta nos dentes (faltam %.1f mm); "
                        "afaste o trambulador das engrenagens" % (s * 1000, best[0][0] * 1000))
        for grp, th in ((groups[0], best[1]), (groups[1], best[2])):
            w, i, _rod = _common_rod(context, scene, drum, grp, L_target=L, th_fixed=th)
            warn += w
            info += i
        info.append("Hastes a %.1f mm uma da outra" % (s * 1000))
        return warn, info
    avoid = []
    groups.sort(key=lambda grp: -len(grp))
    for grp in groups:
        w, i, rod = _common_rod(context, scene, drum, grp, L_target=L, avoid=avoid)
        warn += w
        info += i
        avoid.append((rod[0], s - 2 * hub_max - 0.0008, rod[2]))
    return warn, info


def _gear_for_fork(fork, scene):
    """Engrenagem cujo canal (ou eixo) passa pelo centro da garra do garfo."""
    fm = fork.mech
    C = fork.matrix_world @ shift.fork_claw_local(fm)
    best = None
    for o in scene.objects:
        if o == fork or solver.dof_kind(o) != 'ROT' or o.mech.gen_kind in {'DRUM', 'FORK'}:
            continue
        W = o.matrix_world
        ax = (W.to_3x3().normalized() @ solver.AXIS_VEC[o.mech.axis]).normalized()
        m = o.mech
        if m.role == 'GEAR' and m.fg_on and not m.internal:
            gz = shift.groove_geometry(m)['z']
            c = W @ (solver.AXIS_VEC[m.axis] * gz)
            d = (C - c).length
            tol = max(m.fg_w * 2.0, 0.004)
        else:
            c = W.translation
            v = C - c
            radial = (v - ax * v.dot(ax)).length
            if radial > 0.003:
                continue
            d = abs(v.dot(ax)) + 0.01
            tol = max(m.thickness, 0.01)
        if d <= tol and (best is None or d < best[0]):
            best = (d, o)
    return best[1] if best else None


class MECH_OT_shift_link_forks(bpy.types.Operator):
    """Liga garfos que você já encaixou nas engrenagens ao trambulador (objeto ativo): ajusta o braço de
    cada garfo até o pino alcançar o tambor (ou move o tambor, ou estica os pinos), cria uma canaleta
    para cada garfo, descobre a engrenagem que cada garfo empurra e cria as conexões Trambulador →
    garfo → engrenagem. Depois é só preencher, no trambulador, quanto cada um anda em cada marcha"""
    bl_idname = "mech.shift_link_forks"
    bl_label = "Ligar garfos ao trambulador"
    bl_options = {'REGISTER', 'UNDO'}
    mode: EnumProperty(name="Como alcançar o trambulador", items=[
        ('ROD', "Uma haste por eixo (como na moto)", "Os garfos das engrenagens do mesmo eixo ficam na mesma "
                                                     "haste, um atrás do outro (ex.: uma haste para o eixo "
                                                     "principal e outra para o secundário). Cada haste fica ao "
                                                     "lado do trambulador sem bater nos dentes; pinos iguais"),
        ('ARM', "Ajustar o braço dos garfos", "O trambulador fica parado. Cada garfo vai para a linha entre a "
                                              "engrenagem e o tambor, com a garra no mesmo canal; o braço fica "
                                              "do comprimento necessário e o pino mantém o tamanho"),
        ('DRUM', "Mover o trambulador", "Os garfos ficam parados; o tambor vai até os pinos (mantém o tamanho "
                                        "dos pinos)"),
        ('PIN', "Esticar os pinos", "Garfos e trambulador ficam parados; o pino de cada garfo cresce ou "
                                    "diminui até a canaleta"),
    ], default='ROD')
    pin_gap: FloatProperty(name="Folga cubo–tambor", default=0.001, min=0.0, max=0.02, subtype='DISTANCE',
                           unit='LENGTH', precision=4,
                           description="Haste única: espaço entre o cubo do garfo e o tambor. O pino só atravessa "
                                       "essa folga e entra na canaleta (pino curto)")
    rod_spacing: FloatProperty(name="Distância entre as hastes", default=0.0, min=0.0, max=0.3,
                               subtype='DISTANCE', unit='LENGTH', precision=4,
                               description="Distância entre a haste do eixo principal e a do secundário. "
                                           "0 = o diâmetro do trambulador (como nas motos)")
    fit_length: BoolProperty(name="Ajustar o comprimento do tambor", default=False,
                             description="Tambor só do tamanho das canaletas, centrado nelas")
    open_to_partner: BoolProperty(name="Abertura do lado oposto à haste", default=True,
                                  description="Garra abraçando a engrenagem pelo lado da haste, como nos garfos "
                                              "de verdade (só gira se os dentes da engrenagem parceira baterem)")
    claw_origin: BoolProperty(name="Origem no centro da garra", default=True,
                              description="Muda a origem dos garfos para o centro da garra (o garfo não sai do "
                                          "lugar). Fica mais fácil de posicionar no canal da engrenagem")
    drop_unused: BoolProperty(name="Remover canaletas sem garfo", default=True,
                              description="Apaga as canaletas do trambulador que nenhum garfo usa "
                                          "(como as 3 de exemplo de um trambulador novo)")

    @classmethod
    def poll(cls, context):
        return _drum(context) is not None and any(o.mech.gen_kind == 'FORK' for o in context.selected_objects)

    def execute(self, context):
        scene = context.scene
        drum = _drum(context)
        forks = [o for o in context.selected_objects if o.mech.gen_kind == 'FORK']
        was_on = scene.mech.enabled
        scene.mech.enabled = False
        solver.restore_rest(scene)
        context.view_layer.update()
        dm = drum.mech
        DW = drum.matrix_world.copy()
        R3 = DW.to_3x3().normalized()
        A = (R3 @ Vector((0, 0, 1))).normalized()
        D = DW.translation.copy()
        sc = (DW.to_scale().x + DW.to_scale().y + DW.to_scale().z) / 3.0 or 1.0
        Rd = dm.dr_radius * sc
        reach = Rd - dm.dr_groove_d * sc * 0.5          # ponta do pino no meio da profundidade da canaleta
        warn, info = [], []
        ok_forks = []
        for f in forks:
            Af = (f.matrix_world.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
            if abs(Af.dot(A)) < 0.95:
                warn.append("%s: a haste do garfo não é paralela ao trambulador" % f.name)
                continue
            fsc = (f.matrix_world.to_scale().x + f.matrix_world.to_scale().y) / 2.0 or 1.0
            hub = max(f.mech.fk_hub_r, f.mech.fk_rod_r * 1.05) * fsc
            ok_forks.append((f, hub, fsc))
        if not ok_forks:
            for w in warn:
                self.report({'WARNING'}, w)
            scene.mech.enabled = was_on
            return {'CANCELLED'}

        # 1) tambor do tamanho das canaletas, centrado nelas (anda só ao longo do próprio eixo)
        keep_pin = self.mode != 'PIN'
        if self.fit_length:
            ts = [(_hub_w(f) - D).dot(A) for f, _h, _s in ok_forks]
            c = (min(ts) + max(ts)) / 2.0
            D = D + A * c
            margin = dm.dr_groove_w * sc * 1.5 + 0.006
            dm.dr_length = ((max(ts) - min(ts)) + 2 * margin) / sc

        # 2) tambor na distância certa de cada haste: |X − F| = cubo + pino + alcance (mínimos quadrados)
        def target(f, hub, fsc):
            if keep_pin:
                return hub + f.mech.fk_pin_len * fsc + reach
            return None
        if self.mode == 'DRUM':
            e1 = (R3 @ Vector((1, 0, 0))).normalized()
            e2 = A.cross(e1)
            P = [((_hub_w(f) - D).dot(e1), (_hub_w(f) - D).dot(e2),
                  target(f, hub, fsc)) for f, hub, fsc in ok_forks]
            x = y = 0.0                                  # começa onde o tambor está
            for _ in range(60):
                jtj = [[0.0, 0.0], [0.0, 0.0]]
                jtr = [0.0, 0.0]
                for px, py, L in P:
                    dx, dy = x - px, y - py
                    d = math.hypot(dx, dy) or 1e-9
                    r = d - L
                    jx, jy = dx / d, dy / d
                    jtj[0][0] += jx * jx; jtj[0][1] += jx * jy; jtj[1][1] += jy * jy
                    jtr[0] += jx * r; jtr[1] += jy * r
                jtj[1][0] = jtj[0][1]
                det = jtj[0][0] * jtj[1][1] - jtj[0][1] ** 2
                if abs(det) < 1e-14:            # um garfo só (ou todos na mesma haste): anda na direção dele
                    sx, sy = jtr[0], jtr[1]
                else:
                    sx = (jtj[1][1] * jtr[0] - jtj[0][1] * jtr[1]) / det
                    sy = (jtj[0][0] * jtr[1] - jtj[1][0] * jtr[0]) / det
                x -= sx
                y -= sy
                if abs(sx) + abs(sy) < 1e-9:
                    break
            moved = e1 * x + e2 * y
            D = D + moved
            if moved.length > 1e-6:
                info.append("Trambulador movido %.1f mm" % (moved.length * 1000))
        if (D - DW.translation).length > 1e-9:
            M = drum.matrix_world.copy()
            M.translation = D
            drum.matrix_world = M
            context.view_layer.update()
            DW = drum.matrix_world.copy()

        done = 0
        short = []
        if self.mode == 'ROD':
            ent = []
            for f, hub, fsc in ok_forks:
                g = _gear_for_fork(f, scene)
                if g is None:
                    warn.append("%s: não achei a engrenagem (a garra precisa estar no canal do garfo)" % f.name)
                    continue
                ent.append((f, hub, fsc, g))
            w2, i2 = _place_rods(context, scene, drum, ent, self.pin_gap, self.rod_spacing)
            warn += w2
            info += i2
            ok_forks = [(f, hub, fsc) for f, hub, fsc, _g in ent]
        ok_forks.sort(key=lambda fh: (_hub_w(fh[0]) - D).dot(A))
        for f, hub, fsc in ok_forks:
            fm = f.mech
            g = _gear_for_fork(f, scene)
            if self.mode == 'ARM':
                if g is None:
                    warn.append("%s: não achei a engrenagem (a garra precisa estar no canal do garfo)" % f.name)
                    continue
                FW = f.matrix_world
                F = _hub_w(f)
                # centro da garra (fica onde está) e eixo da engrenagem
                Cc = FW @ shift.fork_claw_local(fm)
                gv = (Cc - D) - A * (Cc - D).dot(A)            # do eixo do tambor até o eixo da engrenagem
                gd = gv.length
                L = hub + fm.fk_pin_len * fsc + reach          # do eixo do tambor até a haste
                new_dist = (gd - L) / fsc
                # a haste tem que passar por fora da garra e dos dentes das engrenagens ao lado do cubo
                ax_c = (Cc - D).dot(A)
                half_hub = max(fm.fk_hub_len, fm.fk_t) * fsc / 2.0
                tip = _tip_near(scene, Cc, A, ax_c - fm.fk_z * fsc, half_hub, D)
                need = (max(fm.fk_r_out * fsc, tip) + hub + 0.001) / fsc
                if new_dist < need:
                    short.append((f, (need - new_dist) * fsc, gv / gd))
                    warn.append("%s: o braço ficaria com %.1f mm e o cubo bateria nos dentes (precisa de pelo menos "
                                "%.1f mm)" % (f.name, new_dist * fsc * 1000, need * fsc * 1000))
                    continue
                u = gv / gd
                Zf = (FW.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
                Zf = A if Zf.dot(A) > 0 else -A
                Yf = Zf.cross(u)
                H = Cc - u * (new_dist * fsc) - Zf * (fm.fk_z * fsc)
                _place_fork(f, H, u, Zf, new_dist)
                context.view_layer.update()
                solver.capture_rest(f)
                info.append("%s: braço %.1f mm" % (f.name, new_dist * fsc * 1000))
            FW = f.matrix_world
            F = _hub_w(f)
            v = (D - F) - A * (D - F).dot(A)            # do eixo da haste até o eixo do tambor
            dist = v.length
            if dist < Rd + hub + 0.0005:
                warn.append("%s: o cubo do garfo bate no tambor (faltam %.1f mm)" % (f.name, (Rd + hub + 0.0005 - dist) * 1000))
                continue
            vl = FW.to_3x3().normalized().inverted() @ v
            fm.fk_pin_angle = math.atan2(vl.y, vl.x)
            if keep_pin:
                tip = dist - hub - fm.fk_pin_len * fsc
                if not (Rd - dm.dr_groove_d * sc < tip < Rd):
                    warn.append("%s: com %.1f mm o pino não cai na canaleta (precisaria de %.1f mm)"
                                % (f.name, fm.fk_pin_len * fsc * 1000, (dist - hub - reach) * 1000))
            else:
                fm.fk_pin_len = (dist - hub - reach) / fsc
            if g is None:
                warn.append("%s: não achei a engrenagem (a garra precisa estar no canal do garfo)" % f.name)
            elif self.open_to_partner:
                fm.fk_open_dir = _claw_open_dir(f, g)
            name = g.name if g is not None else f.name
            t = None
            for tr in dm.drum_tracks:
                if tr.name == name:
                    t = tr
            if t is None:
                t = dm.drum_tracks.add()
                t.name = name
            k = list(dm.drum_tracks).index(t)
            t.z = (F - D).dot(A) / sc
            cu = DW.to_3x3().normalized().inverted() @ (-v)
            t.angle = math.atan2(cu.y, cu.x)
            for l in list(scene.mech.links):
                if l.link_type == 'SHIFT_DRUM' and l.target == f:
                    scene.mech.links.remove(list(scene.mech.links).index(l))
            l1 = new_link(scene, 'SHIFT_DRUM', drum, f)
            l1.name = "Trambulador → %s" % f.name
            l1.drum_track = k
            if g is not None and not any(l.link_type == 'FORK_SLIDE' and l.source == f and l.target == g
                                         for l in scene.mech.links):
                l2 = new_link(scene, 'FORK_SLIDE', f, g)
                l2.name = "%s → %s" % (f.name, g.name)
                if g.parent is not None and g.parent.animation_data and g.parent.animation_data.drivers:
                    warn.append("%s: o pai (%s) tem drivers de posição; desligue-os" % (g.name, g.parent.name))
            done += 1
        if done and self.drop_unused:
            links = [l for l in scene.mech.links if l.link_type == 'SHIFT_DRUM' and l.source == drum]
            used = {l.drum_track for l in links}
            for i in reversed(range(len(dm.drum_tracks))):
                if i not in used:
                    dm.drum_tracks.remove(i)
                    for l in links:
                        if l.drum_track > i:
                            l.drum_track -= 1
            dm.drum_active = 0
        if done:
            zs = [abs(t.z) + dm.dr_groove_w * 1.5 for t in dm.drum_tracks]
            if max(zs) * 2 > dm.dr_length:
                dm.dr_length = max(zs) * 2
            dm.role = 'ROTOR'
            dm.dr_command = True
            dm.dr_pos = float(shift.neutral(dm))
            generate.regenerate(drum)
            for f, _h, _s in ok_forks:
                generate.regenerate(f)
                if self.claw_origin and f.mech.fk_origin != 'CLAW':
                    f.mech.fk_origin = 'CLAW'
            solver.capture_rest(drum)
            warn += _drum_clearance(scene, drum)
        if short:
            # quanto afastar o trambulador (na direção média contrária às engrenagens) para caber os braços
            dirv = Vector((0, 0, 0))
            for _f, _d, u in short:
                dirv -= u
            if dirv.length > 1e-9:
                dirv.normalize()
                need_move = max(d / max(-u.dot(dirv), 0.2) for _f, d, u in short)
                P = drum.matrix_world.translation + dirv * need_move
                warn.append("Para ajustar só o braço, afaste o trambulador %.1f mm, para X %.4f  Y %.4f  Z %.4f "
                            "(ou use 'Mover o trambulador')" % (need_move * 1000, P.x, P.y, P.z))
        scene.mech.enabled = was_on
        solver.invalidate()
        for w in warn:
            self.report({'WARNING'}, w)
        if done:
            self.report({'INFO'}, "%d garfo(s) ligado(s). %sPreencha no trambulador quanto cada um anda em "
                                  "cada marcha" % (done, "".join(i + ". " for i in info)))
        return {'FINISHED'} if done else {'CANCELLED'}


def _tip_near(scene, C, A, ax0, half, D):
    """Maior raio de ponta de dente (medido do eixo de cada engrenagem) entre as engrenagens com eixo
    passando pelo centro da garra C que ocupam a faixa axial [ax0 − half, ax0 + half] (ao longo de A)."""
    best = 0.0
    for o in scene.objects:
        m = o.mech
        if m.role != 'GEAR' or m.internal or not o.visible_get():
            continue
        W = o.matrix_world
        ag = (W.to_3x3().normalized() @ solver.AXIS_VEC[m.axis]).normalized()
        if abs(ag.dot(A)) < 0.95:
            continue
        G = W.translation
        v = C - G
        if (v - A * v.dot(A)).length > 0.003:            # não está no mesmo eixo da engrenagem do garfo
            continue
        gs = W.to_scale().x or 1.0
        t2 = m.thickness * gs / 2.0
        gc = (G - D).dot(A)
        if gc + t2 < ax0 - half or gc - t2 > ax0 + half:
            continue
        best = max(best, shift.gear_radii(m)[0] * gs)
    return best


def _drum_clearance(scene, drum):
    """Avisos se o tambor (com as pontas) encosta em alguma engrenagem."""
    out = []
    dm = drum.mech
    W = drum.matrix_world
    sc = (W.to_scale().x + W.to_scale().y + W.to_scale().z) / 3.0 or 1.0
    A = (W.to_3x3().normalized() @ Vector((0, 0, 1))).normalized()
    D = W.translation
    half = dm.dr_length * sc / 2.0
    R = dm.dr_radius * sc
    for o in scene.objects:
        if o == drum or o.mech.role != 'GEAR' or o.mech.internal or not o.visible_get():
            continue
        m = o.mech
        G = o.matrix_world.translation
        ag = (o.matrix_world.to_3x3().normalized() @ solver.AXIS_VEC[m.axis]).normalized()
        if abs(ag.dot(A)) < 0.95:
            continue
        gs = o.matrix_world.to_scale().x or 1.0
        tip = shift.gear_radii(m)[0] * gs
        v = G - D
        ax = v.dot(A)
        if abs(ax) > half + m.thickness * gs / 2.0:
            continue
        d = (v - A * ax).length
        if d < tip + R:
            out.append("O tambor encosta na %s (%.1f mm). Afaste o trambulador ou diminua o raio do tambor"
                       % (o.name, (tip + R - d) * 1000))
    return out


class MECH_MT_add_shift(bpy.types.Menu):
    bl_label = "Motor e câmbio"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_REGION_WIN'
        layout.operator("mech.add_balancer", icon='MOD_PHYSICS')
        layout.operator("mech.add_drum", icon='FORCE_HARMONIC')
        layout.operator("mech.add_fork", icon='ARROW_LEFTRIGHT')
        layout.operator("mech.add_shift_shaft", icon='SORT_DESC')
        layout.operator("mech.add_shift_claw", icon='SNAP_MIDPOINT')
        layout.operator("mech.add_stopper", icon='MOD_SMOOTH')
        layout.separator()
        layout.operator("mech.add_camshaft", icon='IPO_EASE_IN_OUT')
        layout.operator("mech.add_valve", icon='SORT_ASC')
        layout.operator("mech.add_spring", icon='MOD_SCREW')
        layout.separator()
        layout.operator("mech.shift_setup", icon='LINKED')
        layout.operator("mech.shift_link_forks", icon='LINKED')


_classes = (MECH_OT_add_balancer, MECH_OT_add_drum, MECH_OT_add_fork, MECH_OT_add_shift_shaft, MECH_OT_add_stopper, MECH_OT_add_shift_claw, MECH_OT_refresh_custom_mesh, MECH_OT_drum_track_add,
            MECH_OT_drum_track_remove, MECH_OT_drum_goto, MECH_OT_shift_setup, MECH_OT_shift_link_forks,
            MECH_MT_add_shift)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
