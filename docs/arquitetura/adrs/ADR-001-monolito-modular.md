# ADR-001: Evolução para Monólito Modular em Camadas via Strangler Fig

- **Status:** Aceita
- **Contexto:** A Concilia AI cresceu rapidamente até ~14,4 mil linhas distribuídas entre `app/main.py` (1.212 linhas), módulos de domínio/processamento (`pipeline.py`, `conciliacao.py`, `fiscal.py`, `danfe.py`), integrações ERP (`app/integrations/`), frontend React (`frontend/src/`) e 340+ testes automatizados em `tests/`. Embora as funcionalidades estejam consolidadas, `app/main.py` concentra roteamento HTTP, regras de negócio, SQL direto e renderização de PDF/ZIP, enquanto módulos internos importam ou dependem de FastAPI (`HTTPException`, `Request`) e contornam ciclos com imports tardios.
- **Decisão:** Adotar a arquitetura de **Monólito Modular em Camadas** com fronteira explícita de dependência (`api` → `services` → `domain` ← `infra`) e aplicar migração incremental pelo padrão **Strangler Fig**:
  1. Manter o empacotamento em processo/contêiner único (preservando `Dockerfile`, `iniciar.sh`, `iniciar.bat` e deploy com SQLite ou Postgres).
  2. Extrair routers finos (`app/api/routers/`) e serviços de aplicação (`app/services/`) sem quebrar URLs, payloads nem `tests/test_isolamento.py`.
  3. Manter fachadas finas de compatibilidade em `app/main.py` e nos módulos legados até que todos os imports e `monkeypatch` da suíte de testes sejam migrados.
  4. Consolidar entidades, value objects, máquinas de estado e regras puras em `app/domain/`, impedindo dependências para frameworks web, banco ou rede.
  5. Impor as fronteiras arquiteturais com teste automatizado baseado em análise estática (`ast`).
- **Alternativas consideradas:**
  - *Extração imediata para microsserviços:* rejeitada por adicionar latência de rede, complexidade operacional (orquestração distribuída, transações entre serviços) e risco alto ao empacotamento atual em notebook/VPS única.
  - *Reescrita big-bang:* rejeitada por risco elevado de regressão nas garantias de LGPD, cofre AES-256-GCM, idempotência ERP e isolamento multi-tenant.
- **Consequências:**
  - **Positivas:** Evolução segura a cada PR mantendo o CI verde; testabilidade unitária do domínio sem banco; remoção gradual de duplicações (`dv_chave`, `norm`, validações de upload).
  - **De atenção:** Durante a transição haverá módulos-fachada reexportando símbolos antigos, o que exige disciplina para remover as fachadas apenas após atualizar os testes dependentes.
