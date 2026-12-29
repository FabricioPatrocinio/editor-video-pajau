# Como o Pajau funciona

O Pajau transforma uma gravação longa num vídeo de melhores momentos ou em Shorts. A IA **olha e escolhe**; o seu PC **mede, corta e monta**. Assim a IA nunca precisa assistir ao vídeo inteiro, o que deixa tudo rápido e barato.

```mermaid
flowchart LR
    A[📝 Pedido] --> B[🗺️ Mapa da live]
    B --> C[📏 Medições no PC]
    C --> D[🎬 Plano e montagem]
    D --> E[👀 Conferir]
    E --> F[⚙️ Gerar vídeo]
    F --> G[🚀 Publicar]
    G --> H[📈 Aprender]
    H -. lições .-> D
```

## O caminho de um vídeo

### 1. Pedido
Você escolhe a gravação e escreve o que quer, do seu jeito. A IA transforma o texto numa ficha: formato (horizontal ou Short), duração, o que mostrar, o que evitar (golpes sofridos, mortes, cutscenes) e se quer câmera lenta.

### 2. Mapa da live
O PC mede o som da gravação inteira (de graça) e usa como raiz, como uma árvore: onde o som é mais forte, tira fotos pequenas bem próximas; no resto, fotos mais espaçadas, só para conferir se tem algo que o som não mostra. Nos picos (golpe forte, explosão, você gritando ou rindo) entra uma foto extra marcada "SOM ALTO". Nenhum trecho fica sem foto, e no total são uns 15% a menos de fotos que tirar uma a cada poucos segundos. `PAJAU_ARVORE=0` volta ao mapa de antes. O PC junta tudo em folhas e a IA olha essas folhas uma vez só. O resultado é um índice da live: o que acontece em cada parte. Na próxima vez que você pedir algo da mesma live, a IA usa o índice e não olha as fotos de novo.

**Quem é quem.** Na primeira vez de cada personagem, a IA olha 16 fotos e mostra na tela quem é você, onde fica a sua barra de vida e como são os inimigos. Você confirma ou corrige, e isso acompanha o pedido em todas as etapas. Preencha o campo do jogo: sem ele a IA não chuta o nome. `PAJAU_QUEM=0` desliga.

**Olheiro.** O mapa vê a live de longe e chama tudo de "luta com inimigos comuns". Uma vez por live, o olheiro revê só essas lutas, uma foto por segundo, e anota quem caiu, as finalizações de cinema, os golpes sofridos e a nota que o próprio jogo dá (SSS, combo). Quem dá a nota da sequência é o PC, sempre com a mesma conta, e sequência escolhida entra inteira. Fica guardado em `olheiro.json` e vale para todos os vídeos da mesma live. Leva de 3 a 6 minutos na primeira vez. Vem ligado na assinatura do Claude; com chave de API custaria uns US$ 0,60 a 1,50 por live, então só roda com `PAJAU_OLHEIRO=1`.

### 3. Medições no PC
Sem IA, o Pajau mede o que dá para medir com precisão:
- **Fala:** transcreve o áudio, para legenda e para entender o contexto. Começo e fim de cada corte nunca ficam no meio de uma frase: andam até 1,5 s para pegar a frase inteira ou sair dela.
- **Barra de vida:** acha a barra do jogador e marca cada golpe sofrido e cada morte.
- **Barra do boss:** a IA aponta onde ela fica uma vez por live; o PC acha o golpe final (a barra some e não volta, sem ter sido uma morte sua) e o corte vai até 2,5 s depois dele.
- **Telas pretas e imagem parada:** tira só o carregamento, a volta depois de morrer e o tempo morto. O escuro de um golpe especial no meio da luta (como o issen) fica inteiro, com o que vem antes e o golpe depois.

O que o pedido proíbe vira intervalo proibido: a IA é avisada antes, e o que ainda sobrar é cortado à força.

### 4. Plano e montagem
- **Roteiro primeiro:** antes de escolher os trechos, a IA escreve para quem é o vídeo, a ideia numa frase e as partes (gancho, apresentação, um bloco por área, encontro com o boss, luta, vitória, fechamento). Os cortes existem para cumprir o roteiro, mesmo quando o pedido é curto. Ele aparece em Conferir.
- **A história não some:** no vídeo longo, se a luta de um boss entra, o encontro com ele (a provocação, até 30 s, cortando no fim de uma fala) e a vitória (até 20 s) também chegam como opção, a menos que o pedido proíba cutscene.
- **Pedido com duas leituras:** a tela "Entendi" pergunta antes de gastar com a análise.
- A IA escolhe os trechos e a ordem, dentro da duração pedida.
- **Diretor:** a IA assiste à montagem em fotos, dá nota a cada cena e marca o golpe mais bonito. Se vê um menu por cima do jogo (roda de itens, inventário, mapa), aponta um de cada tipo, e o PC procura o mesmo menu quadro a quadro e corta, mesmo onde ele passou em menos de 1 s.
- **Fiscal:** confere quadro a quadro a abertura, o final e o que foi proibido.
- O PC então deixa as lutas correrem sem picotar, limita as cutscenes ao encontro com o boss e à vitória, e põe câmera lenta e zoom nos golpes mais fortes. Se o começo for fraco, abre com uma prévia do melhor momento. Todo Short de luta abre com 2,5 s do golpe mais forte, cortado logo antes do impacto; depois um corte seco volta ao começo da luta, com o gancho por cima. O 📈 Aprendizado compara a retenção aos 25% dos Shorts com e sem essa prévia.
- **⚔️ Modo Estilo:** só jogada bonita, para quem gosta de ver habilidade. Sem golpe sofrido, sem cutscene, corte seco, sem legenda, sem gancho e sem nome na tela, com capa sem texto. Ligue no pedido ou escreva "só jogada bonita", "corte limpo". Nas lutas de boss, o PC mede pela barra de vida dele onde você mais tirou vida sem apanhar e entrega isso para a IA montar. O que você pedir diferente vale ("modo estilo com legenda"). Em qualquer vídeo, a tela Pronto tem o botão **Sem texto** na capa.
- **Capítulos na tela (vídeo longo):** quando a história muda de lugar ou de boss, o nome aparece por uns segundos no canto ("TEMPLO KIYOMIZU-DERA", "SASAKI GANRYU").

### 5. Conferir
Você vê os trechos, troca por uma reserva, ajusta o começo e o fim, muda efeito ou transição. O vídeo só é gerado quando você clica em **Gerar**. Com **Publicar sozinho** ligado, ele já vai para o YouTube logo depois. Pedindo vários Shorts de uma vez, cada um tem "← Voltar aos Shorts" e "Próximo Short →"; o que você muda fica salvo, e um Short mexido depois de gerado volta para a fila do "Gerar todos".

### 6. Gerar vídeo
O FFmpeg corta e monta tudo em **1440p a 60 fps** (Short em 1440×2560). No Short, o recorte vertical segue a ação (com a opção "🎥 Câmera inteligente", desligada por padrão: a IA marca o jogador e o alvo em poucas fotos, o PC segue os dois quadro a quadro entre elas e abre um pouco onde perde o jogador por mais de 1,5 s; enche a tela na pose, na provocação e na queda do boss, que a IA marca, e quando os dois estão juntos e parados; abre até 70% da largura quando o golpe não cabe; momento muito curto não mexe na câmera, e não há zoom de reação por cima). Na capa do Short o texto fica no meio, longe do título que o YouTube escreve embaixo, com o nome do jogo no topo; dá para andar a imagem (◀ ▶) e subir ou descer o texto se ele cobrir a cena. A legenda usa um modelo de fala maior e só mostra o que ouviu com segurança. O gancho entra por cima. A IA sugere títulos, descrição, hashtags e 3 capas, que você pode trocar na hora. A cor do destaque da capa roda: não repete a das 2 últimas capas do mesmo jogo, para a grade do canal não ficar toda igual (a cor que você escolhe na tela sempre vale). Cada vídeo gerado grava uma ficha (`ficha.json`) com a versão do editor e as opções que valeram, para o Aprendizado separar o efeito de cada mudança.

**Jurado:** depois de pronto, a IA assiste ao vídeo, Short ou longo, com o título, como quem não conhece o canal (o fiscal só vê a gravação, antes da montagem). Ela confere se o que o título promete aparece na tela, se dá para acompanhar o jogador e se há um desfecho que valha a espera e se há contexto (quem luta contra quem e por que importa). Com dois desses defeitos, ou nota abaixo de 3 de 5, o vídeo é reprovado. O PC também mede, na gravação, quanta vida a luta inteira custou, mesmo a que ficou fora do corte: com 1,5 barra ou mais, o jurado reprova e sugere **jogar a missão de novo**. Sem barra de vida visível, essa parte não opina. Reprovado, a tela Pronto diz o motivo e ele não vai sozinho para o YouTube nem para o TikTok, mesmo com trechos escolhidos à mão. Você ainda pode publicar pelo botão. Se a IA não responder, o Pajau avisa e segue.

### 7. Publicar
- **YouTube:** envia com título, descrição e capa. Escolhe o horário respeitando o ritmo do canal (Shorts com 3 h de folga, vídeos longos com 20 h) e estreia só quando o HD já está pronto. A hora vem da internet, então um relógio do PC errado não atrasa nem adianta a agenda (a tela avisa quando ele está errado).
- **TikTok:** o Short chega como rascunho na caixa de entrada do app.

### 8. Aprender
**Música no Short:** na tela Pronto, o Pajau mede em que segundos o Short corta e os golpes acertam, e diz qual BPM faz a batida cair neles, onde a música deve começar e onde fica o golpe mais forte (o lugar do refrão). A música em si você escolhe no app do TikTok, porque a biblioteca dele não abre para programas. Para já publicar com uma música livre para usar (ex.: NCS), rode `main.py musica --pasta <corte> --faixa <mp3> --credito "..."`: ela entra na parte forte, cerca de 10 LU abaixo do jogo, e abaixa mais quando o golpe soa. A imagem não é recomprimida, o vídeo sem música fica guardado, o crédito entra na descrição do YouTube e a ficha anota a faixa.

**Várias lives num vídeo:** em "🎬 Juntar várias lives", na tela inicial, marque as lives do mesmo jogo. O Pajau usa o índice que já tem de cada uma (só uma chamada de texto, barata), junta as lutas por boss e marca a melhor vitória de cada: menos golpes sofridos pela barra de vida, depois a mais curta. Você corrige nomes e tentativas antes de montar, e em Conferir troca a luta de um boss pelas outras vitórias. Cada boss vira um capítulo. "Sem tomar dano" só se for verdade em todas as lutas.

**Canais que inspiram:** ao editar o canal, escreva até 5 @ de canais do nicho. Uma vez por dia, ao fazer um vídeo, o Pajau lê o que é público deles e acha os vídeos que saíram da curva (3 vezes a mediana do próprio canal ou mais). A IA recebe a ideia com a ordem de nunca copiar título, capa ou marca, e título quase igual ao de outro canal é barrado. As views dos Shorts deles só vêm com o YouTube conectado.

**Idioma:** em "Para qual canal?", escolha português, inglês ou os dois. Vale para títulos, descrição, hashtags, gancho, capa e capítulos. Com os dois, o YouTube mostra a cada pessoa o título e a descrição no idioma dela, e você edita ambos na tela Pronto. A capa e os capítulos na tela do vídeo ficam no idioma principal. A legenda continua no idioma da fala.

**Do Short ao vídeo completo:** para cada Short publicado, o Pajau acha o vídeo longo com a mesma luta (ou da mesma live, ou o mais novo do mesmo jogo). O YouTube não deixa programas preencherem o "Vídeo relacionado", então o Pajau dá o título para copiar, abre o Short no Studio e lembra em **🎞️ Vídeos** até você marcar **Já liguei**. Se o longo sair depois do Short, o lembrete aparece quando ele estiver no ar. O 📈 Aprendizado mostra as views por dia do longo antes e depois da ligação.

Na tela **📈 Aprendizado**, o Pajau lê a curva de retenção de cada vídeo publicado e cruza com a edição: em que trecho o público sai, onde volta para rever, se câmera lenta ou cutscene seguram ou espantam. Só vira lição o que se repete em 3 vídeos ou mais. Ele também compara jogo e duração pelas views com 3 dias de vida (justo com vídeo novo) e avisa quando duas coisas mudaram juntas e não dá para saber qual pesou. No alto, **💰 Meta do canal** mostra inscritos, horas de vídeo longo e live (12 meses) e views de Short (90 dias), quanto falta para a próxima etapa de monetização e, com 4 semanas de canal, quando chegaria no ritmo atual. Horas de Short não contam. É estimativa: o número oficial está no YouTube Studio, aba Ganhar. As regras ficam em `highlights/monetizacao.json`. Em **🧪 Testes do canal**, você escreve uma dúvida ("DMC5 funciona no canal?"), faz os vídeos sugeridos e o Pajau responde quando eles tiverem 3 dias.

## O que usa IA e o que roda no PC

| Roda no PC (de graça) | Usa IA |
|---|---|
| Fotos do mapa, picos de som, transcrição, barra de vida, telas pretas | Entender o pedido |
| Cortes, efeitos, transições, recorte vertical, legenda | Ler o mapa da live, quem é quem e o olheiro |
| Capas (montagem), envio ao YouTube e ao TikTok | Escolher trechos, diretor e fiscal |
| Retenção × edição | Títulos, descrição e ideias de capa |

A IA pode ser a sua assinatura do Claude (sem custo extra) ou uma chave de API (Claude ou OpenAI). O selo no alto da tela mostra o quanto foi usado.

## Onde ficam as coisas

- **Tutorial:** escreva no pedido o que quer ensinar ("Short ensinando o timing do Issen…"). A IA escolhe cenas com o erro e o acerto, e uma chamada a mais escreve os passos: o texto aparece na hora certa e a imagem congela no momento de apertar. Em Conferir dá para mudar o texto, a hora e o congelamento de cada passo, e pôr um círculo ou uma seta (vai no centro da tela). Os títulos saem no formato de dica.
- **Capa de live** (menu 🖼️): para lives de zeramento. Você escolhe o vídeo, o jogo e a parte; saem 3 capas com "ZERANDO" grande, "FULL GAME PLAYTHROUGH", a etiqueta "PART 3" e, se quiser, o nome do jogo em japonês (a IA traduz uma vez e guarda). A fonte e a cor que você escolher viram o estilo da série: as próximas partes já saem assim, e a tela mostra as partes já feitas do jogo. Ficam em `output/capas-de-live/`.
- **`output/`**: uma pasta por gravação analisada, com o mapa, as medições e uma pasta por corte em `cortes/` (plano, vídeo final, capas, números do YouTube).
- **`data/`**: o que é seu e não vai para o GitHub: chaves e acessos do YouTube e do TikTok, canais, histórico de pedidos e o registro de erros em `data/logs/erros.jsonl`.

## Para quem vai mexer no código

| Pasta | O que tem |
|---|---|
| `highlights/pipeline.py` | O caminho inteiro, do mapa ao vídeo |
| `highlights/ai/` | Tudo que conversa com a IA: pedido, plano, diretor, fiscal, capas |
| `highlights/analysis/` | Medições no PC: fala, barra de vida, telas pretas, cenas |
| `highlights/montage.py` | Como os trechos viram uma montagem que corre |
| `highlights/export/` | FFmpeg: cortes, efeitos, transições, Short vertical, capas |
| `highlights/youtube.py`, `tiktok.py`, `learn.py` | Publicar e aprender com o canal |
| `highlights/web/` | As telas (FastAPI + htmx) |
| `tests/` | Testes: `.venv/bin/python -m pytest -q` |
