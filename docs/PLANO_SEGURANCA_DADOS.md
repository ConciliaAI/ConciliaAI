# Plano integrado — Segurança e Engenharia de Dados

Branch de trabalho: `feature/seguranca-e-engenharia-de-dados`, originada da `develop`. Os itens são desenvolvidos em sequência, com testes e commits separados; nenhuma alteração deve ser integrada sem revisão da equipe.

| Item | Situação | Comprovação |
|---|---|---|
| SEG.01 — credenciais demonstrativas em produção | Implementado | `tests/test_seg01.py` |
| SEG.03a — cookies Secure e proteção por origem | Implementado, aguardando homologação | `tests/test_seg03.py` |
| SEG.03b — renovação de sessão e revogação ampliada | Pendente | Testes futuros |
| SEG.02 — matriz RBAC / operações e workspace | Pendente | Testes futuros |
| SEG.04 — cadastros, convites e escalonamento de perfil | Pendente | Testes futuros |
| DADOS.01 — rastreabilidade e preservação de originais | A auditar | Testes futuros |
| DADOS.02 — modelo canônico de dados fiscais | Pendente | Testes futuros |
| DADOS.03 — valores monetários em Decimal | Pendente | Testes futuros |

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
