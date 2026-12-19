"""Idiomas do addon: os textos do código são em inglês e as traduções vão para o sistema de
tradução do Blender (Preferências > Interface > Idioma)."""
import bpy

from .locale_pt import PT

_LOCALES = ("pt_BR", "pt_PT")
# O Blender procura o rótulo dos operadores em "Operator" e o resto em "*". O contexto "Mechanics" é do addon:
# serve para palavras que o Blender já traduz com outro sentido ("Pitch", "Stroke", "Wall"...).
CONTEXT = "Mechanics"
_CONTEXTS = ("*", "Operator", CONTEXT)
# argumento das propriedades com palavras assim (o Blender 3.x ainda não aceita)
PROP_CTX = {"translation_context": CONTEXT} if bpy.app.version >= (4, 2, 0) else {}


def tr(text):
    """Traduz um texto montado pelo addon (com %s, %d...) para o idioma da interface.
    Textos passados direto para o layout ou para as propriedades o Blender já traduz sozinho."""
    return bpy.app.translations.pgettext_iface(text, CONTEXT)


def register():
    table = {(ctx, en): pt for en, pt in PT.items() for ctx in _CONTEXTS}
    bpy.app.translations.register(__package__, {loc: table for loc in _LOCALES})


def unregister():
    bpy.app.translations.unregister(__package__)
