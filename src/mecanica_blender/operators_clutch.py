"""Embreagem multidisco completa (campana, cubo, discos de fricção, separadores e platô),
montada e ligada: discos de fricção presos na campana, separadores e platô presos no cubo,
e a conexão 'Embreagem acoplada' (campana → cubo) que pode ser ligada/desligada e animada."""
import bpy
from mathutils import Matrix

from . import generate, solver
from .operators import new_link
from .operators_engine import _PauseSim, _link_obj, _new_collection, _set_parent_keep, attach

CLUTCH_TAG = "mech_clutch_root"
CLUTCH_LINK = "mech_clutch_link"

NAMES = {'CLUTCH_HUB': "Cubo_embreagem", 'FRICTION': "Disco_friccao", 'SEPARATOR': "Disco_separador",
         'BASKET': "Campana", 'PRESSURE': "Plato"}


def make_part(context, kind, values, matrix=None, coll=None, name=None):
    """Cria uma peça de embreagem com as medidas dadas (chaves sem o 'cl_'; 'thickness' também)."""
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
        for k, v in values.items():
            setattr(m, k if k == "thickness" else "cl_" + k, v)
        m.role = 'ROTOR' if kind in {'CLUTCH_HUB', 'BASKET'} else 'NONE'
    finally:
        generate._busy.discard(obj.name)
    generate.regenerate(obj, force=True)
    if matrix is not None:
        obj.matrix_world = matrix
    return obj


def clutch_layout(R=0.06, discs=7, t_fric=0.003, t_sep=0.0016, gap=0.0002, tabs=8, splines=24):
    """Medidas de todas as peças a partir do raio interno da campana (proporções de uma
    embreagem de moto) e posições ao longo do eixo. Retorna dict por peça."""
    k = R / 0.06
    hub_tip = 0.0425 * k
    hub_h = 0.003 * k
    hub = dict(r_out=hub_tip, tab_count=splines, tab_w=0.42, tab_h=hub_h, wall=0.004 * k, base=0.004 * k,
               boss_r=0.017 * k, bore_r=0.010 * k, spl_count=18, spl_w=0.5, spl_h=0.0015 * k,
               post_count=4, post_pos=0.028 * k, post_r=0.0045 * k, post_hole=0.0025 * k)
    sep = dict(r_in=hub_tip - hub_h + 0.0004 * k, r_out=R - 0.0035 * k, spl_count=splines, spl_w=0.48,
               spl_h=hub_h + 0.0002 * k, thickness=t_sep)
    fr_r_in = hub_tip + 0.0015 * k
    fric = dict(r_in=fr_r_in, r_out=R - 0.0015 * k, tab_count=tabs, tab_w=0.10, tab_h=0.0035 * k,
                groove_count=16, groove_w=0.0018 * k, pad_in=fr_r_in + 0.0015 * k, pad_ratio=0.55,
                thickness=t_fric)
    hub_z = 0.001 * k
    z = hub_z + hub["base"] + 0.0005 * k
    pack = []
    for i in range(discs):
        pack.append(('FRICTION', z + t_fric / 2))
        z += t_fric + gap
        if i < discs - 1:
            pack.append(('SEPARATOR', z + t_sep / 2))
            z += t_sep + gap
    plate_z = z + gap
    t_plate = 0.006 * k
    plate = dict(r_in=hub["boss_r"] + 0.001 * k, r_out=R - 0.004 * k, thickness=t_plate, post_count=4,
                 post_pos=hub["post_pos"], post_r=hub["post_r"] * 1.15, post_h=0.008 * k)
    hub["depth"] = plate_z - hub_z
    hub["post_h"] = plate_z + t_plate + 0.003 * k - (hub_z + hub["base"])
    depth = plate_z + t_plate * 0.5
    # a campana é uma peça só, mas a parede com rasgos sai do fundo; a engrenagem fica afastada
    # atrás (presa por um cubo de ligação), com a placa rebitada por trás
    basket = dict(r_in=R, wall=0.004 * k, base=0.005 * k, depth=depth, bore_r=0.012 * k, tab_count=tabs,
                  tab_w=0.13, slot_d=depth - 0.003 * k, gear_on=True, gear_teeth=72, gear_module=0.002 * k,
                  gear_w=0.012 * k, gear_gap=0.003 * k, gear_hub=0.040 * k, gear_holes=6, gear_hole_r=0.006 * k,
                  gear_hole_pos=0.052 * k, dplate_on=True, dplate_r=0.046 * k, dplate_lobes=6,
                  dplate_t=0.002 * k, rivets=6, rivet_r=0.0025 * k, rivet_pos=0.037 * k,
                  sleeve_r=0.016 * k, sleeve_len=0.004 * k)
    return dict(hub=hub, hub_z=hub_z, sep=sep, fric=fric, pack=pack, plate=plate, plate_z=plate_z, basket=basket)


def basket_back_defaults(R=0.06):
    """Engrenagens, placa e bucha da campana no layout padrão (para pré-preencher o painel)."""
    b = clutch_layout(R)["basket"]
    return {k: v for k, v in b.items() if k.startswith(("gear", "dplate", "rivet", "sleeve"))}


def create_clutch(context, matrix=None, R=0.06, discs=7, t_fric=0.003, t_sep=0.0016, gap=0.0002, tabs=8,
                  splines=24, gear=None, motor=False, speed=30.0):
    """Monta a embreagem inteira em volta do eixo Z local de `matrix`. Retorna o Empty raiz."""
    scene = context.scene
    T = matrix if matrix is not None else Matrix.Translation(scene.cursor.location)
    lay = clutch_layout(R, discs, t_fric, t_sep, gap, tabs, splines)
    if gear:
        lay["basket"].update(gear)
    with _PauseSim(scene):
        coll = _new_collection(context, "Embreagem")
        root = _link_obj(coll, "Embreagem")
        root.empty_display_type = 'CIRCLE'
        root.empty_display_size = R * 1.3
        root.matrix_world = T
        root[CLUTCH_TAG] = True
        context.view_layer.update()
        basket = make_part(context, 'BASKET', lay["basket"], T, coll)
        hub = make_part(context, 'CLUTCH_HUB', lay["hub"], T @ Matrix.Translation((0, 0, lay["hub_z"])), coll)
        if motor:
            basket.mech.is_motor = True
            basket.mech.speed = speed
        made = [basket, hub]
        fr_n = sep_n = 0
        for kind, z in lay["pack"]:
            if kind == 'FRICTION':
                fr_n += 1
                o = make_part(context, kind, lay["fric"], T @ Matrix.Translation((0, 0, z)), coll,
                              "Disco_friccao_%d" % fr_n)
            else:
                sep_n += 1
                o = make_part(context, kind, lay["sep"], T @ Matrix.Translation((0, 0, z)), coll,
                              "Disco_separador_%d" % sep_n)
            made.append(o)
        plate = make_part(context, 'PRESSURE', lay["plate"], T @ Matrix.Translation((0, 0, lay["plate_z"])), coll)
        made.append(plate)
        for o in made:
            o[CLUTCH_TAG] = root.name
            _set_parent_keep(o, root)
        context.view_layer.update()
        st = solver.get_state(scene)
        for o in made:
            if o.mech.role != 'NONE':
                solver.capture_rest(o)
            st.written[o.name] = o.matrix_basis.copy()
        for o in made[2:]:
            base = basket if o.mech.gen_kind == 'FRICTION' else hub
            attach(context, base, o)
        l = new_link(scene, 'CLUTCH', basket, hub)
        l.clutch_engaged = True
        l.name = "Embreagem"
        l[CLUTCH_LINK] = root.name
    solver.invalidate()
    return root


def clutch_link(scene, obj):
    """Conexão 'Embreagem acoplada' da embreagem de que `obj` faz parte (ou None)."""
    if obj is None:
        return None
    tag = obj.get(CLUTCH_TAG)
    name = obj.name if tag is True or tag == 1 else tag
    if not name:
        return None
    for l in scene.mech.links:
        if l.get(CLUTCH_LINK) == name:
            return l
    return None


class MECH_OT_clutch_toggle(bpy.types.Operator):
    """Acopla ou desacopla a embreagem (o cubo para de seguir a campana)"""
    bl_idname = "mech.clutch_toggle"
    bl_label = "Acoplar / desacoplar"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return clutch_link(context.scene, context.active_object) is not None

    def execute(self, context):
        l = clutch_link(context.scene, context.active_object)
        l.clutch_engaged = not l.clutch_engaged
        solver.invalidate()
        return {'FINISHED'}


_classes = (MECH_OT_clutch_toggle,)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
