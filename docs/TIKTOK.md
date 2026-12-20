# Mandar Shorts para o TikTok

O Pajau manda o Short para a **caixa de entrada** do seu TikTok. Você abre o app, toca na notificação, cola a legenda (o Pajau deixa pronta) e posta. Lá dá para pôr uma música do TikTok, o que ajuda o vídeo a rodar.

> **Por que não posta sozinho?** O TikTok só deixa um app postar público depois de uma aprovação deles, e mesmo assim exige escolher à mão quem pode ver cada post. O rascunho evita isso tudo.

Você cria a chave **uma vez só**. É de graça.

### 1. Crie o app

1. Abra [developers.tiktok.com](https://developers.tiktok.com/) e entre com a sua conta do TikTok.
2. Vá em **Manage apps** e crie um app chamado `Pajau`.

### 2. Ligue o que o Pajau usa

1. Adicione o **Login Kit**. Plataforma: **Desktop**. Em **Redirect URI**, cole exatamente:
   ```
   http://127.0.0.1:7860/tiktok/voltar/
   ```
2. Adicione o **Content Posting API** (só o envio, não precisa do *Direct Post*).
3. Em **Scopes**, deixe marcados `user.info.basic` e `video.upload`.

### 3. Use o modo Sandbox

1. No alto da página do app, troque para **Sandbox** e crie um.
2. Em **Target users**, adicione a sua conta do TikTok.

Assim o app funciona para a sua conta sem mandar nada para revisão.

### 4. Conecte no Pajau

1. Na página do app (no Sandbox), copie o **Client key** e o **Client secret**. Nunca ponha na internet.
2. Na tela **Pronto** de um Short, cole os dois e clique em **Salvar a chave**.
3. Clique em **Conectar ao TikTok** e aceite.

Pronto. Com **Publicar sozinho** ligado, cada Short vai para o YouTube e para o TikTok ao mesmo tempo.

### Bom saber

- O TikTok aceita no máximo **5 rascunhos esperando por dia**. Poste ou apague os que estão na caixa de entrada.
- O rascunho não leva a legenda: copie na tela do Pajau.
- Vídeo de até 10 minutos.

### Armadilhas (20/12/2026)
- Não crie o app como **minijogo** nem dentro de uma organização "empresa": o portal pede verificação comercial (CNPJ) e trava. O app certo abre em `developers.tiktok.com/app/<id>` (não em `/portal/game/`).
- No Sandbox: **Platforms → Desktop**, e o campo "Web/Desktop URL" pode ser o canal do YouTube.
- **Direct Post** fica desligado: o Pajau só manda rascunho.
- Depois de configurar, clique em **Apply changes** e adicione a sua conta em **Sandbox settings → Target users**.
