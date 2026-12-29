# Pajau: guia para a IA

O Pajau transforma lives longas de jogo (gravadas pelo OBS) em vídeo de melhores momentos ou Short, com capa, título, descrição e envio ao YouTube e TikTok. A IA olha e escolhe; o PC mede, corta e monta com FFmpeg. O caminho completo de um vídeo está em [docs/COMO-FUNCIONA.md](docs/COMO-FUNCIONA.md): leia lá, não repita aqui.

Objetivo do canal Pajau (gameplay sem rosto, Onimusha, DMC5): um dia se manter com as views, montando de forma simples mas com qualidade profissional. Ideias fora dessa identidade (memes, efeitos de zoeira) não entram.

## Duas pastas, só uma tem git

- `Documents\editor-video-pajau-git`: clone com git. **Todo commit e push sai daqui**, direto na `main`.
- `Documents\editor-video-pajau-main`: a instalação que o usuário roda (`Pajau.bat`), sem `.git`, atualizada pelo `atualizar.bat` (baixa o zip da `main`). Tem o `.venv`, o `.env` e os dados (`data/`, `output/`). Mudança feita só nela se perde na próxima atualização.

Depois do push, atualize a `-main` (rodar `atualizar.bat` com o Pajau fechado, ou copiar os arquivos mudados).

## Mapa do código (`highlights/`)

| Onde | O quê |
|---|---|
| `pipeline.py` | o fluxo inteiro: pedido → mapa → medições → plano → montagem |
| `ai/` | tudo que chama a IA: `intent.py` (pedido vira ficha), `plan.py` e `prompt.py` (escolha dos trechos), `director.py`, `check.py` (fiscal), `jury.py` (jurado do vídeo pronto), `scout.py` (olheiro), `who.py` (quem é quem), `covers_ai.py`, `framing.py`, `providers.py` (Claude/OpenAI, assinatura ou chave) |
| `analysis/` | medições sem IA: `audio.py`, `transcribe.py`, `health.py` (vida do jogador), `boss.py` (vida do boss), `camera.py`, `scenes.py`, `rules.py` (intervalos proibidos) |
| `montage.py` | ordem, câmera lenta, zoom, prévia do golpe mais forte |
| `export/` | FFmpeg e imagem: `shorts.py` e `framing.py` (Short vertical), `track.py` (câmera inteligente), `covers.py` + `cover_styles.py` (capas), `ffmpeg.py`, `transitions.py`, `series.py` (playlists), `soundtrack.py` (música de fundo) |
| `learn.py` | 📈 Aprendizado: números do YouTube por vídeo, lições, testes do canal |
| `youtube.py`, `tiktok.py`, `live.py` | publicar, agendar, transmissão |
| `web/` | a interface (`app.py` FastAPI, `logic.py`, templates) em `127.0.0.1:7860` |
| `cli.py` | `main.py ui`, `main.py auto ...` |

## Rodar e testar

- Windows (o PC do usuário): `.venv\Scripts\python.exe -m pytest -q` dentro da `-main`, ou da `-git` apontando para o Python da `-main`. Abrir: `Pajau.bat`. Instalar do zero: `instalar.bat`.
- Linux/Mac: `make instalar`, `make pajau`, `make testes`.
- Os testes ficam em `tests/` e não precisam de IA. Rode tudo antes de cada commit. No Windows 7 testes já falham por ambiente (permissão de arquivo, WSL, ffmpeg gerando jpg): `test_camera`, `test_capa_live` (2), `test_cleanup`, `test_compilation`, `test_wsl`, `test_youtube`. Falha nova fora dessa lista é sua.

## Regras de edição que não podem quebrar

- A gravação original nunca é alterada nem apagada.
- O que o pedido proíbe (golpe sofrido, morte, cutscene) é medido no PC e cortado à força, não fica só no prompt.
- Corte nunca começa nem termina no meio de uma frase.
- **Short:** nunca abre com cutscene; abre com o golpe mais forte e termina na recompensa (golpe final + até 2,5 s); câmera centraliza o jogador e chega perto na pose, na provocação e na queda do boss (enche a tela), abrindo na luta larga; sem punch zoom; fundo sem HUD borrado; sem legenda gravada; fade curto no fim.
- **Jurado:** vídeo reprovado (`ai/jury.py`), Short ou longo, não é publicado sozinho. Reprova também o que não tem contexto e a luta em que se apanhou demais (1,5 barra de vida ou mais na luta inteira, medida na gravação), e aí sugere repetir a missão. Vale venham os trechos da IA ou escolhidos à mão. Só a pessoa, no botão da tela Pronto, passa por cima; não use `by_hand=True` para desviar dele.
- **Capa de Short:** cena numa faixa larga com o texto acima, longe do título que o YouTube escreve embaixo; texto legível (`readable()` em `covers.py`) e a cor do destaque não repete a das 2 últimas capas do jogo (paleta em `cover_styles.py`; capa de live mantém a cor da série).
- Modo Estilo: sem dano, sem cutscene, sem texto.
- A pessoa sempre pode trocar na tela o que a IA escolheu, e a troca dela vale.

## O que nunca vai para o Git

`data/`, `output/`, `cache/`, `.env`, `client_secret*.json`, vídeos (`*.mp4`, `*.mkv`). Está no `.gitignore`; confira o `git status` antes do commit.

## Como trabalhar aqui

- Commits pequenos, em português, dizendo o que muda para quem usa. Push na `main` logo depois.
- Mudou uma regra ou decisão? Atualize este arquivo e o `docs/COMO-FUNCIONA.md` no mesmo commit.
- `docs/IA_ASSISTIDA.md` é a proposta do começo do projeto: histórico, não o estado atual.
- Decisões de canal se apoiam em dados (Aprendizado, YouTube Studio, vidIQ). Com poucos vídeos, diga que ainda não dá para concluir.

## Estado atual (dez/2026)

- Cada Short gerado grava uma ficha (`ficha.json`: versão do editor e opções que valeram), para o Aprendizado separar o efeito de cada mudança (#65). Shorts antigos contam como "versão desconhecida".
- Próximo, quando houver uns 20 Shorts com ficha: comparar por versão e por opção no Aprendizado (#65, passos 4 a 7).
