# ADR-003: Concorrência, Pool de Persistência e Atomicidade de Estado

- **Status:** Aceita
- **Contexto:** A auditoria do código identificou bloqueios do event loop (`exigir_login` e `enviar` chamando SQL/I/O síncronos em rotas `async`), uma conexão global única `_con` serializada por `RLock` em `app/db.py` (para SQLite e Postgres), escrita de arquivos temporários com nome `.parcial` fixo em `app/arquivos.py`, mutação sem lock em `auth._erros_login`, padrões TOCTOU em cadastros/deduplicação, ausência de guarda otimista na conclusão de envios pelo `Trabalhador` e lock global de processo (`_conciliando`) com múltiplas escritas fora de transação em `conciliacao.py`.
- **Decisão:**
  1. **Separação Async/Sync na borda HTTP:** nenhum acesso síncrono ao banco, criptografia, ZIP ou OCR deve ocorrer diretamente no event loop `asyncio`; middlewares/rotas `async` delegam trabalho bloqueante via `run_in_threadpool` (ou utilizam endpoints `def` síncronos no FastAPI) e streaming com arquivo temporário para downloads pesados (`/documentos.zip`).
  2. **Persistência desacoplada por motor:**
     - **Postgres:** migrar de conexão singleton + `_lock` global para pool de conexões (`psycopg_pool.ConnectionPool`), permitindo concorrência real entre requisições e workers.
     - **SQLite:** utilizar conexões por thread (`threading.local`) com `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`, `PRAGMA foreign_keys=ON` e `PRAGMA secure_delete=ON`, restringindo serialização em Python apenas a transações de escrita (`BEGIN IMMEDIATE`).
     - Mover inicialização de schema e migrações do *import-time* para `init_db()` explícito no `lifespan` e `conftest.py`.
  3. **Atomicidade em arquivos e estado:**
     - Substituir `.parcial` determinístico por arquivo temporário único (`NamedTemporaryFile` no mesmo diretório) seguido de `os.replace()`.
     - Proteger `_erros_login` com lock e eviction (abstraído por interface para futura migração distribuída).
     - Substituir fluxos *check-then-act* por `INSERT ... ON CONFLICT` ou transações atômicas (`UnitOfWork`).
     - No `Trabalhador`: realizar *claim* atômico do envio (`fila` → `processando`), aplicar guarda otimista `WHERE id=? AND status='processando'` ao concluir e implementar parada graciosa (`stop_event`) no shutdown do `lifespan`.
     - Na conciliação: granularizar locks por workspace (lock por chave em SQLite e `pg_advisory_xact_lock` no Postgres) e executar a gravação das divergências/notas em transação única.
- **Consequências:**
  - **Positivas:** Elimina travamentos sob uploads simultâneos, corrige corridas de miniaturas/cadastros/cancelamentos e destrava escalabilidade multi-instância no Postgres.
  - **De atenção:** Todos os repositórios e transações devem ser testados tanto com SQLite quanto validados contra a sintaxe suportada no Postgres (`CONCILIA_TESTE_POSTGRES`).
