# ERP API v1 — contrato de acesso e recuperação (PR #12)

## Escopo do acesso

As credenciais ERP são associadas a um **workspace** no cadastro. O workspace não é aceito do corpo, da query ou da rota ERP. Cada credencial recebe apenas os escopos necessários:

- `documents:write`: envia documentos para o workspace vinculado.
- `documents:read`: lista envios e consulta status, progresso e contagens.
- `results:read`: consulta os resultados fiscais estruturados.

A listagem `GET /documents` e o detalhe `GET /documents/{envio_id}` exigem `documents:read`. A consulta `GET /documents/{envio_id}/results` exige `results:read`. Uma credencial com apenas `documents:read` não pode consultar os resultados fiscais estruturados.

**Compatibilidade:** credenciais antigas que possuem `results:read` continuam autorizadas a consultar status e detalhe, além dos resultados. Isso evita interromper integrações existentes. Novas credenciais podem receber somente `documents:read` para acompanhamento operacional. A criação sem campo `permissoes` mantém o padrão legado `documents:write` + `results:read`; recomenda-se informar explicitamente os escopos mínimos necessários.

`results:read` consulta **todos os envios do mesmo workspace**, inclusive envios realizados pela interface ou por outras integrações. Não existe restrição por credencial de origem. A separação granular é por tipo de operação, não por origem do envio. Consultas a outros workspaces retornam 404. O ID de `documents/{envio_id}` é do **envio/lote**, não de documento individual.

## Dados expostos

Respostas de listagem e detalhe incluem metadados técnicos e operacionais: ID, timestamps, estado, totais, progresso e códigos de erro controlados. A rota `results` inclui IDs, tipo, confiança, páginas, status, valores monetários, modelo fiscal, número, chave de acesso fiscal e data de emissão. Não inclui XML original, OCR integral, caminhos internos, CPF em campo específico, nome original do arquivo, origem livre, nomes de pessoas/empresas nem descrição textual livre.

A chave de acesso fiscal pode conter CNPJ e deve ser tratada como dado empresarial protegido pelo controle de workspace. As permissões granulares separam consulta operacional e leitura dos resultados fiscais; elas não autorizam exposição adicional de nomes ou descrições livres. Não acrescentar campos sensíveis silenciosamente ao contrato v1.

Os endpoints exigem TLS na implantação e não substituem política de retenção de dados e acesso aos resultados.

## Adaptadores ERP

A API ERP v1 utiliza o adaptador interno `generico` para serializar os resultados canônicos do ConciliaAI em JSON. O adaptador atua na saída de resultados e mantém o contrato público v1; não altera o pipeline de ingestão, OCR, classificação ou conciliação.

O contrato interno está em `app/integrations/adapters/base.py`. O adaptador genérico está em `generico.py` e é selecionado pelo registro explícito em `registry.py`. O registro aceita apenas adaptadores incluídos pelo código da aplicação; o cliente ERP não pode informar um módulo Python, classe ou URL para carregar código dinamicamente.

A serialização usa listas permitidas de campos por tipo de resultado. Campos internos ou não previstos, como conteúdo XML bruto, CPF e caminhos de armazenamento, não são propagados automaticamente. A autorização `results:read` continua sendo exigida antes da consulta e o workspace continua vindo exclusivamente da credencial.

**Limitação da versão atual:** o adaptador genérico é o único implementado e conectado à API. Ainda não existem conectores específicos para TOTVS, SAP, Oracle ou outros fabricantes, nem sincronização de saída autenticada com esses sistemas. Cada futuro adaptador específico deverá mapear o contrato canônico para o formato do fornecedor, ter testes de contrato e ser registrado explicitamente; não deverá contornar autenticação, escopos, isolamento ou auditoria.

## Idempotência e recuperação

`Idempotency-Key` identifica um pedido por integração. Cada execução nova recebe `tentativa_id` UUID no banco; o vínculo do envio, a conclusão e o registro de falha exigem a mesma identidade. Uma execução antiga não pode vincular o envio a uma reserva recriada com a mesma chave.

A API de desbloqueio **rejeita** reservas em `processando`, mesmo com confirmação administrativa. Uma reserva `indeterminado` somente pode ser desbloqueada quando não há envio associado. Reservas com envio associado devem ser reconciliadas, sem desbloqueio automático.

Após queda/reinicialização, `processando` pode permanecer bloqueada: não existe detecção distribuída confiável da morte de um worker nem rotina automática de expiração. A recuperação desse estado requer procedimento operacional futuro, com garantia externa de que a tentativa antiga terminou, e transição auditada para `indeterminado`. Não edite o SQLite manualmente sem backup e revisão técnica.

O processamento do pipeline (arquivos, OCR, fila, banco) **não é atômico ponta a ponta**. O vínculo da reserva ao ID de envio é confirmado na mesma transação SQLite da criação do envio, mas falhas posteriores exigem inspeção.

## Limites

Até 20 arquivos por pedido ERP e até `CONCILIA_MAX_MB` MiB por arquivo e por requisição no total (padrão 300). O endpoint carrega os bytes em memória e ainda não oferece upload retomável. Não o exponha a grandes uploads simultâneos sem controle de infraestrutura.

## Verificação

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_erp_endpoints.py
.\.venv\Scripts\python.exe -m pytest -q tests
cd frontend
npm ci
npm run build
```
