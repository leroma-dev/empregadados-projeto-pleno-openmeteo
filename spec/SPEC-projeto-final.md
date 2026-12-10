# Spec: Projeto final do Lakehouse Sísmico

**Origem:** `docs/projeto-final.html` do repositório `ckoliveiraa/lakehouse-sismico`.
**Prazo:** entrega até **11/12/2026, 23:59 (UTC-3)**.
**Plataforma:** Databricks Free Edition, Unity Catalog, Job descrito em `databricks.yml`, repositório público no GitHub.

---

## 1. Objetivo

Levar o dado de uma API pública escolhida por você, da extração até a camada Gold, respondendo a uma pergunta de negócio. O critério de avaliação não é o volume de dados nem a sofisticação da pergunta. É cada camada cumprir o que promete e você conseguir explicar cada decisão.

## 2. Premissas desta spec

- A API escolhida é **Open-Meteo** (histórico de clima por dia, sem chave, JSON, parâmetro natural = cidade). Se você escolher outra API, mantenha a estrutura desta spec e troque apenas a seção 4 e os nomes de colunas.
- O nome do catálogo é `<catalogo>` (ex.: `clima_<seunome>`). Substitua em todos os lugares.
- Cidades usadas no exemplo (`cidade`, latitude, longitude) ficam em um dicionário `CIDADES` no notebook de extração. Use 3 cidades ou mais.
- Pergunta de negócio do exemplo: **"Em quais meses chove mais em cada cidade, e quantos dias por ano passam de 35 °C?"**

## 3. Arquitetura

```
Open-Meteo (archive API)
   │  01_extract  (notebook)    → JSON por cidade/mês na landing
   ▼
/Volumes/<catalogo>/bronze/landing/clima/<cidade>/<ano>-<mes>.json
   │  02_bronze   (notebook parametrizado por `cidade`, `inicio`, `fim`)
   ▼
<catalogo>.bronze.clima_raw          (Auto Loader, checkpoint por cidade)
   │  03_silver   (notebook parametrizado por `cidade`)
   ▼
<catalogo>.silver.clima_diario       (grão: 1 linha por cidade e data; MERGE por chave)
   │  04_gold     (notebook)
   ▼
<catalogo>.gold.chuva_mensal_por_cidade
<catalogo>.gold.dias_calor_extremo
```

Job com quatro tasks em sequência (o nome é definido no `databricks.yml`), `depends_on` entre elas (extract → bronze → silver → gold).

## 4. Extração (requisito 2)

**Endpoint de exemplo:**
`https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lon}&start_date={inicio}&end_date={fim}&daily=temperature_2m_max,temperature_2m_min,precipitation_sum&timezone=America/Sao_Paulo`

Leia a documentação antes de codificar: limite de uso por pedido e por dia, formato das datas e campos `daily_units`.

**Regras:**

1. Um arquivo JSON por cidade e por mês, no caminho `/Volumes/<catalogo>/bronze/landing/clima/<cidade>/<ano>-<mes>.json`.
2. Cada arquivo guarda a resposta crua da API, sem transformação, mais a data da extração (`extraido_em`, UTC), gravada no próprio arquivo ou no nome.
3. **Conferência contra a API:** para cada arquivo, o número de datas em `daily.time` deve ser igual ao número de dias do mês (ou do intervalo). Todos os arrays de `daily` devem ter o mesmo tamanho. Se não baterem, a task falha.
4. Gere uma linha de log por arquivo: cidade, mês, nº de dias esperados, nº de dias recebidos.
5. A chamada à API é feita com retentativa limitada e espera entre pedidos. Não rode em loop sem pausa.
6. **Política de reexecução (B + C):**
   - **Padrão (B): pular o que já existe.** Se `clima/<cidade>/<ano>-<mes>.json` existe e passa na conferência da regra 3, a extração não chama a API. Uma segunda execução faz 0 chamadas, 0 linhas novas na Bronze e 0 linhas mexidas na Silver.
   - **Reextração explícita (C):** widget `reextrair = true` (no notebook `01_extract` e em `base_parameters` do Job). Grava um novo snapshot `<ano>-<mes>__<extraido_em>.json`. **Nunca sobrescreve** arquivo existente.
   - **Motivo:** sobrescrever no mesmo caminho faz o Auto Loader ignorar a versão alterada, pois ele já marcou o arquivo como processado. A mudança se perderia sem erro.

## 5. Bronze parametrizada (requisito 3)

**Um único notebook** `02_bronze`, com widgets:

| Widget | Tipo | Exemplo |
|---|---|---|
| `cidade` | dropdown (chaves de `CIDADES`) | `sao_paulo` |
| `inicio` | text | `2025-01-01` |
| `fim` | text | `2025-12-31` |

- A landing e a tabela saem do parâmetro `cidade`. Ninguém escolhe caminho à mão.
- Ingestão com **Auto Loader** (`cloudFiles`, formato JSON) da landing para `<catalogo>.bronze.clima_raw`.
- Checkpoint **por cidade**: `/Volumes/<catalogo>/bronze/checkpoints/clima/<cidade>`. Um checkpoint compartilhado entre cidades quebra quando as tasks rodam em paralelo.
- Colunas técnicas: `_arquivo`, `_ingerido_em`, `cidade`.
- **Esperado:** na segunda execução com a mesma cidade, **0 linhas novas**. Sem reextração, a extração também faz 0 chamadas à API.
- **Revisões:** só chegam à Bronze com reextração (regra 6 da seção 4). O arquivo novo é ingerido como linhas novas, com `_arquivo` apontando para o snapshot. A Bronze não apaga versões antigas.

## 6. Silver com contrato (requisito 4)

Tabela `<catalogo>.silver.clima_diario`:

```sql
CREATE TABLE IF NOT EXISTS <catalogo>.silver.clima_diario (
  cidade           STRING  COMMENT 'Identificador da cidade (chave de CIDADES)',
  data             DATE    COMMENT 'Dia da observação, no fuso America/Sao_Paulo',
  temp_max_c       DOUBLE  COMMENT 'Temperatura máxima do dia, em °C',
  temp_min_c       DOUBLE  COMMENT 'Temperatura mínima do dia, em °C',
  precipitacao_mm  DOUBLE  COMMENT 'Precipitação total do dia, em mm',
  extraido_em      TIMESTAMP COMMENT 'Quando a extração gerou este registro (UTC). É a versão usada no MERGE',
  hash_conteudo    STRING  COMMENT 'SHA-256 dos valores do dia (temp_max_c, temp_min_c, precipitacao_mm). O MERGE só atualiza se mudar',
  _atualizado_em   TIMESTAMP COMMENT 'Quando o MERGE gravou esta versão'
)
COMMENT 'Uma linha por cidade e dia, na versão mais recente extraída. Escopo: período e cidades do parâmetro'
```

**Grão:** uma linha por `(cidade, data)`.

**Chave do MERGE:** `(cidade, data)`.

**Versão:** o critério é `extraido_em`. A API não traz campo de última atualização por dia, então a decisão é esta. Escreva no README que ela foi escolhida e por quê. O `hash_conteudo` (SHA-256 dos valores do dia) evita reescrever linhas cujos valores não mudaram, mesmo quando a extração é nova.

**Regras de conversão:** strings de data viram `DATE`; números viram `DOUBLE`; a Bronze não é alterada.

**Deduplicação antes do MERGE:** se a mesma `(cidade, data)` aparecer mais de uma vez na origem, fique com a de maior `extraido_em`. O `MERGE` exige uma linha de origem por chave.

**MERGE:**

```sql
MERGE INTO <catalogo>.silver.clima_diario AS t
USING origem AS s
ON t.cidade = s.cidade AND t.data = s.data
WHEN MATCHED AND s.extraido_em > t.extraido_em AND s.hash_conteudo <> t.hash_conteudo THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *
```

- **Esperado:** o segundo `MERGE` com a mesma origem mexe em **0 linhas**. Com reextração sem mudança de valor, também mexe em **0 linhas**, porque o `hash_conteudo` é igual.
- **Dedup e hash:** o `hash_conteudo` é calculado na Silver, a partir dos valores do dia. A Bronze não é alterada.
- **Escopo escrito com contagem:** o notebook registra quantas linhas vieram da Bronze, quantas ficaram depois do filtro de escopo e por quê (ex.: datas futuras, dias fora do período pedido). Os números vão para o README.

## 7. Data quality na Silver (requisito 5)

Escreva pelo menos **três regras a partir do dado**. Antes de escrevê-las, rode `SELECT` de mínimo, máximo, nulos e repetições na Bronze. Exemplos com base no tipo de dado:

| # | Regra | Como medir | Decisão sugerida |
|---|---|---|---|
| 1 | Chave `(cidade, data)` não nula e sem repetição | `COUNT(*) - COUNT(DISTINCT cidade, data)` e nulos na chave | Falha o Job se houver violação |
| 2 | Temperatura dentro de intervalo plausível (ex.: −40 °C a 50 °C) | Linhas fora do intervalo | Ficam na tabela com marca `dq_temperatura_suspeita = true` |
| 3 | `temp_min_c <= temp_max_c` | Linhas com min > max | Saem da Silver e vão para `<catalogo>.silver.clima_quarentena` |

Para cada regra, o notebook imprime **quantas linhas a violam** e a decisão tomada. A decisão escolhida, com o número, vai para o README. Se você escolher falhar o Job, explique o motivo.

## 8. Gold (requisito 6)

Pelo menos **duas tabelas**, cada uma respondendo a uma pergunta, com `CREATE OR REPLACE` e `COMMENT`.

**`<catalogo>.gold.chuva_mensal_por_cidade`**: pergunta "em quais meses chove mais?"

| Coluna | Descrição |
|---|---|
| `cidade` | |
| `ano`, `mes` | |
| `precipitacao_total_mm` | soma diária no mês |
| `dias_com_chuva` | dias com precipitação > 0 |

**`<catalogo>.gold.dias_calor_extremo`**: pergunta "quantos dias por ano passam de 35 °C?"

| Coluna | Descrição |
|---|---|
| `cidade` | |
| `ano` | |
| `dias_acima_35c` | dias com `temp_max_c > 35` |

**Conferência obrigatória:** a soma de `precipitacao_total_mm` na Gold, por cidade, tem que bater com a soma de `precipitacao_mm` na Silver, dentro de uma tolerância de ponto flutuante (ex.: `1e-6`). A mesma conferência de contagem de dias vale para a segunda tabela. Se não bater, o notebook falha.

## 9. Job e bundle (requisito 8)

`databricks.yml` na raiz do repositório:

- Bundle com um target `dev`.
- Job com quatro tasks: `extract`, `bronze`, `silver`, `gold`. O nome do Job é definido no `databricks.yml` durante a programação, e os comandos da seção 9.1 usam esse nome.
- `depends_on` entre elas, na ordem da arquitetura.
- Parâmetros do Job e da task: `base_parameters` da task `bronze` e `silver` com `cidade`, `inicio`, `fim`. Uma task por cidade é aceita, desde que cada uma use o próprio checkpoint.
- Compute serverless.
- Comandos da CLI sempre com `--profile <nome>` explícito. Não deixe a CLI escolher um perfil sozinha.

```bash
databricks bundle validate --profile <perfil>
databricks bundle deploy --target dev --profile <perfil>
databricks bundle run <nome-do-job> --target dev --profile <perfil>
```

**Esperado:** uma execução completa com todas as tasks verdes. Guarde o print do run.

### 9.1 Como executar o Job

**Pré-requisitos:**

1. Workspace no Databricks Free Edition, com Unity Catalog ativo.
2. Catálogo `<catalogo>` criado, com os schemas `bronze`, `silver` e `gold` e o volume `landing` (requisito 1).
3. Repositório público no GitHub, com o `databricks.yml` na raiz, conectado ao workspace pelo Git folder.
4. Databricks CLI instalada e autenticada num perfil nomeado: `databricks auth login --profile <perfil>`.

**Passos:**

1. Clone o repositório e entre na pasta: `git clone <url-do-repositorio> && cd <repositorio>`.
2. No `databricks.yml`, ajuste o nome do catálogo (`<catalogo>`) e o target `dev`.
3. Valide o bundle:
   `databricks bundle validate --target dev --profile <perfil>`
4. Faça o deploy do Job:
   `databricks bundle deploy --target dev --profile <perfil>`
5. Execute o Job:
   `databricks bundle run <nome-do-job> --target dev --profile <perfil>`, com o nome definido no `databricks.yml`
6. Para outra cidade ou outro período, rode pela interface do Job com *Run now with different parameters*, passando `cidade`, `inicio` e `fim`.
7. Acompanhe a execução em Workflows. As quatro tasks (`extract`, `bronze`, `silver`, `gold`) devem ficar verdes. Confira as contagens com o README e tire o print do run.
8. Rode o Job uma segunda vez com os mesmos parâmetros. Pela política B, a extração faz **0 chamadas** à API, a Bronze reporta **0 linhas novas** e o segundo `MERGE` da Silver mexe em **0 linhas**.
9. Para testar revisões, rode o Job com `reextrair = true`. A Bronze ingere os snapshots novos, e a Silver só muda as linhas cujo `hash_conteudo` mudou.

**Se alguma task falhar:** registre a task, a mensagem de erro e o que você tentou no README, na seção "onde travou".

## 10. Repositório e README (requisitos 7, 9 e 10)

**Repositório:** público, no GitHub, criado pelo Git folder do Databricks. Commits ao longo do trabalho, não um só no fim.

**Features, na ordem de construção (cada uma vira um commit no novo repositório público):**

1. `chore(estrutura): inicializar projeto, .gitignore seguro e utilitarios base`
2. `feat(bronze): implementar extracao validada e ingestao Auto Loader parametrizada, com testes unitarios da extracao e da conferencia de dias`
3. `feat(bronze): adotar snapshots mensais imutaveis e versionados na Landing (nome com `extraido_em`, SHA-256 do arquivo, nunca sobrescreve), com testes do hash, da imutabilidade e da politica de reextracao`
4. `feat(silver): criar contrato silver.clima_diario com Data Quality real, hash_conteudo e MERGE idempotente, com testes das regras de DQ, do schema e do MERGE por hash`
5. `feat(silver): adicionar coleta_em ao MERGE para capturar revisoes de valor, com testes do MERGE por versao e da revisao que atualiza so a linha alterada`
6. `feat(gold): construir tabelas analiticas SQL e reconciliacao ponta a ponta, com testes das duas tabelas e da soma contra a Silver`
7. `fix(gold): ajustar sintaxe RTAS e comentarios de colunas na camada Gold, com teste da sintaxe e dos comentarios`
8. `feat(gold): tornar reconciliacao bloqueante com LEFT JOIN e assert_true, com teste de falha na divergencia`
9. `feat(bundle): configurar Databricks Asset Bundle e Job serverless com 4 tasks (extract, bronze, silver, gold) e depends_on, com teste de validacao do databricks.yml`
10. `feat(reports): gerar portal e relatorios HTML interativos em pt-BR sobre clima (chuva mensal por cidade e dias acima de 35 C) com deploy GitHub Pages`
11. `fix(pages): separar build e deploy em jobs distintos no workflow do GitHub Pages`
12. `feat(reports): versionar exportador das tabelas Gold de clima (chuva_mensal_por_cidade, dias_calor_extremo) e atualizar docs`
13. `test(ci): consolidar a suite pytest de todas as camadas e criar o workflow de CI`
14. `test(seguranca): usar warehouse_id sintetico e adicionar teste de varredura de segredos no repositorio`
15. `docs(readme): adicionar slogan, visao geral, competencias e secao de autor do projeto com a API Open-Meteo`
16. `docs(readme): publicar documentacao completa com a API Open-Meteo, a pergunta de negocio, as decisoes (grao, chave, versao, escopo) e as evidencias`

**Decisões confirmadas:**

- **Ordem:** a sequência de 16 itens acima é a definitiva, com uma exceção: `hash_conteudo` foi antecipado do item 5 para o item 4, porque a política de reexecução (seção 4, regra 6) depende dele para não reescrever linhas sem mudança de valor.
- **Dependências:** a ordem indicada está correta. O `hash_conteudo` faz parte do contrato `silver.clima_diario` (item 4), e a revisão por valor (item 5) depende dele, a reconciliação bloqueante (item 8) depende das tabelas Gold (item 6), e o bundle (item 9) depende das camadas que ele orquestra.
- **Repositório:** as feats serão criadas em um novo repositório público. A lista é o plano de construção, não um histórico existente.
- **Testes:** cada camada é testada no próprio commit (feats 2 a 9), com testes pytest criados junto do código. A feat 13 consolida a suíte e cria o workflow de CI, e a feat 14 cria o teste de segredos. Todos os testes devem passar antes da entrega.
- **Segurança:** o teste de segurança (feat 14) deve ser criado e passar. Ele verifica que nenhuma credencial ou `warehouse_id` real está no código.
- **Publicação:** os dados dos relatórios são publicados no GitHub Pages. Isso só é permitido pela licença do Open-Meteo se o uso for não comercial, e exige atribuição (ver Licença abaixo).
- **Licença do repositório:** código sob MIT (arquivo `LICENSE`). Dados e relatórios derivados da Open-Meteo sob CC BY 4.0 (arquivo `LICENSE-DATA` ou seção no README), com crédito ao Open-Meteo. Não usar AGPLv3, que é a licença do código-servidor do Open-Meteo e não se aplica aqui. Isto é orientação de engenharia, não aconselhamento jurídico; se o curso exigir outra licença, ela prevalece.
- **Licença:** o Open-Meteo oferece a API gratuita para uso não comercial, com dados sob CC BY 4.0. Pelos termos, uso educacional e portfólio sem anúncios nem assinatura são não comerciais. Os relatórios devem citar a fonte e a licença, e o README também. Limites da API gratuita: 10.000 chamadas por dia, 5.000 por hora e 600 por minuto.
- **Entrega:** a spec inclui as instruções de execução do Job (seção 9.1).

**README deve conter:**

- a API, a pergunta de negócio e os parâmetros usados;
- a licença do código (MIT) e a licença dos dados e relatórios (CC BY 4.0), com crédito ao Open-Meteo;
- o desenho das camadas (o diagrama da seção 3);
- decisões: grão, chave, critério de versão (`extraido_em`), escopo com contagens, regras de DQ com número de violações e decisão;
- as contagens esperadas e as medidas (landing, Bronze, Silver, Gold, segunda execução com 0 linhas);
- onde travou, se travou.

**Chave de API:** a API escolhida aqui não usa chave. Se você trocar por uma que use, a chave fica em um *secret* do Databricks (`dbutils.secrets.get`) e **nunca** aparece em notebook, arquivo ou commit. Se uma chave já entrou num commit, revogue-a e gere outra.

## 11. Mapa de requisitos

| # | Requisito | Como verificar | Onde está |
|---|---|---|---|
| 1 | Catálogo `<catalogo>` com schemas `bronze`, `silver`, `gold` e volume `landing` | `SHOW SCHEMAS IN <catalogo>`; `LIST '/Volumes/<catalogo>/bronze/landing/'` | Setup / primeiro notebook |
| 2 | Extração com conferência contra a API | Log do notebook `01_extract`: dias esperados = recebidos por arquivo | `notebooks/01_extract` |
| 3 | Bronze parametrizada, um notebook | Widgets `cidade`, `inicio`, `fim`; landing e tabela derivadas | `notebooks/02_bronze` |
| 4 | Silver com contrato e MERGE por chave | `DESCRIBE TABLE EXTENDED` mostra COMMENTs; 2º MERGE = 0 linhas | `notebooks/03_silver` |
| 5 | Três regras de DQ com contagem e decisão | Saída do notebook com número de violações | `notebooks/03_silver` + README |
| 6 | Gold com duas tabelas, `CREATE OR REPLACE`, `COMMENT` e conferência | Soma Gold = soma Silver | `notebooks/04_gold` |
| 7 | Repositório público com commits ao longo do trabalho | `git log --oneline` com 6+ commits | GitHub |
| 8 | Job no bundle com `depends_on` e execução verde | `bundle validate`, `bundle deploy`, `bundle run` com sucesso | `databricks.yml` + print |
| 9 | README com API, pergunta, desenho e decisões | Revisão do próprio README | `README.md` |
| 10 | Sem chave de API no repositório e no histórico | `git log -p` e busca por chave | repositório |

## 12. Entrega

No formulário de entrega do repositório `ckoliveiraa/lakehouse-sismico` (issue template `projeto-final.yml`), envie:

- link do seu repositório;
- a API escolhida e a pergunta de negócio;
- conferências de cada camada: landing contra API, Silver contra Bronze, Gold contra Silver;
- idempotência: segundo `MERGE` com 0 linhas mexidas;
- regras de DQ, com quantas linhas violam cada uma e o que o notebook faz com elas;
- print do run do Job com todas as tasks verdes;
- onde travou, se travou.

## 13. Fora do escopo

- Streaming contínuo e Real-Time Mode.
- Change Data Feed para acumular revisões (é da aula 4 e opcional aqui).
- Dashboard.
- Mais de uma API no mesmo projeto.

## 14. Riscos e pontos de atenção

- **Prazo:** a entrega é em 11/12 às 23:59 (UTC-3). A aula de dúvidas foi em 09/12.
- **Limite de uso da API:** a API gratuita aceita até 10.000 chamadas por dia, 5.000 por hora e 600 por minuto. Se a cota for atingida, extraia por partes e registre no README.
- **Uso comercial:** o site de relatórios não pode ter anúncios, assinatura nem fins comerciais, senão a API gratuita deixa de valer e é preciso contratar um plano.
- **Atribuição:** os relatórios e o README devem citar Open-Meteo como fonte e a licença CC BY 4.0.
- **Repositório público:** o que estiver nele fica visível à turma. Revise antes do push.
- **Checkpoint:** um por cidade. Reaproveitar o mesmo checkpoint em outra cidade gera erro de `LOCATION_OVERLAP` ou reprocessamento.
- **Fuso e datas:** a API devolve datas locais. Defina o fuso uma vez e use-o em todas as camadas.
- **Reexecução:** sem a política B, cada execução reextrai tudo e reescreve linhas na Silver. Sem a política C, uma revisão da API se perde sem erro na Bronze. Ambas estão na seção 4, regra 6.
- **Exclusões da API:** o MERGE não tem `WHEN NOT MATCHED BY SOURCE`, então um dia removido pela API permanece na Silver. Documente como limitação no README.
