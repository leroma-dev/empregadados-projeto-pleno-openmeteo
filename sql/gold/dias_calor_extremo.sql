CREATE OR REPLACE TABLE {destino}
USING DELTA
COMMENT 'Dias por ano com temperatura maxima acima de 35 C, por cidade. Fonte: silver.clima_diario. Dados: Open-Meteo, CC BY 4.0'
AS
SELECT
  cidade,
  year(data) AS ano,
  count_if(temp_max_c > 35) AS dias_acima_35c
FROM {silver}
GROUP BY cidade, year(data)
