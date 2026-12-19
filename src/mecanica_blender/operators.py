import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from . import gears, generate, parts, solver
from .properties import LINK_ITEMS, AXIS_ITEMS
from .solver import AXIS_VEC, ZERO_DIR, pitch_radius
from .i18n import PROP_CTX, tr

AXIS_INDEX = {'X': 0, 'Y': 1, 'Z': 2}


# ---------------------------------------------------------------- utilidades

def _new_object(context, name, mesh):
    obj = bpy.data.objects.new(name, mesh)
    context.collection.objects.link(obj)
    obj.location = context.scene.cursor.location
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def _world_frame(obj):
    """(centro, eixo, direção do dente 0, escala média) no mundo."""
    W = obj.matrix_world
    R = W.to_3x3().normalized()
    n = (R @ AXIS_VEC[obj.mech.axis]).normalized()
    u = (R @ ZERO_DIR[obj.mech.axis]).normalized()
    if obj.mech.axis_space == 'WORLD':
        u = (u - AXIS_VEC[obj.mech.axis] * u.dot(AXIS_VEC[obj.mech.axis]))
        u = u.normalized() if u.length > 1e-9 else ZERO_DIR[obj.mech.axis].copy()
        n = AXIS_VEC[obj.mech.axis].copy()
    s = W.to_scale()
    return W.translation.copy(), n, u, (abs(s.x) + abs(s.y) + abs(s.z)) / 3.0


def _frame_rotation(axis_label, n, u):
    """Rotação 3x3 que leva o eixo local -> n e a direção zero local -> u."""
    third = n.cross(u).normalized()
    cols = [None, None, None]
    cols[AXIS_INDEX[axis_label]] = n
    zl = ZERO_DIR[axis_label]
    cols[AXIS_INDEX['X' if zl.x else ('Y' if zl.y else 'Z')]] = u
    for i in range(3):
        if cols[i] is None:
            cols[i] = third
    return Matrix((cols[0], cols[1], cols[2])).transposed()


def _find_link(scene, a, b):
    for l in scene.mech.links:
        if {l.source, l.target} == {a, b}:
            return l
    return None


def new_link(scene, link_type, source, target):
    s = scene.mech
    l = s.links.add()
    l.uid = s.next_uid
    s.next_uid += 1
    l.link_type = link_type
    l.source = source
    l.target = target
    l.name = "Connection %d" % l.uid
    s.active_link = len(s.links) - 1
    return l


def _set_world_keep_scale(obj, loc, rot3):
    sc = obj.matrix_world.to_scale()
    obj.matrix_world = Matrix.LocRotScale(loc, rot3, sc)


# ---------------------------------------------------------------- geração de peças

class MECH_OT_add_gear(bpy.types.Operator):
    """Creates an involute gear, ready to use"""
    bl_idname = "mech.add_gear"
    bl_label = "Add Gear"
    bl_options = {'REGISTER', 'UNDO'}

    teeth: IntProperty(name="Teeth", default=20, min=6, max=400)
    module: FloatProperty(name="Module", default=0.1, min=0.001, precision=4, unit='LENGTH')
    thickness: FloatProperty(name="Face Width", default=0.2, min=0.001, unit='LENGTH')
    bore: FloatProperty(name="Bore Radius", default=0.1, min=0.0, unit='LENGTH')
    pressure: FloatProperty(name="Pressure Angle", default=20.0, min=10.0, max=35.0)
    internal: BoolProperty(name="Internal Ring Gear (teeth inside)", default=False)
    rim: FloatProperty(name="Outer Rim (ring gear)", default=0.2, min=0.0, unit='LENGTH')
    backlash: FloatProperty(name="Backlash (% of module)", default=5.0, min=0.0, max=40.0,
                            description="Clearance between teeth, as in real gears. 0 = teeth touching")
    bore_type: EnumProperty(name="Bore Type", items=gears.BORE_ITEMS, default='ROUND')
    bore_param: FloatProperty(name="Bore Adjustment", default=0.0, min=0.0, unit='LENGTH',
                              description="D: depth of the flat. Keyway/cross: width. 0 = automatic")
    shift: FloatProperty(name="Profile Shift (x)", default=0.0, soft_min=-0.5, soft_max=1.0,
                         description="Shifts the tooth profile (avoids undercut on gears with few teeth)")
    head: FloatProperty(name="Extra Addendum", default=0.0, soft_min=-0.3, soft_max=0.3,
                        description="Increases or decreases the tooth tip height (fraction of the module)")
    clearance: FloatProperty(name="Root Clearance", default=0.25, min=0.0, max=0.6,
                             description="Clearance between the tip of one tooth and the root of the other (fraction of the module)")
    undercut: BoolProperty(name="Undercut", default=False,
                           description="Generates the root undercut of a machined gear (useful with few teeth)")
    samples: IntProperty(name="Profile Quality", default=8, min=3, max=30)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, context):
        col = self.layout.column()
        for p in ("teeth", "module", "thickness", "pressure", "backlash"):
            col.prop(self, p)
        col.prop(self, "internal")
        if self.internal:
            col.prop(self, "rim")
        else:
            box = col.box()
            box.label(text="Bore")
            box.prop(self, "bore_type", text="")
            if self.bore_type != 'NONE':
                box.prop(self, "bore", text="Radius / Size")
                if self.bore_type in {'D_FLAT', 'KEYWAY', 'CROSS'}:
                    box.prop(self, "bore_param")
            box = col.box()
            box.label(text="Advanced profile (pygears)")
            box.prop(self, "shift")
            box.prop(self, "head")
            box.prop(self, "undercut")
        col.prop(self, "clearance")
        col.prop(self, "samples")

    def execute(self, context):
        name = "Ring_%dt" % self.teeth if self.internal else "Gear_%dt" % self.teeth
        me = bpy.data.meshes.new(name)
        try:
            gears.build_gear(me, self.teeth, self.module, self.thickness, self.bore,
                             self.pressure, self.internal, self.rim,
                             backlash=self.module * self.backlash / 100.0,
                             bore_type=self.bore_type, bore_param=self.bore_param,
                             shift=0.0 if self.internal else self.shift, head=self.head,
                             undercut=self.undercut, clearance=self.clearance, samples=self.samples)
        except ValueError as e:
            bpy.data.meshes.remove(me)
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        me[generate.GEN_FLAG] = True
        obj = _new_object(context, name, me)
        m = obj.mech
        generate._busy.add(obj.name)          # só grava os valores; a malha já foi feita
        try:
            m.teeth = self.teeth
            m.module = self.module
            m.thickness = self.thickness
            m.internal = self.internal
            m.shift = 0.0 if self.internal else self.shift
            m.radius = (self.teeth / 2.0 + m.shift) * self.module
            m.gen_bore, m.gen_bore_type, m.gen_bore_param = self.bore, self.bore_type, self.bore_param
            m.gen_pressure, m.gen_backlash, m.gen_clearance = self.pressure, self.backlash, self.clearance
            m.gen_head, m.gen_undercut, m.gen_samples, m.gen_rim = self.head, self.undercut, self.samples, self.rim
            m.gen_kind = 'GEAR'
            m.axis = 'Z'
            m.role = 'GEAR'
        finally:
            generate._busy.discard(obj.name)
        solver.capture_rest(obj)
        return {'FINISHED'}


class MECH_OT_add_rack(bpy.types.Operator):
    """Creates a rack (slides on the X axis, teeth towards +Y, pitch line at Y=0)"""
    bl_idname = "mech.add_rack"
    bl_label = "Add Rack"
    bl_options = {'REGISTER', 'UNDO'}

    teeth: IntProperty(name="Teeth", default=20, min=2, max=1000)
    module: FloatProperty(name="Module", default=0.1, min=0.001, precision=4, unit='LENGTH')
    thickness: FloatProperty(name="Face Width", default=0.2, min=0.001, unit='LENGTH')
    height: FloatProperty(name="Base Height", default=0.3, min=0.001, unit='LENGTH')
    pressure: FloatProperty(name="Pressure Angle", default=20.0, min=10.0, max=35.0)
    backlash: FloatProperty(name="Backlash (% of module)", default=5.0, min=0.0, max=40.0)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        me = bpy.data.meshes.new("Rack")
        length = gears.build_rack(me, self.teeth, self.module, self.thickness, self.height, self.pressure,
                                  backlash=self.module * self.backlash / 100.0)
        me[generate.GEN_FLAG] = True
        obj = _new_object(context, "Rack", me)
        m = obj.mech
        generate._busy.add(obj.name)
        try:
            m.teeth = self.teeth
            m.module = self.module
            m.thickness = self.thickness
            m.rack_length = length
            m.gen_height, m.gen_pressure, m.gen_backlash = self.height, self.pressure, self.backlash
            m.gen_kind = 'RACK'
            m.axis = 'X'
            m.role = 'RACK'
        finally:
            generate._busy.discard(obj.name)
        solver.capture_rest(obj)
        return {'FINISHED'}


# ---------------------------------------------------------------- engrenar

class MECH_OT_mesh_with_active(bpy.types.Operator):
    """Positions and rotates the selected gears so that their teeth fit the ACTIVE part (external gear, internal ring gear or rack) and creates the connection"""
    bl_idname = "mech.mesh_with_active"
    bl_label = "Mesh Selected with Active"
    bl_options = {'REGISTER', 'UNDO'}

    angle: FloatProperty(name="Direction", default=0.0, subtype='ANGLE',
                         description="Direction, from tooth 0 of the active gear, where the new gear will be placed")
    rack_offset: FloatProperty(name="Position on the Rack", default=0.0, unit='LENGTH',
                               description="Distance along the rack (snapped to the nearest tooth)")
    create_link: BoolProperty(name="Create Connection", default=True)
    check_engagement: BoolProperty(name="Transmit Only if Touching", default=False)

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return a is not None and a.mech.role in {'GEAR', 'RACK'} and len(context.selected_objects) >= 2

    def execute(self, context):
        if not solver.require_sim_off(context.scene, self.report):
            return {'CANCELLED'}
        active = context.active_object
        others = [o for o in context.selected_objects if o != active and o.mech.role == 'GEAR']
        if not others:
            self.report({'ERROR'}, tr("Select gears (Gear type) and, last, the reference part"))
            return {'CANCELLED'}
        if not active.mech.rest_valid:
            solver.capture_rest(active)
        enabled = context.scene.mech.enabled
        context.scene.mech.enabled = False
        c1, n1, u1, s1 = _world_frame(active)

        for i, g in enumerate(others):
            phi = self.angle + i * math.radians(360.0 / max(len(others), 1)) * (active.mech.role != 'RACK')
            _, _, _, s2 = _world_frame(g)
            tau2 = 2 * math.pi / g.mech.teeth
            r2 = pitch_radius(g) * s2

            if active.mech.role == 'RACK':
                p = math.pi * active.mech.module * s1
                dR = n1
                up = u1
                normal = dR.cross(up).normalized()
                k = round(self.rack_offset / p) if p > 0 else 0
                if i:
                    k += i * max(2, int(math.ceil(2.2 * r2 / p)))
                center = c1 + dR * (k * p) + up * r2
                theta = -math.pi / 2.0 + tau2 / 2.0
                R = Matrix.Rotation(theta, 3, normal) @ _frame_rotation(g.mech.axis, normal, dR)
                link_type = 'RACK'
            else:
                v1 = n1.cross(u1).normalized()
                tau1 = 2 * math.pi / active.mech.teeth
                r1 = pitch_radius(active) * s1
                u_phase = (phi / tau1) % 1.0
                direction = u1 * math.cos(phi) + v1 * math.sin(phi)
                if active.mech.internal:
                    if r2 >= r1:
                        self.report({'ERROR'}, tr("%s is too big to fit inside the ring gear") % g.name)
                        continue
                    center = c1 + direction * (r1 - r2)
                    theta = phi - tau2 * u_phase
                    link_type = 'GEAR_INTERNAL'
                else:
                    center = c1 + direction * (r1 + r2)
                    theta = phi + math.pi - tau2 * (0.5 - u_phase)
                    link_type = 'GEAR'
                R = Matrix.Rotation(theta, 3, n1) @ _frame_rotation(g.mech.axis, n1, u1)

            _set_world_keep_scale(g, center, R)
            context.view_layer.update()
            solver.capture_rest(g)
            if self.create_link and _find_link(context.scene, active, g) is None:
                l = new_link(context.scene, link_type, active, g)
                l.check_engagement = self.check_engagement
        solver.capture_rest(active)
        context.scene.mech.enabled = enabled
        return {'FINISHED'}


class MECH_OT_detect(bpy.types.Operator):
    """Looks for gears and racks that are touching and creates the connections automatically"""
    bl_idname = "mech.detect"
    bl_label = "Detect Meshing Gears"
    bl_options = {'REGISTER', 'UNDO'}

    only_selected: BoolProperty(name="Selected Only", default=False, **PROP_CTX)
    tolerance: FloatProperty(name="Tolerance", default=0.02, min=0.0, unit='LENGTH')
    coaxial: BoolProperty(name="Join Parts on the Same Axis", default=False,
                          description="Rotating parts with collinear axes become 'Same axis (rigid)'")

    def execute(self, context):
        scene = context.scene
        pool = context.selected_objects if self.only_selected else scene.objects
        gears_ = [o for o in pool if o.mech.role == 'GEAR']
        racks = [o for o in pool if o.mech.role == 'RACK']
        rotors = [o for o in pool if o.mech.role in {'GEAR', 'ROTOR'}]
        tol = self.tolerance
        made = 0

        def add(t, a, b):
            nonlocal made
            if _find_link(scene, a, b) is not None:
                return
            if b.mech.is_motor and not a.mech.is_motor:
                a, b = b, a
            new_link(scene, t, a, b)
            made += 1

        for i, a in enumerate(gears_):
            ca, na, _, sa = _world_frame(a)
            for b in gears_[i + 1:]:
                cb, nb, _, sb = _world_frame(b)
                if abs(na.dot(nb)) < 0.98:
                    continue
                v = cb - ca
                ax = v.dot(na)
                d = (v - na * ax).length
                w = (a.mech.thickness * sa + b.mech.thickness * sb) / 2.0
                if w > 0 and abs(ax) > w:
                    continue
                ra, rb = pitch_radius(a) * sa, pitch_radius(b) * sb
                if (a.mech.internal or b.mech.internal) and abs(d - abs(ra - rb)) <= tol and d > tol:
                    add('GEAR_INTERNAL', a, b)
                elif not (a.mech.internal or b.mech.internal) and abs(d - (ra + rb)) <= tol:
                    add('GEAR', a, b)
        for r in racks:
            cr, dr, _, sr = _world_frame(r)
            for g in gears_:
                cg, ng, _, sg = _world_frame(g)
                v = cg - cr
                along = v.dot(dr)
                axial = v.dot(ng)
                perp = (v - dr * along - ng * axial).length
                if (abs(along) <= r.mech.rack_length * sr / 2 + tol
                        and abs(perp - pitch_radius(g) * sg) <= tol
                        and abs(axial) <= (r.mech.thickness * sr + g.mech.thickness * sg) / 2 + tol):
                    add('RACK', g, r)
        if self.coaxial:
            for i, a in enumerate(rotors):
                ca, na, _, _ = _world_frame(a)
                for b in rotors[i + 1:]:
                    cb, nb, _, _ = _world_frame(b)
                    if abs(na.dot(nb)) < 0.999:
                        continue
                    v = cb - ca
                    if (v - na * v.dot(na)).length <= tol:
                        add('COAXIAL', a, b)
        self.report({'INFO'}, tr("%d connection(s) created") % made)
        solver.invalidate()
        return {'FINISHED'}


# ---------------------------------------------------------------- conexões

class MECH_OT_add_link(bpy.types.Operator):
    """Creates connection(s): the ACTIVE part is the source (driver) and each other selected part is a target"""
    bl_idname = "mech.add_link"
    bl_label = "Add Connection"
    bl_options = {'REGISTER', 'UNDO'}

    link_type: EnumProperty(name="Type", items=LINK_ITEMS, default='GEAR')

    def execute(self, context):
        scene = context.scene
        active = context.active_object
        others = [o for o in context.selected_objects if o != active]
        if active is None:
            new_link(scene, self.link_type, None, None)
        elif not others:
            new_link(scene, self.link_type, active, None)
        else:
            for o in others:
                l = new_link(scene, self.link_type, active, o)
                if self.link_type == 'ATTACH':
                    context.view_layer.update()
                    solver.capture_attach(l)
                if self.link_type == 'CRANK':
                    for cand in (active, o):
                        if not cand.mech.rest_valid:
                            solver.capture_rest(cand)
        for o in [active] + others:
            if o is not None and o.mech.role != 'NONE' and not o.mech.rest_valid:
                solver.capture_rest(o)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_remove_link(bpy.types.Operator):
    """Removes the connection selected in the list"""
    bl_idname = "mech.remove_link"
    bl_label = "Remove Connection"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.mech
        if 0 <= s.active_link < len(s.links):
            s.links.remove(s.active_link)
            s.active_link = min(s.active_link, len(s.links) - 1)
        solver.invalidate()
        return {'FINISHED'}


class MECH_OT_add_crank_markers(bpy.types.Operator):
    """Creates Empties to mark the crankpin (child of the crank) and the wrist pin (child of the piston) of the active crank-slider connection. Move them to the exact points"""
    bl_idname = "mech.add_crank_markers"
    bl_label = "Create Pin Markers"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.mech
        if not (0 <= s.active_link < len(s.links)):
            return {'CANCELLED'}
        l = s.links[s.active_link]
        if l.link_type != 'CRANK' or l.source is None or l.target is None:
            self.report({'ERROR'}, tr("Select a Crank-slider connection with source and target"))
            return {'CANCELLED'}
        crank, piston = l.source, l.target
        a = (crank.matrix_world.to_3x3().normalized() @ AXIS_VEC[crank.mech.axis]).normalized()
        C = crank.matrix_world.translation
        S = piston.matrix_world.translation
        to_p = S - C
        to_p -= a * to_p.dot(a)
        if to_p.length < 1e-9:
            to_p = a.orthogonal()
        pin_world = C + (Matrix.Rotation(l.crank_angle, 3, a) @ to_p.normalized()) * l.crank_radius

        def make(name, parent, world_pos):
            e = bpy.data.objects.new(name, None)
            e.empty_display_type = 'SPHERE'
            e.empty_display_size = max(l.crank_radius * 0.15, 0.02)
            context.collection.objects.link(e)
            e.parent = parent
            e.matrix_parent_inverse = parent.matrix_world.inverted()
            e.matrix_world = Matrix.Translation(world_pos)
            return e

        if l.pin_object is None:
            l.pin_object = make("Crankpin_" + crank.name, crank, pin_world)
        if l.wrist_object is None:
            l.wrist_object = make("WristPin_" + piston.name, piston, S.copy())
        solver.invalidate()
        return {'FINISHED'}


# ---------------------------------------------------------------- repouso / simulação

class MECH_OT_capture_rest(bpy.types.Operator):
    """Stores the current position as the rest position (position 0) of the parts"""
    bl_idname = "mech.capture_rest"
    bl_label = "Store Rest Position"
    bl_options = {'REGISTER', 'UNDO'}

    selected_only: BoolProperty(name="Selected Only", default=True, **PROP_CTX)

    def execute(self, context):
        objs = context.selected_objects if self.selected_only else context.scene.objects
        n = 0
        for o in objs:
            if o.mech.role != 'NONE':
                solver.capture_rest(o)
                n += 1
        # bielas usadas em conexões também precisam de repouso
        for l in context.scene.mech.links:
            if l.rod is not None and (not self.selected_only or l.rod.select_get()):
                solver.capture_rest(l.rod)
        # peças presas: grava a nova posição relativa
        context.view_layer.update()
        for l in context.scene.mech.links:
            if l.link_type == 'ATTACH' and l.source and l.target and (
                    not self.selected_only or l.source.select_get() or l.target.select_get()):
                solver.capture_attach(l)
        st = solver.get_state(context.scene)
        st.reset()
        solver.invalidate()
        self.report({'INFO'}, tr("Rest position stored for %d part(s)") % n)
        return {'FINISHED'}


class MECH_OT_restore_rest(bpy.types.Operator):
    """Turns the simulation off and returns all parts to the rest position (to edit the assembly)"""
    bl_idname = "mech.restore_rest"
    bl_label = "Return to Rest"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        context.scene.mech.enabled = False
        solver.restore_rest(context.scene)
        for l in context.scene.mech.links:
            if l.rod is not None and l.rod.mech.rest_valid:
                l.rod.matrix_basis = solver.get_rest(l.rod)
        return {'FINISHED'}


class MECH_OT_refresh(bpy.types.Operator):
    """Recalculates the mechanism at the current frame (from the start)"""
    bl_idname = "mech.refresh"
    bl_label = "Recalculate"

    def execute(self, context):
        solver._mesh_cache.clear()
        solver.simulate_to(context.scene, context.scene.frame_current, force_reset=True)
        return {'FINISHED'}


class MECH_OT_set_time_scale(bpy.types.Operator):
    """Slows the animation down (the RPM values stay real) so that the teeth do not seem to rotate backwards"""
    bl_idname = "mech.set_time_scale"
    bl_label = "Set Slow Motion"
    bl_options = {'REGISTER', 'UNDO'}
    value: bpy.props.FloatProperty(default=1.0, min=0.001, max=10.0)

    def execute(self, context):
        context.scene.mech.time_scale = self.value
        solver.simulate_to(context.scene, context.scene.frame_current, force_reset=True)
        return {'FINISHED'}


def _baked_objects(scene):
    objs = set(solver.mech_objects(scene))
    for l in scene.mech.links:
        if l.link_type == 'CRANK' and l.rod is not None:
            objs.add(l.rod)
        if l.link_type == 'ATTACH' and l.target is not None:
            objs.add(l.target)
    return [o for o in objs if o.mech.role != 'FIXED']


def _transform_paths(obj):
    rot = {'QUATERNION': 'rotation_quaternion', 'AXIS_ANGLE': 'rotation_axis_angle'}.get(
        obj.rotation_mode, 'rotation_euler')
    return ('location', rot, 'scale')


def _clear_transform_keys(objs):
    for o in objs:
        ad = o.animation_data
        if ad and ad.action:
            for fc in list(ad.action.fcurves):
                if fc.data_path in ('location', 'rotation_euler', 'rotation_quaternion',
                                    'rotation_axis_angle', 'scale'):
                    ad.action.fcurves.remove(fc)


def has_transform_keys(obj):
    ad = obj.animation_data
    if not (ad and ad.action):
        return False
    return any(fc.data_path in ('location', 'rotation_euler', 'rotation_quaternion',
                                'rotation_axis_angle', 'scale') for fc in ad.action.fcurves)


class MECH_OT_bake(bpy.types.Operator):
    """Writes the motion to keyframes (to render on another computer, export or adjust by hand)"""
    bl_idname = "mech.bake"
    bl_label = "Bake to Keyframes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        objs = _baked_objects(scene)
        scene.mech.enabled = False
        _clear_transform_keys(objs)
        for o in solver.mech_objects(scene):
            if not o.mech.rest_valid:
                solver.capture_rest(o)
        cur = scene.frame_current
        solver._mesh_cache.clear()
        solver.get_state(scene).reset()
        # calcula quadro a quadro sem trocar de quadro (evita que keyframes recém-criados sobrescrevam)
        solver.WRAP_ANGLES = False
        try:
            for f in range(scene.frame_start, scene.frame_end + 1):
                solver.simulate_to(scene, f)
                for o in objs:
                    for p in _transform_paths(o):
                        o.keyframe_insert(p, frame=f, group="Mechanics")
        finally:
            solver.WRAP_ANGLES = True
        for o in objs:
            ad = o.animation_data
            if ad and ad.action:
                for fc in ad.action.fcurves:
                    if fc.data_path in _transform_paths(o):
                        for kp in fc.keyframe_points:
                            kp.interpolation = 'LINEAR'
        scene.frame_set(cur)
        self.report({'INFO'}, tr("Bake finished (%d objects). Live simulation turned off.") % len(objs))
        return {'FINISHED'}


class MECH_OT_clear_bake(bpy.types.Operator):
    """Deletes the transform keyframes of the mechanical parts and returns to rest"""
    bl_idname = "mech.clear_bake"
    bl_label = "Clear Bake"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        _clear_transform_keys(_baked_objects(scene))
        solver.restore_rest(scene)
        return {'FINISHED'}


class MECH_OT_fix_old_meshes(bpy.types.Operator):
    """Rebuilds the splined shafts made with old versions of the add-on, whose last spline came out crooked. The other parts stay as they are"""
    bl_idname = "mech.fix_old_meshes"
    bl_label = "Repair Old Meshes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        fixed = generate.fix_old_meshes()
        if fixed:
            self.report({'INFO'}, tr("%d mesh(es) repaired") % len(fixed))
        else:
            self.report({'INFO'}, tr("No mesh needs repair"))
        return {'FINISHED'}


class MECH_OT_demo(bpy.types.Operator):
    """Builds a demonstration scene: gear train, internal ring gear, rack, crank-slider and a block pushed by contact"""
    bl_idname = "mech.demo"
    bl_label = "Create Example Scene"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        scene.mech.enabled = False
        coll = bpy.data.collections.new("Mechanics_Example")
        scene.collection.children.link(coll)
        layer_coll = context.view_layer.layer_collection.children[coll.name]
        context.view_layer.active_layer_collection = layer_coll
        cursor = scene.cursor.location.copy()

        def sel(objs, act):
            for o in context.view_layer.objects:
                o.select_set(o in objs)
            context.view_layer.objects.active = act

        def gear(n, loc, internal=False):
            scene.cursor.location = loc
            bpy.ops.mech.add_gear(teeth=n, module=0.1, thickness=0.2, bore=0.08, internal=internal)
            return context.active_object

        # trem de engrenagens: motor -> intermediária -> saída
        motor = gear(24, Vector((0, 0, 0)))
        motor.name = "Motor_24t"
        motor.mech.is_motor = True
        motor.mech.speed = 8.0
        idler = gear(12, Vector((0, 0, 0)))
        out = gear(36, Vector((0, 0, 0)))
        sel([motor, idler], motor)
        bpy.ops.mech.mesh_with_active(angle=0.0)
        sel([idler, out], idler)
        bpy.ops.mech.mesh_with_active(angle=math.radians(-30))

        # cremalheira acionada por um pinhão coaxial à engrenagem de saída
        pinion = gear(10, out.matrix_world.translation + Vector((0, 0, 0.3)))
        new_link(scene, 'COAXIAL', out, pinion)
        scene.cursor.location = pinion.matrix_world.translation + Vector((0, -0.5 - 0.6, 0))
        bpy.ops.mech.add_rack(teeth=40, module=0.1, thickness=0.2)
        rack = context.active_object
        sel([rack, pinion], rack)
        bpy.ops.mech.mesh_with_active()

        # coroa interna com satélite, acionada pelo motor via correia
        ring = gear(48, Vector((-6, 0, 0)), internal=True)
        ring.name = "Ring_48t"
        sat = gear(16, Vector((-6, 0, 0)))
        sel([ring, sat], ring)
        bpy.ops.mech.mesh_with_active(angle=math.radians(45))
        new_link(scene, 'BELT', motor, ring)

        # biela-manivela no eixo do motor
        scene.cursor.location = motor.matrix_world.translation + Vector((0, 0, -0.5))
        bpy.ops.mesh.primitive_cylinder_add(radius=0.45, depth=0.15, location=scene.cursor.location)
        crank = context.active_object
        crank.name = "Crank"
        crank.mech.role = 'ROTOR'
        new_link(scene, 'COAXIAL', motor, crank)
        base = crank.matrix_world.translation
        bpy.ops.mesh.primitive_cylinder_add(radius=0.2, depth=0.4, location=base + Vector((0, 1.6, 0)),
                                            rotation=(math.pi / 2, 0, 0))
        piston = context.active_object
        piston.name = "Piston"
        piston.mech.role = 'SLIDER'
        piston.mech.axis = 'Z'          # o cilindro foi girado: seu Z local aponta para +Y do mundo
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=base + Vector((0, 0.975, 0.12)))
        rod = context.active_object
        rod.name = "Connecting Rod"
        rod.scale = (0.08, 1.3, 0.05)
        rod.mech.role = 'ROD'
        context.view_layer.update()
        for o in (crank, piston, rod):
            solver.capture_rest(o)
        l = new_link(scene, 'CRANK', crank, piston)
        l.crank_radius = 0.35
        l.rod = rod
        l.rod_length = 0.0

        # bloco empurrado pela cremalheira (contato)
        rack_end = rack.matrix_world @ Vector((rack.mech.rack_length / 2 + 0.3, -0.2, 0))
        bpy.ops.mesh.primitive_cube_add(size=0.4, location=rack_end)
        block = context.active_object
        block.name = "Pushed_block"
        block.mech.role = 'SLIDER'
        block.mech.axis = 'X'
        solver.capture_rest(block)
        c = new_link(scene, 'CONTACT', rack, block)
        c.contact_mode = 'STAY'
        c.max_travel = 3.0
        c.contact_step = 0.05

        scene.cursor.location = cursor
        if scene.frame_end < 240:
            scene.frame_end = 240
        scene.frame_set(scene.frame_start)
        scene.mech.enabled = True
        self.report({'INFO'}, tr("Example created. Press Play (spacebar)."))
        return {'FINISHED'}


_classes = (
    MECH_OT_demo, MECH_OT_fix_old_meshes,
    MECH_OT_add_gear, MECH_OT_add_rack, MECH_OT_mesh_with_active, MECH_OT_detect,
    MECH_OT_add_link, MECH_OT_remove_link, MECH_OT_add_crank_markers,
    MECH_OT_capture_rest, MECH_OT_restore_rest, MECH_OT_refresh, MECH_OT_set_time_scale, MECH_OT_bake, MECH_OT_clear_bake,
)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
