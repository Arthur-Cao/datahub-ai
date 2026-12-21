-- 02 Create Delta tables (structure only, no metadata comments)
-- GENERATED FILE - do not edit. Source: scripts/synthetic_data/catalog_spec.py
-- Regenerate: python -m scripts.databricks.generate_sql --output-dir databricks/sql
-- All names and data are fictional.
-- IF NOT EXISTS makes the script safe to re-run; it does not alter existing tables.

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`customer`.`customer_info` (
  `customer_id` BIGINT NOT NULL,
  `customer_code` STRING NOT NULL,
  `first_name` STRING,
  `last_name` STRING,
  `email_address` STRING,
  `mobile_number` STRING,
  `date_of_birth` DATE,
  `gender` STRING,
  `customer_segment` STRING,
  `loyalty_tier` STRING,
  `registration_channel` STRING,
  `registration_date` DATE NOT NULL,
  `account_status` STRING NOT NULL,
  `marketing_opt_in` BOOLEAN,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`customer`.`customer_address` (
  `address_id` BIGINT NOT NULL,
  `customer_id` BIGINT NOT NULL,
  `address_type` STRING NOT NULL,
  `address_line_1` STRING NOT NULL,
  `address_line_2` STRING,
  `city` STRING,
  `state_province` STRING,
  `postal_code` STRING,
  `country_code` STRING NOT NULL,
  `is_default` BOOLEAN,
  `latitude` DOUBLE,
  `longitude` DOUBLE,
  `valid_from` DATE NOT NULL,
  `valid_to` DATE,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`customer`.`customer_preferences` (
  `preference_id` BIGINT NOT NULL,
  `customer_id` BIGINT NOT NULL,
  `preferred_language` STRING,
  `preferred_currency` STRING,
  `preferred_contact_channel` STRING,
  `email_opt_in` BOOLEAN,
  `sms_opt_in` BOOLEAN,
  `push_notification_opt_in` BOOLEAN,
  `favourite_category_id` BIGINT,
  `preferred_payment_method` STRING,
  `preferred_delivery_slot` STRING,
  `consent_updated_at` TIMESTAMP,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`sales`.`customer_order` (
  `order_id` BIGINT NOT NULL,
  `order_number` STRING NOT NULL,
  `customer_id` BIGINT NOT NULL,
  `order_date` DATE NOT NULL,
  `order_timestamp` TIMESTAMP NOT NULL,
  `order_status` STRING NOT NULL,
  `sales_channel` STRING NOT NULL,
  `currency_code` STRING NOT NULL,
  `subtotal_amount` DECIMAL(18,2),
  `discount_amount` DECIMAL(18,2),
  `tax_amount` DECIMAL(18,2),
  `shipping_fee` DECIMAL(18,2),
  `order_amount` DECIMAL(18,2) NOT NULL,
  `promotion_code` STRING,
  `shipping_address_id` BIGINT NOT NULL,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`sales`.`order_details` (
  `order_line_id` BIGINT NOT NULL,
  `order_id` BIGINT NOT NULL,
  `line_number` INT NOT NULL,
  `product_id` BIGINT NOT NULL,
  `quantity` INT NOT NULL,
  `unit_price` DECIMAL(18,2) NOT NULL,
  `discount_amount` DECIMAL(18,2),
  `line_amount` DECIMAL(18,2) NOT NULL,
  `tax_amount` DECIMAL(18,2),
  `line_status` STRING,
  `warehouse_id` BIGINT,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`sales`.`refund_history` (
  `refund_id` BIGINT NOT NULL,
  `order_id` BIGINT NOT NULL,
  `order_line_id` BIGINT,
  `customer_id` BIGINT NOT NULL,
  `refund_request_date` DATE NOT NULL,
  `refund_reason_code` STRING NOT NULL,
  `refund_reason_description` STRING,
  `refund_amount` DECIMAL(18,2) NOT NULL,
  `refund_method` STRING,
  `refund_status` STRING NOT NULL,
  `approved_by_agent` STRING,
  `processed_at` TIMESTAMP,
  `payment_id` BIGINT,
  `created_at` TIMESTAMP NOT NULL
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`finance`.`payment_history` (
  `payment_id` BIGINT NOT NULL,
  `order_id` BIGINT NOT NULL,
  `customer_id` BIGINT NOT NULL,
  `payment_reference` STRING NOT NULL,
  `payment_method` STRING NOT NULL,
  `card_brand` STRING,
  `card_last4` STRING,
  `payment_amount` DECIMAL(18,2) NOT NULL,
  `currency_code` STRING NOT NULL,
  `payment_status` STRING NOT NULL,
  `payment_gateway` STRING,
  `transaction_timestamp` TIMESTAMP NOT NULL,
  `settlement_date` DATE,
  `failure_reason` STRING,
  `created_at` TIMESTAMP NOT NULL
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`finance`.`invoice_details` (
  `invoice_id` BIGINT NOT NULL,
  `invoice_number` STRING NOT NULL,
  `order_id` BIGINT NOT NULL,
  `customer_id` BIGINT NOT NULL,
  `invoice_date` DATE NOT NULL,
  `due_date` DATE,
  `billing_name` STRING,
  `billing_address` STRING,
  `tax_registration_number` STRING,
  `subtotal_amount` DECIMAL(18,2),
  `tax_amount` DECIMAL(18,2),
  `total_amount` DECIMAL(18,2) NOT NULL,
  `currency_code` STRING NOT NULL,
  `invoice_status` STRING NOT NULL,
  `paid_date` DATE,
  `created_at` TIMESTAMP NOT NULL
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`finance`.`financial_summary` (
  `summary_id` BIGINT NOT NULL,
  `fiscal_year` INT NOT NULL,
  `fiscal_month` INT NOT NULL,
  `business_unit` STRING NOT NULL,
  `sales_channel` STRING,
  `gross_revenue` DECIMAL(18,2),
  `total_discounts` DECIMAL(18,2),
  `total_refunds` DECIMAL(18,2),
  `net_revenue` DECIMAL(18,2),
  `cost_of_goods_sold` DECIMAL(18,2),
  `gross_margin` DECIMAL(18,2),
  `gross_margin_pct` DECIMAL(5,2),
  `operating_expenses` DECIMAL(18,2),
  `currency_code` STRING NOT NULL,
  `report_generated_at` TIMESTAMP NOT NULL
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`product`.`product_info` (
  `product_id` BIGINT NOT NULL,
  `sku` STRING NOT NULL,
  `product_name` STRING NOT NULL,
  `brand_name` STRING,
  `category_id` BIGINT NOT NULL,
  `product_description` STRING,
  `unit_cost` DECIMAL(18,2),
  `list_price` DECIMAL(18,2) NOT NULL,
  `currency_code` STRING NOT NULL,
  `weight_kg` DECIMAL(10,3),
  `product_status` STRING NOT NULL,
  `launch_date` DATE,
  `discontinued_date` DATE,
  `supplier_name` STRING,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`product`.`product_category` (
  `category_id` BIGINT NOT NULL,
  `category_code` STRING NOT NULL,
  `category_name` STRING NOT NULL,
  `parent_category_id` BIGINT,
  `category_level` INT NOT NULL,
  `category_path` STRING,
  `is_active` BOOLEAN,
  `display_order` INT,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`inventory`.`inventory_balance` (
  `balance_id` BIGINT NOT NULL,
  `product_id` BIGINT NOT NULL,
  `warehouse_id` BIGINT NOT NULL,
  `snapshot_date` DATE NOT NULL,
  `on_hand_quantity` INT NOT NULL,
  `reserved_quantity` INT,
  `available_quantity` INT NOT NULL,
  `in_transit_quantity` INT,
  `reorder_point` INT,
  `safety_stock_quantity` INT,
  `inventory_value` DECIMAL(18,2),
  `last_stock_count_date` DATE,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`inventory`.`stock_movement` (
  `movement_id` BIGINT NOT NULL,
  `product_id` BIGINT NOT NULL,
  `warehouse_id` BIGINT NOT NULL,
  `movement_type` STRING NOT NULL,
  `movement_quantity` INT NOT NULL,
  `movement_timestamp` TIMESTAMP NOT NULL,
  `reference_type` STRING,
  `reference_id` STRING,
  `from_warehouse_id` BIGINT,
  `to_warehouse_id` BIGINT,
  `unit_cost` DECIMAL(18,2),
  `reason_code` STRING,
  `created_by` STRING,
  `created_at` TIMESTAMP NOT NULL
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`logistics`.`delivery_tracking` (
  `tracking_event_id` BIGINT NOT NULL,
  `shipment_id` BIGINT NOT NULL,
  `tracking_number` STRING NOT NULL,
  `event_code` STRING NOT NULL,
  `event_description` STRING,
  `event_timestamp` TIMESTAMP NOT NULL,
  `event_city` STRING,
  `event_country_code` STRING,
  `courier_id` STRING,
  `delivery_attempt_number` INT,
  `proof_of_delivery_flag` BOOLEAN,
  `exception_reason` STRING,
  `created_at` TIMESTAMP NOT NULL
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`logistics`.`warehouse_info` (
  `warehouse_id` BIGINT NOT NULL,
  `warehouse_code` STRING NOT NULL,
  `warehouse_name` STRING NOT NULL,
  `warehouse_type` STRING NOT NULL,
  `address_line` STRING,
  `city` STRING,
  `country_code` STRING NOT NULL,
  `latitude` DOUBLE,
  `longitude` DOUBLE,
  `storage_capacity_cubic_m` DECIMAL(12,2),
  `operating_status` STRING NOT NULL,
  `manager_name` STRING,
  `opened_date` DATE,
  `created_at` TIMESTAMP NOT NULL,
  `updated_at` TIMESTAMP
) USING DELTA;

CREATE TABLE IF NOT EXISTS `ecommerce_dev`.`logistics`.`shipment_details` (
  `shipment_id` BIGINT NOT NULL,
  `order_id` BIGINT NOT NULL,
  `warehouse_id` BIGINT NOT NULL,
  `carrier_name` STRING NOT NULL,
  `service_level` STRING,
  `tracking_number` STRING NOT NULL,
  `shipment_status` STRING NOT NULL,
  `package_count` INT,
  `total_weight_kg` DECIMAL(10,3),
  `shipping_cost` DECIMAL(18,2),
  `shipped_at` TIMESTAMP,
  `estimated_delivery_date` DATE,
  `actual_delivery_date` DATE,
  `recipient_name` STRING,
  `recipient_phone` STRING,
  `created_at` TIMESTAMP NOT NULL
) USING DELTA;
