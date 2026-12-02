# Fluxos Críticos do Sistema

Este documento mapeia os seis fluxos principais da plataforma e destaca os pontos de fronteira, persistência, segurança e concorrência.

## Fluxo 1 — Ingestão Web e ERP (com Idempotência)

```mermaid
sequenceDiagram
    autonumber
    participant C as "Cliente Web / ERP"
    participant API as "FastAPI (main.py / erp.py)"
    participant DB as "Banco (db.py)"
    participant PIP as "Pipeline (criar_envio)"
    participant ST as "Armazenamento (arquivos.py)"
    participant WRK as "Trabalhador (Thread)"

    alt "Origem Web (POST /api/ws/{ws}/envios)"
        C->>API: "Multipart arquivos (ate MAX_MB)"
        API->>API: "Valida perfil operador e limite de docs da conta"
        API->>PIP: "criar_envio(ws, arquivos, origem)"
    else "Origem ERP (POST /api/erp/v1/documents)"
        C->>API: "Multipart + Bearer + Idempotency-Key"
        API->>API: "Valida token, escopo documents:write, extensoes e total bytes"
        API->>DB: "BEGIN IMMEDIATE: reserva integracao_requisicoes (processando + tentativa_id)"
        alt "Chave existente"
            API-->>C: "Replay cacheado (concluido) ou 409 (conflito / processando / indeterminado)"
        else "Reserva nova"
            API->>PIP: "run_in_threadpool(criar_envio, ao_criar_envio=vincular_envio)"
        end
    end

    PIP->>DB: "Transacao: INSERT envios (recebendo) + vincula tentativa_id (se ERP)"
    loop "Para cada arquivo recebido"
        PIP->>DB: "Deduplicacao por sha256 em arquivos (ws)"
        PIP->>ST: "gravar() cifrado AES-256-GCM + enviar() assincrono Storage"
        alt "ZIP"
            PIP->>PIP: "_abrir_zip() com limite contra zip bomb"
        end
    end
    PIP->>PIP: "XMLs fiscais (importar_xml) -> notas ou documentos_fiscais"
    PIP->>DB: "Conta paginas (PyMuPDF/Pillow) e grava em paginas (pendente)"
    PIP->>DB: "Atualiza envio para concluido, recusado ou fila"
    API->>WRK: "acordar.set() (hoje apenas na rota Web)"
    opt "Se ERP"
        API->>DB: "Transacao: status=concluido + resposta_json + auditoria"
    end
    API-->>C: "200 / 202 / 409 / 422"
```

---

## Fluxo 2 — Processamento Página a Página, Retomada e Agrupamento

```mermaid
sequenceDiagram
    autonumber
    participant WRK as "Trabalhador (pipeline.py)"
    participant DB as "Banco (db.py)"
    participant ST as "Armazenamento (arquivos.py)"
    participant OCR as "OCR (ocr.py)"
    participant ANA as "Analise (analise.py)"
    participant CONC as "Conciliacao / DANFE"

    Note over WRK,DB: "Startup: envios em 'processando' do mesmo SERVIDOR_ID voltam para 'fila' (retomadas+1)"
    loop "Enquanto ativo"
        WRK->>DB: "SELECT envio status='fila' AND (servidor=? OR servidor IS NULL)"
        WRK->>DB: "UPDATE envios SET status='processando'"
        loop "Para cada pagina status='pendente' ordenada por n"
            WRK->>DB: "Checa status (pausado/cancelado) e falha_simulada"
            WRK->>ST: "ler() arquivo enviado cifrado (cache em memoria do lote)"
            WRK->>OCR: "renderizar() PNG em BytesIO + texto PDF ou RapidOCR"
            WRK->>ANA: "analisar() (IA protegida ou motor local)"
            WRK->>ST: "gravar() PNG da pagina cifrado + enviar() ao Storage"
            WRK->>DB: "originais.atualizar(paginas) + UPDATE envios.feitas"
        end
        WRK->>WRK: "agrupar(eid): cria docs, verifica integridade, indexa FTS5/tsv, identifica subtipo"
        WRK->>CONC: "extrair_envio(eid) + danfe.registrar_envio(eid) + conciliar(ws)"
        WRK->>DB: "UPDATE envios SET status='concluido', terminado_em=agora"
    end
```

---

## Fluxo 3 — Proteção Pré-IA (Fail-Closed) e Rodízio de Provedores

```mermaid
sequenceDiagram
    autonumber
    participant ANA as "analise.py / fiscal.py"
    participant PROT as "protecao_ia.py"
    participant OCR as "ocr.py"
    participant IA as "ia.py (Rodizio)"
    participant EXT as "Gemini / Mistral / OpenRouter"

    ANA->>PROT: "proteger_pagina(png, texto, linhas, anterior, escopo, conhecidos)"
    PROT->>PROT: "Valida texto minimo (>=25 alnum)"
    PROT->>PROT: "Identifica PII (padroes + conhecidos) preservando CNPJs/chaves/valores"
    PROT->>PROT: "Substitui PII por codigos HMAC ([PESSOA_XXXXXXXX]) no texto e anterior"
    PROT->>PROT: "Monta PNG branco colando apenas linhas liberadas com score >= 0.6"
    PROT->>OCR: "ler_imagem(nova_imagem) para auditoria visual"
    alt "PII forte detectado na imagem ou erro na protecao"
        PROT-->>ANA: "raise FalhaProtecao"
        ANA-->>ANA: "Nao envia a rede; fallback motor local com conf <= 39 (vai para revisao)"
    else "Protegido com sucesso"
        ANA->>IA: "gerar_json(prompt_seguro, schema, imagem_segura_b64)"
        IA->>PROT: "conferir_pedido(prompt) (ultima porta antes da rede)"
        loop "Para cada vaga ativa na ordem CONCILIA_IA_ORDEM"
            IA->>EXT: "HTTP POST com timeout"
            alt "429 / 402 / 401 / 403 / 5xx / timeout"
                IA->>IA: "Coloca vaga em pausa (_situacao) e tenta proximo provedor"
            else "JSON valido"
                IA-->>ANA: "Retorna dados + nome do provedor"
            end
        end
        alt "Todas as vagas falharam"
            IA-->>ANA: "raise SemIA -> fallback para motor local"
        end
    end
```

---

## Fluxo 4 — Revisão Humana, Re-extração e Conciliação

```mermaid
sequenceDiagram
    autonumber
    participant Rev as "Revisor (Revisao.jsx / Documento.jsx)"
    participant API as "FastAPI (main.py)"
    participant PIP as "pipeline.py"
    participant CONC as "conciliacao.py / danfe.py"
    participant NOTIF as "notificacoes.py"

    Rev->>API: "POST /api/docs/{did}/decisao (confirmar, dividir, juntar, pedir, reprocessar, corrigir_subtipo)"
    API->>API: "Exige perfil revisor e aplica decisao"
    API->>PIP: "Reindexa / reaprende exemplos / atualiza subtipo conforme acao"
    API->>CONC: "extrair_doc() para docs confirmados sem dados definitivos"
    API->>CONC: "danfe.pendentes(ws) + conciliar(ws)"
    CONC->>CONC: "Adquire _conciliando Lock"
    CONC->>CONC: "avalia cada nota vs contratos e aditivos vigentes (tolerancia + 6 regras)"
    CONC->>NOTIF: "nota_com_problema(ws, novas_divergencias) em thread daemon"
    API-->>Rev: "Retorna resultado da decisao"
```

---

## Fluxo 5 — Cofre AES-256-GCM e Revelação Auditada de Original

```mermaid
sequenceDiagram
    autonumber
    participant Rev as "Revisor / Admin"
    participant API as "main.py (_registrar_acesso)"
    participant DB as "Banco (acessos / docs / notas / paginas)"
    participant COF as "originais.py + cofre.py"

    Rev->>API: "POST /api/docs/{did}/revelar (ou /notas/{nid}/xml, /documentos-fiscais/{fid}/revelar)"
    API->>API: "Confere dono do workspace + exige perfil >= revisor + motivo (>= 5 chars)"
    API->>DB: "INSERT INTO acessos (registra ANTES de decifrar original)"
    API->>COF: "originais.abrir(tabela, registro)"
    COF->>COF: "AES-256-GCM decrypt com AAD = cabecalho + 'tabela:id'"
    API-->>Rev: "JSON/XML original com Cache-Control: no-store"
    opt "Se pagina de imagem com ?revelar=1"
        Rev->>API: "GET /api/paginas/{pid}/imagem?revelar=1"
        API->>DB: "Confere acesso registrado nos ultimos 30 min pelo mesmo login"
        API-->>Rev: "JPEG sem tarja (no-store)"
    end
```

---

## Fluxo 6 — Isolamento Multi-Tenant (*Deny-by-Default*)

```mermaid
sequenceDiagram
    autonumber
    participant Cli as "Requisicao HTTP"
    participant MW as "Middleware exigir_login"
    participant DB as "Banco (usuarios / workspaces / _DONO)"
    participant RT as "Handler da Rota"

    Cli->>MW: "Requisicao /api/*"
    alt "Rota em PUBLICAS ou prefixo /api/erp/v1/"
        MW->>RT: "Segue para rota (ERP valida Bearer proprio)"
    else "Demais rotas /api/*"
        MW->>MW: "Le cookie HMAC ou acesso livre"
        MW->>DB: "Consulta conta_do_usuario"
        alt "Sem usuario ou conta"
            MW-->>Cli: "401 Entre na sua conta para continuar"
        else "Usuario autenticado"
            alt "Caminho nao esta em SEM_RECURSO"
                MW->>DB: "Extrai ws de /api/ws/{ws} ou resolve via _DONO[recurso]"
                MW->>DB: "Confirma workspace_da_conta(ws, conta_id)"
                alt "Nao encontrado ou de outra conta"
                    MW-->>Cli: "404 Nao encontrado (identico para outra conta ou ID inexistente)"
                end
            end
            MW->>RT: "Prossegue com request.state.usuario"
        end
    end
```
