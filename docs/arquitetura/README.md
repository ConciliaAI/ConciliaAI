# Arquitetura da Concilia AI (ARQ. 01)

Documentação de referência da arquitetura atual, fronteiras de domínio, fluxos críticos, riscos confirmados de concorrência/acoplamento e plano evolutivo para um **Monólito Modular** escalável sem comprometer o nível de implementação existente.

## Documentos

| Documento | Conteúdo |
|---|---|
| [01-contexto-e-componentes.md](01-contexto-e-componentes.md) | Diagramas C4 (Contexto, Contêineres, Componentes), inventário de módulos atuais e arquitetura-alvo |
| [02-fluxos-criticos.md](02-fluxos-criticos.md) | Diagramas de sequência dos 6 fluxos centrais (Web, ERP, Pipeline/OCR, Proteção Pré-IA, Conciliação, Cofre, Multi-tenant) |
| [03-mapa-dominios-e-fronteiras.md](03-mapa-dominios-e-fronteiras.md) | Bounded contexts, matriz de migração, sobreposições de responsabilidade, riscos de concorrência e invariantes |

## Registros de Decisão Arquitetural (ADRs)

| ADR | Decisão |
|---|---|
| [ADR-001](adrs/ADR-001-monolito-modular.md) | Evolução para Monólito Modular em camadas com migração incremental (*Strangler Fig*) |
| [ADR-002](adrs/ADR-002-tratamento-de-erros.md) | Hierarquia `ConciliaError`, catálogo `ErrorCode`, envelope retrocompatível e invariante 404 anti-enumeração |
| [ADR-003](adrs/ADR-003-concorrencia-e-persistencia.md) | Desbloqueio do event loop, pool Postgres, SQLite WAL com locks granulares, atomicidade no worker e storage |

## Roadmap Priorizado (P0 → P1)

| Ordem | Item | Prioridade | Escopo |
|---|---|---|---|
| 1 | **ARQ. 01** | **P0** | Mapeamento de contexto, componentes, fluxos, domínios e ADRs |
| 2 | **ARQ. 04** | **P0** | Exceções de domínio (`ConciliaError`), catálogo `ErrorCode` e handlers HTTP centralizados |
| 3 | **ARQ. 02** | **P0** | Modularização incremental de `app/main.py` e `app/integrations/` em routers, serviços e repositórios |
| 4 | **ARQ. 06** | **P0** | Remoção de I/O bloqueante no event loop, pool de conexões, locks por workspace, CAS no worker e escrita atômica |
| 5 | **ARQ. 03** | **P1** | Centralização de entidades, value objects, máquinas de estado e regras puras em `app/domain/` |
| 6 | **ARQ. 05** | **P1** | DTOs Pydantic nas bordas HTTP + dataclasses e `Protocol` entre módulos internos |
