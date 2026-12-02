# Plano integrado — Segurança e Engenharia de Dados

Branch de trabalho: `feature/seguranca-e-engenharia-de-dados`, originada da `develop`. Os itens são desenvolvidos em sequência, com testes e commits separados; nenhuma alteração deve ser integrada sem revisão da equipe.

| Item | Situação | Comprovação |
|---|---|---|
| SEG.01 — credenciais demonstrativas em produção | Implementado | `tests/test_seg01.py` |
| SEG.03a — cookies Secure e proteção por origem | Implementado, aguardando homologação | `tests/test_seg03.py` |
| SEG.03b — renovação de sessão e revogação ampliada | Renovação após 10h e limite absoluto de 24h implementados; aguardando homologação e testes | `tests/test_seg03_automatico.py`, `frontend/src/sessao.test.js` |
| SEG.02 — matriz RBAC / operações e workspace | Duas fases implementadas; execução e homologação da fase 2 pendentes | `tests/test_seg02_rbac.py`, `tests/test_seg02_workspaces.py`, `tests/test_isolamento.py` |
| SEG.04 — cadastros, convites e escalonamento de perfil | Implementado; aguardando testes e homologação | `tests/test_seg04_convites.py` |
| DADOS.01 — rastreabilidade e preservação de originais | Implementação inicial; testes locais pendentes | `tests/test_dados_01_02_03.py` |
| DADOS.02 — modelo canônico de dados fiscais | Implementação inicial; testes locais pendentes | `tests/test_dados_01_02_03.py` |
| DADOS.03 — valores monetários em Decimal | Implementação inicial; testes locais pendentes | `tests/test_dados_01_02_03.py` |

## SEG.03a — proteção CSRF de cookies

Quando `CONCILIA_AMBIENTE=producao`:

- Cookies emitidos pelo login e cadastro recebem `Secure`, além de `HttpOnly` e `SameSite=Lax`.
- Métodos `POST`, `PUT`, `PATCH` e `DELETE` que transportam o cookie de sessão exigem cabeçalho `Origin` (ou `Referer`) cuja **origem exata** esteja em `CONCILIA_ORIGENS_PERMITIDAS`.
- Sem `Origin` ou `Referer`, a operação com cookie responde `403` em produção (falha fechada). O middleware não usa `Host` ou `X-Forwarded-Host` como autorização automática.
- Integrações `/api/erp/v1/` usam token Bearer e não dependem do cookie; continuam com suas regras próprias.
- O comportamento de desenvolvimento e testes não muda.

**Configuração de exemplo para implantação pública, sob HTTPS:**

```dotenv
CONCILIA_AMBIENTE=producao
CONCILIA_ACESSO_LIVRE=0
CONCILIA_ORIGENS_PERMITIDAS=https://seu-dominio.example
```

Substitua pelo domínio real, incluindo protocolo e porta se houver. Para mais de um endereço, separe por vírgulas, sem `*`. Sem essa variável, mutações autenticadas por cookie serão rejeitadas em produção. **Não copie o valor de exemplo sem substituí-lo.**

O frontend usa `fetch` com `credentials: 'same-origin'` e browsers atuais enviam `Origin` para mutações; teste login, upload, revisão, alteração de configurações e logout atrás do proxy antes de ativar no deploy.

### Escopo atual e limites

Esta etapa implementa uma primeira camada de proteção contra CSRF usando Origin/Referer. Não é um token CSRF de dupla submissão; revisão adicional de políticas `SameSite`, proteção de subdomínios e renovação de sessões permanece no SEG.03b. Não use o backend via HTTP em produção.

### Testes no Windows

```bat
.\.venv\Scripts\python.exe -m pytest -q tests/test_seg01.py tests/test_seg03.py tests/test_acesso_livre.py
.\.venv\Scripts\python.exe -m pytest -q tests
```


## SEG.03b — Renovação explícita de sessão

- A rota `POST /api/sessao/renovar` renova a sessão **somente quando o cookie ainda é válido**.
- O SID anterior é persistido em `sessoes_encerradas`, dentro de uma transação. Uma segunda renovação concorrente usando o SID antigo recebe `401`.
- A sessão nova recupera nome e perfil atuais do banco, em vez de repetir dados antigos do cookie.
- Em produção, aplica-se também a proteção CSRF por `Origin`/`Referer` e o cookie recebe `Secure`.
- O frontend consulta `GET /api/sessao/status` e renova automaticamente **10h após a emissão** da sessão, quando ainda válida. O backend limita a validade deslizante a **12 horas**, com limite absoluto de **24 horas desde o login inicial**, que nem a renovação pode ultrapassar.
- O cliente React usa Web Locks para coordenar abas, fallback com lease em localStorage e revalidação de status para corridas; logout é propagado por BroadcastChannel e eventos storage. Nenhum token, SID ou senha é armazenado no localStorage.
- Tokens antigos sem o campo `inicio` calculam seu início como `exp - 12h`; renovação não reinicia a janela absoluta.
- `POST /api/sessao/encerrar-todas` encerra todas as sessões **do próprio usuário**: incrementa a versão persistente em `versoes_sessao_usuario` e apaga o cookie atual. Tokens antigos, inclusive legados sem `sv`, deixam de autenticar; novos logins usam a versão atual.
- Não é possível encerrar as sessões de outro usuário por essa rota. O controle é por login único, sem alterar as sessões de outros usuários da mesma conta ou de contas diferentes.
- A tabela é criada automaticamente tanto no SQLite quanto no PostgreSQL, preservando o banco existente. Revogação global só afeta as sessões humanas por cookie; chaves de integração ERP usam outro ciclo de vida.
- A atualização automática de perfil em sessões antigas e testes de homologação em ambiente real ainda devem ser verificados antes de encerrar o SEG.03.

### Testes de revogação global

```bat
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_seg03_revogacao.py tests/test_seg03_renovacao.py tests/test_seg03.py tests/test_seg01.py
```

### Testes de renovação

```bat
.\.venv\Scripts\python.exe -m pytest -q tests/test_seg03_renovacao.py tests/test_seg03.py tests/test_seg01.py
```


### Validar SEG.03b — renovação automática

No Windows, na raiz do repositório:

```bat
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_seg03_automatico.py tests/test_seg03_renovacao.py tests/test_seg03_revogacao.py tests/test_seg03.py tests/test_seg01.py
.\\.venv\\Scripts\\python.exe -m pytest -q tests
cd frontend
npm test
npm run build
```

Homologar manualmente duas abas simultâneas, timeout de 10h e expiração de 24h, logout e revogação a partir de outro dispositivo. Não integrar à develop antes da homologação.

## SEG.02 — autorização por operação e isolamento

Primeira fase implementada nesta branch:

- As rotas sensíveis de usuários, workspaces, revisão, conciliação, envios e avaliação usam a matriz declarativa em `app/api/permissoes.py`.
- Perfil desconhecido ou operação ausente da matriz é negado por padrão. Operações administrativas exigem `admin`; decisões e conciliação permitem `admin/revisor`; operações básicas de envio permitem os três perfis.
- `app/auth.py` consulta o perfil **atual** do usuário no banco em cada requisição. Rebaixamento e exclusão passam a ter efeito sem esperar expirar o cookie. A promoção também passa a valer imediatamente; revisar com a equipe se deve exigir novo login ou segunda confirmação para mudanças administrativas na SEG.04.
- Em rotas de workspace, a dependência valida novamente a titularidade da conta. O middleware continua negando recursos de outras empresas e recursos não reconhecidos com resposta `404`.
- Não foi criado gerenciamento de permissões por usuário ou vínculo por workspace individual nesta fase. A regra atual autoriza o perfil aos workspaces da própria **conta**; concessões finas por workspace exigem desenho de modelo e política na fase seguinte.
- Integrações ERP com token Bearer conservam sua autorização especializada.

### Validar no Windows

```bat
git pull --ff-only origin feature/seguranca-e-engenharia-de-dados
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_seg02_rbac.py tests/test_isolamento.py tests/test_seg03_automatico.py tests/test_seg03_renovacao.py tests/test_seg03_revogacao.py
.\\.venv\\Scripts\\python.exe -m pytest -q tests
cd frontend
npm test
npm run build
cd ..
```

Não integrar à `develop` antes da homologação. A matriz por operação é um primeiro incremento da SEG.02, não o encerramento de todo o RBAC.

## SEG.02 — Segunda fase: vínculos individuais de workspace

- Uma política por usuário é armazenada em `politicas_workspace_usuario`. Os vínculos permitidos são persistidos em `usuario_workspaces`, com chave composta `(usuario, ws)`.
- **Compatibilidade com contas existentes:** ausência de política mantém acesso aos workspaces da mesma conta. Um administrador pode ativar explicitamente o modo restrito para `operador` ou `revisor`. Política restrita sem workspaces concede **zero** acesso. Novos clientes não são automaticamente liberados ao usuário restrito.
- Administradores conservam acesso integral à conta, evitando bloqueio administrativo acidental. Os vínculos são validados no servidor: não é possível atribuir workspace de outra conta nem configurar usuário alheio. Atualização atômica substitui o conjunto integral, evitando concessões parciais.
- `GET /api/usuarios/workspaces?usuario=...` e `POST /api/usuarios/workspaces` são exclusivos de administradores. A tela **Configurações → Usuários** oferece seleção de usuário, modo restrito e lista de clientes.
- O middleware verifica conta **e** vínculo individual em toda rota com workspace direto ou recurso por ID. Rotas de recursos não autorizados respondem `404`, como recursos inexistentes.
- `GET /api/estado` mostra somente os workspaces autorizados e contagens agregadas sobre eles; a interface não apresenta clientes ocultos.
- Os tokens de integração ERP continuam com suas próprias permissões de workspace e não são afetados pela ACL de usuários humanos.
- **Pendente:** executar os testes em SQLite e, quando possível, PostgreSQL; homologar a tela e o comportamento em duas sessões reais. Não foi realizado merge para `develop`.

### Comandos de validação — Windows, na raiz

```bat
git pull --ff-only origin feature/seguranca-e-engenharia-de-dados
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_seg02_workspaces.py tests/test_seg02_rbac.py tests/test_isolamento.py
.\\.venv\\Scripts\\python.exe -m pytest -q tests
cd frontend
npm test
npm run build
cd ..
```

## SEG.04 — convites e controle de privilégios

- Administradores geram convites em **Configurações → Usuários**. Cada convite contém um token aleatório de 256 bits, armazenado apenas como SHA-256, com validade de 24 horas e uso único.
- O link é mostrado **uma única vez** após a emissão. A aplicação não envia e-mails automaticamente: quem administra deve copiar e compartilhar o link com o destinatário por canal confiável.
- O destinatário ativa a conta no formulário de convite, escolhe sua própria senha (12 a 256 caracteres) e depois faz login. A ativação é transacional e usa atualização condicional para impedir consumo simultâneo ou reaproveitamento.
- Convites só podem criar usuários `operador` e `revisor`, com lista de workspaces validada na mesma conta. A política é aplicada na mesma transação de ativação, impedindo exposição temporária de workspaces não autorizados.
- É possível listar e revogar convites pendentes por usuário. Novo convite para o mesmo login substitui convites anteriores pendentes. Tokens usados, expirados e revogados são rejeitados.
- `POST /api/usuarios/perfil` exige conta administradora, **senha administrativa atual** e usuário pertencente à mesma empresa. Não permite mudar o próprio perfil; ao alterar outro usuário, invalida todas as sessões existentes desse usuário. O admin mantém acesso integral da conta conforme SEG.02.
- O cadastro direto legado por `POST /api/usuarios` permanece apenas para desenvolvimento/testes; **em produção é bloqueado** e deve ser substituído por convite.
- `POST /api/convites/validar` e `POST /api/convites/ativar` são públicos e sujeitos a limite de requisições específico. `POST /api/convites/criar`, listagem/revogação e alteração de perfis exigem RBAC de administrador.
- Os eventos `convite.criado`, `convite.ativado`, `convite.revogado` e `perfil.alterado` são registrados em `auditoria_seguranca` dentro das mesmas transações. A tabela inclui conta, ator, alvo, momento e perfis envolvidos, **sem tokens ou senhas**.
- Convites não são enviados por e-mail por não existir integração de entrega verificada. O token aparece apenas no link do navegador (fragmento `#`) e nos corpos JSON de validação/ativação, não em URL de API, listagem posterior, registro persistido ou na trilha de auditoria.

### Validar SEG.04 no Windows

```bat
git pull --ff-only origin feature/seguranca-e-engenharia-de-dados
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_seg04_convites.py tests/test_seg02_workspaces.py tests/test_seg02_rbac.py tests/test_isolamento.py
.\\.venv\\Scripts\\python.exe -m pytest -q tests
cd frontend
npm test
npm run build
cd ..
```

Em homologação manual: gerar convite para operador em workspace restrito, copiar o link, abrir em janela anônima, escolher senha, entrar e validar `404` para clientes não vinculados. Conferir convite expirado/revogado, revogação do próprio convite e mudança de perfil com senha administrativa. A `develop` não deve ser alterada antes da aprovação.


## Engenharia de Dados — DADOS.01, DADOS.02 e DADOS.03

Implementadas conjuntamente na branch de segurança, **sem merge em develop e sem migração destrutiva**.

### DADOS.01 — rastreabilidade de arquivos originais

- Novos arquivos recebidos em `pipeline.criar_envio` recebem registro em `manifestos_originais`, após gravação cifrada: `workspace`, `envio_id`, nome, caminho relativo portátil, hash SHA-256 dos **bytes originais decifrados**, tamanho e instante.
- Em `arquivos.ler`, arquivos com manifesto recebem comparação de hash e tamanho **após** a decifragem AES-GCM, com bloqueio caso haja divergência.
- A tabela é append-only com triggers no SQLite e PostgreSQL (sem UPDATE/DELETE). Não há migração automática de hash dos arquivos legados; eles permanecem legíveis e não são falsamente classificados como verificados.
- **Limite de escopo:** o manifesto não garante cópia imutável externa, retenção legal, prova de tempo confiável nem restauração automática de arquivo ausente. Essas características precisam de infraestrutura ou política de retenção adicional.

### DADOS.02 — padronização canônica

- Modelo canônico puro `app/domain/canonico.py`, versão `1.0`, com campos estáveis de família/modelo/número/data/chave, participantes, valores textuais, proveniência disponível, hash de origem quando disponível e avisos.
- Serviço `app/services/canonico_service.py` persiste em `registros_canonicos` com identificação por tabela de origem e id e verificação de pertencimento ao workspace. Os dados fornecidos à visão são previamente mascarados/protegidos.
- Novas NFS-e, notas DF-e 55/65/57, contratos e aditivos são registrados durante ingestão. Não são alterados os parsers originais nem o formato atual das respostas da API. O registro canônico não deve incluir XML bruto ou campos originais cifrados.
- **Limite:** não há backfill histórico nem revisão completa de todos os campos fiscais específicos por modelo; estruturas extensas permanecem na representação fiscal original.

### DADOS.03 — matemática monetária

- `app/domain/monetario.py` usa `Decimal(str(valor))`, `ROUND_HALF_UP` e escala de centavos para operação e tolerância; a regra `avaliar_nota` usa essa aritmética no lugar de operações entre floats.
- Novos registros em `notas`, `contratos` e `aditivos` preservam adicionalmente valores `*_decimal TEXT`, sem remover `REAL`. Na leitura, o núcleo prioriza os valores textuais exatos, com fallback para dados legados.
- A API permanece compatível com clientes atuais, inclusive planilhas e ERP, sem prometer que um float já arredondado poderá ser recuperado exatamente no passado.
- **Limite:** a ingestão legada de NFS-e ainda converte valores via float antes de persistir a sombra textual; para precisão fiscal integral desde os bytes XML, o parser original deve passar a conservar o valor textual na origem em uma evolução posterior.

### Testes e validação necessários

```bat
git pull --ff-only origin feature/seguranca-e-engenharia-de-dados
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_dados_01_02_03.py tests/test_conciliacao.py tests/test_parsers_fiscais.py tests/test_arquivos.py
.\\.venv\\Scripts\\python.exe -m pytest -q tests
cd frontend
npm test
npm run build
cd ..
```

Validar também uma ingestão real ou sintética de NFS-e e NF-e, conferência centavo a centavo e um arquivo original intencionalmente modificado em ambiente de testes. Fazer backup antes de qualquer ensaio com banco de produção. **Nenhuma etapa de DADOS está homologada em produção.**
