# Contexto, Contêineres e Componentes

## 1. Visão de Contexto (C4 Nível 1)

A Concilia AI atende escritórios de BPO e empresas contratantes (organizados em **Contas** e **Workspaces** por cliente), recebendo lotes misturados de documentos via interface Web ou integração ERP máquina-a-máquina, processando OCR/XML/conciliação e notificando sistemas externos quando configurado.

```mermaid
flowchart LR
    Analista["Analista / Revisor / Admin (Navegador ou Celular)"] -->|"HTTPS (Cookie HMAC)"| Concilia["Concilia AI (Monolito Modular)"]
    ERP["ERP do Cliente"] -->|"HTTPS /api/erp/v1 (Bearer + Idempotency-Key)"| Concilia
    Concilia -->|"Texto e imagem mascarados (Opcional)"| IA["Provedores de IA (Gemini, Mistral, OpenRouter)"]
    Concilia -->|"Arquivos cifrados AES-256-GCM"| Storage["Supabase Storage ou Disco Local"]
    Concilia -->|"Dados e busca textual"| DB["SQLite WAL ou Postgres Supabase"]
    Concilia -->|"Webhooks JSON (Assincrono)"| Notif["Discord / Slack / Teams / Telegram"]
```

---

## 2. Contêineres e Implantação (C4 Nível 2)

A aplicação é empacotada em imagem Docker única (`Dockerfile`) atrás de proxy HTTPS (Caddy na VPS) e pode operar em modo local (SQLite + disco) ou multi-instância (Postgres + Supabase Storage), utilizando `CONCILIA_SERVIDOR` (`config.SERVIDOR_ID`) para identificar o nó dono de cada envio.

```mermaid
flowchart TD
    Proxy["Caddy (HTTPS / Reverse Proxy)"] -->|"HTTP :8000"| Uvicorn["Uvicorn + FastAPI (app/main.py)"]
    Uvicorn -->|"Serve build estatico"| Front["Frontend SPA (React 19 + Vite + Tailwind)"]
    Uvicorn -->|"Acorda evento threading.Event"| Worker["Trabalhador em Background (app/pipeline.py)"]
    Uvicorn -->|"SQL via app/db.py"| Banco["SQLite (FTS5) ou Postgres (tsvector)"]
    Worker -->|"SQL via app/db.py"| Banco
    Worker -->|"Renderizacao + OCR"| OCR["PyMuPDF + Pillow + RapidOCR (ONNX)"]
    Worker -->|"Fallback opcional pre-protegido"| IA["Gateway de IA (app/ia.py)"]
    Uvicorn -->|"Leitura / Escrita cifrada"| Armaz["app/arquivos.py (Disco + ThreadPool Storage)"]
    Worker -->|"Leitura / Escrita cifrada"| Armaz
```

---

## 3. Inventário dos Componentes Atuais (As-Is)

| Módulo | Linhas | Responsabilidades atuais | Observações de acoplamento |
|---|---|---|---|
| `app/main.py` | ~1212 | Factory FastAPI, lifespan, middleware de login/isolamento, todas as rotas Web (auth, contas, usuários, clientes, envios, páginas, documentos, revisão, conciliação, fiscais, busca, relatórios, configurações), helpers PDF/ZIP/CSV e SQL direto | Monólito de API com regras de negócio, queries SQL e renderização de PDF/ZIP misturados |
| `app/db.py` | ~479 | Conexão única `_con`, `_lock` global `RLock`, tradução SQLite→Postgres, transações (`BEGIN IMMEDIATE` / `SAVEPOINT`), `buscar_texto` (FTS5/`tsvector`), DDL e migrações em *import-time* | Ponto único de contenção global; DDL executada no import do módulo |
| `app/pipeline.py` | ~472 | Criação de envio, descompactação ZIP, despacho XML, inserção de páginas, thread `Trabalhador`, loop de processamento, agrupamento, integridade, indexação e aprendizado | Mistura ingestão, persistência, orquestração de worker e regras de agrupamento/integridade |
| `app/conciliacao.py` | ~407 | Cadastro de fornecedor/nota/contrato/aditivo, extração de campos de `docs`, 6 regras de conciliação, `Lock` global `_conciliando`, decisão humana e medição contra gabarito | Mistura regras puras de conciliação com múltiplas escritas SQL fora de transação |
| `app/danfe.py` | ~561 | Parser posicional de DANFE (PDF/OCR), cálculo de DV chave 44 dígitos, 11 regras de conferência interna e gravação em `documentos_fiscais` | Duplica `dv_chave` de `fiscal_xml_comum.py`; acopla parser e persistência |
| `app/fiscal.py` | ~408 | Utilitários CNPJ/BRL/datas, parser XML NFS-e, gerador XML nacional demo, extração local e por IA de contratos/aditivos/notas PDF | Mistura VOs utilitários, parser XML, gerador de teste e gateway de IA |
| `app/analise.py` | ~272 | Normalização de texto, regex básicas de PII/página, classificação local, prompt/schema de página para IA e fallback | Contém parte das regex de PII junto com classificação |
| `app/protecao_ia.py` | ~367 | Catálogo estendido de PII, mascaramento HMAC reversível por envio, recorte/conferência OCR de imagem pré-IA | Contém helper de banco `conhecidos_do_envio` e importa `auth._segredo` |
| `app/anonimizar.py` | ~111 | Etiquetas fixas (`⟦...⟧`), mascaramento em texto/linhas/imagem pública | Importa `protecao_ia` dinamicamente para categoria `"nome"` |
| `app/originais.py` | ~190 | Separação coluna pública vs coluna `privado` cifrada, mascaramento de campos/XML fiscais | Mistura regras de sanitização visual com CRUD SQL |
| `app/cofre.py` | ~84 | Criptografia autenticada AES-256-GCM (`CONCILIA_CHAVE_DADOS`) | Coeso e isolado; depende apenas de `cryptography` e env |
| `app/arquivos.py` | ~189 | Gravação/leitura cifrada local e sincronização assíncrona com Supabase Storage | Usa `.parcial` determinístico e `_pendentes.discard` fora de lock |
| `app/auth.py` | ~184 | PBKDF2-SHA256, cookie HMAC, rate-limit em memória (`_erros_login`), validação de usuário e dependências HTTP | Levanta `HTTPException` diretamente e acessa SQL |
| `app/integrations/` | ~721 | `erp.py` (rotas `/api/erp/v1`, idempotência), `admin.py` (CRUD chaves), `auth.py` (Bearer + escopos + auditoria), `security.py` (tokens SHA-256) | Mistura HTTP, máquina de estados de idempotência, SQL e auditoria |
| `app/ocr.py` | ~122 | Renderização PyMuPDF/Pillow e reconhecimento RapidOCR com `_trava` global | Coeso; CPU-bound compartilhado entre worker e reprocessamento |
| `app/ia.py` | ~267 | Rodízio entre Gemini, Mistral e OpenRouter com pausa por vaga e `httpx.post` por requisição | Estado `_situacao` em memória de processo; sem pool HTTP persistente |
| `app/notificacoes.py` | ~101 | Montagem de alertas para o sino e envio em background para Webhook/Telegram | Importa `conciliacao`/`ia` dentro da função; cria thread avulsa por envio |
| `app/fiscal_xml_comum.py`, `parser_*.py`, `roteador_fiscal.py`, `validador_xsd.py`, `classificacao_subtipos.py` | ~487 | Parsers XML (modelos 55, 65, 57), validação XSD local e classificador heurístico de subtipos | Bem modularizados; `classificacao_subtipos.py` duplica função de normalização |
| `app/avaliacao.py`, `app/seed.py`, `app/config.py` | ~300 | Medição com gabarito (`importlib` em `scripts/`), semeadura de demo/tipos, leitura de `.env` | Side-effect no import de `config.py` (`mkdir`); dependência circular `config` ↔ `ia` |
| `frontend/src/` | ~3750 | SPA React 19 (13 páginas, `api.js` esperando `dados.detail`, hash routing) | Consome `/api/*` via cookie `same-origin` |

---

## 4. Arquitetura-Alvo (To-Be: Monólito Modular em Camadas)

```mermaid
flowchart TD
    UI["Frontend React / ERP Externo"] --> API["Camada API (app/api/)<br/>Routers, Middlewares, Error Handlers, Schemas Pydantic"]
    API --> SVC["Camada de Servicos (app/services/)<br/>Casos de uso e Orquestracao"]
    WRK["Workers (app/workers/)<br/>Claim atomico, CAS e Shutdown gracioso"] --> SVC
    SVC --> DOM["Nucleo de Dominio (app/domain/)<br/>Entidades, VOs, FSMs, Regras puras, Portas, Erros"]
    INFRA["Infraestrutura (app/infra/)<br/>DB Pool, Repositorios, Storage/Cofre, OCR, IA, Notificacoes"] -. "Implementa portas" .-> DOM
    SVC --> INFRA
```

### Princípios Estruturais da Arquitetura-Alvo
1. **Regra de Dependência Unidirecional (DAG):** `api` → `services` → `domain` ← `infra`. O núcleo `domain` não importa `fastapi`, `sqlite3`, `psycopg` nem `httpx`.
2. **Erros Semânticos na Base:** `app/core/errors.py` define `ConciliaError` e `ErrorCode` antes da separação dos serviços, evitando vazamento de `HTTPException` para regras de negócio.
3. **Migração Incremental (*Strangler Fig*):** `app/main.py` e os módulos originais mantêm fachadas/reexports compatíveis durante a transição, garantindo execução contínua da suíte de testes e do frontend React a cada PR.
