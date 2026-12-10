CREATE OR REPLACE TABLE {destino}
USING DELTA
COMMENT 'Dias por ano com temperatura maxima acima de 35 C, por cidade. Fonte: silver.clima_diario. Dados: Open-Meteo, CC BY 4.0'
AS
SELECT
  cidade,
  year(data) AS ano,
  count_if(temp_max_c > 35) AS dias_acima_35c
FROM {silver}
GROUP BY cidade, year(data);

ALTER TABLE {destino} ALTER COLUMN cidade COMMENT 'Identificador da cidade (chave de CIDADES)';
ALTER TABLE {destino} ALTER COLUMN ano COMMENT 'Ano civil da observação, no fuso America/Sao_Paulo';
ALTER TABLE {destino} ALTER COLUMN dias_acima_35c COMMENT 'Dias do ano com temperatura máxima maior que 35 °C';
