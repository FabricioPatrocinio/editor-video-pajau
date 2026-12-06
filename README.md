# Pajau

**Transforma uma live longa em vídeo de melhores momentos ou Short, com legenda, capa e envio para o YouTube.**
Você diz o que quer, a IA escolhe os trechos e você confere. Tudo roda no seu PC.

## Instalar (Windows 10 e 11)

1. No alto desta página, clique em **Code → Download ZIP** e descompacte.
2. Abra o **`instalar.bat`**. Quando ele perguntar qual IA usar, escolha **1** e entre na sua conta do Claude.
3. Para usar, abra o **`Pajau.bat`**.

**No Windows 11:** se não instalar com dois cliques, clique com o botão direito no arquivo e em **Executar como administrador**.

<details>
<summary>Linux e Mac</summary>

Precisa de `git`, `make`, `ffmpeg` e Python 3.

```bash
git clone https://github.com/FabricioPatrocinio/editor-video-pajau.git
cd editor-video-pajau
make instalar
make pajau
```

Para atualizar: `git pull && make instalar`.

</details>

## Atualizar

Feche o Pajau e abra o **`atualizar.bat`**. Seus vídeos e configurações continuam lá.

## Usar

**1. Pedido:** escolha o vídeo e escreva o que quer.

![Pedido](docs/img/1-pedido.jpg)

**2. Conferir:** veja os trechos e troque o que não gostar.

![Conferir](docs/img/2-conferir.jpg)

**3. Pronto:** escolha a capa, ajuste o título e a descrição, e baixe ou publique.

![Pronto](docs/img/3-pronto.jpg)

## Conectar o seu canal do YouTube

Opcional. Cada pessoa faz uma vez, no próprio PC:

1. Pegue o arquivo da chave: **[passo a passo](docs/YOUTUBE.md)** (grátis, uns 10 minutos). Um amigo de confiança também pode passar o dele.
2. Na tela **Pronto**, clique em **Já tenho o arquivo da chave**.
3. Clique em **Conectar ao YouTube** e escolha o seu canal.

Shorts também podem ir para o **TikTok**, como rascunho no app: **[passo a passo](docs/TIKTOK.md)**.

## Como funciona por dentro

O caminho de um vídeo, do pedido ao YouTube, em uma página: **[docs/COMO-FUNCIONA.md](docs/COMO-FUNCIONA.md)**.

## Quanto custa

- **Assinatura do Claude:** nada a mais, usa o limite do seu plano.
- **Chave de API (Claude ou OpenAI):** cerca de US$ 1 a 2 por live.

O selo no alto da tela mostra quanto você já usou.

## Seus vídeos e espaço no disco

- **🎞️ Vídeos** (no alto da tela): tudo que já foi montado. Abra um para baixar o vídeo e a capa.
- **🧹 Espaço**: apaga o cache e os vídeos prontos já publicados. Trechos, capas e números ficam. Short só sai depois de ir também para o TikTok: se você posta à mão, marque **já postei no TikTok** em 🎞️ Vídeos.

Sua gravação original nunca é apagada nem alterada pelo Pajau.

## Deu problema?

Rode o `instalar.bat` de novo. Se continuar, abra uma [issue](../../issues) contando o que apareceu.

## Apoie

O Pajau é livre e gratuito ([MIT](LICENSE)). Se te ajudou, considere um Pix: `fabricioschiffer@gmail.com`
