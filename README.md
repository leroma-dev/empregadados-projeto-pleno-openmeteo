# Lakehouse de clima com a API Open-Meteo

> Do JSON da API ao portal: um pipeline de clima que se reexecuta sem duplicar dados nem perder revisões.

## Pergunta de negócio

**Em quais meses chove mais em cada cidade, e quantos dias por ano passam de 35 °C?**

A resposta vem de duas tabelas Gold, uma para cada parte da pergunta, e de um portal HTML estático para consulta.

**Resultado:** o portal com as respostas está publicado em https://leroma-dev.github.io/empregadados-projeto-pleno-openmeteo/

## Visão geral

O projeto coleta o histórico diário de temperatura máxima, temperatura mínima e precipitação de sete cidades brasileiras, de 1º de janeiro a 31 de dezembro de 2025, pela API pública [Open-Meteo](https://open-meteo.com/) (archive API). Os dados passam por quatro etapas no Databricks, orquestradas por um Job de Databricks Asset Bundle em compute serverless.

Cidades: São Paulo, Rio de Janeiro, Belo Horizonte, Curitiba e Fortaleza (obrigatórias), mais Campinas e Manaus (opcionais). Fuso único do projeto: `America/Sao_Paulo`.


## Como executar

Pré-requisitos: workspace do Databricks Free Edition com Unity Catalog, permissão para criar catálogo, schemas e volumes, e a CLI autenticada em um perfil nomeado.

Não é preciso criar o catálogo `clima_openmeteo`, os schemas `bronze`, `silver` e `gold`, nem os volumes `landing` e `checkpoints`. A primeira task do Job, `setup`, cria o que estiver faltando e não altera o que já existe. As pastas de landing e checkpoints também são criadas por ela.

Valida o `databricks.yml` sem alterar nada no workspace. Resultado esperado: a CLI reporta o bundle como válido, sem erros.

```bash
databricks bundle validate --target dev --profile <perfil>
```

Envia o bundle ao workspace (target `dev`), com os notebooks e a definição do Job. Resultado esperado: o deploy termina sem erros, e o Job `clima_openmeteo` aparece em Workflows.

```bash
databricks bundle deploy --target dev --profile <perfil>
```

Executa o Job. Resultado esperado: as quatro tasks (`extract`, `bronze`, `silver`, `gold`) terminam verdes, com o status de sucesso do run e um link para acompanhar a execução.

```bash
databricks bundle run clima_openmeteo --target dev --profile <perfil>
```

Para revisões, rode o Job com `reextrair = true`. Para outra cidade ou outro período, use *Run now with different parameters*.

## Arquitetura

```
Open-Meteo (archive API)
   │  01_extract  (notebook)    → JSON por cidade/mês na landing
   ▼
/Volumes/clima_openmeteo/bronze/landing/clima/<cidade>/<ano>-<mes>.json
   │  02_bronze   (Auto Loader, checkpoint por cidade)
   ▼
clima_openmeteo.bronze.clima_raw
   │  03_silver   (explode, DQ, MERGE por chave)
   ▼
clima_openmeteo.silver.clima_diario          (grão: 1 linha por cidade e dia)
clima_openmeteo.silver.clima_quarentena      (linhas que violam a regra 3 de DQ)
   │  04_gold     (SQL + conferência bloqueante)
   ▼
clima_openmeteo.gold.chuva_mensal_por_cidade
clima_openmeteo.gold.dias_calor_extremo
```

### Etapas do pipeline

```mermaid
flowchart LR
    API[("Open-Meteo<br/>archive API")] --> EX

    subgraph Job["Job clima_openmeteo (serverless)"]
        direction LR
        EX["extract<br/>01_extract<br/>1 JSON por cidade e mês"] --> LAND[("Landing<br/>/Volumes/.../landing")]
        LAND --> BR["bronze<br/>02_bronze<br/>Auto Loader, 1 task por cidade"]
        BR --> RAW[("bronze.clima_raw")]
        RAW --> SI["silver<br/>03_silver<br/>explode, escopo, DQ, MERGE"]
        SI --> SIL[("silver.clima_diario")]
        SI -.->|"regra 3: min maior que max"| QU[("silver.clima_quarentena")]
        SIL --> GO["gold<br/>04_gold<br/>SQL e conferência bloqueante"]
        GO --> G1[("gold.chuva_mensal_por_cidade")]
        GO --> G2[("gold.dias_calor_extremo")]
    end

    G1 --> PO["Portal HTML<br/>GitHub Pages"]
    G2 --> PO
```

O Job `clima_openmeteo` tem quatro tasks em sequência, ligadas por `depends_on`: `extract` → `bronze` → `silver` → `gold`. As tasks `bronze` e `silver` rodam uma vez por cidade (`for_each`), cada uma com o próprio checkpoint.

## Fonte de dados e parâmetros

- **API:** Open-Meteo, archive API (`https://archive-api.open-meteo.com/v1/archive`). Não usa chave.
- **Variáveis diárias:** `temperature_2m_max`, `temperature_2m_min`, `precipitation_sum`.
- **Período:** 2025-01-01 a 2025-12-31, timezone `America/Sao_Paulo`.
- **Limites da API gratuita:** 10.000 chamadas por dia, 5.000 por hora e 600 por minuto. A primeira execução faz 84 chamadas (7 cidades × 12 meses), bem abaixo do limite.
- **Licença dos dados:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.pt-BR), com crédito ao Open-Meteo. O uso é educacional e de portfólio, sem anúncios e sem fins comerciais.

## Decisões de modelagem

| Decisão | Escolha | Motivo |
|---|---|---|
| **Grão da Silver** | uma linha por `(cidade, data)` | o dado da API é diário por cidade |
| **Chave do MERGE** | `(cidade, data)` | identifica cada dia de cada cidade de forma única |
| **Critério de versão** | `extraido_em` (maior vence) | a API não informa quando um dia foi atualizado, então a data da extração é a única referência de versão |
| **Hash de conteúdo** | `hash_conteudo` = SHA-256 dos três valores do dia | evita reescrever linhas cujos valores não mudaram, mesmo quando a extração é nova |
| **Deduplicação** | fica com a maior `extraido_em` (e, em empate, com a maior `coleta_em`) | o MERGE exige uma linha de origem por chave |
| **`coleta_em`** | `_ingerido_em` da Bronze | marca quando o arquivo entrou no lakehouse, e desempata versões de mesma `extraido_em` |
| **Escopo** | descarta datas futuras e datas fora do período pedido, com contagem por motivo | mantém a Silver restrita ao período e registra o que foi cortado |

**Ordem dos commits:** `hash_conteudo` foi antecipado para o commit 4, antes de `coleta_em` (commit 5). Sem o hash na Silver, a política de reexecução não consegue evitar reescritas, então ele precisava estar no primeiro MERGE.

## Política de reexecução

O pipeline pode ser rodado de novo com os mesmos parâmetros, ou com revisões da API.

- **Padrão (política B): pular o que já existe.** Se o arquivo `<cidade>/<ano>-<mes>.json` já existe e passa na conferência de dias, a extração não chama a API. Uma segunda execução faz 0 chamadas, 0 linhas novas na Bronze e 0 linhas mexidas na Silver.
- **Reextração explícita (política C): `reextrair = true`.** Grava um snapshot novo, `<ano>-<mes>__<extraido_em>.json`, somente se o conteúdo mudou. **Nunca sobrescreve** um arquivo existente.

**Por que não sobrescrever:** o Auto Loader marca cada arquivo como processado. Se a mesma landing for reescrita, a versão nova é ignorada sem erro, e a mudança se perderia. Com snapshots novos, a Bronze ingere a revisão como linhas novas, e a Silver atualiza só as linhas cujo `extraido_em` é maior e cujo `hash_conteudo` mudou.

## Qualidade de dados

As três regras seguem a spec (seção 7). A decisão de cada uma e o número de violações na execução:

| # | Regra | Decisão | Violações na execução |
|---|---|---|---|
| 1 | Chave `(cidade, data)` não nula e sem repetição | **Falha o Job** se houver violação | 0 |
| 2 | Temperatura entre −40 °C e 50 °C | **Mantém na Silver** com a flag `dq_temperatura_suspeita = true` | 0 |
| 3 | `temp_min_c <= temp_max_c` | **Sai da Silver** e vai para `clima_quarentena`, com o motivo | 0 |

Os números são de execução real no workspace. Com 0 violações, a flag e a quarentena existem, mas não tiveram linhas. Os testes dessas três regras estão em `tests/test_silver.py` e usam dados com violações fabricadas.

## Contagens

Números da execução verde (run `315947580969716`), conferidos depois por consulta direta ao workspace:

| Etapa | Linhas | Conferência |
|---|---|---|
| Landing | 84 arquivos | 7 cidades × 12 meses |
| Bronze (`clima_raw`) | 84 | 1 linha por arquivo |
| Silver (`clima_diario`) | 2.555 | 7 cidades × 365 dias, sem descarte no escopo |
| Quarentena | 0 | regra 3 sem violações |
| Dias com flag de temperatura suspeita | 0 | regra 2 sem violações |
| Gold `chuva_mensal_por_cidade` | 84 | 7 cidades × 12 meses |
| Gold `dias_calor_extremo` | 7 | 1 linha por cidade (ano 2025) |
| Soma de chuva: Silver × Gold | 9.071,6 mm × 9.071,6 mm | diferença dentro da tolerância de 1e-6 |
| Dias acima de 35 °C: Silver × Gold | 22 × 22 | igual |

**Segunda execução (run `492349665754064`, mesmos parâmetros):** a extração pulou todos os arquivos (0 chamadas), a Bronze não recebeu escritas novas, e o MERGE da Silver fez 0 inserções e 0 atualizações. Os totais continuaram iguais: Bronze 84, Silver 2.555, Gold chuva 84, Gold calor 7.

## Como a Gold é conferida

O notebook `04_gold` cria as duas tabelas com `CREATE OR REPLACE TABLE ... AS SELECT` e um `COMMENT` por tabela e por coluna. Em seguida, compara cada tabela com a Silver usando `LEFT JOIN`:

- a soma de `precipitacao_total_mm` por cidade tem que bater com a soma de `precipitacao_mm` da Silver, com tolerância de 1e-6;
- a contagem de dias acima de 35 °C tem que bater com a contagem direta na Silver.

Se alguma conferência falhar, `assert_true` interrompe o Job. A conferência é bloqueante, e há testes que forçam a divergência para confirmar isso.

## Portal

`reports/` gera três páginas HTML estáticas em pt-BR: início, chuva mensal por cidade e dias acima de 35 °C. Não usa recursos externos nem anúncios. O rodapé traz a atribuição ao Open-Meteo e a licença CC BY 4.0. O portal é publicado no GitHub Pages pelo workflow `.github/workflows/pages.yml`, que separa os jobs de build e de deploy. Os dados vêm de `reports/exportar_gold.py`, que lê as tabelas Gold pela CLI com um perfil informado explicitamente.

## Testes e CI

- **Suíte:** 139 testes pytest, cobrindo configuração, extração, hash, snapshots, Silver (incluindo DQ e MERGE), Gold, bundle, notebook da Bronze, portal, exportador e varredura de segredos.
- **Execução:** 30 testes com Spark passaram em 452,88 s, e os 109 testes sem Spark passaram separadamente. A execução completa em uma só sessão ainda não foi feita localmente.
- **CI:** `.github/workflows/ci.yml` instala Java 21 (exigido pelo PySpark 4), instala as dependências de desenvolvimento e roda `pytest -v` em pushes para `develop` e `main` e em PRs para `main`.
- **Segurança:** `tests/test_secrets.py` procura padrões de credenciais no working tree e no histórico do git, verifica que `warehouse_id` só aparece como valor sintético e confirma que o `.gitignore` protege os arquivos de credenciais.

## Onde travou

- **Primeira execução (run `896103797386921`):** `extract` e `bronze` passaram, e `silver` falhou com `INVALID_EXTRACT_BASE_FIELD_TYPE`. O Auto Loader lia todas as colunas como string, e a coluna `resposta` não virava struct. A correção foi `cloudFiles.inferColumnTypes = true`. A tabela Bronze e os checkpoints foram apagados e refeitos, no commit `f76969c`.
- **Ajustes de SQL da Gold:** ao reescrever as consultas no commit 7, o `GROUP BY` foi removido sem querer, e os testes acusaram `MISSING_GROUP_BY`. Foi restaurado antes do commit.
- **Cache do Spark nos testes da Silver:** `.cache()` reaproveitava dados de cargas anteriores. Foi removido, e a fixture passou a limpar o cache.

## Limitações

- **Exclusões da API não se propagam:** o MERGE não tem `WHEN NOT MATCHED BY SOURCE`. Um dia removido pela API continua na Silver. Isso é uma escolha de implementação, não um erro, e o problema está documentado.
- **Revisões ainda não exercitadas no workspace:** a política C (`reextrair = true`) tem testes unitários (`tests/test_snapshots.py` e os testes de revisão em `tests/test_silver.py`), mas a execução com revisão real ainda não foi feita no workspace.
- **Bronze guarda todas as versões:** por desenho, a Bronze não apaga snapshots antigos. A Silver mantém só a versão mais recente de cada dia.
- **Período fixo:** o fuso e o período estão em `src/clima/config.py`. Trocar o período exige editar essa configuração.

## Licenças e atribuição

- **Código:** MIT.
- **Dados e relatórios derivados:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.pt-BR), com crédito ao [Open-Meteo](https://open-meteo.com/).

## Autor

Desenvolvedor: Leandro Mattos
Trilha: Desafio Engenheiro de Dados Pleno (API | Databricks | Medalhão | Unity Catalog | Delta Lake | Bundle | CI/CD)