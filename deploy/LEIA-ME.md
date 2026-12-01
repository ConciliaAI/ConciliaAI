# Deploy da Concilia AI numa VPS

A Concilia roda em um contêiner Docker (o `Dockerfile` na raiz monta o front e a API). Na VPS da Hostinger
ela fica em `/opt/concilia-ai`, atrás do Caddy, que já cuida do HTTPS dos outros sites do servidor.

| O quê | Onde |
|---|---|
| Código | `/opt/concilia-ai/app` (clone do GitHub) |
| Configuração do contêiner | `/opt/concilia-ai/docker-compose.yml` (exemplo em `deploy/docker-compose.yml`) |
| Senhas e chaves | `/opt/concilia-ai/.env` (só o root lê; nunca vai para o Git) |
| Dados (banco e páginas) | volume Docker `concilia-ai_dados` |
| Endereço | porta interna `127.0.0.1:8095`, publicada pelo Caddy em `https://concilia.2.25.226.129.nip.io` |
| Log do último deploy | `/opt/concilia-ai/deploy.log` |

## Variáveis do `.env`

| Variável | Para quê |
|---|---|
| `CONCILIA_SENHA_ADMIN`, `CONCILIA_SENHA_REVISOR`, `CONCILIA_SENHA_OPERADOR` | Senhas das contas de demonstração (geradas no servidor com `openssl rand`) |
| `CONCILIA_CHAVE_DADOS` | **Obrigatória.** Criptografa os dados guardados. Sem a chave certa, o sistema não abre. **Se ela for perdida, os documentos não podem ser recuperados** (`docs/CRIPTOGRAFIA.md`) |
| `CONCILIA_SEGREDO` | Assina o cookie de login |
| `CONCILIA_SERVIDOR` | Nome deste servidor na fila de processamento |
| `GEMINI_API_KEY` | Liga a leitura com o Gemini (plano gratuito, só documentos de teste). Vazia, a Concilia usa só o OCR local |
| `CONCILIA_ACESSO_LIVRE` | `1` abre o sistema sem login: quem acessa o link entra direto no painel (para avaliação). Padrão `0` |
| `CONCILIA_USUARIO_LIVRE` | Usuário usado no acesso livre (padrão `admin`, da conta de demonstração) |

## Abrir para avaliação (sem login)

Acrescente `CONCILIA_ACESSO_LIVRE=1` ao `.env` e rode `docker compose up -d --force-recreate`. Para voltar a exigir
login, troque para `0` e rode o mesmo comando. Com o acesso livre, qualquer pessoa com o link usa a chave do
Gemini: no plano gratuito não há cobrança, mas o limite de requisições por minuto é dividido entre todos.

Para ver as senhas: `grep SENHA /opt/concilia-ai/.env` (como root).

## Atualizar depois de um push

**Antes da primeira atualização com criptografia:** siga [docs/CRIPTOGRAFIA.md](../docs/CRIPTOGRAFIA.md) para criar e guardar a chave, fazer uma cópia dos dados e testar a restauração. A versão antiga não abre os dados novos.

```bash
cd /opt/concilia-ai/app && git pull && cd .. && docker compose up -d --build
```

## Ligar a IA (Gemini)

Crie a chave em https://aistudio.google.com/apikey, edite `/opt/concilia-ai/.env`, preencha `GEMINI_API_KEY=` e rode `docker compose up -d` na mesma pasta.

## Tirar tudo do servidor

```bash
cd /opt/concilia-ai && docker compose down -v && cd / && rm -rf /opt/concilia-ai
cp /etc/caddy/Caddyfile.antes-concilia /etc/caddy/Caddyfile && systemctl reload caddy
```

O primeiro comando apaga o contêiner e os dados; o segundo devolve o Caddy ao que era antes da Concilia.
