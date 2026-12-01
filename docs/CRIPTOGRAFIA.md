# Criptografia e acesso ao original

## Como funciona

1. O arquivo chega e é gravado **criptografado** (AES-256-GCM), no disco e no Storage (se estiver ligado).
2. O sistema abre o arquivo **só na memória** para ler e conferir.
3. O registro é gravado em duas partes:
   - **Cópia protegida:** nas colunas comuns, com etiquetas como `⟦CPF/RG protegido⟧`. A busca usa só essa cópia.
   - **Original:** criptografado na coluna `privado`.
4. As telas, a busca e o PDF mostram só a cópia protegida, e essa proteção não pode ser desligada.
5. Para ver o original, é preciso ser **revisor ou administrador** da empresa e informar um **motivo**. O acesso é registrado **antes** de o original ser aberto.

| Dado | Como fica guardado |
|---|---|
| Arquivos enviados (inclusive dentro de ZIP), imagens das páginas e miniaturas | Criptografados |
| Texto lido e posição das linhas, pessoa, CPF e trechos sensíveis | Criptografados. O banco também guarda a cópia protegida do texto |
| XML da NFS-e e dados completos de NF-e, NFC-e, CT-e e DANFE | Criptografados. O banco também guarda a cópia protegida dos dados que aparecem na tela |
| Senhas e chaves de integração | Só o **hash**, que não dá para desfazer (como antes) |
| CNPJ, razão social, valores, datas e número do contrato ou da nota | **Abertos**: são usados na conferência. O CPF reconhecido na razão social de MEI é escondido |
| Nomes dos arquivos, motivos de acesso, comentários, histórico, usuários e contatos cadastrados de fornecedores | **Abertos**: não coloquem dados pessoais em nomes de arquivos, motivos ou comentários |

Cada conteúdo fica preso ao seu registro ou arquivo. Se ele for alterado ou copiado para outro lugar, não abre.

O código da integração com o ERP não mudou. O TLS/HTTPS protege os dados **no caminho**, e esta criptografia os protege **depois de guardados**. Os arquivos recebidos do ERP passam pela mesma gravação.

## A chave

`CONCILIA_CHAVE_DADOS` fica no `.env` e **nunca** no Git, no banco ou na pasta de dados. Sem a chave certa, o sistema não abre.

- **No computador:** o `iniciar.bat` ou o `iniciar.sh` cria a chave na primeira vez. Se ela já existir, ele não a troca.
- **Com banco compartilhado:** todos usam **a mesma chave**. Quem cuida do servidor a envia por um canal seguro, nunca pelo chat. Para criar a **primeira** chave: `python scripts/preparar_chave.py --criar`.
- **No servidor:** crie a chave **uma única vez**, antes de atualizar. O comando abaixo não faz nada se já houver uma linha com a chave. Se a linha existir, mas estiver vazia, preencha a chave antes de continuar:

  ```bash
  cd /opt/concilia-ai && grep -q '^CONCILIA_CHAVE_DADOS=' .env || echo "CONCILIA_CHAVE_DADOS=$(openssl rand -base64 32)" >> .env
  ```

> **Se a chave for perdida, os documentos não podem ser recuperados.** Guarde uma cópia em um cofre de senhas, **separada** da cópia dos dados. Quem tiver os dados e a chave consegue abrir tudo.

## Criptografar dados antigos

Os dados antigos continuam funcionando e aparecem mascarados, mas **só ficam criptografados depois da migração**.

1. Primeiro, teste os passos em uma **cópia** dos dados.
2. Pare o sistema. Com banco compartilhado, pare em **todos** os computadores.
3. Copie o banco, os arquivos e o `.env`. Guarde a chave separadamente e **teste a restauração**.
4. Confira o banco e a pasta que aparecem e quantos itens faltam. Esta etapa não altera dados, mas cria as colunas e tabelas novas, se ainda não existirem:

   ```bash
   python scripts/criptografar_dados.py
   ```

5. Criptografe:

   ```bash
   python scripts/criptografar_dados.py --aplicar --copia-feita --sistema-parado
   ```

6. As contagens finais precisam ser zero e não pode haver aviso sobre o Storage. Abra o sistema e teste alguns documentos.

Na VPS, use a imagem nova e rode os comandos em um contêiner temporário, com o contêiner principal parado:

```bash
cd /opt/concilia-ai && docker compose build && docker compose stop
docker compose run --rm concilia python scripts/criptografar_dados.py
```

Com banco compartilhado, rode a migração em cada computador que guarda arquivos. Se a migração parar no meio, ela pode ser rodada de novo.

**As versões antigas do sistema não abrem os dados novos.** Isso vale para tudo o que for enviado depois da atualização, mesmo antes da migração. Para voltar à versão anterior, é preciso restaurar a cópia, e o que foi enviado depois dela se perde. As cópias antigas continuam **sem criptografia** e precisam ser protegidas ou descartadas com segurança. Versões anteriores mantidas pelo Storage, se houver, também precisam ser tratadas.

## Limites

- **A máscara não é anonimização.** Nomes sem pista e textos que o OCR não leu podem aparecer, inclusive nas imagens e na cópia protegida do banco. Nesta fase, use só documentos fictícios.
- A posição da tarja na imagem é uma estimativa.
- Enquanto está rodando, o sistema consegue usar a chave. A criptografia **não protege contra** quem controla o servidor nem substitui o controle de acesso. As rotas que abrem originais também conferem a empresa pelo registro.
- O sistema ainda aceita arquivos e registros antigos sem criptografia, mesmo depois da migração. Por isso, ele não percebe se alguém com acesso ao servidor trocar um conteúdo criptografado por outro aberto.
- Exemplos aprendidos por versões antigas podem ter palavras de nomes. A migração não os altera.
- Excluir um documento ainda não apaga o arquivo enviado, que pode conter outros documentos.
- O registro de acessos ainda pode ser alterado por quem tem acesso direto ao banco.
- Ainda faltam a troca da chave em uso e um cofre de chaves gerenciado (KMS).
- As mudanças ainda precisam ser testadas no Postgres.
- O prazo de guarda e o descarte precisam ser definidos com as áreas jurídica e fiscal.
