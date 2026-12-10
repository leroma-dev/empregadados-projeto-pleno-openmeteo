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
GROUP BY cidade, year(data), month(data);

ALTER TABLE {destino} ALTER COLUMN cidade COMMENT 'Identificador da cidade (chave de CIDADES)';
ALTER TABLE {destino} ALTER COLUMN ano COMMENT 'Ano civil da observação, no fuso America/Sao_Paulo';
ALTER TABLE {destino} ALTER COLUMN mes COMMENT 'Mês civil, de 1 a 12';
ALTER TABLE {destino} ALTER COLUMN precipitacao_total_mm COMMENT 'Soma diária de precipitação no mês, em mm';
ALTER TABLE {destino} ALTER COLUMN dias_com_chuva COMMENT 'Dias do mês com precipitação maior que 0 mm';
