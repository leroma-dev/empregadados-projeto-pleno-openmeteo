# Plano de implementação: Lakehouse de Clima (Open-Meteo)

## Contexto
O repositório está praticamente vazio (só `LICENSE`, `README.md` de 1 linha e `spec/SPEC-projeto-final.md`). A spec pede um pipeline Open-Meteo → landing → Bronze (Auto Loader) → Silver (MERGE + DQ) → Gold, orquestrado por um Job serverless em `databricks.yml`. A entrega vence em **11/12/2026 23:59 (UTC-3)**, e hoje é 10/12. O plano segue os 16 commits definidos na seção 10 da spec, cada feature com seus testes pytest no mesmo commit.

## Decisões confirmadas
- **Perfil da CLI:** `climaopenmeteo` (novo). Toda chamada leva `--profile climaopenmeteo`.
- **Catálogo:** `clima_openmeteo`. Fica como variável do bundle (`var.catalogo`).
- **Cidades (5 + 2 opcionais):** `sao_paulo`, `rio_de_janeiro`, `belo_horizonte`, `curitiba`, `fortaleza`. Adicionar `campinas_sp` e `manaus_am` (ambas respondem na archive API).
- **Período:** 2025-01-01 a 2025-12-31.
- **Fuso:** `America/Sao_Paulo`, definido numa constante única em `src/clima/config.py`.

## Política de reexecução (opção B + C)
- **Padrão (B): pular o que já existe.** Se `clima/<cidade>/<ano>-<mes>.json` existe e passa na conferência de dias, a extração não chama a API. Uma segunda execução faz 0 chamadas, 0 linhas novas na Bronze e 0 linhas mexidas na Silver.
- **Reextração explícita (C): parâmetro `reextrair = true`** (widget do notebook `01_extract` e `base_parameters` do Job). Grava um novo snapshot com nome versionado, `<ano>-<mes>__<extraido_em>.json`. **Nunca sobrescreve** arquivo existente.
- **Por que:** sobrescrever no mesmo caminho quebra o Auto Loader, que já marcou o arquivo como processado e não reprocessa a versão alterada. A alteração se perderia sem erro, e a reconciliação da Gold não detectaria o problema.
- **Revisões da API:** só entram com reextração (C). A Bronze ingere o novo arquivo (append, com duplicatas por design). A Silver atualiza pelo `extraido_em` maior.
- **Limitação a documentar no README:** exclusões feitas pela API não se propagam (o MERGE não tem `WHEN NOT MATCHED BY SOURCE`).

## Estrutura do repositório
```
databricks.yml
notebooks/01_extract.py  02_bronze.py  03_silver.py  04_gold.py   (formato source do Databricks)
src/clima/   config.py  extract.py  hashing.py  dq.py  silver.py  gold.py   (lógica pura, testável)
sql/gold/    chuva_mensal_por_cidade.sql  dias_calor_extremo.sql
tests/       test_extract.py test_hash.py test_dq.py test_silver_merge.py test_gold.py test_bundle.py test_secrets.py
reports/     exportador Gold → HTML (GitHub Pages)
.github/workflows/  ci.yml  pages.yml
LICENSE (MIT)  LICENSE-DATA (CC BY 4.0)  .gitignore  README.md  pyproject.toml
```
Princípio: a lógica (conferência de dias, hash, regras de DQ, SQL do MERGE) fica em `src/clima` e é testada com pytest local, sem Spark quando possível. Os notebooks são finos e só chamam esse código. Para o que precisa de Spark (MERGE, Gold), os testes usam `pyspark` local ou validam o SQL gerado.

## Sequência de commits (ordem definitiva da spec)

| # | Commit | Entregas principais | Teste no mesmo commit |
|---|---|---|---|
| 1 | `chore(estrutura)` | árvore de pastas, `.gitignore` (`.databrickscfg`, `.env`, `.databricks/`, `*.token`), `pyproject.toml`, `config.py` (CIDADES com lat/lon, fuso, nomes de tabelas/caminhos) | smoke de import |
| 2 | `feat(bronze)` extração + Auto Loader | `01_extract`: requests com retentativa limitada e pausa entre pedidos, 1 JSON por cidade/mês, `extraido_em` UTC, conferência (len de `daily.time` = dias do mês e arrays com mesmo tamanho, senão falha) e log por arquivo. **Pula arquivo existente e válido (política B); widget `reextrair` (política C) grava snapshot versionado.** Log indica "pulado" ou "extraído" por arquivo. `02_bronze`: widgets `cidade/inicio/fim`, `cloudFiles` JSON, checkpoint por cidade, colunas `_arquivo/_ingerido_em/cidade`, `trigger(availableNow)` | conferência de dias, arrays desiguais, cálculo de dias do mês |
| 3 | `feat(bronze)` snapshots imutáveis | Nome versionado `<ano>-<mes>__<extraido_em>.json` na reextração; SHA-256 do conteúdo registrado no envelope; escrita falha se o caminho já existir (nunca sobrescreve); Auto Loader só ingere arquivos novos | hash determinístico, imutabilidade, reextração não sobrescreve, Bronze ingere a versão nova |
| 4 | `feat(silver)` contrato + DQ + MERGE | DDL da spec com COMMENTs; explode dos arrays `daily`; casts DATE/DOUBLE; dedup por maior `extraido_em`; `hash_conteudo` calculado na Silver (hash dos valores do dia, Bronze inalterada); MERGE por `(cidade,data)` que atualiza só se o hash mudar **e** `extraido_em` for maior; 3 regras de DQ (chave → falha o Job; temperatura fora de −40..50 → flag `dq_temperatura_suspeita`; min > max → `silver.clima_quarentena`); contagens de escopo impressas | regras de DQ, schema/COMMENTs, 2º MERGE = 0 linhas mesmo com reextração sem mudança de valor |
| 5 | `feat(silver)` `coleta_em` + revisões | `coleta_em` no MERGE; reextração com valor revisado atualiza só as linhas alteradas | MERGE por versão, revisão atualiza só a linha alterada |

Ordem aprovada: `hash_conteudo` foi antecipado do commit 5 para o commit 4. Os títulos dos commits 4 e 5 seguem a spec ajustada. Registrar a mudança no README.
| 6 | `feat(gold)` tabelas + reconciliação | `04_gold` com SQL das duas tabelas, `CREATE OR REPLACE` + COMMENT; soma Gold = soma Silver (tol. 1e-6) e contagem de dias | as duas tabelas, soma contra a Silver |
| 7 | `fix(gold)` | ajustar sintaxe RTAS (`CREATE OR REPLACE TABLE ... AS`) e COMMENTs de coluna | sintaxe e comentários |
| 8 | `feat(gold)` reconciliação bloqueante | `LEFT JOIN` + `assert_true`, falha na divergência | falha forçada em divergência |
| 9 | `feat(bundle)` | `databricks.yml`: target `dev`, job com `extract → bronze → silver → gold`, `depends_on`, serverless, `base_parameters` (`cidade/inicio/fim`); uma task bronze e uma silver por cidade, em paralelo, cada uma com checkpoint próprio | parse do YAML: 4 tipos de task, `depends_on`, serverless |
| 10 | `feat(reports)` portal HTML | relatórios pt-BR (chuva mensal, dias > 35 °C), atribuição Open-Meteo + CC BY 4.0, sem anúncios; workflow Pages | HTML contém atribuição |
| 11 | `fix(pages)` | separar jobs `build` e `deploy` | – |
| 12 | `feat(reports)` exportador | script que exporta as Gold para JSON/CSV consumido pelo portal | exportador com dados sintéticos |
| 13 | `test(ci)` | consolidar a suíte, `ci.yml` rodando pytest | suíte inteira verde |
| 14 | `test(seguranca)` | `warehouse_id` sintético, varredura de segredos no repo | `test_secrets.py` |
| 15 | `docs(readme)` slogan, visão geral, autor | – | – |
| 16 | `docs(readme)` documentação completa | tudo da seção "README deve conter" com números reais | – |

Observação: o commit 10 depende dos dados reais da Gold. Por isso a **execução real no Databricks** acontece logo após o commit 9, antes de 10 e 16, para coletar contagens e evidências.

## Execução no Databricks (após o commit 9)
1. Setup (requisito 1): criar catálogo, schemas `bronze/silver/gold` e volumes `landing` e `checkpoints` (SQL no primeiro notebook, `CREATE ... IF NOT EXISTS`).
2. `databricks bundle validate / deploy / run` com `--profile` explícito.
3. Rodar duas vezes com os mesmos parâmetros e confirmar: na segunda, extração com 0 chamadas à API (tudo pulado), Bronze = 0 linhas novas e MERGE = 0 linhas mexidas. Depois, uma rodada com `reextrair = true` para testar a política C: Bronze ingere os snapshots novos e a Silver só mexe nas linhas com `extraido_em` maior.
4. Registrar contagens (landing, Bronze, Silver com escopo, violações de DQ, Gold) e tirar print do run verde.
5. Antes de qualquer envio da API: ler os limites no doc da Open-Meteo. 7 cidades × 12 meses = 84 chamadas na primeira execução, bem abaixo do limite de 10.000 por dia. Reexecuções com política B fazem 0 chamadas.

## Riscos e mitigação
- **Prazo apertado (menos de 2 dias):** fazer primeiro o caminho crítico (commits 1–9 + execução), deixar relatórios (10–12) e CI para depois. Se faltar tempo, os commits 10–12 são os candidatos a cortar, pois não são requisitos 1–10 da spec.
- **Checkpoint compartilhado:** sempre `.../checkpoints/clima/<cidade>`.
- **Free Edition:** sem cluster clássico; tudo serverless. Auto Loader com `availableNow`.
- **Segredos:** a API não usa chave. `.gitignore` e o teste do commit 14 protegem `.databrickscfg` e `warehouse_id`. Revisar `git log -p` antes do push final.
- **Dados reais do commit 7/8:** ajustes de sintaxe Gold só se confirmam rodando no workspace.

## Verificação final
- `pytest` verde localmente e no CI.
- `databricks bundle validate` OK; run completo com 4 tasks verdes; segunda execução com 0 linhas novas.
- `git log --oneline` com 16 commits e busca de segredos limpa.
- README com todos os itens da seção 10, e o formulário de entrega (seção 12) preenchido com as evidências.
