-- 01 Create catalog and schemas
-- GENERATED FILE - do not edit. Source: scripts/synthetic_data/catalog_spec.py
-- Regenerate: python -m scripts.databricks.generate_sql --output-dir databricks/sql
-- All names and data are fictional.
-- If CREATE CATALOG is not permitted in your workspace, see docs/DATABRICKS_CAPABILITIES.md.

CREATE CATALOG IF NOT EXISTS `ecommerce_dev`;
CREATE SCHEMA IF NOT EXISTS `ecommerce_dev`.`customer`;
CREATE SCHEMA IF NOT EXISTS `ecommerce_dev`.`sales`;
CREATE SCHEMA IF NOT EXISTS `ecommerce_dev`.`finance`;
CREATE SCHEMA IF NOT EXISTS `ecommerce_dev`.`product`;
CREATE SCHEMA IF NOT EXISTS `ecommerce_dev`.`inventory`;
CREATE SCHEMA IF NOT EXISTS `ecommerce_dev`.`logistics`;
