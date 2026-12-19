<img src="docs/icon/icon.png" alt="Ícone do Mecânica Automática" width="96" align="right">

# Mecânica Automática — addon para Blender 3.4+

Automatiza o movimento de peças mecânicas: engrenagens, eixos (que giram ou fixos), coroas internas,
cremalheiras, polias/correias, sem-fim, **motores completos (virabrequim, pistões, bielas, contrapesos)**,
**rolamentos de esferas**, peças **presas** umas às outras, peças com **movimento restrito a X, Y ou Z**
e peças que **só se movem quando são tocadas** (empurrar por contato, came e seguidor, alavancas,
luvas deslizando num eixo).

## Demonstração

Clique na prévia para abrir o vídeo completo.

| Vídeo 1 | Vídeo 2 |
|---|---|
| [![Demonstração 1](docs/videos/demo-1-preview.gif)](docs/videos/demo-1.mp4) | [![Demonstração 2](docs/videos/demo-2-preview.gif)](docs/videos/demo-2.mp4) |

![Motor montado com roda, embreagem, câmbio e comando de válvulas](docs/images/motor-montado.png)

![Corrente com 2 rodas criada pelo painel "Adicionar peça mecânica"](docs/images/corrente-2-rodas.png)

## Instalação

Baixe a versão mais recente em [Releases](https://github.com/kelwSagashi/mecanica/releases/latest).

**Blender 4.2 ou mais novo (extensão)**

1. Baixe **`mecanica_blender-X.Y.Z.zip`**.
2. Arraste o arquivo para dentro do Blender, ou use *Edit > Preferences > Get Extensions >
   (menu ⌄) > Install from Disk...*.
3. Na Vista 3D, aperte **N** e abra a aba **Mecânica**.

**Blender 3.4 a 4.1 (addon clássico)**

1. Blender > *Edit > Preferences > Add-ons > Install...*
2. Escolha o arquivo **`mecanica_blender.zip`** (não descompacte).
3. Marque **"Animation: Mecânica Automática"**.
4. Na Vista 3D, aperte **N** e abra a aba **Mecânica**.

Para ver tudo funcionando: **Shift+A > Mecânica > Cena de exemplo** e aperte Play.

## Ideia geral

Toda peça tem **um único movimento** em relação à sua **posição de repouso**:

| Tipo de peça | Movimento | Exemplos |
|---|---|---|
| Engrenagem | gira no eixo (X/Y/Z local) | engrenagens, coroas, satélites |
| Peça rotativa | gira no eixo | eixo, polia, manivela, virabrequim, came, alavanca, roda |
| Cremalheira | desliza no eixo | barra dentada |
| Peça deslizante | desliza no eixo | pistão, luva, seguidor, carro, gaveta |
| Biela | posicionada pela conexão biela-manivela | biela |
| Fixa | não se move | eixo fixo, carcaça, bloco, camisa, anel externo de rolamento |

O eixo de cada peça pode ser **Local** (acompanha a rotação do objeto) ou **Global**
(X, Y ou Z do mundo, mesmo que a peça ou o pai estejam girados).
As **conexões** dizem como o movimento passa de uma peça para outra. Ao criar uma conexão,
a peça **ativa** (a última clicada) é a **origem** e as outras selecionadas são os **alvos**.

| Conexão | O que faz |
|---|---|
| Engrenamento externo | relação de dentes, sentido invertido |
| Engrenagem interna | pinhão dentro de coroa, mesmo sentido |
| Mesmo eixo (solidárias) | giram juntas (engrenagens compostas, polia no eixo) |
| Correia / corrente | relação de raios, mesmo sentido (ou cruzada) |
| Pinhão-cremalheira | rotação ↔ translação (sentido detectado pela geometria) |
| Sem-fim / coroa | entradas ÷ dentes (só funciona do sem-fim para a coroa) |
| Relação livre | alvo = origem × relação + deslocamento (graus/unidades) |
| Biela-manivela | manivela gira → pistão desliza, biela acompanha |
| Contato (empurrar) | a origem **só move o alvo quando encosta nele** |
| Prender (fixar) | o alvo acompanha **todo** o movimento da origem, como se fosse parafusado |
| Rolamento (esferas) | gira a gaiola entre o anel interno e o externo na velocidade correta |

As conexões de engrenagem funcionam **nos dois sentidos**: o motor pode estar no meio
do trem de engrenagens.

## Fluxo de trabalho

1. **Crie ou marque as peças.** Use *Adicionar engrenagem / coroa interna / cremalheira*
   (já saem configuradas com dentes evolventes e folga), ou escolha um *Tipo de peça* para
   seus próprios modelos e informe dentes, módulo, eixo...
2. **Monte.** Selecione as engrenagens e, por último, a de referência; clique em
   *Engrenar selecionadas na ativa*. Elas são posicionadas na distância certa e giradas para
   os dentes encaixarem, e a conexão é criada. *Detectar engrenamentos* cria as conexões
   de peças que você já posicionou.
3. **Escolha um motor.** Na peça, marque *É motor*: velocidade constante (RPM ou un/s),
   oscilante, ou manual (anime *Posição do motor* com keyframes, tecla **I**).
4. **Ligue a Simulação ao vivo** e aperte Play. Voltar na linha do tempo recalcula
   desde o início, então o resultado é sempre o mesmo.
5. **Bake para keyframes** quando quiser renderizar em rede, exportar ou ajustar à mão.

> **Importante:** com a simulação ligada, o addon controla a posição das peças.
> Para mudar a montagem, clique em **Voltar ao repouso** (desliga a simulação), mova as peças
> e clique em **Gravar repouso** antes de ligar de novo.

## Motor: virabrequim, pistões, bielas e contrapesos

**Shift+A > Mecânica > Motor (virabrequim)** cria um motor **procedural** que começa com
1 cilindro. Com qualquer peça do motor selecionada, o painel **Motor** mostra:

- **− / +** para remover ou adicionar cilindros (1 a 16). O virabrequim ganha ou perde moentes
  e tudo é refeito e reconectado.
- Disposição (em linha, em V, boxer; número ímpar também funciona), ângulo do V, diâmetro do
  pistão, curso, biela, RPM, contrapesos, camisas e rolamentos: mudar qualquer valor refaz o motor.
- Todas as peças são filhas do Empty **Motor**: mova-o para mover o motor inteiro.
- Ângulos dos moentes como nos motores reais (4 em linha: 0-180-180-0, 6 em linha:
  0-120-240-240-120-0, ...). Cada cilindro tem um Empty "Moente_N" filho do virabrequim.

## Rolamentos, eixos e peças presas

- **Adicionar rolamento**: Empty raiz + anel interno (gira) + anel externo (fixo) + esferas e gaiola.
  A gaiola gira a `(1 − d/D)/2` da velocidade do anel interno (d = Ø esfera, D = Ø primitivo).
- **Adicionar eixo**: cilindro que gira (pode ser motor) ou **eixo fixo**.
- **Prender rolamento no eixo**: selecione o(s) rolamento(s) e, por último, o eixo. O rolamento
  é alinhado e centralizado na linha do eixo (mantendo a posição ao longo dele), o **furo é
  refeito com o raio exato do eixo**, o rolamento inteiro passa a acompanhar o eixo **sem girar
  junto** (conexão Prender no modo "Sem girar junto (mancal)") e só o anel interno gira com ele.
- Os anéis têm pista torneada e as esferas ficam assentadas nas duas pistas, com gaiola.
- **Prender selecionadas na ativa**: qualquer peça passa a acompanhar a peça ativa
  (contrapeso no virabrequim, polia no eixo, suporte num carro). Funciona em cadeia
  (A presa em B, presa em C). **Soltar peça** desfaz.
- Para mudar a posição de uma peça presa: *Voltar ao repouso*, mova, *Gravar repouso*.

## Pausa automática para editar

Com **Pausar sozinho para editar** (painel Simulação, ligado por padrão), ações que precisam da
simulação desligada (posicionar por passo uma peça do mecanismo, engrenar, prender, soltar,
montar rolamento, mudar cilindros do motor) desligam a simulação sozinhas. O painel mostra
"Pausada para editar"; ao dar **Play** (Espaço ou o botão da timeline) ela volta a ligar.
Desmarcado, essas ações avisam e você liga/desliga à mão.

## Dentes externos e internos, e dentes laterais

- **Dentes** (na engrenagem): *Externos*, *Internos (coroa)* ou **Externos e internos**, com
  quantidade e módulo próprios para os internos. Cada contato usa os dentes certos: pinhões por
  fora engrenam nos externos e pinhões por dentro nos internos. Ao adicionar, a opção
  **Por dentro** coloca a engrenagem nova dentro da ativa.
- **Dentes laterais (embreagem de garras)**: *Garras* (blocos saindo da face) ou *Entalhes
  laterais* (colar com entalhes). Duas peças no mesmo eixo com garras/entalhes de mesma
  quantidade e raios **giram juntas quando encostam** e soltam quando afastam (por exemplo,
  deslizando uma delas no eixo). Também há a conexão manual *Embreagem de garras*.

## Trocar a malha (cena ou arquivo)

Em **Malha da peça**: o primeiro campo troca na hora por uma malha da cena; **Trocar por**
escolhe uma malha da cena ou **importa de arquivo** (OBJ, STL, FBX, glTF, PLY) e mostra a malha
nova em **pré-visualização laranja** na peça. Ajuste escala, centralizar e girar, e clique em
**Aplicar malha** (ou Cancelar).

## Adicionar peças (Shift+A > Mecânica)

No menu **Adicionar** da Vista 3D (Shift+A) há o submenu **Mecânica**: engrenagem, coroa interna,
engrenagem com dentes internos e externos, cremalheira, eixo, rolamento, motor e cena de exemplo.
A peça é criada na hora e as opções aparecem no painel **Ajustar última operação** (canto inferior
esquerdo, ou F9): cada mudança refaz a peça. As opções ficam em seções recolhíveis (Engrenar na peça
ativa, Dentes, Perfil do dente, Dentes internos, Furo, Hélice/cone/crown, Lateral da frente, Lateral
de trás, Motor), e o painel tem **presets** (salvar/carregar configurações).

- Com uma engrenagem/coroa/cremalheira ativa, a nova já nasce **engrenada** nela (ajuste a Direção;
  "Por dentro" usa os dentes internos). O módulo é copiado da peça ativa.
- Com um eixo ativo, o **rolamento** já nasce montado nele, com o furo ajustado.

## Painel lateral (N > Mecânica)

Só para trabalhar com o mecanismo: **Simulação** (com Opções e Bake), **Motor**, **Peça ativa**,
**Posicionar**, **Montar** e **Conexões**. A **Peça ativa** é dividida em seções recolhíveis
(Movimento, Malha, Dentes, Dentes internos ☑, Perfil do dente, Furo, Hélice/cone/crown,
Lateral da frente ☑, Lateral de trás ☑, Limitar curso ☑, Motor ☑, Engrenada com). As seções com ☑
são ligadas pela caixa no título. No título da Peça ativa ficam os **presets da peça**
(salvar/aplicar/apagar as configurações).

## Medidas da engrenagem (como no Add Gear do Blender)

Em **Dentes**, escolha **Medidas por: Módulo** ou **Medidas diretas**. Nas medidas diretas você
define **Raio**, **Largura**, **Adendo**, **Dedendo** e **Base** em unidades (o módulo é calculado;
mudar o raio mantém adendo e dedendo). Os **dentes internos** têm Raio, Adendo e Dedendo próprios.
**Base**: espessura do aro embaixo dos dentes (0 = disco cheio); na coroa é o aro por fora.

## Corpo da engrenagem

Seção **Corpo (aro, alma, cubo...)**, com medidas separadas para a **face da frente (+Z)** e a
**face de trás (−Z)** (ou **Trás igual à frente**). Em cada face:

- **Aro** (largura embaixo dos dentes) e **Rebaixo** (quanto a área entre cubo e aro afunda);
- **Cubo**: raio e quanto sai da face; **Degrau**: um segundo cilindro na ponta do cubo, mais fino
  ou **mais largo que o cubo** (flange / degrau invertido);
- **Dentes ou entalhes na borda** do **cubo** ou do **degrau**: quantidade, profundidade radial,
  largura, comprimento (a partir da ponta) e ângulo.

Comuns às duas faces: **nervuras** e **furos de alívio** (atravessam a alma). Com **Vazado (sem alma)**
o fundo entre o cubo e o aro some e só as nervuras ligam os dois (sem cubo, fica um anel em volta do furo). Garras/entalhes
laterais ficam em cima do ponto mais alto da faixa onde estão (ponta do cubo ou do degrau), e a
embreagem de garras leva isso em conta. No Shift+A > Mecânica há **Engrenagem com cubo e
ressaltos** e **Engrenagem com flange entalhada**, exemplos prontos (como engrenagens de embreagem de moto).

## Dentes internos retos (estrias)

Em **Dentes internos**, o perfil pode ser **Evolvente** (engrena com outra engrenagem por dentro) ou
**Reto (estrias)**: um furo com rasgos retos, como um cubo estriado. Nas medidas diretas, o **Raio**
menos o **Adendo** é o furo e o Raio mais o **Dedendo** é o fundo do rasgo; **Largura do rasgo** e
**Giro** ajustam o resto. As estrias não engrenam sozinhas com outras engrenagens.

## Eixo por seções

Ao adicionar um **Eixo** (Shift+A > Mecânica > Eixo), o painel do canto já mostra a lista de
**seções** ao longo do eixo. Cada seção é uma caixa recolhível com botões para **subir, descer,
duplicar e remover**; o campo de quantidade acrescenta seções no fim. O **modelo inicial**
(simples, escalonado, com engrenagem, estriado, com colar e canal, exemplo completo, vazio)
só preenche a lista de partida. Depois de criado, o mesmo editor fica em Peça ativa > Seções do eixo.

Tipos de seção: **Cilindro**, **Cone**, **Sextavado**, **Quadrado**, **Estriado**, **Plano em D**,
**Engrenagem embutida** (engrena sozinha, com as mesmas opções da engrenagem: módulo ou medidas
diretas — raio, adendo, dedendo —, adendo extra, folga de fundo, folga, deslocamento de perfil,
rebaixo, qualidade do perfil, ângulo de pressão, hélice e ângulo cônico), **Entalhe** (canal reto, em V ou redondo, com largura,
profundidade e posição), **Anel** (canal com anel de retenção encaixado), **Rosca** (passo,
profundidade, esquerda/direita) e **Rasgo de chaveta**. Toda seção tem **bordas** no início e no
fim: reta, **chanfro** ou **arredondada (bevel)**, com tamanho. O eixo pode ser **oco** (furo central).

## Corrente e correia

Shift+A > Mecânica:

- **Roda dentada (corrente)** e **Polia** (plana, canal em V, canal redondo ou dentada, com abas);
- **Corrente (com 2 rodas)**: dentes de cada roda, passo, rolete, distância e direção;
- **Correia (com 2 polias)**: perfil, **raio de cada extremidade**, distância, largura, espessura
  e, na dentada, passo e altura do dente;
- **Corrente / Correia nas rodas selecionadas**: passa por quaisquer peças que giram
  (rodas, polias, engrenagens, eixos). A ativa é a primeira; as outras são ordenadas em volta.

A corrente é feita de elos de verdade (placas internas e externas, roletes e pinos) e **anda junto
com as rodas**; a correia também (os dentes da dentada andam). O percurso segue as tangentes entre
as rodas, na ordem da lista (Peça ativa > Corrente / correia), onde dá para **acrescentar rodas**
(selecione as rodas e por último a corrente, depois +), mudar a ordem e marcar uma roda como
**por fora do laço** (esticador pelas costas, gira ao contrário). Cada roda pode ter um **raio
próprio**. Mover uma roda recalcula o percurso e o número de elos na hora.

As **conexões** entre as rodas são criadas e mantidas sozinhas (relação pelo número de dentes ou
pelos raios, com o sentido certo); somem ao apagar a corrente/correia. Os **dentes das rodas são
girados** para os roletes caírem nos assentos (e os dentes da correia nos canais da polia). O
painel avisa rodas sobrepostas, fora do plano, com eixo torto ou com passo diferente.
O motor pode estar em qualquer roda.

## Transformação ao adicionar

O painel de adicionar (canto inferior esquerdo) tem a seção **Transformação** com **Alinhar**
(Mundo, Vista, Cursor 3D), **Posição** e **Rotação**, como nos objetos do Blender: arraste os
valores com o mouse ou digite. Engrenando numa peça ativa, a posição vem do engrenamento.

## Forma da engrenagem

- **Hélice (skewness)**: dentes inclinados (engrenagem helicoidal).
- **Ângulo cônico**: a engrenagem afina ao longo da largura.
- **Crown**: desloca as pontas dos dentes ao longo do eixo.
- Os **dentes internos** têm as mesmas opções dos externos (dentes, módulo, pressão, folga,
  folga de fundo, adendo).
- **Laterais independentes**: frente e trás têm cada uma o seu tipo (garras ou entalhes),
  quantidade, altura, largura e raios. Duas peças engatam quando as faces viradas uma para a outra
  têm laterais compatíveis (garras em pelo menos uma).
- A malha é montada sem preenchimento automático: o contorno é limpo (trechos que se cruzam com
  parâmetros extremos são removidos), as tampas são trianguladas com furo e as garras são blocos
  separados. Se algum valor for impossível, a peça mantém a malha anterior e mostra o aviso.

## Conexões

A lista do painel **Conexões** mostra só as conexões das peças selecionadas (e, abaixo, os
engrenamentos automáticos delas). **Mostrar todas** volta a listar tudo.

## Posicionar (menus)

Menu **Mecânica** no topo da Vista 3D (ao lado de *Object*) e também no **botão direito**:

- **Girar peça**: girar com o mouse no eixo da peça ou em X/Y/Z, e girar um passo (±X, ±Y, ±Z, eixo da peça).
- **Mover no eixo**: mover com o mouse preso ao eixo da peça ou só em X, Y ou Z.
- **Posicionar no mundo (passo)**: mover um passo em ±X, ±Y, ±Z.
- Engrenar, prender, rolamento no eixo, soltar, copiar configuração, gravar/voltar ao repouso.

O tamanho dos passos e o espaço (mundo/local) ficam no painel **Posicionar** (aba Mecânica),
que também tem os mesmos botões. Não há atalhos de teclado (para não conflitar com os do Blender).

## Editar com a simulação ligada

Mover ou girar uma peça do mecanismo (G, R, menus, painel) agora é aceito a qualquer momento:
a nova posição vira o repouso da peça e o movimento continua a partir dali. Peças presas e
rolamentos montados acompanham.

## Engrenamento automático

Com **Engrenamento automático** ligado (painel Simulação, padrão), engrenagens e cremalheiras
que se tocam passam movimento uma para a outra sem criar conexão. Afastou, para; encostou,
volta a girar. O painel da peça mostra com quem ela está engrenada.

## Valores da peça e troca de malha

Engrenagens, cremalheiras e eixos criados pelo addon **se refazem na hora** quando você muda
dentes, módulo, largura, dentes internos, furo, folga etc. O campo **Malha da peça** troca a
malha por qualquer outra (uma malha sua): aí os valores deixam de mudar a forma; o botão
"Usar malha gerada pelo addon" volta para a malha gerada. Com várias peças selecionadas,
**Copiar configuração para selecionadas** passa os valores da ativa para as outras.

## Ângulos acumulados

O ângulo de cada peça é acumulado em precisão dupla no solver (relações exatas entre
engrenagens), mas o que vai para o objeto é sempre reduzido a uma volta: a rotação mostrada
fica entre −360° e 360°, sem perda de precisão mesmo depois de centenas de milhares de voltas.
No **bake** os ângulos ficam contínuos (necessário para interpolar keyframes); bakes muito
longos em rotação alta perdem um pouco de precisão, porque o Blender guarda keyframes em
precisão simples.

## Movimento restrito em X, Y ou Z

No painel **Peça ativa > Restringir selecionadas**, clique em **Deslizar X/Y/Z** ou **Girar X/Y/Z**.
A peça passa a ter um único movimento naquele eixo do mundo e vira um motor do tipo
**Arrastar com o mouse**: com a simulação ligada, use **G** (mover) ou **R** (girar). O que você
fizer fora do eixo é descartado e todo o mecanismo acompanha na hora. Use *Limitar curso*
para os batentes. Para animar, troque o modo do motor para *Manual / animado*.

## Gerador de engrenagens (PrecisionGears / pygears)

O perfil dos dentes é gerado pelo `pygears` (do FreeCAD Gears, o mesmo usado pelo
PrecisionGears Lite). Opções em *Adicionar engrenagem* (painel F9 / canto inferior):

- **Furo**: redondo, com plano (D), com rasgo de chaveta, sextavado, quadrado, em cruz.
- **Deslocamento de perfil (x)**, **adendo extra**, **folga de fundo**, **rebaixo (undercut)**
  e **qualidade do perfil**. Com deslocamento de perfil, o raio de operação usado para engrenar
  passa a ser `(z/2 + x)·m` (aproximação).

## Receitas

**Câmbio com engrenagem deslizante (só transmite quando encosta)**
Crie um Empty ou luva do tipo *Peça deslizante* no eixo, e faça a engrenagem filha dele.
Ligue o eixo à engrenagem com *Mesmo eixo* e a engrenagem à engrenagem do outro eixo com
*Engrenamento externo* + **"Só transmite se estiver tocando"**. Anime a luva (motor manual):
quando a engrenagem sai do engrenamento ela para; quando volta, engata de novo.

**Virabrequim de vários cilindros**
Uma conexão *Biela-manivela* por cilindro, todas com a mesma origem (virabrequim).
Use *Criar marcadores de pino* e mova o Empty do moente para o colo de cada biela
(ou ajuste *Raio* e *Ângulo do moente*: 0°, 180°, ...).

**Came e seguidor / tucho**
Came = *Peça rotativa* (motor), seguidor = *Peça deslizante*. Conexão *Contato* com
comportamento **Volta (mola)**: o seguidor é empurrado pelo ressalto e volta encostado no came.

**Peça empurrada que fica no lugar**
Conexão *Contato* com **Fica onde foi empurrada**. A origem pode ser qualquer objeto
com malha, inclusive um objeto comum animado com keyframes.

**Alavanca / trava**
Alvo do tipo *Peça rotativa* numa conexão *Contato*: ela gira o necessário para sair
da frente. Use *Limitar curso* para os batentes.

## Créditos e licença

- Perfil evolvente: `pygears` (FreeCAD Gears workbench), LGPL 2.0+, incluído como wheel (código em `vendor/pygears/`).
- Ideias e tipos de furo: PrecisionGears Lite (Missing Field), GPL 3.
- Este addon é distribuído sob a GPL 3 (veja `LICENSE.md`), como todo addon do Blender.

## Dicas e limites

- A origem do objeto deve estar no centro de rotação e o eixo escolhido deve ser o eixo real
  da peça. Para engrenagens, a origem fica no meio da largura da face.
- Contato usa as malhas reais: peças com poucas faces ficam mais rápidas. Se uma peça rápida
  "atravessar" outra sem empurrar, aumente os **Subpassos**.
- Escala não uniforme e constraints não são consideradas no cálculo; prefira aplicar a escala
  (Ctrl+A).
- Se uma peça mecânica tiver keyframes de posição/rotação, eles vencem a simulação. O painel
  avisa quando isso acontece; use *Apagar bake*.
- Para renderizar animações longas, faça o **Bake** antes.


## Embreagem (veículos)

Shift+A > Mecânica > **Embreagem (veículos)**:

- **Embreagem completa**: campana, cubo, discos de fricção, discos separadores e platô, já montados e
  empilhados. Tudo sai proporcional ao **raio interno da campana**; escolha quantos discos, espessuras,
  folga, orelhas/rasgos e estrias. Os discos de fricção ficam presos na campana, os separadores e o platô no
  cubo, e a conexão **Embreagem** liga a campana ao cubo.
- Peças sozinhas, cada uma com todas as medidas no painel da peça:
  - **Campana**: raio, parede, altura, fundo (raio próprio), furo, rasgos. A parede com rasgos sai do fundo e pode
    ser maior ou menor que a engrenagem. Atrás: **engrenagem primária com todas as opções** (módulo ou medidas
    diretas, adendo/dedendo, pressão, folga, deslocamento, rebaixo, hélice, furos de alívio), **afastamento** com
    cubo de ligação, **placa em flor com rebites** (cabeças aparecendo dentro da campana), **segunda engrenagem**
    e **bucha central**. As duas engrenagens engrenam sozinhas com engrenagens encostadas;
  - **Cubo**: tambor com estrias por fora, fundo, bucha central com furo estriado, torres das molas e **flange**
    (disco grande atrás ou na frente, com rebaixo e furos);
  - **Disco de fricção**: orelhas, material de fricção (raio, espessura) e canais;
  - **Disco separador**: dentes internos (quantidade, largura, altura);
  - **Platô**: borda plana, **rampa e miolo elevado ou afundado**, furo do centro (redondo, sextavado, quadrado,
    em D), **copos das molas para frente ou para trás** (abertos ou com fundo furado), **nervuras na borda** e
    furos de alívio.

**Acoplar/desacoplar**: no painel de qualquer peça da embreagem há o botão **Embreagem: ACOPLADA**. Desacoplada,
o cubo fica parado onde estava; ao acoplar de novo ele volta a seguir a campana sem pular. Dá para animar
(tecla I sobre o botão) e voltar no tempo.

## Presets e biblioteca

- **Presets da peça** (ícone ao lado de "Peça ativa"): guardam **todas** as configurações (corpo, laterais,
  seções do eixo, dentes internos, movimento...). Aplicam nas peças selecionadas ou criam uma peça nova em
  Shift+A > Mecânica > Presets de peça.
- **Biblioteca** (painel Mecânica > Biblioteca): **Salvar seleção** guarda as peças selecionadas (malha,
  configurações e as conexões entre elas; filhos, rodas da corrente e peças do mesmo motor vão junto) numa
  pasta fora do projeto. Em qualquer outro projeto: **Inserir no cursor** ou Shift+A > Mecânica > Biblioteca.
  A pasta pode ser trocada nas preferências do addon (para compartilhar entre computadores).

## Motor

Mudar a **rotação (RPM)** só muda a velocidade do virabrequim. Mudar cilindros, curso etc. refaz o motor e
**refaz também as conexões e os filhos** que você tinha ligado às peças do motor.

## Contribuindo

Veja o [CONTRIBUTING.md](CONTRIBUTING.md). As mudanças de cada versão ficam no [CHANGELOG.md](CHANGELOG.md).

## Licença

O código do addon é distribuído sob a [GNU GPL v3 ou posterior](LICENSE), a licença exigida pelo
extensions.blender.org. O gerador de dentes em
`vendor/pygears/` (incluído no addon como wheel) vem do FreeCAD gears e continua sob a LGPL v2 ou posterior.
