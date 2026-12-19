import math

import bpy
from bpy.props import (
    BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
    PointerProperty, StringProperty, CollectionProperty,
)
from .i18n import PROP_CTX

ROLE_ITEMS = [
    ('NONE', "None", "The object does not take part in the mechanism"),
    ('GEAR', "Gear", "Rotates around its axis; uses number of teeth and module"),
    ('ROTOR', "Rotating Part", "Shaft, pulley, crank, cam, lever, wheel... rotates around its axis"),
    ('RACK', "Rack", "Toothed bar that slides along its axis"),
    ('SLIDER', "Sliding Part", "Piston, sleeve, follower, carriage... slides along its axis"),
    ('ROD', "Connecting Rod", "Positioned automatically by a Crank-slider connection"),
    ('FIXED', "Fixed (does not move)", "Fixed shaft, housing, engine block, outer ring of a bearing..."),
]

AXIS_SPACE_ITEMS = [
    ('LOCAL', "Local", "The axis follows the part's rotation (the object's own axis)"),
    ('WORLD', "Global", "The axis is the world X, Y or Z, no matter how the part is rotated"),
]

AXIS_ITEMS = [
    ('X', "X", "Local X axis"),
    ('Y', "Y", "Local Y axis"),
    ('Z', "Z", "Local Z axis"),
]

MOTOR_ITEMS = [
    ('CONSTANT', "Constant Speed", "Rotates (RPM) or slides (units/s) at constant speed"),
    ('OSCILLATE', "Oscillating", "Goes back and forth following a sine wave"),
    ('MANUAL', "Manual / Animated", "Use the 'Motor Position' value and animate it with keyframes"),
    ('DRAG', "Drag with the Mouse", "Move/rotate the part with G or R: the motion is locked to the chosen axis and the rest of the mechanism follows"),
]

LINK_ITEMS = [
    ('GEAR', "External Meshing", "Two gears with external teeth (rotate in opposite directions)", 'MESH_CIRCLE', 0),
    ('GEAR_INTERNAL', "Internal Gear", "Pinion inside a ring gear with internal teeth (same direction)", 'MESH_TORUS', 1),
    ('COAXIAL', "Same Axis (rigid)", "Parts fixed on the same shaft rotate together", 'LINKED', 2),
    ('BELT', "Belt / Chain", "Pulleys or sprockets linked by a belt or chain", 'MOD_CURVE', 3),
    ('RACK', "Rack and Pinion", "Pinion rotation <-> rack translation", 'MOD_ARRAY', 4),
    ('WORM', "Worm Drive", "Worm screw driving a worm wheel (not reversible)", 'MOD_SCREW', 5),
    ('RATIO', "Free Ratio", "Target = source x ratio + offset (rotation or translation)", 'DRIVER', 6),
    ('CRANK', "Crank-slider", "Crank/crankshaft that moves a piston through a connecting rod", 'CON_PIVOT', 7),
    ('CONTACT', "Contact (push)", "The source pushes the target only when it touches it", 'MOD_PHYSICS', 8),
    ('ATTACH', "Attach (fix)", "The target is fixed to the source and follows all of its motion (counterweight on the crankshaft, bearing on the shaft, bolted part)", 'PINNED', 9),
    ('DOG', "Dog Clutch", "Parts on the same axis with side teeth/slots: they rotate together when the faces touch (dogs inside the slots)", 'SNAP_FACE', 11),
    ('BEARING', "Bearing (balls)", "Rotates the cage with the balls at the correct speed between the inner ring (source) and the outer ring", 'MESH_UVSPHERE', 10),
    ('CLUTCH', "Clutch (friction)", "Engaged: the target rotates with the source. Disengaged: the target is free (stopped). When engaged again it follows without jumping. Can be animated",
     'AUTOMERGE_ON', 12),
    ('SHIFT_SHAFT', "Shift Drum → Shift Shaft", "The shift shaft (pedal) turns and returns at each drum shift, in the direction of the shift", 'SORT_DESC', 15),
    ('CAM', "Cam → Valve", "The camshaft lobe opens the valve (rises and falls following the profile)",
     'IPO_EASE_IN_OUT', 16),
    ('ROCKER', "Valve → Rocker Arm", "The rocker arm turns with the valve (opens as much as the valve goes down)",
     'DRIVER_ROTATIONAL_DIFFERENCE', 17),
    ('DETENT', "Shift Drum → Detent Lever", "The lever roller follows the star profile (rises on the peaks and settles in the valleys)", 'MOD_SMOOTH', 18),
    ('SHIFT_DRUM', "Shift Drum → Fork", "The drum rotation moves the fork along its axis, following the chosen groove", 'FORCE_HARMONIC', 13),
    ('FORK_SLIDE', "Fork → Sliding Gear", "The gear travels with the fork along its own axis without ceasing to rotate", 'ARROW_LEFTRIGHT', 14),
]

CONTACT_MODE_ITEMS = [
    ('STAY', "Stays Where It Was Pushed", "The part is pushed and stays in the new position (friction)"),
    ('SPRING', "Returns (spring)", "The part returns to rest when there is no contact (cam follower, tappet)"),
]

DIR_ITEMS = [
    ('AUTO', "Automatic", "Picks the side that requires the smallest displacement"),
    ('POS', "Positive", "The part can only be pushed in the positive direction of the axis"),
    ('NEG', "Negative", "The part can only be pushed in the negative direction of the axis"),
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
    ('EXTERNAL', "External", "Teeth on the outside"),
    ('INTERNAL', "Internal (ring gear)", "Teeth on the inside only"),
    ('BOTH', "External and Internal", "Teeth on the outside and on the inside"),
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
    ('CYL', "Cylinder", "Round segment (use a larger radius for a shoulder/collar, smaller for a groove)", 'MESH_CYLINDER', 0),
    ('CONE', "Cone (transition)", "Changes from the radius to the end radius along the segment", 'MESH_CONE', 1),
    ('HEX', "Hexagonal", "", 'SEQ_CHROMA_SCOPE', 2),
    ('SQUARE', "Square", "", 'MESH_PLANE', 3),
    ('SPLINE', "Splined", "Shaft with splines (straight grooves)", 'ALIGN_JUSTIFY', 4),
    ('FLAT', "D Flat", "Round with one flat face", 'MESH_CIRCLE', 5),
    ('GEAR', "Built-in Gear", "Gear teeth on the shaft itself (meshes with other parts)",
     'MESH_CIRCLE', 6),
    ('GROOVE', "Notch (groove)", "Groove around the shaft: square, V or round", 'MOD_THICKNESS', 7),
    ('RING', "Ring (with groove)", "Groove with a retaining ring fitted in it", 'MESH_TORUS', 8),
    ('THREAD', "Thread", "Helical thread (pitch and depth)", 'MOD_SCREW', 9),
    ('KEYWAY', "Keyway", "Round with a straight slot for a key", 'SNAP_EDGE', 10),
]

EDGE_ITEMS = [
    ('NONE', "Sharp", "Sharp edge"),
    ('CHAMFER', "Chamfer", "45° cut"),
    ('ROUND', "Rounded", "Round bevel (radius)"),
]

GROOVE_SHAPES = [
    ('SQUARE', "Square Bottom", "Groove with a flat bottom"),
    ('V', "V Groove", "V-shaped groove"),
    ('ROUND', "Round", "Groove with a round bottom"),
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
        print("[Mechanics] spring:", e)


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
    kind: EnumProperty(name="Type", items=SECTION_KINDS, default='CYL', update=_section_update, **PROP_CTX)
    length: FloatProperty(name="Length", default=0.5, min=0.001, unit='LENGTH', update=_section_update)
    radius: FloatProperty(name="Radius", default=0.1, min=0.001, unit='LENGTH', update=_section_update)
    radius_end: FloatProperty(name="End Radius (cone)", default=0.05, min=0.001, unit='LENGTH', update=_section_update)
    count: IntProperty(name="Number of Splines", default=8, min=3, max=64, update=_section_update, **PROP_CTX)
    depth: FloatProperty(name="Depth", default=0.02, min=0.0, unit='LENGTH', update=_section_update,
                         description="Depth of the splines / of the flat")
    teeth: IntProperty(name="Teeth", default=12, min=4, max=400, update=_section_update)
    module: FloatProperty(name="Module", default=0.05, min=0.001, precision=4, unit='LENGTH', update=_section_update)
    pressure: FloatProperty(name="Pressure Angle", default=20.0, min=10.0, max=35.0, update=_section_update)
    skew: FloatProperty(name="Helix", default=0.0, subtype='ANGLE', update=_section_update)
    # engrenagem embutida: as mesmas opções da engrenagem
    g_dim_mode: EnumProperty(name="Dimensions By", items=[
        ('MODULE', "Module", "Teeth and Module"),
        ('DIRECT', "Direct Dimensions", "Radius, addendum and dedendum in units (like Add Gear)")],
        default='MODULE', update=_section_update)
    g_head: FloatProperty(name="Extra Addendum", default=0.0, min=-1.0, max=3.0, update=_section_update,
                          description="Addendum beyond 1 module (−1 = tip at the pitch radius)")
    g_clearance: FloatProperty(name="Root Clearance", default=0.25, min=-0.95, max=3.0, update=_section_update,
                               description="Dedendum beyond 1 module (negative = shorter tooth)")
    g_backlash: FloatProperty(name="Backlash (% of module)", default=5.0, min=0.0, max=40.0, update=_section_update)
    g_shift: FloatProperty(name="Profile Shift", default=0.0, soft_min=-0.5, soft_max=0.8,
                           update=_section_update)
    g_undercut: BoolProperty(name="Undercut", default=False, update=_section_update)
    g_samples: IntProperty(name="Profile Quality", default=6, min=3, max=30, update=_section_update)
    g_cone: FloatProperty(name="Cone Angle", default=0.0, subtype='ANGLE', soft_min=-0.8, soft_max=0.8,
                          update=_section_update, description="Teeth tapering along the segment (bevel gear)")
    g_radius: FloatProperty(name="Radius", unit='LENGTH', get=_sg_get_r, set=_sg_set_r,
                            description="Pitch radius (the module is calculated)")
    g_addendum: FloatProperty(name="Addendum", unit='LENGTH', get=_sg_get_add, set=_sg_set_add,
                              description="From the pitch line to the tooth tip")
    g_dedendum: FloatProperty(name="Dedendum", unit='LENGTH', get=_sg_get_ded, set=_sg_set_ded,
                              description="From the pitch line to the tooth root")
    width: FloatProperty(name="Width", default=0.03, min=0.0005, unit='LENGTH', update=_section_update,
                         description="Width of the groove / ring / slot")
    groove_shape: EnumProperty(name="Shape", items=GROOVE_SHAPES, default='SQUARE', update=_section_update, **PROP_CTX)
    position: FloatProperty(name="Position", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_section_update,
                            description="Where the groove/ring sits within the segment (0 = start, 1 = end)")
    pitch: FloatProperty(name="Thread Pitch", default=0.02, min=0.001, unit='LENGTH', update=_section_update,
                         description="Thread advance per turn", **PROP_CTX)
    left: BoolProperty(name="Left-hand Thread", default=False, update=_section_update)
    edge_start: EnumProperty(name="Start Edge", items=EDGE_ITEMS, default='NONE', update=_section_update, **PROP_CTX)
    edge_start_size: FloatProperty(name="Edge Size", default=0.01, min=0.0, unit='LENGTH', update=_section_update)
    edge_end: EnumProperty(name="End Edge", items=EDGE_ITEMS, default='NONE', update=_section_update, **PROP_CTX)
    edge_end_size: FloatProperty(name="Edge Size", default=0.01, min=0.0, unit='LENGTH', update=_section_update)
    # só para a interface
    expanded: BoolProperty(name="Open", default=True, options={'SKIP_SAVE'}, **PROP_CTX)
    act_up: BoolProperty(name="Move Up", default=False)
    act_down: BoolProperty(name="Move Down", default=False)
    act_dup: BoolProperty(name="Duplicate", default=False)
    act_del: BoolProperty(name="Remove", default=False)


# (nome, passo, rolete, largura interna) em mm
CHAIN_PRESETS = {
    '415': ("415 (motorcycle, 1/2\")", 12.7, 7.77, 4.76), '420': ("420 (motorcycle)", 12.7, 7.77, 6.35),
    '428': ("428 (motorcycle 125–150)", 12.7, 8.51, 7.75), '520': ("520 (motorcycle)", 15.875, 10.16, 6.35),
    '525': ("525 (motorcycle)", 15.875, 10.16, 7.94), '530': ("530 (motorcycle)", 15.875, 10.16, 9.53),
    '630': ("630 (motorcycle)", 19.05, 11.91, 9.53),
    'A25': ("ANSI 25", 6.35, 3.30, 3.18), 'A35': ("ANSI 35 (bushing)", 9.525, 5.08, 4.77),
    'A40': ("ANSI 40", 12.7, 7.92, 7.85), 'A50': ("ANSI 50", 15.875, 10.16, 9.40),
    'A60': ("ANSI 60", 19.05, 11.91, 12.57), 'A80': ("ANSI 80", 25.4, 15.88, 15.75),
    'I08B': ("ISO 08B", 12.7, 8.51, 7.75), 'I10B': ("ISO 10B", 15.875, 10.16, 9.65),
    'CAM25H': ("Timing 25H (motorcycle engine)", 6.35, 4.0, 4.0),
}
CHAIN_PRESET_ITEMS = [('CUSTOM', "Custom Size", "Typed dimensions")] + \
    [(k, v[0], "pitch %.3f mm, roller %.2f mm, width %.2f mm" % v[1:]) for k, v in CHAIN_PRESETS.items()]


_VT_CHAIN_ITEMS = []


def _vt_chain_items():
    if not _VT_CHAIN_ITEMS:
        _VT_CHAIN_ITEMS.append(('AUTO', "Automatic (from the engine size)", ""))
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
    obj: PointerProperty(name="Wheel", type=bpy.types.Object, update=_loop_update)
    inside: BoolProperty(name="Outside the Loop", default=False, update=_loop_update,
                         description="The chain/belt passes on the other side of this wheel (back-side tensioner): it rotates in the opposite direction")
    radius: FloatProperty(name="Radius on This Wheel", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                          description="Path radius on this wheel (0 = automatic from the part)")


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
    role: EnumProperty(name="Part Type", items=ROLE_ITEMS, default='NONE', update=_role_update)
    axis: EnumProperty(name="Axis", items=AXIS_ITEMS, default='Z', update=_geom_update,
                       description="The only axis on which the part can rotate (rotating parts) or slide (sliding parts)", **PROP_CTX)
    axis_space: EnumProperty(name="Axis Space", items=AXIS_SPACE_ITEMS, default='LOCAL', update=_generic_update)

    # engrenagem
    teeth: IntProperty(name="Teeth", default=20, min=3, max=1000, update=_geom_update)
    module: FloatProperty(name="Module", default=0.1, min=0.0001, precision=4, unit='LENGTH',
                          description="Gear module (pitch diameter / number of teeth)",
                          update=_geom_update)
    thickness: FloatProperty(name="Width / Length", default=0.2, min=0.0, unit='LENGTH',
                             description="Part thickness along the axis (gear: face width; shaft: length)",
                             update=_geom_update)
    internal: BoolProperty(name="Internal Teeth (ring gear)", default=False, update=_geom_update,
                           description="Ring gear with teeth on the inside (internal gear)")
    shift: FloatProperty(name="Profile Shift", default=0.0, soft_min=-1.0, soft_max=1.0,
                         description="Profile shift coefficient x (the operating radius becomes (z/2 + x)·m)",
                         update=_geom_update)
    both_teeth: BoolProperty(default=False)
    tooth_mode: EnumProperty(name="Teeth", items=TOOTH_MODES, get=_get_tooth_mode, set=_set_tooth_mode, **PROP_CTX)
    inner_teeth: IntProperty(name="Internal Teeth", default=12, min=6, max=400, update=_geom_update)
    inner_module: FloatProperty(name="Internal Module", default=0.0, min=0.0, precision=4, unit='LENGTH',
                                description="0 = same module as the external teeth", update=_geom_update)
    inner_pressure: FloatProperty(name="Pressure Angle", default=20.0, min=10.0, max=35.0, update=_geom_update)
    inner_backlash: FloatProperty(name="Backlash (% of module)", default=5.0, min=0.0, max=40.0, update=_geom_update)
    inner_clearance: FloatProperty(name="Root Clearance", default=0.25, min=-0.95, max=3.0, soft_min=-0.9, soft_max=1.0,
                                update=_geom_update,
                                description="Dedendum beyond 1 module (negative = shorter tooth, down to 5% of the module)")
    inner_head: FloatProperty(name="Extra Addendum", default=0.0, min=-1.0, max=3.0, soft_min=-1.0, soft_max=1.0,
                           update=_geom_update,
                           description="Addendum beyond 1 module (−1 = tip at the pitch radius)")
    inner_profile: EnumProperty(name="Internal Profile", items=[
        ('INVOLUTE', "Involute", "Gear teeth (meshes with another gear on the inside)"),
        ('STRAIGHT', "Straight (splines)", "Bore with straight slots, like a splined hub")],
        default='INVOLUTE', update=_geom_update)
    inner_slot: FloatProperty(name="Slot Width", default=0.5, min=0.05, max=0.95, subtype='FACTOR',
                              update=_geom_update, description="Width of each slot, as a fraction of the pitch")
    inner_angle: FloatProperty(name="Internal Teeth Rotation", default=0.0, subtype='ANGLE', update=_geom_update)
    # hélice / cone / crown
    gen_skew: FloatProperty(name="Helix (skewness)", default=0.0, subtype='ANGLE', soft_min=-0.8, soft_max=0.8,
                            update=_geom_update, description="Helix angle: slanted teeth (helical gear)")
    gen_cone: FloatProperty(name="Cone Angle", default=0.0, subtype='ANGLE', soft_min=-0.8, soft_max=0.8,
                            update=_geom_update, description="The gear tapers along its width (bevel)")
    gen_crown: FloatProperty(name="Crown", default=0.0, unit='LENGTH', update=_geom_update,
                             description="Shifts the tooth tips along the axis (teeth leaning towards the face)")
    # lateral da frente
    sf_on: BoolProperty(name="Front Side", default=False, update=_geom_update)
    sf_mode: EnumProperty(name="Type", items=[
        ('DOGS', "Dogs (side teeth)", "Teeth coming out of the face that fit into the slots of another part"),
        ('SLOTS', "Side slots", "Collar on the face with slots where the dogs of another part fit"),
    ], default='DOGS', update=_geom_update)
    sf_count: IntProperty(name="Count", default=4, min=1, max=64, update=_geom_update, **PROP_CTX)
    sf_height: FloatProperty(name="Height", default=0.08, min=0.0, unit='LENGTH', update=_geom_update)
    sf_r_in: FloatProperty(name="Inner Radius", default=0.12, min=0.0, unit='LENGTH', update=_geom_update,
                           description="Use the same radii and count on the part that will mate with it")
    sf_r_out: FloatProperty(name="Outer Radius", default=0.4, min=0.0, unit='LENGTH', update=_geom_update)
    sf_width: FloatProperty(name="Width (fraction of the pitch)", default=0.45, min=0.05, max=0.9, update=_geom_update)
    # lateral de trás
    sb_on: BoolProperty(name="Back Side", default=False, update=_geom_update)
    sb_mode: EnumProperty(name="Type", items=[
        ('DOGS', "Dogs (side teeth)", "Teeth coming out of the face that fit into the slots of another part"),
        ('SLOTS', "Side slots", "Collar on the face with slots where the dogs of another part fit"),
    ], default='DOGS', update=_geom_update)
    sb_count: IntProperty(name="Count", default=4, min=1, max=64, update=_geom_update, **PROP_CTX)
    sb_height: FloatProperty(name="Height", default=0.08, min=0.0, unit='LENGTH', update=_geom_update)
    sb_r_in: FloatProperty(name="Inner Radius", default=0.12, min=0.0, unit='LENGTH', update=_geom_update,
                           description="Use the same radii and count on the part that will mate with it")
    sb_r_out: FloatProperty(name="Outer Radius", default=0.4, min=0.0, unit='LENGTH', update=_geom_update)
    sb_width: FloatProperty(name="Width (fraction of the pitch)", default=0.45, min=0.05, max=0.9, update=_geom_update)
    # trocar malha (com pré-visualização)
    pending_mesh: PointerProperty(name="New Mesh", type=bpy.types.Mesh, update=_pending_update,
                                  description="Mesh to put on the part (shown as a preview before applying)")
    pending_scale: FloatProperty(name="Scale", default=1.0, min=1e-6, update=_pending_update, **PROP_CTX)
    pending_center: BoolProperty(name="Center on the Part Origin", default=True, update=_pending_update)
    pending_rotate: EnumProperty(name="Rotate", items=[
        ('NONE', "No Rotation", ""), ('X90', "X 90°", ""), ('Y90', "Y 90°", ""), ('Z90', "Z 90°", ""),
        ('X-90', "X −90°", ""), ('Y-90', "Y −90°", "")], default='NONE', update=_pending_update, **PROP_CTX)
    radius: FloatProperty(name="Radius", default=0.5, min=0.0001, unit='LENGTH',
                          description="Effective radius (pulley, wheel, shaft) used by belts, racks and bearings",
                          update=_geom_update)

    # geometria gerada pelo addon (a malha é refeita quando estes valores mudam)
    gen_kind: EnumProperty(name="Generated Mesh", items=[
        ('NONE', "Custom Mesh", "The mesh is not generated by the add-on"),
        ('GEAR', "Gear", ""), ('RACK', "Rack", ""), ('SHAFT', "Shaft", ""),
        ('SPROCKET', "Sprocket (chain)", ""), ('PULLEY', "Pulley", ""),
        ('CHAIN', "Chain", ""), ('BELT', "Belt", ""),
        ('CLUTCH_HUB', "Clutch Hub", ""), ('FRICTION', "Clutch Plate (friction)", ""),
        ('SEPARATOR', "Steel Plate", ""), ('BASKET', "Clutch Basket", ""), ('PRESSURE', "Pressure Plate", ""),
        ('BALANCER', "Balancer Shaft", ""), ('DRUM', "Shift Drum", ""), ('FORK', "Shift Fork", ""),
        ('SHIFT_SHAFT', "Shift Shaft", ""), ('TIRE', "Tire", ""), ('RIM', "Rim / Wheel", ""),
        ('CAMSHAFT', "Camshaft", ""), ('VALVE', "Valve", ""),
        ('SPRING', "Spring", ""), ('ROCKER', "Rocker Arm", ""), ('PUSHROD', "Pushrod", ""),
        ('SHIFT_CLAW', "Shift Claw", ""), ('STOPPER', "Detent Lever", ""),
    ], default='NONE')
    gen_bore: FloatProperty(name="Bore (radius)", default=0.1, min=0.0, unit='LENGTH', update=_geom_update)
    gen_bore_type: EnumProperty(name="Bore Type", items=[
        ('NONE', "No bore", ""), ('ROUND', "Round", ""), ('D_FLAT', "Round with flat (D)", ""),
        ('KEYWAY', "With keyway", ""), ('HEX', "Hexagonal", ""), ('SQUARE', "Square", ""),
        ('CROSS', "Cross", "")], default='ROUND', update=_geom_update, **PROP_CTX)
    gen_bore_param: FloatProperty(name="Bore Adjustment", default=0.0, min=0.0, unit='LENGTH', update=_geom_update)
    gen_pressure: FloatProperty(name="Pressure Angle", default=20.0, min=10.0, max=35.0, update=_geom_update)
    gen_backlash: FloatProperty(name="Backlash (% of module)", default=5.0, min=0.0, max=40.0, update=_geom_update)
    gen_clearance: FloatProperty(name="Root Clearance", default=0.25, min=-0.95, max=3.0, soft_min=-0.9, soft_max=1.0,
                                update=_geom_update,
                                description="Dedendum beyond 1 module (negative = shorter tooth, down to 5% of the module)")
    gen_head: FloatProperty(name="Extra Addendum", default=0.0, min=-1.0, max=3.0, soft_min=-1.0, soft_max=1.0,
                           update=_geom_update,
                           description="Addendum beyond 1 module (−1 = tip at the pitch radius)")
    gen_undercut: BoolProperty(name="Undercut", default=False, update=_geom_update)
    gen_samples: IntProperty(name="Profile Quality", default=8, min=3, max=30, update=_geom_update)
    gen_rim: FloatProperty(name="Base (ring gear rim)", default=0.2, min=0.0, unit='LENGTH', update=_geom_update,
                           description="Thickness of the rim outside the internal teeth")
    dim_mode: EnumProperty(name="Dimensions By", items=[
        ('MODULE', "Module", "Size defined by the module and the profile fractions"),
        ('DIRECT', "Direct Dimensions", "Radius, addendum, dedendum and base in units (as in Blender's Add Gear)"),
    ], default='MODULE')
    d_radius: FloatProperty(name="Radius", unit='LENGTH', get=_get_radius, set=_set_radius,
                            description="Pitch radius of the external teeth")
    d_addendum: FloatProperty(name="Addendum", unit='LENGTH', get=_get_add, set=_set_add,
                              description="Tooth height above the pitch radius")
    d_dedendum: FloatProperty(name="Dedendum", unit='LENGTH', get=_get_ded, set=_set_ded,
                              description="Tooth depth below the pitch radius")
    gen_base: FloatProperty(name="Base", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Thickness of the rim below the teeth (0 = solid disc). As in Add Gear")
    di_radius: FloatProperty(name="Radius", unit='LENGTH', get=_get_iradius, set=_set_iradius,
                             description="Pitch radius of the internal teeth")
    di_addendum: FloatProperty(name="Addendum", unit='LENGTH', get=_get_iadd, set=_set_iadd)
    di_dedendum: FloatProperty(name="Dedendum", unit='LENGTH', get=_get_ided, set=_set_ided)
    # corpo (aro, alma, cubo, nervuras, furos de alívio)
    body_on: BoolProperty(name="Detailed Body", default=False, update=_geom_update)
    body_open: BoolProperty(name="Open (no web)", default=False, update=_geom_update,
                            description="Removes the floor between the hub and the rim: only the ribs connect them")
    body_mirror: BoolProperty(name="Back Same as Front", default=False, update=_geom_update,
                              description="Uses the front dimensions on the back face too")
    rib_count: IntProperty(name="Ribs", default=0, min=0, max=32, update=_geom_update)
    rib_width: FloatProperty(name="Rib Width", default=0.05, min=0.001, unit='LENGTH', update=_geom_update)
    hole_count: IntProperty(name="Lightening Holes", default=0, min=0, max=32, update=_geom_update)
    hole_radius: FloatProperty(name="Bore Radius", default=0.08, min=0.001, unit='LENGTH', update=_geom_update)
    hole_pos: FloatProperty(name="Position (radius)", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Distance from the center to the holes (0 = in the middle of the web)")
    hole_shape: EnumProperty(name="Hole Shape", items=[
        ('ROUND', "Round Holes", "Round holes (radius and position below)"),
        ('WINDOW', "Rounded Windows", "Windows from the hub to the rim, with arms between them and rounded corners (like oil pump / timing gears)")],
        default='ROUND', update=_geom_update)
    hole_spoke_w: FloatProperty(name="Arms Width", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                                description="Width of the arms between the windows (0 = automatic)")
    hole_corner: FloatProperty(name="Corner Radius", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                               description="Rounding of the window corners (0 = automatic)")
    hole_angle: FloatProperty(name="Window Rotation", default=0.0, subtype='ANGLE', update=_geom_update)
    # corrente / correia (o objeto do laço)
    loop_kind: EnumProperty(name="Type", items=[('NONE', "None", ""), ('CHAIN', "Chain", ""),
                                                ('BELT', "Belt", "")], default='NONE', update=_loop_update)
    loop_wheels: CollectionProperty(type=MECH_LoopWheel)
    loop_active: IntProperty(default=0)
    loop_offset: FloatProperty(name="Axial Offset", default=0.0, unit='LENGTH', update=_loop_update,
                               description="Moves the chain/belt along the axis of the wheels")
    ch_pitch: FloatProperty(name="Link Pitch", default=0.1, min=0.001, unit='LENGTH', update=_loop_update,
                            description="Distance between rollers (center to center)", **PROP_CTX)
    ch_roller: FloatProperty(name="Roller Diameter", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                             description="0 = automatic (0.625 × pitch)")
    ch_width: FloatProperty(name="Inner Width", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                            description="Space between the inner plates (0 = automatic)")
    ch_plate_h: FloatProperty(name="Plate Height", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                              description="0 = automatic (0.9 × pitch)")
    ch_plate_t: FloatProperty(name="Plate Thickness", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                              description="0 = automatic (0.12 × pitch)")
    ch_even: BoolProperty(name="Even Number of Links", default=True, update=_loop_update,
                          description="Rounds to an even number of links (no offset link)")
    bt_profile: EnumProperty(name="Profile", items=[
        ('FLAT', "Flat Belt", "Flat belt"), ('V', "V-Belt", "Trapezoidal belt"),
        ('TIMING', "Toothed (timing)", "Teeth on the inside"), ('ROUND', "Round Belt", "Round belt (O-ring)"),
        ('POLY_V', "Poly-V (ribbed)", "Several V ribs on the inside (accessory belt)")],
        default='FLAT', update=_loop_update)
    bt_width: FloatProperty(name="Width", default=0.12, min=0.001, unit='LENGTH', update=_loop_update)
    bt_thick: FloatProperty(name="Thickness", default=0.03, min=0.0005, unit='LENGTH', update=_loop_update)
    bt_pitch: FloatProperty(name="Tooth Pitch", default=0.05, min=0.002, unit='LENGTH', update=_loop_update)
    bt_tooth_h: FloatProperty(name="Tooth Height", default=0.02, min=0.0, unit='LENGTH', update=_loop_update)
    loop_status: StringProperty(default="")
    # corrente/correia solta (sem rodas ainda) e personalização dos elos
    loop_free_len: FloatProperty(name="Length (loose)", default=0.3, min=0.001, unit='LENGTH',
                                 update=_loop_update,
                                 description="Distance between the ends while the chain/belt has no wheels")
    loop_free_r: FloatProperty(name="End Radius (loose)", default=0.05, min=0.001, unit='LENGTH',
                               update=_loop_update)
    loop_free_move: FloatProperty(name="Advance (loose)", default=0.0, unit='LENGTH', update=_loop_update,
                                  description="How far the loose chain has traveled (can be animated)")
    ch_preset: EnumProperty(name="Standard Size", items=CHAIN_PRESET_ITEMS, default='CUSTOM',
                            update=_chain_preset_update,
                            description="Fills in pitch, roller and width with the standard dimensions")
    ch_style: EnumProperty(name="Style", items=[
        ('ROLLER', "With Roller", "Common roller chain"),
        ('ORING', "With O-ring (sealed)", "Sealing rings between the plates, as in motorcycles"),
        ('BUSH', "Bushing Only (no roller)", "Thin roller (bushing), timing chain")],
        default='ROLLER', update=_loop_update)
    ch_waist: FloatProperty(name="Plate Waist", default=0.72, min=0.3, max=1.0, update=_loop_update,
                            description="Width of the middle of the plate relative to the ends (1 = straight plate)")
    ch_outer_h: FloatProperty(name="Outer Plate Height", default=0.0, min=0.0, unit='LENGTH',
                              update=_loop_update, description="0 = same as the inner one")
    ch_pin_ext: FloatProperty(name="Protruding Pin", default=0.0, min=0.0, unit='LENGTH', update=_loop_update,
                              description="How far the pin extends past the outer plate (0 = automatic)")
    bt_ribs: IntProperty(name="Ribs", default=6, min=2, max=40, update=_loop_update,
                         description="Poly-V belt: number of ribs")
    # roda dentada / polia
    spr_pitch: FloatProperty(name="Chain Pitch", default=0.1, min=0.001, unit='LENGTH', update=_geom_update)
    spr_roller: FloatProperty(name="Roller Diameter", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                              description="0 = automatic (0.625 × pitch)")
    spr_phase: FloatProperty(name="Teeth Rotation", default=0.0, subtype='ANGLE', update=_geom_update,
                             description="Adjusted automatically so that the teeth fit the chain/belt")
    pl_profile: EnumProperty(name="Profile", items=[
        ('FLAT', "Flat Face", ""), ('V', "V-shaped groove", ""), ('TIMING', "Toothed", ""), ('ROUND', "Round groove", "")],
        default='FLAT', update=_geom_update)
    pl_flange: FloatProperty(name="Flange (height)", default=0.03, min=0.0, unit='LENGTH', update=_geom_update,
                             description="Side flanges that hold the belt (0 = no flange)")
    pl_groove: FloatProperty(name="Groove / Tooth", default=0.03, min=0.0005, unit='LENGTH', update=_geom_update,
                             description="Depth of the groove (V, round) or of the teeth (toothed)")
    pl_pitch: FloatProperty(name="Tooth Pitch", default=0.05, min=0.002, unit='LENGTH', update=_geom_update)
    # roda dentada / polia: furo com dentes internos, cubo, disco, furos
    wh_inner: BoolProperty(name="Internal Teeth in the Bore", default=False, update=_geom_update,
                           description="Bore with splines (straight profile) or gear teeth on the inside. Uses the internal teeth fields (count, module, profile, slot, rotation)")
    wh_hub_r: FloatProperty(name="Hub Radius", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Hub around the bore (0 = no hub)")
    wh_hub_len: FloatProperty(name="Hub Length", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                              description="0 = the wheel width. Larger than the width = protruding hub")
    wh_hub_off: FloatProperty(name="Hub Offset", default=0.0, unit='LENGTH', update=_geom_update,
                              description="Hub towards the front (+) or the back (−), along the axis")
    wh_web_t: FloatProperty(name="Disc Thickness", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                            description="Disc between the hub and the rim, thinner than the teeth (0 = solid)")
    wh_web_off: FloatProperty(name="Disc Offset", default=0.0, unit='LENGTH', update=_geom_update,
                              description="Disc towards the front (+) or the back (−)")
    wh_rim: FloatProperty(name="Rim Height", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                          description="From the tooth root to the disc (0 = automatic)")
    wh_holes: IntProperty(name="Lightening Holes", default=0, min=0, max=24, update=_geom_update)
    wh_hole_shape: EnumProperty(name="Hole Shape", items=[('ROUND', "Round Holes", ""),
                                                              ('SECTOR', "Windows (sectors)", "As in motorcycle sprockets")],
                                default='ROUND', update=_geom_update)
    wh_hole_r: FloatProperty(name="Hole Radius", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                             description="0 = automatic")
    wh_hole_pos: FloatProperty(name="Hole Distance from the Center", default=0.0, min=0.0, unit='LENGTH',
                               update=_geom_update, description="0 = in the middle of the disc")
    wh_bolts: IntProperty(name="Bolt Holes", default=0, min=0, max=24, update=_geom_update)
    wh_bolt_r: FloatProperty(name="Bolt Radius", default=0.0, min=0.0, unit='LENGTH', update=_geom_update,
                             description="0 = automatic")
    wh_bolt_pcd: FloatProperty(name="Bolt Circle Radius", default=0.0, min=0.0, unit='LENGTH',
                               update=_geom_update, description="0 = automatic")
    # eixo por seções
    shaft_sections: CollectionProperty(type=MECH_ShaftSection)
    shaft_bore: FloatProperty(name="Center Bore (hollow shaft)", default=0.0, min=0.0, unit='LENGTH',
                              update=_geom_update, description="Radius of the hole along the whole shaft (0 = solid)")
    shaft_active: IntProperty(default=0)
    gen_height: FloatProperty(name="Base Height", default=0.3, min=0.001, unit='LENGTH', update=_geom_update)
    rack_length: FloatProperty(name="Useful Length", default=2.0, min=0.0, unit='LENGTH',
                               description="Toothed length of the rack (to know whether the pinion is over it)")

    # limites
    use_limits: BoolProperty(name="Limit Travel", default=False, update=_generic_update)
    limit_min: FloatProperty(name="Min", default=-1.0,
                             description="Rotation: degrees. Translation: scene units", update=_generic_update, **PROP_CTX)
    limit_max: FloatProperty(name="Max", default=1.0,
                             description="Rotation: degrees. Translation: scene units", update=_generic_update, **PROP_CTX)

    # motor
    is_motor: BoolProperty(name="Is a Motor (moves by itself)", default=False, update=_generic_update)
    motor_mode: EnumProperty(name="Mode", items=MOTOR_ITEMS, default='CONSTANT', update=_generic_update)
    speed: FloatProperty(name="Speed", default=30.0,
                         description="RPM for rotating parts, units/second for sliding parts",
                         update=_generic_update)
    amplitude: FloatProperty(name="Amplitude", default=45.0,
                             description="Degrees (rotation) or units (translation)", update=_generic_update)
    frequency: FloatProperty(name="Frequency (Hz)", default=0.5, min=0.0, update=_generic_update)
    phase: FloatProperty(name="Phase / Start", default=0.0,
                         description="Degrees (rotation) or units (translation)", update=_generic_update)
    drive_value: FloatProperty(name="Motor Position", default=0.0,
                               description="Manual mode: degrees (rotation) or units (translation). Accepts keyframes (I key)",
                               update=_generic_update)

    # repouso
    rest_valid: BoolProperty(default=False)
    rest_matrix: FloatVectorProperty(size=16, default=(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))


class MECH_CamLobe(bpy.types.PropertyGroup):
    """Um ressalto do eixo de comando."""
    name: StringProperty(default="Lobe")
    z: FloatProperty(name="Position on the Shaft", default=0.0, unit='LENGTH', update=_geom_update)
    angle: FloatProperty(name="Nose Angle", default=0.0, subtype='ANGLE', update=_geom_update,
                         description="Where the lobe nose points with the shaft at rest")
    lift: FloatProperty(name="Lobe Lift", default=0.007, min=0.0, unit='LENGTH', update=_geom_update, **PROP_CTX)
    duration: FloatProperty(name="Duration (cam degrees)", default=math.radians(120.0), min=math.radians(20),
                            max=math.radians(300), subtype='ANGLE', update=_geom_update,
                            description="How long the lobe keeps the valve open (in camshaft rotation; twice that on the crankshaft)")
    base_r: FloatProperty(name="Base Circle Radius", default=0.012, min=0.0005, unit='LENGTH', update=_geom_update)
    width: FloatProperty(name="Width", default=0.009, min=0.0005, unit='LENGTH', update=_geom_update)


class MECH_DrumTrack(bpy.types.PropertyGroup):
    """Uma canaleta do trambulador: onde fica no tambor e quanto o garfo anda em cada posição."""
    name: StringProperty(name="Name", default="Fork")
    z: FloatProperty(name="Position on the Drum", default=0.0, unit='LENGTH', update=_geom_update,
                     description="Groove center along the drum axis (0 = middle)")
    angle: FloatProperty(name="Fork Pin Angle", default=0.0, subtype='ANGLE', update=_geom_update,
                         description="Where the fork pin touches the drum, around the axis (0 = the drum's local +X, with the drum at rest)")
    offsets: FloatVectorProperty(name="Fork Displacement", size=8, default=(0.0,) * 8, unit='LENGTH',
                                 update=_geom_update,
                                 description="How far the fork moves off center at each drum position (in the order of the drum's gears)")


class MECH_Link(bpy.types.PropertyGroup):
    uid: IntProperty(default=0)
    enabled: BoolProperty(name="Active", default=True, update=_generic_update, **PROP_CTX)
    link_type: EnumProperty(name="Type", items=LINK_ITEMS, default='GEAR', update=_generic_update)
    source: PointerProperty(name="Source (driver)", type=bpy.types.Object, update=_generic_update)
    target: PointerProperty(name="Target (driven)", type=bpy.types.Object, update=_generic_update)
    reverse: BoolProperty(name="Reverse Direction", default=False, update=_generic_update)

    # engate
    clutch_engaged: BoolProperty(name="Clutch Engaged", default=True, update=_generic_update,
                                 description="Engaged = the target follows the source. Can be animated (I key)")
    check_engagement: BoolProperty(
        name="Transmit Only While Touching", default=False, update=_generic_update,
        description="Checks the real position of the parts on every frame: if a gear slides out of mesh, it stops transmitting motion")
    tolerance: FloatProperty(name="Tolerance", default=0.05, min=0.0, unit='LENGTH', update=_generic_update)

    ratio: FloatProperty(name="Ratio", default=1.0, update=_generic_update,
                         description="Free ratio. Rotation in degrees and translation in units: e.g. 1 degree -> 0.01 unit = 0.01", **PROP_CTX)
    offset: FloatProperty(name="Offset", default=0.0, update=_generic_update)
    drum_track: IntProperty(name="Groove", default=0, min=0, update=_generic_update,
                            description="Which drum groove guides this fork (1st = 0)")
    crossed: BoolProperty(name="Crossed Belt", default=False, update=_generic_update)
    loop_owner: PointerProperty(type=bpy.types.Object)
    loop_managed: BoolProperty(default=False)
    worm_starts: IntProperty(name="Worm Starts", default=1, min=1, max=10, update=_generic_update)

    # biela-manivela
    rod: PointerProperty(name="Connecting Rod", type=bpy.types.Object, update=_generic_update,
                         description="Connecting rod object (optional). It will be positioned between the crankpin and the wrist pin")
    pin_object: PointerProperty(name="Crank Pin", type=bpy.types.Object, update=_generic_update,
                                description="Empty parented to the crank marking the crankpin. If empty, uses Radius and Angle")
    wrist_object: PointerProperty(name="Wrist Pin", type=bpy.types.Object, update=_generic_update,
                                  description="Empty parented to the piston marking the pin. If empty, uses the piston origin")
    crank_radius: FloatProperty(name="Crank Radius", default=0.3, min=0.0, unit='LENGTH', update=_generic_update)
    crank_angle: FloatProperty(name="Crankpin Angle", default=0.0, subtype='ANGLE', update=_generic_update,
                               description="Angular position of the crankpin at rest (0 = pointing to the piston)")
    rod_length: FloatProperty(name="Connecting Rod Length", default=0.0, min=0.0, unit='LENGTH',
                              update=_generic_update,
                              description="0 = automatic (distance at rest between the crankpin and the wrist pin)")

    # contato
    contact_mode: EnumProperty(name="Behavior", items=CONTACT_MODE_ITEMS, default='STAY', update=_generic_update)
    contact_dir: EnumProperty(name="Direction (sign)", items=DIR_ITEMS, default='AUTO', update=_generic_update, **PROP_CTX)
    max_travel: FloatProperty(name="Maximum Search Travel", default=2.0, min=0.0,
                              description="Translation: units. Rotation: degrees", update=_generic_update)
    contact_step: FloatProperty(name="Search Step", default=0.02, min=0.0001,
                                description="Translation: units. Rotation: degrees", update=_generic_update)
    use_evaluated: BoolProperty(name="Use Mesh with Modifiers", default=True, update=_generic_update)

    # prender
    attach_mode: EnumProperty(name="How It Follows", items=[
        ('FULL', "Everything (rotates together)", "The target follows the source's position and rotation, as if bolted to it"),
        ('CARRIER', "Without Rotating (journal bearing)", "The target follows the source but does not rotate with its own spin (bearing, journal, support of a rotating shaft)"),
    ], default='FULL', update=lambda self, context: _attach_mode_update(self, context))
    attach_valid: BoolProperty(default=False)
    attach_rel: FloatVectorProperty(size=16, default=(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))

    # rolamento
    bearing_outer: PointerProperty(name="Outer Ring", type=bpy.types.Object, update=_generic_update,
                                   description="Outer ring (empty = stationary). If it rotates, the cage takes both into account")
    bearing_ratio: FloatProperty(name="Ball Ø / Pitch Ø", default=0.25, min=0.0, max=0.99,
                                 update=_generic_update,
                                 description="Ball diameter divided by the diameter of the ball circle")


class MECH_SceneProps(bpy.types.PropertyGroup):
    enabled: BoolProperty(name="Live Simulation", default=False,
                          description="Calculates the mechanism on every frame change",
                          update=lambda self, context: _enabled_update(self, context))
    links: CollectionProperty(type=MECH_Link)
    active_link: IntProperty(default=0)
    next_uid: IntProperty(default=1)
    substeps: IntProperty(name="Substeps", default=1, min=1, max=32,
                          description="Divisions per frame. Increase it if fast parts pass through others without pushing them")
    time_scale: FloatProperty(
        name="Slow Motion", default=1.0, min=0.001, soft_max=1.0, max=10.0, precision=3,
        update=lambda self, context: _time_scale_update(self, context),
        description="Speed of the simulation time. 1 = real time; 0.1 = 10x slower. The RPM values stay real; only the animation gets slower so that the teeth do not seem to rotate backwards (stroboscopic effect)")
    max_resim: IntProperty(name="Max. Frames to Recalculate", default=2000, min=0,
                           description="When going back in the timeline, redoes the simulation from the start up to this limit")
    precision: IntProperty(name="Contact Precision", default=10, min=2, max=30,
                           description="Iterations of the binary search for contact")
    show_engagement_tolerance: FloatProperty(name="Detection Tolerance", default=0.02, min=0.0, unit='LENGTH')

    # posicionar (atalhos de passo)
    move_step: FloatProperty(name="Move Step", default=0.1, min=0.0, unit='LENGTH',
                             description="How far each step shortcut moves the part")
    rotate_step: FloatProperty(name="Rotation Step", default=0.2617993877991494, min=0.0, subtype='ANGLE',
                               description="How much each step shortcut rotates the part")
    step_space: EnumProperty(name="Step Axes", items=[
        ('WORLD', "World", "World X, Y and Z"),
        ('LOCAL', "Local", "The object's own axes"),
    ], default='WORLD', **PROP_CTX)
    auto_pause: BoolProperty(
        name="Pause Automatically to Edit", default=True,
        description="Actions that need the simulation off turn it off automatically; Play (spacebar or the timeline button) turns it on again. Unchecked: you turn it on and off by hand")
    auto_paused: BoolProperty(default=False)
    links_show_all: BoolProperty(name="Show All Connections", default=False,
                                 description="Off: the list shows only the connections of the selected parts")
    auto_gears: BoolProperty(name="Automatic Meshing", default=True,
                             description="Gears (and racks) that touch each other pass motion on by themselves, with no need to create a connection. If they move apart, they stop transmitting",
                             update=_generic_update)
    carry_attached: BoolProperty(name="Carry Attached Parts Along", default=True,
                                 description="When positioning a part, the parts attached to it move along")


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
    cylinders: IntProperty(name="Cylinders", default=1, min=1, max=16, update=_engine_update)
    layout_type: EnumProperty(name="Layout", items=[
        ('INLINE', "Inline", "Cylinders in a row, one crankpin per cylinder"),
        ('V', "V", "Two cylinders per crankpin, banks in a V"),
        ('BOXER', "Boxer (opposed)", "Horizontally opposed cylinders"),
    ], default='INLINE', update=_engine_update, **PROP_CTX)
    bank_angle: FloatProperty(name="V Angle", default=1.5707963267948966, min=0.17, max=2.97,
                              subtype='ANGLE', update=_engine_update)
    bore: FloatProperty(name="Piston Diameter", default=0.8, min=0.01, unit='LENGTH', update=_engine_update)
    stroke: FloatProperty(name="Piston Stroke", default=0.8, min=0.01, unit='LENGTH', update=_engine_update,
                          description="Piston stroke = 2 x crank radius", **PROP_CTX)
    rod_length: FloatProperty(name="Connecting Rod Length", default=1.5, min=0.01, unit='LENGTH',
                              update=_engine_update)
    rpm: FloatProperty(name="Rotation (RPM)", default=120.0, update=_engine_rpm_update)
    counterweights: BoolProperty(name="Counterweights", default=True, update=_engine_update)
    liners: BoolProperty(name="Cylinder Liners", default=True, update=_engine_update)
    bearings: BoolProperty(name="Main Bearings", default=True, update=_engine_update)

    # ---- virabrequim (0 = automático: as medidas que o addon já usava)
    crank_web: EnumProperty(name="Web Shape", items=[
        ('RECT', "Rectangular", "Straight web (default)"),
        ('ROUND', "Disc (flywheel, motorcycle)", "Full disc web, as in motorcycle crankshafts"),
        ('TEARDROP', "Teardrop", "Rounded web: wide at the main journal and narrow at the crankpin"),
    ], default='RECT', update=_engine_update)
    crank_web_t: FloatProperty(name="Web Thickness", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="0 = automatic")
    crank_web_w: FloatProperty(name="Web Width", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Rectangular: width; Teardrop: diameter at the crankpin end. 0 = automatic")
    crank_web_r: FloatProperty(name="Disc / Teardrop Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Disc: disc radius; Teardrop: radius on the main journal side. 0 = automatic")
    crank_holes: IntProperty(name="Lightening Holes", default=0, min=0, max=12, update=_engine_update,
                             description="Holes in the disc or teardrop webs (on the crankpin side)")
    crank_hole_r: FloatProperty(name="Bore Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                description="0 = automatic")
    crank_journal_r: FloatProperty(name="Main Journal Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                   description="Radius of the main journals. 0 = automatic")
    crank_journal_len: FloatProperty(name="Ends Length", default=0.0, min=0.0, unit='LENGTH',
                                     update=_engine_update, description="Journals at the ends. 0 = automatic")
    crank_pin_r: FloatProperty(name="Crankpin Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Pin on which the connecting rod rotates. 0 = automatic")
    crank_pin_bore: FloatProperty(name="Crankpin Bore", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                  description="Hollow crankpin (bore radius). 0 = solid")
    crank_nose_r: FloatProperty(name="Front End Radius", default=0.0, min=0.0, unit='LENGTH',
                                update=_engine_update, description="0 = automatic")
    crank_nose_len: FloatProperty(name="Front End Length", default=0.0, min=0.0, unit='LENGTH',
                                  update=_engine_update, description="0 = automatic")
    crank_flange: BoolProperty(name="Flywheel Flange", default=True, update=_engine_update)
    crank_flange_r: FloatProperty(name="Flange Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                  description="0 = automatic")
    crank_flange_t: FloatProperty(name="Flange Thickness", default=0.0, min=0.0, unit='LENGTH',
                                  update=_engine_update, description="0 = automatic")
    cw_r: FloatProperty(name="Counterweight Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                        description="0 = automatic")
    cw_span: FloatProperty(name="Counterweight Spread", default=130.0, min=20.0, max=300.0, update=_engine_update,
                           description="Angle (degrees) covered by the counterweight")
    cw_t: FloatProperty(name="Counterweight Thickness", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                        description="0 = automatic")
    cw_side: EnumProperty(name="Counterweight Position", items=[
        ('WEB', "On the Web (centered)", "Counterweight on the crankshaft web itself"),
        ('INSIDE', "Inside", "Against the inner face of each web (connecting rod side)"),
        ('OUTSIDE', "Outside", "Against the outer face of each web"),
        ('BOTH', "Inside and Outside", "One counterweight on each side of each web"),
    ], default='WEB', update=_engine_update, **PROP_CTX)

    # ---- biela
    rod_big_r: FloatProperty(name="Big End Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="Outer, at the crankpin. 0 = automatic")
    rod_small_r: FloatProperty(name="Small End Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="Outer, at the wrist pin. 0 = automatic")
    rod_big_w: FloatProperty(name="Big End Width", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="0 = automatic")
    rod_small_w: FloatProperty(name="Small End Width", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automatic")
    rod_open: BoolProperty(name="Bored Ends", default=False, update=_engine_update,
                           description="Shows the holes of the rod ends (the crankpin and the wrist pin pass through them)")
    rod_beam: EnumProperty(name="Beam Profile", items=[
        ('RECT', "Rectangular", ""), ('I', "I-beam", "Beam with recesses on both sides (forged rod)"),
        ('H', "H-beam", "Recesses on the sides (racing rod)")], default='RECT', update=_engine_update)
    rod_beam_w: FloatProperty(name="Beam Width", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="In the rotation direction. 0 = automatic")
    rod_beam_t: FloatProperty(name="Beam Thickness", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="In the crankpin direction. 0 = automatic")
    rod_taper: FloatProperty(name="Beam Taper", default=1.0, min=0.3, max=1.5, update=_engine_update,
                             description="Beam width at the small end relative to the big end", **PROP_CTX)
    rod_flute: FloatProperty(name="Recess Depth", default=0.35, min=0.05, max=0.45, update=_engine_update,
                             description="Fraction of the thickness removed from each side (I/H beam)")
    rod_bolts: BoolProperty(name="Cap with Bolts", default=False, update=_engine_update)
    rod_bolt_r: FloatProperty(name="Cap Bolt Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="0 = automatic")

    # ---- pistão
    pis_top: FloatProperty(name="Pin to Top Height", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                           description="Compression height. 0 = automatic")
    pis_skirt: FloatProperty(name="Skirt (pin to bottom)", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="0 = automatic")
    pis_crown: EnumProperty(name="Crown Shape", items=[
        ('FLAT', "Flat", ""), ('DOME', "Domed", ""), ('DISH', "Dished (bowl)", "")],
        default='FLAT', update=_engine_update, **PROP_CTX)
    pis_crown_h: FloatProperty(name="Dome / Bowl Height", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automatic")
    pis_hollow: BoolProperty(name="Hollow Underneath", default=False, update=_engine_update,
                             description="Opens the lower part of the piston (walls, head and pin bosses)")
    pis_wall: FloatProperty(name="Skirt Wall", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                            description="0 = automatic")
    pis_crown_t: FloatProperty(name="Head Thickness", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                               description="0 = automatic")
    pis_rings: IntProperty(name="Ring Grooves", default=0, min=0, max=5, update=_engine_update)
    pis_ring_w: FloatProperty(name="Ring Groove Width", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                              description="0 = automatic")
    pis_ring_d: FloatProperty(name="Ring Groove Depth", default=0.0, min=0.0, unit='LENGTH',
                              update=_engine_update, description="0 = automatic")
    pis_ring_land: FloatProperty(name="Space Between Grooves", default=0.0, min=0.0, unit='LENGTH',
                                 update=_engine_update, description="0 = automatic")
    pis_ring_top: FloatProperty(name="Distance from the Top", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                                description="To the first groove. 0 = automatic")
    pis_pin_r: FloatProperty(name="Wrist Pin Radius", default=0.0, min=0.0, unit='LENGTH',
                             update=_engine_update, description="Also changes the small end of the connecting rod. 0 = automatic")
    pis_pin_len: FloatProperty(name="Wrist Pin Length", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automatic")

    # ---- balanceiro (gira 1:1, ao contrário do virabrequim)
    bal_on: BoolProperty(name="Balancer Shaft", default=False, update=_engine_update,
                         description="Shaft with a counterweight that rotates opposite to the crankshaft to cancel vibration")
    bal_dist: FloatProperty(name="Distance to the Crankshaft", default=0.0, min=0.0, unit='LENGTH',
                            update=_engine_update, description="Between the axes. 0 = automatic")
    bal_angle: FloatProperty(name="Position (angle)", default=2.356194490192345, subtype='ANGLE',
                             update=_engine_update, description="Where the balancer sits around the crankshaft")
    bal_gears: BoolProperty(name="Drive Gears", default=True, update=_engine_update,
                            description="Pair of equal gears (one on the crankshaft, the other on the balancer)")
    bal_teeth: IntProperty(name="Teeth", default=24, min=8, max=200, update=_engine_update)
    bal_axial: FloatProperty(name="Offset Along the Shaft", default=0.0, unit='LENGTH',
                             update=_engine_update,
                             description="Balancer counterweight relative to the middle of the crankshaft (0 = in the middle)")
    # ---- comando de válvulas
    vt_on: BoolProperty(name="Valvetrain", default=False, update=_engine_update,
                        description="Camshafts, valves and drive (chain/gear) for the cylinders")
    vt_type: EnumProperty(name="Type", items=[
        ('DOHC', "DOHC (double overhead)", "One shaft for intake and another for exhaust on each bank"),
        ('SOHC', "SOHC (single overhead)", "One shaft per bank opening all the valves (with rocker arms)"),
        ('OHV', "OHV (in the block, pushrods)", "Shaft in the block, beside the crankshaft; valves opened by pushrods")],
        default='SOHC', update=_engine_update)
    vt_valves: IntProperty(name="Valves per Cylinder", default=2, min=2, max=5, update=_engine_update,
                           description="2 (1+1), 3 (2 intake + 1 exhaust), 4 (2+2) or 5 (3+2)")
    vt_angle: FloatProperty(name="Valve Angle", default=math.radians(20.0), min=0.0, max=math.radians(45),
                            subtype='ANGLE', update=_engine_update,
                            description="Tilt of each valve relative to the cylinder axis")
    vt_lift: FloatProperty(name="Valve Lift", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                           description="0 = automatic", **PROP_CTX)
    vt_duration: FloatProperty(name="Duration (crankshaft degrees)", default=math.radians(240.0),
                               min=math.radians(90), max=math.radians(330), subtype='ANGLE', update=_engine_update)
    vt_lsa: FloatProperty(name="Lobe Center (after TDC)", default=math.radians(108.0),
                          min=math.radians(60), max=math.radians(140), subtype='ANGLE', update=_engine_update,
                          description="Where the intake opens the most and, before TDC, the exhaust (crankshaft degrees)")
    vt_head_r: FloatProperty(name="Head Radius (intake)", default=0.0, min=0.0, unit='LENGTH',
                             update=_engine_update, description="0 = automatic; the exhaust is 85% of it")
    vt_stem_len: FloatProperty(name="Stem Length", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automatic")
    vt_cam_base: FloatProperty(name="Cam Base Circle Radius", default=0.0, min=0.0, unit='LENGTH',
                               update=_engine_update, description="0 = automatic")
    vt_springs: BoolProperty(name="Springs and Retainers", default=True, update=_engine_update)
    vt_stem_r: FloatProperty(name="Stem Radius", default=0.0, min=0.0, unit='LENGTH', update=_engine_update,
                             description="0 = automatic")
    vt_spread: FloatProperty(name="Valve Spacing", default=0.0, min=0.0, unit='LENGTH',
                             update=_engine_update,
                             description="Distance from the cylinder center to the center of each seat (0 = automatic)")
    vt_clear: FloatProperty(name="Minimum Piston–Valve Clearance", default=0.0015, min=0.0, unit='LENGTH',
                            update=_engine_update,
                            description="The cylinder head rises as much as needed so that an open valve never touches the piston")
    vt_cam_gap: FloatProperty(name="Camshaft Height", default=0.0, min=-0.1, max=0.2, unit='LENGTH',
                              update=_engine_update, description="Raises (+) or lowers (−) the camshaft from its automatic place")
    vt_cam_side: FloatProperty(name="Camshaft Sideways", default=0.0, min=-0.2, max=0.2, unit='LENGTH',
                               update=_engine_update, description="Shifts the camshaft (SOHC/OHV) sideways")
    vt_rockers: BoolProperty(name="Rocker Arms (SOHC/OHV)", default=True, update=_engine_update,
                             description="Rocker arms that carry the camshaft motion to the valve")
    vt_cam_style: EnumProperty(name="Camshaft", items=[
        ('MOTO', "Motorcycle (bearings + flange)", ""), ('CAR', "Car (journals + key)", ""),
        ('PLAIN', "Simple", "")], default='MOTO', update=_engine_update)
    vt_crank_teeth: IntProperty(name="Teeth on the Crankshaft", default=0, min=0, max=80, update=_engine_update,
                                description="0 = automatic. The camshaft always has twice as many (rotates at half speed)")
    vt_wheel_t: FloatProperty(name="Wheel Thickness", default=0.0, min=0.0, unit='LENGTH',
                              update=_engine_update, description="0 = automatic")
    vt_chain: EnumProperty(name="Chain", items=lambda self, ctx: _vt_chain_items(),
                           update=_engine_update, description="Timing chain size")
    vt_drive: EnumProperty(name="Drive", items=[
        ('CHAIN', "Timing Chain", "Wheel on the crankshaft and on the camshaft(s) with a chain"),
        ('BELT', "Timing Belt", "Toothed pulleys and belt"),
        ('GEARS', "Gears", "Gear on the crankshaft and on the camshaft (OHV: they mesh directly)"),
        ('DIRECT', "Ratio Only (no parts)", "Only the 2:1 ratio, with no drive parts")],
        default='CHAIN', update=_engine_update)
    vt_drive_side: EnumProperty(name="Drive Side", items=[
        ('NEG', "−X Side (front end)", "Crankshaft wheel, chain and camshaft wheel at the −X end"),
        ('POS', "+X Side (other end)", "Crankshaft wheel, chain and camshaft wheel at the +X end")],
        default='NEG', update=_drive_side_update)
    vt_drive_x: FloatProperty(name="Drive Position", default=0.0, unit='LENGTH', update=_engine_update,
                              description="Shifts the wheel/chain along the crankshaft (0 = at the front end)")
    bal_shaft_obj: PointerProperty(name="Balancer's Shaft", type=bpy.types.Object, update=_engine_update,
                                   poll=lambda self, o: o.type == 'MESH' and not o.get("mech_engine_root"),
                                   description="A shaft made by you (e.g. a Shaft with sections). The add-on puts it in place of the balancer's shaft, aligned and rotating with it")
    bal_shaft_off: FloatProperty(name="Shaft Offset", default=0.0, unit='LENGTH', update=_engine_update,
                                 description="Moves the chosen shaft along the balancer axis")
    bal_gear_x: FloatProperty(name="Gears Position", default=0.0, unit='LENGTH', update=_engine_update,
                              description="Shifts the pair of gears along the axis (0 = at the front end)")


BODY_SIDE_KEYS = ("rim", "pocket", "hub_r", "hub_len", "step_r", "step_len",
                  "lug_count", "lug_h", "lug_w", "lug_len", "lug_angle", "lug_mode", "lug_on")


def _add_body_side(prefix, side):
    """Medidas do corpo para uma face (frente = +Z, trás = −Z)."""
    A = MECH_ObjectProps.__annotations__
    u = _geom_update
    A[prefix + "_rim"] = FloatProperty(name="Rim (radial width)", default=0.15, min=0.001, unit='LENGTH', update=u,
                                       description="Width of the rim below the teeth, on this face")
    A[prefix + "_pocket"] = FloatProperty(name="Recess (depth)", default=0.05, min=0.0, unit='LENGTH', update=u,
                                          description="How deep the area between the hub and the rim sinks on the %s face" % side)
    A[prefix + "_hub_r"] = FloatProperty(name="Hub Radius", default=0.25, min=0.0, unit='LENGTH', update=u,
                                         description="0 = no hub (the recess goes up to the bore)")
    A[prefix + "_hub_len"] = FloatProperty(name="Hub Protrusion", default=0.0, min=0.0, unit='LENGTH', update=u,
                                           description="How far the hub extends beyond the %s face" % side)
    A[prefix + "_step_r"] = FloatProperty(name="Step Radius", default=0.0, min=0.0, unit='LENGTH', update=u,
                                          description="Second cylinder at the end of the hub (0 = none). Can be thinner or wider than the hub (flange / inverted step)")
    A[prefix + "_step_len"] = FloatProperty(name="Step Protrusion", default=0.0, min=0.0, unit='LENGTH', update=u,
                                            description="How far the step extends beyond the end of the hub")
    A[prefix + "_lug_count"] = IntProperty(name="Count", default=0, min=0, max=64, update=u,
                                           description="Teeth or notches on the edge of the hub / step (0 = none)", **PROP_CTX)
    A[prefix + "_lug_mode"] = EnumProperty(name="Type", items=[
        ('LUGS', "Teeth", "Blocks sticking out of the edge"),
        ('NOTCHES', "Notches", "Slots cut into the edge")], default='LUGS', update=u)
    A[prefix + "_lug_on"] = EnumProperty(name="Where", items=[
        ('HUB', "Hub", "On the edge of the hub"), ('STEP', "Step", "On the edge of the step")], default='HUB', update=u, **PROP_CTX)
    A[prefix + "_lug_h"] = FloatProperty(name="Depth (radial)", default=0.06, min=0.001, unit='LENGTH',
                                         update=u, description="How far the tooth sticks out / the notch cuts into the edge")
    A[prefix + "_lug_w"] = FloatProperty(name="Width", default=0.4, min=0.05, max=0.95, subtype='FACTOR', update=u,
                                         description="Lug width, as a fraction of the pitch between lugs")
    A[prefix + "_lug_len"] = FloatProperty(name="Length", default=0.0, min=0.0, unit='LENGTH', update=u,
                                           description="Length along the axis, from the end (0 = the full height of the hub / step)")
    A[prefix + "_lug_angle"] = FloatProperty(name="Angle", default=0.0, subtype='ANGLE', update=u,
                                             description="Rotates the lugs around the axis")


def _add_clutch_props():
    """Medidas das peças de embreagem (cada peça usa as que fazem sentido para ela)."""
    A = MECH_ObjectProps.__annotations__
    u = _geom_update
    L = dict(unit='LENGTH', update=u)

    def f(name, label, default, desc="", **kw):
        A["cl_" + name] = FloatProperty(name=label, default=default, description=desc, **dict(L, **kw), **PROP_CTX)

    def i(name, label, default, desc="", lo=0, hi=200):
        A["cl_" + name] = IntProperty(name=label, default=default, min=lo, max=hi, description=desc, update=u, **PROP_CTX)

    def fr(name, label, default, desc=""):
        A["cl_" + name] = FloatProperty(name=label, default=default, min=0.02, max=0.98, subtype='FACTOR',
                                        description=desc, update=u, **PROP_CTX)
    f("r_in", "Inner Radius", 0.042, "Inside radius (bore / tip of the internal teeth)", min=0.0)
    f("r_out", "Outer Radius", 0.0585, "Outside radius (without the tabs/teeth)", min=0.0005)
    i("tab_count", "Tabs / External Teeth", 8, "Plate: tabs that fit into the basket slots. Hub: outer splines. Basket: slots in the wall", 0)
    fr("tab_w", "Width (fraction of the pitch)", 0.12)
    f("tab_h", "Height (radial)", 0.004, min=0.0)
    i("spl_count", "Internal Teeth / Splines", 24, "Steel plate: teeth that fit into the hub splines. Hub: splines of the bore", 0)
    fr("spl_w", "Width (fraction of the pitch)", 0.45)
    f("spl_h", "Height (radial)", 0.003, min=0.0)
    i("groove_count", "Grooves in the Material", 12, "Radial grooves in the friction material (0 = smooth)", 0)
    f("groove_w", "Groove Width", 0.002, min=0.0)
    f("pad_in", "Material Inner Radius", 0.045, min=0.0)
    fr("pad_ratio", "Friction Material (fraction of the thickness)", 0.6)
    f("depth", "Depth / Length", 0.045, "Basket: wall height. Hub: length", min=0.0005)
    f("wall", "Wall Thickness", 0.004, "Thickness of the wall (basket) / of the drum (hub, 0 = solid)", min=0.0)
    f("base", "Floor Thickness", 0.005, "Thickness of the floor (basket) / of the back flange (hub)", min=0.0)
    f("boss_r", "Center Hub Radius", 0.017, "Center bushing, around the bore", min=0.0)
    f("slot_d", "Slot Depth", 0.0, "Basket slots measured from the edge (0 = almost to the floor)",
      min=0.0)
    i("post_count", "Spring Posts", 4, "Spring posts (hub) or holes/cups (pressure plate)", 0, 24)
    f("post_pos", "Post Circle Radius", 0.028, min=0.0)
    f("post_r", "Post / Cup Radius", 0.0045, min=0.0)
    f("post_h", "Post / Cup Height", 0.03, min=0.0)
    f("post_hole", "Post Hole", 0.0025, "Screw hole (0 = none)", min=0.0)
    f("bore_r", "Bore Radius", 0.010, min=0.0)

    # ---- engrenagens da campana (1 = primária; 2 = segunda, atrás da primeira)
    def gear_set(g, label, on, teeth, module, width, gap):
        A["cl_%s_on" % g] = BoolProperty(name=label, default=on, update=u, **PROP_CTX)
        A["cl_%s_dim" % g] = EnumProperty(name="Dimensions By", items=[
            ('MODULE', "Module", ""), ('DIRECT', "Direct Dimensions", "Radius, addendum and dedendum in units")],
            default='MODULE', update=u)
        i(g + "_teeth", "Teeth", teeth, "", 6, 400)
        f(g + "_module", "Module", module, min=0.00005)
        f(g + "_w", "Width", width, min=0.0002)
        A["cl_%s_pressure" % g] = FloatProperty(name="Pressure Angle", default=20.0, min=5.0, max=40.0,
                                                update=u)
        A["cl_%s_backlash" % g] = FloatProperty(name="Backlash (% of module)", default=5.0, min=0.0, max=40.0,
                                                update=u)
        A["cl_%s_shift" % g] = FloatProperty(name="Profile Shift", default=0.0, soft_min=-0.5,
                                             soft_max=0.8, update=u)
        A["cl_%s_head" % g] = FloatProperty(name="Extra Addendum", default=0.0, min=-1.0, max=3.0, update=u)
        A["cl_%s_clear" % g] = FloatProperty(name="Root Clearance", default=0.25, min=-0.95, max=3.0, update=u)
        A["cl_%s_helix" % g] = FloatProperty(name="Helix", default=0.0, subtype='ANGLE', soft_min=-0.8,
                                             soft_max=0.8, update=u, description="Helical teeth")
        A["cl_%s_undercut" % g] = BoolProperty(name="Undercut", default=False, update=u)
        i(g + "_samples", "Profile Quality", 6, "", 3, 30)
        f(g + "_gap", "Spacing", gap, "Distance to the part in front (0 = touching)", min=0.0)
        f(g + "_hub", "Connecting Hub Radius", 0.0,
          "Cylinder that connects the gear to the part in front when there is spacing (0 = automatic)", min=0.0)
        i(g + "_holes", "Lightening Holes", 0, "", 0, 24)
        f(g + "_hole_r", "Hole Radius", 0.006, min=0.0)
        f(g + "_hole_pos", "Hole Position", 0.0, "Radius where they sit (0 = in the middle of the web)", min=0.0)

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
        A["cl_%s_radius" % g] = FloatProperty(name="Radius", unit='LENGTH', get=gr, set=sr,
                                              description="Pitch radius (the module is calculated)")
        A["cl_%s_addendum" % g] = FloatProperty(name="Addendum", unit='LENGTH', get=ga, set=sa)
        A["cl_%s_dedendum" % g] = FloatProperty(name="Dedendum", unit='LENGTH', get=gd, set=sd)

    gear_set("gear", "Primary Gear", True, 72, 0.002, 0.012, 0.0)
    gear_set("gear2", "Second Gear", False, 18, 0.002, 0.012, 0.002)
    f("sleeve_r", "Center Bushing Radius", 0.0, "Bushing around the bore that comes out behind the gears (0 = none)",
      min=0.0)
    f("sleeve_len", "Bushing Length", 0.0, "How far the bushing extends beyond the last gear", min=0.0)
    f("base_r", "Floor Radius", 0.0, "0 = same as the basket wall", min=0.0)
    A["cl_dplate_on"] = BoolProperty(name="Riveted Plate", default=False, update=u,
                                     description="Plate (flower-shaped) riveted between the gear and the basket")
    f("dplate_r", "Plate Radius", 0.045, min=0.0)
    i("dplate_lobes", "Petals", 6, "0 = round", 0, 24)
    f("dplate_t", "Plate Thickness", 0.002, min=0.0001)
    i("rivets", "Rivets", 6, "", 0, 48)
    f("rivet_r", "Rivet Radius", 0.0025, min=0.0)
    f("rivet_pos", "Rivet Position", 0.036, min=0.0)
    A["cl_rivets_inside"] = BoolProperty(name="Heads on the Inside", default=True, update=u,
                                         description="The rivets go through the floor and show inside the basket")

    # ---- cubo: flange (disco grande numa ponta)
    f("hf_r", "Flange Radius", 0.0, "Large disc at one end of the hub (0 = none)", min=0.0)
    f("hf_t", "Flange Thickness", 0.004, min=0.0001)
    A["cl_hf_side"] = EnumProperty(name="Side", items=[('BACK', "Back", "On the back face (z = 0)"),
                                                        ('FRONT', "Front", "At the front end")],
                                   default='BACK', update=u, **PROP_CTX)
    f("hf_recess_r", "Recess Radius", 0.0, "Round recess in the flange face (0 = none)", min=0.0)
    f("hf_recess_d", "Recess Depth", 0.001, min=0.0)
    i("hf_holes", "Flange Holes", 4, "", 0, 24)
    f("hf_hole_r", "Hole Radius", 0.0025, min=0.0)
    f("hf_hole_pos", "Hole Position", 0.028, min=0.0)

    # ---- platô: forma
    f("p_dish", "Center Elevation", 0.0, "How much the center rises (+) or drops (−) relative to the edge",
      min=-1.0, soft_min=-0.05, soft_max=0.05)
    f("p_rim", "Edge Width", 0.006, "Flat band at the edge", min=0.0)
    f("p_slope", "Ramp Width", 0.008, "Sloped band between the edge and the center", min=0.0)
    A["cl_p_cup_dir"] = EnumProperty(name="Cups", items=[
        ('UP', "Forwards", "Cups coming out of the front face"),
        ('DOWN', "Backwards", "Sunken cups (pockets), coming out at the back"),
        ('NONE', "No Cups", "Holes only")], default='UP', update=u, **PROP_CTX)
    f("p_cup_wall", "Cup Wall", 0.002, min=0.0001)
    f("p_cup_hole", "Cup Bottom Hole", 0.0, "0 = open cup (no bottom)", min=0.0)
    i("p_ribs", "Edge Ribs", 0, "Radial ribs on the edge", 0, 64)
    f("p_rib_h", "Rib Height", 0.0015, min=0.0)
    f("p_rib_w", "Rib Width", 0.0015, min=0.0)
    f("p_rib_len", "Rib Length", 0.006, min=0.0)
    A["cl_center_type"] = EnumProperty(name="Center Opening", items=[
        ('ROUND', "Round", ""), ('HEX', "Hexagonal", ""), ('SQUARE', "Square", ""), ('D_FLAT', "D-shaped", ""),
        ('NONE', "No bore", "")], default='ROUND', update=u, **PROP_CTX)
    i("p_holes", "Lightening Holes", 0, "", 0, 24)
    f("p_hole_r", "Hole Radius", 0.004, min=0.0)
    f("p_hole_pos", "Hole Position", 0.04, min=0.0)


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
        A[name] = FloatProperty(name=label, default=default, description=desc, **opts, **PROP_CTX)
    # balanceiro (eixo de giro = Z local)
    f("bal_length", "Length", 0.16)
    f("bal_shaft_r", "Shaft Radius", 0.010)
    # eixo de câmbio (moto)
    f("ss_length", "Length", 0.20)
    f("ss_r", "Shaft Radius", 0.007)
    f("ss_spl_len", "Splined End Length", 0.022, "Where the pedal fits (0 = no splines)")
    f("ss_spl_r", "Splined End Radius", 0.0, "0 = slightly larger than the shaft")
    A["ss_spl_count"] = IntProperty(name="Pedal Splines", default=22, min=3, max=60, update=u)
    f("ss_spl_depth", "Spline Depth", 0.0007)
    f("ss_arm_pos", "Arm Position", 0.010, "Distance from the inner end to the arm", min=-10.0)
    f("ss_arm_len", "Arm Length", 0.045, "From the shaft to the claw")
    f("ss_arm_w", "Arm Width", 0.016)
    f("ss_arm_t", "Arm Thickness", 0.003)
    A["ss_arm_angle"] = FloatProperty(name="Arm Direction", default=0.0, subtype='ANGLE', update=u)
    A["ss_arm_custom"] = PointerProperty(name="Custom Arm Mesh", type=bpy.types.Object, update=u,
                                         poll=lambda self, o: o.type == 'MESH' and o.mech.gen_kind != 'SHIFT_SHAFT',
                                         description="Uses the mesh of this object instead of the add-on's arm. Object origin = shaft center; +X = arm direction; the XY plane sits at the arm position")
    A["ss_window"] = BoolProperty(name="Stop Window", default=True, update=u,
                                  description="Slot in the arm through which the stop pin passes (limits the travel)")
    A["ss_claw"] = BoolProperty(name="Claw", default=True, update=u,
                                description="Two fingers that pull the pins at the end of the drum")
    f("ss_claw_gap", "Claw Opening", 0.008)
    f("ss_claw_w", "Finger Width", 0.004)
    f("ss_claw_len", "Finger Length", 0.008)
    A["ss_spring"] = BoolProperty(name="Return Spring", default=True, update=u)
    f("ss_spring_pos", "Spring Position", 0.020, min=-10.0)
    f("ss_spring_r", "Spring Radius", 0.011)
    f("ss_spring_wire", "Wire Diameter", 0.0018)
    A["ss_spring_turns"] = FloatProperty(name="Coils", default=2.5, min=0.5, max=20.0, update=u)
    A["ss_stroke"] = FloatProperty(name="Pedal Travel", default=math.radians(28.0), min=0.0, max=math.pi,
                                   subtype='ANGLE', update=_generic_update,
                                   description="How much the shaft turns at each shift (there and back)")
    A["ss_invert"] = BoolProperty(name="Reverse Direction", default=False, update=_generic_update)
    # eixo de comando
    f("cam_length", "Length", 0.12)
    f("cam_r", "Shaft Radius", 0.008)
    A["cam_journals"] = IntProperty(name="Journals", default=2, min=0, max=12, update=u)
    f("cam_journal_r", "Journal Radius", 0.011)
    f("cam_journal_w", "Journal Width", 0.010)
    A["cam_lobes"] = CollectionProperty(type=MECH_CamLobe)
    A["cam_lobe_active"] = IntProperty(default=0)
    # válvula
    f("vl_head_r", "Head Radius", 0.012)
    f("vl_head_t", "Head Thickness", 0.002)
    f("vl_stem_r", "Stem Radius", 0.0028)
    f("vl_stem_len", "Stem Length", 0.085)
    A["vl_retainer"] = BoolProperty(name="Spring Retainer", default=True, update=u)
    A["vl_spring"] = BoolProperty(name="Spring", default=True, update=u)
    A["vl_spring_turns"] = FloatProperty(name="Spring Coils", default=6.0, min=1.0, max=30.0, update=u)
    # ---- pneu
    A["ty_preset"] = EnumProperty(name="Size", items=_tire_preset_items(), default='CUSTOM',
                                  update=_tire_preset_update,
                                  description="Fills in width, profile and rim with a commercial size", **PROP_CTX)
    A["ty_kind"] = EnumProperty(name="Vehicle", items=[('CAR', "Car", "Square shoulder, flatter tread"),
                                                       ('MOTO', "Motorcycle", "Round tread (leans in corners)")],
                                default='CAR', update=u)
    f("ty_width", "Width", 0.205, "Section width (e.g. 205 mm in 205/55 R16)")
    A["ty_aspect"] = FloatProperty(name="Aspect Ratio (%)", default=55.0, min=10.0, max=120.0, update=u,
                                   description="Sidewall height as % of the width (e.g. 55 in 205/55 R16)")
    f("ty_rim_d", "Rim Diameter", 16 * 0.0254, "Bead seat diameter (e.g. 16\" = 0.4064 m)")
    f("ty_bead_w", "Bead Width", 0.0, "0 = automatic (from the width)")
    f("ty_tread_w", "Tread Width", 0.0, "0 = automatic")
    A["ty_crown"] = FloatProperty(name="Tread Roundness", default=0.15, min=0.0, max=1.0, update=u,
                                  description="0 = square (car), 1 = very round (motorcycle)")
    f("ty_wall", "Rubber Thickness", 0.012)
    A["ty_pattern"] = EnumProperty(name="Pattern", items=_tread_items(), default='BLOCK', update=u, **PROP_CTX)
    f("ty_depth", "Tread Depth", 0.007)
    A["ty_grooves"] = IntProperty(name="Grooves Around", default=3, min=0, max=8, update=u)
    f("ty_groove_w", "Groove Widths", 0.009)
    A["ty_pitches"] = IntProperty(name="Repetitions Around", default=64, min=4, max=240, update=u,
                                  description="How many blocks/grooves around the tire")
    A["ty_lat_w"] = FloatProperty(name="Side Groove Width", default=0.22, min=0.02, max=0.9, update=u,
                                  description="Fraction of each repetition that is groove")
    A["ty_sweep"] = FloatProperty(name="Groove Slant", default=0.6, min=-4.0, max=4.0, update=u,
                                  description="How far the groove travels around the tire from the center to the edge")
    A["ty_quality"] = IntProperty(name="Divisions Around", default=480, min=48, max=2000, update=u,
                                  description="More divisions = sharper grooves (heavier mesh)")
    A["ty_quality_x"] = IntProperty(name="Tread Divisions", default=64, min=16, max=300, update=u)
    # ---- aro / roda
    A["rm_kind"] = EnumProperty(name="Vehicle", items=[('CAR', "Car", ""), ('MOTO', "Motorcycle", "")], default='CAR',
                                update=u)
    f("rm_d", "Rim Diameter", 16 * 0.0254, "Bead seat diameter (same as the tire)")
    f("rm_w", "Rim Width", 6.5 * 0.0254, "Width between the flanges (e.g. 6.5\")")
    f("rm_flange_h", "Flange Height", 0.0175)
    f("rm_thick", "Sheet Thickness", 0.004)
    f("rm_well", "Channel Depth", 0.018, "Center channel (to mount the tire)")
    A["rm_style"] = EnumProperty(name="Style", items=[
        ('CAST', "Alloy (spokes)", "Alloy wheel with spokes"), ('WIRE', "Wire Spoked", "Crossed wire spokes"),
        ('DISC', "Disc (sheet metal)", "Disc with holes, steel wheel")], default='CAST', update=u)
    A["rm_spokes"] = IntProperty(name="Spokes", default=5, min=1, max=72, update=u)
    f("rm_spoke_w", "Spoke Width", 0.04)
    f("rm_spoke_t", "Spoke Thickness", 0.02)
    A["rm_spoke_curve"] = FloatProperty(name="Spoke Curvature", default=0.0, subtype='ANGLE', update=u)
    A["rm_split"] = BoolProperty(name="Y Spokes (double)", default=False, update=u)
    A["rm_cross"] = IntProperty(name="Crossing (wire spokes)", default=3, min=0, max=4, update=u,
                                description="How many spokes each spoke crosses (0 = radial)")
    f("rm_offset", "Offset (ET)", 0.035, "Position of the hub face / spokes along the axis", min=-1.0)
    f("rm_hub_r", "Hub Radius", 0.065)
    f("rm_hub_w", "Hub Width", 0.02)
    f("rm_bore", "Center Hole (radius)", 0.0285)
    A["rm_lugs"] = IntProperty(name="Bolts", default=4, min=0, max=10, update=u)
    f("rm_pcd", "Bolt Circle Diameter (PCD)", 0.100)
    f("rm_lug_r", "Bolt Hole Radius", 0.007)
    A["rm_drum"] = BoolProperty(name="Drum Brake", default=False, update=u,
                                description="Brake drum in the hub (motorcycles)")
    A["rm_drum_side"] = EnumProperty(name="Drum Side", items=[('POS', "+ Side", ""), ('NEG', "− Side", "")],
                                     default='NEG', update=u)
    f("rm_drum_r", "Drum Radius", 0.065)
    f("rm_drum_w", "Drum Width", 0.035)
    A["rm_drum_fins"] = IntProperty(name="Fins", default=4, min=0, max=20, update=u)
    A["rm_disc"] = BoolProperty(name="Brake Disc", default=False, update=u)
    A["rm_disc_side"] = EnumProperty(name="Disc Side", items=[('POS', "+ Side", ""), ('NEG', "− Side", "")],
                                     default='POS', update=u)
    f("rm_disc_r", "Disc Radius", 0.120)
    f("rm_disc_t", "Disc Thickness", 0.004)
    A["rm_disc_holes"] = IntProperty(name="Disc Holes", default=18, min=0, max=80, update=u)
    A["rm_quality"] = IntProperty(name="Divisions Around", default=96, min=24, max=512, update=u)
    # pontas do eixo de comando
    A["cam_style"] = EnumProperty(name="Type", items=[
        ('CUSTOM', "Custom", "Ends chosen below"),
        ('MOTO', "Motorcycle (bearings + wheel flange)", "Bearing at both ends, flange with pins and holes for the sprocket"),
        ('CAR', "Car (journals + key)", "Plain journals between the lobes and an end with key/hole for the gear or pulley")], default='CUSTOM', update=_cam_style_update, **PROP_CTX)
    _end_items = [('PLAIN', "Plain", "Shaft only"), ('BEARING', "Bearing", "Ball bearing"),
                  ('JOURNAL', "Plain Journal", "Larger journal"), ('FLANGE', "Wheel Flange", "Disc with guide pins and bolt holes"),
                  ('KEYWAY', "End with Key", "Thin end with a keyway and a screw hole"),
                  ('FLANGE_BEARING', "Flange + Bearing", "Wheel flange and, right behind it, the bearing (motorcycle)")]
    A["cam_end_front"] = EnumProperty(name="Front End (−Z)", items=_end_items, default='PLAIN', update=u, **PROP_CTX)
    A["cam_end_back"] = EnumProperty(name="Back End (+Z)", items=_end_items, default='PLAIN', update=u, **PROP_CTX)
    f("cam_front_ext", "Front Extension", 0.0, "Extra shaft at the front (up to the cam wheel)")
    f("cam_back_ext", "Back Extension", 0.0, "Extra shaft at the back (up to the cam wheel)")
    f("cam_brg_r", "Bearing Outer Radius", 0.0, "0 = automatic")
    f("cam_brg_w", "Bearing Width", 0.0, "0 = automatic")
    f("cam_fl_r", "Flange Outer Radius", 0.0, "0 = automatic")
    f("cam_fl_t", "Flange Plate Thickness", 0.0, "0 = automatic")
    A["cam_fl_pins"] = IntProperty(name="Guide Pins", default=2, min=0, max=8, update=u)
    A["cam_fl_holes"] = IntProperty(name="Bolt Holes", default=2, min=0, max=8, update=u)
    f("cam_nose_r", "End Radius", 0.0, "0 = automatic")
    f("cam_nose_len", "End Length", 0.0, "0 = automatic")
    f("cam_bore", "Center Hole", 0.0, "Hole in the center of the end (wheel/gear screw)")
    A["vl_bucket"] = BoolProperty(name="Bucket Tappet", default=False, update=u,
                                  description="Tappet on top of the stem (direct-acting cam, DOHC)")
    f("vl_bucket_r", "Tappet Radius", 0.0, "0 = automatic")
    # mola que comprime
    f("sp_r", "Spring Radius", 0.008)
    f("sp_wire", "Wire Diameter", 0.0022)
    A["sp_turns"] = FloatProperty(name="Coils", default=6.0, min=1.0, max=60.0, update=u)
    A["sp_dead"] = FloatProperty(name="Closed End Coils", default=0.75, min=0.0, max=5.0, update=u)
    f("sp_free", "Free Length", 0.04, "Used when no part is attached to the tip")
    A["sp_target"] = PointerProperty(name="Tip Attached To", type=bpy.types.Object, update=u,
                                     description="The upper end of the spring follows this object")
    f("sp_target_z", "Point on the Part (local Z)", 0.0, "Where the tip touches, along the part's local Z", min=-10.0)
    # balancim e vareta
    f("rk_arm_a", "Cam Side Arm", 0.02)
    f("rk_arm_b", "Valve Side Arm", 0.02)
    A["rk_angle_a"] = FloatProperty(name="Arm Direction (cam)", default=math.pi, subtype='ANGLE', update=u)
    A["rk_angle_b"] = FloatProperty(name="Arm Direction (valve)", default=0.0, subtype='ANGLE', update=u)
    f("rk_w", "Width", 0.008)
    f("rk_t", "Arm Height", 0.006)
    f("rk_shaft_r", "Rocker Shaft Radius", 0.005)
    f("pr_len", "Pushrod Length", 0.15)
    f("pr_r", "Pushrod Radius", 0.003)
    # eixo de câmbio: mais personalização
    A["ss_pedal"] = FloatProperty(name="Pedal", default=0.0, min=-1.0, max=1.0, update=_generic_update,
                                  description="Pedal travel: +1 = pressed to shift up, −1 = to shift down, 0 = released. Animate it to change gears with the pedal")
    f("ss_win_len", "Window Length", 0.0, "0 = automatic")
    f("ss_win_w", "Window Width", 0.0, "0 = automatic")
    A["ss_win_pos"] = FloatProperty(name="Window Position", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                    update=u, description="Center of the windows along the arm (0 = at the shaft, 1 = at the tip)")
    A["ss_windows"] = IntProperty(name="Number of Windows", default=1, min=1, max=4, update=u)
    A["ss_win_shape"] = EnumProperty(name="Window Shape", items=[
        ('STADIUM', "Oblong", "Round ends"), ('RECT', "Rectangular", ""),
        ('ROUNDRECT', "Rectangular with round corners", ""), ('ROUND', "Round", "")],
        default='STADIUM', update=u)
    f("ss_win_gap", "Space Between Windows", 0.0, "0 = automatic")
    f("ss_win_corner", "Corner Radius", 0.0, "Rectangular with round corners (0 = automatic)")
    A["ss_stab"] = BoolProperty(name="Return Spring Tab", default=False, update=u,
                                description="Tab on the arm where the leg of the shaft's return spring hooks")
    A["ss_stab_style"] = EnumProperty(name="Type", items=[
        ('BENT', "Bent", "Bent tab (comes out of the edge and turns towards the spring side)"),
        ('EAR', "Tab with Hole", "Flat tab with a hole, in the plane of the arm")], default='BENT', update=u)
    f("ss_stab_pos", "Tab Position", 0.0, "Distance from the shaft to the tab (0 = automatic)")
    A["ss_stab_side"] = EnumProperty(name="Side", items=[('POS', "+ Side", ""), ('NEG', "− Side", "")],
                                     default='POS', update=u)
    f("ss_stab_size", "Tab Size", 0.0, "0 = automatic")
    A["ss_ctab"] = BoolProperty(name="Claw Spring Tab", default=False, update=u,
                                description="Tab on the arm where the leg of the shift claw's spring hooks")
    f("ss_ctab_pos", "Position", 0.0, "Distance from the shaft to the tab (0 = automatic)")
    A["ss_ctab_side"] = EnumProperty(name="Side", items=[('POS', "+ Side", ""), ('NEG', "− Side", "")],
                                     default='NEG', update=u)
    A["ss_spring_leg"] = FloatProperty(name="Leg Length", default=2.0, min=1.0, max=6.0, update=u,
                                       description="Spring legs relative to its radius")
    A["ss_spring_gap"] = FloatProperty(name="Space Between Coils (× wire)", default=1.3, min=0.0, max=10.0,
                                       update=u, description="Gap between one coil and the next, in wire diameters (0 = touching coils)")
    _where = [('WINDOW', "In the Window", "Tab bent at the end of an arm window"),
              ('EDGE', "On the Edge", "On the outer edge of the arm")]
    _end = [('INNER', "End near the shaft", ""), ('OUTER', "End far from the shaft", "")]
    A["ss_stab_where"] = EnumProperty(name="Where", items=_where, default='WINDOW', update=u)
    A["ss_stab_win"] = IntProperty(name="Window No.", default=1, min=0, max=8, update=u,
                                   description="In which window (1 = the closest to the shaft; 0 = the last)")
    A["ss_stab_end"] = EnumProperty(name="Window End", items=_end, default='INNER', update=u)
    f("ss_stab_h", "Tab Height", 0.0, "0 = automatic (up to the spring leg)")
    A["ss_ctab_where"] = EnumProperty(name="Where", items=_where, default='WINDOW', update=u)
    A["ss_ctab_win"] = IntProperty(name="Window No.", default=0, min=0, max=8, update=u,
                                   description="In which window (1 = the closest to the shaft; 0 = the last)")
    A["ss_ctab_end"] = EnumProperty(name="Window End", items=_end, default='OUTER', update=u)
    f("ss_ctab_h", "Tab Height", 0.0, "0 = automatic")
    A["ss_ctab_dir"] = EnumProperty(name="Bends Towards", items=[('UP', "Up (+Z)", "Side of the upper plate of the claw"),
                                                             ('DOWN', "Down (−Z)", "Drum side")],
                                    default='UP', update=u)
    A["ss_spring_open"] = FloatProperty(name="Leg Spread", default=0.0, subtype='ANGLE', update=u,
                                        description="Angle between the two legs of the return spring")
    A["ss_lever"] = BoolProperty(name="Pedal Lever", default=False, update=u,
                                 description="Lever fitted on the splined end, with the foot rubber")
    f("ss_lever_len", "Lever Length", 0.12)
    A["ss_lever_angle"] = FloatProperty(name="Lever Direction", default=0.0, subtype='ANGLE', update=u)
    f("ss_lever_w", "Lever Width", 0.014)
    f("ss_peg_len", "Foot Peg Length", 0.045)
    A["ss_lever_tilt"] = FloatProperty(name="Lever Tilt", default=0.0, min=-math.radians(80),
                                       max=math.radians(80), subtype='ANGLE', update=u,
                                       description="Tilts the lever outwards (+) or inwards (−) from the straight plane")
    A["ss_peg_side"] = EnumProperty(name="Foot Peg Side", items=[
        ('OUT', "Outwards", "The foot rubber comes out towards the outside (end of the shaft)"),
        ('IN', "Inwards", "The foot rubber comes out towards the engine side")], default='OUT', update=u)
    # garra de seleção (peça): placa em forma de garra (gancho) no plano do braço, por cima da ponta do braço,
    # girando num pino; a boca da garra abraça um pino do trambulador
    f("sc_t", "Thickness", 0.0025)
    f("sc_pivot_r", "Claw Pin Radius", 0.0025)
    A["sc_key"] = BoolProperty(name="Bore with Keyway", default=False, update=u)
    f("sc_body_r", "Body Radius (at the pin)", 0.0, "0 = automatic")
    f("sc_reach", "Pin to Jaw Center", 0.0, "0 = automatic")
    f("sc_jaw_r", "Jaw Radius", 0.0, "Inner radius of the jaw (drum pin + clearance). 0 = automatic")
    f("sc_jaw_band", "Thickness Around the Jaw", 0.0, "0 = automatic")
    A["sc_jaw_dir"] = EnumProperty(name="Long Jaw", items=[('NEG', "−Y Side", ""), ('POS', "+Y Side", "")],
                                   default='NEG', update=u, description="On which side the long jaw (with the bent tip) sits")
    f("sc_upper_len", "Short Jaw", 0.0, "How far the short jaw extends past the jaw center. 0 = automatic")
    f("sc_lower_len", "Long Jaw", 0.0, "How far the long jaw extends past the jaw center. 0 = automatic")
    f("sc_tip_h", "Bent Tip Height", 0.0, "How much the tip of the long jaw rises. 0 = automatic")
    A["sc_custom"] = PointerProperty(name="Custom Mesh", type=bpy.types.Object, update=u,
                                     poll=lambda self, o: o.type == 'MESH' and o.mech.gen_kind != 'SHIFT_CLAW',
                                     description="Uses the mesh of this object instead of the add-on's claw. Object origin = claw pin; +X = towards the jaw (drum pin)")
    f("sc_lift", "Height Above the Arm", 0.0, "Space between the arm and the claw (where the spring sits). 0 = automatic")
    A["sc_springs"] = BoolProperty(name="Claw Return Spring", default=True, update=u,
                                   description="Spring coiled around the pin, between the arm and the claw: one leg on the arm tab and the other on the claw")
    f("sc_spring_r", "Spring Radius", 0.0, "0 = automatic")
    f("sc_spring_wire", "Wire Diameter", 0.0, "0 = automatic")
    A["sc_spring_turns"] = FloatProperty(name="Coils", default=2.5, min=0.5, max=10.0, update=u)
    A["sc_spring_gap"] = FloatProperty(name="Space Between Coils (× wire)", default=0.15, min=0.0, max=5.0,
                                       update=u, description="0 = touching coils")
    f("sc_spring_leg", "Leg 1 (to the arm)", 0.0, "0 = automatic")
    f("sc_spring_leg2", "Leg 2 (to the claw)", 0.0, "0 = automatic")
    A["sc_spring_ang"] = FloatProperty(name="Leg 1 Direction", default=math.pi, subtype='ANGLE', update=u,
                                       description="Where leg 1 points (180° = backwards, towards the shaft)")
    A["sc_spring_open"] = FloatProperty(name="Leg Spread", default=math.radians(90.0), min=math.radians(-300),
                                        max=math.radians(300), subtype='ANGLE', update=u,
                                        description="Angle between the two legs")
    # alavanca limitadora (deslizador da estrela)
    f("st_len", "Length (pivot to roller)", 0.028)
    f("st_w", "Width", 0.012)
    f("st_t", "Thickness", 0.003)
    f("st_boss_r", "Pivot Hub Radius", 0.008)
    f("st_hole_r", "Pivot Hole Radius", 0.004)
    f("st_roll_r", "Roller Radius", 0.0045)
    f("st_roll_w", "Roller Width", 0.006)
    A["st_tab"] = BoolProperty(name="Spring Tab", default=True, update=u)
    f("st_tab_len", "Tab Length", 0.012)
    A["st_tab_pos"] = FloatProperty(name="Tab Position", default=0.45, min=0.0, max=1.2, subtype='FACTOR',
                                    update=u, description="Along the arm (0 = at the pivot, 1 = at the roller)")
    A["st_tab_side"] = EnumProperty(name="Tab Side", items=[('NEG', "−Y Side", ""), ('POS', "+Y Side", "")],
                                    default='NEG', update=u)
    f("st_tab_hole_r", "Tab Hole", 0.0, "0 = automatic")
    A["st_mid_boss"] = BoolProperty(name="Bushing in the Middle", default=False, update=u,
                                    description="Rivet/bushing in the middle of the arm (as in many motorcycles)")
    f("st_mid_boss_r", "Bushing Radius", 0.0, "0 = automatic")
    A["st_mid_pos"] = FloatProperty(name="Bushing Position", default=0.5, min=0.1, max=0.9, subtype='FACTOR', update=u)
    A["st_taper"] = FloatProperty(name="Taper Towards the Roller", default=0.0, min=0.0, max=0.9, subtype='FACTOR',
                                  update=u, description="Thinner arm at the roller end")
    # mola: ganchos e ponto preso fora do eixo
    A["sp_hooks"] = BoolProperty(name="Hooks at the Ends", default=False, update=u,
                                 description="Extension spring with a hook at each end")
    f("sp_target_x", "Point on the Part (local X)", 0.0, min=-10.0)
    f("sp_target_y", "Point on the Part (local Y)", 0.0, min=-10.0)
    # ponta fixa da mola (onde a outra ponta fica presa)
    A["sp_anchor_on"] = BoolProperty(name="Position the Fixed End", default=False, update=_sp_anchor_toggle,
                                     description="Choose where the lower end of the spring is attached; the spring turns by itself to point at the moving end")
    A["sp_anchor"] = PointerProperty(name="Fixed End Attached To", type=bpy.types.Object, update=_sp_anchor_obj,
                                     description="Stationary part where the spring hooks (e.g. housing). Empty = world coordinates")
    for _ax in "xyz":
        A["sp_anchor_" + _ax] = FloatProperty(name="Fixed End " + _ax.upper(), default=0.0, subtype='DISTANCE',
                                              unit='LENGTH', precision=4, step=0.01, update=_sp_anchor_upd,
                                              description="Position of the fixed end (in the space of the chosen part, or of the world)")
    A["bal_hide_shaft"] = BoolProperty(name="No Shaft of Its Own", default=False, update=u,
                                       description="The shaft is another part (chosen in the engine panel)")
    A["bal_weights"] = IntProperty(name="Counterweights", default=1, min=1, max=4, update=u)
    f("bal_w_r", "Counterweight Radius", 0.035)
    A["bal_w_span"] = FloatProperty(name="Spread", default=160.0, min=20.0, max=330.0, update=u,
                                    description="Angle (degrees) covered by each counterweight", **PROP_CTX)
    f("bal_w_t", "Counterweight Thickness", 0.020)
    f("bal_w_gap", "Distance Between Counterweights", 0.060)
    f("bal_w_off", "Counterweight Position", 0.0, "Offset along the axis (0 = center)", min=-10.0)
    A["bal_phase"] = FloatProperty(name="Counterweight Angle", default=0.0, subtype='ANGLE', update=u)
    A["bal_teeth"] = IntProperty(name="Gear Teeth", default=0, min=0, max=300, update=u,
                                 description="0 = no gear")
    f("bal_module", "Module", 0.002, precision=4)
    f("bal_gear_w", "Gear Width", 0.012)
    f("bal_gear_pos", "Gear Position", -0.06, "Along the axis (0 = center)", min=-10.0)
    A["bal_gear_rot"] = FloatProperty(name="Teeth Rotation", default=0.0, subtype='ANGLE', update=u,
                                      description="Rotates only the gear (to align the teeth with the other one)")
    # trambulador (eixo de giro = Z local)
    f("dr_radius", "Drum Radius", 0.022)
    f("dr_length", "Drum Length", 0.080)
    A["dr_positions"] = IntProperty(name="Positions", default=6, min=2, max=8, update=u,
                                    description="Number of positions (gears + neutral)")
    A["dr_labels"] = StringProperty(name="Position Names", default="1,N,2,3,4,5", update=u,
                                    description="Separated by commas, in the order of the drum rotation")
    A["dr_neutral"] = IntProperty(name="Rest Position", default=1, min=0, max=7, update=u,
                                  description="Position in which the parts were assembled (usually neutral)", **PROP_CTX)
    A["dr_step"] = FloatProperty(name="Rotation per Position", default=math.radians(60.0), min=math.radians(5.0),
                                 max=math.radians(180.0), subtype='ANGLE', update=u)
    A["dr_dwell"] = FloatProperty(name="Straight Segment", default=0.35, min=0.0, max=0.9, update=u,
                                  description="Part of each step in which the groove stays straight (fork stationary)")
    f("dr_groove_w", "Track Groove Width", 0.006)
    f("dr_groove_d", "Track Groove Depth", 0.003)
    f("dr_shaft_r", "Ends Radius", 0.008)
    f("dr_shaft_len", "Ends Length", 0.015)
    A["dr_pins"] = BoolProperty(name="Shift Pins", default=True, update=u,
                                description="Pins at the end of the drum (where the pedal ratchet pushes)")
    f("dr_pin_r", "Pin Radius", 0.0025)
    f("dr_pin_len", "Pin Length", 0.006)
    f("dr_pin_circle", "Pin Circle Radius", 0.014)
    A["dr_command"] = BoolProperty(name="Drive by Position", default=True, update=_generic_update,
                                   description="The drum rotation comes from the 'Position' value (which can be animated)")
    A["dr_pos"] = FloatProperty(name="Position", default=1.0, min=0.0, max=7.0, update=_generic_update,
                                description="Drum position (0 = first in the list). Values between positions turn the drum midway through the shift. Animate with the I key")
    A["dr_drive"] = EnumProperty(name="Driven By", items=[
        ('POS', "Position (animated)", "Animate 'Position'; the pedal follows"),
        ('PEDAL', "Pedal (shift shaft)", "Animate the pedal of the shift shaft: each press shifts one gear up or down (ratchet), as in motorcycles")], default='POS', update=_generic_update)
    A["dr_pedal"] = PointerProperty(name="Shift Shaft", type=bpy.types.Object, update=_generic_update,
                                    poll=lambda self, o: o.mech.gen_kind == 'SHIFT_SHAFT')
    # estrela do seletor e rolamentos
    A["dr_star"] = BoolProperty(name="Shift Star", default=False, update=u,
                                description="Star at the end with one valley per position (where the detent lever roller settles) and pins for the claw")
    A["dr_star_side"] = EnumProperty(name="End", items=[('POS', "+Z End", ""), ('NEG', "−Z End", "")],
                                     default='POS', update=u, **PROP_CTX)
    f("dr_star_r", "Star Radius", 0.0, "0 = automatic")
    f("dr_star_t", "Star Thickness", 0.0, "0 = automatic")
    f("dr_star_depth", "Valley Depth", 0.0, "0 = automatic")
    f("dr_star_gap", "End Gap", 0.002, "Distance between the drum and the star", min=0.0)
    A["dr_star_pins"] = BoolProperty(name="Pins on the Star", default=True, update=u)
    f("dr_star_pin_circ", "Pin Circle Radius", 0.0, "0 = automatic")
    A["dr_star_shape"] = EnumProperty(name="Star Shape", items=[
        ('POINTED', "Points (star)", "Sharp points between the valleys, like a motorcycle shift star"),
        ('ROUND', "Round Top", "Cylindrical top with one notch per position")], default='POINTED', update=u)
    A["dr_star_vw"] = FloatProperty(name="Valley Width", default=0.5, min=0.1, max=1.0, subtype='FACTOR', update=u,
                                    description="Width of each valley relative to the pitch between positions")
    A["dr_star_tip"] = FloatProperty(name="Point (sharpness)", default=1.7, min=1.0, max=4.0, update=u,
                                     description="Star shape: 1 = straight flanks, higher = rounder valleys and thinner points")
    A["dr_star_n_depth"] = FloatProperty(name="Neutral Valley Depth", default=1.0, min=0.0, max=2.0,
                                         subtype='FACTOR', update=u,
                                         description="Neutral valley relative to the others (smaller = shallower neutral, easier to pass)")
    A["dr_star_n_width"] = FloatProperty(name="Neutral Valley Width", default=1.0, min=0.2, max=2.0,
                                         subtype='FACTOR', update=u)
    A["dr_star_holes"] = IntProperty(name="Holes", default=0, min=0, max=12, update=u, **PROP_CTX)
    f("dr_star_hole_r", "Hole Radius", 0.0, "0 = automatic")
    f("dr_star_hole_circ", "Hole Circle Radius", 0.0, "0 = automatic")
    f("dr_star_bore", "Center Hole (screw)", 0.0)
    A["dr_star_dowels"] = IntProperty(name="Guide Pins", default=0, min=0, max=6, update=u,
                                      description="Small pins that lock the star to the drum")
    A["dr_stop_dir"] = FloatProperty(name="Detent Direction", default=math.radians(90.0), subtype='ANGLE',
                                     update=u, description="On which side (around the drum) the detent lever roller sits")
    A["dr_bearing"] = EnumProperty(name="Bearings", items=[
        ('NONE', "Off", ""), ('NEG', "−Z End", ""), ('POS', "+Z End", ""), ('BOTH', "Both", "")],
        default='NONE', update=u, **PROP_CTX)
    f("dr_brg_r", "Bearing Outer Radius", 0.0, "0 = automatic")
    f("dr_brg_w", "Bearing Width", 0.0, "0 = automatic")
    f("dr_brg_off", "Bearing Position", 0.0, "Distance from the drum face to the bearing center (0 = automatic, at the end of the shaft)", min=-1.0)
    A["drum_tracks"] = CollectionProperty(type=MECH_DrumTrack)
    A["drum_active"] = IntProperty(default=0)
    # canal do garfo (na engrenagem deslizante)
    A["fg_on"] = BoolProperty(name="Fork Groove", default=False, update=u,
                              description="Groove around the gear where the claw of the shift fork fits")
    A["fg_mode"] = EnumProperty(name="Where", items=[
        ('TEETH', "In the Middle of the Teeth", "The groove cuts the teeth (sliding gear with dogs on both sides)"),
        ('COLLAR', "On a Side Collar", "A collar comes out of one face of the gear with the groove in it"),
    ], default='TEETH', update=u)
    f("fg_w", "Groove Width", 0.005)
    f("fg_r", "Groove Bottom Radius", 0.0, "0 = automatic (slightly below the base of the teeth or of the collar)")
    f("fg_pos", "Position", 0.0, "Groove offset along the axis (0 = middle of the teeth / collar)",
      min=-10.0)
    A["fg_side"] = EnumProperty(name="Collar Side", items=[('FRONT', "Front (+Z)", ""), ('BACK', "Back (−Z)", "")],
                                default='FRONT', update=u)
    f("fg_collar_r", "Collar Radius", 0.0, "0 = automatic")
    f("fg_collar_len", "Collar Length", 0.010)
    # garfo seletor (desliza ao longo do Z local = eixo da haste)
    A["fk_origin"] = EnumProperty(name="Fork Origin", items=[
        ('ROD', "At the Rod Axis", "Origin at the hub center (older forks)"),
        ('CLAW', "At the Claw Center", "Origin at the claw center: place the fork at the gear center, at the groove height"),
    ], default='ROD', update=_fork_origin_update,
        description="Where the object origin sits. Changing it keeps the fork in the same place")
    f("fk_rod_r", "Rod Radius (bore)", 0.006)
    f("fk_hub_r", "Hub Radius", 0.010)
    f("fk_hub_len", "Hub Length", 0.024)
    f("fk_dist", "Distance to the Gear", 0.045, "From the rod axis to the gear axis")
    f("fk_r_in", "Claw Inner Radius", 0.022)
    f("fk_r_out", "Claw Outer Radius", 0.029)
    f("fk_t", "Claw Thickness", 0.005, "Along the rod (fits into the gear groove)")
    A["fk_open"] = FloatProperty(name="Opening", default=math.radians(150.0), min=0.0, max=math.radians(300.0),
                                 subtype='ANGLE', update=u, description="Angle of the fork opening", **PROP_CTX)
    f("fk_arm_w", "Arm Width", 0.010)
    f("fk_arm_wb", "Width at the Base (hub)", 0.0, "Arm width where it leaves the hub. 0 = use the arm width")
    f("fk_arm_wt", "Width at the Claw", 0.0, "Arm width where it meets the claw. 0 = 1.3 × the arm width")
    f("fk_arm_t", "Arm Thickness", 0.006)
    f("fk_z", "Claw Offset", 0.0, "Claw off the hub center, along the rod", min=-10.0)
    A["fk_open_dir"] = FloatProperty(name="Opening Direction", default=0.0, subtype='ANGLE', update=u,
                                     description="Where the claw opening faces, around the gear (0 = away from the rod). Turn it towards the gear that meshes with this one, so it does not hit its teeth")
    A["fk_pads"] = BoolProperty(name="Pads at the Tips", default=True, update=u,
                                description="Pad at the claw tips (where it touches the gear)")
    f("fk_pin_r", "Guide Pin Radius", 0.003)
    f("fk_pin_len", "Guide Pin Length", 0.012)
    A["fk_pin_angle"] = FloatProperty(name="Guide Pin Direction", default=math.pi, subtype='ANGLE', update=u,
                                      description="Around the rod (0 = towards the gear)")


_add_powertrain_props()

_add_body_side("bf", "front")
_add_body_side("bk", "back")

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
