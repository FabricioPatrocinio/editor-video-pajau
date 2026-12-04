# Pajau

**Transforma uma live longa em vídeo de melhores momentos ou Short, com legenda e capa.**
Você diz o que quer em poucas palavras, a IA escolhe os trechos, você confere e baixa.

- Roda no seu computador: a live nunca sai da sua máquina.
- Usa a sua assinatura do Claude (sem custo extra) ou chave de API do Claude ou da OpenAI.

## Instalar

### Windows

1. **Baixe o Pajau:** no topo desta página, clique no botão verde **Code → Download ZIP** e descompacte numa pasta, por exemplo `Documentos\Pajau`.
2. **Dê dois cliques em `instalar.bat`.**
   - Se aparecer *"O Windows protegeu o computador"*, clique em **Mais informações → Executar assim mesmo**. É o aviso padrão para arquivos baixados da internet.
   - Ele instala o **Python** e o **FFmpeg** (só se faltarem) e prepara o Pajau dentro da pasta. Na primeira vez leva alguns minutos.
   - No final, pergunta qual IA usar. Escolha **1 (assinatura do Claude)**: ele instala o **Claude Code** e abre o navegador para você entrar com a sua conta. Depois de entrar, digite `/exit` e aperte Enter.
3. **Para usar, dê dois cliques em `Pajau.bat`.** O navegador abre sozinho. Deixe a janela preta aberta enquanto usa.

O que fica instalado no Windows: Python, FFmpeg, Git e Claude Code, programas comuns que saem pelo "Adicionar ou remover programas". O resto fica dentro da pasta do Pajau: apagar a pasta remove tudo.

> O instalador do Windows é novo. Se algo der errado, abra uma [issue](../../issues) com o que apareceu na janela.

#### Atualizar no Windows

1. Feche a janela preta do Pajau.
2. Dê dois cliques em **`atualizar.bat`**, na mesma pasta do `Pajau.bat`.

Ele baixa a versão nova e troca só os arquivos do programa. Seus vídeos e análises (`output`), o `data` e o `.env` não são tocados.

<details>
<summary>Sua pasta ainda não tem o <code>atualizar.bat</code>? Atualize à mão uma vez</summary>

1. Baixe o ZIP de novo (**Code → Download ZIP**) e descompacte em outro lugar, como Downloads.
2. Entre na pasta descompactada até ver o `Pajau.bat`, selecione tudo (Ctrl+A) e copie.
3. Cole na pasta onde você já usa o Pajau e aceite **substituir os arquivos**. Se o Windows não perguntar, você está na pasta errada.

</details>

<details>
<summary><b>Linux e Mac</b></summary>

1. Instale o básico:
   ```bash
   sudo apt update && sudo apt install -y git make ffmpeg python3-venv   # Linux (Ubuntu/Debian)
   brew install git ffmpeg python                                        # Mac (com Homebrew)
   ```
2. Baixe e instale:
   ```bash
   git clone https://github.com/FabricioPatrocinio/editor-video-pajau.git
   cd editor-video-pajau
   make instalar
   ```
3. Para usar: `make pajau`.
4. Para atualizar: `git pull && make instalar`.

</details>

### Usar a sua assinatura do Claude

Você **não precisa de chave nem de créditos**. O Pajau usa o **Claude Code** logado na sua conta (plano Pro ou Max), e o gasto sai do limite do seu plano.

- O instalador já faz tudo quando você escolhe a opção **1**: instala o Claude Code e abre o login.
- No arquivo `.env`, quem decide é a linha `PAJAU_CLAUDE_VIA=assinatura`. Se ela não existir, o padrão também é a assinatura.
- Para trocar de opção depois (assinatura, chave do Claude ou da OpenAI), rode o `instalar.bat` de novo (ou `make setup` no Linux/Mac).

## Usar

Dois cliques no `Pajau.bat` (ou `make pajau` no Linux/Mac). O navegador abre sozinho; se não abrir, acesse http://127.0.0.1:7860.

**Seus canais (opcional)** · diga o @ de cada canal e do que ele é, uma vez só. Em cada vídeo você escolhe para qual é (o último já vem marcado), e títulos, descrição e capa passam a combinar com ele. O Pajau lê só o que é público no YouTube, sem login, e guarda no seu PC. Canal novo, sem @, também serve: basta um nome e a descrição.

**1. Pedido** · escolha o vídeo no PC (ele é lido onde está, sem copiar), diga o que quer e veja na hora como o Short fica. A sua câmera é achada sozinha, mesmo que ela suma ou mude de canto no meio.

![Pedido](docs/img/1-pedido.jpg)

**2. Conferir** · veja cada trecho como ele fica no vídeo. Não gostou de um? Troque por uma das outras opções ou desligue.

![Conferir](docs/img/2-conferir.jpg)

**3. Pronto** · baixe o vídeo, copie título e descrição e escolha a capa.

![Pronto](docs/img/3-pronto.jpg)

No **Short**, o Pajau também põe um **gancho** grande no topo dos primeiros segundos, dá **zoom nas reações**, acha a sua **facecam** sozinho (o tamanho dela você ajusta no Conferir) e faz **até 5 Shorts de uma vez**.

**O que você escreve vale mais do que o que está marcado.** Escreveu "14 minutos, sem mortes, só corte seco" e o campo dizia 10? Antes de gastar com a análise, o Pajau mostra o que entendeu e você corrige se precisar.

**A montagem já vem pensada para prender.** Abre na ação, deixa a luta correr sem picotar, tira as partes em que você leva uma surra e termina num momento marcante. O golpe mais forte ganha **câmera lenta** e os outros bons, **zoom** (dá para trocar no Conferir). Cena do jogo só entra curta, ao encontrar o boss e na vitória, ou como você pedir. A IA confere a abertura e o final e ajusta se estiverem fracos. Se você disser como quer, vale o seu jeito.

**Vídeo já editado ou com música de fundo?** Ligue **Sem cortes no meio** (ou escreva "só corta o final"): o Pajau apara só as pontas e não picota a música.

**O que você manda ignorar é cortado de verdade.** Se o pedido diz "sem tomar dano" ou "sem mortes", o Pajau mede a barra de vida e, depois, um **fiscal** confere os trechos escolhidos a 4 fotos por segundo. O que for proibido sai, mesmo que o vídeo fique mais curto. Telas pretas também saem, a não ser que você peça por elas.

**Seus pedidos ficam guardados**, palavra por palavra, mesmo se a análise falhar. Em **🕘 Histórico**, um clique traz o texto e as opções de volta.

Quer outro vídeo da mesma live? Em **📂 Suas lives**, clique em **➕ Novo vídeo desta live**: a IA reaproveita o que já viu e sai bem mais barato.

## Duração sugerida

| Formato | Sugestão | Por quê |
|---|---|---|
| Vídeo 16:9 | 8 a 12 min | Com 8 min ou mais, o YouTube libera anúncios no meio ([fonte](https://support.google.com/youtube/answer/6175006)) |
| Short 9:16 | 30 a 60 s | Shorts curtos são vistos até o fim com mais frequência (sem estudo oficial; [levantamento](https://ytshark.com/ideal-youtube-shorts-length/)) |

## Quanto gasta de IA

A IA nunca assiste ao vídeo: recebe só fotos pequenas e o texto falado. Cortes, legenda, Short e capas são feitos no seu PC.

| Etapa | Live de 3h14 (medido) |
|---|---|
| Mapa da live (a IA acha o que você pediu) | ≈ US$ 0,64 |
| Plano (trechos, títulos e descrição) | ≈ US$ 0,33 |
| Capas (a IA escolhe cena, texto e cor) | ≈ US$ 0,05 |
| Ler o seu pedido | ≈ US$ 0,04 |
| Fiscal: abertura e final (desliga com `PAJAU_FISCAL=false`) | ≈ US$ 0,20 |
| Fiscal de um Short, quadro a quadro (já inclui abertura e final) | ≈ US$ 0,25 a 0,45 |
| Achar a barra de vida (uma vez por live) | ≈ US$ 0,08 |
| Novo vídeo da mesma live | o mapa vira uma consulta curta em texto; o resto igual |

- **Assinatura do Claude:** sem custo extra, só usa o limite do plano.
- **Quanto já usei?** Clique no selo no alto da tela. Na assinatura do Claude ele mostra a % usada da sessão de 5 horas e da semana, e quando cada uma renova. Na API (Claude ou OpenAI) mostra o gasto do dia contra o seu limite; o saldo só aparece no site deles.
- **API:** cerca de US$ 1 por live, com trava diária em `PAJAU_AI_DAILY_LIMIT_USD` (padrão US$ 2).

Valores medidos antes de uma otimização recente; a tendência é ficarem menores.

## Deu problema?

- **"O Windows protegeu o computador"** ao abrir o `.bat`: clique em **Mais informações → Executar assim mesmo**.
- **A IA não responde ou pede login:** rode o `instalar.bat` de novo e escolha a opção 1 (no Linux/Mac, `make setup`).
- **Outra coisa:** abra uma [issue](../../issues) contando o que apareceu na tela.

Configurações avançadas ficam no arquivo `.env`, explicadas em [`.env.example`](.env.example).

## Apoie

O Pajau é livre e gratuito. Se ele te poupou horas de edição, considere um Pix:

**Chave Pix:** `fabricioschiffer@gmail.com`

## Contribuir

Ideias e correções são bem-vindas: abra uma [issue](../../issues) ou um pull request.

Licença [MIT](LICENSE).
