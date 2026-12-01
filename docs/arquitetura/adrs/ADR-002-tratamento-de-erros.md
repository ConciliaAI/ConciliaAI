# ADR-002: Exceções de Domínio, Catálogo ErrorCode e Handlers Globais

- **Status:** Aceita
- **Contexto:** Os módulos atuais lançam exceções heterogêneas (`fastapi.HTTPException` em `auth.py` e `integrations/`, `LookupError`/`ValueError` em `conciliacao.py`, `XMLFiscalErro`, `ErroCofre`, `FalhaProtecao`, `SemIA`) e classificam falhas do worker no ERP por correspondência textual (*string matching* em `erp._sanitizar_envio`). Ao mesmo tempo, o frontend React (`frontend/src/api.js`) consome `dados.detail`, e `tests/test_isolamento.py` exige que respostas `404` de outra empresa e de ID inexistente sejam idênticas (`outra.text == nenhum.text`).
- **Decisão:**
  1. Centralizar em `app/core/errors.py` um catálogo `ErrorCode(StrEnum)` e a hierarquia `ConciliaError(message, code, status_code, details, headers)`.
  2. Fazer subclasses de `ConciliaError` herdarem das exceções padrão quando necessário para preservar retrocompatibilidade de `isinstance` nos testes existentes (`DomainValidationError(ConciliaError, ValueError)`, `ResourceNotFoundError(ConciliaError, LookupError)`, `InfrastructureError(ConciliaError, RuntimeError)`).
  3. Registrar handlers globais em `app/api/error_handlers.py` traduzindo `ConciliaError`, `StarletteHTTPException`, `RequestValidationError` e `Exception` para o envelope JSON retrocompatível `{"detail": ..., "error_code": "..."}`.
  4. Propagar `X-Request-Id` exclusivamente via **header HTTP** (e nos logs estruturados de erro), **nunca** dentro do corpo JSON de respostas 404, preservando a invariante anti-enumeração de `tests/test_isolamento.py`.
  5. Eliminar `HTTPException` das camadas de domínio e serviços (`auth.py`, `conciliacao.py`), mantendo adaptadores explícitos apenas onde testes unitários legados ainda testam contratos HTTP diretos (`app/integrations/auth.py`).
- **Alternativas consideradas:**
  - *RFC 9457 (`ProblemDetail`) com `type`/`title`/`instance` substituindo `detail`:* rejeitada no momento por quebrar `frontend/src/api.js` (`dados.detail`) e introduzir `instance`/metadados variáveis no 404.
- **Consequências:**
  - **Positivas:** Domínio e serviços independentes de FastAPI; erros rastreáveis por código estável (`ErrorCode`) e `X-Request-Id`; resposta uniforme em toda a API sem quebrar nenhum cliente existente.
  - **De atenção:** Novas validações Pydantic (DTOs) devem respeitar os status codes esperados pelos contratos atuais (`400` vs `422`).
