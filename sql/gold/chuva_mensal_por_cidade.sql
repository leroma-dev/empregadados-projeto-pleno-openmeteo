CREATE OR REPLACE TABLE {destino}
USING DELTA
COMMENT 'Chuva total e dias com chuva por cidade e mes. Fonte: silver.clima_diario. Dados: Open-Meteo, CC BY 4.0'
AS
SELECT
  cidade,
  year(data) AS ano,
  month(data) AS mes,
  sum(precipitacao_mm) AS precipitacao_total_mm,
  count_if(precipitacao_mm > 0) AS dias_com_chuva
FROM {silver}
GROUP BY cidade, year(data), month(data)
