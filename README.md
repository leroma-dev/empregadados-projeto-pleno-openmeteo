# Lakehouse de clima com a API Open-Meteo

> Do JSON da API ao portal: um pipeline de clima que se reexecuta sem duplicar dados nem perder revisões.

## Visão geral

Este projeto coleta o histórico diário de temperatura e precipitação de sete cidades brasileiras, de 1º de janeiro a 31 de dezembro de 2025, pela API pública [Open-Meteo](https://open-meteo.com/) (archive API). Os dados passam por quatro camadas no Databricks:

- **Extract:** baixa um arquivo JSON por cidade e por mês para um volume (landing). Arquivos já válidos são pulados.
- **Bronze:** ingere os arquivos com Auto Loader, sem transformação.
- **Silver:** explode os dias, aplica regras de qualidade de dados e grava com MERGE idempotente por `(cidade, data)`.
- **Gold:** duas tabelas analíticas (chuva mensal por cidade e dias acima de 35 °C), conferidas contra a Silver.

Um Job de Databricks Asset Bundle orquestra as quatro etapas em serverless. Um portal HTML estático, publicado no GitHub Pages, mostra os resultados.

Cidades: São Paulo, Rio de Janeiro, Belo Horizonte, Curitiba e Fortaleza (obrigatórias), com Campinas e Manaus como opcionais. Fuso: `America/Sao_Paulo`.

## Competências demonstradas

- **Engenharia de dados no Databricks:** Auto Loader (`cloudFiles`), Delta Lake, MERGE idempotente, Unity Catalog (catálogo, schemas e volumes) e Databricks Asset Bundles com tasks encadeadas por `depends_on`.
- **Qualidade de dados:** regras com contagem de violações e decisão registrada, reconciliação bloqueante entre Gold e Silver.
- **Reexecução segura:** pular arquivos válidos por padrão e gravar revisões da API como snapshots versionados, sem nunca sobrescrever.
- **Python:** extração com HTTP, retentativa limitada, lógica pura testável e PySpark.
- **Testes e CI:** suíte pytest que cobre das regras de DQ ao bundle, com integração contínua no GitHub Actions.
- **Entrega de dados:** relatórios HTML estáticos em pt-BR, com atribuição à fonte, publicados no GitHub Pages.
- **Segurança:** nenhuma credencial no repositório, verificada por teste automatizado.

## Estrutura

```
databricks.yml        Asset Bundle: job com extract, bronze, silver e gold
notebooks/            Notebooks de cada camada (formato source do Databricks)
src/clima/            Lógica pura: configuração, extração, hash, Silver e Gold
sql/gold/             SQL das tabelas Gold
reports/              Portal HTML e exportador das tabelas Gold
tests/                Suíte pytest
.github/workflows/    CI (pytest) e publicação do portal
spec/                 Especificação e plano de ação do projeto
```

## Autor

Projeto desenvolvido por [leroma-dev](https://github.com/leroma-dev) como projeto final do curso.

## Licenças

- **Código:** MIT.
- **Dados e relatórios derivados:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.pt-BR), com crédito ao [Open-Meteo](https://open-meteo.com/).

A documentação completa (decisões, contagens e evidências) será publicada na sequência.
