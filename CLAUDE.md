# mecanica_blender — contexto para o Claude Code

Addon de Blender (textos em **inglês** no código, com tradução para português em `locale_pt.py`) para física mecânica: engrenagens, eixos, virabrequim/motor,
rolamentos, correntes/correias, embreagem, câmbio (trambulador, garfos, eixo de câmbio, garra, alavanca
limitadora), rodas/pneus e comando de válvulas. Um solver cinemático move tudo ao vivo pela timeline.

Versão atual: **1.23.0** (`__init__.py` → `bl_info["version"]`).

## Regras do usuário (obrigatórias)
- **Responder sempre em português.**
- **Não quebrar projetos existentes**: "Tem que funcionar com projetos que já existem, essa alteração não deve
  quebrar projetos, apenas corrigir". Propriedade nova → valor padrão que reproduz o comportamento antigo,
  a menos que o antigo esteja errado (aí é correção). Malhas antigas não podem mudar sozinhas sem motivo.
- **Atalhos de teclado conflitam** no Blender do usuário: tudo tem que estar acessível por **menus/botões**.
- **Nunca abrir/ler** os arquivos de códigos de recuperação em `C:\development`
  (`github-recovery-codes.txt`, `PyPI-Recovery-Codes-*.txt`).
- Apagar arquivos só com permissão.
- Quando o usuário mandar foto/esboço de uma peça, **copiar o formato da foto**. Não inventar mecanismo
  "equivalente". Na dúvida, perguntar antes de construir (ver histórico da garra abaixo).

## Onde ficam as coisas
- Código-fonte: `C:\development\mecanica_blender\src\mecanica_blender\`
- Cópia instalada (Blender 3.4):
  `C:\Users\kelwp\AppData\Roaming\Blender Foundation\Blender\3.4\scripts\addons\mecanica_blender\`
- Zip para instalar: `C:\development\mecanica_blender\mecanica_blender.zip`
  (`zip -qr mecanica_blender.zip mecanica_blender -x "*__pycache__*"`)
- Modelo do usuário: `C:\development\motor-assembly\art\factor150\mecanica_150cc_engine.blend`
  (motor Factor 150: diâmetro 80 mm, curso 80 mm, biela 0,14 m)
- Ao terminar uma mudança: copiar os .py alterados para **as duas pastas** (fonte e addons do Blender 3.4),
  refazer o zip e subir a versão em `__init__.py`. O usuário reinicia o Blender para carregar.
- Também instalado na pasta de addons: `blender_mcp.py` (add-on "MCP for Blender" 2.7, de ahujasid/blender-mcp).

## Arquitetura
| Arquivo | Papel |
|---|---|
| `properties.py` | Todas as PropertyGroups (`obj.mech`, `scene.mech`, links). Prefixos por peça: `dr_` trambulador, `fk_` garfo, `ss_` eixo de câmbio, `sc_` garra de seleção, `st_` alavanca limitadora, `sp_` mola, `vt_` comando de válvulas, `wh_` roda/polia, `cl`… embreagem |
| `generate.py` | `regenerate(obj, force)` despacha por `obj.mech.gen_kind`; `generate._busy` suprime updates; marca GEN_FLAG na malha; `fix_old_meshes` (MESH_REV) refaz malhas antigas só pelo botão "Corrigir malhas antigas" (o extensions.blender.org não aceita refazer ao abrir) |
| `solver.py` | Solver cinemático: 1 grau de liberdade por peça, `q` relativo à matriz de repouso. `FrameEval` (`fe.q`, `fe.set_q`, `fe.frame`); links (GEAR, COAXIAL, ATTACH, KINEMATIC, CAM, ROCKER, DETENT, SHIFT…); pré-passo `SHIFT_LINKS` com `_do_shift(fe, l)`; `parent_matrix(obj, fe) @ get_rest(obj)`, `capture_rest`, `dof_kind`, `world_axis` |
| `parts.py` | Geometria de motor/transmissão. `_extrude` **não solda** → chamar `bmesh.ops.remove_doubles` antes de `_finish`. Atenção: depois de apagar vértices o bmesh reaproveita memória, então para pegar "só os vértices novos" use `set(bm.verts)` antes/depois, **nunca** `bm.verts[n:]` |
| `gears.py` | Engrenagens evolventes, `_layered_solid`, `star_loop` (corrigido no ponto em 2π), `window_holes` |
| `shift.py` | Trambulador (estrela, rolamentos), garfo, eixo de câmbio (braço, janelas, orelhas, mola de retorno), garra de seleção, alavanca limitadora, catraca do pedal (`pedal_drum_position`), `detent_angle`, `torsion_path` (mola de torção com 2 pernas), `_tube_along` (arame com referencial transportado) |
| `operators_shift.py` | `make_claw`, `make_stopper`, `MECH_OT_add_shift_shaft`, `MECH_OT_add_shift_claw`, `MECH_OT_add_stopper`, `MECH_OT_refresh_custom_mesh` |
| `springs.py` | Mola helicoidal (peça SPRING): base na origem, topo segue um ponto alvo (`sp_target*`); ponta fixa posicionável (`sp_anchor*`) com a mola se virando para o alvo |
| `operators_engine.py` | `rebuild_engine` apaga e recria os objetos do motor (ENGINE_TAG `mech_engine_root`, ENGINE_KEY), preservando vínculos do usuário, seleção e edições do usuário (`_user_changes` contra `o["mech_auto"]`); use `_suspend_rebuild` para mudar várias propriedades de uma vez |
| `valvetrain.py` | Comando de válvulas (folga no ciclo de 720°, came/balancim, acionamento corrente/correia/engrenagem, lado NEG/POS) |
| `loops.py` | Corrente/correia; handlers precisam de `@persistent` |
| `i18n.py`, `locale_pt.py` | Idiomas: `tr()` para textos montados com `%`; textos passados direto o Blender traduz sozinho. Todo texto novo: inglês no código + português em `locale_pt.py` |
| `wheels/` | Wheel do `pygears` (código em `vendor/pygears/`, refazer com `.github/scripts/build_wheel.py`). O zip clássico leva também a pasta `pygears/` |
| `ui.py` | Painéis (aba "Mechanics"/"Mecânica" na barra lateral). Helper `_props(layout, m, nomes, título)` |

## Estado do câmbio (o que o usuário pediu e decidiu)
- **Garfos**: uma haste por eixo (o garfo da 3ª do eixo principal numa haste, os outros 2 na outra); a distância
  entre as hastes é **exatamente o diâmetro do trambulador**; origem do garfo no centro da garra; braço com
  largura na base e na ponta.
- **Trambulador**: estrela com pontas (POINTED/ROUND), vale do neutro configurável, furos, furo central,
  pinos-guia; rolamento com deslocamento (`dr_brg_off`); acionamento por pedal (catraca).
- **Alavanca limitadora**: placa entre o tambor e a estrela, pivô por fora (não passa por cima dos pinos), mola
  de tração com ponta fixa posicionável.
- **Eixo de câmbio**: braço com janelas (formatos, várias, sem tamanho mínimo), orelhas (linguetas) na ponta
  das janelas ou na borda, mola de retorno de **2 pernas** que abraçam a orelha, com abertura ajustável e espaço
  entre voltas ajustável; pedal/alavanca com lado e inclinação; **malha própria do braço** (`ss_arm_custom`).
- **Garra de seleção** (histórico importante):
  - O usuário **rejeitou**: "C com dois ganchos e duas molinhas", "chapa dobrada em U" e "gancho fino em volta do
    pino".
  - A versão atual (1.22.0) é uma placa grossa em C (corpo no pino, boca de fundo redondo para a frente,
    mandíbula curta e comprida com ponta virada), do mesmo lado do braço que a mola do eixo, com mola de torção
    de 2 pernas entre braço e garra.
  - O usuário ainda **não confirmou** que esse formato está certo; a referência é a foto de fundo branco da garra
    real (placa grossa em forma de "C").
  - Existe **malha própria da garra** (`sc_custom`): origem = pino, +X = boca.

## Pedido em aberto
"Adicione um **estator** e **magneto** ao motor que está montado na cena, use a ferramenta 'mecanica'."
- O addon **ainda não tem** peças de estator/magneto. Elas precisam ser criadas como tipos novos (`gen_kind`),
  com painel e operador.
- O magneto (volante com ímãs) gira junto com o virabrequim (vínculo COAXIAL/ATTACH ao virabrequim). O estator
  (núcleo com bobinas) fica parado, dentro do magneto.
- Na Factor 150 o magneto fica do lado esquerdo do virabrequim, do lado oposto à embreagem. Confirmar o lado com
  o usuário pela cena.
- Depois, montar no motor do arquivo do usuário.

## Blender MCP
- O usuário configurou um servidor MCP do Blender. As chamadas feitas pela sessão anterior (claude.ai) ficaram
  sem resposta. Verificar se o servidor está rodando e se o Blender aberto está conectado antes de usar.
- O Blender do usuário é o **3.4.1**.

## Testes
Os testes da sessão anterior rodavam num ambiente com `bpy` 4.2 via pip (fora da máquina do usuário).
Verificações usadas:
- malha fechada (nenhuma aresta não-manifold) em cada peça gerada;
- catraca do pedal N→2→3→2→N→1;
- limitador sobe no pico (≈ 6–7°) e a mola estica;
- folga mínima válvula/pistão ≈ 1,85 mm.

Ao mudar geometria, conferir:
- arestas não-manifold;
- arquivos antigos abrindo iguais.
