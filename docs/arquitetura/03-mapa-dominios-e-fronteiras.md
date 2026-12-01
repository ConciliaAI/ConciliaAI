# Mapa de Domínios, Fronteiras, Sobreposições e Concorrência

## 1. Bounded Contexts e Matriz de Migração

| Bounded Context | Responsabilidade central | Módulos atuais | Pacote alvo (`app/`) |
|---|---|---|---|
| **Core & Segurança** | Config tipada, hierarquia `ConciliaError`, `ErrorCode`, primitivas HMAC/PBKDF2/Tokens | `config.py`, partes de `auth.py`, `integrations/security.py` | `core/config.py`, `core/errors.py`, `core/security.py` |
| **Tenancy & Identidade** | Contas, Workspaces (clientes), Usuários, Perfis, Sessões, Limite de documentos | `auth.py`, `seed.py`, rotas em `main.py` | `domain/tenancy/`, `services/auth_service.py`, `services/workspace_service.py` |
| **Processamento Documental** | Envios, páginas, OCR/renderização, classificação local/IA, agrupamento, integridade, subtipos | `pipeline.py`, `ocr.py`, `analise.py`, `classificacao_subtipos.py`, `ia.py`, rotas em `main.py` | `domain/documentos/`, `services/ingestao_service.py`, `services/documento_service.py`, `services/revisao_service.py`, `workers/pipeline_worker.py`, `infra/ocr/`, `infra/ai/` |
| **Fiscal (XML & DANFE)** | Roteamento XML, parsers NF-e 55 / NFC-e 65 / CT-e 57 / NFS-e, XSD, leitura e conferência de DANFE | `fiscal.py`, `roteador_fiscal.py`, `fiscal_xml_comum.py`, `parser_*.py`, `validador_xsd.py`, `danfe.py` | `domain/fiscal/`, `domain/shared/`, `services/fiscal_service.py` |
| **Conciliação & Relatórios** | Fornecedores, contratos, aditivos, notas, 6 regras fixas, decisão, avisos, CSV e métricas mensais | `conciliacao.py`, `notificacoes.py`, rotas em `main.py` | `domain/conciliacao/`, `services/conciliacao_service.py`, `services/relatorio_service.py`, `infra/notifications/` |
| **Privacidade & Cofre** | Padrões PII, proteção pré-IA, mascaramento público, AES-256-GCM e revelação auditada | `cofre.py`, `originais.py`, `anonimizar.py`, `protecao_ia.py` | `domain/privacidade/`, `infra/storage/` |
| **Integração ERP** | Credenciais ERP, escopos, máquina de estados `Idempotency-Key`, auditoria imutável | `integrations/erp.py`, `integrations/admin.py`, `integrations/auth.py` | `domain/integracoes/`, `services/integracao_service.py`, `api/routers/erp_v1.py`, `api/routers/integracoes_admin.py` |
| **Avaliação & Gabarito** | Geração de lote sintético, digitalização e medição contra gabarito | `avaliacao.py` | `services/avaliacao_service.py` |

---

## 2. Responsabilidades Sobrepostas e Acoplamentos Confirmados

1. **`app/main.py` como monólito de API (1.212 linhas):** concentra middleware multi-tenant, validação de entrada via `dict`, regras de decisão (`_decidir`), exclusão em cascata (`excluir_documento`), composição de e-mail (`avisar_fornecedor`), geração síncrona de PDF/ZIP/miniaturas e queries SQL diretas.
2. **`GET` com efeito colateral de escrita:** `GET /api/ws/{ws}/fornecedores` (`app/main.py`) invoca `conciliacao.extrair_doc(d["id"])` gravando na tabela `docs` durante uma leitura.
3. **Acoplamento rota → rota:** `relatorio()` (`GET /api/ws/{ws}/relatorio.csv`) chama diretamente os handlers `divergencias()`, `notas()` e `fornecedores()`.
4. **Acoplamento reverso para FastAPI:** `app/auth.py`, `app/integrations/auth.py`, `app/integrations/admin.py` e `app/integrations/erp.py` levantam `fastapi.HTTPException` dentro de regras de validação/domínio e recebem `Request`.
5. **Duplicação de regras de domínio:**
   - Dígito verificador da chave fiscal de 44 dígitos implementado duas vezes: `danfe.dv_chave` e `fiscal_xml_comum.chave_status`.
   - Normalização Unicode sem acento implementada em `analise.norm` e `classificacao_subtipos.normalizar`.
   - Validação de extensão/tamanho e limite de documentos da conta duplicados entre `main.py`, `pipeline.py` e `integrations/erp.py`.
6. **Dependências circulares e acesso a privados:** imports locais dentro de funções para evitar ciclos (`config` ↔ `ia`, `avaliacao` ↔ `conciliacao`, `notificacoes` ↔ `conciliacao`/`ia`, `anonimizar` ↔ `protecao_ia`, `protecao_ia` ↔ `auth`/`db`/`originais`/`ocr`/`fiscal`) e acesso direto a `conciliacao._aditivos_do_contrato` e `auth._segredo`.
7. **Dependência dinâmica de script auxiliar:** `app/avaliacao.py` carrega `scripts/generate_synthetic_batch.py` em runtime via `importlib.util`.
8. **Ausência de contratos e catálogo de erros:** endpoints recebem `dict` sem schema Pydantic; erros usam exceções heterogêneas e `erp._sanitizar_envio` classifica erros por substring da mensagem interna.

---

## 3. Riscos Confirmados de Concorrência e Operações Bloqueantes

| ID | Localização | Problema confirmado | Impacto |
|---|---|---|---|
| **BL-01** | `app/main.py` (`exigir_login`) | Middleware `async def` executa até 3–4 consultas `db.q` síncronas no event loop em toda chamada `/api/*`. | Bloqueia o event loop do Uvicorn sob contenção de DB. |
| **BL-02** | `app/main.py` (`enviar`) e `app/integrations/erp.py` (`receber_documentos`) | Rota `enviar` (`async def`) executa `pipeline.criar_envio` (ZIP, SHA-256, AES-GCM, PyMuPDF/Pillow, XML e `conciliar`) no event loop; `erp.py` executa `db.q`/`db.transacao` no event loop e não acorda `trabalhador.acordar`. | Upload pesado trava todas as requisições HTTP concorrentes; ERP aguarda polling de 1,5s do worker. |
| **BL-03** | `app/db.py` | Conexão única global `_con` protegida por `_lock = threading.RLock()` tanto para SQLite quanto para Postgres, sem `busy_timeout` no SQLite e com DDL no *import-time*. | Serializa todas as leituras HTTP atrás de qualquer escrita; anula paralelismo no Postgres. |
| **BL-04** | `app/main.py` (`baixar_tudo`), `avaliacao`, `reprocessar` | Montagem integral do ZIP em `io.BytesIO` em memória e execução de trabalho pesado síncrono em endpoints HTTP sem limite de concorrência. | Risco de OOM em contas grandes e exaustão de threads. |
| **RC-01** | `app/arquivos.py` (`gravar`, `local`, `enviar`) | Arquivo temporário determinístico `.parcial` e `_pendentes.discard(t)` executado no callback fora de `_trava`. | Colisão (`FileNotFoundError`) em polling de miniaturas a cada 1,5s ou downloads simultâneos do Storage. |
| **RC-02** | `app/auth.py` (`_erros_login`) | Dicionário global mutado concorrentemente sem `threading.Lock` e sem limpeza de entradas expiradas. | Race condition no contador de tentativas e crescimento indefinido em memória. |
| **RC-03** | `main.py`, `conciliacao.py`, `seed.py`, `pipeline.py` | Padrões *check-then-act* (TOCTOU) não atômicos em `criar_conta`, `cadastrar_fornecedor`, `conciliacao.fornecedor`, `seed.criar_cliente` e deduplicação em `arquivos`. | `IntegrityError` (HTTP 500) ou duplicidade sob chamadas simultâneas. |
| **RC-04** | `app/pipeline.py` (`Trabalhador`) | Claim de envio na fila não é atômico; `UPDATE envios SET status='concluido'` sem `WHERE status='processando'` pode sobrescrever `cancelado`; `retomar` cria thread solta sem controle de shutdown. | Estado `cancelado` sobrescrito para `concluido`; risco de processamento duplicado em múltiplas réplicas. |
| **RC-05** | `app/conciliacao.py` (`_conciliando`, `_conciliar`) | Lock global único para todos os workspaces (local ao processo) e múltiplas gravações `db.x` sem transação única. | Um workspace lento bloqueia todos os outros; leituras concorrentes veem estado intermediário. |
| **RC-06** | `app/main.py` (`excluir_documento`) | Remoção de arquivos do disco/Storage e múltiplas deleções SQL fora de transação. | Falha parcial deixa banco ou storage inconsistente. |

---

## 4. Regras de Dependência e Invariantes Preservadas

### Regra de Dependência (DAG)
- `app/api/` → `app/services/`, `app/core/`
- `app/workers/` → `app/services/`, `app/domain/`, `app/infra/`, `app/core/`
- `app/services/` → `app/domain/`, `app/infra/`, `app/core/`
- `app/infra/` → `app/domain/`, `app/core/`
- `app/domain/` → **apenas biblioteca padrão Python e `app/core/errors.py`** (proibido importar `fastapi`, `starlette`, `sqlite3`, `psycopg`, `httpx`, `api`, `services` ou `infra`).

### Invariantes Obrigatórias
1. **Isolamento multi-tenant (`tests/test_isolamento.py`):** toda rota autenticada deve estar protegida pelo mecanismo *deny-by-default* (`PUBLICAS`, `SEM_RECURSO`, `_DONO`). Respostas `404` para ID inexistente e para recurso de outra conta devem ser idênticas byte-a-byte (`outra.text == nenhum.text`).
2. **Contrato Frontend (`frontend/src/api.js`):** erros HTTP continuam retornando o campo `"detail"` no JSON.
3. **Contrato ERP v1 (`docs/ERP_API_V1.md` e `tests/test_erp_endpoints.py`):** nenhum campo sensível (XML bruto, OCR integral, CPF, nomes/descrições livres, caminhos internos) pode ser exposto em `/api/erp/v1/*`, mantendo idempotência estrita com `tentativa_id`.
4. **Proteção Pré-IA e Cofre:** falha em `protecao_ia` bloqueia envio à IA (*fail-closed*); dados originais só são abertos após registro em `acessos` por `revisor` ou `admin`.
