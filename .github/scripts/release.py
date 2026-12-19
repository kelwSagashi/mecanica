"""Prepara uma release do addon: versão, changelog, zip e notas.

Uso (na action):
    python .github/scripts/release.py <bump>
bump: "patch", "minor", "major" (sobe a versão em bl_info) ou "atual" (publica a versão que já está lá).

Escreve em $GITHUB_OUTPUT: version, tag, skip (true se a tag já existe).
Gera dist/mecanica_blender.zip (instalação clássica, Blender 3.x/4.x) e dist/notes.md, atualiza
CHANGELOG.md e mantém a versão do blender_manifest.toml igual à do bl_info.
O pacote de extensão (Blender 4.2+) é gerado na action com `blender --command extension build`.
"""
import datetime
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "src" / "mecanica_blender"
INIT = ADDON / "__init__.py"
MANIFEST = ADDON / "blender_manifest.toml"
MANIFEST_RE = re.compile(r'^version\s*=\s*"[^"]*"', re.M)
PYGEARS = ROOT / "vendor" / "pygears"
CHANGELOG = ROOT / "CHANGELOG.md"
DIST = ROOT / "dist"
VERSION_RE = re.compile(r'("version"\s*:\s*\()(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(\))')

# Prefixo do commit (Conventional Commits) -> seção do changelog.
SECTIONS = [
    ("Adicionado", ("feat",)),
    ("Corrigido", ("fix",)),
    ("Desempenho", ("perf",)),
    ("Alterado", ("refactor", "style", "change")),
    ("Documentação", ("docs",)),
]
SKIP_TYPES = ("chore", "ci", "build", "test")


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def read_version():
    m = VERSION_RE.search(INIT.read_text(encoding="utf-8"))
    if not m:
        sys.exit("bl_info['version'] não encontrado em __init__.py")
    return tuple(int(m.group(i)) for i in (2, 3, 4))


def write_version(v):
    text = INIT.read_text(encoding="utf-8")
    text = VERSION_RE.sub(lambda m: f"{m.group(1)}{v[0]}, {v[1]}, {v[2]}{m.group(5)}", text, count=1)
    INIT.write_text(text, encoding="utf-8", newline="\n")
    write_manifest_version(v)


def write_manifest_version(v):
    if MANIFEST.exists():
        text = MANIFEST.read_text(encoding="utf-8")
        text = MANIFEST_RE.sub(f'version = "{v[0]}.{v[1]}.{v[2]}"', text, count=1)
        MANIFEST.write_text(text, encoding="utf-8", newline="\n")


def bump(v, kind):
    major, minor, patch = v
    if kind == "major":
        return (major + 1, 0, 0)
    if kind == "minor":
        return (major, minor + 1, 0)
    if kind == "patch":
        return (major, minor, patch + 1)
    return v


def previous_tag():
    tags = [t for t in git("tag", "--list", "v*", "--sort=-v:refname").splitlines() if t]
    return tags[0] if tags else None


def commit_lines(since):
    rng = f"{since}..HEAD" if since else "HEAD"
    log = git("log", rng, "--no-merges", "--pretty=format:%s\x1f%h")
    groups = {name: [] for name, _ in SECTIONS}
    other = []
    for line in filter(None, log.splitlines()):
        subject, sha = line.split("\x1f")
        if "[skip release]" in subject or subject.startswith("chore(release)"):
            continue
        m = re.match(r"^(\w+)(\([^)]*\))?(!)?:\s*(.+)$", subject)
        if m:
            kind, scope, _, text = m.groups()
            if kind in SKIP_TYPES:
                continue
            entry = "- " + (f"**{scope[1:-1]}:** " if scope else "") + f"{text} ({sha})"
            for name, kinds in SECTIONS:
                if kind in kinds:
                    groups[name].append(entry)
                    break
            else:
                other.append(entry)
        else:
            other.append(f"- {subject} ({sha})")
    out = []
    for name, _ in SECTIONS:
        if groups[name]:
            out += [f"### {name}", *groups[name], ""]
    if other:
        out += ["### Outros", *other, ""]
    return "\n".join(out).strip() or "- Sem mudanças registradas."


def update_changelog(version, body):
    today = datetime.date.today().isoformat()
    section = f"## [{version}] - {today}\n\n{body}\n"
    text = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.exists() else "# Changelog\n\n"
    if f"## [{version}]" in text:  # já escrita à mão: mantém
        start = text.index(f"## [{version}]")
        nxt = text.find("\n## [", start + 1)
        return text[start:nxt if nxt != -1 else None].split("\n", 1)[1].strip()
    idx = text.find("\n## [")
    text = text + "\n" + section if idx == -1 else text[:idx + 1] + section + "\n" + text[idx + 1:]
    CHANGELOG.write_text(text, encoding="utf-8", newline="\n")
    return body


def build_zip():
    DIST.mkdir(exist_ok=True)
    target = DIST / "mecanica_blender.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(ADDON.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                z.write(path, Path("mecanica_blender") / path.relative_to(ADDON))
        # antes do 4.2 o Blender não instala wheels: o pygears vai também como pasta
        for path in sorted(PYGEARS.iterdir()):
            if path.is_file():
                z.write(path, Path("mecanica_blender") / "pygears" / path.name)
    return target


def output(**kw):
    dest = os.environ.get("GITHUB_OUTPUT")
    lines = "".join(f"{k}={v}\n" for k, v in kw.items())
    if dest:
        with open(dest, "a", encoding="utf-8") as f:
            f.write(lines)
    print(lines, end="")


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "atual"
    if kind not in ("patch", "minor", "major", "atual"):
        sys.exit(f"bump inválido: {kind}")
    version = bump(read_version(), kind)
    vstr = ".".join(map(str, version))
    tag = f"v{vstr}"
    if git("tag", "--list", tag):
        print(f"A tag {tag} já existe: nada a publicar.")
        output(version=vstr, tag=tag, skip="true")
        return
    if kind != "atual":
        write_version(version)
    else:
        write_manifest_version(version)
    body = update_changelog(vstr, commit_lines(previous_tag()))
    build_zip()
    (DIST / "notes.md").write_text(
        f"{body}\n\n**Instalação**\n\n"
        f"- Blender 4.2 ou mais novo: baixe `mecanica_blender-{vstr}.zip` e arraste para o Blender, ou use "
        "*Edit > Preferences > Get Extensions > Install from Disk*.\n"
        "- Blender 3.x a 4.1: baixe `mecanica_blender.zip` e use *Edit > Preferences > Add-ons > Install...* "
        "(não descompacte).\n",
        encoding="utf-8",
    )
    output(version=vstr, tag=tag, skip="false")


if __name__ == "__main__":
    main()
