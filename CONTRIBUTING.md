# Como contribuir

Obrigado pelo interesse no **Mecânica Automática**! Este guia explica como preparar o ambiente, as regras do
projeto e como as versões são publicadas.

## Ambiente

1. Instale o **Blender 3.4** ou mais novo (o addon é testado no 3.4.1).
2. Faça um fork e clone o repositório.
3. O código do addon fica em `src/mecanica_blender/`. Para testar, copie essa pasta para a pasta de addons do
   Blender (no Windows, `%APPDATA%\Blender Foundation\Blender\3.4\scripts\addons\`) ou gere o zip:

   ```bash
   python .github/scripts/release.py atual   # gera dist/mecanica_blender.zip
   ```

   > Esse comando também mexe no `CHANGELOG.md`. Desfaça com `git checkout CHANGELOG.md` se for só um teste.

4. No Blender: *Edit > Preferences > Add-ons*, ative **"Animation: Mecânica Automática"** e reinicie o Blender
   sempre que trocar os arquivos.

## Estrutura

| Arquivo | Papel |
|---|---|
| `properties.py` | PropertyGroups (`obj.mech`, `scene.mech`, vínculos) |
| `solver.py` | Solver cinemático que move as peças pela timeline |
| `generate.py` | Gera e refaz as malhas de cada tipo de peça |
| `gears.py`, `parts.py`, `shift.py`, `valvetrain.py`, `loops.py`, `springs.py`, `wheels.py`, `clutch.py` | Geometria das peças |
| `operators_*.py` | Operadores (menus *Shift+A > Mecânica* e botões) |
| `ui.py` | Painéis da aba **Mecânica** na barra lateral |
| `i18n.py`, `locale_pt.py` | Tradução: função `tr()` e os textos em português |
| `wheels/` | Wheel do `pygears`, exigido pelo extensions.blender.org |
| `vendor/pygears/` (raiz do repositório) | Código do gerador do perfil dos dentes (FreeCAD gears, LGPL) |

## Regras do projeto

- **Textos da interface em inglês no código, com tradução para português.** O extensions.blender.org exige inglês
  por padrão. Escreva o texto em inglês e acrescente a tradução em `locale_pt.py`. Textos montados com `%s`/`%d`
  precisam de `tr("...") % valor`; os passados direto (`text="..."`, `name="..."`) o Blender traduz sozinho.
- **Nomes de objetos e malhas em inglês**, sem tradução.
- **Não mexer em `sys.modules`** nem refazer malhas sozinho ao abrir um arquivo (regras do extensions.blender.org).
- **Não quebrar arquivos existentes.** Propriedade nova precisa de um valor padrão que reproduza o comportamento
  antigo. Malhas de arquivos antigos não podem mudar sozinhas ao abrir o arquivo, a menos que seja a correção de
  um erro.
- **Tudo acessível por menu ou botão.** Não dependa só de atalhos de teclado.
- Ao mudar geometria, confira que a malha gerada continua **fechada** (sem arestas não-manifold) e que arquivos
  antigos abrem iguais.
- Não altere os arquivos dentro de `vendor/pygears/` sem manter o cabeçalho de licença deles. Depois de mudar algo
  lá, rode `python .github/scripts/build_wheel.py` para refazer o wheel.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/pt-br/). O changelog é gerado a partir deles:

| Prefixo | Seção do changelog |
|---|---|
| `feat:` | Adicionado |
| `fix:` | Corrigido |
| `perf:` | Desempenho |
| `refactor:` / `style:` | Alterado |
| `docs:` | Documentação |
| `chore:` / `ci:` / `build:` / `test:` | não aparece |

Exemplos: `feat(motor): adiciona estator e magneto`, `fix(câmbio): garfo atravessava a engrenagem`.
Um escopo entre parênteses aparece em negrito no changelog. Commits sem prefixo entram em "Outros".

## Pull requests

1. Crie uma branch a partir da `main`.
2. Descreva o que mudou e como testar (de preferência com uma captura de tela ou vídeo curto).
3. **Não** suba a versão em `__init__.py` no seu PR: isso é feito na release.

## Versões e releases

As versões seguem o [Versionamento Semântico](https://semver.org/lang/pt-BR/) e ficam em
`bl_info["version"]` (`src/mecanica_blender/__init__.py`). A action **Release**
(`.github/workflows/release.yml`) publica uma versão nova de duas formas:

- **Manual:** *Actions > Release > Run workflow* e escolha `patch`, `minor` ou `major` (ou `atual` para publicar
  a versão que já está no `__init__.py`).
- **Automática:** um push na `main` que muda a versão no `__init__.py`.

A versão também fica no `blender_manifest.toml` (usado pelas extensões do Blender 4.2+); a action mantém
as duas iguais. A action sobe a versão, escreve a seção nova do `CHANGELOG.md` com os commits desde a última tag, cria a tag
`vX.Y.Z` e publica a Release com dois pacotes: `mecanica_blender-X.Y.Z.zip` (extensão, Blender 4.2+, gerado com
`blender --command extension build`) e `mecanica_blender.zip` (addon clássico, Blender 3.x).

### Publicar no extensions.blender.org

1. Rode a action **Release** e baixe o `mecanica_blender-X.Y.Z.zip` da Release.
2. Em <https://extensions.blender.org/submit/> (com sua conta Blender ID), envie esse zip.
3. Na primeira vez, preencha a página da extensão (descrição, ícone `docs/icon/icon.png` de 256×256, imagem de destaque `docs/icon/featured.png` de 1920×1080 e capturas de tela de `docs/images`) e aguarde a revisão.
4. Nas versões seguintes, envie o zip novo em *Manage Extension > Upload New Version*.

Para validar antes de enviar: `blender --command extension validate src/mecanica_blender` (Blender 4.2+).

## Licença

Ao contribuir, você concorda que sua contribuição será distribuída sob a [GNU GPL v3 ou posterior](LICENSE).
