import math

import bpy
from bpy.props import (
    BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
    PointerProperty, StringProperty, CollectionProperty,
)

ROLE_ITEMS = [
    ('NONE', "Nenhum", "Objeto não participa do mecanismo"),
    ('GEAR', "Engrenagem", "Gira em torno do eixo; usa número de dentes e módulo"),
    ('ROTOR', "Peça rotativa", "Eixo, polia, manivela, came, alavanca, roda... gira em torno do eixo"),
    ('RACK', "Cremalheira", "Barra dentada que desliza ao longo do eixo"),
    ('SLIDER', "Peça deslizante", "Pistão, luva, seguidor, carro... desliza ao longo do eixo"),
    ('ROD', "Biela", "Posicionada automaticamente por uma conexão Biela-Manivela"),
    ('FIXED', "Fixa (não se move)", "Eixo fixo, carcaça, bloco do motor, anel externo de rolamento..."),
]

AXIS_SPACE_ITEMS = [
    ('LOCAL', "Local", "O eixo acompanha a rotação da peça (eixo do próprio objeto)"),
    ('WORLD', "Global", "O eixo é X, Y ou Z do mundo, não importa como a peça está girada"),
]

AXIS_ITEMS = [
    ('X', "X", "Eixo X local"),
    ('Y', "Y", "Eixo Y local"),
    ('Z', "Z", "Eixo Z local"),
]

MOTOR_ITEMS = [
    ('CONSTANT', "Velocidade constante", "Gira (RPM) ou desliza (unidades/s) a velocidade constante"),
    ('OSCILLATE', "Oscilante", "Vai e volta em forma senoidal"),
    ('MANUAL', "Manual / animado", "Use o valor 'Posição do motor' e anime-o com keyframes"),
    ('DRAG', "Arrastar com o mouse", "Mova/gire a peça com G ou R: o movimento fica preso ao eixo escolhido "
                                     "e o resto do mecanismo acompanha"),
]

LINK_ITEMS = [
    ('GEAR', "Engrenamento externo", "Duas engrenagens de dentes externos (giram em sentidos opostos)", 'MESH_CIRCLE', 0),
    ('GEAR_INTERNAL', "Engrenagem interna", "Pinhão dentro de uma coroa de dentes internos (mesmo sentido)", 'MESH_TORUS', 1),
    ('COAXIAL', "Mesmo eixo (solidárias)", "Peças presas no mesmo eixo giram juntas", 'LINKED', 2),
    ('BELT', "Correia / corrente", "Polias ou rodas dentadas ligadas por correia ou corrente", 'MOD_CURVE', 3),
    ('RACK', "Pinhão-cremalheira", "Rotação do pinhão <-> translação da cremalheira", 'MOD_ARRAY', 4),
    ('WORM', "Sem-fim / coroa", "Parafuso sem-fim acionando uma coroa (não reversível)", 'MOD_SCREW', 5),
    ('RATIO', "Relação livre", "Alvo = origem x relação + deslocamento (rotação ou translação)", 'DRIVER', 6),
    ('CRANK', "Biela-manivela", "Manivela/virabrequim que move um pistão através de uma biela", 'CON_PIVOT', 7),
    ('CONTACT', "Contato (empurrar)", "A origem só empurra o alvo quando toca nele", 'MOD_PHYSICS', 8),
    ('ATTACH', "Prender (fixar)", "O alvo fica preso à origem e acompanha todo o seu movimento "
                                  "(contrapeso no virabrequim, rolamento no eixo, peça parafusada)", 'PINNED', 9),
    ('DOG', "Embreagem de garras", "Peças no mesmo eixo com dentes/entalhes laterais: giram juntas quando "
                                   "encostam as faces (garras dentro dos entalhes)", 'SNAP_FACE', 11),
    ('BEARING', "Rolamento (esferas)", "Gira a gaiola com as esferas na velocidade correta entre o anel "
                                       "interno (origem) e o externo", 'MESH_UVSPHERE', 10),
    ('CLUTCH', "Embreagem (fricção)", "Acoplada: o alvo gira junto com a origem. Desacoplada: o alvo fica "
                                      "livre (parado). Ao acoplar de novo, segue sem pular. Dá para animar",
     'AUTOMERGE_ON', 12),
    ('SHIFT_SHAFT', "Trambulador → eixo de câmbio", "O eixo de câmbio (pedal) gira e volta a cada troca do "
                                                    "trambulador, no sentido da troca", 'SORT_DESC', 15),
    ('CAM', "Came → válvula", "O ressalto do eixo de comando abre a válvula (sobe e desce conforme o perfil)",
     'IPO_EASE_IN_OUT', 16),
    ('ROCKER', "Válvula → balancim", "O balancim gira junto com a válvula (abre o quanto a válvula desce)",
     'DRIVER_ROTATIONAL_DIFFERENCE', 17),
    ('DETENT', "Trambulador → alavanca limitadora", "O rolete da alavanca acompanha o perfil da estrela "
                                                     "(sobe nos picos e assenta nos vales)", 'MOD_SMOOTH', 18),
    ('SHIFT_DRUM', "Trambulador → garfo", "O giro do trambulador move o garfo ao longo do eixo dele, "
                                         "seguindo a canaleta escolhida", 'FORCE_HARMONIC', 13),
    ('FORK_SLIDE', "Garfo → engrenagem deslizante", "A engrenagem anda junto com o garfo ao longo do "
                                                   "próprio eixo, sem deixar de girar", 'ARROW_LEFTRIGHT', 14),
]

CONTACT_MODE_ITEMS = [
    ('STAY', "Fica onde foi empurrada", "A peça é empurrada e permanece na nova posição (atrito)"),
    ('SPRING', "Volta (mola)", "A peça volta para o repouso quando não há contato (seguidor de came, tucho)"),
]

DIR_ITEMS = [
    ('AUTO', "Automático", "Escolhe o lado que exige menor deslocamento"),
    ('POS', "Positivo", "A peça só pode ser empurrada no sentido positivo do eixo"),
    ('NEG', "Negativo", "A peça só pode ser empurrada no sentido negativo do eixo"),
]


def _role_update(self, context):
    from . import solver
    obj = self.id_data
    if self.role != 'NONE' and not self.rest_valid:
        solver.capture_rest(obj)
    solver.invalidate()


def _generic_update(self, context):
    from . import solver
    solver.invalidate()


def _geom_update(self, context):
    """Parâmetro de geometria mudou: refaz a malha (se ela foi gerada pelo addon)."""
    from . import generate, solver
    generate.regenerate(self.id_data)
    solver.invalidate()


TOOTH_MODES = [
    ('EXTERNAL', "Externos", "Dentes por fora"),
    ('INTERNAL', "Internos (coroa)", "Só dentes por dentro"),
    ('BOTH', "Externos e internos", "Dentes por fora e por dentro"),
]


def _get_tooth_mode(self):
    if self.internal:
        return 1
    return 2 if self.both_teeth else 0


def _set_tooth_mode(self, value):
    self.internal = value == 1
    self.both_teeth = value == 2
    from . import generate, solver
    generate.regenerate(self.id_data)
    solver.invalidate()


def _pending_update(self, context):
    from . import preview
    preview.refresh(context)


def _engine_rpm_update(self, context):
    from . import operators_engine
    root = self.id_data
    if isinstance(root, bpy.types.Object):
        operators_engine.engine_rpm_changed(root)


def _engine_update(self, context):
    from . import operators_engine
    operators_engine.schedule_engine_rebuild(self.id_data.name)


def _attach_mode_update(self, context):
    from . import solver
    solver.capture_attach(self)
    solver.invalidate()


def _enabled_update(self, context):
    from . import solver
    if self.enabled:
        self.auto_paused = False
    solver.on_enable_toggle(self.id_data)


def _time_scale_update(self, context):
    from . import solver
    solver.invalidate(clear_meshes=False)


def _regen(obj):
    from . import generate, solver
    generate.regenerate(obj)
    solver.invalidate()


# --- medidas diretas (como no Add Gear do Blender): calculadas a partir do módulo e vice-versa
def _get_radius(self):
    return self.teeth * self.module / 2.0


def _set_radius(self, v):
    # medidas diretas: adendo e dedendo ficam fixos em unidades (como no Add Gear)
    add, ded = _get_add(self), _get_ded(self)
    from . import generate
    generate._busy.add(self.id_data.name)
    try:
        self.module = max(2.0 * v / max(self.teeth, 1), 1e-5)
        self.gen_head = add / self.module - 1.0
        self.gen_clearance = max(ded / self.module - 1.0, -0.95)
    finally:
        generate._busy.discard(self.id_data.name)
    _regen(self.id_data)


def _get_add(self):
    return self.module * (1.0 + self.gen_head)


def _set_add(self, v):
    self.gen_head = max(v / max(self.module, 1e-9) - 1.0, -1.0)


def _get_ded(self):
    return self.module * (1.0 + self.gen_clearance)


def _set_ded(self, v):
    self.gen_clearance = max(v / max(self.module, 1e-9) - 1.0, -0.95)


def _inner_mod(self):
    return self.inner_module if self.inner_module > 0 else self.module


def _get_iradius(self):
    return self.inner_teeth * _inner_mod(self) / 2.0


def _set_iradius(self, v):
    add, ded = _get_iadd(self), _get_ided(self)
    from . import generate
    generate._busy.add(self.id_data.name)
    try:
        self.inner_module = max(2.0 * v / max(self.inner_teeth, 1), 1e-5)
        self.inner_head = add / self.inner_module - 1.0
        self.inner_clearance = max(ded / self.inner_module - 1.0, -0.95)
    finally:
        generate._busy.discard(self.id_data.name)
    _regen(self.id_data)


def _get_iadd(self):
    return _inner_mod(self) * (1.0 + self.inner_head)


def _set_iadd(self, v):
    self.inner_head = max(v / max(_inner_mod(self), 1e-9) - 1.0, -1.0)


def _get_ided(self):
    return _inner_mod(self) * (1.0 + self.inner_clearance)


def _set_ided(self, v):
    self.inner_clearance = max(v / max(_inner_mod(self), 1e-9) - 1.0, -0.95)


SECTION_KINDS = [
    ('CYL', "Cilindro", "Trecho redondo (use um raio maior para saliência/colar, menor para canal)", 'MESH_CYLINDER', 0),
    ('CONE', "Cone (transição)", "Muda do raio para o raio final ao longo do trecho", 'MESH_CONE', 1),
    ('HEX', "Sextavado", "", 'SEQ_CHROMA_SCOPE', 2),
    ('SQUARE', "Quadrado", "", 'MESH_PLANE', 3),
    ('SPLINE', "Estriado", "Eixo com estrias (ranhuras retas)", 'ALIGN_JUSTIFY', 4),
    ('FLAT', "Plano em D", "Redondo com uma face plana", 'MESH_CIRCLE', 5),
    ('GEAR', "Engrenagem embutida", "Dentes de engrenagem no próprio eixo (engrena com as outras peças)",
     'MESH_CIRCLE', 6),
    ('GROOVE', "Entalhe (canal)", "Canal em volta do eixo: reto, em V ou redondo", 'MOD_THICKNESS', 7),
    ('RING', "Anel (com canal)", "Canal com um anel de retenção encaixado", 'MESH_TORUS', 8),
    ('THREAD', "Rosca", "Rosca helicoidal (passo e profundidade)", 'MOD_SCREW', 9),
    ('KEYWAY', "Rasgo de chaveta", "Redondo com um rasgo reto para chaveta", 'SNAP_EDGE', 10),
]

EDGE_ITEMS = [
    ('NONE', "Reta", "Borda viva"),
    ('CHAMFER', "Chanfro", "Corte a 45°"),
    ('ROUND', "Arredondada", "Bevel redondo (raio)"),
]

GROOVE_SHAPES = [
    ('SQUARE', "Reto", "Canal de fundo reto"),
    ('V', "Em V", "Canal em V"),
    ('ROUND', "Redondo", "Canal de fundo redondo"),
]


def _section_update(self, context):
    _regen(self.id_data)


def _sg_get_r(self):
    return self.teeth * self.module / 2.0


def _sg_set_r(self, v):
    add, ded = _sg_get_add(self), _sg_get_ded(self)
    self.module = max(2.0 * v / max(self.teeth, 1), 1e-5)
    self.g_head = max(add / self.module - 1.0, -1.0)
    self.g_clearance = max(ded / self.module - 1.0, -0.95)


def _sg_get_add(self):
    return self.module * (1.0 + self.g_head)


def _sg_set_add(self, v):
    self.g_head = max(v / max(self.module, 1e-9) - 1.0, -1.0)


def _sg_get_ded(self):
    return self.module * (1.0 + self.g_clearance)


def _sg_set_ded(self, v):
    self.g_clearance = max(v / max(self.module, 1e-9) - 1.0, -0.95)



def _sp_anchor_upd(self, context):
    from . import springs
    try:
        springs.update_spring(self.id_data, force=True)
    except Exception as e:
        print("[Mecânica] mola:", e)


def _sp_anchor_toggle(self, context):
    from . import springs
    if self.sp_anchor_on:
        springs.set_anchor_world(self.id_data, self.id_data.matrix_world.translation.copy())
    _sp_anchor_upd(self, context)


def _sp_anchor_obj(self, context):
    """Trocou a peça: mantém a ponta no mesmo lugar, só converte as coordenadas."""
    from . import springs
    o = self.id_data
    w = o.get("mech_sp_anchor_w")
    from mathutils import Vector
    w = Vector(w) if w is not None else o.matrix_world.translation.copy()
    springs.set_anchor_world(o, w)
    _sp_anchor_upd(self, context)

class MECH_ShaftSection(bpy.types.PropertyGroup):
    """Um trecho do eixo."""
    kind: EnumProperty(name="Tipo", items=SECTION_KINDS, default='CYL', update=_section_update)
    length: FloatProperty(name="Comprimento", default=0.5, min=0.001, unit='LENGTH', update=_section_update)
    radius: FloatProperty(name="Raio", default=0.1, min=0.001, unit='LENGTH', update=_section_update)
    radius_end: FloatProperty(name="Raio final", default=0.05, min=0.001, unit='LENGTH', update=_section_update)
    count: IntProperty(name="Estrias", default=8, min=3, max=64, update=_section_update)
    depth: FloatProperty(name="Profundidade", default=0.02, min=0.0, unit='LENGTH', update=_section_update,
                         description="Profundidade das estrias / do plano")
    teeth: IntProperty(name="Dentes", default=12, min=4, max=400, update=_section_update)
    module: FloatProperty(name="Módulo", default=0.05, min=0.001, precision=4, unit='LENGTH', update=_section_update)
    pressure: FloatProperty(name="Ângulo de pressão", default=20.0, min=10.0, max=35.0, update=_section_update)
    skew: FloatProperty(name="Hélice", default=0.0, subtype='ANGLE', update=_section_update)
    # engrenagem embutida: as mesmas opções da engrenagem
    g_dim_mode: EnumProperty(name="Medidas por", items=[
        ('MODULE', "Módulo", "Dentes e módulo"),
        ('DIRECT', "Medidas diretas", "Raio, adendo e dedendo em unidades (como o Add Gear)")],
        default='MODULE', update=_section_update)
    g_head: FloatProperty(name="Adendo extra", default=0.0, min=-1.0, max=3.0, update=_section_update,
                          description="Adendo além de 1 módulo (−1 = ponta no raio primitivo)")
    g_clearance: FloatProperty(name="Folga de fundo", default=0.25, min=-0.95, max=3.0, update=_section_update,
                               description="Dedendo além de 1 módulo (negativo = dente mais baixo)")
    g_backlash: FloatProperty(name="Folga (% do módulo)", default=5.0, min=0.0, max=40.0, update=_section_update)
    g_shift: FloatProperty(name="Deslocamento de perfil", default=0.0, soft_min=-0.5, soft_max=0.8,
                           update=_section_update)
    g_undercut: BoolProperty(name="Rebaixo (undercut)", default=False, update=_section_update)
    g_samples: IntProperty(name="Qualidade do perfil", default=6, min=3, max=30, update=_section_update)
    g_cone: FloatProperty(name="Ângulo cônico", default=0.0, subtype='ANGLE', soft_min=-0.8, soft_max=0.8,
                          update=_section_update, description="Dentes afinando ao longo do trecho (engrenagem cônica)")
    g_radius: FloatProperty(name="Raio", unit='LENGTH', get=_sg_get_r, set=_sg_set_r,
                            description="Raio primitivo (o módulo é calculado)")
    g_addendum: FloatProperty(name="Adendo", unit='LENGTH', get=_sg_get_add, set=_sg_set_add,
                              description="Da linha primitiva até a ponta do dente")
    g_dedendum: FloatProperty(name="Dedendo", unit='LENGTH', get=_sg_get_ded, set=_sg_set_ded,
                              description="Da linha primitiva até a base do dente")
    width: FloatProperty(name="Largura", default=0.03, min=0.0005, unit='LENGTH', update=_section_update,
                         description="Largura do canal / do anel / do rasgo")
    groove_shape: EnumProperty(name="Forma", items=GROOVE_SHAPES, default='SQUARE', update=_section_update)
    position: FloatProperty(name="Posição", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_section_update,
                            description="Onde fica o canal/anel dentro do trecho (0 = início, 1 = fim)")
    pitch: FloatProperty(name="Passo", default=0.02, min=0.001, unit='LENGTH', update=_section_update,
                         description="Avanço da rosca por volta")
    left: BoolProperty(name="Rosca esquerda", default=False, update=_section_update)
    edge_start: EnumProperty(name="Borda do início", items=EDGE_ITEMS, default='NONE', update=_section_update)
    edge_start_size: FloatProperty(name="Tamanho", default=0.01, min=0.0, unit='LENGTH', update=_section_update)
    edge_end: EnumProperty(name="Borda do fim", items=EDGE_ITEMS, default='NONE', update=_section_update)
    edge_end_size: FloatProperty(name="Tamanho", default=0.01, min=0.0, unit='LENGTH', update=_section_update)
    # só para a interface
    expanded: BoolProperty(name="Aberta", default=True, options={'SKIP_SAVE'})
    act_up: BoolProperty(name="Subir", default=False)
    act_down: BoolProperty(name="Descer", default=False)
    act_dup: BoolProperty(name="Duplicar", default=False)
    act_del: BoolProperty(name="Remover", default=False)


# (nome, passo, rolete, largura interna) em mm
CHAIN_PRESETS = {
    '415': ("415 (moto, 1/2\")", 12.7, 7.77, 4.76), '420': ("420 (moto)", 12.7, 7.77, 6.35),
    '428': ("428 (moto 125–150)", 12.7, 8.51, 7.75), '520': ("520 (moto)", 15.875, 10.16, 6.35),
    '525': ("525 (moto)", 15.875, 10.16, 7.94), '530': ("530 (moto)", 15.875, 10.16, 9.53),
    '630': ("630 (moto)", 19.05, 11.91, 9.53),
    'A25': ("ANSI 25", 6.35, 3.30, 3.18), 'A35': ("ANSI 35 (bucha)", 9.525, 5.08, 4.77),
    'A40': ("ANSI 40", 12.7, 7.92, 7.85), 'A50': ("ANSI 50", 15.875, 10.16, 9.40),
    'A60': ("ANSI 60", 19.05, 11.91, 12.57), 'A80': ("ANSI 80", 25.4, 15.88, 15.75),
    'I08B': ("ISO 08B", 12.7, 8.51, 7.75), 'I10B': ("ISO 10B", 15.875, 10.16, 9.65),
    'CAM25H': ("Comando 25H (motor de moto)", 6.35, 4.0, 4.0),
}
CHAIN_PRESET_ITEMS = [('CUSTOM', "Personalizada", "Medidas digitadas")] + \
    [(k, v[0], "passo %.3f mm, rolete %.2f mm, largura %.2f mm" % v[1:]) for k, v in CHAIN_PRESETS.items()]


_VT_CHAIN_ITEMS = []


def _vt_chain_items():
    if not _VT_CHAIN_ITEMS:
        _VT_CHAIN_ITEMS.append(('AUTO', "Automática (pelo tamanho do motor)", ""))
        for k, v in CHAIN_PRESETS.items():
            _VT_CHAIN_ITEMS.append((k, v[0], ""))
    return _VT_CHAIN_ITEMS


def _drive_side_update(self, context):
    """Trocar o lado zera o deslocamento (ele era contado a partir da outra ponta)."""
    if abs(self.vt_drive_x) > 0:
        self.vt_drive_x = 0.0          # isso já refaz o motor
    else:
        _engine_update(self, context)


def _chain_preset_update(self, context):
    v = CHAIN_PRESETS.get(self.ch_preset)
    if v is None:
        return
    self.ch_pitch = v[1] / 1000.0
    self.ch_roller = v[2] / 1000.0
    self.ch_width = v[3] / 1000.0
    if self.ch_preset == 'A35':
        self.ch_style = 'BUSH'


def _loop_update(self, context):
    from . import loops
    loops.mark_dirty(self.id_data)


class MECH_LoopWheel(bpy.types.PropertyGroup):
    """Uma roda (coroa, polia, engrenagem...) por onde passa a corrente/correia, na ordem do percurso."""
    obj: PointerProperty(name="Roda", type=bpy.types.Object, update=_loop_update)
    inside: BoolProperty(name="Por fora do laço", default=False, update=_loop_update,
                         description="A corrente/correia passa pelo outro lado desta roda (esticador pelas costas): "
                                     "ela gira no sentido contrário")
    radius: FloatProperty(name="Raio nesta roda", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                          description="Raio do percurso nesta roda (0 = automático pela peça)")


class MECH_SectionSpec(bpy.types.PropertyGroup):
    """Mesma coisa que MECH_ShaftSection, mas para o painel 'Adicionar' (sem refazer malha)."""


def _clone_section_props():
    A = MECH_SectionSpec.__annotations__ = {}
    for name, d in MECH_ShaftSection.__annotations__.items():
        kw = dict(d.keywords)
        kw.pop("update", None)
        A[name] = d.function(**kw)


_clone_section_props()


class MECH_ObjectProps(bpy.types.PropertyGroup):
    role: EnumProperty(name="Tipo de peça", items=ROLE_ITEMS, default='NONE', update=_role_update)
    axis: EnumProperty(name="Eixo", items=AXIS_ITEMS, default='Z', update=_geom_update,
                       description="Único eixo em que a peça pode girar (peças que giram) ou deslizar (peças que deslizam)")
    axis_space: EnumProperty(name="Espaço do eixo", items=AXIS_SPACE_ITEMS, default='LOCAL', update=_generic_update)

    # engrenagem
    teeth: IntProperty(name="Dentes", default=20, min=3, max=1000, update=_geom_update)
    module: FloatProperty(name="Módulo", default=0.1, min=0.0001, precision=4, unit='LENGTH',
                          description="Módulo da engrenagem (diâmetro primitivo / número de dentes)",
                          update=_geom_update)
    thickness: FloatProperty(name="Largura / comprimento", default=0.2, min=0.0, unit='LENGTH',
                             description="Espessura da peça ao longo do eixo (engrenagem: largura da face; eixo: comprimento)",
                             update=_geom_update)
    internal: BoolProperty(name="Dentes internos (coroa)", default=False, update=_geom_update,
                           description="Coroa com dentes por dentro (engrenagem interna)")
    shift: FloatProperty(name="Deslocamento de perfil", default=0.0, soft_min=-1.0, soft_max=1.0,
                         description="Coeficiente x de deslocamento de perfil (o raio de operação vira (z/2 + x)·m)",
                         update=_geom_update)
    both_teeth: BoolProperty(default=False)
    tooth_mode: EnumProperty(name="Dentes", items=TOOTH_MODES, get=_get_tooth_mode, set=_set_tooth_mode)
    inner_teeth: IntProperty(name="Dentes internos", default=12, min=6, max=400, update=_geom_update)
    inner_module: FloatProperty(name="Módulo interno", default=0.0, min=0.0, precision=4, unit='LENGTH',
                                description="0 = mesmo módulo dos dentes externos", update=_geom_update)
    inner_pressure: FloatProperty(name="Ângulo de pressão", default=20.0, min=10.0, max=35.0, update=_geom_update)
    inner_backlash: FloatProperty(name="Folga (% do módulo)", default=5.0, min=0.0, max=40.0, update=_geom_update)
    inner_clearance: FloatProperty(name="Folga de fundo", default=0.25, min=-0.95, max=3.0, soft_min=-0.9, soft_max=1.0,
                                update=_geom_update,
                                description="Dedendo além de 1 módulo (negativo = dente mais baixo, até 5% do módulo)")
    inner_head: FloatProperty(name="Adendo extra", default=0.0, min=-1.0, max=3.0, soft_min=-1.0, soft_max=1.0,
                           update=_geom_update,
                           description="Adendo além de 1 módulo (−1 = ponta no raio primitivo)")
    inner_profile: EnumProperty(name="Perfil interno", items=[
        ('INVOLUTE', "Evolvente", "Dentes de engrenagem (engrena com outra engrenagem por dentro)"),
        ('STRAIGHT', "Reto (estrias)", "Furo com rasgos retos, como um cubo estriado")],
        default='INVOLUTE', update=_geom_update)
    inner_slot: FloatProperty(name="Largura do rasgo", default=0.5, min=0.05, max=0.95, subtype='FACTOR',
                              update=_geom_update, description="Largura de cada rasgo, em fração do passo")
    inner_angle: FloatProperty(name="Giro dos dentes internos", default=0.0, subtype='ANGLE', update=_geom_update)
    # hélice / cone / crown
    gen_skew: FloatProperty(name="Hélice (skewness)", default=0.0, subtype='ANGLE', soft_min=-0.8, soft_max=0.8,
                            update=_geom_update, description="Ângulo de hélice: dentes inclinados (engrenagem helicoidal)")
    gen_cone: FloatProperty(name="Ângulo cônico", default=0.0, subtype='ANGLE', soft_min=-0.8, soft_max=0.8,
                            update=_geom_update, description="A engrenagem afina ao longo da largura (cônica)")
    gen_crown: FloatProperty(name="Crown", default=0.0, unit='LENGTH', update=_geom_update,
                             description="Desloca as pontas dos dentes ao longo do eixo (dentes inclinados para a face)")
    # lateral da frente
    sf_on: BoolProperty(name="Lateral da frente", default=False, update=_geom_update)
    sf_mode: EnumProperty(name="Tipo", items=[
        ('DOGS', "Garras (dentes laterais)", "Dentes saindo da face, que entram nos entalhes de outra peça"),
        ('SLOTS', "Entalhes laterais", "Colar na face com entalhes onde as garras de outra peça encaixam"),
    ], default='DOGS', update=_geom_update)
    sf_count: IntProperty(name="Quantidade", default=4, min=1, max=64, update=_geom_update)
    sf_height: FloatProperty(name="Altura", default=0.08, min=0.0, unit='LENGTH', update=_geom_update)
    sf_r_in: FloatProperty(name="Raio interno", default=0.12, min=0.0, unit='LENGTH', update=_geom_update,
                           description="Use os mesmos raios e quantidade na peça que vai encaixar")
    sf_r_out: FloatProperty(name="Raio externo", default=0.4, min=0.0, unit='LENGTH', update=_geom_update)
    sf_width: FloatProperty(name="Largura (fração do passo)", default=0.45, min=0.05, max=0.9, update=_geom_update)
    # lateral de trás
    sb_on: BoolProperty(name="Lateral de trás", default=False, update=_geom_update)
    sb_mode: EnumProperty(name="Tipo", items=[
        ('DOGS', "Garras (dentes laterais)", "Dentes saindo da face, que entram nos entalhes de outra peça"),
        ('SLOTS', "Entalhes laterais", "Colar na face com entalhes onde as garras de outra peça encaixam"),
    ], default='DOGS', update=_geom_update)
    sb_count: IntProperty(name="Quantidade", default=4, min=1, max=64, update=_geom_update)
    sb_height: FloatProperty(name="Altura", default=0.08, min=0.0, unit='LENGTH', update=_geom_update)
    sb_r_in: FloatProperty(name="Raio interno", default=0.12, min=0.0, unit='LENGTH', update=_geom_update,
                           description="Use os mesmos raios e quantidade na peça que vai encaixar")
    sb_r_out: FloatProperty(name="Raio externo", default=0.4, min=0.0, unit='LENGTH', update=_geom_update)
    sb_width: FloatProperty(name="Largura (fração do passo)", default=0.45, min=0.05, max=0.9, update=_geom_update)
    # trocar malha (com pré-visualização)
    pending_mesh: PointerProperty(name="Nova malha", type=bpy.types.Mesh, update=_pending_update,
                                  description="Malha para colocar na peça (aparece em pré-visualização antes de aplicar)")
    pending_scale: FloatProperty(name="Escala", default=1.0, min=1e-6, update=_pending_update)
    pending_center: BoolProperty(name="Centralizar na origem da peça", default=True, update=_pending_update)
    pending_rotate: EnumProperty(name="Girar", items=[
        ('NONE', "Sem girar", ""), ('X90', "X 90°", ""), ('Y90', "Y 90°", ""), ('Z90', "Z 90°", ""),
        ('X-90', "X −90°", ""), ('Y-90', "Y −90°", "")], default='NONE', update=_pending_update)
    radius: FloatProperty(name="Raio", default=0.5, min=0.0001, unit='LENGTH',
                          description="Raio efetivo (polia, roda, eixo) usado por correias, cremalheiras e rolamentos",
                          update=_geom_update)

    # geometria gerada pelo addon (a malha é refeita quando estes valores mudam)
    gen_kind: EnumProperty(name="Malha gerada", items=[
        ('NONE', "Malha própria", "A malha não é gerada pelo addon"),
        ('GEAR', "Engrenagem", ""), ('RACK', "Cremalheira", ""), ('SHAFT', "Eixo", ""),
        ('SPROCKET', "Roda dentada (corrente)", ""), ('PULLEY', "Polia", ""),
        ('CHAIN', "Corrente", ""), ('BELT', "Correia", ""),
        ('CLUTCH_HUB', "Cubo de embreagem", ""), ('FRICTION', "Disco de embreagem (fricção)", ""),
        ('SEPARATOR', "Disco separador", ""), ('BASKET', "Campana", ""), ('PRESSURE', "Platô", ""),
        ('BALANCER', "Balanceiro", ""), ('DRUM', "Trambulador", ""), ('FORK', "Garfo seletor", ""),
        ('SHIFT_SHAFT', "Eixo de câmbio", ""), ('TIRE', "Pneu", ""), ('RIM', "Aro / roda", ""),
        ('CAMSHAFT', "Eixo de comando", ""), ('VALVE', "Válvula", ""),
        ('SPRING', "Mola", ""), ('ROCKER', "Balancim", ""), ('PUSHROD', "Vareta", ""),
        ('SHIFT_CLAW', "Garra de seleção", ""), ('STOPPER', "Alavanca limitadora", ""),
    ], default='NONE')
    gen_bore: FloatProperty(name="Furo (raio)", default=0.1, min=0.0, unit='LENGTH', update=_geom_update)
    gen_bore_type: EnumProperty(name="Tipo de furo", items=[
        ('NONE', "Sem furo", ""), ('ROUND', "Redondo", ""), ('D_FLAT', "Redondo com plano (D)", ""),
        ('KEYWAY', "Com rasgo de chaveta", ""), ('HEX', "Sextavado", ""), ('SQUARE', "Quadrado", ""),
        ('CROSS', "Cruz", "")], default='ROUND', update=_geom_update)
    gen_bore_param: FloatProperty(name="Ajuste do furo", default=0.0, min=0.0, unit='LENGTH', update=_geom_update)
    gen_pressure: FloatProperty(name="Ângulo de pressão", default=20.0, min=10.0, max=35.0, update=_geom_update)
    gen_backlash: FloatProperty(name="Folga (% do módulo)", default=5.0, min=0.0, max=40.0, update=_geom_update)
    gen_clearance: FloatProperty(name="Folga de fundo", default=0.25, min=-0.95, max=3.0, soft_min=-0.9, soft_max=1.0,
                                update=_geom_update,
                                description="Dedendo além de 1 módulo (negativo = dente mais baixo, até 5% do módulo)")
    gen_head: FloatProperty(name="Adendo extra", default=0.0, min=-1.0, max=3.0, soft_min=-1.0, soft_max=1.0,
                           update=_geom_update,
                           description="Adendo além de 1 módulo (−1 = ponta no raio primitivo)")
    gen_undercut: BoolProperty(name="Rebaixo (undercut)", default=False, update=_geom_update)
    gen_samples: IntProperty(name="Qualidade do perfil", default=8, min=3, max=30, update=_geom_update)
    gen_rim: FloatProperty(name="Base (aro da coroa)", default=0.2, min=0.0, unit='LENGTH', update=_geom_update,
                           description="Espessura do aro por fora dos dentes internos")
    dim_mode: EnumProperty(name="Medidas por", items=[
        ('MODULE', "Módulo", "Tamanho definido pelo módulo e pelas frações do perfil"),
        ('DIRECT', "Medidas diretas", "Raio, adendo, dedendo e base em unidades (como no Add Gear do Blender)"),
    ], default='MODULE')
    d_radius: FloatProperty(name="Raio", unit='LENGTH', get=_get_radius, set=_set_radius,
                            description="Raio primitivo dos dentes externos")
    d_addendum: FloatProperty(name="Adendo", unit='LENGTH', get=_get_add, set=_set_add,
                              description="Altura do dente acima do raio primitivo")
    d_dedendum: FloatProperty(name="Dedendo", unit='LENGTH', get=_get_ded, set=_set_ded,
                              description="Profundidade do dente abaixo do raio primitivo")
    gen_base: FloatProperty(name="Base", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Espessura do aro abaixo dos dentes (0 = disco cheio). Como no Add Gear")
    di_radius: FloatProperty(name="Raio", unit='LENGTH', get=_get_iradius, set=_set_iradius,
                             description="Raio primitivo dos dentes internos")
    di_addendum: FloatProperty(name="Adendo", unit='LENGTH', get=_get_iadd, set=_set_iadd)
    di_dedendum: FloatProperty(name="Dedendo", unit='LENGTH', get=_get_ided, set=_set_ided)
    # corpo (aro, alma, cubo, nervuras, furos de alívio)
    body_on: BoolProperty(name="Corpo detalhado", default=False, update=_geom_update)
    body_open: BoolProperty(name="Vazado (sem alma)", default=False, update=_geom_update,
                            description="Tira o fundo entre o cubo e o aro: só as nervuras ligam os dois")
    body_mirror: BoolProperty(name="Trás igual à frente", default=False, update=_geom_update,
                              description="Usa as medidas da frente também na face de trás")
    rib_count: IntProperty(name="Nervuras", default=0, min=0, max=32, update=_geom_update)
    rib_width: FloatProperty(name="Largura da nervura", default=0.05, min=0.001, unit='LENGTH', update=_geom_update)
    hole_count: IntProperty(name="Furos de alívio", default=0, min=0, max=32, update=_geom_update)
    hole_radius: FloatProperty(name="Raio do furo", default=0.08, min=0.001, unit='LENGTH', update=_geom_update)
    hole_pos: FloatProperty(name="Posição (raio)", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Distância do centro aos furos (0 = no meio da alma)")
    hole_shape: EnumProperty(name="Forma dos furos", items=[
        ('ROUND', "Redondos", "Furos redondos (raio e posição abaixo)"),
        ('WINDOW', "Janelas arredondadas", "Janelas do cubo até o aro, com braços entre elas e cantos arredondados "
                                           "(como engrenagens de bomba de óleo / comando)")],
        default='ROUND', update=_geom_update)
    hole_spoke_w: FloatProperty(name="Largura dos braços", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                                description="Largura dos braços entre as janelas (0 = automático)")
    hole_corner: FloatProperty(name="Raio dos cantos", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                               description="Arredondamento dos cantos das janelas (0 = automático)")
    hole_angle: FloatProperty(name="Giro das janelas", default=0.0, subtype='ANGLE', update=_geom_update)
    # corrente / correia (o objeto do laço)
    loop_kind: EnumProperty(name="Tipo", items=[('NONE', "Nenhum", ""), ('CHAIN', "Corrente", ""),
                                                ('BELT', "Correia", "")], default='NONE', update=_loop_update)
    loop_wheels: CollectionProperty(type=MECH_LoopWheel)
    loop_active: IntProperty(default=0)
    loop_offset: FloatProperty(name="Deslocamento axial", default=0.0, unit='LENGTH', update=_loop_update,
                               description="Move a corrente/correia ao longo do eixo das rodas")
    ch_pitch: FloatProperty(name="Passo", default=0.1, min=0.001, unit='LENGTH', update=_loop_update,
                            description="Distância entre os roletes (centro a centro)")
    ch_roller: FloatProperty(name="Diâmetro do rolete", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                             description="0 = automático (0,625 × passo)")
    ch_width: FloatProperty(name="Largura interna", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                            description="Espaço entre as placas internas (0 = automático)")
    ch_plate_h: FloatProperty(name="Altura da placa", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                              description="0 = automático (0,9 × passo)")
    ch_plate_t: FloatProperty(name="Espessura da placa", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                              description="0 = automático (0,12 × passo)")
    ch_even: BoolProperty(name="Número par de elos", default=True, update=_loop_update,
                          description="Arredonda para um número par de elos (sem elo de emenda)")
    bt_profile: EnumProperty(name="Perfil", items=[
        ('FLAT', "Plana", "Correia plana"), ('V', "Em V", "Correia trapezoidal"),
        ('TIMING', "Dentada (sincronizadora)", "Dentes por dentro"), ('ROUND', "Redonda", "Correia redonda (O-ring)"),
        ('POLY_V', "Poly-V (nervurada)", "Várias nervuras em V por dentro (correia de acessórios)")],
        default='FLAT', update=_loop_update)
    bt_width: FloatProperty(name="Largura", default=0.12, min=0.001, unit='LENGTH', update=_loop_update)
    bt_thick: FloatProperty(name="Espessura", default=0.03, min=0.0005, unit='LENGTH', update=_loop_update)
    bt_pitch: FloatProperty(name="Passo dos dentes", default=0.05, min=0.002, unit='LENGTH', update=_loop_update)
    bt_tooth_h: FloatProperty(name="Altura do dente", default=0.02, min=0.0, unit='LENGTH', update=_loop_update)
    loop_status: StringProperty(default="")
    # corrente/correia solta (sem rodas ainda) e personalização dos elos
    loop_free_len: FloatProperty(name="Comprimento (solta)", default=0.3, min=0.001, unit='LENGTH',
                                 update=_loop_update,
                                 description="Distância entre as pontas enquanto a corrente/correia não tem rodas")
    loop_free_r: FloatProperty(name="Raio das pontas (solta)", default=0.05, min=0.001, unit='LENGTH',
                               update=_loop_update)
    loop_free_move: FloatProperty(name="Avanço (solta)", default=0.0, unit='LENGTH', update=_loop_update,
                                  description="Quanto a corrente solta andou (dá para animar)")
    ch_preset: EnumProperty(name="Medida padrão", items=CHAIN_PRESET_ITEMS, default='CUSTOM',
                            update=_chain_preset_update,
                            description="Preenche passo, rolete e largura com as medidas da norma")
    ch_style: EnumProperty(name="Estilo", items=[
        ('ROLLER', "Com rolete", "Corrente de rolos comum"),
        ('ORING', "Com O-ring (retentor)", "Anéis de vedação entre as placas, como nas motos"),
        ('BUSH', "Só bucha (sem rolete)", "Rolete fino (bucha), corrente de comando")],
        default='ROLLER', update=_loop_update)
    ch_waist: FloatProperty(name="Cintura da placa", default=0.72, min=0.3, max=1.0, update=_loop_update,
                            description="Largura do meio da placa em relação às pontas (1 = placa reta)")
    ch_outer_h: FloatProperty(name="Altura da placa externa", default=0.0, min=0.0, unit='LENGTH',
                              update=_loop_update, description="0 = igual à interna")
    ch_pin_ext: FloatProperty(name="Pino saliente", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                              description="Quanto o pino passa da placa externa (0 = automático)")
    bt_ribs: IntProperty(name="Nervuras", default=6, min=2, max=40, update=_loop_update,
                         description="Correia Poly-V: quantidade de nervuras")
    # roda dentada / polia
    spr_pitch: FloatProperty(name="Passo da corrente", default=0.1, min=0.001, unit='LENGTH', update=_geom_update)
    spr_roller: FloatProperty(name="Diâmetro do rolete", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                              description="0 = automático (0,625 × passo)")
    spr_phase: FloatProperty(name="Giro dos dentes", default=0.0, subtype='ANGLE', update=_geom_update,
                             description="Ajustado sozinho para os dentes encaixarem na corrente/correia")
    pl_profile: EnumProperty(name="Perfil", items=[
        ('FLAT', "Plana", ""), ('V', "Canal em V", ""), ('TIMING', "Dentada", ""), ('ROUND', "Canal redondo", "")],
        default='FLAT', update=_geom_update)
    pl_flange: FloatProperty(name="Aba (altura)", default=0.03, min=0.0, unit='LENGTH', update=_geom_update,
                             description="Abas laterais que seguram a correia (0 = sem aba)")
    pl_groove: FloatProperty(name="Canal / dente", default=0.03, min=0.0005, unit='LENGTH', update=_geom_update,
                             description="Profundidade do canal (V, redondo) ou dos dentes (dentada)")
    pl_pitch: FloatProperty(name="Passo dos dentes", default=0.05, min=0.002, unit='LENGTH', update=_geom_update)
    # roda dentada / polia: furo com dentes internos, cubo, disco, furos
    wh_inner: BoolProperty(name="Dentes internos no furo", default=False, update=_geom_update,
                           description="Furo com estrias (perfil reto) ou dentes de engrenagem por dentro. Usa os "
                                       "campos de dentes internos (quantidade, módulo, perfil, rasgo, giro)")
    wh_hub_r: FloatProperty(name="Raio do cubo", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Cubo em volta do furo (0 = sem cubo)")
    wh_hub_len: FloatProperty(name="Comprimento do cubo", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                              description="0 = a largura da roda. Maior que a largura = cubo saliente")
    wh_hub_off: FloatProperty(name="Deslocamento do cubo", default=0.0, unit='LENGTH', update=_geom_update,
                              description="Cubo para a frente (+) ou para trás (−), ao longo do eixo")
    wh_web_t: FloatProperty(name="Espessura do disco", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Disco entre o cubo e o aro mais fino que os dentes (0 = maciça)")
    wh_web_off: FloatProperty(name="Deslocamento do disco", default=0.0, unit='LENGTH', update=_geom_update,
                              description="Disco para a frente (+) ou para trás (−)")
    wh_rim: FloatProperty(name="Altura do aro", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                          description="Do pé dos dentes até o disco (0 = automático)")
    wh_holes: IntProperty(name="Furos de alívio", default=0, min=0, max=24, update=_geom_update)
    wh_hole_shape: EnumProperty(name="Forma dos furos", items=[('ROUND', "Redondos", ""),
                                                              ('SECTOR', "Janelas (setores)", "Como nas coroas de moto")],
                                default='ROUND', update=_geom_update)
    wh_hole_r: FloatProperty(name="Raio dos furos", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                             description="0 = automático")
    wh_hole_pos: FloatProperty(name="Distância dos furos ao centro", default=0.0, min=0.0, unit='LENGTH',
                               update=_geom_update, description="0 = no meio do disco")
    wh_bolts: IntProperty(name="Furos de parafuso", default=0, min=0, max=24, update=_geom_update)
    wh_bolt_r: FloatProperty(name="Raio dos parafusos", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                             description="0 = automático")
    wh_bolt_pcd: FloatProperty(name="Raio do círculo dos parafusos", default=0.0, min=0.0, unit='LENGTH',
                               update=_geom_update, description="0 = automático")
    # eixo por seções
    shaft_sections: CollectionProperty(type=MECH_ShaftSection)
    shaft_bore: FloatProperty(name="Furo central (eixo oco)", default=0.0, min=0.0, unit='LENGTH',
                              update=_geom_update, description="Raio do furo ao longo de todo o eixo (0 = maciço)")
    shaft_active: IntProperty(default=0)
    gen_height: FloatProperty(name="Altura da base", default=0.3, min=0.001, unit='LENGTH', update=_geom_update)
    rack_length: FloatProperty(name="Comprimento útil", default=2.0, min=0.0, unit='LENGTH',
                               description="Comprimento dentado da cremalheira (para saber se o pinhão está sobre ela)")

    # limites
    use_limits: BoolProperty(name="Limitar curso", default=False, update=_generic_update)
    limit_min: FloatProperty(name="Mín", default=-1.0,
                             description="Rotação: graus. Translação: unidades da cena", update=_generic_update)
    limit_max: FloatProperty(name="Máx", default=1.0,
                             description="Rotação: graus. Translação: unidades da cena", update=_generic_update)

    # motor
    is_motor: BoolProperty(name="É motor (move sozinha)", default=False, update=_generic_update)
    motor_mode: EnumProperty(name="Modo", items=MOTOR_ITEMS, default='CONSTANT', update=_generic_update)
    speed: FloatProperty(name="Velocidade", default=30.0,
                         description="RPM para peças que giram, unidades/segundo para peças que deslizam",
                         update=_generic_update)
    amplitude: FloatProperty(name="Amplitude", default=45.0,
                             description="Graus (rotação) ou unidades (translação)", update=_generic_update)
    frequency: FloatProperty(name="Frequência (Hz)", default=0.5, min=0.0, update=_generic_update)
    phase: FloatProperty(name="Fase / início", default=0.0,
                         description="Graus (rotação) ou unidades (translação)", update=_generic_update)
    drive_value: FloatProperty(name="Posição do motor", default=0.0,
                               description="Modo manual: graus (rotação) ou unidades (translação). Pode receber keyframes (tecla I)",
                               update=_generic_update)

    # repouso
    rest_valid: BoolProperty(default=False)
    rest_matrix: FloatVectorProperty(size=16, default=(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))


class MECH_CamLobe(bpy.types.PropertyGroup):
    """Um ressalto do eixo de comando."""
    name: StringProperty(default="Ressalto")
    z: FloatProperty(name="Posição no eixo", default=0.0, unit='LENGTH', update=_geom_update)
    angle: FloatProperty(name="Ângulo do nariz", default=0.0, subtype='ANGLE', update=_geom_update,
                         description="Para onde aponta o nariz do ressalto com o eixo em repouso")
    lift: FloatProperty(name="Levantamento", default=0.007, min=0.0, unit='LENGTH', update=_geom_update)
    duration: FloatProperty(name="Duração (graus do comando)", default=math.radians(120.0), min=math.radians(20),
                            max=math.radians(300), subtype='ANGLE', update=_geom_update,
                            description="Quanto o ressalto fica abrindo a válvula (no giro do comando; "
                                        "no virabrequim é o dobro)")
    base_r: FloatProperty(name="Raio da base", default=0.012, min=0.0005, unit='LENGTH', update=_geom_update)
    width: FloatProperty(name="Largura", default=0.009, min=0.0005, unit='LENGTH', update=_geom_update)


class MECH_DrumTrack(bpy.types.PropertyGroup):
    """Uma canaleta do trambulador: onde fica no tambor e quanto o garfo anda em cada posição."""
    name: StringProperty(name="Nome", default="Garfo")
    z: FloatProperty(name="Posição no tambor", default=0.0, unit='LENGTH', update=_geom_update,
                     description="Centro da canaleta ao longo do eixo do tambor (0 = meio)")
    angle: FloatProperty(name="Ângulo do pino do garfo", default=0.0, subtype='ANGLE', update=_geom_update,
                         description="Onde o pino do garfo toca o tambor, em volta do eixo (0 = +X local do "
                                     "tambor, com o tambor no repouso)")
    offsets: FloatVectorProperty(name="Deslocamento do garfo", size=8, default=(0.0,) * 8, unit='LENGTH',
                                 update=_geom_update,
                                 description="Quanto o garfo sai do centro em cada posição do trambulador "
                                             "(na ordem das marchas do tambor)")


class MECH_Link(bpy.types.PropertyGroup):
    uid: IntProperty(default=0)
    enabled: BoolProperty(name="Ativa", default=True, update=_generic_update)
    link_type: EnumProperty(name="Tipo", items=LINK_ITEMS, default='GEAR', update=_generic_update)
    source: PointerProperty(name="Origem (motora)", type=bpy.types.Object, update=_generic_update)
    target: PointerProperty(name="Alvo (movida)", type=bpy.types.Object, update=_generic_update)
    reverse: BoolProperty(name="Inverter sentido", default=False, update=_generic_update)

    # engate
    clutch_engaged: BoolProperty(name="Embreagem acoplada", default=True, update=_generic_update,
                                 description="Acoplada = o alvo segue a origem. Pode ser animada (tecla I)")
    check_engagement: BoolProperty(
        name="Só transmite se estiver tocando", default=False, update=_generic_update,
        description="Verifica a posição real das peças a cada quadro: se uma engrenagem deslizar "
                    "para fora do engrenamento, deixa de transmitir movimento")
    tolerance: FloatProperty(name="Tolerância", default=0.05, min=0.0, unit='LENGTH', update=_generic_update)

    ratio: FloatProperty(name="Relação", default=1.0, update=_generic_update,
                         description="Relação livre. Rotação em graus e translação em unidades: "
                                     "ex. 1 grau -> 0.01 unidade = 0.01")
    offset: FloatProperty(name="Deslocamento", default=0.0, update=_generic_update)
    drum_track: IntProperty(name="Canaleta", default=0, min=0, update=_generic_update,
                            description="Qual canaleta do trambulador guia este garfo (1ª = 0)")
    crossed: BoolProperty(name="Correia cruzada", default=False, update=_generic_update)
    loop_owner: PointerProperty(type=bpy.types.Object)
    loop_managed: BoolProperty(default=False)
    worm_starts: IntProperty(name="Entradas do sem-fim", default=1, min=1, max=10, update=_generic_update)

    # biela-manivela
    rod: PointerProperty(name="Biela", type=bpy.types.Object, update=_generic_update,
                         description="Objeto da biela (opcional). Será posicionado entre o moente e o pino do pistão")
    pin_object: PointerProperty(name="Pino da manivela", type=bpy.types.Object, update=_generic_update,
                                description="Empty filho da manivela marcando o moente. Se vazio, usa Raio e Ângulo")
    wrist_object: PointerProperty(name="Pino do pistão", type=bpy.types.Object, update=_generic_update,
                                  description="Empty filho do pistão marcando o pino. Se vazio, usa a origem do pistão")
    crank_radius: FloatProperty(name="Raio da manivela", default=0.3, min=0.0, unit='LENGTH', update=_generic_update)
    crank_angle: FloatProperty(name="Ângulo do moente", default=0.0, subtype='ANGLE', update=_generic_update,
                               description="Posição angular do moente no repouso (0 = apontando para o pistão)")
    rod_length: FloatProperty(name="Comprimento da biela", default=0.0, min=0.0, unit='LENGTH',
                              update=_generic_update,
                              description="0 = automático (distância no repouso entre moente e pino do pistão)")

    # contato
    contact_mode: EnumProperty(name="Comportamento", items=CONTACT_MODE_ITEMS, default='STAY', update=_generic_update)
    contact_dir: EnumProperty(name="Sentido", items=DIR_ITEMS, default='AUTO', update=_generic_update)
    max_travel: FloatProperty(name="Curso máximo de busca", default=2.0, min=0.0,
                              description="Translação: unidades. Rotação: graus", update=_generic_update)
    contact_step: FloatProperty(name="Passo de busca", default=0.02, min=0.0001,
                                description="Translação: unidades. Rotação: graus", update=_generic_update)
    use_evaluated: BoolProperty(name="Usar malha com modificadores", default=True, update=_generic_update)

    # prender
    attach_mode: EnumProperty(name="Como acompanha", items=[
        ('FULL', "Tudo (gira junto)", "O alvo acompanha posição e rotação da origem, como se fosse parafusado"),
        ('CARRIER', "Sem girar junto (mancal)", "O alvo acompanha a origem, mas não gira com o giro próprio dela "
                                                 "(rolamento, mancal, suporte de um eixo que gira)"),
    ], default='FULL', update=lambda self, context: _attach_mode_update(self, context))
    attach_valid: BoolProperty(default=False)
    attach_rel: FloatVectorProperty(size=16, default=(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))

    # rolamento
    bearing_outer: PointerProperty(name="Anel externo", type=bpy.types.Object, update=_generic_update,
                                   description="Anel externo (vazio = parado). Se ele girar, a gaiola considera os dois")
    bearing_ratio: FloatProperty(name="Ø esfera / Ø primitivo", default=0.25, min=0.0, max=0.99,
                                 update=_generic_update,
                                 description="Diâmetro das esferas dividido pelo diâmetro do círculo das esferas")


class MECH_SceneProps(bpy.types.PropertyGroup):
    enabled: BoolProperty(name="Simulação ao vivo", default=False,
                          description="Calcula o mecanismo a cada mudança de quadro",
                          update=lambda self, context: _enabled_update(self, context))
    links: CollectionProperty(type=MECH_Link)
    active_link: IntProperty(default=0)
    next_uid: IntProperty(default=1)
    substeps: IntProperty(name="Subpassos", default=1, min=1, max=32,
                          description="Divisões por quadro. Aumente se peças rápidas atravessarem outras sem empurrar")
    time_scale: FloatProperty(
        name="Câmera lenta", default=1.0, min=0.001, soft_max=1.0, max=10.0, precision=3,
        update=lambda self, context: _time_scale_update(self, context),
        description="Velocidade do tempo da simulação. 1 = tempo real; 0,1 = 10x mais lento. As RPM "
                    "continuam as reais; só a animação fica mais lenta para os dentes não parecerem "
                    "girar ao contrário (efeito estroboscópico)")
    max_resim: IntProperty(name="Máx. quadros a recalcular", default=2000, min=0,
                           description="Ao voltar na linha do tempo, refaz a simulação desde o início até este limite")
    precision: IntProperty(name="Precisão do contato", default=10, min=2, max=30,
                           description="Iterações da busca binária no contato")
    show_engagement_tolerance: FloatProperty(name="Tolerância de detecção", default=0.02, min=0.0, unit='LENGTH')

    # posicionar (atalhos de passo)
    move_step: FloatProperty(name="Passo de movimento", default=0.1, min=0.0, unit='LENGTH',
                             description="Quanto cada atalho de passo move a peça")
    rotate_step: FloatProperty(name="Passo de rotação", default=0.2617993877991494, min=0.0, subtype='ANGLE',
                               description="Quanto cada atalho de passo gira a peça")
    step_space: EnumProperty(name="Eixos do passo", items=[
        ('WORLD', "Mundo", "X, Y e Z do mundo"),
        ('LOCAL', "Local", "Eixos do próprio objeto"),
    ], default='WORLD')
    auto_pause: BoolProperty(
        name="Pausar sozinho para editar", default=True,
        description="Ações que precisam da simulação desligada desligam ela automaticamente; "
                    "o Play (Espaço ou o botão da timeline) liga de novo. Desmarcado: você liga e desliga à mão")
    auto_paused: BoolProperty(default=False)
    links_show_all: BoolProperty(name="Mostrar todas as conexões", default=False,
                                 description="Desligado: a lista mostra só as conexões das peças selecionadas")
    auto_gears: BoolProperty(name="Engrenamento automático", default=True,
                             description="Engrenagens (e cremalheiras) que se tocam passam movimento uma para "
                                         "a outra sozinhas, sem precisar criar conexão. Se afastar, param de transmitir",
                             update=_generic_update)
    carry_attached: BoolProperty(name="Levar peças presas junto", default=True,
                                 description="Ao posicionar uma peça, as peças presas nela vão junto")


def _preview_update(self, context):
    """Mexer no formulário liga a pré-visualização e atualiza na hora."""
    from . import preview
    if not self.show_preview:
        self.show_preview = True      # chama _preview_toggle_update
    else:
        preview.refresh(context)


def _preview_toggle_update(self, context):
    from . import preview
    preview.refresh(context)


class MECH_EngineProps(bpy.types.PropertyGroup):
    """Parâmetros de um motor procedural (guardados no Empty raiz do motor)."""
    is_engine: BoolProperty(default=False)
    cylinders: IntProperty(name="Cilindros", default=1, min=1, max=16, update=_engine_update)
    layout_type: EnumProperty(name="Disposição", items=[
        ('INLINE', "Em linha", "Cilindros em fila, um moente por cilindro"),
        ('V', "Em V", "Dois cilindros por moente, bancadas em V"),
        ('BOXER', "Boxer (contrapostos)", "Cilindros opostos na horizontal"),
    ], default='INLINE', update=_engine_update)
    bank_angle: FloatProperty(name="Ângulo do V", default=1.5707963267948966, min=0.17, max=2.97,
                              subtype='ANGLE', update=_engine_update)
    bore: FloatProperty(name="Diâmetro do pistão", default=0.8, min=0.01, unit='LENGTH', update=_engine_update)
    stroke: FloatProperty(name="Curso", default=0.8, min=0.01, unit='LENGTH', update=_engine_update,
                          description="Curso do pistão = 2 x raio da manivela")
    rod_length: FloatProperty(name="Comprimento da biela", default=1.5, min=0.01, unit='LENGTH',
                              update=_engine_update)
    rpm: FloatProperty(name="Rotação (RPM)", default=120.0, update=_engine_rpm_update)
    counterweights: BoolProperty(name="Contrapesos", default=True, update=_engine_update)
    liners: BoolProperty(name="Camisas dos cilindros", default=True, update=_engine_update)
    bearings: BoolProperty(name="Rolamentos nos mancais", default=True, update=_engine_update)

    # ---- virabrequim (0 = automático: as medidas que o addon já usava)
    crank_web: EnumProperty(name="Formato dos braços", items=[
        ('RECT', "Retangular", "Braço reto (padrão)"),
        ('ROUND', "Disco (volante, de moto)", "Braço em disco cheio, como nos virabrequins de moto"),
        ('TEARDROP', "Gota", "Braço arredondado: largo no munhão e estreito no moente"),
    ], default='RECT', update=_engine_update)
    crank_web_t: FloatProperty(name="Espessura do braço", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="0 = automático")
    crank_web_w: FloatProperty(name="Largura do braço", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Retangular: largura; Gota: diâmetro na ponta do moente. 0 = automático")
    crank_web_r: FloatProperty(name="Raio do disco / gota", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Disco: raio do disco; Gota: raio do lado do munhão. 0 = automático")
    crank_holes: IntProperty(name="Furos de alívio", default=0, min=0, max=12, update=_engine_update,
                             description="Furos nos braços em disco ou gota (do lado do moente)")
    crank_hole_r: FloatProperty(name="Raio do furo", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                description="0 = automático")
    crank_journal_r: FloatProperty(name="Raio do munhão", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                   description="Raio dos mancais principais. 0 = automático")
    crank_journal_len: FloatProperty(name="Comprimento das pontas", default=0.0, min=0.0, unit='LENGTH',
                                     update=_engine_update, description="Munhões das pontas. 0 = automático")
    crank_pin_r: FloatProperty(name="Raio do moente", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Pino onde a biela gira. 0 = automático")
    crank_pin_bore: FloatProperty(name="Furo do moente", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                  description="Moente oco (raio do furo). 0 = maciço")
    crank_nose_r: FloatProperty(name="Raio da ponta dianteira", default=0.0, min=0.0, unit='LENGTH',
                                update=_engine_update, description="0 = automático")
    crank_nose_len: FloatProperty(name="Comprimento da ponta dianteira", default=0.0, min=0.0, unit='LENGTH',
                                  update=_engine_update, description="0 = automático")
    crank_flange: BoolProperty(name="Flange do volante", default=True, update=_engine_update)
    crank_flange_r: FloatProperty(name="Raio do flange", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                  description="0 = automático")
    crank_flange_t: FloatProperty(name="Espessura do flange", default=0.0, min=0.0, unit='LENGTH',
                                  update=_engine_update, description="0 = automático")
    cw_r: FloatProperty(name="Raio do contrapeso", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                        description="0 = automático")
    cw_span: FloatProperty(name="Abertura do contrapeso", default=130.0, min=20.0, max=300.0, update=_engine_update,
                           description="Ângulo (graus) que o contrapeso cobre")
    cw_t: FloatProperty(name="Espessura do contrapeso", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                        description="0 = automático")
    cw_side: EnumProperty(name="Posição do contrapeso", items=[
        ('WEB', "No braço (centrado)", "Contrapeso no próprio braço do virabrequim"),
        ('INSIDE', "Dentro", "Encostado na face de dentro de cada braço (do lado da biela)"),
        ('OUTSIDE', "Fora", "Encostado na face de fora de cada braço"),
        ('BOTH', "Dentro e fora", "Um contrapeso de cada lado de cada braço"),
    ], default='WEB', update=_engine_update)

    # ---- biela
    rod_big_r: FloatProperty(name="Raio do olhal maior", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="Externo, no moente. 0 = automático")
    rod_small_r: FloatProperty(name="Raio do olhal menor", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Externo, no pino do pistão. 0 = automático")
    rod_big_w: FloatProperty(name="Largura do olhal maior", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="0 = automático")
    rod_small_w: FloatProperty(name="Largura do olhal menor", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automático")
    rod_open: BoolProperty(name="Olhais furados", default=False, update=_engine_update,
                           description="Mostra o furo dos olhais (o moente e o pino passam por dentro)")
    rod_beam: EnumProperty(name="Perfil da haste", items=[
        ('RECT', "Retangular", ""), ('I', "Perfil I", "Haste com rebaixos dos dois lados (biela forjada)"),
        ('H', "Perfil H", "Rebaixos nas laterais (biela de competição)")], default='RECT', update=_engine_update)
    rod_beam_w: FloatProperty(name="Largura da haste", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="Na direção do giro. 0 = automático")
    rod_beam_t: FloatProperty(name="Espessura da haste", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="Na direção do moente. 0 = automático")
    rod_taper: FloatProperty(name="Afinamento", default=1.0, min=0.3, max=1.5, update=_engine_update,
                             description="Largura da haste no olhal menor em relação ao maior")
    rod_flute: FloatProperty(name="Profundidade do rebaixo", default=0.35, min=0.05, max=0.45, update=_engine_update,
                             description="Fração da espessura tirada de cada lado (perfil I/H)")
    rod_bolts: BoolProperty(name="Capa com parafusos", default=False, update=_engine_update)
    rod_bolt_r: FloatProperty(name="Raio do parafuso", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="0 = automático")

    # ---- pistão
    pis_top: FloatProperty(name="Altura do pino ao topo", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                           description="Altura de compressão. 0 = automático")
    pis_skirt: FloatProperty(name="Saia (pino à base)", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="0 = automático")
    pis_crown: EnumProperty(name="Topo", items=[
        ('FLAT', "Plano", ""), ('DOME', "Abaulado (domo)", ""), ('DISH', "Côncavo (bacia)", "")],
        default='FLAT', update=_engine_update)
    pis_crown_h: FloatProperty(name="Altura do domo / bacia", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automático")
    pis_hollow: BoolProperty(name="Oco por baixo", default=False, update=_engine_update,
                             description="Abre a parte de baixo do pistão (paredes, cabeça e apoios do pino)")
    pis_wall: FloatProperty(name="Parede da saia", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                            description="0 = automático")
    pis_crown_t: FloatProperty(name="Espessura da cabeça", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="0 = automático")
    pis_rings: IntProperty(name="Canaletas dos anéis", default=0, min=0, max=5, update=_engine_update)
    pis_ring_w: FloatProperty(name="Largura da canaleta", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="0 = automático")
    pis_ring_d: FloatProperty(name="Profundidade da canaleta", default=0.0, min=0.0, unit='LENGTH',
                              update=_engine_update, description="0 = automático")
    pis_ring_land: FloatProperty(name="Espaço entre canaletas", default=0.0, min=0.0, unit='LENGTH',
                                 update=_engine_update, description="0 = automático")
    pis_ring_top: FloatProperty(name="Distância do topo", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                description="Até a primeira canaleta. 0 = automático")
    pis_pin_r: FloatProperty(name="Raio do pino do pistão", default=0.0, min=0.0, unit='LENGTH',
                             update=_engine_update, description="Também muda o olhal menor da biela. 0 = automático")
    pis_pin_len: FloatProperty(name="Comprimento do pino", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automático")

    # ---- balanceiro (gira 1:1, ao contrário do virabrequim)
    bal_on: BoolProperty(name="Balanceiro", default=False, update=_engine_update,
                         description="Eixo com contrapeso que gira ao contrário do virabrequim para cancelar a vibração")
    bal_dist: FloatProperty(name="Distância ao virabrequim", default=0.0, min=0.0, unit='LENGTH',
                            update=_engine_update, description="Entre os eixos. 0 = automático")
    bal_angle: FloatProperty(name="Posição (ângulo)", default=2.356194490192345, subtype='ANGLE',
                             update=_engine_update, description="Onde fica o balanceiro em volta do virabrequim")
    bal_gears: BoolProperty(name="Engrenagens de acionamento", default=True, update=_engine_update,
                            description="Par de engrenagens iguais (uma no virabrequim, outra no balanceiro)")
    bal_teeth: IntProperty(name="Dentes", default=24, min=8, max=200, update=_engine_update)
    bal_axial: FloatProperty(name="Deslocamento ao longo do eixo", default=0.0, unit='LENGTH',
                             update=_engine_update,
                             description="Contrapeso do balanceiro em relação ao meio do virabrequim (0 = no meio)")
    # ---- comando de válvulas
    vt_on: BoolProperty(name="Comando de válvulas", default=False, update=_engine_update,
                        description="Eixos de comando, válvulas e acionamento (corrente/engrenagem) para os cilindros")
    vt_type: EnumProperty(name="Tipo", items=[
        ('DOHC', "DOHC (duplo no cabeçote)", "Um eixo para admissão e outro para escape em cada bancada"),
        ('SOHC', "SOHC (simples no cabeçote)", "Um eixo por bancada abrindo todas as válvulas (com balancins)"),
        ('OHV', "OHV (no bloco, varetas)", "Eixo no bloco, ao lado do virabrequim; válvulas abertas por varetas")],
        default='SOHC', update=_engine_update)
    vt_valves: IntProperty(name="Válvulas por cilindro", default=2, min=2, max=5, update=_engine_update,
                           description="2 (1+1), 3 (2 adm. + 1 esc.), 4 (2+2) ou 5 (3+2)")
    vt_angle: FloatProperty(name="Ângulo das válvulas", default=math.radians(20.0), min=0.0, max=math.radians(45),
                            subtype='ANGLE', update=_engine_update,
                            description="Inclinação de cada válvula em relação ao eixo do cilindro")
    vt_lift: FloatProperty(name="Levantamento", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                           description="0 = automático")
    vt_duration: FloatProperty(name="Duração (graus do virabrequim)", default=math.radians(240.0),
                               min=math.radians(90), max=math.radians(330), subtype='ANGLE', update=_engine_update)
    vt_lsa: FloatProperty(name="Centro do ressalto (após o PMS)", default=math.radians(108.0),
                          min=math.radians(60), max=math.radians(140), subtype='ANGLE', update=_engine_update,
                          description="Onde a admissão abre mais e, antes do PMS, o escape (graus do virabrequim)")
    vt_head_r: FloatProperty(name="Raio da cabeça (admissão)", default=0.0, min=0.0, unit='LENGTH',
                             update=_engine_update, description="0 = automático; escape fica 85%")
    vt_stem_len: FloatProperty(name="Comprimento da haste", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automático")
    vt_cam_base: FloatProperty(name="Raio da base do ressalto", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automático")
    vt_springs: BoolProperty(name="Molas e pratos", default=True, update=_engine_update)
    vt_stem_r: FloatProperty(name="Raio da haste", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="0 = automático")
    vt_spread: FloatProperty(name="Afastamento das válvulas", default=0.0, min=0.0, unit='LENGTH',
                             update=_engine_update,
                             description="Distância do centro do cilindro até o centro de cada assento (0 = automático)")
    vt_clear: FloatProperty(name="Folga mínima pistão–válvula", default=0.0015, min=0.0, unit='LENGTH',
                            update=_engine_update,
                            description="O cabeçote sobe o necessário para a válvula aberta nunca tocar o pistão")
    vt_cam_gap: FloatProperty(name="Altura do comando", default=0.0, min=-0.1, max=0.2, unit='LENGTH',
                              update=_engine_update, description="Sobe (+) ou desce (−) o comando a partir do "
                                                                 "lugar automático")
    vt_cam_side: FloatProperty(name="Comando para o lado", default=0.0, min=-0.2, max=0.2, unit='LENGTH',
                               update=_engine_update, description="Desloca o comando (SOHC/OHV) para o lado")
    vt_rockers: BoolProperty(name="Balancins (SOHC/OHV)", default=True, update=_engine_update,
                             description="Balancins que levam o movimento do comando até a válvula")
    vt_cam_style: EnumProperty(name="Eixo de comando", items=[
        ('MOTO', "Moto (rolamentos + flange)", ""), ('CAR', "Carro (mancais + chaveta)", ""),
        ('PLAIN', "Simples", "")], default='MOTO', update=_engine_update)
    vt_crank_teeth: IntProperty(name="Dentes no virabrequim", default=0, min=0, max=80, update=_engine_update,
                                description="0 = automático. O comando sempre tem o dobro (gira na metade)")
    vt_wheel_t: FloatProperty(name="Espessura das rodas", default=0.0, min=0.0, unit='LENGTH',
                              update=_engine_update, description="0 = automático")
    vt_chain: EnumProperty(name="Corrente", items=lambda self, ctx: _vt_chain_items(),
                           update=_engine_update, description="Medida da corrente de comando")
    vt_drive: EnumProperty(name="Acionamento", items=[
        ('CHAIN', "Corrente de comando", "Roda no virabrequim e no(s) comando(s) com corrente"),
        ('BELT', "Correia dentada", "Polias dentadas e correia"),
        ('GEARS', "Engrenagens", "Engrenagem no virabrequim e no comando (OHV: engrenam direto)"),
        ('DIRECT', "Só a relação (sem peças)", "Só a relação 2:1, sem peças de acionamento")],
        default='CHAIN', update=_engine_update)
    vt_drive_side: EnumProperty(name="Lado do acionamento", items=[
        ('NEG', "Lado −X (ponta da frente)", "Roda do virabrequim, corrente e roda do comando na ponta −X"),
        ('POS', "Lado +X (outra ponta)", "Roda do virabrequim, corrente e roda do comando na ponta +X")],
        default='NEG', update=_drive_side_update)
    vt_drive_x: FloatProperty(name="Posição do acionamento", default=0.0, unit='LENGTH', update=_engine_update,
                              description="Desloca a roda/corrente ao longo do virabrequim (0 = na ponta dianteira)")
    bal_shaft_obj: PointerProperty(name="Eixo do balanceiro", type=bpy.types.Object, update=_engine_update,
                                   poll=lambda self, o: o.type == 'MESH' and not o.get("mech_engine_root"),
                                   description="Um eixo feito por você (ex.: Eixo com seções). O addon põe ele no "
                                               "lugar do eixo do balanceiro, alinhado e girando junto")
    bal_shaft_off: FloatProperty(name="Deslocamento do eixo", default=0.0, unit='LENGTH', update=_engine_update,
                                 description="Move o eixo escolhido ao longo do eixo do balanceiro")
    bal_gear_x: FloatProperty(name="Posição das engrenagens", default=0.0, unit='LENGTH', update=_engine_update,
                              description="Desloca o par de engrenagens ao longo do eixo (0 = na ponta dianteira)")


BODY_SIDE_KEYS = ("rim", "pocket", "hub_r", "hub_len", "step_r", "step_len",
                  "lug_count", "lug_h", "lug_w", "lug_len", "lug_angle", "lug_mode", "lug_on")


def _add_body_side(prefix, side):
    """Medidas do corpo para uma face (frente = +Z, trás = −Z)."""
    A = MECH_ObjectProps.__annotations__
    u = _geom_update
    A[prefix + "_rim"] = FloatProperty(name="Aro (largura radial)", default=0.15, min=0.001, unit='LENGTH', update=u,
                                       description="Largura do aro embaixo dos dentes, nesta face")
    A[prefix + "_pocket"] = FloatProperty(name="Rebaixo (profundidade)", default=0.05, min=0.0, unit='LENGTH', update=u,
                                          description="Quanto a área entre o cubo e o aro afunda na face %s" % side)
    A[prefix + "_hub_r"] = FloatProperty(name="Raio do cubo", default=0.25, min=0.0, unit='LENGTH', update=u,
                                         description="0 = sem cubo (o rebaixo vai até o furo)")
    A[prefix + "_hub_len"] = FloatProperty(name="Cubo sai", default=0.0, min=0.0, unit='LENGTH', update=u,
                                           description="Quanto o cubo sai além da face %s" % side)
    A[prefix + "_step_r"] = FloatProperty(name="Raio do degrau", default=0.0, min=0.0, unit='LENGTH', update=u,
                                          description="Segundo cilindro na ponta do cubo (0 = sem). Pode ser mais "
                                                      "fino ou mais largo que o cubo (flange / degrau invertido)")
    A[prefix + "_step_len"] = FloatProperty(name="Degrau sai", default=0.0, min=0.0, unit='LENGTH', update=u,
                                            description="Quanto o degrau sai além da ponta do cubo")
    A[prefix + "_lug_count"] = IntProperty(name="Quantidade", default=0, min=0, max=64, update=u,
                                           description="Dentes ou entalhes na borda do cubo / do degrau (0 = sem)")
    A[prefix + "_lug_mode"] = EnumProperty(name="Tipo", items=[
        ('LUGS', "Dentes", "Blocos saindo para fora da borda"),
        ('NOTCHES', "Entalhes", "Rasgos cortados para dentro da borda")], default='LUGS', update=u)
    A[prefix + "_lug_on"] = EnumProperty(name="Onde", items=[
        ('HUB', "Cubo", "Na borda do cubo"), ('STEP', "Degrau", "Na borda do degrau")], default='HUB', update=u)
    A[prefix + "_lug_h"] = FloatProperty(name="Profundidade (radial)", default=0.06, min=0.001, unit='LENGTH',
                                         update=u, description="Quanto o dente sai / o entalhe entra na borda")
    A[prefix + "_lug_w"] = FloatProperty(name="Largura", default=0.4, min=0.05, max=0.95, subtype='FACTOR', update=u,
                                         description="Largura do ressalto, em fração do passo entre ressaltos")
    A[prefix + "_lug_len"] = FloatProperty(name="Comprimento", default=0.0, min=0.0, unit='LENGTH', update=u,
                                           description="Comprimento ao longo do eixo, a partir da ponta "
                                                       "(0 = a altura toda do cubo / degrau)")
    A[prefix + "_lug_angle"] = FloatProperty(name="Ângulo", default=0.0, subtype='ANGLE', update=u,
                                             description="Gira os ressaltos em volta do eixo")


def _add_clutch_props():
    """Medidas das peças de embreagem (cada peça usa as que fazem sentido para ela)."""
    A = MECH_ObjectProps.__annotations__
    u = _geom_update
    L = dict(unit='LENGTH', update=u)

    def f(name, label, default, desc="", **kw):
        A["cl_" + name] = FloatProperty(name=label, default=default, description=desc, **dict(L, **kw))

    def i(name, label, default, desc="", lo=0, hi=200):
        A["cl_" + name] = IntProperty(name=label, default=default, min=lo, max=hi, description=desc, update=u)

    def fr(name, label, default, desc=""):
        A["cl_" + name] = FloatProperty(name=label, default=default, min=0.02, max=0.98, subtype='FACTOR',
                                        description=desc, update=u)
    f("r_in", "Raio interno", 0.042, "Raio de dentro (furo / ponta dos dentes internos)", min=0.0)
    f("r_out", "Raio externo", 0.0585, "Raio de fora (sem as orelhas/dentes)", min=0.0005)
    i("tab_count", "Orelhas / dentes externos", 8, "Disco: orelhas que entram nos rasgos da campana. "
      "Cubo: estrias de fora. Campana: rasgos na parede", 0)
    fr("tab_w", "Largura (fração do passo)", 0.12)
    f("tab_h", "Altura (radial)", 0.004, min=0.0)
    i("spl_count", "Dentes internos / estrias", 24, "Separador: dentes que entram nas estrias do cubo. "
      "Cubo: estrias do furo", 0)
    fr("spl_w", "Largura (fração do passo)", 0.45)
    f("spl_h", "Altura (radial)", 0.003, min=0.0)
    i("groove_count", "Canais no material", 12, "Canais radiais no material de fricção (0 = liso)", 0)
    f("groove_w", "Largura do canal", 0.002, min=0.0)
    f("pad_in", "Raio interno do material", 0.045, min=0.0)
    fr("pad_ratio", "Material de fricção (fração da espessura)", 0.6)
    f("depth", "Profundidade / comprimento", 0.045, "Campana: altura da parede. Cubo: comprimento", min=0.0005)
    f("wall", "Parede", 0.004, "Espessura da parede (campana) / do tambor (cubo, 0 = maciço)", min=0.0)
    f("base", "Fundo", 0.005, "Espessura do fundo (campana) / do flange de trás (cubo)", min=0.0)
    f("boss_r", "Raio do cubo central", 0.017, "Bucha do centro, em volta do furo", min=0.0)
    f("slot_d", "Profundidade dos rasgos", 0.0, "Rasgos da campana a partir da borda (0 = quase até o fundo)",
      min=0.0)
    i("post_count", "Torres das molas", 4, "Torres (cubo) ou furos/copos (platô) das molas", 0, 24)
    f("post_pos", "Raio das torres", 0.028, min=0.0)
    f("post_r", "Raio da torre / copo", 0.0045, min=0.0)
    f("post_h", "Altura da torre / copo", 0.03, min=0.0)
    f("post_hole", "Furo da torre", 0.0025, "Furo do parafuso (0 = sem)", min=0.0)
    f("bore_r", "Raio do furo", 0.010, min=0.0)

    # ---- engrenagens da campana (1 = primária; 2 = segunda, atrás da primeira)
    def gear_set(g, label, on, teeth, module, width, gap):
        A["cl_%s_on" % g] = BoolProperty(name=label, default=on, update=u)
        A["cl_%s_dim" % g] = EnumProperty(name="Medidas por", items=[
            ('MODULE', "Módulo", ""), ('DIRECT', "Medidas diretas", "Raio, adendo e dedendo em unidades")],
            default='MODULE', update=u)
        i(g + "_teeth", "Dentes", teeth, "", 6, 400)
        f(g + "_module", "Módulo", module, min=0.00005)
        f(g + "_w", "Largura", width, min=0.0002)
        A["cl_%s_pressure" % g] = FloatProperty(name="Ângulo de pressão", default=20.0, min=5.0, max=40.0,
                                                update=u)
        A["cl_%s_backlash" % g] = FloatProperty(name="Folga (% do módulo)", default=5.0, min=0.0, max=40.0,
                                                update=u)
        A["cl_%s_shift" % g] = FloatProperty(name="Deslocamento de perfil", default=0.0, soft_min=-0.5,
                                             soft_max=0.8, update=u)
        A["cl_%s_head" % g] = FloatProperty(name="Adendo extra", default=0.0, min=-1.0, max=3.0, update=u)
        A["cl_%s_clear" % g] = FloatProperty(name="Folga de fundo", default=0.25, min=-0.95, max=3.0, update=u)
        A["cl_%s_helix" % g] = FloatProperty(name="Hélice", default=0.0, subtype='ANGLE', soft_min=-0.8,
                                             soft_max=0.8, update=u, description="Dentes helicoidais")
        A["cl_%s_undercut" % g] = BoolProperty(name="Rebaixo (undercut)", default=False, update=u)
        i(g + "_samples", "Qualidade do perfil", 6, "", 3, 30)
        f(g + "_gap", "Afastamento", gap, "Distância até a peça da frente (0 = encostada)", min=0.0)
        f(g + "_hub", "Raio do cubo de ligação", 0.0,
          "Cilindro que liga a engrenagem à peça da frente quando há afastamento (0 = automático)", min=0.0)
        i(g + "_holes", "Furos de alívio", 0, "", 0, 24)
        f(g + "_hole_r", "Raio dos furos", 0.006, min=0.0)
        f(g + "_hole_pos", "Posição dos furos", 0.0, "Raio onde ficam (0 = no meio da alma)", min=0.0)

        def make(g):
            def ga(self):
                return getattr(self, "cl_%s_module" % g) * (1.0 + getattr(self, "cl_%s_head" % g))

            def gd(self):
                return getattr(self, "cl_%s_module" % g) * (1.0 + getattr(self, "cl_%s_clear" % g))

            def gr(self):
                return getattr(self, "cl_%s_teeth" % g) * getattr(self, "cl_%s_module" % g) / 2.0

            def sr(self, v):
                add, ded = ga(self), gd(self)
                mod = max(2.0 * v / max(getattr(self, "cl_%s_teeth" % g), 1), 1e-6)
                setattr(self, "cl_%s_module" % g, mod)
                setattr(self, "cl_%s_head" % g, max(add / mod - 1.0, -1.0))
                setattr(self, "cl_%s_clear" % g, max(ded / mod - 1.0, -0.95))

            def sa(self, v):
                setattr(self, "cl_%s_head" % g, max(v / max(getattr(self, "cl_%s_module" % g), 1e-9) - 1.0, -1.0))

            def sd(self, v):
                setattr(self, "cl_%s_clear" % g,
                        max(v / max(getattr(self, "cl_%s_module" % g), 1e-9) - 1.0, -0.95))
            return gr, sr, ga, sa, gd, sd
        gr, sr, ga, sa, gd, sd = make(g)
        A["cl_%s_radius" % g] = FloatProperty(name="Raio", unit='LENGTH', get=gr, set=sr,
                                              description="Raio primitivo (o módulo é calculado)")
        A["cl_%s_addendum" % g] = FloatProperty(name="Adendo", unit='LENGTH', get=ga, set=sa)
        A["cl_%s_dedendum" % g] = FloatProperty(name="Dedendo", unit='LENGTH', get=gd, set=sd)

    gear_set("gear", "Engrenagem primária", True, 72, 0.002, 0.012, 0.0)
    gear_set("gear2", "Segunda engrenagem", False, 18, 0.002, 0.012, 0.002)
    f("sleeve_r", "Raio da bucha central", 0.0, "Bucha em volta do furo que sai atrás das engrenagens (0 = sem)",
      min=0.0)
    f("sleeve_len", "Comprimento da bucha", 0.0, "Quanto a bucha sai além da última engrenagem", min=0.0)
    f("base_r", "Raio do fundo", 0.0, "0 = igual à parede da campana", min=0.0)
    A["cl_dplate_on"] = BoolProperty(name="Placa com rebites", default=False, update=u,
                                     description="Placa (em flor) rebitada entre a engrenagem e a campana")
    f("dplate_r", "Raio da placa", 0.045, min=0.0)
    i("dplate_lobes", "Pétalas", 6, "0 = redonda", 0, 24)
    f("dplate_t", "Espessura da placa", 0.002, min=0.0001)
    i("rivets", "Rebites", 6, "", 0, 48)
    f("rivet_r", "Raio do rebite", 0.0025, min=0.0)
    f("rivet_pos", "Posição dos rebites", 0.036, min=0.0)
    A["cl_rivets_inside"] = BoolProperty(name="Cabeças por dentro", default=True, update=u,
                                         description="Os rebites atravessam o fundo e aparecem dentro da campana")

    # ---- cubo: flange (disco grande numa ponta)
    f("hf_r", "Raio do flange", 0.0, "Disco grande numa ponta do cubo (0 = sem)", min=0.0)
    f("hf_t", "Espessura do flange", 0.004, min=0.0001)
    A["cl_hf_side"] = EnumProperty(name="Lado", items=[('BACK', "Atrás", "Na face de trás (z = 0)"),
                                                        ('FRONT', "Frente", "Na ponta da frente")],
                                   default='BACK', update=u)
    f("hf_recess_r", "Raio do rebaixo", 0.0, "Rebaixo redondo na face do flange (0 = sem)", min=0.0)
    f("hf_recess_d", "Profundidade do rebaixo", 0.001, min=0.0)
    i("hf_holes", "Furos do flange", 4, "", 0, 24)
    f("hf_hole_r", "Raio dos furos", 0.0025, min=0.0)
    f("hf_hole_pos", "Posição dos furos", 0.028, min=0.0)

    # ---- platô: forma
    f("p_dish", "Elevação do centro", 0.0, "Quanto o miolo sobe (+) ou desce (−) em relação à borda",
      min=-1.0, soft_min=-0.05, soft_max=0.05)
    f("p_rim", "Largura da borda", 0.006, "Faixa plana na borda", min=0.0)
    f("p_slope", "Largura da rampa", 0.008, "Faixa inclinada entre a borda e o miolo", min=0.0)
    A["cl_p_cup_dir"] = EnumProperty(name="Copos", items=[
        ('UP', "Para frente", "Copos saindo da face da frente"),
        ('DOWN', "Para trás", "Copos afundados (bolsões), saindo por trás"),
        ('NONE', "Sem copos", "Só os furos")], default='UP', update=u)
    f("p_cup_wall", "Parede do copo", 0.002, min=0.0001)
    f("p_cup_hole", "Furo do fundo do copo", 0.0, "0 = copo aberto (sem fundo)", min=0.0)
    i("p_ribs", "Nervuras na borda", 0, "Nervuras radiais na borda", 0, 64)
    f("p_rib_h", "Altura da nervura", 0.0015, min=0.0)
    f("p_rib_w", "Largura da nervura", 0.0015, min=0.0)
    f("p_rib_len", "Comprimento da nervura", 0.006, min=0.0)
    A["cl_center_type"] = EnumProperty(name="Furo do centro", items=[
        ('ROUND', "Redondo", ""), ('HEX', "Sextavado", ""), ('SQUARE', "Quadrado", ""), ('D_FLAT', "Em D", ""),
        ('NONE', "Sem furo", "")], default='ROUND', update=u)
    i("p_holes", "Furos de alívio", 0, "", 0, 24)
    f("p_hole_r", "Raio dos furos", 0.004, min=0.0)
    f("p_hole_pos", "Posição dos furos", 0.04, min=0.0)


_add_clutch_props()


def _fork_origin_update(self, context):
    """Troca a origem do garfo (haste <-> centro da garra) sem mexer na peça no mundo."""
    from mathutils import Matrix, Vector
    from . import generate, shift, solver
    obj = self.id_data
    D = shift.fork_D(self)
    off = Vector((D, 0.0, self.fk_z))
    if self.fk_origin != 'CLAW':
        off = -off
    T = Matrix.Translation(off)
    if self.rest_valid:
        solver.set_rest(obj, solver.get_rest(obj) @ T)
    obj.matrix_basis = obj.matrix_basis @ T
    generate.regenerate(obj)
    solver.invalidate()


def _tire_preset_items():
    from .wheels import TIRE_PRESET_ITEMS
    return TIRE_PRESET_ITEMS


def _tread_items():
    from .wheels import TREAD_ITEMS
    return TREAD_ITEMS


def _tire_preset_update(self, context):
    from .wheels import TIRE_PRESETS, INCH
    v = TIRE_PRESETS.get(self.ty_preset)
    if v is None:
        return
    from . import generate
    obj = self.id_data
    generate._busy.add(obj.name)
    try:
        self.ty_kind = v[1]
        self.ty_width = v[2] / 1000.0
        self.ty_aspect = v[3]
        self.ty_rim_d = v[4] * INCH
        moto = v[1] == 'MOTO'
        self.ty_crown = 0.85 if moto else 0.15
        self.ty_wall = (0.006 if moto else 0.011)
        self.ty_depth = (0.004 if moto else 0.007)
        self.ty_groove_w = self.ty_width * (0.06 if moto else 0.045)
    finally:
        generate._busy.discard(obj.name)
    generate.regenerate(obj)


def _cam_style_update(self, context):
    st = self.cam_style
    if st == 'CUSTOM':
        return
    from . import generate
    obj = self.id_data
    generate._busy.add(obj.name)
    try:
        if st == 'MOTO':
            self.cam_end_front = 'FLANGE_BEARING'
            self.cam_end_back = 'BEARING'
            self.cam_journals = 0
        else:
            self.cam_end_front = 'KEYWAY'
            self.cam_end_back = 'JOURNAL'
            self.cam_journals = max(self.cam_journals, 3)
    finally:
        generate._busy.discard(obj.name)
    generate.regenerate(obj)


def _add_powertrain_props():
    A = MECH_ObjectProps.__annotations__
    u = _geom_update
    L = dict(min=0.0, unit='LENGTH', update=u)

    def f(name, label, default, desc="", **kw):
        opts = dict(L)
        opts.update(kw)
        A[name] = FloatProperty(name=label, default=default, description=desc, **opts)
    # balanceiro (eixo de giro = Z local)
    f("bal_length", "Comprimento", 0.16)
    f("bal_shaft_r", "Raio do eixo", 0.010)
    # eixo de câmbio (moto)
    f("ss_length", "Comprimento", 0.20)
    f("ss_r", "Raio do eixo", 0.007)
    f("ss_spl_len", "Comprimento da ponta estriada", 0.022, "Onde encaixa o pedal (0 = sem estrias)")
    f("ss_spl_r", "Raio da ponta estriada", 0.0, "0 = pouco maior que o eixo")
    A["ss_spl_count"] = IntProperty(name="Estrias do pedal", default=22, min=3, max=60, update=u)
    f("ss_spl_depth", "Profundidade das estrias", 0.0007)
    f("ss_arm_pos", "Posição do braço", 0.010, "Distância da ponta de dentro até o braço", min=-10.0)
    f("ss_arm_len", "Comprimento do braço", 0.045, "Do eixo até a garra")
    f("ss_arm_w", "Largura do braço", 0.016)
    f("ss_arm_t", "Espessura do braço", 0.003)
    A["ss_arm_angle"] = FloatProperty(name="Direção do braço", default=0.0, subtype='ANGLE', update=u)
    A["ss_arm_custom"] = PointerProperty(name="Malha própria do braço", type=bpy.types.Object, update=u,
                                         poll=lambda self, o: o.type == 'MESH' and o.mech.gen_kind != 'SHIFT_SHAFT',
                                         description="Usa a malha deste objeto no lugar do braço do addon. Origem do "
                                                     "objeto = centro do eixo; +X = direção do braço; o plano XY fica "
                                                     "na posição do braço")
    A["ss_window"] = BoolProperty(name="Janela do batente", default=True, update=u,
                                  description="Rasgo no braço por onde passa o pino batente (limita o curso)")
    A["ss_claw"] = BoolProperty(name="Garra", default=True, update=u,
                                description="Dois dedos que puxam os pinos da ponta do trambulador")
    f("ss_claw_gap", "Abertura da garra", 0.008)
    f("ss_claw_w", "Largura do dedo", 0.004)
    f("ss_claw_len", "Comprimento do dedo", 0.008)
    A["ss_spring"] = BoolProperty(name="Mola de retorno", default=True, update=u)
    f("ss_spring_pos", "Posição da mola", 0.020, min=-10.0)
    f("ss_spring_r", "Raio da mola", 0.011)
    f("ss_spring_wire", "Diâmetro do arame", 0.0018)
    A["ss_spring_turns"] = FloatProperty(name="Voltas", default=2.5, min=0.5, max=20.0, update=u)
    A["ss_stroke"] = FloatProperty(name="Curso do pedal", default=math.radians(28.0), min=0.0, max=math.pi,
                                   subtype='ANGLE', update=_generic_update,
                                   description="Quanto o eixo gira em cada troca (ida e volta)")
    A["ss_invert"] = BoolProperty(name="Inverter sentido", default=False, update=_generic_update)
    # eixo de comando
    f("cam_length", "Comprimento", 0.12)
    f("cam_r", "Raio do eixo", 0.008)
    A["cam_journals"] = IntProperty(name="Mancais", default=2, min=0, max=12, update=u)
    f("cam_journal_r", "Raio dos mancais", 0.011)
    f("cam_journal_w", "Largura dos mancais", 0.010)
    A["cam_lobes"] = CollectionProperty(type=MECH_CamLobe)
    A["cam_lobe_active"] = IntProperty(default=0)
    # válvula
    f("vl_head_r", "Raio da cabeça", 0.012)
    f("vl_head_t", "Espessura da cabeça", 0.002)
    f("vl_stem_r", "Raio da haste", 0.0028)
    f("vl_stem_len", "Comprimento da haste", 0.085)
    A["vl_retainer"] = BoolProperty(name="Prato da mola", default=True, update=u)
    A["vl_spring"] = BoolProperty(name="Mola", default=True, update=u)
    A["vl_spring_turns"] = FloatProperty(name="Voltas da mola", default=6.0, min=1.0, max=30.0, update=u)
    # ---- pneu
    A["ty_preset"] = EnumProperty(name="Medida", items=_tire_preset_items(), default='CUSTOM',
                                  update=_tire_preset_update,
                                  description="Preenche largura, perfil e aro com uma medida comercial")
    A["ty_kind"] = EnumProperty(name="Veículo", items=[('CAR', "Carro", "Ombro quadrado, banda mais plana"),
                                                       ('MOTO', "Moto", "Banda redonda (inclina na curva)")],
                                default='CAR', update=u)
    f("ty_width", "Largura", 0.205, "Largura da seção (ex.: 205 mm em 205/55 R16)")
    A["ty_aspect"] = FloatProperty(name="Perfil (%)", default=55.0, min=10.0, max=120.0, update=u,
                                   description="Altura do flanco em % da largura (ex.: 55 em 205/55 R16)")
    f("ty_rim_d", "Diâmetro do aro", 16 * 0.0254, "Diâmetro de assento do talão (ex.: 16\" = 0,4064 m)")
    f("ty_bead_w", "Largura no talão", 0.0, "0 = automático (pela largura)")
    f("ty_tread_w", "Largura da banda", 0.0, "0 = automático")
    A["ty_crown"] = FloatProperty(name="Arredondamento da banda", default=0.15, min=0.0, max=1.0, update=u,
                                  description="0 = quadrado (carro), 1 = bem redondo (moto)")
    f("ty_wall", "Espessura da borracha", 0.012)
    A["ty_pattern"] = EnumProperty(name="Desenho", items=_tread_items(), default='BLOCK', update=u)
    f("ty_depth", "Profundidade do sulco", 0.007)
    A["ty_grooves"] = IntProperty(name="Canais em volta", default=3, min=0, max=8, update=u)
    f("ty_groove_w", "Largura dos canais", 0.009)
    A["ty_pitches"] = IntProperty(name="Repetições em volta", default=64, min=4, max=240, update=u,
                                  description="Quantos blocos/sulcos ao longo da volta")
    A["ty_lat_w"] = FloatProperty(name="Largura dos sulcos laterais", default=0.22, min=0.02, max=0.9, update=u,
                                  description="Fração de cada repetição que é sulco")
    A["ty_sweep"] = FloatProperty(name="Inclinação dos sulcos", default=0.6, min=-4.0, max=4.0, update=u,
                                  description="Quanto o sulco anda em volta do pneu do centro até a borda")
    A["ty_quality"] = IntProperty(name="Divisões em volta", default=480, min=48, max=2000, update=u,
                                  description="Mais divisões = sulcos mais nítidos (malha mais pesada)")
    A["ty_quality_x"] = IntProperty(name="Divisões na banda", default=64, min=16, max=300, update=u)
    # ---- aro / roda
    A["rm_kind"] = EnumProperty(name="Veículo", items=[('CAR', "Carro", ""), ('MOTO', "Moto", "")], default='CAR',
                                update=u)
    f("rm_d", "Diâmetro do aro", 16 * 0.0254, "Diâmetro de assento do talão (igual ao do pneu)")
    f("rm_w", "Tala (largura)", 6.5 * 0.0254, "Largura entre as flanges (ex.: 6,5\")")
    f("rm_flange_h", "Altura da flange", 0.0175)
    f("rm_thick", "Espessura da chapa", 0.004)
    f("rm_well", "Profundidade do canal", 0.018, "Canal central (para montar o pneu)")
    A["rm_style"] = EnumProperty(name="Estilo", items=[
        ('CAST', "Liga (raios)", "Roda de liga com raios"), ('WIRE', "Raiada (arame)", "Raios de arame cruzados"),
        ('DISC', "Disco (chapa)", "Disco com furos, roda de aço")], default='CAST', update=u)
    A["rm_spokes"] = IntProperty(name="Raios", default=5, min=1, max=72, update=u)
    f("rm_spoke_w", "Largura do raio", 0.04)
    f("rm_spoke_t", "Espessura do raio", 0.02)
    A["rm_spoke_curve"] = FloatProperty(name="Curvatura dos raios", default=0.0, subtype='ANGLE', update=u)
    A["rm_split"] = BoolProperty(name="Raios em Y (duplos)", default=False, update=u)
    A["rm_cross"] = IntProperty(name="Cruzamento (raiada)", default=3, min=0, max=4, update=u,
                                description="Quantos raios cada raio cruza (0 = radial)")
    f("rm_offset", "Offset (ET)", 0.035, "Posição da face do cubo / dos raios ao longo do eixo", min=-1.0)
    f("rm_hub_r", "Raio do cubo", 0.065)
    f("rm_hub_w", "Largura do cubo", 0.02)
    f("rm_bore", "Furo central (raio)", 0.0285)
    A["rm_lugs"] = IntProperty(name="Parafusos", default=4, min=0, max=10, update=u)
    f("rm_pcd", "Diâmetro da furação (PCD)", 0.100)
    f("rm_lug_r", "Raio do furo do parafuso", 0.007)
    A["rm_drum"] = BoolProperty(name="Freio a tambor", default=False, update=u,
                                description="Tambor de freio no cubo (motos)")
    A["rm_drum_side"] = EnumProperty(name="Lado do tambor", items=[('POS', "Lado +", ""), ('NEG', "Lado −", "")],
                                     default='NEG', update=u)
    f("rm_drum_r", "Raio do tambor", 0.065)
    f("rm_drum_w", "Largura do tambor", 0.035)
    A["rm_drum_fins"] = IntProperty(name="Aletas", default=4, min=0, max=20, update=u)
    A["rm_disc"] = BoolProperty(name="Disco de freio", default=False, update=u)
    A["rm_disc_side"] = EnumProperty(name="Lado do disco", items=[('POS', "Lado +", ""), ('NEG', "Lado −", "")],
                                     default='POS', update=u)
    f("rm_disc_r", "Raio do disco", 0.120)
    f("rm_disc_t", "Espessura do disco", 0.004)
    A["rm_disc_holes"] = IntProperty(name="Furos do disco", default=18, min=0, max=80, update=u)
    A["rm_quality"] = IntProperty(name="Divisões em volta", default=96, min=24, max=512, update=u)
    # pontas do eixo de comando
    A["cam_style"] = EnumProperty(name="Tipo", items=[
        ('CUSTOM', "Personalizado", "Pontas escolhidas abaixo"),
        ('MOTO', "Moto (rolamentos + flange da roda)", "Rolamento nas duas pontas, flange com pinos e furos "
                                                         "para a roda de corrente"),
        ('CAR', "Carro (mancais + chaveta)", "Mancais lisos entre os ressaltos e ponta com chaveta/furo "
                                              "para a engrenagem ou polia")], default='CUSTOM', update=_cam_style_update)
    _end_items = [('PLAIN', "Lisa", "Só o eixo"), ('BEARING', "Rolamento", "Rolamento de esferas"),
                  ('JOURNAL', "Mancal liso", "Munhão maior"), ('FLANGE', "Flange da roda", "Disco com pinos-guia "
                                                                                          "e furos de parafuso"),
                  ('KEYWAY', "Ponta com chaveta", "Ponta fina com rasgo de chaveta e furo do parafuso"),
                  ('FLANGE_BEARING', "Flange + rolamento", "Flange da roda e, logo atrás, o rolamento (moto)")]
    A["cam_end_front"] = EnumProperty(name="Ponta da frente (−Z)", items=_end_items, default='PLAIN', update=u)
    A["cam_end_back"] = EnumProperty(name="Ponta de trás (+Z)", items=_end_items, default='PLAIN', update=u)
    f("cam_front_ext", "Prolongamento da frente", 0.0, "Eixo a mais na frente (até a roda do comando)")
    f("cam_back_ext", "Prolongamento de trás", 0.0, "Eixo a mais atrás (até a roda do comando)")
    f("cam_brg_r", "Raio externo do rolamento", 0.0, "0 = automático")
    f("cam_brg_w", "Largura do rolamento", 0.0, "0 = automático")
    f("cam_fl_r", "Raio da flange", 0.0, "0 = automático")
    f("cam_fl_t", "Espessura da flange", 0.0, "0 = automático")
    A["cam_fl_pins"] = IntProperty(name="Pinos-guia", default=2, min=0, max=8, update=u)
    A["cam_fl_holes"] = IntProperty(name="Furos de parafuso", default=2, min=0, max=8, update=u)
    f("cam_nose_r", "Raio da ponta", 0.0, "0 = automático")
    f("cam_nose_len", "Comprimento da ponta", 0.0, "0 = automático")
    f("cam_bore", "Furo central", 0.0, "Furo no centro da ponta (parafuso da roda/engrenagem)")
    A["vl_bucket"] = BoolProperty(name="Tucho (copo)", default=False, update=u,
                                  description="Tucho em cima da haste (comando direto, DOHC)")
    f("vl_bucket_r", "Raio do tucho", 0.0, "0 = automático")
    # mola que comprime
    f("sp_r", "Raio da mola", 0.008)
    f("sp_wire", "Diâmetro do arame", 0.0022)
    A["sp_turns"] = FloatProperty(name="Voltas", default=6.0, min=1.0, max=60.0, update=u)
    A["sp_dead"] = FloatProperty(name="Espiras fechadas nas pontas", default=0.75, min=0.0, max=5.0, update=u)
    f("sp_free", "Comprimento solto", 0.04, "Usado quando não tem peça presa na ponta")
    A["sp_target"] = PointerProperty(name="Ponta presa em", type=bpy.types.Object, update=u,
                                     description="A ponta de cima da mola segue este objeto")
    f("sp_target_z", "Ponto na peça (Z local)", 0.0, "Onde a ponta encosta, ao longo do Z local da peça", min=-10.0)
    # balancim e vareta
    f("rk_arm_a", "Braço do lado do comando", 0.02)
    f("rk_arm_b", "Braço do lado da válvula", 0.02)
    A["rk_angle_a"] = FloatProperty(name="Direção do braço (comando)", default=math.pi, subtype='ANGLE', update=u)
    A["rk_angle_b"] = FloatProperty(name="Direção do braço (válvula)", default=0.0, subtype='ANGLE', update=u)
    f("rk_w", "Largura", 0.008)
    f("rk_t", "Altura do braço", 0.006)
    f("rk_shaft_r", "Raio do eixo do balancim", 0.005)
    f("pr_len", "Comprimento da vareta", 0.15)
    f("pr_r", "Raio da vareta", 0.003)
    # eixo de câmbio: mais personalização
    A["ss_pedal"] = FloatProperty(name="Pedal", default=0.0, min=-1.0, max=1.0, update=_generic_update,
                                  description="Curso do pedal: +1 = pisou para subir marcha, −1 = para descer, "
                                              "0 = solto. Anime para trocar as marchas pelo pedal")
    f("ss_win_len", "Comprimento da janela", 0.0, "0 = automático")
    f("ss_win_w", "Largura da janela", 0.0, "0 = automático")
    A["ss_win_pos"] = FloatProperty(name="Posição da janela", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                    update=u, description="Centro das janelas ao longo do braço (0 = no eixo, 1 = na "
                                                          "ponta)")
    A["ss_windows"] = IntProperty(name="Quantidade de janelas", default=1, min=1, max=4, update=u)
    A["ss_win_shape"] = EnumProperty(name="Formato da janela", items=[
        ('STADIUM', "Oblonga", "Pontas redondas"), ('RECT', "Retangular", ""),
        ('ROUNDRECT', "Retangular com cantos redondos", ""), ('ROUND', "Redonda", "")],
        default='STADIUM', update=u)
    f("ss_win_gap", "Espaço entre janelas", 0.0, "0 = automático")
    f("ss_win_corner", "Raio dos cantos", 0.0, "Retangular com cantos redondos (0 = automático)")
    A["ss_stab"] = BoolProperty(name="Orelha da mola de retorno", default=False, update=u,
                                description="Garra/orelha no braço onde a perna da mola de retorno do eixo prende")
    A["ss_stab_style"] = EnumProperty(name="Tipo", items=[
        ('BENT', "Dobrada", "Lingueta dobrada (sai da borda e vira para o lado da mola)"),
        ('EAR', "Orelha com furo", "Orelha plana com furo, no plano do braço")], default='BENT', update=u)
    f("ss_stab_pos", "Posição da orelha", 0.0, "Distância do eixo até a orelha (0 = automático)")
    A["ss_stab_side"] = EnumProperty(name="Lado", items=[('POS', "Lado +", ""), ('NEG', "Lado −", "")],
                                     default='POS', update=u)
    f("ss_stab_size", "Tamanho da orelha", 0.0, "0 = automático")
    A["ss_ctab"] = BoolProperty(name="Orelha da mola da garra", default=False, update=u,
                                description="Garra/lingueta no braço onde prende a perna da mola da garra de seleção")
    f("ss_ctab_pos", "Posição", 0.0, "Distância do eixo até a orelha (0 = automático)")
    A["ss_ctab_side"] = EnumProperty(name="Lado", items=[('POS', "Lado +", ""), ('NEG', "Lado −", "")],
                                     default='NEG', update=u)
    A["ss_spring_leg"] = FloatProperty(name="Comprimento das pernas", default=2.0, min=1.0, max=6.0, update=u,
                                       description="Pernas da mola em relação ao raio dela")
    A["ss_spring_gap"] = FloatProperty(name="Espaço entre voltas (× arame)", default=1.3, min=0.0, max=10.0,
                                       update=u, description="Folga entre uma volta e outra, em diâmetros do arame "
                                                             "(0 = voltas encostadas)")
    _where = [('WINDOW', "Na janela", "Lingueta dobrada na ponta de uma janela do braço"),
              ('EDGE', "Na borda", "Na borda de fora do braço")]
    _end = [('INNER', "Ponta perto do eixo", ""), ('OUTER', "Ponta longe do eixo", "")]
    A["ss_stab_where"] = EnumProperty(name="Onde", items=_where, default='WINDOW', update=u)
    A["ss_stab_win"] = IntProperty(name="Janela nº", default=1, min=0, max=8, update=u,
                                   description="Em qual janela (1 = a mais perto do eixo; 0 = a última)")
    A["ss_stab_end"] = EnumProperty(name="Ponta da janela", items=_end, default='INNER', update=u)
    f("ss_stab_h", "Altura da orelha", 0.0, "0 = automático (até a perna da mola)")
    A["ss_ctab_where"] = EnumProperty(name="Onde", items=_where, default='WINDOW', update=u)
    A["ss_ctab_win"] = IntProperty(name="Janela nº", default=0, min=0, max=8, update=u,
                                   description="Em qual janela (1 = a mais perto do eixo; 0 = a última)")
    A["ss_ctab_end"] = EnumProperty(name="Ponta da janela", items=_end, default='OUTER', update=u)
    f("ss_ctab_h", "Altura da orelha", 0.0, "0 = automático")
    A["ss_ctab_dir"] = EnumProperty(name="Dobra para", items=[('UP', "Cima (+Z)", "Lado da chapa de cima da garra"),
                                                             ('DOWN', "Baixo (−Z)", "Lado do trambulador")],
                                    default='UP', update=u)
    A["ss_spring_open"] = FloatProperty(name="Abertura das pernas", default=0.0, subtype='ANGLE', update=u,
                                        description="Ângulo entre as duas pernas da mola de retorno")
    A["ss_lever"] = BoolProperty(name="Alavanca do pedal", default=False, update=u,
                                 description="Alavanca encaixada na ponta estriada, com a borracha do pé")
    f("ss_lever_len", "Comprimento da alavanca", 0.12)
    A["ss_lever_angle"] = FloatProperty(name="Direção da alavanca", default=0.0, subtype='ANGLE', update=u)
    f("ss_lever_w", "Largura da alavanca", 0.014)
    f("ss_peg_len", "Comprimento da pedaleira", 0.045)
    A["ss_lever_tilt"] = FloatProperty(name="Inclinação da alavanca", default=0.0, min=-math.radians(80),
                                       max=math.radians(80), subtype='ANGLE', update=u,
                                       description="Vira a alavanca para fora (+) ou para dentro (−) do plano reto")
    A["ss_peg_side"] = EnumProperty(name="Lado da pedaleira", items=[
        ('OUT', "Para fora", "A borracha do pé sai para o lado de fora (ponta do eixo)"),
        ('IN', "Para dentro", "A borracha do pé sai para o lado do motor")], default='OUT', update=u)
    # garra de seleção (peça): placa em forma de garra (gancho) no plano do braço, por cima da ponta do braço,
    # girando num pino; a boca da garra abraça um pino do trambulador
    f("sc_t", "Espessura", 0.0025)
    f("sc_pivot_r", "Raio do pino da garra", 0.0025)
    A["sc_key"] = BoolProperty(name="Furo com chaveta", default=False, update=u)
    f("sc_body_r", "Raio do corpo (no pino)", 0.0, "0 = automático")
    f("sc_reach", "Pino até o centro da boca", 0.0, "0 = automático")
    f("sc_jaw_r", "Raio da boca", 0.0, "Raio de dentro da boca (pino do trambulador + folga). 0 = automático")
    f("sc_jaw_band", "Espessura em volta da boca", 0.0, "0 = automático")
    A["sc_jaw_dir"] = EnumProperty(name="Mandíbula comprida", items=[('NEG', "Lado −Y", ""), ('POS', "Lado +Y", "")],
                                   default='NEG', update=u, description="De que lado fica a mandíbula comprida (com a "
                                                                        "ponta virada)")
    f("sc_upper_len", "Mandíbula curta", 0.0, "Quanto a mandíbula curta passa do centro da boca. 0 = automático")
    f("sc_lower_len", "Mandíbula comprida", 0.0, "Quanto a mandíbula comprida passa do centro da boca. 0 = automático")
    f("sc_tip_h", "Altura da ponta virada", 0.0, "Quanto a ponta da mandíbula comprida sobe. 0 = automático")
    A["sc_custom"] = PointerProperty(name="Malha própria", type=bpy.types.Object, update=u,
                                     poll=lambda self, o: o.type == 'MESH' and o.mech.gen_kind != 'SHIFT_CLAW',
                                     description="Usa a malha deste objeto no lugar da garra do addon. Origem do "
                                                 "objeto = pino da garra; +X = para a boca (pino do trambulador)")
    f("sc_lift", "Altura acima do braço", 0.0, "Espaço entre o braço e a garra (onde fica a mola). 0 = automático")
    A["sc_springs"] = BoolProperty(name="Mola de retorno da garra", default=True, update=u,
                                   description="Mola enrolada no pino, entre o braço e a garra: uma perna na orelha "
                                               "do braço e a outra na garra")
    f("sc_spring_r", "Raio da mola", 0.0, "0 = automático")
    f("sc_spring_wire", "Diâmetro do arame", 0.0, "0 = automático")
    A["sc_spring_turns"] = FloatProperty(name="Voltas", default=2.5, min=0.5, max=10.0, update=u)
    A["sc_spring_gap"] = FloatProperty(name="Espaço entre voltas (× arame)", default=0.15, min=0.0, max=5.0,
                                       update=u, description="0 = voltas encostadas")
    f("sc_spring_leg", "Perna 1 (até o braço)", 0.0, "0 = automático")
    f("sc_spring_leg2", "Perna 2 (até a garra)", 0.0, "0 = automático")
    A["sc_spring_ang"] = FloatProperty(name="Direção da perna 1", default=math.pi, subtype='ANGLE', update=u,
                                       description="Para onde a perna 1 aponta (180° = para trás, na direção do eixo)")
    A["sc_spring_open"] = FloatProperty(name="Abertura das pernas", default=math.radians(90.0), min=math.radians(-300),
                                        max=math.radians(300), subtype='ANGLE', update=u,
                                        description="Ângulo entre as duas pernas")
    # alavanca limitadora (deslizador da estrela)
    f("st_len", "Comprimento (pivô até o rolete)", 0.028)
    f("st_w", "Largura", 0.012)
    f("st_t", "Espessura", 0.003)
    f("st_boss_r", "Raio do cubo do pivô", 0.008)
    f("st_hole_r", "Raio do furo do pivô", 0.004)
    f("st_roll_r", "Raio do rolete", 0.0045)
    f("st_roll_w", "Largura do rolete", 0.006)
    A["st_tab"] = BoolProperty(name="Orelha da mola", default=True, update=u)
    f("st_tab_len", "Comprimento da orelha", 0.012)
    A["st_tab_pos"] = FloatProperty(name="Posição da orelha", default=0.45, min=0.0, max=1.2, subtype='FACTOR',
                                    update=u, description="Ao longo do braço (0 = no pivô, 1 = no rolete)")
    A["st_tab_side"] = EnumProperty(name="Lado da orelha", items=[('NEG', "Lado −Y", ""), ('POS', "Lado +Y", "")],
                                    default='NEG', update=u)
    f("st_tab_hole_r", "Furo da orelha", 0.0, "0 = automático")
    A["st_mid_boss"] = BoolProperty(name="Bucha no meio", default=False, update=u,
                                    description="Rebite/bucha no meio do braço (como em muitas motos)")
    f("st_mid_boss_r", "Raio da bucha", 0.0, "0 = automático")
    A["st_mid_pos"] = FloatProperty(name="Posição da bucha", default=0.5, min=0.1, max=0.9, subtype='FACTOR', update=u)
    A["st_taper"] = FloatProperty(name="Afinar até o rolete", default=0.0, min=0.0, max=0.9, subtype='FACTOR',
                                  update=u, description="Braço mais fino na ponta do rolete")
    # mola: ganchos e ponto preso fora do eixo
    A["sp_hooks"] = BoolProperty(name="Ganchos nas pontas", default=False, update=u,
                                 description="Mola de tração com gancho em cada ponta")
    f("sp_target_x", "Ponto na peça (X local)", 0.0, min=-10.0)
    f("sp_target_y", "Ponto na peça (Y local)", 0.0, min=-10.0)
    # ponta fixa da mola (onde a outra ponta fica presa)
    A["sp_anchor_on"] = BoolProperty(name="Posicionar a ponta fixa", default=False, update=_sp_anchor_toggle,
                                     description="Escolher onde a ponta de baixo da mola fica presa; a mola "
                                                 "se vira sozinha para apontar para a ponta que se move")
    A["sp_anchor"] = PointerProperty(name="Ponta fixa presa em", type=bpy.types.Object, update=_sp_anchor_obj,
                                     description="Peça parada onde a mola prende (ex.: carcaça). Vazio = "
                                                 "coordenadas do mundo")
    for _ax in "xyz":
        A["sp_anchor_" + _ax] = FloatProperty(name="Ponta fixa " + _ax.upper(), default=0.0, subtype='DISTANCE',
                                              unit='LENGTH', precision=4, step=0.01, update=_sp_anchor_upd,
                                              description="Posição da ponta fixa (no espaço da peça escolhida, "
                                                          "ou do mundo)")
    A["bal_hide_shaft"] = BoolProperty(name="Sem eixo próprio", default=False, update=u,
                                       description="O eixo é outra peça (escolhida no painel do motor)")
    A["bal_weights"] = IntProperty(name="Contrapesos", default=1, min=1, max=4, update=u)
    f("bal_w_r", "Raio do contrapeso", 0.035)
    A["bal_w_span"] = FloatProperty(name="Abertura", default=160.0, min=20.0, max=330.0, update=u,
                                    description="Ângulo (graus) que cada contrapeso cobre")
    f("bal_w_t", "Espessura do contrapeso", 0.020)
    f("bal_w_gap", "Distância entre contrapesos", 0.060)
    f("bal_w_off", "Posição do contrapeso", 0.0, "Deslocamento ao longo do eixo (0 = centro)", min=-10.0)
    A["bal_phase"] = FloatProperty(name="Ângulo do contrapeso", default=0.0, subtype='ANGLE', update=u)
    A["bal_teeth"] = IntProperty(name="Dentes da engrenagem", default=0, min=0, max=300, update=u,
                                 description="0 = sem engrenagem")
    f("bal_module", "Módulo", 0.002, precision=4)
    f("bal_gear_w", "Largura da engrenagem", 0.012)
    f("bal_gear_pos", "Posição da engrenagem", -0.06, "Ao longo do eixo (0 = centro)", min=-10.0)
    A["bal_gear_rot"] = FloatProperty(name="Giro dos dentes", default=0.0, subtype='ANGLE', update=u,
                                      description="Gira só a engrenagem (para alinhar os dentes com a outra)")
    # trambulador (eixo de giro = Z local)
    f("dr_radius", "Raio do tambor", 0.022)
    f("dr_length", "Comprimento do tambor", 0.080)
    A["dr_positions"] = IntProperty(name="Posições", default=6, min=2, max=8, update=u,
                                    description="Número de posições (marchas + neutro)")
    A["dr_labels"] = StringProperty(name="Nomes das posições", default="1,N,2,3,4,5", update=u,
                                    description="Separados por vírgula, na ordem do giro do tambor")
    A["dr_neutral"] = IntProperty(name="Posição de repouso", default=1, min=0, max=7, update=u,
                                  description="Posição em que as peças foram montadas (normalmente o neutro)")
    A["dr_step"] = FloatProperty(name="Giro por posição", default=math.radians(60.0), min=math.radians(5.0),
                                 max=math.radians(180.0), subtype='ANGLE', update=u)
    A["dr_dwell"] = FloatProperty(name="Trecho reto", default=0.35, min=0.0, max=0.9, update=u,
                                  description="Parte de cada passo em que a canaleta fica reta (garfo parado)")
    f("dr_groove_w", "Largura da canaleta", 0.006)
    f("dr_groove_d", "Profundidade da canaleta", 0.003)
    f("dr_shaft_r", "Raio das pontas", 0.008)
    f("dr_shaft_len", "Comprimento das pontas", 0.015)
    A["dr_pins"] = BoolProperty(name="Pinos de seleção", default=True, update=u,
                                description="Pinos na ponta do tambor (onde a catraca do pedal empurra)")
    f("dr_pin_r", "Raio dos pinos", 0.0025)
    f("dr_pin_len", "Comprimento dos pinos", 0.006)
    f("dr_pin_circle", "Raio do círculo dos pinos", 0.014)
    A["dr_command"] = BoolProperty(name="Comandar pela posição", default=True, update=_generic_update,
                                   description="O giro do tambor vem do valor 'Posição' (que pode ser animado)")
    A["dr_pos"] = FloatProperty(name="Posição", default=1.0, min=0.0, max=7.0, update=_generic_update,
                                description="Posição do trambulador (0 = primeira da lista). Valores entre "
                                            "posições giram o tambor no meio da troca. Anime com a tecla I")
    A["dr_drive"] = EnumProperty(name="Quem comanda", items=[
        ('POS', "Posição (animada)", "Anime 'Posição'; o pedal acompanha"),
        ('PEDAL', "Pedal (eixo de câmbio)", "Anime o pedal do eixo de câmbio: cada pisada passa ou volta uma "
                                            "marcha (catraca), como na moto")], default='POS', update=_generic_update)
    A["dr_pedal"] = PointerProperty(name="Eixo de câmbio", type=bpy.types.Object, update=_generic_update,
                                    poll=lambda self, o: o.mech.gen_kind == 'SHIFT_SHAFT')
    # estrela do seletor e rolamentos
    A["dr_star"] = BoolProperty(name="Estrela do seletor", default=False, update=u,
                                description="Estrela na ponta com um vale por posição (onde o rolete da alavanca "
                                            "limitadora assenta) e pinos para a garra")
    A["dr_star_side"] = EnumProperty(name="Ponta", items=[('POS', "Ponta +Z", ""), ('NEG', "Ponta −Z", "")],
                                     default='POS', update=u)
    f("dr_star_r", "Raio da estrela", 0.0, "0 = automático")
    f("dr_star_t", "Espessura da estrela", 0.0, "0 = automático")
    f("dr_star_depth", "Profundidade dos vales", 0.0, "0 = automático")
    f("dr_star_gap", "Afastamento da ponta", 0.002, "Distância entre o tambor e a estrela", min=0.0)
    A["dr_star_pins"] = BoolProperty(name="Pinos na estrela", default=True, update=u)
    f("dr_star_pin_circ", "Raio do círculo dos pinos", 0.0, "0 = automático")
    A["dr_star_shape"] = EnumProperty(name="Formato", items=[
        ('POINTED', "Pontas (estrela)", "Pontas agudas entre os vales, como a estrela da moto"),
        ('ROUND', "Topo redondo", "Topo cilíndrico com um entalhe por posição")], default='POINTED', update=u)
    A["dr_star_vw"] = FloatProperty(name="Largura dos vales", default=0.5, min=0.1, max=1.0, subtype='FACTOR', update=u,
                                    description="Largura de cada vale em relação ao passo entre posições")
    A["dr_star_tip"] = FloatProperty(name="Ponta (agudeza)", default=1.7, min=1.0, max=4.0, update=u,
                                     description="Formato estrela: 1 = flancos retos, maior = vales mais redondos e "
                                                 "pontas mais finas")
    A["dr_star_n_depth"] = FloatProperty(name="Profundidade do vale do neutro", default=1.0, min=0.0, max=2.0,
                                         subtype='FACTOR', update=u,
                                         description="Vale do neutro em relação aos outros (menor = neutro mais "
                                                     "raso, mais fácil de passar)")
    A["dr_star_n_width"] = FloatProperty(name="Largura do vale do neutro", default=1.0, min=0.2, max=2.0,
                                         subtype='FACTOR', update=u)
    A["dr_star_holes"] = IntProperty(name="Furos", default=0, min=0, max=12, update=u)
    f("dr_star_hole_r", "Raio dos furos", 0.0, "0 = automático")
    f("dr_star_hole_circ", "Raio do círculo dos furos", 0.0, "0 = automático")
    f("dr_star_bore", "Furo central (parafuso)", 0.0)
    A["dr_star_dowels"] = IntProperty(name="Pinos-guia", default=0, min=0, max=6, update=u,
                                      description="Pininhos que travam a estrela no tambor")
    A["dr_stop_dir"] = FloatProperty(name="Direção do limitador", default=math.radians(90.0), subtype='ANGLE',
                                     update=u, description="De que lado (em volta do tambor) fica o rolete da "
                                                           "alavanca limitadora")
    A["dr_bearing"] = EnumProperty(name="Rolamentos", items=[
        ('NONE', "Sem", ""), ('NEG', "Ponta −Z", ""), ('POS', "Ponta +Z", ""), ('BOTH', "As duas", "")],
        default='NONE', update=u)
    f("dr_brg_r", "Raio externo do rolamento", 0.0, "0 = automático")
    f("dr_brg_w", "Largura do rolamento", 0.0, "0 = automático")
    f("dr_brg_off", "Posição do rolamento", 0.0, "Distância da face do tambor até o centro do rolamento "
                                                  "(0 = automático, na ponta do eixo)", min=-1.0)
    A["drum_tracks"] = CollectionProperty(type=MECH_DrumTrack)
    A["drum_active"] = IntProperty(default=0)
    # canal do garfo (na engrenagem deslizante)
    A["fg_on"] = BoolProperty(name="Canal do garfo", default=False, update=u,
                              description="Sulco em volta da engrenagem onde a garra do garfo seletor encaixa")
    A["fg_mode"] = EnumProperty(name="Onde", items=[
        ('TEETH', "No meio dos dentes", "O sulco corta os dentes (engrenagem deslizante com garras dos dois lados)"),
        ('COLLAR', "Num colar lateral", "Um colar sai de uma face da engrenagem com o sulco nele"),
    ], default='TEETH', update=u)
    f("fg_w", "Largura do canal", 0.005)
    f("fg_r", "Raio do fundo do canal", 0.0, "0 = automático (um pouco abaixo da base dos dentes ou do colar)")
    f("fg_pos", "Posição", 0.0, "Deslocamento do canal ao longo do eixo (0 = meio dos dentes / do colar)",
      min=-10.0)
    A["fg_side"] = EnumProperty(name="Lado do colar", items=[('FRONT', "Frente (+Z)", ""), ('BACK', "Trás (−Z)", "")],
                                default='FRONT', update=u)
    f("fg_collar_r", "Raio do colar", 0.0, "0 = automático")
    f("fg_collar_len", "Comprimento do colar", 0.010)
    # garfo seletor (desliza ao longo do Z local = eixo da haste)
    A["fk_origin"] = EnumProperty(name="Origem do garfo", items=[
        ('ROD', "No eixo da haste", "Origem no centro do cubo (garfos antigos)"),
        ('CLAW', "No centro da garra", "Origem no centro da garra: coloque o garfo no centro da engrenagem, "
                                       "na altura do canal"),
    ], default='ROD', update=_fork_origin_update,
        description="Onde fica a origem do objeto. Trocar mantém o garfo no mesmo lugar")
    f("fk_rod_r", "Raio da haste (furo)", 0.006)
    f("fk_hub_r", "Raio do cubo", 0.010)
    f("fk_hub_len", "Comprimento do cubo", 0.024)
    f("fk_dist", "Distância até a engrenagem", 0.045, "Do eixo da haste ao eixo da engrenagem")
    f("fk_r_in", "Raio interno da garra", 0.022)
    f("fk_r_out", "Raio externo da garra", 0.029)
    f("fk_t", "Espessura da garra", 0.005, "Na direção da haste (encaixa no canal da engrenagem)")
    A["fk_open"] = FloatProperty(name="Abertura", default=math.radians(150.0), min=0.0, max=math.radians(300.0),
                                 subtype='ANGLE', update=u, description="Ângulo da abertura do garfo")
    f("fk_arm_w", "Largura do braço", 0.010)
    f("fk_arm_wb", "Largura na base (cubo)", 0.0, "Largura do braço onde sai do cubo. 0 = usa a largura do braço")
    f("fk_arm_wt", "Largura na garra", 0.0, "Largura do braço onde encontra a garra. 0 = 1,3 × a largura do braço")
    f("fk_arm_t", "Espessura do braço", 0.006)
    f("fk_z", "Deslocamento da garra", 0.0, "Garra fora do centro do cubo, ao longo da haste", min=-10.0)
    A["fk_open_dir"] = FloatProperty(name="Direção da abertura", default=0.0, subtype='ANGLE', update=u,
                                     description="Para onde a abertura da garra fica virada, em volta da "
                                                 "engrenagem (0 = para longe da haste). Vire para a engrenagem "
                                                 "que engrena com esta, para não bater nos dentes dela")
    A["fk_pads"] = BoolProperty(name="Sapatas nas pontas", default=True, update=u,
                                description="Ressalto nas pontas da garra (onde encosta na engrenagem)")
    f("fk_pin_r", "Raio do pino guia", 0.003)
    f("fk_pin_len", "Comprimento do pino guia", 0.012)
    A["fk_pin_angle"] = FloatProperty(name="Direção do pino guia", default=math.pi, subtype='ANGLE', update=u,
                                      description="Em volta da haste (0 = para o lado da engrenagem)")


_add_powertrain_props()

_add_body_side("bf", "da frente")
_add_body_side("bk", "de trás")

_classes = (MECH_ShaftSection, MECH_LoopWheel, MECH_SectionSpec, MECH_CamLobe, MECH_DrumTrack, MECH_ObjectProps, MECH_Link, MECH_SceneProps, MECH_EngineProps)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Object.mech = PointerProperty(type=MECH_ObjectProps)
    bpy.types.Object.mech_engine = PointerProperty(type=MECH_EngineProps)
    bpy.types.Scene.mech = PointerProperty(type=MECH_SceneProps)


def unregister():
    del bpy.types.Scene.mech
    del bpy.types.Object.mech_engine
    del bpy.types.Object.mech
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
