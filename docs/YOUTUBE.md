# Publicar direto no YouTube

Você cria uma chave do Google **uma vez só**. É de graça e leva uns 10 minutos. Depois, é só clicar em **Publicar**, ou deixar o Pajau publicar sozinho.

### 1. Crie o projeto

1. Abra [console.cloud.google.com/projectcreate](https://console.cloud.google.com/projectcreate) e entre com a sua conta do Google.
2. Nome do projeto: `Pajau`. Clique em **Criar**.
3. Confira no alto da página se o projeto `Pajau` está selecionado. Ele precisa continuar assim em todos os passos.

### 2. Ative o YouTube

Abra [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) e clique em **Ativar**.

Depois abra [YouTube Analytics API](https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com) e clique em **Ativar** também. É ela que deixa o Pajau aprender com os números do canal (tela **📈 Aprendizado**).

### 3. Prepare a tela de login

1. Abra [Google Auth Platform](https://console.cloud.google.com/auth/overview) e clique em **Começar** (ou *Get started*).
2. Nome do app: `Pajau`. E-mail: o seu. Público: **Externo**. Termine e clique em **Criar**.
3. No menu, abra **Público-alvo** (*Audience*) e clique em **Publicar app**.

> **Não pule o "Publicar app".** Sem ele, o Google desliga o acesso a cada 7 dias. Isso não mostra nada para ninguém: só tira o app do modo de teste.

### 4. Baixe a chave

1. Abra [Clientes](https://console.cloud.google.com/auth/clients) e clique em **Criar cliente**.
2. Tipo: **App para computador** (*Desktop app*). Clique em **Criar**.
3. Clique em **Baixar JSON** e guarde o arquivo. Nunca ponha na internet.

### 5. Conecte no Pajau

1. Na tela **Pronto** de qualquer vídeo, clique em **Já tenho o arquivo da chave** e escolha o JSON.
2. Clique em **Conectar ao YouTube** e escolha o canal.
3. O Google avisa que **não verificou o app**. É normal, porque o app é seu: clique em **Avançado → Acessar Pajau**.
4. **Marque todas as permissões** e continue.

Tem mais de um canal? Conecte uma vez em cada. O Pajau lembra qual conta é de qual canal, e confere o @ antes de aceitar.

### Um amigo também usa?

Cada um conecta o **próprio canal no próprio PC**. Um não vê nem mexe no canal do outro. Para a chave, há dois jeitos:

- **Mais simples:** você manda o seu arquivo JSON para ele, em particular. Ele pula para o passo 5. Os dois dividem os 100 envios por dia. Faça isso só com quem você confia, porque a chave é do seu projeto.
- **Separado:** ele cria a própria chave, do passo 1 ao 5.

## Bom saber

- **Público é o padrão, já em HD.** O YouTube libera todo vídeo novo primeiro em 360p e leva um tempo para preparar o HD. Por isso o vídeo sobe na hora e vai ao ar uns 20 minutos depois (Short) ou de 30 minutos a 3 horas depois (vídeo longo, conforme o tamanho). Com pressa, escolha **Público já**.
- **Publicar sozinho** vem desligado e vale para cada canal. Ligado, o vídeo sobe assim que fica pronto depois de você clicar em **Gerar**. Gerar o mesmo vídeo de novo não publica outra vez.
- **Vários de uma vez:** o padrão é o primeiro agora e os outros nos próximos horários livres do canal. Para vídeos longos, escolha **Público no próximo horário livre** em cada um. Quem põe no ar é o YouTube: depois do envio o PC pode ficar desligado.
- **Ritmo:** o Pajau olha o que já está no seu canal e deixa pelo menos 3 h entre dois Shorts (até 3 por dia) e 20 h entre dois vídeos longos. Se fosse encostar em outro vídeo, ele vai para o próximo horário livre e avisa. Para forçar, use **Público já**.
- **Horários:** começam em 12:00, 18:00 e 21:00. Troque pelos do seu canal, que estão no YouTube Studio em **Estatísticas → Público**. O próprio YouTube [diz](https://support.google.com/youtube/answer/141805?hl=en) que o horário não muda o desempenho a longo prazo: ajuda mais a manter constância do que a viralizar.
- **Capa:** o canal precisa estar [verificado por telefone](https://www.youtube.com/verify). A do Short entra alguns minutos depois do vídeo.
- **Limite:** até 100 envios por dia na chave. O canal também tem o limite dele.
- **Música da biblioteca do Shorts** só entra pelo app do YouTube. Se quiser usar, baixe o vídeo e publique pelo celular.
- **Ligar o Short ao vídeo completo:** no Studio, abra o Short, escolha o vídeo em **Vídeo relacionado** e salve. O YouTube pede [acesso aos recursos avançados](https://support.google.com/youtube/answer/14075157) e só aceita vídeo público ou não listado.
- **Playlist do jogo (opcional):** ligue no painel do YouTube e dê a permissão a mais. Quem não liga continua publicando igual.
- **Conectou antes de dezembro de 2026?** Para a tela 📈 Aprendizado, ative a YouTube Analytics API (passo 2), clique em **sair** no painel do YouTube e conecte de novo.
- **Para tirar o acesso:** clique em **sair** no Pajau e remova o `Pajau` em [myaccount.google.com/connections](https://myaccount.google.com/connections).

A chave e o acesso ficam só no seu PC, em `data/youtube.json`.
