import math

import bpy

from . import loops, solver
from . import generate
from .operators_engine import engine_root
from .operators_loops import status_bad

# começo dos textos de estado do solver (guardados em inglês ou já traduzidos)
OUT_OF_MESH = ("Out of mesh", "Desengatado")


def status_is_problem(status):
    return status.startswith(("Error", "Warning", "Stuck", "Erro", "Aviso", "Travado"))


TYPE_LABEL = {
    'GEAR': "Meshing", 'GEAR_INTERNAL': "Int. Gear", 'COAXIAL': "Same Axis",
    'BELT': "Belt", 'RACK': "Rack", 'WORM': "Worm", 'RATIO': "Ratio",
    'CRANK': "Crank-slider", 'CONTACT': "Contact", 'ATTACH': "Attached", 'BEARING': "Bearing",
    'DOG': "Dogs", 'SHIFT_SHAFT': "Pedal", 'CAM': "Cam", 'ROCKER': "Rocker Arm", 'DETENT': "Detent", 'SHIFT_DRUM': "Shift Drum", 'FORK_SLIDE': "Fork",
}


from . import generate
from .operators_engine import engine_root
from .i18n import tr


def selection_scope(context):
    """Objetos cujas conexões aparecem: os selecionados e as partes do mesmo rolamento/motor."""
    from .operators_engine import bearing_root, ENGINE_TAG
    scope = set()
    for o in context.selected_objects:
        scope.add(o)
        r = bearing_root(o)
        if r is not None:
            scope.add(r)
            scope.update(r.children)
        if o.mech_engine.is_engine:
            scope.update(x for x in context.scene.objects if x.get(ENGINE_TAG) == o.name)
    return scope


def link_in_scope(l, scope):
    return any(x is not None and x in scope
               for x in (l.source, l.target, l.rod, l.pin_object, l.wrist_object, l.bearing_outer))


class MECH_UL_links(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        if context.scene.mech.links_show_all:
            flags = [self.bitflag_filter_item] * len(items)
        else:
            scope = selection_scope(context)
            flags = [self.bitflag_filter_item if link_in_scope(l, scope) else 0 for l in items]
        return flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        s = item.source.name if item.source else "?"
        t = item.target.name if item.target else "?"
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        row.label(text="%s → %s" % (s, t))
        row.label(text=TYPE_LABEL.get(item.link_type, item.link_type))


class MECH_PT_base:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Mechanics"


def _obj(context):
    return context.active_object


def _gear(context):
    o = context.active_object
    return o is not None and o.mech.role == 'GEAR'


def _gen(context):
    o = context.active_object
    return o is not None and generate.is_generated(o)


# ================================================================ Simulação

class MECH_PT_sim(MECH_PT_base, bpy.types.Panel):
    bl_label = "Simulation"

    def draw(self, context):
        s = context.scene.mech
        col = self.layout.column()
        row = col.row()
        row.scale_y = 1.4
        row.prop(s, "enabled", toggle=True, icon='PAUSE' if s.enabled else 'PLAY',
                 text="Live Simulation: ON" if s.enabled else "Live Simulation: OFF")
        if s.auto_paused and not s.enabled:
            box = col.box()
            box.label(text="Paused for editing.", icon='PAUSE')
            box.label(text="Press Play (spacebar) to continue.")
        row = col.row(align=True)
        row.operator("mech.refresh", icon='FILE_REFRESH')
        row.operator("mech.restore_rest", icon='LOOP_BACK')
        row = col.row(align=True)
        row.operator("mech.capture_rest", text="Store Rest (selected)", icon='PINNED').selected_only = True
        row.operator("mech.capture_rest", text="(all)").selected_only = False
        sg = solver.strobe_suggestion(context.scene) if s.enabled else None
        if sg:
            box = col.box()
            box.alert = True
            box.label(text=tr("Too fast for %d frames/s:") % round(context.scene.render.fps
                      / (context.scene.render.fps_base or 1.0)), icon='ERROR')
            box.label(text=tr("%s rotates %.1f° per frame (teeth every %.1f°)") % sg[:3])
            box.label(text="On screen the teeth seem to rotate backwards.")
            r = box.row(align=True)
            r.prop(s, "time_scale")
            op = r.operator("mech.set_time_scale", text="Adjust")
            op.value = max(0.001, round(sg[3], 3))
        elif s.time_scale != 1.0:
            col.prop(s, "time_scale")
        col.label(text="Add parts: Shift+A > Mechanics", icon='ADD')


class MECH_PT_sim_opts(MECH_PT_base, bpy.types.Panel):
    bl_label = "Options"
    bl_parent_id = "MECH_PT_sim"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        s = context.scene.mech
        col = self.layout.column()
        col.prop(s, "auto_pause")
        col.prop(s, "auto_gears")
        col.prop(s, "time_scale")
        col.prop(s, "substeps")
        col.prop(s, "precision")
        col.prop(s, "max_resim")
        col.operator("mech.fix_old_meshes", icon='FILE_REFRESH')


class MECH_PT_sim_bake(MECH_PT_base, bpy.types.Panel):
    bl_label = "Bake"
    bl_parent_id = "MECH_PT_sim"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        row = self.layout.row(align=True)
        row.operator("mech.bake", icon='REC')
        row.operator("mech.clear_bake", icon='TRASH')

        keyed = [o.name for o in solver.mech_objects(context.scene) if solver._has_transform_anim(o)]
        if keyed and context.scene.mech.enabled:
            box = self.layout.box()
            box.label(text="Parts with keyframes override the simulation:", icon='ERROR')
            box.label(text=", ".join(keyed[:4]) + ("..." if len(keyed) > 4 else ""))


# ================================================================ Peça ativa

class MECH_PT_object(MECH_PT_base, bpy.types.Panel):
    bl_label = "Active Part"

    @classmethod
    def poll(cls, context):
        return context.active_object is not None

    def draw_header_preset(self, context):
        row = self.layout.row(align=True)
        row.menu("MECH_MT_piece_presets", text="", icon='PRESET')
        row.operator("mech.piece_preset_save", text="", icon='ADD')

    def draw(self, context):
        obj = context.active_object
        m = obj.mech
        layout = self.layout
        layout.label(text=obj.name, icon='OBJECT_DATA')
        if loops.is_loop(obj):
            layout.label(text="Chain" if m.loop_kind == 'CHAIN' else "Belt", icon='LINKED')
            layout.label(text="Moves by itself with the wheels (see below)", icon='INFO')
            return
        layout.prop(m, "role")
        if obj.get("mech_gen_error"):
            box = layout.box()
            box.alert = True
            box.label(text="Mesh not updated:", icon='ERROR')
            for chunk in _wrap(obj["mech_gen_error"], 46):
                box.label(text=chunk)
        if len(context.selected_objects) > 1:
            layout.operator("mech.copy_to_selected", icon='COPYDOWN')
        if m.role == 'NONE':
            layout.label(text="Choose a type for the part to take part.", icon='INFO')
        elif m.role == 'FIXED':
            layout.label(text="Fixed part: always stays at the rest position.", icon='LOCKED')
        elif m.role == 'ROD':
            layout.label(text="Use it as the 'Connecting Rod' in a Crank-slider connection.", icon='INFO')
        v = solver.get_value(context.scene, obj)
        kind = solver.dof_kind(obj)
        if v is not None and kind is not None:
            unit = tr("degrees") if kind == 'ROT' else tr("units")
            layout.label(text=tr("Current position: %.3f %s") % (solver.internal_to_user(obj, v), unit))


def _wrap(text, n):
    words, line, out = str(text).split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > n:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        out.append(line)
    return out


class _Sub(MECH_PT_base):
    bl_parent_id = "MECH_PT_object"


class MECH_PT_obj_motion(_Sub, bpy.types.Panel):
    bl_label = "Motion"

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and not loops.is_loop(context.active_object)

    def draw(self, context):
        m = context.active_object.mech
        kind = solver.dof_kind(context.active_object)
        layout = self.layout
        if kind is not None:
            layout.label(text=tr("Can only %s on:") % (tr("rotate") if kind == 'ROT' else tr("slide")),
                         icon='CON_ROTLIMIT' if kind == 'ROT' else 'CON_LOCLIMIT')
            layout.row().prop(m, "axis", expand=True)
            layout.row().prop(m, "axis_space", expand=True)
        _restrict_buttons(layout)


class MECH_PT_obj_mesh(_Sub, bpy.types.Panel):
    bl_label = "Mesh"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def draw(self, context):
        obj = context.active_object
        m = obj.mech
        layout = self.layout
        layout.template_ID(obj, "data")
        if generate.is_generated(obj):
            layout.label(text="Generated by the add-on: changes with the values", icon='CHECKMARK')
        elif m.role in {'GEAR', 'RACK', 'ROTOR', 'FIXED'}:
            layout.label(text="Custom mesh (values do not change the shape)", icon='INFO')
            layout.operator("mech.generate_mesh", icon='FILE_REFRESH')
        row = layout.row(align=True)
        row.prop(m, "pending_mesh", text="Replace With")
        row.operator("mech.import_mesh", text="", icon='IMPORT')
        if m.pending_mesh is not None:
            box = layout.box()
            box.label(text="Preview in orange", icon='HIDE_OFF')
            box.prop(m, "pending_scale")
            box.prop(m, "pending_center")
            box.prop(m, "pending_rotate", text="Rotate", text_ctxt="Mechanics")
            r = box.row(align=True)
            r.scale_y = 1.3
            r.operator("mech.apply_pending", icon='CHECKMARK')
            r.operator("mech.cancel_pending", icon='X')


class MECH_PT_obj_teeth(_Sub, bpy.types.Panel):
    bl_label = "Teeth"

    @classmethod
    def poll(cls, context):
        return _gear(context)

    def draw(self, context):
        m = context.active_object.mech
        layout = self.layout
        layout.row().prop(m, "tooth_mode", expand=True)
        layout.row().prop(m, "dim_mode", expand=True)
        col = layout.column(align=True)
        col.prop(m, "teeth", text="Internal Teeth" if m.internal else "Teeth")
        if m.dim_mode == 'DIRECT':
            col.prop(m, "d_radius")
            col.prop(m, "thickness", text="Width")
            col.prop(m, "d_addendum")
            col.prop(m, "d_dedendum")
        else:
            col.prop(m, "module")
            col.prop(m, "thickness", text="Face Width")
        if m.internal:
            col.prop(m, "gen_rim", text="Base")
        elif not m.body_on:
            col.prop(m, "gen_base", text="Base")
        if not m.internal:
            col.prop(m, "shift")
        if m.dim_mode == 'DIRECT':
            layout.label(text=tr("Module: %.4g") % m.module)
        r = solver.pitch_radius(context.active_object)
        layout.label(text=tr("Pitch radius: %.4g   Diameter: %.4g") % (r, 2 * r))
        if not generate.is_generated(context.active_object):
            layout.label(text="Custom mesh: the values only affect the motion", icon='INFO')


def draw_inner_teeth(layout, m):
    """Dentes internos (painel da peça e painel 'Adicionar')."""
    col = layout.column()
    col.active = m.both_teeth if hasattr(m, "rest_valid") else True
    col.row().prop(m, "inner_profile", expand=True)
    col.prop(m, "inner_teeth", text="Slots" if m.inner_profile == 'STRAIGHT' else "Internal Teeth")
    c = col.column(align=True)
    if m.dim_mode == 'DIRECT':
        c.prop(m, "di_radius")
        c.prop(m, "di_addendum", text="Addendum (tooth inwards)" if m.inner_profile == 'STRAIGHT' else "Addendum")
        c.prop(m, "di_dedendum", text="Dedendum (slot bottom)" if m.inner_profile == 'STRAIGHT' else "Dedendum")
    else:
        c.prop(m, "inner_module")
        c.prop(m, "inner_head")
        c.prop(m, "inner_clearance")
    if m.inner_profile == 'STRAIGHT':
        col.prop(m, "inner_slot")
        im = m.inner_module if m.inner_module > 0 else m.module
        rpi = m.inner_teeth * im / 2.0
        col.label(text=tr("Bore at %.4g, slots up to %.4g") % (
            max(rpi - im * (1 + m.inner_head), 0.0), rpi + im * (1 + m.inner_clearance)))
    else:
        col.prop(m, "inner_pressure")
        col.prop(m, "inner_backlash")
    col.prop(m, "inner_angle")


class MECH_PT_obj_inner(_Sub, bpy.types.Panel):
    bl_label = "Internal Teeth"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return _gear(context) and not context.active_object.mech.internal

    def draw_header(self, context):
        self.layout.prop(context.active_object.mech, "both_teeth", text="")

    def draw(self, context):
        m = context.active_object.mech
        draw_inner_teeth(self.layout, m)


class MECH_PT_obj_profile(_Sub, bpy.types.Panel):
    bl_label = "Tooth Profile"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.role in {'GEAR', 'RACK'} and generate.is_generated(o)

    def draw(self, context):
        m = context.active_object.mech
        col = self.layout.column()
        keys = ("gen_pressure", "gen_backlash", "gen_clearance", "gen_head")
        if m.role == 'GEAR':
            keys += ("gen_undercut", "gen_samples")
        for p in keys:
            col.prop(m, p)


class MECH_PT_obj_bore(_Sub, bpy.types.Panel):
    bl_label = "Bore"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return _gear(context) and generate.is_generated(o) and not o.mech.internal and not o.mech.both_teeth

    def draw(self, context):
        m = context.active_object.mech
        col = self.layout.column()
        col.prop(m, "gen_bore_type", text="")
        if m.gen_bore_type != 'NONE':
            col.prop(m, "gen_bore")
            if m.gen_bore_type in {'D_FLAT', 'KEYWAY', 'CROSS'}:
                col.prop(m, "gen_bore_param")


class MECH_PT_obj_body(_Sub, bpy.types.Panel):
    bl_label = "Body (rim, web, hub...)"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return _gear(context) and _gen(context) and not o.mech.internal

    def draw_header(self, context):
        self.layout.prop(context.active_object.mech, "body_on", text="")

    def draw(self, context):
        m = context.active_object.mech
        layout = self.layout
        layout.active = m.body_on
        layout.prop(m, "body_mirror")
        layout.prop(m, "body_open")
        if m.body_open and m.rib_count < 1:
            layout.label(text="Without ribs the rim is left loose", icon='ERROR')
        col = layout.column(align=True)
        col.label(text="Ribs and lightening holes (go through the web):")
        col.prop(m, "rib_count")
        col.prop(m, "rib_width")
        col.prop(m, "hole_count")
        col.prop(m, "hole_shape", text="")
        if m.hole_shape == 'WINDOW':
            col.prop(m, "hole_spoke_w")
            col.prop(m, "hole_corner")
            col.prop(m, "hole_angle")
        else:
            col.prop(m, "hole_radius")
            col.prop(m, "hole_pos")
        layout.label(text="Side dogs and slots sit on top of the hub", icon='INFO')


def draw_body_side(layout, data, prefix):
    """Medidas de uma face do corpo (usado no painel da peça e no painel de adicionar)."""
    col = layout.column(align=True)
    col.label(text="Rim and recess:")
    col.prop(data, prefix + "_rim")
    col.prop(data, prefix + "_pocket")
    col = layout.column(align=True)
    col.label(text="Hub and step:")
    col.prop(data, prefix + "_hub_r")
    col.prop(data, prefix + "_hub_len")
    sub = col.column(align=True)
    sub.active = getattr(data, prefix + "_hub_r") > 0
    sub.prop(data, prefix + "_step_r")
    sub.prop(data, prefix + "_step_len")
    if getattr(data, prefix + "_hub_r") > 0 and getattr(data, prefix + "_step_r") > getattr(data, prefix + "_hub_r"):
        col.label(text="Step wider than the hub (flange)", icon='INFO')
    col = layout.column(align=True)
    col.active = getattr(data, prefix + "_hub_r") > 0
    col.label(text="Teeth / notches on the edge:")
    col.row(align=True).prop(data, prefix + "_lug_on", expand=True)
    col.row(align=True).prop(data, prefix + "_lug_mode", expand=True)
    col.prop(data, prefix + "_lug_count")
    sub = col.column(align=True)
    sub.active = getattr(data, prefix + "_lug_count") > 0
    for q in ("lug_h", "lug_w", "lug_len", "lug_angle"):
        sub.prop(data, prefix + "_" + q)


class _BodySide(MECH_PT_base):
    bl_parent_id = "MECH_PT_obj_body"
    bl_options = {'DEFAULT_CLOSED'}
    prefix = "bf"

    def draw(self, context):
        m = context.active_object.mech
        layout = self.layout
        layout.active = m.body_on
        if self.prefix == "bk" and m.body_mirror:
            layout.label(text="Same as the front (disable 'Back Same as Front')", icon='MOD_MIRROR')
            return
        draw_body_side(layout, m, self.prefix)


class MECH_PT_obj_body_front(_BodySide, bpy.types.Panel):
    bl_label = "Front Face (+Z)"
    prefix = "bf"


class MECH_PT_obj_body_back(_BodySide, bpy.types.Panel):
    bl_label = "Back Face (−Z)"
    prefix = "bk"


def draw_section(col, sec):
    """Campos de uma seção do eixo (painel da peça e painel 'Adicionar')."""
    col.prop(sec, "kind", text="")
    k = sec.kind
    c = col.column(align=True)
    c.prop(sec, "length")
    if k == 'GEAR':
        col.row().prop(sec, "g_dim_mode", expand=True)
        c = col.column(align=True)
        c.prop(sec, "teeth")
        if sec.g_dim_mode == 'DIRECT':
            c.prop(sec, "g_radius")
            c.prop(sec, "g_addendum")
            c.prop(sec, "g_dedendum")
            col.label(text=tr("Module: %.4g") % sec.module)
        else:
            c.prop(sec, "module")
            c.prop(sec, "g_head")
            c.prop(sec, "g_clearance")
        rp = (sec.teeth / 2.0 + sec.g_shift) * sec.module
        col.label(text=tr("Pitch radius %.4g · tip %.4g · base %.4g") % (
            rp, rp + sec.module * (1 + sec.g_head), rp - sec.module * (1 + sec.g_clearance)))
        c = col.column(align=True)
        c.label(text="Tooth profile:")
        c.prop(sec, "pressure")
        c.prop(sec, "g_backlash")
        c.prop(sec, "g_shift")
        c.prop(sec, "g_undercut")
        c.prop(sec, "g_samples")
        c = col.column(align=True)
        c.label(text="Helix and cone:")
        c.prop(sec, "skew")
        c.prop(sec, "g_cone")
        col.label(text="Meshes by itself with touching gears", icon='INFO')
    else:
        c.prop(sec, "radius", text="Radius (outer)" if k == 'THREAD' else "Radius")
        if k == 'CONE':
            c.prop(sec, "radius_end")
        if k == 'SPLINE':
            c.prop(sec, "count")
            c.prop(sec, "depth")
        if k == 'FLAT':
            c.prop(sec, "depth")
        if k in {'GROOVE', 'RING'}:
            c = col.column(align=True)
            c.label(text="Groove:" if k == 'GROOVE' else "Groove and ring:")
            if k == 'GROOVE':
                c.row().prop(sec, "groove_shape", expand=True)
            c.prop(sec, "width")
            c.prop(sec, "depth")
            c.prop(sec, "position")
            if k == 'RING':
                c.prop(sec, "radius_end", text="Ring Outer Radius")
        if k == 'THREAD':
            c.prop(sec, "pitch")
            c.prop(sec, "depth")
            c.prop(sec, "left")
        if k == 'KEYWAY':
            c.prop(sec, "width")
            c.prop(sec, "depth")
    c = col.column(align=True)
    c.label(text="Edges:")
    for e in ("edge_start", "edge_end"):
        row = c.row(align=True)
        row.prop(sec, e, text="Start" if e == "edge_start" else "Finish")
        sub = row.row(align=True)
        sub.active = getattr(sec, e) != 'NONE'
        sub.prop(sec, e + "_size", text="")


class MECH_PT_obj_sections(_Sub, bpy.types.Panel):
    bl_label = "Shaft Sections"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.role in {'ROTOR', 'FIXED'} and (
            o.mech.gen_kind == 'SHAFT' or len(o.mech.shaft_sections))

    def draw(self, context):
        o = context.active_object
        m = o.mech
        layout = self.layout
        row = layout.row()
        row.template_list("MECH_UL_sections", "", m, "shaft_sections", m, "shaft_active", rows=4)
        col = row.column(align=True)
        col.operator_menu_enum("mech.section_add", "kind", text="", icon='ADD')
        col.operator("mech.section_remove", text="", icon='REMOVE')
        col.separator()
        col.operator("mech.section_duplicate", text="", icon='DUPLICATE')
        col.separator()
        col.operator("mech.section_move", text="", icon='TRIA_UP').direction = -1
        col.operator("mech.section_move", text="", icon='TRIA_DOWN').direction = 1
        if not len(m.shaft_sections):
            layout.label(text="Simple shaft. Use + to split it into sections", icon='INFO')
            return
        if not (0 <= m.shaft_active < len(m.shaft_sections)):
            return
        sec = m.shaft_sections[m.shaft_active]
        draw_section(layout.box().column(), sec)
        layout.prop(m, "shaft_bore")
        layout.label(text=tr("Total length: %.4g") % m.thickness)


class MECH_PT_obj_shape(_Sub, bpy.types.Panel):
    bl_label = "Helix, Cone and Crown"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return _gear(context) and _gen(context)

    def draw(self, context):
        m = context.active_object.mech
        col = self.layout.column()
        col.prop(m, "gen_skew")
        col.prop(m, "gen_cone")
        col.prop(m, "gen_crown")


class _SideBase(_Sub):
    bl_options = {'DEFAULT_CLOSED'}
    prefix = "sf"

    @classmethod
    def poll(cls, context):
        return _gear(context) and _gen(context)

    def draw_header(self, context):
        self.layout.prop(context.active_object.mech, self.prefix + "_on", text="")

    def draw(self, context):
        m = context.active_object.mech
        p = self.prefix
        col = self.layout.column()
        col.active = getattr(m, p + "_on")
        col.prop(m, p + "_mode", text="")
        for q in ("count", "height", "width", "r_in", "r_out"):
            col.prop(m, p + "_" + q)
        col.label(text="The mating part needs the same count and radii", icon='INFO')


class MECH_PT_obj_side_front(_SideBase, bpy.types.Panel):
    bl_label = "Front Side"
    prefix = "sf"


class MECH_PT_obj_side_back(_SideBase, bpy.types.Panel):
    bl_label = "Back Side"
    prefix = "sb"


class MECH_PT_obj_fork_groove(_Sub, bpy.types.Panel):
    bl_label = "Fork Groove"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return _gear(context) and _gen(context) and not context.active_object.mech.internal

    def draw_header(self, context):
        self.layout.prop(context.active_object.mech, "fg_on", text="")

    def draw(self, context):
        from . import shift
        m = context.active_object.mech
        layout = self.layout
        layout.active = m.fg_on
        layout.prop(m, "fg_mode", expand=True)
        col = layout.column(align=True)
        col.prop(m, "fg_w")
        row = col.row(align=True)
        row.prop(m, "fg_r")
        if m.fg_r == 0.0:
            row.label(text="auto")
        col.prop(m, "fg_pos")
        if m.fg_mode == 'COLLAR':
            layout.prop(m, "fg_side", expand=True)
            col = layout.column(align=True)
            row = col.row(align=True)
            row.prop(m, "fg_collar_r")
            if m.fg_collar_r == 0.0:
                row.label(text="auto")
            col.prop(m, "fg_collar_len")
        g = shift.groove_geometry(m)
        layout.label(text=tr("Bottom at %.4g, edge at %.4g, width %.4g") % (g['r_bottom'], g['r_top'], g['w']),
                     icon='INFO')
        layout.label(text="'Set Up Gear Shifting' fits the fork here")


class MECH_PT_obj_rack(_Sub, bpy.types.Panel):
    bl_label = "Rack"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.role == 'RACK'

    def draw(self, context):
        o = context.active_object
        m = o.mech
        col = self.layout.column()
        if generate.is_generated(o):
            col.prop(m, "teeth")
        col.prop(m, "module")
        col.prop(m, "thickness", text="Face Width")
        if generate.is_generated(o):
            col.prop(m, "gen_height")
            col.label(text=tr("Useful length: %.4g") % m.rack_length)
        else:
            col.prop(m, "rack_length")


class MECH_PT_obj_size(_Sub, bpy.types.Panel):
    bl_label = "Dimensions"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.role in {'ROTOR', 'FIXED'} and not len(o.mech.shaft_sections) \
            and o.mech.gen_kind not in {'SPROCKET', 'PULLEY', 'CLUTCH_HUB', 'BASKET'}

    def draw(self, context):
        m = context.active_object.mech
        col = self.layout.column()
        col.prop(m, "radius")
        col.prop(m, "thickness", text="Length / Width")


class MECH_PT_obj_limits(_Sub, bpy.types.Panel):
    bl_label = "Limit Travel"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return solver.dof_kind(context.active_object) is not None

    def draw_header(self, context):
        self.layout.prop(context.active_object.mech, "use_limits", text="")

    def draw(self, context):
        o = context.active_object
        m = o.mech
        col = self.layout.column()
        col.active = m.use_limits
        row = col.row(align=True)
        row.prop(m, "limit_min")
        row.prop(m, "limit_max")
        col.label(text=tr("In ") + (tr("degrees") if solver.dof_kind(o) == 'ROT' else tr("units")))


class MECH_PT_obj_motor(_Sub, bpy.types.Panel):
    bl_label = "Motor (moves by itself)"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return solver.dof_kind(context.active_object) is not None

    def draw_header(self, context):
        self.layout.prop(context.active_object.mech, "is_motor", text="")

    def draw(self, context):
        o = context.active_object
        m = o.mech
        kind = solver.dof_kind(o)
        unit = tr("degrees") if kind == 'ROT' else tr("units")
        col = self.layout.column()
        col.active = m.is_motor
        col.prop(m, "motor_mode")
        if m.motor_mode == 'CONSTANT':
            col.prop(m, "speed", text="Speed (RPM)" if kind == 'ROT' else "Speed (units/s)")
            col.prop(m, "phase", text=tr("Start (%s)") % unit)
        elif m.motor_mode == 'OSCILLATE':
            col.prop(m, "amplitude", text=tr("Amplitude (%s)") % unit)
            col.prop(m, "frequency")
            col.prop(m, "phase", text=tr("Center (%s)") % unit)
        elif m.motor_mode == 'DRAG':
            col.label(text=tr("Use %s: it only moves on the %s axis") % ("R" if kind == 'ROT' else "G", m.axis),
                      icon='MOUSE_LMB_DRAG')
        else:
            col.prop(m, "drive_value", text=tr("Position (%s)") % unit)
            col.label(text="Hover and press I to add a keyframe", icon='KEYFRAME')


class MECH_PT_obj_auto(_Sub, bpy.types.Panel):
    bl_label = "Meshed With"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and context.scene.mech.auto_gears and (
            o.mech.role in {'GEAR', 'RACK'} or any(sec.kind == 'GEAR' for sec in o.mech.shaft_sections))

    def draw(self, context):
        _auto_status(self.layout, context, context.active_object)


# ================================================================ Montar

class MECH_PT_obj_loop(_Sub, bpy.types.Panel):
    bl_label = "Chain / Belt"

    @classmethod
    def poll(cls, context):
        return loops.is_loop(context.active_object)

    def draw(self, context):
        o = context.active_object
        m = o.mech
        layout = self.layout
        layout.row().prop(m, "loop_kind", expand=True)
        st = m.loop_status
        if st:
            box = layout.box()
            bad = status_bad(st)
            box.alert = bad
            for chunk in _wrap(st, 44):
                box.label(text=chunk, icon='ERROR' if bad else 'NONE')
        layout.label(text="Wheels, in path order:")
        row = layout.row()
        row.template_list("MECH_UL_loop_wheels", "", m, "loop_wheels", m, "loop_active", rows=3)
        col = row.column(align=True)
        col.operator("mech.loop_wheel_add", text="", icon='ADD')
        col.operator("mech.loop_wheel_remove", text="", icon='REMOVE')
        col.separator()
        col.operator("mech.loop_wheel_move", text="", icon='TRIA_UP').direction = -1
        col.operator("mech.loop_wheel_move", text="", icon='TRIA_DOWN').direction = 1
        col.separator()
        col.operator("mech.loop_reorder", text="", icon='SORTSIZE')
        if 0 <= m.loop_active < len(m.loop_wheels):
            lw = m.loop_wheels[m.loop_active]
            box = layout.box()
            box.prop(lw, "inside")
            box.prop(lw, "radius")
        layout.operator("mech.loop_link_selected", icon='LINKED')
        layout.label(text="Select the parts and, last, the chain/belt", icon='INFO')
        layout.label(text="The 1st wheel is the reference; the motor can be any of them")
        if len([lw for lw in m.loop_wheels if lw.obj]) < 2:
            box = layout.box()
            box.label(text="Loose (no wheels)")
            c = box.column(align=True)
            c.prop(m, "loop_free_len")
            c.prop(m, "loop_free_r")
            c.prop(m, "loop_free_move")
        col = layout.column(align=True)
        if m.loop_kind == 'CHAIN':
            col.prop(m, "ch_preset")
            col.prop(m, "ch_style")
            col.prop(m, "ch_pitch")
            col.prop(m, "ch_roller")
            col.prop(m, "ch_width")
            col = layout.column(align=True)
            col.label(text="Plates and Pin")
            col.prop(m, "ch_plate_h")
            col.prop(m, "ch_outer_h")
            col.prop(m, "ch_plate_t")
            col.prop(m, "ch_waist", slider=True)
            col.prop(m, "ch_pin_ext")
            col.prop(m, "ch_even")
        else:
            col.prop(m, "bt_profile")
            col.prop(m, "bt_width")
            col.prop(m, "bt_thick")
            if m.bt_profile == 'TIMING':
                col.prop(m, "bt_pitch")
                col.prop(m, "bt_tooth_h")
            if m.bt_profile == 'POLY_V':
                col.prop(m, "bt_ribs")
        layout.prop(m, "loop_offset")
        layout.operator("mech.loop_refresh", icon='FILE_REFRESH')


CLUTCH_FIELDS = {
    'FRICTION': [("Disc", ["r_in", "r_out", "@thickness"]),
                 ("Tabs (fit into the basket slots)", ["tab_count", "tab_w", "tab_h"]),
                 ("Friction Material", ["pad_in", "pad_ratio", "groove_count", "groove_w"])],
    'SEPARATOR': [("Disc", ["r_in", "r_out", "@thickness"]),
                  ("Internal Teeth (fit into the hub splines)", ["spl_count", "spl_w", "spl_h"])],
    'CLUTCH_HUB': [("Drum", ["r_out", "depth", "wall", "base"]),
                   ("Outer Splines (for the steel plates)", ["tab_count", "tab_w", "tab_h"]),
                   ("Center and Bore", ["boss_r", "bore_r", "spl_count", "spl_w", "spl_h"]),
                   ("Spring Posts", ["post_count", "post_pos", "post_r", "post_h", "post_hole"]),
                   ("Flange (large disc at one end)", ["hf_r", "hf_t", "hf_side", "hf_recess_r", "hf_recess_d",
                                                         "hf_holes", "hf_hole_r", "hf_hole_pos"])],
    'BASKET': [("Clutch Basket", ["r_in", "wall", "depth", "base", "base_r", "bore_r"]),
               ("Slots (for the plate tabs)", ["tab_count", "tab_w", "slot_d"]),
               ("#gear", "gear"),
               ("Riveted Plate (behind the gear)", ["?dplate_on", "dplate_r", "dplate_lobes", "dplate_t",
                                                            "rivets", "rivet_r", "rivet_pos", "rivets_inside"]),
               ("#gear", "gear2"),
               ("Center Bushing", ["sleeve_r", "sleeve_len"])],
    'PRESSURE': [("Pressure Plate", ["r_out", "@thickness", "center_type", "r_in"]),
                 ("Shape (slope and elevation)", ["p_dish", "p_rim", "p_slope"]),
                 ("Spring Cups", ["p_cup_dir", "post_count", "post_pos", "post_r", "post_h", "p_cup_wall",
                                      "p_cup_hole"]),
                 ("Edge Ribs", ["p_ribs", "p_rib_h", "p_rib_w", "p_rib_len"]),
                 ("Lightening Holes", ["p_holes", "p_hole_r", "p_hole_pos"])],
}
# engrenagens, placa e bucha da campana (usado no painel 'Adicionar' da embreagem completa)
CLUTCH_FIELDS['_BACK'] = [f for f in CLUTCH_FIELDS['BASKET']
                          if f[0] == "#gear" or f[1][0] == "?dplate_on" or f[0] == "Center Bushing"]

CLUTCH_LABELS = {
    ('CLUTCH_HUB', 'r_out'): "Radius (spline tips)", ('CLUTCH_HUB', 'depth'): "Length",
    ('CLUTCH_HUB', 'wall'): "Drum Wall (0 = solid)", ('CLUTCH_HUB', 'base'): "Floor (inside the drum)",
    ('CLUTCH_HUB', 'tab_count'): "Splines", ('CLUTCH_HUB', 'spl_count'): "Bore Splines",
    ('BASKET', 'r_in'): "Inner Radius", ('BASKET', 'tab_count'): "Slots", ('BASKET', 'tab_w'): "Slot Width",
    ('BASKET', 'depth'): "Wall Height", ('SEPARATOR', 'r_in'): "Radius (tooth tips)",
    ('SEPARATOR', 'spl_count'): "Teeth", ('FRICTION', 'tab_count'): "Tabs",
    ('PRESSURE', 'post_h'): "Cup Height", ('PRESSURE', 'post_r'): "Cup Radius (hole)",
    ('PRESSURE', 'post_count'): "Cups", ('PRESSURE', 'post_pos'): "Cup Position",
    ('PRESSURE', 'r_in'): "Center Opening Radius",
}


def _draw_gear_block(layout, data, g, prefix="cl_"):
    box = layout.box()
    head = box.row()
    head.prop(data, prefix + g + "_on")
    if not getattr(data, prefix + g + "_on"):
        return
    col = box.column()
    if hasattr(data, prefix + g + "_radius"):
        col.row().prop(data, prefix + g + "_dim", expand=True)
    c = col.column(align=True)
    c.prop(data, prefix + g + "_teeth")
    if getattr(data, prefix + g + "_dim") == 'DIRECT' and hasattr(data, prefix + g + "_radius"):
        c.prop(data, prefix + g + "_radius")
        c.prop(data, prefix + g + "_addendum")
        c.prop(data, prefix + g + "_dedendum")
    else:
        c.prop(data, prefix + g + "_module")
        c.prop(data, prefix + g + "_head")
        c.prop(data, prefix + g + "_clear")
    c.prop(data, prefix + g + "_w")
    t, mo = getattr(data, prefix + g + "_teeth"), getattr(data, prefix + g + "_module")
    sh = getattr(data, prefix + g + "_shift")
    rp = (t / 2.0 + sh) * mo
    col.label(text=tr("Pitch radius %.4g · tip %.4g") % (rp, rp + mo * (1 + getattr(data, prefix + g + "_head"))))
    c = col.column(align=True)
    c.label(text="Tooth profile:")
    for k in ("pressure", "backlash", "shift", "undercut", "samples", "helix"):
        c.prop(data, prefix + g + "_" + k)
    c = col.column(align=True)
    c.label(text="Assembly:")
    c.prop(data, prefix + g + "_gap")
    c.prop(data, prefix + g + "_hub")
    c = col.column(align=True)
    c.label(text="Lightening holes:")
    c.prop(data, prefix + g + "_holes")
    c.prop(data, prefix + g + "_hole_r")
    c.prop(data, prefix + g + "_hole_pos")


def draw_clutch(layout, data, kind, prefix="cl_", thick="thickness"):
    """Medidas de uma peça de embreagem (painel da peça e painel 'Adicionar')."""
    for title, keys in CLUTCH_FIELDS.get(kind, []):
        if title == "#gear":
            _draw_gear_block(layout, data, keys, prefix)
            continue
        box = layout.box()
        col = box.column(align=True)
        first = keys[0]
        if first.startswith("?"):
            row = col.row()
            row.prop(data, prefix + first[1:], text=title, text_ctxt="Mechanics")
            if not getattr(data, prefix + first[1:]):
                continue
            keys = keys[1:]
        else:
            col.label(text=tr(title) + ":")
        for k in keys:
            if k.startswith("@"):
                col.prop(data, thick, text="Thickness")
                continue
            key = prefix + k
            lab = CLUTCH_LABELS.get((kind, k))
            prop = data.bl_rna.properties.get(key) if hasattr(data, "bl_rna") else None
            if prop is not None and prop.type == 'ENUM':
                col.label(text=tr(lab or prop.name) + ":")
                col.row(align=True).prop(data, key, expand=True)
            elif lab:
                col.prop(data, key, text=lab, text_ctxt="Mechanics")
            else:
                col.prop(data, key)


class MECH_PT_obj_clutch(_Sub, bpy.types.Panel):
    bl_label = "Clutch Part"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind in CLUTCH_FIELDS

    def draw(self, context):
        from . import operators_clutch as OC
        o = context.active_object
        layout = self.layout
        l = OC.clutch_link(context.scene, o)
        if l is not None:
            row = layout.row()
            row.scale_y = 1.3
            row.prop(l, "clutch_engaged", toggle=True,
                     text="Clutch: ENGAGED" if l.clutch_engaged else "Clutch: DISENGAGED",
                     icon='LINKED' if l.clutch_engaged else 'UNLINKED')
            layout.label(text="Animate with the I key over the button", icon='INFO')
        draw_clutch(layout, o.mech, o.mech.gen_kind)


class MECH_PT_obj_wheel(_Sub, bpy.types.Panel):
    bl_label = "Wheel / Pulley"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind in {'SPROCKET', 'PULLEY'}

    def draw(self, context):
        o = context.active_object
        m = o.mech
        layout = self.layout
        col = layout.column(align=True)
        if m.gen_kind == 'SPROCKET':
            col.prop(m, "teeth")
            col.prop(m, "spr_pitch")
            col.prop(m, "spr_roller")
            col.prop(m, "thickness", text="Width")
            layout.label(text=tr("Pitch radius: %.4g") % m.radius)
        else:
            layout.row().prop(m, "pl_profile", expand=True)
            if m.pl_profile == 'TIMING':
                col.prop(m, "teeth")
                col.prop(m, "pl_pitch")
                col.label(text=tr("Radius: %.4g") % m.radius)
            else:
                col.prop(m, "radius", text="Radius (where the belt runs)")
            col.prop(m, "thickness", text="Width")
            col.prop(m, "pl_groove")
            col.prop(m, "pl_flange")
        box = layout.box()
        box.label(text="Bore")
        box.prop(m, "wh_inner")
        col = box.column(align=True)
        if m.wh_inner:
            col.prop(m, "inner_profile", text="")
            col.prop(m, "inner_teeth")
            col.prop(m, "inner_module", text="Internal module (0 = automatic)")
            if m.inner_profile == 'STRAIGHT':
                col.prop(m, "inner_slot")
            col.prop(m, "inner_clearance")
            col.prop(m, "inner_head")
            col.prop(m, "inner_angle")
        else:
            col.prop(m, "gen_bore_type", text="Type")
            if m.gen_bore_type != 'NONE':
                col.prop(m, "gen_bore")
                if m.gen_bore_type in {'D_FLAT', 'KEYWAY', 'CROSS'}:
                    col.prop(m, "gen_bore_param")
        box = layout.box()
        box.label(text="Hub")
        col = box.column(align=True)
        col.prop(m, "wh_hub_r")
        col.prop(m, "wh_hub_len")
        col.prop(m, "wh_hub_off")
        box = layout.box()
        box.label(text="Disc and Holes")
        col = box.column(align=True)
        col.prop(m, "wh_web_t")
        col.prop(m, "wh_web_off")
        col.prop(m, "wh_rim")
        col = box.column(align=True)
        col.prop(m, "wh_holes")
        if m.wh_holes:
            col.prop(m, "wh_hole_shape", text="")
            if m.wh_hole_shape == 'ROUND':
                col.prop(m, "wh_hole_r")
                col.prop(m, "wh_hole_pos")
        col = box.column(align=True)
        col.prop(m, "wh_bolts")
        if m.wh_bolts:
            col.prop(m, "wh_bolt_r")
            col.prop(m, "wh_bolt_pcd")
        if o.get("mech_gen_error"):
            layout.label(text=o["mech_gen_error"], icon='ERROR')
        layout.prop(m, "spr_phase")
        used = [l for l in loops.loops_in(context.scene)
                if any(lw.obj == o for lw in l.mech.loop_wheels)]
        for l in used:
            layout.label(text=tr("In: %s") % l.name, icon='LINKED')


class MECH_PT_library(MECH_PT_base, bpy.types.Panel):
    bl_label = "Library"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        wm = context.window_manager
        layout = self.layout
        row = layout.row(align=True)
        row.prop(wm, "mech_library_category", text="")
        row.operator("mech.library_refresh", text="", icon='FILE_REFRESH')
        row.operator("mech.open_folder", text="", icon='FILE_FOLDER').which = 'LIBRARY'
        layout.template_list("MECH_UL_library", "", wm, "mech_library", wm, "mech_library_active", rows=5)
        if len(wm.mech_library) and 0 <= wm.mech_library_active < len(wm.mech_library):
            it = wm.mech_library[wm.mech_library_active]
            box = layout.box()
            col = box.column(align=True)
            col.label(text=it.name, icon='OBJECT_DATA')
            if it.description:
                for chunk in _wrap(it.description, 40):
                    col.label(text=chunk)
            col.label(text=tr("%d object(s) · %s") % (it.count, it.saved.replace("T", " ")))
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("mech.library_insert", text="Insert at the Cursor", icon='IMPORT')
        row = layout.row(align=True)
        row.operator("mech.library_save", text="Save Selection", icon='EXPORT')
        row.operator("mech.library_remove", text="", icon='TRASH')


class MECH_PT_assemble(MECH_PT_base, bpy.types.Panel):
    bl_label = "Assemble"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="Click the base part last:")
        col.operator("mech.mesh_with_active", icon='SNAP_ON')
        col.operator("mech.attach", icon='PINNED')
        col.operator("mech.bearing_to_shaft", icon='MESH_TORUS')
        col.operator("mech.detach", icon='UNPINNED')
        col.operator("mech.detect", icon='VIEWZOOM')
        col.operator("mech.loop_from_selected", text="Chain on Selected", icon='CON_FOLLOWPATH').kind = 'CHAIN'
        col.operator("mech.loop_from_selected", text="Belt on Selected", icon='CON_FOLLOWPATH').kind = 'BELT'
        col.operator("mech.copy_to_selected", icon='COPYDOWN')


def _auto_status(layout, context, obj):
    s = context.scene.mech
    if not s.auto_gears:
        return
    st = solver.get_state(context.scene)
    rows = []
    for uid, text in st.status.items():
        if isinstance(uid, str) and uid.startswith("auto:"):
            a, b = uid[5:].split("|", 1)
            if obj.name in (a, b):
                other = b if a == obj.name else a
                if not text.startswith(OUT_OF_MESH):
                    rows.append((other, text))
    box = layout
    if rows:
        box.label(text="Meshes by itself with:", icon='LINKED')
        for other, text in rows:
            box.label(text="  %s  (%s)" % (other, tr(text)))
    else:
        box.label(text="Not touching any gear", icon='UNLINKED')
        box.label(text="Bring the teeth together or use 'Mesh Selected with Active'")


def _restrict_buttons(layout):
    box = layout.box()
    box.label(text="Restrict selected (move with the mouse):")
    for motion, label in (('LIN', "Slide"), ('ROT', "Rotate")):
        row = box.row(align=True)
        row.label(text=label)
        for ax in ('X', 'Y', 'Z'):
            op = row.operator("mech.restrict", text=ax)
            op.motion = motion
            op.axis = ax
            op.space = 'WORLD'
            op.drag = True




def _parallel_axes(context, l):
    if l.source is None or l.target is None:
        return False
    try:
        fe = solver.FrameEval(context.scene, context.scene.frame_current, solver.get_state(context.scene))
        return not solver.reverse_allowed(fe, l)
    except Exception:
        return False


class MECH_PT_links(MECH_PT_base, bpy.types.Panel):
    bl_label = "Connections"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        s = context.scene.mech
        layout = self.layout
        layout.label(text="Active = source → selected = targets")
        row = layout.row(align=True)
        row.operator_menu_enum("mech.add_link", "link_type", text="Add Connection", icon='ADD')
        row.operator("mech.remove_link", text="", icon='REMOVE')
        row = layout.row()
        row.prop(s, "links_show_all", text="Show All", toggle=True,
                 icon='PRESET' if s.links_show_all else 'RESTRICT_SELECT_OFF', text_ctxt="Mechanics")
        scope = selection_scope(context)
        if not s.links_show_all:
            if not context.selected_objects:
                layout.label(text="Select a part to see its connections", icon='INFO')
            else:
                layout.label(text=tr("Connections of: ") + ", ".join(o.name for o in context.selected_objects[:3])
                             + ("..." if len(context.selected_objects) > 3 else ""))
        layout.template_list("MECH_UL_links", "", s, "links", s, "active_link", rows=3)
        # engrenamentos automáticos das peças selecionadas
        if s.auto_gears:
            st = solver.get_state(context.scene)
            names = {o.name for o in scope}
            autos = []
            for uid, text in st.status.items():
                if isinstance(uid, str) and uid.startswith("auto:"):
                    a, b = uid[5:].split("|", 1)
                    if (s.links_show_all or a in names or b in names) and not text.startswith(OUT_OF_MESH):
                        autos.append((a, b, text))
            if autos:
                box = layout.box()
                box.label(text="Automatic (touching gears):", icon='LINKED')
                for a, b, text in autos:
                    box.label(text="%s ↔ %s  (%s)" % (a, b, tr(text)))
        if not (0 <= s.active_link < len(s.links)):
            return
        l = s.links[s.active_link]
        if not s.links_show_all and not link_in_scope(l, scope):
            return
        box = layout.box()
        box.prop(l, "name", text="Name")
        box.prop(l, "link_type")
        box.prop(l, "source")
        box.prop(l, "target")
        t = l.link_type
        if t in {'GEAR', 'GEAR_INTERNAL', 'RACK'}:
            box.prop(l, "check_engagement")
            if l.check_engagement:
                box.prop(l, "tolerance")
        if t == 'CLUTCH':
            box.prop(l, "clutch_engaged", toggle=True)
            box.label(text="Animate 'engaged' with the I key over the button")
        if t == 'BELT':
            box.prop(l, "crossed")
        if t == 'WORM':
            box.prop(l, "worm_starts")
        if t == 'RATIO':
            box.prop(l, "ratio")
            box.prop(l, "offset")
            box.label(text="Rotation in degrees, translation in units")
        if t == 'CRANK':
            box.prop(l, "rod")
            box.prop(l, "pin_object")
            if l.pin_object is None:
                box.prop(l, "crank_radius")
                box.prop(l, "crank_angle")
            box.prop(l, "wrist_object")
            box.prop(l, "rod_length")
            box.operator("mech.add_crank_markers", icon='EMPTY_AXIS')
        if t == 'CONTACT':
            box.prop(l, "contact_mode")
            box.prop(l, "contact_dir")
            box.prop(l, "max_travel")
            box.prop(l, "contact_step")
            box.prop(l, "use_evaluated")
        if t == 'ATTACH':
            box.prop(l, "attach_mode")
            box.label(text="The target follows the source as if it were bolted to it.", icon='PINNED')
            box.label(text="To change the position: move it and use 'Store Rest Position'.")
        if t == 'SHIFT_DRUM':
            src = l.source
            if src is not None and src.mech.gen_kind == 'DRUM' and len(src.mech.drum_tracks):
                k = min(max(l.drum_track, 0), len(src.mech.drum_tracks) - 1)
                row = box.row(align=True)
                row.prop(l, "drum_track")
                row.label(text=src.mech.drum_tracks[k].name)
            else:
                box.prop(l, "drum_track")
            box.label(text="Source = shift drum, target = fork (sliding part)", icon='INFO')
        if t == 'SHIFT_SHAFT':
            box.label(text="Source = shift drum, target = shift shaft", icon='INFO')
            box.label(text="Travel and direction: in the shift shaft panel")
        if t == 'CAM':
            src = l.source
            row = box.row(align=True)
            row.prop(l, "drum_track", text="Lobe")
            if src is not None and src.mech.gen_kind == 'CAMSHAFT' and len(src.mech.cam_lobes):
                k = min(max(l.drum_track, 0), len(src.mech.cam_lobes) - 1)
                row.label(text=src.mech.cam_lobes[k].name)
            box.prop(l, "ratio", text="Rocker Ratio (1 = direct)")
            box.label(text="Source = camshaft, target = valve (sliding)", icon='INFO')
        if t == 'DETENT':
            box.label(text="Source = shift drum (with star), target = detent lever", icon='INFO')
        if t == 'ROCKER':
            box.prop(l, "ratio", text="Multiplier")
            box.label(text="Source = valve, target = rocker arm", icon='INFO')
        if t == 'FORK_SLIDE':
            box.prop(l, "ratio", text="Ratio (1 = moves along)")
            box.label(text="Source = fork, target = sliding gear", icon='INFO')
            box.label(text="The gear keeps rotating through its other connections")
        if t == 'BEARING':
            box.prop(l, "bearing_outer")
            box.prop(l, "bearing_ratio")
            box.label(text="Source = inner ring, target = balls/cage")
        if t in solver.RIGID_SENSE:
            if l.reverse:
                box.label(text="'Reverse Direction' ignored: on the same axis they rotate together", icon='INFO')
        elif t not in {'CONTACT', 'CRANK', 'ATTACH', 'SHIFT_DRUM', 'FORK_SLIDE', 'SHIFT_SHAFT', 'CAM', 'ROCKER', 'DETENT'}:
            row = box.row()
            row.prop(l, "reverse")
            if t in {'GEAR', 'GEAR_INTERNAL'}:
                parallel = _parallel_axes(context, l)
                row.active = not parallel
                if parallel and l.reverse:
                    box.label(text="Ignored: with parallel axes the direction follows the physics", icon='INFO')
        status = solver.get_status(context.scene, l.uid)
        if status:
            icon = 'ERROR' if status_is_problem(status) else 'INFO'
            box.label(text=tr("Status: ") + tr(status), icon=icon)


class MECH_PT_position(MECH_PT_base, bpy.types.Panel):
    bl_label = "Positioning"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        s = context.scene.mech
        layout = self.layout
        col = layout.column(align=True)
        col.prop(s, "move_step")
        col.prop(s, "rotate_step")
        layout.row().prop(s, "step_space", expand=True)
        layout.prop(s, "carry_attached")

        for mode, label in (('MOVE', "Move"), ('ROTATE', "Rotate")):
            box = layout.box()
            box.label(text=tr(label) + tr(" one step:"))
            grid = box.grid_flow(columns=3, even_columns=True, align=True)
            for ax in ('X', 'Y', 'Z'):
                row = grid.row(align=True)
                for d, sym in ((-1, "−"), (1, "+")):
                    op = row.operator("mech.step", text="%s %s" % (ax, sym))
                    op.mode, op.axis, op.direction = mode, ax, d
            row = box.row(align=True)
            row.label(text="Part axis:")
            for d, sym in ((-1, "−"), (1, "+")):
                op = row.operator("mech.step", text=sym)
                op.mode, op.axis, op.direction = mode, 'PIECE', d
            op = box.operator("mech.transform_on_axis",
                              text=tr("%s on the part axis with the mouse") % tr(label),
                              icon='MOUSE_MOVE' if mode == 'MOVE' else 'DRIVER_ROTATIONAL_DIFFERENCE')
            op.mode, op.axis = mode, 'PIECE'

        if s.enabled:
            layout.label(text="Simulation on: only ordinary or 'Drag' parts", icon='INFO')
        layout.label(text="Also in the Mechanics menu and on the right-click menu.", icon='INFO')


class MECH_PT_engine(MECH_PT_base, bpy.types.Panel):
    bl_label = "Engine"

    @classmethod
    def poll(cls, context):
        return engine_root(context.active_object) is not None

    def draw(self, context):
        root = engine_root(context.active_object)
        p = root.mech_engine
        layout = self.layout
        layout.label(text=root.name, icon='MOD_BUILD')
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("mech.engine_cylinders", text="", icon='REMOVE').delta = -1
        row.label(text=tr("%d cylinder%s") % (p.cylinders, "" if p.cylinders == 1 else "s"))
        row.operator("mech.engine_cylinders", text="", icon='ADD').delta = 1
        col = layout.column()
        col.prop(p, "layout_type")
        if p.layout_type == 'V':
            col.prop(p, "bank_angle")
        col.prop(p, "bore")
        col.prop(p, "stroke")
        col.prop(p, "rod_length")
        col.prop(p, "rpm")
        col.prop(p, "liners")
        col.prop(p, "bearings")
        layout.operator("mech.engine_rebuild", icon='FILE_REFRESH')
        layout.label(text="Move the 'Engine' Empty to move the whole engine.", icon='INFO')



def _auto_prop(col, data, prop, text=None):
    """Campo com 0 = automático (mostra 'auto' ao lado)."""
    row = col.row(align=True)
    if text:
        row.prop(data, prop, text=text)
    else:
        row.prop(data, prop)
    if getattr(data, prop) == 0.0:
        row.label(text="auto")


class _EngSub(MECH_PT_base):
    bl_parent_id = "MECH_PT_engine"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return engine_root(context.active_object) is not None


class MECH_PT_engine_crank(_EngSub, bpy.types.Panel):
    bl_label = "Crankshaft"

    def draw(self, context):
        p = engine_root(context.active_object).mech_engine
        layout = self.layout
        layout.label(text="0 = automatic (add-on dimension)", icon='INFO')
        col = layout.column(align=True)
        _auto_prop(col, p, "crank_journal_r")
        _auto_prop(col, p, "crank_journal_len")
        _auto_prop(col, p, "crank_pin_r")
        col.prop(p, "crank_pin_bore")
        box = layout.box()
        box.prop(p, "crank_web")
        c = box.column(align=True)
        _auto_prop(c, p, "crank_web_t")
        if p.crank_web == 'RECT':
            _auto_prop(c, p, "crank_web_w", "Web Width")
        else:
            _auto_prop(c, p, "crank_web_r", "Disc Radius" if p.crank_web == 'ROUND' else "Main Journal Side Radius")
            if p.crank_web == 'TEARDROP':
                _auto_prop(c, p, "crank_web_w", "Crankpin End Diameter")
            c.prop(p, "crank_holes")
            if p.crank_holes:
                _auto_prop(c, p, "crank_hole_r")
        box = layout.box()
        box.prop(p, "counterweights")
        if p.counterweights:
            box.prop(p, "cw_side")
            c = box.column(align=True)
            _auto_prop(c, p, "cw_r")
            c.prop(p, "cw_span")
            _auto_prop(c, p, "cw_t")
        box = layout.box()
        box.label(text="Ends")
        c = box.column(align=True)
        _auto_prop(c, p, "crank_nose_r")
        _auto_prop(c, p, "crank_nose_len")
        box.prop(p, "crank_flange")
        if p.crank_flange:
            c = box.column(align=True)
            _auto_prop(c, p, "crank_flange_r")
            _auto_prop(c, p, "crank_flange_t")


class MECH_PT_engine_rod(_EngSub, bpy.types.Panel):
    bl_label = "Connecting Rod"

    def draw(self, context):
        p = engine_root(context.active_object).mech_engine
        layout = self.layout
        layout.prop(p, "rod_length")
        col = layout.column(align=True)
        _auto_prop(col, p, "rod_big_r")
        _auto_prop(col, p, "rod_big_w")
        _auto_prop(col, p, "rod_small_r")
        _auto_prop(col, p, "rod_small_w")
        layout.prop(p, "rod_open")
        box = layout.box()
        box.prop(p, "rod_beam")
        c = box.column(align=True)
        _auto_prop(c, p, "rod_beam_w")
        _auto_prop(c, p, "rod_beam_t")
        c.prop(p, "rod_taper")
        if p.rod_beam != 'RECT':
            c.prop(p, "rod_flute")
        box = layout.box()
        box.prop(p, "rod_bolts")
        if p.rod_bolts:
            _auto_prop(box, p, "rod_bolt_r")


class MECH_PT_engine_piston(_EngSub, bpy.types.Panel):
    bl_label = "Piston"

    def draw(self, context):
        p = engine_root(context.active_object).mech_engine
        layout = self.layout
        layout.prop(p, "bore")
        col = layout.column(align=True)
        _auto_prop(col, p, "pis_top")
        _auto_prop(col, p, "pis_skirt")
        box = layout.box()
        box.prop(p, "pis_crown")
        if p.pis_crown != 'FLAT':
            _auto_prop(box, p, "pis_crown_h")
        box = layout.box()
        box.prop(p, "pis_hollow")
        if p.pis_hollow:
            c = box.column(align=True)
            _auto_prop(c, p, "pis_wall")
            _auto_prop(c, p, "pis_crown_t")
        box = layout.box()
        box.prop(p, "pis_rings")
        if p.pis_rings:
            c = box.column(align=True)
            _auto_prop(c, p, "pis_ring_top")
            _auto_prop(c, p, "pis_ring_w")
            _auto_prop(c, p, "pis_ring_d")
            _auto_prop(c, p, "pis_ring_land")
        box = layout.box()
        box.label(text="Wrist Pin")
        c = box.column(align=True)
        _auto_prop(c, p, "pis_pin_r")
        _auto_prop(c, p, "pis_pin_len")


class MECH_PT_engine_balancer(_EngSub, bpy.types.Panel):
    bl_label = "Balancer Shaft"

    def draw_header(self, context):
        p = engine_root(context.active_object).mech_engine
        self.layout.prop(p, "bal_on", text="")

    def draw(self, context):
        p = engine_root(context.active_object).mech_engine
        layout = self.layout
        layout.active = p.bal_on
        layout.label(text="Rotates 1:1 opposite to the crankshaft", icon='INFO')
        col = layout.column(align=True)
        _auto_prop(col, p, "bal_dist")
        col.prop(p, "bal_angle")
        col.prop(p, "bal_axial")
        layout.prop(p, "bal_gears")
        if p.bal_gears:
            col = layout.column(align=True)
            col.prop(p, "bal_teeth")
            col.prop(p, "bal_gear_x")
            layout.label(text="The gears are separate parts: click them to customize", icon='INFO')
        root = engine_root(context.active_object)
        bo = None
        for o in bpy.data.objects:
            if o.get("mech_engine_root") == root.name and o.get("mech_engine_key") == "balancer":
                bo = o
        box = layout.box()
        box.label(text="Shaft made by you (optional)")
        box.prop(p, "bal_shaft_obj", text="")
        if p.bal_shaft_obj is not None:
            box.prop(p, "bal_shaft_off")
        if bo is not None:
            m = bo.mech
            box = layout.box()
            box.label(text=tr("Shaft and Counterweight (%s)") % bo.name)
            c = box.column(align=True)
            if p.bal_shaft_obj is None:
                c.prop(m, "bal_shaft_r")
            c.prop(m, "bal_length")
            c = box.column(align=True)
            c.prop(m, "bal_weights")
            c.prop(m, "bal_w_r")
            c.prop(m, "bal_w_span")
            c.prop(m, "bal_w_t")
            if m.bal_weights > 1:
                c.prop(m, "bal_w_gap")


class MECH_PT_obj_balancer(_Sub, bpy.types.Panel):
    bl_label = "Balancer Shaft"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind == 'BALANCER'

    def draw(self, context):
        m = context.active_object.mech
        layout = self.layout
        col = layout.column(align=True)
        col.prop(m, "bal_length")
        col.prop(m, "bal_shaft_r")
        box = layout.box()
        box.label(text="Counterweight")
        c = box.column(align=True)
        c.prop(m, "bal_weights")
        c.prop(m, "bal_w_r")
        c.prop(m, "bal_w_span")
        c.prop(m, "bal_w_t")
        if m.bal_weights > 1:
            c.prop(m, "bal_w_gap")
        c.prop(m, "bal_w_off")
        c.prop(m, "bal_phase")
        box = layout.box()
        box.prop(m, "bal_teeth")
        if m.bal_teeth:
            c = box.column(align=True)
            c.prop(m, "bal_module")
            c.prop(m, "bal_gear_w")
            c.prop(m, "bal_gear_pos")
            c.prop(m, "bal_gear_rot")


class MECH_UL_drum_tracks(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        layout.prop(item, "name", text="", emboss=False, icon='FORCE_HARMONIC')
        layout.label(text="%d" % index)


class MECH_PT_obj_drum(_Sub, bpy.types.Panel):
    bl_label = "Shift Drum"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind == 'DRUM'

    def draw(self, context):
        from . import shift
        o = context.active_object
        m = o.mech
        layout = self.layout
        names = shift.labels(m)
        box = layout.box()
        box.prop(m, "dr_command")
        if m.dr_command:
            box.prop(m, "dr_drive", expand=True)
            if m.dr_drive == 'PEDAL':
                box.prop(m, "dr_pedal")
                if m.dr_pedal is not None:
                    row = box.row()
                    row.scale_y = 1.3
                    row.prop(m.dr_pedal.mech, "ss_pedal", slider=True)
                    p = shift.pedal_drum_position(o, m.dr_pedal, context.scene.frame_current, context.scene)
                    box.label(text=tr("Current gear: %s   (animate 'Pedal': +1 up, −1 down, 0 releases)") %
                              names[int(round(min(max(p, 0), len(names) - 1)))], icon='KEYFRAME')
                    box.label(text="Gear at the start of the animation = 'Position' below")
                else:
                    box.label(text="Choose the shift shaft", icon='ERROR')
            row = box.row()
            row.scale_y = 1.3
            row.prop(m, "dr_pos")
            i = int(round(min(max(m.dr_pos, 0), len(names) - 1)))
            box.label(text=tr("Gear: %s   (animate 'Position' with the I key)") % names[i], icon='KEYFRAME')
            row = box.row(align=True)
            for k, nm in enumerate(names):
                op = row.operator("mech.drum_goto", text=nm, depress=abs(m.dr_pos - k) < 1e-6)
                op.position = k
        box = layout.box()
        box.label(text="Positions")
        c = box.column(align=True)
        c.prop(m, "dr_positions")
        c.prop(m, "dr_labels")
        c.prop(m, "dr_neutral")
        c.prop(m, "dr_step")
        c.prop(m, "dr_dwell")
        box = layout.box()
        box.label(text="Drum")
        c = box.column(align=True)
        c.prop(m, "dr_radius")
        c.prop(m, "dr_length")
        c.prop(m, "dr_groove_w")
        c.prop(m, "dr_groove_d")
        c.prop(m, "dr_shaft_r")
        c.prop(m, "dr_shaft_len")
        box.prop(m, "dr_pins")
        if m.dr_pins:
            c = box.column(align=True)
            c.prop(m, "dr_pin_r")
            c.prop(m, "dr_pin_len")
            c.prop(m, "dr_pin_circle")
        box = layout.box()
        box.prop(m, "dr_star")
        if m.dr_star:
            box.prop(m, "dr_star_side", expand=True)
            c = box.column(align=True)
            for n in ("dr_star_r", "dr_star_t", "dr_star_depth", "dr_star_gap", "dr_stop_dir"):
                c.prop(m, n)
            box.prop(m, "dr_star_shape", expand=True)
            c = box.column(align=True)
            c.prop(m, "dr_star_vw")
            if m.dr_star_shape == 'POINTED':
                c.prop(m, "dr_star_tip")
            b2 = _props(box, m, ("dr_star_n_depth", "dr_star_n_width"), "Neutral Valley")
            b2 = _props(box, m, ("dr_star_holes", "dr_star_hole_r", "dr_star_hole_circ", "dr_star_bore",
                                 "dr_star_dowels"), "Holes, Center Hole and Guide Pins")
            box.prop(m, "dr_star_pins")
            if m.dr_star_pins:
                box.prop(m, "dr_star_pin_circ")
        box.operator("mech.add_stopper", icon='MOD_SMOOTH')
        box = layout.box()
        box.prop(m, "dr_bearing")
        if m.dr_bearing != 'NONE':
            c = box.column(align=True)
            c.prop(m, "dr_brg_r")
            c.prop(m, "dr_brg_w")
            c.prop(m, "dr_brg_off")
        box = layout.box()
        box.label(text="Pedal: select the shift drum and use Mechanics > Engine and Gearbox > Shift Shaft",
                  icon='INFO')
        box = layout.box()
        box.label(text="Forks (select the forks and, last, the shift drum):")
        col = box.column(align=True)
        col.operator("mech.shift_link_forks", icon='LINKED')
        col.operator("mech.shift_setup", text="Create Forks for the Selected Gears", icon='ADD')
        box = layout.box()
        box.label(text="Grooves (one per fork)")
        row = box.row()
        row.template_list("MECH_UL_drum_tracks", "", m, "drum_tracks", m, "drum_active", rows=3)
        col = row.column(align=True)
        col.operator("mech.drum_track_add", text="", icon='ADD')
        col.operator("mech.drum_track_remove", text="", icon='REMOVE')
        if 0 <= m.drum_active < len(m.drum_tracks):
            t = m.drum_tracks[m.drum_active]
            c = box.column(align=True)
            c.prop(t, "z")
            c.prop(t, "angle")
            box.label(text="How far the fork travels at each position:")
            grid = box.grid_flow(columns=2, even_columns=True, align=True)
            for k, nm in enumerate(names):
                grid.prop(t, "offsets", index=k, text=nm)


class MECH_PT_obj_fork(_Sub, bpy.types.Panel):
    bl_label = "Shift Fork"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.mech.gen_kind == 'FORK'

    def draw(self, context):
        m = context.active_object.mech
        layout = self.layout
        layout.prop(m, "fk_origin")
        box = layout.box()
        box.label(text="Hub (runs on the rod)")
        c = box.column(align=True)
        c.prop(m, "fk_rod_r")
        c.prop(m, "fk_hub_r")
        c.prop(m, "fk_hub_len")
        box = layout.box()
        box.label(text="Claw (hugs the gear)")
        c = box.column(align=True)
        c.prop(m, "fk_dist")
        c.prop(m, "fk_r_in")
        c.prop(m, "fk_r_out")
        c.prop(m, "fk_t")
        c.prop(m, "fk_open")
        c.prop(m, "fk_open_dir")
        c.prop(m, "fk_z")
        box.prop(m, "fk_pads")
        box = layout.box()
        box.label(text="Arm")
        c = box.column(align=True)
        c.prop(m, "fk_arm_w")
        c.prop(m, "fk_arm_wb")
        c.prop(m, "fk_arm_wt")
        c.prop(m, "fk_arm_t")
        box = layout.box()
        box.label(text="Guide pin (goes in the drum groove)")
        c = box.column(align=True)
        c.prop(m, "fk_pin_r")
        c.prop(m, "fk_pin_len")
        c.prop(m, "fk_pin_angle")


def _gk(context):
    o = context.active_object
    return o.mech.gen_kind if o is not None else None


def _props(layout, m, names, title=None):
    box = layout.box() if title else layout
    if title:
        box.label(text=title, text_ctxt="Mechanics")
    c = box.column(align=True)
    for n in names:
        c.prop(m, n)
    return box


class MECH_PT_obj_shift_shaft(_Sub, bpy.types.Panel):
    bl_label = "Shift Shaft"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'SHIFT_SHAFT'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        _props(L, m, ("ss_length", "ss_r"))
        _props(L, m, ("ss_spl_len", "ss_spl_r", "ss_spl_count", "ss_spl_depth"), "Pedal End (splines)")
        b = _props(L, m, ("ss_arm_pos", "ss_arm_len", "ss_arm_w", "ss_arm_t", "ss_arm_angle"), "Arm")
        bb = b.box()
        bb.prop(m, "ss_arm_custom")
        if m.ss_arm_custom:
            bb.operator("mech.refresh_custom_mesh", icon='FILE_REFRESH')
            bb.label(text="Origin = shaft center; +X = arm; XY = arm plane", icon='INFO')
            bb.label(text="Windows are not cut into the custom mesh", icon='INFO')
        b.prop(m, "ss_window", text="Windows in the Arm")
        if m.ss_window:
            b.prop(m, "ss_win_shape", expand=True)
            _props(b, m, ("ss_windows", "ss_win_pos", "ss_win_len", "ss_win_w", "ss_win_gap")
                   + (("ss_win_corner",) if m.ss_win_shape == 'ROUNDRECT' else ()))
        for pre in ("ss_stab", "ss_ctab"):
            bb = b.box()
            bb.prop(m, pre)
            if not getattr(m, pre):
                continue
            bb.prop(m, pre + "_where", expand=True)
            if getattr(m, pre + "_where") == 'WINDOW' and m.ss_window:
                bb.prop(m, pre + "_win")
                bb.prop(m, pre + "_end", expand=True)
            else:
                if getattr(m, pre + "_where") == 'WINDOW':
                    bb.label(text="No windows: it stays on the edge", icon='INFO')
                if pre == "ss_stab":
                    bb.prop(m, "ss_stab_style", expand=True)
                bb.prop(m, pre + "_side", expand=True)
                bb.prop(m, pre + "_pos")
            if pre == "ss_ctab":
                bb.prop(m, "ss_ctab_dir", expand=True)
            c = bb.column(align=True)
            if pre == "ss_stab":
                c.prop(m, "ss_stab_size")
            c.prop(m, pre + "_h")
        b.prop(m, "ss_claw", text="Simple Fingers at the Tip")
        if m.ss_claw:
            _props(b, m, ("ss_claw_gap", "ss_claw_w", "ss_claw_len"))
        b.operator("mech.add_shift_claw", icon='SNAP_MIDPOINT')
        b = L.box()
        b.prop(m, "ss_spring", text="Return Spring")
        if m.ss_spring:
            _props(b, m, ("ss_spring_pos", "ss_spring_r", "ss_spring_wire", "ss_spring_turns", "ss_spring_gap",
                          "ss_spring_leg", "ss_spring_open"))
        b = L.box()
        b.prop(m, "ss_lever")
        if m.ss_lever:
            _props(b, m, ("ss_lever_len", "ss_lever_angle", "ss_lever_tilt", "ss_lever_w", "ss_peg_len"))
            b.prop(m, "ss_peg_side", expand=True)
        b = L.box()
        b.label(text="Motion")
        b.prop(m, "ss_pedal", slider=True)
        _props(b, m, ("ss_stroke", "ss_invert"))
        b.label(text="Drum set to 'Pedal': the pedal changes gears", icon='INFO')
        b.label(text="Drum set to 'Position': the pedal follows the shifts")


class MECH_PT_obj_tire(_Sub, bpy.types.Panel):
    bl_label = "Tire"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'TIRE'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        L.prop(m, "ty_preset")
        L.prop(m, "ty_kind", expand=True)
        W = m.ty_width * 1000
        L.label(text=tr("Size: %.0f/%.0f R%.1f   Outer Ø %.0f mm") % (
            W, m.ty_aspect, m.ty_rim_d / 0.0254, (m.ty_rim_d + 2 * m.ty_width * m.ty_aspect / 100) * 1000))
        _props(L, m, ("ty_width", "ty_aspect", "ty_rim_d"), "Dimensions")
        _props(L, m, ("ty_crown", "ty_tread_w", "ty_bead_w", "ty_wall"), "Shape")
        b = L.box()
        b.label(text="Tread Grooves")
        b.prop(m, "ty_pattern", text="")
        if m.ty_pattern != 'NONE':
            c = b.column(align=True)
            c.prop(m, "ty_depth")
            if m.ty_pattern in {'CIRC', 'BLOCK', 'DIRECTIONAL'}:
                c.prop(m, "ty_grooves")
                c.prop(m, "ty_groove_w")
            if m.ty_pattern != 'CIRC':
                c.prop(m, "ty_pitches")
                c.prop(m, "ty_lat_w")
            if m.ty_pattern in {'DIRECTIONAL', 'MOTO_SPORT'}:
                c.prop(m, "ty_sweep")
        _props(L, m, ("ty_quality", "ty_quality_x"), "Mesh")


class MECH_PT_obj_rim(_Sub, bpy.types.Panel):
    bl_label = "Rim / Wheel"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'RIM'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        L.prop(m, "rm_kind", expand=True)
        L.label(text=tr("Rim %.1f\" × %.2f\"") % (m.rm_d / 0.0254, m.rm_w / 0.0254))
        _props(L, m, ("rm_d", "rm_w", "rm_flange_h", "rm_thick", "rm_well"), "Rim")
        b = L.box()
        b.label(text="Spokes")
        b.prop(m, "rm_style", text="")
        c = b.column(align=True)
        c.prop(m, "rm_spokes")
        if m.rm_style == 'CAST':
            for n in ("rm_spoke_w", "rm_spoke_t", "rm_spoke_curve", "rm_split"):
                c.prop(m, n)
        elif m.rm_style == 'WIRE':
            c.prop(m, "rm_spoke_w", text="Spoke Diameter")
            c.prop(m, "rm_cross")
        else:
            c.prop(m, "rm_spoke_t", text="Disc Thickness")
        b = _props(L, m, ("rm_hub_r", "rm_hub_w", "rm_bore", "rm_offset"), "Hub")
        if m.rm_kind == 'CAR':
            _props(b, m, ("rm_lugs", "rm_pcd", "rm_lug_r"))
        b = L.box()
        b.prop(m, "rm_drum")
        if m.rm_drum:
            b.prop(m, "rm_drum_side", expand=True)
            _props(b, m, ("rm_drum_r", "rm_drum_w", "rm_drum_fins"))
        b = L.box()
        b.prop(m, "rm_disc")
        if m.rm_disc:
            b.prop(m, "rm_disc_side", expand=True)
            _props(b, m, ("rm_disc_r", "rm_disc_t", "rm_disc_holes"))
        L.prop(m, "rm_quality")
        L.operator("mech.tire_fit_rim", icon='LINKED')


class MECH_UL_cam_lobes(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        layout.label(text="%d. %s" % (index + 1, item.name), icon='IPO_EASE_IN_OUT')
        layout.label(text="%.0f°" % math.degrees(item.angle))


class MECH_PT_obj_camshaft(_Sub, bpy.types.Panel):
    bl_label = "Camshaft"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'CAMSHAFT'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        L.prop(m, "cam_style")
        _props(L, m, ("cam_length", "cam_front_ext", "cam_back_ext", "cam_r"))
        b = _props(L, m, ("cam_journals", "cam_journal_r", "cam_journal_w"), "Plain Journals")
        b = L.box()
        b.label(text="Ends")
        b.prop(m, "cam_end_front")
        b.prop(m, "cam_end_back")
        ends = {m.cam_end_front, m.cam_end_back}
        c = b.column(align=True)
        if ends & {'BEARING', 'FLANGE_BEARING'}:
            c.prop(m, "cam_brg_r")
            c.prop(m, "cam_brg_w")
        if ends & {'FLANGE', 'FLANGE_BEARING'}:
            for n in ("cam_fl_r", "cam_fl_t", "cam_fl_pins", "cam_fl_holes"):
                c.prop(m, n)
        if 'KEYWAY' in ends:
            c.prop(m, "cam_nose_r")
            c.prop(m, "cam_nose_len")
        c.prop(m, "cam_bore")
        L.label(text="Lobes:")
        row = L.row()
        row.template_list("MECH_UL_cam_lobes", "", m, "cam_lobes", m, "cam_lobe_active", rows=3)
        col = row.column(align=True)
        col.operator("mech.cam_lobe_add", text="", icon='ADD')
        col.operator("mech.cam_lobe_remove", text="", icon='REMOVE')
        if 0 <= m.cam_lobe_active < len(m.cam_lobes):
            lb = m.cam_lobes[m.cam_lobe_active]
            b = L.box()
            b.prop(lb, "name", text="")
            _props(b, lb, ("z", "angle", "lift", "duration", "base_r", "width"))
        L.label(text="Connect: Cam → Valve (choose the lobe)", icon='INFO')


class MECH_PT_obj_valve(_Sub, bpy.types.Panel):
    bl_label = "Valve"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'VALVE'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        _props(L, m, ("vl_head_r", "vl_head_t", "vl_stem_r", "vl_stem_len"))
        _props(L, m, ("vl_retainer", "vl_spring", "vl_spring_turns"), "Retainer and Spring (attached to the valve)")
        b = _props(L, m, ("vl_bucket", "vl_bucket_r"), "Tappet")
        if context.active_object.get("mech_engine_root"):
            L.label(text="Changes made here are kept even when the engine is rebuilt", icon='INFO')
            L.label(text="To measure the piston clearance use the engine panel")


def _spring_anchor_box(L, m, title=None):
    b = L.box()
    if title:
        b.label(text=title, text_ctxt="Mechanics")
    b.prop(m, "sp_anchor_on")
    if m.sp_anchor_on:
        b.prop(m, "sp_anchor", text="Attached To")
        c = b.column(align=True)
        for ax in "xyz":
            c.prop(m, "sp_anchor_" + ax)
        if m.sp_anchor is None:
            b.label(text="World coordinates (empty = no part)", icon='INFO')
    return b


class MECH_PT_obj_spring(_Sub, bpy.types.Panel):
    bl_label = "Spring"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'SPRING'

    def draw(self, context):
        o = context.active_object
        m = o.mech
        L = self.layout
        _props(L, m, ("sp_r", "sp_wire", "sp_turns", "sp_dead", "sp_hooks"))
        b = L.box()
        b.label(text="The upper end follows:")
        b.prop(m, "sp_target", text="")
        if m.sp_target is not None:
            c = b.column(align=True)
            c.prop(m, "sp_target_x")
            c.prop(m, "sp_target_y")
            c.prop(m, "sp_target_z")
        else:
            b.prop(m, "sp_free")
        _spring_anchor_box(L, m)
        from . import springs
        L.label(text=tr("Current length: %.1f mm") % (springs.current_length(o) * 1000))


class MECH_PT_obj_rocker(_Sub, bpy.types.Panel):
    bl_label = "Rocker Arm"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'ROCKER'

    def draw(self, context):
        m = context.active_object.mech
        _props(self.layout, m, ("rk_arm_a", "rk_angle_a", "rk_arm_b", "rk_angle_b", "rk_w", "rk_t", "rk_shaft_r"))


class MECH_PT_obj_pushrod(_Sub, bpy.types.Panel):
    bl_label = "Pushrod"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'PUSHROD'

    def draw(self, context):
        m = context.active_object.mech
        _props(self.layout, m, ("pr_len", "pr_r"))


class MECH_PT_engine_valvetrain(_EngSub, bpy.types.Panel):
    bl_label = "Valvetrain"

    def draw_header(self, context):
        p = engine_root(context.active_object).mech_engine
        self.layout.prop(p, "vt_on", text="")

    def draw(self, context):
        root = engine_root(context.active_object)
        p = root.mech_engine
        L = self.layout
        L.active = p.vt_on
        L.prop(p, "vt_type", text="")
        c = L.column(align=True)
        c.prop(p, "vt_valves")
        nin, nex = {2: (1, 1), 3: (2, 1), 4: (2, 2), 5: (3, 2)}[p.vt_valves]
        c.label(text=tr("%d intake + %d exhaust per cylinder · %d valves in the engine") % (
            nin, nex, p.vt_valves * p.cylinders))
        if p.vt_type != 'OHV':
            c.prop(p, "vt_angle")
        if p.vt_type in {'SOHC', 'OHV'}:
            c.prop(p, "vt_rockers")
        try:
            from .valvetrain import valvetrain_dims
            from .operators_engine import engine_layout
            D = valvetrain_dims(p, engine_layout(p))
        except Exception:
            D = None
        b = L.box()
        b.label(text="Valves (0 = automatic)")
        c = b.column(align=True)
        _auto_prop(c, p, "vt_head_r")
        _auto_prop(c, p, "vt_stem_r")
        _auto_prop(c, p, "vt_stem_len")
        _auto_prop(c, p, "vt_spread")
        c.prop(p, "vt_clear")
        c.prop(p, "vt_springs")
        if D:
            b.label(text=tr("Head Ø%.1f / %.1f mm · stem Ø%.1f × %.0f mm") % (
                D['head_in'] * 2000, D['head_ex'] * 2000, D['stem_r'] * 2000, D['stem_len'] * 1000))
            b.label(text=tr("Cylinder head %.1f mm from the axis (clearance included)") % (D['deck'] * 1000))
        b = L.box()
        b.label(text="Lobes and camshaft (0 = automatic)")
        c = b.column(align=True)
        _auto_prop(c, p, "vt_lift")
        c.prop(p, "vt_duration")
        c.prop(p, "vt_lsa")
        _auto_prop(c, p, "vt_cam_base")
        c.prop(p, "vt_cam_gap")
        if p.vt_type != 'DOHC':
            c.prop(p, "vt_cam_side")
        c.prop(p, "vt_cam_style")
        b = L.box()
        b.label(text="Drive (rotates at half the crankshaft speed)")
        c = b.column(align=True)
        c.prop(p, "vt_drive", text="")
        if p.vt_drive != 'DIRECT':
            _auto_prop(c, p, "vt_crank_teeth")
            nt = p.vt_crank_teeth or (16 if p.vt_drive != 'BELT' else 18)
            c.label(text=tr("Camshaft: %d teeth (2:1)") % (nt * 2))
            if p.vt_drive == 'CHAIN':
                c.prop(p, "vt_chain", text="")
            _auto_prop(c, p, "vt_wheel_t")
            c.prop(p, "vt_drive_side", text="")
            c.prop(p, "vt_drive_x")
        L.label(text="Wheels, camshaft, valves and springs: click the part to customize it", icon='INFO')
        for k in ("mech_vt_error", "mech_vt_note"):
            if root.get(k):
                L.label(text=root[k], icon='ERROR')

class MECH_PT_obj_shift_claw(_Sub, bpy.types.Panel):
    bl_label = "Shift Claw"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'SHIFT_CLAW'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        b = L.box()
        b.prop(m, "sc_custom")
        if m.sc_custom:
            b.operator("mech.refresh_custom_mesh", icon='FILE_REFRESH')
            b.label(text="Origin = claw pin; +X = towards the jaw", icon='INFO')
        _props(L, m, ("sc_t", "sc_lift"), "Plate")
        if not m.sc_custom:
            _props(L, m, ("sc_body_r", "sc_pivot_r"), "Body and Pin")
            L.prop(m, "sc_key")
            b = _props(L, m, ("sc_reach", "sc_jaw_r", "sc_jaw_band", "sc_upper_len", "sc_lower_len", "sc_tip_h"),
                       "Jaw (the drum pin sits at the center)")
            b.prop(m, "sc_jaw_dir", expand=True)
        b = L.box()
        b.prop(m, "sc_springs")
        if m.sc_springs:
            _props(b, m, ("sc_spring_r", "sc_spring_wire", "sc_spring_turns", "sc_spring_gap", "sc_spring_leg",
                          "sc_spring_leg2", "sc_spring_ang", "sc_spring_open"))
        L.label(text="Attached to the shift shaft arm (rotates with it)", icon='INFO')


class MECH_PT_obj_stopper(_Sub, bpy.types.Panel):
    bl_label = "Detent Lever"

    @classmethod
    def poll(cls, context):
        return _gk(context) == 'STOPPER'

    def draw(self, context):
        m = context.active_object.mech
        L = self.layout
        _props(L, m, ("st_len", "st_w", "st_t", "st_boss_r", "st_hole_r"))
        _props(L, m, ("st_roll_r", "st_roll_w"), "Roller")
        _props(L, m, ("st_taper",))
        b = L.box()
        b.prop(m, "st_tab")
        if m.st_tab:
            b.prop(m, "st_tab_side", expand=True)
            _props(b, m, ("st_tab_len", "st_tab_pos", "st_tab_hole_r"))
        b = L.box()
        b.prop(m, "st_mid_boss")
        if m.st_mid_boss:
            _props(b, m, ("st_mid_boss_r", "st_mid_pos"))
        L.label(text="Connection: Shift Drum → Detent Lever", icon='INFO')
        o = context.active_object
        for sp in context.scene.objects:
            if sp.type == 'MESH' and sp.mech.gen_kind == 'SPRING' and sp.mech.sp_target == o:
                _spring_anchor_box(L, sp.mech, tr("Spring: %s (fixed end)") % sp.name)


_classes = (
    MECH_UL_links, MECH_PT_sim, MECH_PT_sim_opts, MECH_PT_sim_bake, MECH_PT_engine,
    MECH_PT_object, MECH_PT_obj_motion, MECH_PT_obj_mesh, MECH_PT_obj_teeth, MECH_PT_obj_inner,
    MECH_PT_obj_profile, MECH_PT_obj_bore, MECH_PT_obj_body, MECH_PT_obj_body_front, MECH_PT_obj_body_back, MECH_PT_obj_sections, MECH_PT_obj_loop, MECH_PT_obj_wheel, MECH_PT_obj_clutch, MECH_PT_obj_shape, MECH_PT_obj_side_front, MECH_PT_obj_side_back,
    MECH_PT_obj_rack, MECH_PT_obj_size, MECH_PT_obj_limits, MECH_PT_obj_motor, MECH_PT_obj_auto,
    MECH_PT_position, MECH_PT_assemble, MECH_PT_links, MECH_PT_library,
    MECH_PT_engine_crank, MECH_PT_engine_rod, MECH_PT_engine_piston, MECH_PT_engine_balancer,
    MECH_PT_obj_balancer, MECH_UL_drum_tracks, MECH_PT_obj_drum, MECH_PT_obj_fork, MECH_PT_obj_fork_groove,
    MECH_PT_obj_shift_shaft, MECH_PT_obj_tire, MECH_PT_obj_rim, MECH_UL_cam_lobes, MECH_PT_obj_camshaft,
    MECH_PT_obj_valve, MECH_PT_engine_valvetrain, MECH_PT_obj_spring, MECH_PT_obj_rocker, MECH_PT_obj_pushrod,
    MECH_PT_obj_shift_claw, MECH_PT_obj_stopper,
)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
