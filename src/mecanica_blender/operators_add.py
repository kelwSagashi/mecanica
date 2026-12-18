"""Menu Adicionar (Shift+A) > Mecânica: cria a peça e abre as opções no painel
'Ajustar última operação' (canto inferior esquerdo), com presets. Também os presets da peça ativa."""
import math

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras import object_utils
from mathutils import Matrix, Vector

from . import gears, generate, preview, solver
from .properties import MECH_ObjectProps, MECH_SectionSpec, AXIS_ITEMS, TOOTH_MODES, SECTION_KINDS, BODY_SIDE_KEYS

SIDE_KEYS = ("on", "mode", "count", "height", "r_in", "r_out", "width")
GEAR_KEYS = (
    "teeth", "module", "thickness", "shift",
    "inner_teeth", "inner_module", "inner_pressure", "inner_backlash", "inner_clearance", "inner_head",
    "inner_profile", "inner_slot", "inner_angle", "body_open",
    "gen_bore", "gen_bore_type", "gen_bore_param", "gen_pressure", "gen_backlash", "gen_clearance",
    "gen_head", "gen_undercut", "gen_samples", "gen_rim", "gen_skew", "gen_cone", "gen_crown",
    "gen_base", "dim_mode", "body_on", "body_mirror", "rib_count", "rib_width", "hole_count", "hole_radius", "hole_pos",
) + tuple("bf_" + k for k in BODY_SIDE_KEYS) + tuple("bk_" + k for k in BODY_SIDE_KEYS) + tuple("sf_" + k for k in SIDE_KEYS) + tuple("sb_" + k for k in SIDE_KEYS)
RACK_KEYS = ("teeth", "module", "thickness", "gen_height", "gen_pressure", "gen_backlash",
             "gen_clearance", "gen_head")

KIND_ITEMS = [
    ('GEAR', "Engrenagem", "Engrenagem (dentes externos, internos ou os dois)", 'MESH_CIRCLE', 0),
    ('RACK', "Cremalheira", "Barra dentada", 'MOD_ARRAY', 1),
    ('SHAFT', "Eixo", "Eixo que gira ou fixo", 'MESH_CYLINDER', 2),
    ('BEARING', "Rolamento", "Rolamento de esferas", 'MESH_UVSPHERE', 3),
    ('ENGINE', "Motor (virabrequim)", "Virabrequim, pistões, bielas e contrapesos", 'MOD_BUILD', 4),
    ('SPROCKET', "Roda dentada (corrente)", "Roda para corrente de rolos", 'SETTINGS', 5),
    ('PULLEY', "Polia", "Polia para correia (plana, V, redonda ou dentada)", 'MESH_CYLINDER', 6),
    ('CHAIN', "Corrente (com 2 rodas)", "Duas rodas dentadas ligadas por uma corrente de rolos", 'LINKED', 7),
    ('BELT', "Correia (com 2 polias)", "Duas polias ligadas por uma correia", 'MOD_CURVE', 8),
    ('CLUTCH', "Embreagem completa", "Campana, cubo, discos de fricção, separadores e platô, montados", 'AUTOMERGE_ON', 9),
    ('BASKET', "Campana", "Carcaça da embreagem com rasgos e engrenagem atrás", 'MESH_CYLINDER', 10),
    ('CLUTCH_HUB', "Cubo de embreagem", "Cubo com estrias, bucha estriada e torres das molas", 'MESH_CYLINDER', 11),
    ('FRICTION', "Disco de embreagem (fricção)", "Disco com orelhas e material de fricção", 'MESH_CIRCLE', 12),
    ('SEPARATOR', "Disco separador", "Disco de aço com dentes internos", 'MESH_CIRCLE', 13),
    ('PRESSURE', "Platô", "Placa de pressão com furos/copos das molas", 'MESH_CIRCLE', 14),
]

CLUTCH_PART_KINDS = ('BASKET', 'CLUTCH_HUB', 'FRICTION', 'SEPARATOR', 'PRESSURE')

from .clutch import KEYS as _CL_KEYS
CLUTCH_KEYS = tuple("cl_" + k for k in _CL_KEYS)
LOOP_KEYS = ("bt_profile", "bt_width", "bt_thick", "bt_pitch", "bt_tooth_h", "pl_flange", "ch_roller", "ch_even")


def _clone(name, **over):
    """Copia a definição de uma propriedade da peça (sem os callbacks) para o operador."""
    d = MECH_ObjectProps.__annotations__[name]
    kw = dict(d.keywords)
    for k in ("update", "get", "set"):
        kw.pop(k, None)
    kw.update(over)
    return d.function(**kw)


def _section(layout, op, flag, title, check=None, icon=None):
    """Seção recolhível (estilo acordeão) com caixa de seleção opcional no título."""
    box = layout.box()
    row = box.row(align=True)
    opened = getattr(op, flag)
    row.prop(op, flag, text="", icon='DOWNARROW_HLT' if opened else 'RIGHTARROW', emboss=False)
    if check:
        row.prop(op, check, text="")
    row.label(text=title, icon=icon or 'NONE')
    if not opened:
        return None
    col = box.column()
    if check and not getattr(op, check):
        col.active = False
    return col


SHAFT_MODELS = [
    ('SIMPLE', "Simples", "Um cilindro"),
    ('STEPPED', "Escalonado", "Pontas mais finas (mancais) e meio mais grosso"),
    ('PINION', "Com engrenagem embutida", "Dentes de engrenagem no meio do eixo"),
    ('SPLINED', "Estriado nas pontas", "Estrias nas duas pontas"),
    ('COLLAR', "Com colar e canal", "Uma saliência (colar) e um canal (anel elástico)"),
    ('FULL', "Exemplo completo", "Raio maior, engrenagem, anel, entalhe, rosca e raio menor, com chanfros"),
    ('CUSTOM', "Vazio (1 seção)", "Começa com uma seção para montar do zero"),
]


def shaft_model_sections(model, radius, length):
    """Seções iniciais do eixo para cada modelo (depois editáveis no painel)."""
    r, L = radius, length
    if model == 'STEPPED':
        return [dict(kind='CYL', length=L * 0.2, radius=r * 0.7), dict(kind='CONE', length=L * 0.05, radius=r * 0.7,
                radius_end=r), dict(kind='CYL', length=L * 0.5, radius=r), dict(kind='CONE', length=L * 0.05,
                radius=r, radius_end=r * 0.7), dict(kind='CYL', length=L * 0.2, radius=r * 0.7)]
    if model == 'PINION':
        m = max(r * 0.25, 0.005)
        z = max(int(round(2 * (r + m * 1.2) / m)), 8)
        return [dict(kind='CYL', length=L * 0.4, radius=r), dict(kind='GEAR', length=L * 0.2, teeth=z, module=m,
                radius=r), dict(kind='CYL', length=L * 0.4, radius=r)]
    if model == 'SPLINED':
        return [dict(kind='SPLINE', length=L * 0.2, radius=r, count=8, depth=r * 0.15),
                dict(kind='CYL', length=L * 0.6, radius=r),
                dict(kind='SPLINE', length=L * 0.2, radius=r, count=8, depth=r * 0.15)]
    if model == 'COLLAR':
        return [dict(kind='CYL', length=L * 0.3, radius=r), dict(kind='CYL', length=L * 0.05, radius=r * 1.5),
                dict(kind='CYL', length=L * 0.4, radius=r), dict(kind='CYL', length=L * 0.03, radius=r * 0.85),
                dict(kind='CYL', length=L * 0.22, radius=r)]
    if model == 'FULL':
        m = max(r * 0.3, 0.005)
        z = max(int(round(2 * (r * 1.3 + m * 1.2) / m)), 8)
        return [dict(kind='CYL', length=L * 0.2, radius=r * 1.2, edge_start='CHAMFER', edge_start_size=r * 0.15),
                dict(kind='GEAR', length=L * 0.15, teeth=z, module=m, radius=r, edge_start='CHAMFER',
                     edge_start_size=m * 0.4, edge_end='CHAMFER', edge_end_size=m * 0.4),
                dict(kind='RING', length=L * 0.12, radius=r, depth=r * 0.12, width=L * 0.025, radius_end=r * 1.3),
                dict(kind='GROOVE', length=L * 0.12, radius=r, depth=r * 0.2, width=L * 0.04, groove_shape='ROUND'),
                dict(kind='KEYWAY', length=L * 0.16, radius=r * 0.85, depth=r * 0.25, width=r * 0.5),
                dict(kind='THREAD', length=L * 0.25, radius=r * 0.7, depth=r * 0.08, pitch=r * 0.25,
                     edge_end='CHAMFER', edge_end_size=r * 0.1)]
    return [dict(kind='CYL', length=L, radius=r)]


def fill_section(sec, spec, radius, length):
    """Preenche uma seção (do eixo ou do painel 'Adicionar') a partir de um dict."""
    sec.kind = 'CYL'
    sec.radius = radius
    sec.radius_end = radius * 0.6
    sec.length = length
    sec.depth = radius * 0.15
    sec.width = radius * 0.3
    sec.pitch = radius * 0.25
    sec.module = max(radius * 0.25, 0.005)
    sec.teeth = max(int(round(2 * (radius + sec.module * 1.2) / sec.module)), 8)
    sec.edge_start_size = sec.edge_end_size = radius * 0.1
    for key, val in spec.items():
        setattr(sec, key, val)


def copy_section(dst, src):
    from .generate import SECTION_KEYS
    for key in SECTION_KEYS:
        setattr(dst, key, getattr(src, key))


class MECH_OT_add_part(bpy.types.Operator, object_utils.AddObjectHelper):
    """Adiciona uma peça mecânica. As opções ficam no painel 'Ajustar última operação'
    (canto inferior esquerdo): cada mudança refaz a peça na hora"""
    bl_idname = "mech.add_part"
    bl_label = "Adicionar peça mecânica"
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    kind: EnumProperty(name="Peça", items=KIND_ITEMS, default='GEAR')
    tooth_mode: EnumProperty(name="Dentes", items=TOOTH_MODES, default='EXTERNAL')
    # posição
    mesh_with_active: BoolProperty(name="Engrenar na peça ativa", default=True,
                                   description="Se a peça ativa for engrenagem/cremalheira, a nova nasce engrenada nela")
    angle: FloatProperty(name="Direção", default=0.0, subtype='ANGLE')
    inside: BoolProperty(name="Por dentro (nos dentes internos)", default=False)
    rack_offset: FloatProperty(name="Posição na cremalheira", default=0.0, unit='LENGTH')
    # motor
    is_motor: BoolProperty(name="É motor", default=False)
    speed: FloatProperty(name="Velocidade (RPM)", default=20.0)
    # eixo
    radius: FloatProperty(name="Raio", default=0.1, min=0.001, unit='LENGTH')
    s_length: FloatProperty(name="Comprimento", default=2.0, min=0.001, unit='LENGTH')
    s_axis: EnumProperty(name="Eixo", items=AXIS_ITEMS, default='Z')
    s_fixed: BoolProperty(name="Eixo fixo (não gira)", default=False)
    s_model: EnumProperty(name="Modelo inicial", items=SHAFT_MODELS, default='SIMPLE',
                          description="Seções de partida (mudar o modelo, o raio ou o comprimento recarrega as seções)")
    s_sections: CollectionProperty(type=MECH_SectionSpec, options={'SKIP_SAVE'})
    s_count: IntProperty(name="Seções", default=1, min=1, max=40,
                         description="Quantidade de seções do eixo (aumente para acrescentar no fim)")
    s_loaded: StringProperty(default="", options={'HIDDEN', 'SKIP_SAVE'})
    s_bore: FloatProperty(name="Furo central (eixo oco)", default=0.0, min=0.0, unit='LENGTH')
    # corrente / correia
    # embreagem
    c_radius: FloatProperty(name="Raio interno da campana", default=0.06, min=0.005, unit='LENGTH',
                            description="Todas as outras medidas saem proporcionais a este raio")
    c_discs: IntProperty(name="Discos de fricção", default=7, min=1, max=30)
    c_fric_t: FloatProperty(name="Espessura do disco de fricção", default=0.003, min=0.0002, unit='LENGTH')
    c_sep_t: FloatProperty(name="Espessura do separador", default=0.0016, min=0.0002, unit='LENGTH')
    c_gap: FloatProperty(name="Folga entre discos", default=0.0002, min=0.0, unit='LENGTH')
    c_tabs: IntProperty(name="Orelhas / rasgos", default=8, min=2, max=48)
    c_splines: IntProperty(name="Estrias do cubo", default=24, min=4, max=96)
    c_thick: FloatProperty(name="Espessura", default=0.003, min=0.0001, unit='LENGTH')
    lw_teeth_a: IntProperty(name="Dentes da roda 1", default=18, min=6, max=200)
    lw_teeth_b: IntProperty(name="Dentes da roda 2", default=36, min=6, max=200)
    lw_pitch: FloatProperty(name="Passo da corrente", default=0.1, min=0.001, unit='LENGTH')
    lw_r_a: FloatProperty(name="Raio da extremidade 1", default=0.5, min=0.005, unit='LENGTH',
                          description="Raio da polia 1 (onde a correia passa)")
    lw_r_b: FloatProperty(name="Raio da extremidade 2", default=0.25, min=0.005, unit='LENGTH')
    lw_dist: FloatProperty(name="Distância entre centros", default=3.0, min=0.001, unit='LENGTH')
    lw_angle: FloatProperty(name="Direção da roda 2", default=0.0, subtype='ANGLE')
    lw_width: FloatProperty(name="Largura da roda", default=0.0, min=0.0, unit='LENGTH',
                            description="0 = automático pela corrente/correia")
    lw_bore: FloatProperty(name="Furo", default=0.05, min=0.0, unit='LENGTH')
    lw_profile: EnumProperty(name="Perfil", items=[
        ('FLAT', "Plana", ""), ('V', "Em V", ""), ('TIMING', "Dentada", ""), ('ROUND', "Redonda", "")], default='V')
    # medidas diretas (como no Add Gear): usadas quando 'Medidas por' = Medidas diretas
    d_radius: FloatProperty(name="Raio", default=1.0, min=0.001, unit='LENGTH')
    d_addendum: FloatProperty(name="Adendo", default=0.1, min=0.0, unit='LENGTH')
    d_dedendum: FloatProperty(name="Dedendo", default=0.125, min=0.0, unit='LENGTH')
    di_radius: FloatProperty(name="Raio", default=0.6, min=0.001, unit='LENGTH')
    di_addendum: FloatProperty(name="Adendo", default=0.1, min=0.0, unit='LENGTH')
    di_dedendum: FloatProperty(name="Dedendo", default=0.125, min=0.0, unit='LENGTH')
    # rolamento
    b_r_in: FloatProperty(name="Raio do furo", default=0.1, min=0.001, unit='LENGTH')
    b_r_out: FloatProperty(name="Raio externo", default=0.22, min=0.002, unit='LENGTH')
    b_width: FloatProperty(name="Largura", default=0.08, min=0.001, unit='LENGTH')
    b_balls: IntProperty(name="Esferas (0 = auto)", default=0, min=0, max=60)
    mount_on_active: BoolProperty(name="Montar no eixo ativo", default=True)
    fit_bore: BoolProperty(name="Ajustar furo ao eixo", default=True)
    # motor (virabrequim)
    cylinders: IntProperty(name="Cilindros", default=1, min=1, max=16)
    layout_type: EnumProperty(name="Disposição", items=[
        ('INLINE', "Em linha", ""), ('V', "Em V", ""), ('BOXER', "Boxer (contrapostos)", "")], default='INLINE')
    bank_angle: FloatProperty(name="Ângulo do V", default=math.radians(90), min=math.radians(10),
                              max=math.radians(170), subtype='ANGLE')
    e_bore: FloatProperty(name="Diâmetro do pistão", default=0.8, min=0.01, unit='LENGTH')
    stroke: FloatProperty(name="Curso", default=0.8, min=0.01, unit='LENGTH')
    rod_length: FloatProperty(name="Comprimento da biela", default=1.5, min=0.01, unit='LENGTH')
    rpm: FloatProperty(name="Rotação (RPM)", default=120.0)
    counterweights: BoolProperty(name="Contrapesos", default=True)
    liners: BoolProperty(name="Camisas dos cilindros", default=True)
    bearings: BoolProperty(name="Rolamentos nos mancais", default=True)
    # seções abertas/fechadas
    show_place: BoolProperty(default=True, options={'SKIP_SAVE'})
    show_teeth: BoolProperty(default=True, options={'SKIP_SAVE'})
    show_inner: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_profile: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_bore: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_shape: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_sf: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_sb: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_motor: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_body: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_bf: BoolProperty(default=True, options={'SKIP_SAVE'})
    show_bk: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_ribs: BoolProperty(default=False, options={'SKIP_SAVE'})
    show_xform: BoolProperty(default=False, options={'SKIP_SAVE'})

    # ------------------------------------------------------------ interface
    def draw(self, context):
        layout = self.layout
        layout.prop(self, "kind")
        k = self.kind
        if k == 'GEAR':
            layout.row().prop(self, "tooth_mode", expand=True)
            a = context.active_object
            col = _section(layout, self, "show_place", "Engrenar na peça ativa", "mesh_with_active", 'SNAP_ON')
            if col:
                if a is not None and a.mech.role == 'RACK':
                    col.prop(self, "rack_offset")
                else:
                    col.prop(self, "angle")
                    if a is not None and solver.gear_int(a) and solver.gear_ext(a) and self.tooth_mode != 'INTERNAL':
                        col.prop(self, "inside")
                col.label(text=self._note(context), icon='INFO')
            title = "Dentes internos (coroa)" if self.tooth_mode == 'INTERNAL' else "Dentes externos"
            col = _section(layout, self, "show_teeth", title, icon='MESH_CIRCLE')
            if col:
                col.row().prop(self, "dim_mode", expand=True)
                col.prop(self, "teeth")
                if self.dim_mode == 'DIRECT':
                    col.prop(self, "d_radius")
                    col.prop(self, "thickness", text="Largura")
                    col.prop(self, "d_addendum")
                    col.prop(self, "d_dedendum")
                    col.prop(self, "gen_rim" if self.tooth_mode == 'INTERNAL' else "gen_base", text="Base")
                    col.label(text="Módulo: %.4g" % (2 * self.d_radius / max(self.teeth, 1)))
                else:
                    col.prop(self, "module")
                    col.prop(self, "thickness", text="Largura da face")
                    col.prop(self, "gen_rim" if self.tooth_mode == 'INTERNAL' else "gen_base", text="Base")
                    r = self.teeth * self.module / 2
                    col.label(text="Raio primitivo: %.4g   Diâmetro: %.4g" % (r, 2 * r))
                if self.tooth_mode != 'INTERNAL':
                    col.prop(self, "shift")
            col = _section(layout, self, "show_profile", "Perfil do dente")
            if col:
                for p in ("gen_pressure", "gen_backlash", "gen_clearance", "gen_head", "gen_undercut", "gen_samples"):
                    col.prop(self, p)
            if self.tooth_mode == 'BOTH':
                col = _section(layout, self, "show_inner", "Dentes internos", icon='MESH_TORUS')
                if col:
                    from .ui import draw_inner_teeth
                    draw_inner_teeth(col, self)
            if self.tooth_mode in {'EXTERNAL', 'BOTH'}:
                col = _section(layout, self, "show_body", "Corpo (aro, alma, cubo...)", "body_on", 'MOD_SOLIDIFY')
                if col:
                    from .ui import draw_body_side
                    col.prop(self, "body_mirror")
                    col.prop(self, "body_open")
                    for pfx, flag, title in (("bf", "show_bf", "Face da frente (+Z)"), ("bk", "show_bk", "Face de trás (−Z)")):
                        if pfx == "bk" and self.body_mirror:
                            continue
                        sub = _section(col, self, flag, title)
                        if sub:
                            draw_body_side(sub, self, pfx)
                    sub = _section(col, self, "show_ribs", "Nervuras e furos de alívio")
                    if sub:
                        for p in ("rib_count", "rib_width", "hole_count", "hole_radius", "hole_pos"):
                            sub.prop(self, p)
            if self.tooth_mode == 'EXTERNAL':
                col = _section(layout, self, "show_bore", "Furo")
                if col:
                    col.prop(self, "gen_bore_type", text="")
                    if self.gen_bore_type != 'NONE':
                        col.prop(self, "gen_bore")
                        if self.gen_bore_type in {'D_FLAT', 'KEYWAY', 'CROSS'}:
                            col.prop(self, "gen_bore_param")
            col = _section(layout, self, "show_shape", "Hélice, cone e crown")
            if col:
                col.prop(self, "gen_skew")
                col.prop(self, "gen_cone")
                col.prop(self, "gen_crown")
            for p, flag, title in (("sf", "show_sf", "Lateral da frente"), ("sb", "show_sb", "Lateral de trás")):
                col = _section(layout, self, flag, title, p + "_on", 'SNAP_FACE')
                if col:
                    col.prop(self, p + "_mode", text="")
                    for q in ("count", "height", "width", "r_in", "r_out"):
                        col.prop(self, p + "_" + q)
            col = _section(layout, self, "show_motor", "Motor", "is_motor", 'AUTO')
            if col:
                col.prop(self, "speed")
        elif k == 'RACK':
            col = _section(layout, self, "show_teeth", "Cremalheira", icon='MOD_ARRAY')
            if col:
                for p in ("teeth", "module", "thickness", "gen_height"):
                    col.prop(self, p)
                col.label(text="Comprimento: %.4g" % (self.teeth * math.pi * self.module))
            col = _section(layout, self, "show_profile", "Perfil do dente")
            if col:
                for p in ("gen_pressure", "gen_backlash", "gen_clearance", "gen_head"):
                    col.prop(self, p)
        elif k == 'SHAFT':
            col = _section(layout, self, "show_teeth", "Modelo inicial", icon='MESH_CYLINDER')
            if col:
                col.prop(self, "s_model", text="")
                col.prop(self, "radius")
                col.prop(self, "s_length")
                col.label(text="Mudar estes três recarrega as seções", icon='INFO')
            col = layout.column()
            col.row().prop(self, "s_axis", expand=True)
            col.prop(self, "s_fixed")
            col.prop(self, "s_bore")
            self._draw_sections(layout)
            if not self.s_fixed:
                c2 = _section(layout, self, "show_motor", "Motor", "is_motor", 'AUTO')
                if c2:
                    c2.prop(self, "speed")
        elif k == 'CLUTCH':
            col = layout.column(align=True)
            col.prop(self, "c_radius")
            col.prop(self, "c_discs")
            col.prop(self, "c_fric_t")
            col.prop(self, "c_sep_t")
            col.prop(self, "c_gap")
            col.prop(self, "c_tabs")
            col.prop(self, "c_splines")
            col = _section(layout, self, "show_teeth", "Engrenagens e placa atrás da campana", None, 'MESH_CIRCLE')
            if col:
                from .ui import draw_clutch
                draw_clutch(col, self, '_BACK')
            c2 = _section(layout, self, "show_motor", "Motor (na campana)", "is_motor", 'AUTO')
            if c2:
                c2.prop(self, "speed")
            layout.label(text="Cada peça pode ser ajustada depois (Peça ativa)", icon='INFO')
        elif k in CLUTCH_PART_KINDS:
            from .ui import draw_clutch
            draw_clutch(layout, self, k, thick="c_thick")
        elif k in {'SPROCKET', 'CHAIN'}:
            col = layout.column(align=True)
            if k == 'SPROCKET':
                col.prop(self, "teeth")
            else:
                col.prop(self, "lw_teeth_a")
                col.prop(self, "lw_teeth_b")
            col.prop(self, "lw_pitch")
            col.prop(self, "ch_roller")
            col.prop(self, "lw_width")
            col.prop(self, "lw_bore")
            if k == 'CHAIN':
                col = layout.column(align=True)
                col.prop(self, "lw_dist")
                col.prop(self, "lw_angle")
                col.prop(self, "ch_even")
            r = gears.sprocket_pitch_radius(self.teeth if k == 'SPROCKET' else self.lw_teeth_a, self.lw_pitch)
            layout.label(text="Raio primitivo da roda 1: %.4g" % r)
            c2 = _section(layout, self, "show_motor", "Motor (na roda 1)", "is_motor", 'AUTO')
            if c2:
                c2.prop(self, "speed")
        elif k in {'PULLEY', 'BELT'}:
            layout.row().prop(self, "lw_profile", expand=True)
            col = layout.column(align=True)
            if k == 'PULLEY':
                col.prop(self, "lw_r_a", text="Raio")
            else:
                col.prop(self, "lw_r_a")
            if k == 'BELT':
                col.prop(self, "lw_r_b")
                col.prop(self, "lw_dist")
                col.prop(self, "lw_angle")
            col = layout.column(align=True)
            col.label(text="Correia:" if k == 'BELT' else "Canal / dentes (para a correia):")
            col.prop(self, "bt_width")
            col.prop(self, "bt_thick")
            if self.lw_profile == 'TIMING':
                col.prop(self, "bt_pitch")
                col.prop(self, "bt_tooth_h")
                n = max(6, round(2 * math.pi * self.lw_r_a / self.bt_pitch))
                col.label(text="Polia 1: %d dentes (raio %.4g)" % (n, n * self.bt_pitch / (2 * math.pi)))
            col = layout.column(align=True)
            if self.lw_profile in {'FLAT', 'TIMING'}:
                col.prop(self, "pl_flange")
            col.prop(self, "lw_width")
            col.prop(self, "lw_bore")
            c2 = _section(layout, self, "show_motor", "Motor (na polia 1)", "is_motor", 'AUTO')
            if c2:
                c2.prop(self, "speed")
        elif k == 'BEARING':
            col = layout.column()
            for p in ("b_r_in", "b_r_out", "b_width", "b_balls"):
                col.prop(self, p)
            col.prop(self, "mount_on_active")
            if self.mount_on_active:
                col.prop(self, "fit_bore")
        elif k == 'ENGINE':
            col = layout.column()
            col.prop(self, "cylinders")
            col.prop(self, "layout_type")
            if self.layout_type == 'V':
                col.prop(self, "bank_angle")
            for p in ("e_bore", "stroke", "rod_length", "rpm", "counterweights", "liners", "bearings"):
                col.prop(self, p)
            col.label(text="Depois: painel Motor (+ / − cilindros)", icon='INFO')
        col = _section(layout, self, "show_xform", "Transformação", icon='OBJECT_ORIGIN')
        if col:
            if k == 'GEAR' and self.mesh_with_active and context.active_object is not None \
                    and context.active_object.mech.role in {'GEAR', 'RACK'}:
                col.label(text="Engrenando: a posição vem da peça ativa", icon='INFO')
            col.prop(self, "align")
            col.prop(self, "location")
            col.prop(self, "rotation")

    def _draw_sections(self, layout):
        from .ui import draw_section
        box = layout.box()
        row = box.row(align=True)
        row.label(text="Seções ao longo do eixo", icon='ALIGN_JUSTIFY')
        row.prop(self, "s_count", text="")
        total = sum(sec.length for sec in self.s_sections)
        box.label(text="Comprimento total: %.4g   (a 1ª seção fica no início −%s)" % (total, self.s_axis))
        names = {k[0]: (k[1], k[3]) for k in SECTION_KINDS}
        for i, sec in enumerate(self.s_sections):
            b = box.box()
            row = b.row(align=True)
            row.prop(sec, "expanded", text="", icon='DOWNARROW_HLT' if sec.expanded else 'RIGHTARROW', emboss=False)
            nm, ic = names.get(sec.kind, (sec.kind, 'DOT'))
            row.label(text="%d. %s" % (i + 1, nm), icon=ic)
            sub = row.row(align=True)
            sub.prop(sec, "act_up", text="", icon='TRIA_UP', toggle=True)
            sub.prop(sec, "act_down", text="", icon='TRIA_DOWN', toggle=True)
            sub.prop(sec, "act_dup", text="", icon='DUPLICATE', toggle=True)
            sub.prop(sec, "act_del", text="", icon='X', toggle=True)
            if sec.expanded:
                draw_section(b.column(), sec)

    def _sync_sections(self):
        """Seções do painel: carrega o modelo, aplica os botões (subir/descer/duplicar/remover) e a quantidade."""
        secs = self.s_sections
        key = "%s|%.6g|%.6g" % (self.s_model, self.radius, self.s_length)
        if self.s_loaded != key or not len(secs):
            secs.clear()
            for spec in shaft_model_sections(self.s_model, self.radius, self.s_length):
                fill_section(secs.add(), spec, self.radius, self.s_length)
            self.s_loaded = key
            self.s_count = len(secs)
            return
        acted = False
        i = 0
        while i < len(secs):
            sec = secs[i]
            if sec.act_del:
                sec.act_del = False
                acted = True
                if len(secs) > 1:
                    secs.remove(i)
                    continue
            if sec.act_dup:
                sec.act_dup = False
                acted = True
                new = secs.add()
                copy_section(new, sec)
                secs.move(len(secs) - 1, i + 1)
                i += 2
                continue
            if sec.act_up:
                sec.act_up = False
                acted = True
                if i > 0:
                    secs.move(i, i - 1)
            if sec.act_down:
                sec.act_down = False
                acted = True
                if i < len(secs) - 1:
                    secs.move(i, i + 1)
                    i += 1
            i += 1
        if acted:
            self.s_count = len(secs)
            return
        while len(secs) < self.s_count:
            last = secs[len(secs) - 1]
            new = secs.add()
            copy_section(new, last)
            new.kind = 'CYL'
            new.expanded = True
        while len(secs) > self.s_count:
            secs.remove(len(secs) - 1)

    def _note(self, context):
        a = context.active_object
        if not self.mesh_with_active:
            return "No cursor 3D"
        if a is None or a.mech.role not in {'GEAR', 'RACK'}:
            return "Sem engrenagem ativa: no cursor 3D"
        M = preview.engaged_matrix(a, self.teeth, self.module, self.tooth_mode == 'INTERNAL', self.angle,
                                   self.rack_offset, self.inside, self.shift)
        if M is None:
            return "Não dá para engrenar assim: no cursor 3D"
        return "Engrenada em %s" % a.name

    # ------------------------------------------------------------ criação
    def invoke(self, context, event):
        a = context.active_object
        if self.kind == 'GEAR' and a is not None and a.mech.role in {'GEAR', 'RACK'} \
                and not self.properties.is_property_set("module"):
            gi = solver.gear_int(a) if a.mech.role == 'GEAR' else None
            self.module = gi[1] if (gi and not solver.gear_ext(a)) else a.mech.module
            self.thickness = a.mech.thickness
        return self.execute(context)

    def _select(self, context, obj):
        for o in context.view_layer.objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj

    def _apply_direct_dims(self):
        if self.dim_mode != 'DIRECT':
            return
        z = max(self.teeth, 1)
        self.module = max(2.0 * self.d_radius / z, 1e-5)
        self.gen_head = self.d_addendum / self.module - 1.0
        self.gen_clearance = max(self.d_dedendum / self.module - 1.0, -0.95)
        if self.tooth_mode == 'BOTH':
            iz = max(self.inner_teeth, 1)
            self.inner_module = max(2.0 * self.di_radius / iz, 1e-5)
            self.inner_head = self.di_addendum / self.inner_module - 1.0
            self.inner_clearance = max(self.di_dedendum / self.inner_module - 1.0, -0.95)

    def _base_matrix(self, context):
        """Posição/rotação escolhidas em Transformação (ou o cursor 3D)."""
        return object_utils.add_object_align_init(context, self)

    def execute(self, context):
        scene = context.scene
        active = context.active_object
        k = self.kind
        self._apply_direct_dims()
        if k == 'SHAFT':
            self._sync_sections()
        base = self._base_matrix(context)
        if k == 'ENGINE':
            from .operators_engine import create_engine
            root = create_engine(context, dict(
                cylinders=self.cylinders, layout_type=self.layout_type, bank_angle=self.bank_angle,
                bore=self.e_bore, stroke=self.stroke, rod_length=self.rod_length, rpm=self.rpm,
                counterweights=self.counterweights, liners=self.liners, bearings=self.bearings),
                location=base.translation)
            root.rotation_euler = base.to_euler()
            from .operators_engine import rebuild_engine
            rebuild_engine(context, root)
            self._select(context, root)
            solver.invalidate()
            return {'FINISHED'}
        if k == 'BEARING':
            return self._bearing(context, active)
        if k in {'SPROCKET', 'PULLEY', 'CHAIN', 'BELT'}:
            return self._loop_parts(context, base)
        if k == 'CLUTCH' or k in CLUTCH_PART_KINDS:
            return self._clutch(context, base)

        names = {'GEAR': ("Coroa_%dd" if self.tooth_mode == 'INTERNAL' else "Engrenagem_%dd") % self.teeth,
                 'RACK': "Cremalheira", 'SHAFT': "Eixo_fixo" if self.s_fixed else "Eixo"}
        me = bpy.data.meshes.new(names[k])
        me[generate.GEN_FLAG] = True
        obj = bpy.data.objects.new(names[k], me)
        context.collection.objects.link(obj)
        m = obj.mech
        generate._busy.add(obj.name)
        try:
            if k == 'GEAR':
                for key in GEAR_KEYS:
                    setattr(m, key, getattr(self, key))
                m.internal = self.tooth_mode == 'INTERNAL'
                m.both_teeth = self.tooth_mode == 'BOTH'
                m.gen_kind, m.axis, m.role = 'GEAR', 'Z', 'GEAR'
            elif k == 'RACK':
                for key in RACK_KEYS:
                    setattr(m, key, getattr(self, key))
                m.gen_kind, m.axis, m.role = 'RACK', 'X', 'RACK'
            else:
                m.radius, m.thickness, m.axis = self.radius, self.s_length, self.s_axis
                m.shaft_bore = self.s_bore
                m.shaft_sections.clear()
                for src in self.s_sections:
                    copy_section(m.shaft_sections.add(), src)
                if len(self.s_sections) == 1 and self.s_sections[0].kind == 'CYL':
                    m.radius = self.s_sections[0].radius
                m.gen_kind = 'SHAFT'
                m.role = 'FIXED' if self.s_fixed else 'ROTOR'
            if self.is_motor and m.role in {'GEAR', 'ROTOR', 'RACK'}:
                m.is_motor = True
                m.speed = self.speed
        finally:
            generate._busy.discard(obj.name)
        generate.regenerate(obj, force=True)
        if obj.get("mech_gen_error"):
            self.report({'WARNING'}, obj["mech_gen_error"])
        M = None
        if k == 'GEAR' and self.mesh_with_active and active is not None:
            M = preview.engaged_matrix(active, self.teeth, self.module, self.tooth_mode == 'INTERNAL',
                                       self.angle, self.rack_offset, self.inside, self.shift)
        obj.matrix_world = M if M is not None else base
        self._select(context, obj)
        context.view_layer.update()
        solver.capture_rest(obj)
        solver.get_state(scene).written[obj.name] = obj.matrix_basis.copy()
        solver.invalidate()
        return {'FINISHED'}

    def _clutch(self, context, base):
        from . import operators_clutch as OC
        if self.kind == 'CLUTCH':
            gear = {k: getattr(self, "cl_" + k) for k in _CL_KEYS
                    if k.startswith(("gear", "dplate", "rivet", "sleeve"))}
            root = OC.create_clutch(context, base, self.c_radius, self.c_discs, self.c_fric_t, self.c_sep_t,
                                    self.c_gap, self.c_tabs, self.c_splines, gear, self.is_motor, self.speed)
            made = [root] + [o for o in context.scene.objects if o.get(OC.CLUTCH_TAG) == root.name]
            active = root
        else:
            vals = {k: getattr(self, "cl_" + k) for k in _CL_KEYS}
            vals["thickness"] = self.c_thick
            o = OC.make_part(context, self.kind, vals, base)
            context.view_layer.update()
            if o.mech.role != 'NONE':
                solver.capture_rest(o)
                solver.get_state(context.scene).written[o.name] = o.matrix_basis.copy()
                if self.is_motor:
                    o.mech.is_motor, o.mech.speed = True, self.speed
            made, active = [o], o
        for o in context.view_layer.objects:
            o.select_set(False)
        for o in made:
            o.select_set(True)
        context.view_layer.objects.active = active
        solver.invalidate()
        return {'FINISHED'}

    def _pulley_args(self):
        pr = self.lw_profile
        groove = {'V': self.bt_thick, 'ROUND': self.bt_thick / 2.0, 'TIMING': self.bt_tooth_h * 1.1}.get(pr, 0.03)
        flange = self.pl_flange if pr in {'FLAT', 'TIMING'} else 0.0
        width = self.lw_width if self.lw_width > 0 else self.bt_width * (1.25 if pr != 'ROUND' else 1.6) + \
            (0.0 if pr != 'V' else self.bt_thick * 0.6)
        return pr, groove, flange, width

    def _loop_parts(self, context, base):
        from . import operators_loops as OL
        k = self.kind
        rot = Matrix.Rotation(self.lw_angle, 4, 'Z')
        M2 = base @ rot @ Matrix.Translation((self.lw_dist, 0, 0))
        made = []
        if k in {'SPROCKET', 'CHAIN'}:
            ta = self.teeth if k == 'SPROCKET' else self.lw_teeth_a
            a = OL.make_sprocket(context, ta, self.lw_pitch, self.lw_width, self.lw_bore, self.ch_roller, base,
                                 self.is_motor, self.speed)
            made.append(a)
            if k == 'CHAIN':
                b = OL.make_sprocket(context, self.lw_teeth_b, self.lw_pitch, self.lw_width, self.lw_bore,
                                     self.ch_roller, M2)
                made.append(b)
                loop = OL.make_loop(context, 'CHAIN', [(a, False), (b, False)],
                                    dict(ch_pitch=self.lw_pitch, ch_roller=self.ch_roller, ch_even=self.ch_even),
                                    matrix=base)
                made.insert(0, loop)
        else:
            pr, groove, flange, width = self._pulley_args()
            a = OL.make_pulley(context, pr, self.lw_r_a, width, groove, flange, self.lw_bore, 0, self.bt_pitch, base,
                               self.is_motor, self.speed)
            made.append(a)
            if k == 'BELT':
                b = OL.make_pulley(context, pr, self.lw_r_b, width, groove, flange, self.lw_bore, 0, self.bt_pitch, M2)
                made.append(b)
                loop = OL.make_loop(context, 'BELT', [(a, False), (b, False)],
                                    dict(bt_profile=pr, bt_width=self.bt_width, bt_thick=self.bt_thick,
                                         bt_pitch=self.bt_pitch, bt_tooth_h=self.bt_tooth_h), matrix=base)
                made.insert(0, loop)
                if "sobrep" in loop.mech.loop_status:
                    self.report({'WARNING'}, loop.mech.loop_status)
        for o in context.view_layer.objects:
            o.select_set(False)
        for o in made:
            o.select_set(True)
        context.view_layer.objects.active = made[0]
        solver.invalidate()
        return {'FINISHED'}

    def _bearing(self, context, active):
        from .operators_engine import make_bearing, mount_bearing, shaft_radius
        scene = context.scene
        r_in, r_out = self.b_r_in, self.b_r_out
        M = self._base_matrix(context)
        shaft = None
        if (self.mount_on_active and active is not None and active.type == 'MESH'
                and not active.get("mech_bearing_part") and not active.get("mech_bearing")):
            shaft = active
            c, a = preview.shaft_frame(shaft)
            cur = M.translation
            center = c + a * (cur - c).dot(a)
            M = Matrix.LocRotScale(center, Vector((0, 0, 1)).rotation_difference(a).to_matrix(), None)
            if self.fit_bore:
                rs = shaft_radius(shaft, center)
                if rs:
                    r_out = rs * r_out / max(r_in, 1e-9)
                    r_in = rs
        root, inner, outer, balls = make_bearing(context, context.collection, r_in, r_out, self.b_width, M,
                                                 self.b_balls)
        context.view_layer.update()
        if shaft is not None:
            mount_bearing(context, shaft, root)
        self._select(context, root)
        solver.invalidate()
        return {'FINISHED'}


# registra no operador as mesmas propriedades de geometria da peça (sem callbacks)
for _k in GEAR_KEYS + RACK_KEYS + LOOP_KEYS + CLUTCH_KEYS:
    if _k not in MECH_OT_add_part.__annotations__:
        MECH_OT_add_part.__annotations__[_k] = _clone(_k)


# ---------------------------------------------------------------- menu Adicionar

# engrenagem com cubo escalonado e ressaltos atrás (como uma engrenagem de embreagem de moto)
HUB_GEAR = dict(
    teeth=20, module=0.1, thickness=0.5, gen_bore=0.12, body_on=True, body_mirror=False,
    bf_rim=0.2, bf_pocket=0.1, bf_hub_r=0.35, bf_hub_len=0.0,
    bk_rim=0.15, bk_pocket=0.0, bk_hub_r=0.55, bk_hub_len=0.3, bk_step_r=0.3, bk_step_len=0.25,
    bk_lug_count=6, bk_lug_h=0.12, bk_lug_w=0.35, bk_lug_len=0.0,
)


# engrenagem com cubo e um degrau mais largo na ponta (flange), com entalhes na borda
FLANGE_GEAR = dict(
    teeth=20, module=0.1, thickness=0.5, gen_bore=0.12, body_on=True, body_mirror=False,
    bf_rim=0.2, bf_pocket=0.0, bf_hub_r=0.0,
    bk_rim=0.2, bk_pocket=0.0, bk_hub_r=0.35, bk_hub_len=0.2, bk_step_r=0.7, bk_step_len=0.3,
    bk_lug_count=8, bk_lug_mode='NOTCHES', bk_lug_on='STEP', bk_lug_h=0.15, bk_lug_w=0.35, bk_lug_len=0.0,
)


class MECH_MT_add_clutch(bpy.types.Menu):
    bl_label = "Embreagem (veículos)"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_REGION_WIN'
        from .operators_clutch import basket_back_defaults
        for kind in ('CLUTCH',) + CLUTCH_PART_KINDS:
            item = [it for it in KIND_ITEMS if it[0] == kind][0]
            op = layout.operator("mech.add_part", text=item[1], icon=item[3])
            op.kind = kind
            if kind in ('CLUTCH', 'BASKET'):
                # campana: engrenagem afastada do fundo, presa por um cubo, com placa rebitada atrás
                for k, v in basket_back_defaults().items():
                    setattr(op, "cl_" + k, v)


class MECH_MT_add(bpy.types.Menu):
    bl_idname = "MECH_MT_add"
    bl_label = "Mecânica"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_REGION_WIN'
        for label, kind, mode, icon in (
                ("Engrenagem", 'GEAR', 'EXTERNAL', 'MESH_CIRCLE'),
                ("Coroa interna", 'GEAR', 'INTERNAL', 'MESH_TORUS'),
                ("Engrenagem com dentes internos e externos", 'GEAR', 'BOTH', 'MESH_TORUS'),
                ("Cremalheira", 'RACK', None, 'MOD_ARRAY'),
                ("Eixo", 'SHAFT', None, 'MESH_CYLINDER'),
                ("Rolamento", 'BEARING', None, 'MESH_UVSPHERE'),
                ("Motor (virabrequim)", 'ENGINE', None, 'MOD_BUILD'),
                ("Roda dentada (corrente)", 'SPROCKET', None, 'SETTINGS'),
                ("Polia", 'PULLEY', None, 'MESH_CYLINDER'),
                ("Corrente (com 2 rodas)", 'CHAIN', None, 'LINKED'),
                ("Correia (com 2 polias)", 'BELT', None, 'MOD_CURVE')):
            op = layout.operator("mech.add_part", text=label, icon=icon)
            op.kind = kind
            if mode:
                op.tooth_mode = mode
        layout.menu("MECH_MT_add_clutch", icon='AUTOMERGE_ON')
        layout.menu("MECH_MT_add_shift", icon='FORCE_HARMONIC')
        layout.menu("MECH_MT_add_wheels", icon='MESH_TORUS')
        op = layout.operator("mech.add_part", text="Engrenagem com cubo e ressaltos", icon='MOD_SOLIDIFY')
        op.kind = 'GEAR'
        op.tooth_mode = 'EXTERNAL'
        for k, v in HUB_GEAR.items():
            setattr(op, k, v)
        op = layout.operator("mech.add_part", text="Engrenagem com flange entalhada", icon='MOD_SOLIDIFY')
        op.kind = 'GEAR'
        op.tooth_mode = 'EXTERNAL'
        for k, v in FLANGE_GEAR.items():
            setattr(op, k, v)
        layout.separator()
        layout.menu("MECH_MT_add_presets", icon='PRESET')
        layout.menu("MECH_MT_add_library", icon='ASSET_MANAGER')
        layout.separator()
        layout.operator("mech.loop_from_selected", text="Corrente nas rodas selecionadas", icon='CON_FOLLOWPATH').kind = 'CHAIN'
        layout.operator("mech.loop_add_free", text="Corrente solta (ligar depois)", icon='LINKED').kind = 'CHAIN'
        layout.operator("mech.loop_add_free", text="Correia solta (ligar depois)", icon='LINKED').kind = 'BELT'
        layout.operator("mech.loop_from_selected", text="Correia nas rodas selecionadas", icon='CON_FOLLOWPATH').kind = 'BELT'
        layout.separator()
        layout.operator("mech.demo", text="Cena de exemplo", icon='PLAY')


def _add_menu(self, context):
    self.layout.separator()
    self.layout.menu("MECH_MT_add", icon='MOD_BUILD')


# ---------------------------------------------------------------- seções do eixo

def _shaft(context):
    o = context.active_object
    if o is None or o.mech.role not in {'ROTOR', 'FIXED'}:
        return None
    return o


class MECH_OT_section_add(bpy.types.Operator):
    """Adiciona uma seção ao eixo (logo depois da selecionada)"""
    bl_idname = "mech.section_add"
    bl_label = "Adicionar seção"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Tipo", items=SECTION_KINDS, default='CYL')

    @classmethod
    def poll(cls, context):
        return _shaft(context) is not None

    def execute(self, context):
        o = _shaft(context)
        m = o.mech
        generate._busy.add(o.name)
        try:
            if not len(m.shaft_sections):
                first = m.shaft_sections.add()       # o eixo atual vira a primeira seção
                first.kind, first.length, first.radius = 'CYL', max(m.thickness, 0.01), m.radius
                m.shaft_active = 0
            ref = m.shaft_sections[min(m.shaft_active, len(m.shaft_sections) - 1)]
            sec = m.shaft_sections.add()
            fill_section(sec, dict(kind=self.kind), ref.radius, max(ref.length * 0.5, 0.01))
            new_i = len(m.shaft_sections) - 1
            target = min(m.shaft_active + 1, new_i)
            m.shaft_sections.move(new_i, target)
            m.shaft_active = target
            m.gen_kind = 'SHAFT'
        finally:
            generate._busy.discard(o.name)
        generate.regenerate(o, force=True)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_section_remove(bpy.types.Operator):
    """Remove a seção selecionada"""
    bl_idname = "mech.section_remove"
    bl_label = "Remover seção"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = _shaft(context)
        return o is not None and len(o.mech.shaft_sections) > 1

    def execute(self, context):
        o = _shaft(context)
        m = o.mech
        m.shaft_sections.remove(m.shaft_active)
        m.shaft_active = max(0, min(m.shaft_active, len(m.shaft_sections) - 1))
        generate.regenerate(o, force=True)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_section_move(bpy.types.Operator):
    """Move a seção selecionada para cima ou para baixo (ordem ao longo do eixo)"""
    bl_idname = "mech.section_move"
    bl_label = "Mover seção"
    bl_options = {'REGISTER', 'UNDO'}

    direction: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        o = _shaft(context)
        return o is not None and len(o.mech.shaft_sections) > 1

    def execute(self, context):
        o = _shaft(context)
        m = o.mech
        j = m.shaft_active + self.direction
        if 0 <= j < len(m.shaft_sections):
            m.shaft_sections.move(m.shaft_active, j)
            m.shaft_active = j
            generate.regenerate(o, force=True)
            solver.invalidate()
        return {'FINISHED'}


class MECH_OT_section_duplicate(bpy.types.Operator):
    """Duplica a seção selecionada"""
    bl_idname = "mech.section_duplicate"
    bl_label = "Duplicar seção"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = _shaft(context)
        return o is not None and len(o.mech.shaft_sections) > 0

    def execute(self, context):
        o = _shaft(context)
        m = o.mech
        src = m.shaft_sections[m.shaft_active]
        generate._busy.add(o.name)
        try:
            sec = m.shaft_sections.add()
            copy_section(sec, src)
            new_i = len(m.shaft_sections) - 1
            m.shaft_sections.move(new_i, m.shaft_active + 1)
            m.shaft_active += 1
        finally:
            generate._busy.discard(o.name)
        generate.regenerate(o, force=True)
        solver.invalidate()
        return {'FINISHED'}


class MECH_UL_sections(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        from .properties import SECTION_KINDS
        names = {k[0]: (k[1], k[3]) for k in SECTION_KINDS}
        name, ic = names.get(item.kind, (item.kind, 'DOT'))
        row = layout.row(align=True)
        row.label(text="%d. %s" % (index + 1, name), icon=ic)
        detail = "c=%.3g" % item.length
        if item.kind == 'GEAR':
            detail += "  %d dentes" % item.teeth
        else:
            detail += "  r=%.3g" % item.radius
        row.label(text=detail)


_classes = (MECH_OT_add_part, MECH_MT_add_clutch, MECH_MT_add,
            MECH_OT_section_add, MECH_OT_section_remove, MECH_OT_section_move, MECH_OT_section_duplicate,
            MECH_UL_sections)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.VIEW3D_MT_add.append(_add_menu)


def unregister():
    bpy.types.VIEW3D_MT_add.remove(_add_menu)
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
