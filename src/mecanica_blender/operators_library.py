"""Presets de peça (todas as configurações, em JSON) e biblioteca de peças para usar em
outros projetos (malha + configurações + conexões entre as peças salvas)."""
import datetime
import json
import os
import re

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty

from . import generate, serial, solver

PRESET_DIR = "presets/mecanica/pecas"
LIBRARY_DIR = "presets/mecanica/biblioteca"
ENGINE_TAG = "mech_engine_root"


# ================================================================ pastas

def _prefs():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None


def _user_dir(sub):
    # Instalado como extensão (Blender 4.2+): usa a pasta de dados própria da extensão.
    if __package__.startswith("bl_ext.") and hasattr(bpy.utils, "extension_path_user"):
        return bpy.utils.extension_path_user(__package__, path=sub, create=True)
    try:
        path = bpy.utils.user_resource('SCRIPTS', path=sub, create=True)
    except TypeError:                                   # Blender antigo
        path = os.path.join(bpy.utils.user_resource('SCRIPTS'), sub)
        os.makedirs(path, exist_ok=True)
    return path


def preset_dir():
    return _user_dir(PRESET_DIR)


def library_dir():
    p = _prefs()
    if p is not None and p.library_path.strip():
        path = bpy.path.abspath(p.library_path.strip())
        os.makedirs(path, exist_ok=True)
        return path
    return _user_dir(LIBRARY_DIR)


def _slug(name):
    s = re.sub(r"[^\w\- ]+", "", name, flags=re.UNICODE).strip()
    return s or "peca"


# ================================================================ presets de peça

def piece_data(obj):
    return serial.to_dict(obj.mech, skip=serial.STATE)


def apply_piece_data(obj, data):
    """Aplica um preset a um objeto e refaz a malha uma vez só no fim."""
    from . import loops
    generate._busy.add(obj.name)
    loops_busy = loops._busy
    loops._busy = True
    try:
        serial.from_dict(obj.mech, data, skip=serial.STATE)
    finally:
        generate._busy.discard(obj.name)
        loops._busy = loops_busy
    if obj.type == 'MESH':
        if obj.data is not None and obj.mech.gen_kind != 'NONE' and not obj.data.get("mech_custom"):
            obj.data[generate.GEN_FLAG] = True
        generate.regenerate(obj, force=True)
    if loops.is_loop(obj):
        loops.update_loop(obj, rebuild=True)
    solver.invalidate()


def list_presets():
    d = preset_dir()
    out = []
    for f in sorted(os.listdir(d)):
        if f.lower().endswith(".json"):
            out.append((os.path.join(d, f), os.path.splitext(f)[0]))
    return out


def _read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


class MECH_OT_piece_preset_save(bpy.types.Operator):
    """Salva todas as configurações da peça ativa como um preset (dentes, corpo, seções do eixo,
    laterais, movimento...). Fica disponível em todos os projetos"""
    bl_idname = "mech.piece_preset_save"
    bl_label = "Salvar preset da peça"

    name: StringProperty(name="Nome", default="Minha peça")

    @classmethod
    def poll(cls, context):
        return context.active_object is not None

    def invoke(self, context, event):
        self.name = context.active_object.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        obj = context.active_object
        path = os.path.join(preset_dir(), _slug(self.name) + ".json")
        data = dict(version=2, name=self.name, kind=obj.mech.gen_kind, role=obj.mech.role,
                    saved=datetime.datetime.now().isoformat(timespec="seconds"), mech=piece_data(obj))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(serial.dumps(data))
        self.report({'INFO'}, "Preset salvo: %s" % self.name)
        return {'FINISHED'}


class MECH_OT_piece_preset_apply(bpy.types.Operator):
    """Aplica o preset nas peças selecionadas (a ativa primeiro)"""
    bl_idname = "mech.piece_preset_apply"
    bl_label = "Aplicar preset"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.active_object is not None

    def execute(self, context):
        try:
            data = _read_json(self.filepath)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, "Não consegui ler o preset: %s" % e)
            return {'CANCELLED'}
        objs = [context.active_object] + [o for o in context.selected_objects if o is not context.active_object]
        for o in objs:
            apply_piece_data(o, data.get("mech", {}))
        self.report({'INFO'}, "Preset '%s' aplicado em %d peça(s)" % (data.get("name", "?"), len(objs)))
        return {'FINISHED'}


class MECH_OT_piece_preset_remove(bpy.types.Operator):
    """Apaga este preset (o arquivo some da pasta de presets)"""
    bl_idname = "mech.piece_preset_remove"
    bl_label = "Apagar preset"

    filepath: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if os.path.isfile(self.filepath) and os.path.dirname(os.path.abspath(self.filepath)) == \
                os.path.abspath(preset_dir()):
            os.remove(self.filepath)
        return {'FINISHED'}


class MECH_OT_add_from_preset(bpy.types.Operator):
    """Adiciona uma peça nova, já com as configurações do preset, no cursor 3D"""
    bl_idname = "mech.add_from_preset"
    bl_label = "Adicionar peça do preset"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        try:
            data = _read_json(self.filepath)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, "Não consegui ler o preset: %s" % e)
            return {'CANCELLED'}
        name = data.get("name", "Peça")
        me = bpy.data.meshes.new(name)
        me[generate.GEN_FLAG] = True
        obj = bpy.data.objects.new(name, me)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location
        for o in context.view_layer.objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        apply_piece_data(obj, data.get("mech", {}))
        context.view_layer.update()
        if obj.mech.role != 'NONE':
            solver.capture_rest(obj)
            solver.get_state(context.scene).written[obj.name] = obj.matrix_basis.copy()
        return {'FINISHED'}


class MECH_MT_piece_presets(bpy.types.Menu):
    """Aplicar um preset na peça ativa"""
    bl_label = "Presets da peça"

    def draw(self, context):
        layout = self.layout
        items = list_presets()
        if not items:
            layout.label(text="Nenhum preset salvo ainda (use +)")
        for path, name in items:
            layout.operator("mech.piece_preset_apply", text=name, icon='PRESET').filepath = path
        layout.separator()
        layout.operator("mech.piece_preset_save", text="Salvar a peça ativa como preset...", icon='ADD')
        if items:
            layout.menu("MECH_MT_piece_presets_remove", icon='TRASH')
        layout.operator("mech.open_folder", text="Abrir a pasta de presets", icon='FILE_FOLDER').which = 'PRESETS'


class MECH_MT_piece_presets_remove(bpy.types.Menu):
    bl_label = "Apagar preset"

    def draw(self, context):
        for path, name in list_presets():
            self.layout.operator("mech.piece_preset_remove", text=name, icon='X').filepath = path


class MECH_MT_add_presets(bpy.types.Menu):
    """Shift+A > Mecânica > Presets de peça"""
    bl_label = "Presets de peça"

    def draw(self, context):
        layout = self.layout
        items = list_presets()
        if not items:
            layout.label(text="Nenhum preset (salve em Peça ativa > Presets)")
        for path, name in items:
            layout.operator("mech.add_from_preset", text=name, icon='PRESET').filepath = path


# ================================================================ biblioteca

class MECH_LibraryItem(bpy.types.PropertyGroup):
    file: StringProperty()
    category: StringProperty()
    description: StringProperty()
    count: IntProperty()
    kind: StringProperty()
    saved: StringProperty()


def _gather(objs):
    """Objetos selecionados + filhos (todos os níveis) + peças do mesmo motor."""
    out = []
    seen = set()

    def add(o):
        if o.name in seen:
            return
        seen.add(o.name)
        out.append(o)
        for c in o.children:
            add(c)
    for o in objs:
        add(o)
    roots = {o.get(ENGINE_TAG) for o in out if o.get(ENGINE_TAG)} | \
            {o.name for o in out if getattr(o, "mech_engine", None) and o.mech_engine.is_engine}
    for o in bpy.data.objects:
        if o.get(ENGINE_TAG) in roots or o.name in roots:
            add(o)
    # rodas de corrente/correia selecionadas junto com a corrente
    for o in list(out):
        if o.type == 'MESH' and o.mech.loop_kind in {'CHAIN', 'BELT'}:
            for lw in o.mech.loop_wheels:
                if lw.obj is not None:
                    add(lw.obj)
    return out


def scan_library(wm):
    items = wm.mech_library
    items.clear()
    d = library_dir()
    for f in sorted(os.listdir(d), key=str.lower):
        if not f.lower().endswith(".json"):
            continue
        path = os.path.join(d, f)
        try:
            meta = _read_json(path)
        except (OSError, ValueError):
            continue
        blend = os.path.join(d, meta.get("blend", os.path.splitext(f)[0] + ".blend"))
        if not os.path.isfile(blend):
            continue
        it = items.add()
        it.name = meta.get("name", os.path.splitext(f)[0])
        it.file = path
        it.category = meta.get("category", "")
        it.description = meta.get("description", "")
        it.count = len(meta.get("objects", []))
        it.kind = meta.get("kind", "")
        it.saved = meta.get("saved", "")
    wm.mech_library_active = min(wm.mech_library_active, max(len(items) - 1, 0))


class MECH_OT_library_refresh(bpy.types.Operator):
    """Relê a pasta da biblioteca"""
    bl_idname = "mech.library_refresh"
    bl_label = "Atualizar biblioteca"

    def execute(self, context):
        scan_library(context.window_manager)
        return {'FINISHED'}


class MECH_OT_library_save(bpy.types.Operator):
    """Salva as peças selecionadas na biblioteca (malha, configurações e as conexões entre elas),
    para inserir em qualquer outro projeto. Filhos e peças do mesmo motor vão junto"""
    bl_idname = "mech.library_save"
    bl_label = "Salvar na biblioteca"

    name: StringProperty(name="Nome", default="")
    category: StringProperty(name="Categoria", default="Geral",
                             description="Ex.: Engrenagens, Embreagem, Motor, Eixos")
    description: StringProperty(name="Descrição", default="")
    overwrite: BoolProperty(name="Substituir se já existir", default=False)

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def invoke(self, context, event):
        a = context.active_object or context.selected_objects[0]
        if not self.name:
            self.name = a.name
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "name")
        layout.prop(self, "category")
        layout.prop(self, "description")
        layout.prop(self, "overwrite")
        n = len(_gather(context.selected_objects))
        layout.label(text="%d objeto(s) vão para a biblioteca" % n, icon='INFO')

    def execute(self, context):
        objs = _gather(context.selected_objects)
        if not objs:
            return {'CANCELLED'}
        d = library_dir()
        slug = _slug(self.name)
        jpath = os.path.join(d, slug + ".json")
        if os.path.exists(jpath) and not self.overwrite:
            self.report({'ERROR'}, "Já existe '%s' na biblioteca (marque 'Substituir')" % self.name)
            return {'CANCELLED'}
        bpath = os.path.join(d, slug + ".blend")
        names = {o.name for o in objs}
        # conexões entre as peças salvas
        links = []
        for l in context.scene.mech.links:
            refs = [getattr(l, k, None) for k in ("source", "target", "rod", "pin_object", "wrist_object",
                                                  "bearing_outer", "loop_owner")]
            used = [o for o in refs if o is not None]
            if used and all(o.name in names for o in used):
                links.append(serial.to_dict(l))
        active = context.active_object if context.active_object in objs else objs[0]
        roots = [o.name for o in objs if o.parent is None or o.parent.name not in names]
        ref = active.matrix_world.translation
        bpy.data.libraries.write(bpath, set(objs), fake_user=True, compress=True)
        meta = dict(version=2, name=self.name, category=self.category.strip() or "Geral",
                    description=self.description, blend=os.path.basename(bpath),
                    objects=[o.name for o in objs], roots=roots, active=active.name,
                    origin=list(ref), kind=active.mech.gen_kind if active.type == 'MESH' else active.type,
                    links=links, saved=datetime.datetime.now().isoformat(timespec="seconds"),
                    blender=bpy.app.version_string)
        with open(jpath, "w", encoding="utf-8") as fh:
            fh.write(serial.dumps(meta))
        scan_library(context.window_manager)
        self.report({'INFO'}, "'%s' salvo na biblioteca (%d objetos)" % (self.name, len(objs)))
        return {'FINISHED'}


def insert_item(context, json_path, location=None):
    """Insere um item da biblioteca na cena. Retorna a lista de objetos novos."""
    meta = _read_json(json_path)
    d = os.path.dirname(json_path)
    bpath = os.path.join(d, meta.get("blend", os.path.splitext(os.path.basename(json_path))[0] + ".blend"))
    wanted = meta.get("objects", [])
    with bpy.data.libraries.load(bpath, link=False) as (data_from, data_to):
        data_to.objects = [n for n in wanted if n in data_from.objects]
    new = {}
    got_names = [n for n in wanted if n in data_from.objects]
    for old, o in zip(got_names, data_to.objects):
        if o is not None:
            new[old] = o
    coll = bpy.data.collections.new(meta.get("name", "Peça"))
    context.scene.collection.children.link(coll)
    for o in new.values():
        coll.objects.link(o)
        o.use_fake_user = False
    # nomes do motor (o Empty raiz pode ter sido renomeado)
    for o in new.values():
        tag = o.get(ENGINE_TAG)
        if tag and tag in new:
            o[ENGINE_TAG] = new[tag].name
    # posição: o item vai para o cursor 3D
    if location is not None:
        from mathutils import Matrix, Vector
        delta = Vector(location) - Vector(meta.get("origin", (0, 0, 0)))
        T = Matrix.Translation(delta)
        for old in meta.get("roots", []):
            o = new.get(old)
            if o is not None:
                o.matrix_world = T @ o.matrix_world
    context.view_layer.update()
    # conexões entre as peças
    scene = context.scene

    def resolve(ref):
        return new.get(ref) if ref else None
    for ld in meta.get("links", []):
        l = scene.mech.links.add()
        serial.from_dict(l, ld, resolve)
        l.uid = scene.mech.next_uid
        scene.mech.next_uid += 1
        if l.source is None or l.target is None:
            scene.mech.links.remove(len(scene.mech.links) - 1)
    st = solver.get_state(scene)
    for o in new.values():
        if o.type == 'MESH' and o.mech.role not in {'NONE', 'ROD'}:
            solver.capture_rest(o)
        st.written[o.name] = o.matrix_basis.copy()
    try:
        solver.capture_attach_all(scene)
    except AttributeError:
        pass
    solver.invalidate()
    for o in context.view_layer.objects:
        o.select_set(False)
    for o in new.values():
        try:
            o.select_set(True)
        except RuntimeError:
            pass
    act = new.get(meta.get("active"))
    if act is not None:
        context.view_layer.objects.active = act
    return list(new.values())


class MECH_OT_library_insert(bpy.types.Operator):
    """Insere o item da biblioteca no cursor 3D, com as conexões entre as peças"""
    bl_idname = "mech.library_insert"
    bl_label = "Inserir da biblioteca"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        path = self.filepath
        if not path:
            wm = context.window_manager
            if not len(wm.mech_library):
                return {'CANCELLED'}
            path = wm.mech_library[wm.mech_library_active].file
        try:
            objs = insert_item(context, path, context.scene.cursor.location)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, "Não consegui inserir: %s" % e)
            return {'CANCELLED'}
        self.report({'INFO'}, "%d objeto(s) inserido(s)" % len(objs))
        return {'FINISHED'}


class MECH_OT_library_remove(bpy.types.Operator):
    """Apaga o item escolhido da biblioteca (os arquivos dele na pasta da biblioteca)"""
    bl_idname = "mech.library_remove"
    bl_label = "Apagar da biblioteca"

    @classmethod
    def poll(cls, context):
        return len(context.window_manager.mech_library) > 0

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        wm = context.window_manager
        it = wm.mech_library[wm.mech_library_active]
        d = os.path.abspath(library_dir())
        try:
            meta = _read_json(it.file)
        except (OSError, ValueError):
            meta = {}
        for p in (it.file, os.path.join(os.path.dirname(it.file), meta.get("blend", ""))):
            if p and os.path.isfile(p) and os.path.dirname(os.path.abspath(p)) == d:
                os.remove(p)
        scan_library(wm)
        return {'FINISHED'}


class MECH_OT_open_folder(bpy.types.Operator):
    """Abre a pasta no gerenciador de arquivos"""
    bl_idname = "mech.open_folder"
    bl_label = "Abrir pasta"

    which: EnumProperty(items=[('LIBRARY', "Biblioteca", ""), ('PRESETS', "Presets", "")], default='LIBRARY')

    def execute(self, context):
        path = library_dir() if self.which == 'LIBRARY' else preset_dir()
        bpy.ops.wm.path_open(filepath=path)
        return {'FINISHED'}


class MECH_UL_library(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.label(text=item.name, icon='ASSET_MANAGER' if hasattr(bpy.types, "AssetLibraryReference") else 'FILE_BLEND')
        sub = row.row()
        sub.alignment = 'RIGHT'
        sub.label(text=item.category)

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flt = [self.bitflag_filter_item] * len(items)
        cat = context.window_manager.mech_library_category
        txt = self.filter_name.lower()
        for i, it in enumerate(items):
            if (cat and cat != '*' and it.category != cat) or \
                    (txt and txt not in (it.name + " " + it.description + " " + it.category).lower()):
                flt[i] = 0
        order = sorted(range(len(items)), key=lambda i: (items[i].category.lower(), items[i].name.lower()))
        neworder = [0] * len(items)
        for pos, i in enumerate(order):
            neworder[i] = pos
        return flt, neworder


_cat_cache = []


def _categories(self, context):
    cats = sorted({it.category for it in context.window_manager.mech_library if it.category}, key=str.lower)
    _cat_cache[:] = [('*', "Todas", "")] + [(c, c, "") for c in cats]   # o Blender precisa das strings vivas
    return _cat_cache


class MECH_MT_add_library(bpy.types.Menu):
    """Shift+A > Mecânica > Biblioteca"""
    bl_label = "Biblioteca"

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        if not len(wm.mech_library):
            scan_library_safe()
        items = sorted(wm.mech_library, key=lambda it: (it.category.lower(), it.name.lower()))
        if not items:
            layout.label(text="Biblioteca vazia (Mecânica > Biblioteca > Salvar)")
        cat = None
        for it in items:
            if it.category != cat:
                cat = it.category
                layout.label(text=cat or "Geral", icon='FILE_FOLDER')
            layout.operator("mech.library_insert", text="   " + it.name).filepath = it.file


def scan_library_safe():
    try:
        scan_library(bpy.context.window_manager)
    except Exception:
        pass


def _initial_scan():
    scan_library_safe()
    return None


class MECH_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    library_path: StringProperty(name="Pasta da biblioteca", subtype='DIR_PATH', default="",
                                 description="Vazio = pasta padrão do Blender (scripts/presets/mecanica/biblioteca). "
                                             "Use uma pasta sua para compartilhar entre computadores")

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "library_path")
        layout.label(text="Pasta atual: " + library_dir())
        layout.label(text="Presets de peça: " + preset_dir())


_classes = (MECH_AddonPreferences, MECH_LibraryItem, MECH_OT_piece_preset_save, MECH_OT_piece_preset_apply,
            MECH_OT_piece_preset_remove, MECH_OT_add_from_preset, MECH_MT_piece_presets,
            MECH_MT_piece_presets_remove, MECH_MT_add_presets, MECH_OT_library_refresh, MECH_OT_library_save,
            MECH_OT_library_insert, MECH_OT_library_remove, MECH_OT_open_folder, MECH_UL_library,
            MECH_MT_add_library)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.mech_library = CollectionProperty(type=MECH_LibraryItem)
    bpy.types.WindowManager.mech_library_active = IntProperty(default=0)
    bpy.types.WindowManager.mech_library_category = EnumProperty(name="Categoria", items=_categories)
    try:
        bpy.app.timers.register(_initial_scan, first_interval=0.5)
    except Exception:
        pass


def unregister():
    for k in ("mech_library", "mech_library_active", "mech_library_category"):
        if hasattr(bpy.types.WindowManager, k):
            delattr(bpy.types.WindowManager, k)
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
