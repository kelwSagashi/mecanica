"""Gera o wheel do pygears (gerador do perfil evolvente, do FreeCAD gears, LGPL) usado pela extensão.

Uso:
    python .github/scripts/build_wheel.py

Lê vendor/pygears/ e escreve src/mecanica_blender/wheels/. O resultado é sempre igual para o mesmo código.
"""
import base64
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "vendor" / "pygears"
WHEELS = ROOT / "src" / "mecanica_blender" / "wheels"
# O nome não é só "pygears" porque no PyPI existe outro projeto, sem relação, com esse nome.
NAME, VERSION = "pygears_involute", "1.0.0"

METADATA = f"""Metadata-Version: 2.1
Name: {NAME.replace("_", "-")}
Version: {VERSION}
Summary: Involute tooth profile generator from the FreeCAD gears workbench (module pygears)
Home-page: https://github.com/looooo/freecad.gears
License: LGPL-2.0-or-later
Requires-Dist: numpy
"""
WHEEL = """Wheel-Version: 1.0
Generator: mecanica build_wheel
Root-Is-Purelib: true
Tag: py3-none-any
"""


def build():
    info = f"{NAME}-{VERSION}.dist-info"
    files = [(f"pygears/{p.name}", p.read_bytes().replace(b"\r\n", b"\n")) for p in sorted(SOURCE.glob("*.py"))]
    files += [(f"{info}/LICENSE.txt", (SOURCE / "LICENSE.txt").read_bytes().replace(b"\r\n", b"\n")),
              (f"{info}/METADATA", METADATA.encode()), (f"{info}/WHEEL", WHEEL.encode())]
    record = "".join("%s,sha256=%s,%d\n" % (
        n, base64.urlsafe_b64encode(hashlib.sha256(d).digest()).rstrip(b"=").decode(), len(d)) for n, d in files)
    files.append((f"{info}/RECORD", (record + f"{info}/RECORD,,\n").encode()))
    WHEELS.mkdir(exist_ok=True)
    target = WHEELS / f"{NAME}-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            zi = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zi.create_system = 3
            z.writestr(zi, data)
    return target


if __name__ == "__main__":
    print(build())
