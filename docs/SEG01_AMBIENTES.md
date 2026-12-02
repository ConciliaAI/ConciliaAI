# SEG.01 — Ambientes e identidades demonstrativas

A aplicação distingue desenvolvimento, testes, demonstração e produção por `CONCILIA_AMBIENTE`:

| Valor | Contas da empresa fictícia `demo` | Uso |
|---|---|---|
| `desenvolvimento` (padrão) | Permitidas | Máquina do desenvolvedor |
| `teste` | Permitidas | pytest com banco temporário |
| `demonstracao` | Permitidas | Ambiente isolado, **somente dados fictícios** |
| `producao` | Bloqueadas | Dados e usuários de empresas reais |

## Regras de produção

1. `auth.criar_usuarios_padrao()` não cria nem substitui senhas de usuários fictícios.
2. `auth.entrar()` rejeita contas associadas a `conta_id='demo'`, mesmo que a senha tenha sido personalizada.
3. Cookies assinados de sessões demonstrativas existentes são rejeitados quando o ambiente passa a produção.
4. Acesso anônimo demonstrativo (`CONCILIA_ACESSO_LIVRE=1`) impede inicialização.
5. Senhas demonstrativas conhecidas (`admin123`, `revisor123`, `operador123`) também são rejeitadas em contas reais, tanto no login quanto em novos cadastros.\n6. A autenticação de **contas reais com senhas próprias** continua disponível e as senhas não são modificadas automaticamente.

**Configuração produtiva no `.env` (exemplo):**

```dotenv
CONCILIA_AMBIENTE=producao
CONCILIA_ACESSO_LIVRE=0
```

É responsabilidade do operador **declarar corretamente o ambiente**. O padrão `desenvolvimento` existe para não interromper instalações locais já utilizadas; não deve ser usado como configuração de produção. O SEG.04 deverá tratar a política de criação de contas e convites. Não publique o ambiente de demonstração na internet com dados reais.

## Testes

```bat
.\.venv\Scripts\python.exe -m pytest -q tests/test_seg01.py tests/test_acesso_livre.py tests/test_api.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_concorrencia.py::test_arquivos_gravar_ler_e_miniaturas_concorrentes
```

O pytest força `CONCILIA_AMBIENTE=teste` e um banco isolado. Não precisa remover contas fictícias nem alterar as senhas locais.

## Gravação atômica no Windows

`app/arquivos.py` agora usa trava **por arquivo** nas operações locais de leitura, escrita e exclusão. Isso evita disputa entre threads durante `os.replace()` no Windows. A substituição tem retentativas limitadas para disputas externas transitórias (antivírus/indexação/outro processo). O formato AES-256-GCM e a chave não foram alterados.

## Limites que permanecem

- A configuração de produção ainda precisa ser verificada no deploy; esta mudança não detecta automaticamente exposições externas.
- SEG.02 (matriz RBAC completa), SEG.03 (CSRF e ciclo de sessão), SEG.04 (convites, cadastro e privilégios) permanecem no backlog.
- DADOS.02 (modelo canônico) e DADOS.03 (Decimal ponta a ponta) exigem PRs posteriores.
- A sincronização por arquivo vale para threads do mesmo processo; os retries auxiliam com conflitos externos, mas não implementam um lock distribuído entre servidores.
