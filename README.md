# Concilia AI

**Hack Garanhuns Tech 2026 · Desafio 3 — Document AI Factory (desafio proposto pela Bernhoeft)**

A Concilia AI recebe lotes grandes de documentos digitalizados e misturados, descobre onde cada documento começa e termina, agrupa as páginas, classifica o tipo, deixa o texto pesquisável (OCR) e manda para revisão humana o que não tem certeza. O foco é o documento que mais pesa na gestão de terceiros: a **nota fiscal de serviço (NFS-e)**, conferida contra o contrato do fornecedor. Também lê o XML de **NF-e (55), NFC-e (65) e CT-e (57)**, recebe documentos direto do **ERP** do cliente e tem um **scanner pela câmera** do celular.

> Ferramenta de apoio à conferência documental. Aponta diferenças e mostra de onde elas vêm; não substitui análise jurídica, contábil ou tributária.

## Segurança e privacidade — SEG.01 a SEG.04 (validação local em 02/12/2026)

Esta branch implementa quatro etapas de segurança, testadas localmente antes da etapa de dados:

| Etapa | O que foi implementado | Situação |
|---|---|---|
| **SEG.01 — Credenciais** | Contas demonstrativas impedidas em produção e validação de credenciais | Implementada e testes aprovados |
| **SEG.02 — RBAC e isolamento** | Matriz de operações por perfil; separação por empresa; políticas por usuário e seleção individual dos workspaces; bloqueio por ID e filtro de listas e contagens | Implementada e testes aprovados |
| **SEG.03 — Sessões** | Cookies HttpOnly/Secure em produção, proteção por origem contra CSRF, rotação após 10h, validade deslizante de 12h e limite absoluto de 24h, revogação por sessão e global | Implementada e testes aprovados |
| **SEG.04 — Convites e privilégios** | Link de convite de uso único por 24h, token persistido apenas como hash, ativação com senha definida pelo destinatário, revogação, mudança de perfil confirmada por senha administrativa, encerramento das sessões anteriores, limitação de tentativas e auditoria | Implementada e testes aprovados |

**Resultado informado na validação local:** 457 testes Python aprovados, um ignorado e um aviso de depreciação de `fitz`; 6 testes JavaScript aprovados e build Vite concluído. Esses resultados **não substituem** homologação com usuários reais, revisão independente, configuração HTTPS/CSRF e testes em banco PostgreSQL no ambiente de implantação.

As alterações permanecem na branch `feature/seguranca-e-engenharia-de-dados`, **sem merge na `develop`**. A gestão por convite em produção não envia e-mail automaticamente; o administrador deve compartilhar o link. A documentação de implementação e validação está em [docs/PLANO_SEGURANCA_DADOS.md](docs/PLANO_SEGURANCA_DADOS.md).

## Engenharia de Dados — DADOS.01 a DADOS.03 (primeira implementação)

Implementadas em conjunto nesta branch. **Validação automatizada local aprovada em 02/12/2026**, conforme resultados enviados pelo desenvolvedor: 39 testes direcionados aprovados, 465 testes Python aprovados (1 ignorado, 1 aviso de depreciação de `fitz`), 6 testes JavaScript aprovados e build de produção Vite concluído sem erros. Ainda pendentes: revisão por outro integrante da equipe, homologação de cenários reais, verificação das migrações em PostgreSQL e merge autorizado para `develop`.

| Etapa | Implementação | Compatibilidade e limite atual |
|---|---|---|
| **DADOS.01 — Integridade/rastreabilidade** | Arquivos originais de novos envios recebem manifesto append-only (SHA-256, tamanho, workspace, envio e caminho portátil). Na leitura, um original com manifesto divergente é rejeitado. | Arquivos antigos continuam legíveis, sem hash retroativo; migrá-los exige procedimento e backup próprios. Arquivos derivados, como miniaturas, não recebem manifesto de original. |
| **DADOS.02 — Modelo fiscal canônico** | Nova representação `v1.0` para NFS-e, NF-e 55, NFC-e 65, CT-e 57, contratos e aditivos, com campos comuns, proveniência disponível, valores textuais e hash de origem quando conhecido. Persistida em `registros_canonicos`. | Somente novos registros entram automaticamente; parsers, tabelas originais e APIs existentes permanecem. A proveniência ainda depende do nível de detalhe fornecido por cada parser. |
| **DADOS.03 — Decimal** | Conciliação usa `Decimal`, arredondamento `ROUND_HALF_UP` por centavo, e novos registros monetários ganham colunas textuais `*_decimal`. | As colunas legadas `REAL` e os retornos JSON numéricos continuam por compatibilidade. Não houve conversão em massa de dados históricos; precisão anterior não pode ser reconstruída sem a fonte. |

**Reproduzir os testes aprovados (Windows, raiz do projeto):**
```bat
git pull --ff-only origin feature/seguranca-e-engenharia-de-dados
.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_dados_01_02_03.py tests/test_conciliacao.py tests/test_parsers_fiscais.py tests/test_arquivos.py
.\\.venv\\Scripts\\python.exe -m pytest -q tests
cd frontend
npm test
npm run build
cd ..
```

**Importante:** validar em base de testes antes de utilizar dados reais. O manifesto é imutável no banco, mas não equivale a armazenamento WORM nem a assinatura digital com carimbo de tempo externo. As tabelas aditivas preservam os dados legados; recomenda-se backup, verificação de migração PostgreSQL e homologação do fluxo completo. Mais detalhes em [docs/PLANO_SEGURANCA_DADOS.md](docs/PLANO_SEGURANCA_DADOS.md).

## O problema

Grandes empresas contratam dezenas de micro e pequenas empresas. Cada uma manda contratos, aditivos e notas fiscais, muitas vezes digitalizados, fora de ordem e num arquivo só. Alguém precisa separar, ler e conferir se o que foi cobrado bate com o que foi contratado. Desde 01/11/2026 (Resolução CGSN nº 191/2026, premissa da proposta), MEI e empresas do Simples emitem NFS-e só pelo Emissor Nacional: o XML padronizado facilita a conferência automática.

## Como abrir

**Online:** **https://concilia.2.25.226.129.nip.io** (VPS com Docker e HTTPS; a banca pode entrar por **Criar conta**). Detalhes técnicos, arquitetura e outras formas de rodar em [Arquitetura e tecnologias](#arquitetura-e-tecnologias) e [Como rodar](#como-rodar).

No seu computador:

- **Linux:** Execute `./iniciar.sh` no terminal (veja o [Protocolo detalhado para Linux](docs/PROTOCOLO_LINUX.md)).
- **Windows:** Dê dois cliques em **`iniciar.bat`**.

Ele instala ou atualiza as bibliotecas, monta as telas e abre o navegador em **http://127.0.0.1:8000**. Precisa de Python 3.11+ e Node.js (para montar as telas; sem Node, abre a versão anterior delas). Deixe a janela aberta enquanto usa. Roteiro de teste para o time: **[docs/ROTEIRO_DE_TESTE.md](docs/ROTEIRO_DE_TESTE.md)**.

| Usuário | Senha | Pode |
|---|---|---|
| admin | admin123 | tudo: workspaces, usuários, integrações, configurações e avaliação |
| revisor | revisor123 | decidir dúvidas e divergências, avisar fornecedores, ver dados protegidos |
| operador | operador123 | enviar documentos e consultar |

São as contas da empresa de demonstração (senhas trocáveis no `.env`). Outra empresa entra por **Criar conta**, na tela de login, e cria um workspace para cada cliente. Banco no Supabase: **[docs/SUPABASE.md](docs/SUPABASE.md)**.

Roteiro da demonstração em **[LEIA-ME.md](LEIA-ME.md)**.

### Front novo (React + Tailwind)

As telas foram refeitas em `frontend/` (Vite, React, Tailwind, JavaScript), seguindo os layouts do Figma, e a API as serve em http://127.0.0.1:8000 (o `iniciar.bat` monta tudo).

Para mexer nas telas com recarga automática, ou testar o scanner no celular (a câmera exige https), rode também `cd frontend`, `npm install` e `npm run dev`: abre em **https://localhost:5173**, com um certificado de teste (na primeira vez: **Avançado → Continuar para localhost**). No celular, na mesma rede Wi-Fi, use o endereço "Network" que aparecer.

| Tela | O que faz |
|---|---|
| Login | Entrada com o painel da marca e a prévia do dashboard |
| Documentos (dashboard) | Bloco do scanner logo no topo, números do lote, pastas por tipo, tabela com filtro e exclusão, fila "Precisam de você" |
| Enviar documentos | Arrastar o lote, progresso página a página com miniaturas, pausar, retomar e cancelar, histórico com o resultado de cada envio |
| Revisão humana | Uma fila só com as dúvidas da leitura e as divergências nota × contrato; páginas lado a lado, respostas com atalhos 1, 2 e 3 |
| Documento | Página do documento, divergência com os valores, confiança da leitura e campos lidos; aprovar, rejeitar, baixar PDF e excluir |
| Busca | Busca no texto de todos os documentos, com os dados protegidos mascarados |
| Contratos | Contratos lidos, vigência (vencidos e a vencer), notas e divergências de cada um, aditivos e busca |
| Relatórios | Notas conferidas no mês (gráfico por situação), divergências por regra e as planilhas para baixar em CSV |
| XML fiscais | NF-e, NFC-e e CT-e importados: filtro por modelo e detalhes com emitente, destinatário, itens, tributos e validação |
| Scanner | "Escanear agora" no dashboard abre a câmera (traseira ou frontal), mostra a prévia e envia a foto para a leitura |
| Configurações | Abas: geral (IA, limite de confiança, tolerância e regras), dados protegidos, tipos de documento, usuários e convites de 24h com privilégios por perfil/workspace, integração com ERP e acerto da IA |
| Ajuda | O caminho de um documento, o que a Concilia faz e perguntas frequentes |
| Criar conta e workspaces | Cadastro da empresa no login; seletor de cliente na barra do topo e "Novo workspace" |

**SEG.04 — Gestão segura de usuários:** em produção, um administrador abre **Configurações → Usuários → Convidar pessoa**, escolhe `operador` ou `revisor` e os workspaces permitidos, gera um link de uso único válido por 24 horas e o compartilha por canal confiável. O convidado define uma senha própria de no mínimo 12 caracteres. Mudanças posteriores de perfil exigem a senha do administrador, encerram as sessões antigas do usuário e são auditadas. O cadastro direto de novos usuários com senha escolhida pelo administrador está disponível apenas para desenvolvimento/testes, não em produção.

Todas as telas estão no front novo; a pasta `web/` guarda a versão anterior, usada só quando o computador não tem Node. A interface escala junto com a largura e a altura da janela, mantendo as proporções do Figma (1440 px). Listas longas (fila de revisão, tabela de documentos) rolam por dentro e a tabela mostra 100 documentos por vez, pensando no limite de 100 mil documentos por conta.

## Requisitos do Desafio 3

| Capacidade mínima | Como funciona | Onde ver |
|---|---|---|
| Detecção de início e fim | Cada página recebe "começa um novo" ou "continua", por título, numeração ("2 de 9"), tipo e mudança de fornecedor | Enviar documentos → Ver envio |
| Agrupamento de páginas | Páginas seguidas do mesmo documento viram um documento | Ver envio, Documentos |
| Classificação por tipo | Nota fiscal, contrato, aditivo, medição, comprovante; novos tipos podem ser ensinados | Documentos, Configurações |
| OCR pesquisável | OCR local (RapidOCR) em toda página de imagem; busca no texto e download de PDF pesquisável | Busca, Documentos |
| Confiança e fila de revisão | Confiança por página e documento; abaixo de 75% vai para **Dúvidas da leitura**, mostrando qual página derrubou a confiança e por quê | Dúvidas da leitura |

| Diferencial | Como funciona |
|---|---|
| Multimodal | Com uma chave de IA no `.env`, a IA lê **imagem + texto** de cada página, já protegidos, e depois extrai os campos dos contratos só pelo texto protegido. Sem chave ou se falhar, usa a leitura local |
| Retomada após falha | Cada página é salva ao terminar; queda, reinício ou fechamento continua da próxima página, sem refazer as anteriores |
| Anonimização | Na tela, na busca, na imagem e no PDF: os dados pessoais reconhecidos ficam sempre mascarados. O original fica criptografado (AES-256-GCM); para ver, é preciso ser revisor e informar um motivo, e o acesso é registrado. Antes da IA: os dados pessoais reconhecidos viram códigos no texto, e a imagem só leva as linhas liberadas. Isso é proteção, não anonimização definitiva |

## Conferência das notas (o diferencial da proposta)

1. **XML da NFS-e** (leiaute nacional, ABRASF ou de teste) é lido direto, sem OCR. Nota em PDF também é aceita.
2. **Contratos e aditivos** passam pela separação e pelo OCR; o sistema extrai número, CNPJ, objeto, valor mensal, vigência e acréscimos.
3. **Regras fixas** cruzam cada nota com o contrato do fornecedor:

| Regra | Gravidade |
|---|---|
| Fornecedor sem contrato | crítica |
| Valor acima do contratado (considera aditivos vigentes na data da nota e a tolerância configurada) | alta |
| Nota fora da vigência do contrato | alta |
| Nota possivelmente duplicada (mesmo número, mesmo prestador) | alta |
| Serviço diferente do objeto do contrato | média |
| Nota emitida para outro tomador | média |

4. A equipe **aprova** (com justificativa) ou **rejeita** cada divergência, e pode **avisar o fornecedor** com uma mensagem pronta para o e-mail cadastrado.
5. Tudo vira **planilha** (divergências, notas, fornecedores, decisões, avisos) e fica na **trilha de decisões**.

Cada empresa cliente é um espaço separado, com seus fornecedores (cadastrados à mão ou pelo CNPJ dos documentos), contratos e notas.

## Outros documentos fiscais (XML)

XML de **NF-e (modelo 55), NFC-e (65) e CT-e (57)** são lidos direto, sem OCR nem IA, cada um pelo seu leitor (`app/parser_nfe.py`, `app/parser_nfce.py`, `app/parser_cte.py`). O sistema guarda emitente, destinatário, itens, tributos, frete, pagamentos e notas referenciadas, avisa XML repetido e, se os esquemas oficiais (XSD) estiverem instalados, valida o leiaute. Esses documentos aparecem na tela **XML fiscais** e ficam fora da conferência nota × contrato, que é só para serviços. PDFs e fotos também ganham um **subtipo** (DANFE, DACTE, NFS-e…) pelos sinais do texto. Detalhes em [docs/PARSERS_FISCAIS.md](docs/PARSERS_FISCAIS.md).

## Integração com ERP

O ERP do cliente pode mandar documentos e buscar os resultados sem ninguém abrir a tela, pela API `/api/erp/v1` com chave de acesso (Bearer):

| Rota | O que faz |
|---|---|
| `POST /api/erp/v1/documents` | Envia até 20 arquivos; com `Idempotency-Key`, o mesmo pedido repetido não é processado duas vezes |
| `GET /api/erp/v1/documents` | Lista os envios da empresa |
| `GET /api/erp/v1/documents/{id}` | Situação e progresso de um envio |
| `GET /api/erp/v1/documents/{id}/results` | Documentos lidos, com tipo, confiança, valores e chave fiscal (sem texto livre nem nomes) |

O administrador cria, troca e revoga as chaves em `/api/integracoes`; cada uso fica numa auditoria que não pode ser alterada. Detalhes em [docs/ERP_API_V1.md](docs/ERP_API_V1.md).

## Resultado medido

Lote fictício gerado com gabarito: 8 fornecedores, **124 páginas num TIFF só de imagem** (contratos de 9 páginas, aditivos e notas misturados; ~6% das folhas tortas, borradas e apagadas) + 24 XML de NFS-e. Processado no notebook, sem a chave da IA, em cerca de 5 minutos (OCR local, ~2 s por página).

| Medida | Resultado |
|---|---|
| Início e fim dos documentos (F1) | 97% |
| Documentos inteiros certos (páginas + tipo) | 88% |
| Páginas com o tipo certo | 93% |
| Enviados para revisão humana | 16% (as folhas ruins) |
| Acerto do que foi aprovado sem revisão | 100% |
| Notas com problema encontradas | 5 de 6, sem alarme falso (a 6ª esperava o contrato sair da revisão) |

Tudo o que o sistema errou foi para a revisão humana: nada errado foi aprovado sozinho. Os dados sintéticos são mais fáceis que documentos reais: os números servem para comparar versões e mostrar o fluxo, não como promessa de acerto. A tela **Acerto da IA** refaz essa medição com um lote novo.

## Arquitetura e tecnologias

Uma aplicação só (API + fila de processamento + telas), empacotada em um contêiner. O estado fica fora dela: no banco (SQLite ou Postgres) e nos arquivos (disco ou Storage do Supabase). Por isso a mesma imagem roda num notebook, numa VPS ou em várias máquinas ligadas ao mesmo banco.

```mermaid
flowchart LR
    U[Telas React<br/>navegador ou celular] -->|HTTPS| P[Caddy<br/>proxy e certificado]
    E[ERP do cliente] -->|API /api/erp/v1<br/>chave Bearer + Idempotency-Key| P
    P --> A[FastAPI<br/>API REST + telas]
    A --> F[Fila de envios<br/>uma página por vez<br/>com ponto de retomada]
    F --> R[Leitura de cada página<br/>PyMuPDF + RapidOCR]
    R --> C{Confiança}
    C -->|alta| D[Documento pronto]
    C -->|baixa| H[Revisão humana]
    R -. opcional .-> G[Proteção dos dados<br/>códigos + imagem só com linhas liberadas]
    G -->|protegido| L[IA multimodal<br/>imagem + texto]
    G -->|falhou: não envia| H
    X[XML NFS-e, NF-e,<br/>NFC-e, CT-e] --> Q[Leitores fiscais<br/>sem OCR]
    D --> K[Conciliação<br/>nota × contrato × aditivo vigente]
    Q --> K
    K -->|divergência| H
    A --- B[(SQLite ou Postgres<br/>busca de texto)]
    A --- S[(Disco ou<br/>Supabase Storage)]
```

| Camada | Tecnologia | Papel |
|---|---|---|
| Telas | React 19, Vite, Tailwind | Interface do Figma, servida pela própria API depois do build |
| API | Python 3.12, FastAPI, Uvicorn | Rotas REST, login por cookie assinado, perfis (admin, revisor, operador), contas e workspaces isolados |
| Fila | Trabalhador em segundo plano (`app/pipeline.py`) | Processa cada envio página a página e grava cada página ao terminar |
| Leitura | PyMuPDF, Pillow, RapidOCR (ONNX Runtime) | Renderiza PDF, TIFF e fotos e faz o OCR no próprio servidor, sem custo por página |
| IA | Gemini (`gemini-3.8-flash`, plano gratuito na fase de testes, opcional) | Lê imagem e texto protegidos para tipo e fronteira, e o texto protegido para os campos; sem chave ou em falha, usa a leitura local |
| Documentos fiscais | lxml, validação XSD | Leitores próprios de NFS-e, NF-e, NFC-e e CT-e direto do XML |
| Banco | SQLite (FTS5) ou Postgres no Supabase (tsvector) | Mesmo código para os dois; busca de texto nos dois |
| Arquivos | Disco local ou Supabase Storage | Imagens das páginas e originais |
| Integração | API `/api/erp/v1` | Chaves de acesso revogáveis, idempotência e trilha de auditoria imutável |
| Implantação | Docker (2 etapas), Docker Compose, Caddy | Imagem única; HTTPS automático na VPS |
| Qualidade | pytest (340 testes), GitHub Actions | Testes e build do front em cada push e pull request |

### Escalabilidade e robustez

- **Retomada após falha:** cada página é gravada assim que termina. Se o servidor cair ou reiniciar, o envio continua da página seguinte, sem refazer as anteriores.
- **Mais máquinas, mesmo banco:** com Postgres e Storage no Supabase, vários servidores atendem ao mesmo tempo. Cada envio fica com o servidor que o recebeu (`CONCILIA_SERVIDOR`), então nenhum é processado duas vezes.
- **Lotes grandes:** até 300 MB e 2.000 páginas por arquivo (configurável). A fila lê uma página por vez, o que mantém a memória estável em lotes de milhares de páginas.
- **Limite por conta:** até 100.000 documentos por conta, somando os workspaces, com isolamento total entre contas.
- **ERP sem duplicidade:** o mesmo pedido repetido com a mesma `Idempotency-Key` devolve o resultado original, mesmo com tentativas simultâneas.
- **IA com plano B:** se a API do Gemini falhar ou não estiver configurada, a leitura local assume, e a página registra qual motor foi usado.
- **Na dúvida, uma pessoa decide:** abaixo de 75% de confiança, ou com página repetida ou faltando, o documento vai para a revisão humana, com o motivo.
- **Dados protegidos:** documentos pessoais, conta, saúde, endereço, contato, nascimento e nomes com pista são mascarados no texto, na busca, na imagem e no PDF. Essa proteção não pode ser desligada. Ver o original (ou baixar o XML da NFS-e) exige perfil de revisor e motivo, e o acesso é registrado.
- **Separação entre empresas:** nas rotas com login, o sistema só libera o acesso quando confirma que o registro é da empresa da pessoa. Se não reconhecer o dono, responde 404. Os testes percorrem todas essas rotas, e uma rota nova sem dono definido faz o teste falhar.
- **Criptografia dos dados guardados:** arquivos, imagens, textos lidos e XMLs originais usam AES-256-GCM, com a chave fora do banco e da pasta de dados. As colunas comuns guardam só a cópia protegida e os dados usados na conferência, como CNPJ, valores e datas. Veja como funciona, o que fica aberto e os limites em [docs/CRIPTOGRAFIA.md](docs/CRIPTOGRAFIA.md).
- **Proteção antes da IA:** imagem, texto da página, informações da página anterior e texto dos campos passam por `app/protecao_ia.py`. Se a proteção falhar, nada é enviado, e o documento vai para a revisão humana (se uma pessoa já confirmou o documento, os campos são lidos só pela leitura local).
- **Testado a cada mudança:** 340 testes cobrem leitura, separação entre empresas, proteção dos dados antes da IA, criptografia, acesso ao original, conciliação, contas, ERP (concorrência e idempotência), Storage e migração do banco. O CI roda no SQLite; no Postgres, os testes precisam ser rodados separadamente.

## Como rodar

| Jeito | Comando | Endereço |
|---|---|---|
| Windows, um clique | `iniciar.bat` | http://127.0.0.1:8000 |
| Linux | `./iniciar.sh` | http://127.0.0.1:8000 |
| Docker | `docker build -t concilia-ai .` e `docker run -p 8000:8000 -v concilia-dados:/dados concilia-ai` | http://127.0.0.1:8000 |
| Produção (VPS) | `docker compose up -d --build`, roteiro em [deploy/LEIA-ME.md](deploy/LEIA-ME.md) | https://concilia.2.25.226.129.nip.io |

Configuração pelo `.env` (modelo em `.env.exemplo`): senhas das contas, `GEMINI_API_KEY` para ligar o Gemini, `DATABASE_URL` e `SUPABASE_*` para Postgres e Storage ([docs/SUPABASE.md](docs/SUPABASE.md)). Sem nada disso, roda com SQLite e OCR local.

Testes:
- **Linux:** `.venv/bin/pytest tests -q`
- **Windows:** `.venv\Scripts\python.exe -m pytest tests -q`

### Onde fica cada coisa

```text
app/conciliacao.py  regras de conferência, decisões e medição contra o gabarito
app/fiscal.py       leitura do XML da NFS-e e dos campos de contratos, aditivos e notas
app/pipeline.py     fila: recebe, renderiza, lê e agrupa as páginas; retoma após falha
app/analise.py      tipo, início de documento e confiança (local ou Gemini)
app/anonimizar.py   dados protegidos no texto e na imagem (na tela, na busca e no PDF)
app/cofre.py        criptografia dos dados guardados (AES-256-GCM)
app/originais.py    separa o original criptografado da cópia protegida
app/protecao_ia.py  protege o texto e a imagem antes de qualquer pedido à IA
app/parser_*.py     leitura do XML de NF-e, NFC-e e CT-e (roteador_fiscal.py escolhe o leitor)
app/classificacao_subtipos.py  subtipo do documento (DANFE, DACTE, NFS-e…) pelos sinais do texto
app/integrations/   API do ERP: chaves de acesso, envio, resultados e auditoria
frontend/           telas novas (React + Tailwind)
web/index.html      telas da versão anterior (Contratos, Configurações e Ajuda)
tests/              340 testes automáticos
Dockerfile          imagem única: monta o front e roda a API
deploy/             docker-compose e roteiro da VPS
```

O GitHub roda os testes e o build do front a cada commit (`.github/workflows/ci.yml`). Gerador de documentos fictícios com gabarito: `scripts/generate_synthetic_batch.py`.

## Time

| Pessoa | Principais entregas |
|---|---|
| Eduardo Noronha | Plataforma (separação, OCR, revisão humana, conferência nota × contrato), marca, layouts no Figma e o front novo em React (dashboard, envio, revisão, documento, busca, relatórios) |
| Leonardo Bernardo Maciel | Leitura de NF-e, NFC-e e CT-e, validação XSD, subtipos de documento, tela XML fiscais e o CI |
| Martha Machado Vieira | Integração com ERP: chaves de acesso, envio com idempotência, resultados e auditoria |
| Ruan Silva | Scanner pela câmera, `iniciar.sh` para Linux e o fluxo de branches do time |

Como o time trabalha (branches, PRs e testes): **[CONTRIBUTING.md](CONTRIBUTING.md)**.

## Limites (o que este MVP ainda não é)

- **Validado com dados fictícios.** Próximo passo: piloto com documentos reais de um cliente.
- Login, banco SQLite e segurança são de demonstração, não de produção. Ainda faltam uma política de retenção, a troca de chaves e testar a criptografia no Postgres. Os dados de versões antigas só ficam criptografados depois da migração. **Se a chave for perdida, os documentos não podem ser recuperados.**
- Com a IA ligada, os dados pessoais reconhecidos são escondidos antes do envio, mas **a proteção não pega tudo**. O principal limite são nomes sem pista, como rótulo, CPF ou qualificação: num teste com 40 páginas fictícias, eles apareceram em todas. CPF, telefone, e-mail, endereço e nomes com pista não apareceram nesse teste, que é pequeno e não garante o resultado com documentos reais. Nos planos gratuitos, os provedores podem usar o que recebem: só documentos fictícios. Antes de usar dados reais, faltam a proteção desses nomes, medição com documentos variados, provedores aprovados, contratos e avaliação da LGPD.
- A imagem protegida não leva logotipos, carimbos e assinaturas, e conferi-la com o OCR levou cerca de 1,6 s a mais por página no notebook. O efeito no acerto da IA ainda precisa ser medido.
- O XML de exemplo da NFS-e imita o leiaute nacional; falta validar com o XSD oficial e com notas reais. Para NF-e, NFC-e e CT-e a validação XSD existe, mas depende de instalar os esquemas oficiais, e o protocolo do XML não é uma consulta à SEFAZ.
- Leitura local leva cerca de 2 a 3 segundos por página digitalizada; lotes de milhares de páginas pedem mais de um processador trabalhando ao mesmo tempo.
- Os avisos ao fornecedor são gerados e registrados, mas o envio é feito pelo e-mail de quem revisa (não há servidor de e-mail).

## Próximos passos

- Buscar as notas automaticamente no Ambiente de Dados Nacional da NFS-e pelo CNPJ do tomador.
- Portal para o fornecedor enviar os próprios documentos.
- Conferir retenções (ISS, INSS) e boletins de medição.
