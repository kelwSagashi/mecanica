"""Guardar e restaurar propriedades do addon (PropertyGroups) em dicionários/JSON.

Percorre todas as propriedades, inclusive listas (seções do eixo, rodas da corrente...),
grupos dentro de grupos e ponteiros para objetos (por nome, ou por uma função de mapeamento).
Propriedades 'virtuais' (calculadas a partir de outras) não são guardadas."""
import json

import bpy

# propriedades calculadas (get/set) que não devem ser guardadas: o valor vem das outras
VIRTUAL = {
    "d_radius", "d_addendum", "d_dedendum", "di_radius", "di_addendum", "di_dedendum",
    "g_radius", "g_addendum", "g_dedendum", "tooth_mode",
    "cl_gear_radius", "cl_gear_addendum", "cl_gear_dedendum", "cl_gear2_radius", "cl_gear2_addendum",
    "cl_gear2_dedendum",
}
SKIP = {"rna_type", "name"}
# estado da simulação / da cena que não faz sentido levar para outra peça
STATE = {"rest_valid", "rest_matrix", "pending_mesh", "loop_status", "shaft_active", "loop_active",
         "act_up", "act_down", "act_dup", "act_del", "drum_active"}


def _plain(v):
    if hasattr(v, "__len__") and not isinstance(v, str):
        return [_plain(x) for x in v]
    return v


def _is_id(p):
    ft = getattr(p, "fixed_type", None)
    cls = getattr(bpy.types, ft.identifier, None) if ft is not None else None
    try:
        return cls is not None and issubclass(cls, bpy.types.ID)
    except TypeError:
        return False


def to_dict(struct, obj_ref=None, skip=()):
    """obj_ref(obj) -> valor guardado para um ponteiro de objeto (padrão: o nome)."""
    out = {}
    for p in struct.bl_rna.properties:
        k = p.identifier
        if k in SKIP or k in VIRTUAL or k in skip:
            continue
        try:
            if p.type == 'POINTER':
                v = getattr(struct, k)
                if _is_id(p):
                    out[k] = {"__obj__": (obj_ref(v) if obj_ref else (v.name if v is not None else None))}
                elif v is not None:
                    out[k] = to_dict(v, obj_ref, skip)
            elif p.type == 'COLLECTION':
                out[k] = {"__list__": [to_dict(item, obj_ref, skip) for item in getattr(struct, k)]}
            elif p.is_readonly:
                continue
            else:
                v = getattr(struct, k)
                if p.type == 'ENUM' and p.is_enum_flag:
                    v = sorted(v)
                out[k] = _plain(v)
        except (AttributeError, TypeError, RuntimeError):
            continue
    return out


def from_dict(struct, data, obj_resolve=None, skip=()):
    """Aplica um dicionário de to_dict. obj_resolve(valor) -> objeto (padrão: pelo nome)."""
    if not data:
        return
    props = {p.identifier: p for p in struct.bl_rna.properties}
    # primeiro os valores simples, depois grupos e listas (que podem depender deles)
    for k, v in sorted(data.items(), key=lambda kv: isinstance(kv[1], dict)):
        p = props.get(k)
        if p is None or k in SKIP or k in VIRTUAL or k in skip:
            continue
        try:
            if isinstance(v, dict) and "__obj__" in v:
                ref = v["__obj__"]
                o = obj_resolve(ref) if obj_resolve else (bpy.data.objects.get(ref) if ref else None)
                setattr(struct, k, o)
            elif isinstance(v, dict) and "__list__" in v:
                coll = getattr(struct, k)
                coll.clear()
                for item in v["__list__"]:
                    from_dict(coll.add(), item, obj_resolve, skip)
            elif isinstance(v, dict):
                from_dict(getattr(struct, k), v, obj_resolve, skip)
            elif not p.is_readonly:
                if p.type == 'ENUM' and p.is_enum_flag:
                    v = set(v)
                setattr(struct, k, v)
        except (AttributeError, TypeError, ValueError, RuntimeError):
            continue


def dumps(d):
    return json.dumps(d, ensure_ascii=False, indent=1)


def loads(s):
    return json.loads(s)
