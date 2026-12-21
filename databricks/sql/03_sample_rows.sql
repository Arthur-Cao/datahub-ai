-- 03 Sample rows (3 fictional rows per table)
-- GENERATED FILE - do not edit. Source: scripts/synthetic_data/catalog_spec.py
-- Regenerate: python -m scripts.databricks.generate_sql --output-dir databricks/sql
-- All names and data are fictional.
-- INSERT OVERWRITE replaces the table contents, so re-running gives the same result.
-- Keys are 1..N in every table, so every foreign key value resolves.

INSERT OVERWRITE TABLE `ecommerce_dev`.`customer`.`customer_info` (`customer_id`, `customer_code`, `first_name`, `last_name`, `email_address`, `mobile_number`, `date_of_birth`, `gender`, `customer_segment`, `loyalty_tier`, `registration_channel`, `registration_date`, `account_status`, `marketing_opt_in`, `created_at`, `updated_at`)
VALUES
  (1, 'customer_code_1', 'first_name_1', 'last_name_1', 'email_address_1', 'mobile_number_1', DATE'2026-11-01', 'gender_1', 'customer_segment_1', 'loyalty_tier_1', 'registration_channel_1', DATE'2026-11-01', 'account_status_1', TRUE, TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 'customer_code_2', 'first_name_2', 'last_name_2', 'email_address_2', 'mobile_number_2', DATE'2026-11-02', 'gender_2', 'customer_segment_2', 'loyalty_tier_2', 'registration_channel_2', DATE'2026-11-02', 'account_status_2', FALSE, TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 'customer_code_3', 'first_name_3', 'last_name_3', 'email_address_3', 'mobile_number_3', DATE'2026-11-03', 'gender_3', 'customer_segment_3', 'loyalty_tier_3', 'registration_channel_3', DATE'2026-11-03', 'account_status_3', TRUE, TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`customer`.`customer_address` (`address_id`, `customer_id`, `address_type`, `address_line_1`, `address_line_2`, `city`, `state_province`, `postal_code`, `country_code`, `is_default`, `latitude`, `longitude`, `valid_from`, `valid_to`, `created_at`, `updated_at`)
VALUES
  (1, 1, 'address_type_1', 'address_line_1_1', 'address_line_2_1', 'city_1', 'state_province_1', 'postal_code_1', 'country_code_1', TRUE, 1.5, 1.5, DATE'2026-11-01', DATE'2026-11-01', TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 'address_type_2', 'address_line_1_2', 'address_line_2_2', 'city_2', 'state_province_2', 'postal_code_2', 'country_code_2', FALSE, 3.0, 3.0, DATE'2026-11-02', DATE'2026-11-02', TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 'address_type_3', 'address_line_1_3', 'address_line_2_3', 'city_3', 'state_province_3', 'postal_code_3', 'country_code_3', TRUE, 4.5, 4.5, DATE'2026-11-03', DATE'2026-11-03', TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`customer`.`customer_preferences` (`preference_id`, `customer_id`, `preferred_language`, `preferred_currency`, `preferred_contact_channel`, `email_opt_in`, `sms_opt_in`, `push_notification_opt_in`, `favourite_category_id`, `preferred_payment_method`, `preferred_delivery_slot`, `consent_updated_at`, `created_at`, `updated_at`)
VALUES
  (1, 1, 'preferred_language_1', 'preferred_currency_1', 'preferred_contact_channel_1', TRUE, TRUE, TRUE, 1, 'preferred_payment_method_1', 'preferred_delivery_slot_1', TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 'preferred_language_2', 'preferred_currency_2', 'preferred_contact_channel_2', FALSE, FALSE, FALSE, 2, 'preferred_payment_method_2', 'preferred_delivery_slot_2', TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 'preferred_language_3', 'preferred_currency_3', 'preferred_contact_channel_3', TRUE, TRUE, TRUE, 3, 'preferred_payment_method_3', 'preferred_delivery_slot_3', TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`sales`.`customer_order` (`order_id`, `order_number`, `customer_id`, `order_date`, `order_timestamp`, `order_status`, `sales_channel`, `currency_code`, `subtotal_amount`, `discount_amount`, `tax_amount`, `shipping_fee`, `order_amount`, `promotion_code`, `shipping_address_id`, `created_at`, `updated_at`)
VALUES
  (1, 'order_number_1', 1, DATE'2026-11-01', TIMESTAMP'2026-11-01 09:00:00', 'order_status_1', 'sales_channel_1', 'currency_code_1', 10.00, 10.00, 10.00, 10.00, 10.00, 'promotion_code_1', 1, TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 'order_number_2', 2, DATE'2026-11-02', TIMESTAMP'2026-11-02 09:00:00', 'order_status_2', 'sales_channel_2', 'currency_code_2', 20.00, 20.00, 20.00, 20.00, 20.00, 'promotion_code_2', 2, TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 'order_number_3', 3, DATE'2026-11-03', TIMESTAMP'2026-11-03 09:00:00', 'order_status_3', 'sales_channel_3', 'currency_code_3', 30.00, 30.00, 30.00, 30.00, 30.00, 'promotion_code_3', 3, TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`sales`.`order_details` (`order_line_id`, `order_id`, `line_number`, `product_id`, `quantity`, `unit_price`, `discount_amount`, `line_amount`, `tax_amount`, `line_status`, `warehouse_id`, `created_at`, `updated_at`)
VALUES
  (1, 1, 1, 1, 1, 10.00, 10.00, 10.00, 10.00, 'line_status_1', 1, TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, 2, 2, 20.00, 20.00, 20.00, 20.00, 'line_status_2', 2, TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, 3, 3, 30.00, 30.00, 30.00, 30.00, 'line_status_3', 3, TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`sales`.`refund_history` (`refund_id`, `order_id`, `order_line_id`, `customer_id`, `refund_request_date`, `refund_reason_code`, `refund_reason_description`, `refund_amount`, `refund_method`, `refund_status`, `approved_by_agent`, `processed_at`, `payment_id`, `created_at`)
VALUES
  (1, 1, 1, 1, DATE'2026-11-01', 'refund_reason_code_1', 'refund_reason_description_1', 10.00, 'refund_method_1', 'refund_status_1', 'approved_by_agent_1', TIMESTAMP'2026-11-01 09:00:00', 1, TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, 2, DATE'2026-11-02', 'refund_reason_code_2', 'refund_reason_description_2', 20.00, 'refund_method_2', 'refund_status_2', 'approved_by_agent_2', TIMESTAMP'2026-11-02 09:00:00', 2, TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, 3, DATE'2026-11-03', 'refund_reason_code_3', 'refund_reason_description_3', 30.00, 'refund_method_3', 'refund_status_3', 'approved_by_agent_3', TIMESTAMP'2026-11-03 09:00:00', 3, TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`finance`.`payment_history` (`payment_id`, `order_id`, `customer_id`, `payment_reference`, `payment_method`, `card_brand`, `card_last4`, `payment_amount`, `currency_code`, `payment_status`, `payment_gateway`, `transaction_timestamp`, `settlement_date`, `failure_reason`, `created_at`)
VALUES
  (1, 1, 1, 'payment_reference_1', 'payment_method_1', 'card_brand_1', 'card_last4_1', 10.00, 'currency_code_1', 'payment_status_1', 'payment_gateway_1', TIMESTAMP'2026-11-01 09:00:00', DATE'2026-11-01', 'failure_reason_1', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, 'payment_reference_2', 'payment_method_2', 'card_brand_2', 'card_last4_2', 20.00, 'currency_code_2', 'payment_status_2', 'payment_gateway_2', TIMESTAMP'2026-11-02 09:00:00', DATE'2026-11-02', 'failure_reason_2', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, 'payment_reference_3', 'payment_method_3', 'card_brand_3', 'card_last4_3', 30.00, 'currency_code_3', 'payment_status_3', 'payment_gateway_3', TIMESTAMP'2026-11-03 09:00:00', DATE'2026-11-03', 'failure_reason_3', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`finance`.`invoice_details` (`invoice_id`, `invoice_number`, `order_id`, `customer_id`, `invoice_date`, `due_date`, `billing_name`, `billing_address`, `tax_registration_number`, `subtotal_amount`, `tax_amount`, `total_amount`, `currency_code`, `invoice_status`, `paid_date`, `created_at`)
VALUES
  (1, 'invoice_number_1', 1, 1, DATE'2026-11-01', DATE'2026-11-01', 'billing_name_1', 'billing_address_1', 'tax_registration_number_1', 10.00, 10.00, 10.00, 'currency_code_1', 'invoice_status_1', DATE'2026-11-01', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 'invoice_number_2', 2, 2, DATE'2026-11-02', DATE'2026-11-02', 'billing_name_2', 'billing_address_2', 'tax_registration_number_2', 20.00, 20.00, 20.00, 'currency_code_2', 'invoice_status_2', DATE'2026-11-02', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 'invoice_number_3', 3, 3, DATE'2026-11-03', DATE'2026-11-03', 'billing_name_3', 'billing_address_3', 'tax_registration_number_3', 30.00, 30.00, 30.00, 'currency_code_3', 'invoice_status_3', DATE'2026-11-03', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`finance`.`financial_summary` (`summary_id`, `fiscal_year`, `fiscal_month`, `business_unit`, `sales_channel`, `gross_revenue`, `total_discounts`, `total_refunds`, `net_revenue`, `cost_of_goods_sold`, `gross_margin`, `gross_margin_pct`, `operating_expenses`, `currency_code`, `report_generated_at`)
VALUES
  (1, 1, 1, 'business_unit_1', 'sales_channel_1', 10.00, 10.00, 10.00, 10.00, 10.00, 10.00, 10.00, 10.00, 'currency_code_1', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, 'business_unit_2', 'sales_channel_2', 20.00, 20.00, 20.00, 20.00, 20.00, 20.00, 20.00, 20.00, 'currency_code_2', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, 'business_unit_3', 'sales_channel_3', 30.00, 30.00, 30.00, 30.00, 30.00, 30.00, 30.00, 30.00, 'currency_code_3', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`product`.`product_info` (`product_id`, `sku`, `product_name`, `brand_name`, `category_id`, `product_description`, `unit_cost`, `list_price`, `currency_code`, `weight_kg`, `product_status`, `launch_date`, `discontinued_date`, `supplier_name`, `created_at`, `updated_at`)
VALUES
  (1, 'sku_1', 'product_name_1', 'brand_name_1', 1, 'product_description_1', 10.00, 10.00, 'currency_code_1', 10.000, 'product_status_1', DATE'2026-11-01', DATE'2026-11-01', 'supplier_name_1', TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 'sku_2', 'product_name_2', 'brand_name_2', 2, 'product_description_2', 20.00, 20.00, 'currency_code_2', 20.000, 'product_status_2', DATE'2026-11-02', DATE'2026-11-02', 'supplier_name_2', TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 'sku_3', 'product_name_3', 'brand_name_3', 3, 'product_description_3', 30.00, 30.00, 'currency_code_3', 30.000, 'product_status_3', DATE'2026-11-03', DATE'2026-11-03', 'supplier_name_3', TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`product`.`product_category` (`category_id`, `category_code`, `category_name`, `parent_category_id`, `category_level`, `category_path`, `is_active`, `display_order`, `created_at`, `updated_at`)
VALUES
  (1, 'category_code_1', 'category_name_1', NULL, 1, 'category_path_1', TRUE, 1, TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 'category_code_2', 'category_name_2', 1, 2, 'category_path_2', FALSE, 2, TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 'category_code_3', 'category_name_3', 1, 3, 'category_path_3', TRUE, 3, TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`inventory`.`inventory_balance` (`balance_id`, `product_id`, `warehouse_id`, `snapshot_date`, `on_hand_quantity`, `reserved_quantity`, `available_quantity`, `in_transit_quantity`, `reorder_point`, `safety_stock_quantity`, `inventory_value`, `last_stock_count_date`, `updated_at`)
VALUES
  (1, 1, 1, DATE'2026-11-01', 1, 1, 1, 1, 1, 1, 10.00, DATE'2026-11-01', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, DATE'2026-11-02', 2, 2, 2, 2, 2, 2, 20.00, DATE'2026-11-02', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, DATE'2026-11-03', 3, 3, 3, 3, 3, 3, 30.00, DATE'2026-11-03', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`inventory`.`stock_movement` (`movement_id`, `product_id`, `warehouse_id`, `movement_type`, `movement_quantity`, `movement_timestamp`, `reference_type`, `reference_id`, `from_warehouse_id`, `to_warehouse_id`, `unit_cost`, `reason_code`, `created_by`, `created_at`)
VALUES
  (1, 1, 1, 'movement_type_1', 1, TIMESTAMP'2026-11-01 09:00:00', 'reference_type_1', 'reference_id_1', 1, 1, 10.00, 'reason_code_1', 'created_by_1', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, 'movement_type_2', 2, TIMESTAMP'2026-11-02 09:00:00', 'reference_type_2', 'reference_id_2', 2, 2, 20.00, 'reason_code_2', 'created_by_2', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, 'movement_type_3', 3, TIMESTAMP'2026-11-03 09:00:00', 'reference_type_3', 'reference_id_3', 3, 3, 30.00, 'reason_code_3', 'created_by_3', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`logistics`.`delivery_tracking` (`tracking_event_id`, `shipment_id`, `tracking_number`, `event_code`, `event_description`, `event_timestamp`, `event_city`, `event_country_code`, `courier_id`, `delivery_attempt_number`, `proof_of_delivery_flag`, `exception_reason`, `created_at`)
VALUES
  (1, 1, 'tracking_number_1', 'event_code_1', 'event_description_1', TIMESTAMP'2026-11-01 09:00:00', 'event_city_1', 'event_country_code_1', 'courier_id_1', 1, TRUE, 'exception_reason_1', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 'tracking_number_2', 'event_code_2', 'event_description_2', TIMESTAMP'2026-11-02 09:00:00', 'event_city_2', 'event_country_code_2', 'courier_id_2', 2, FALSE, 'exception_reason_2', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 'tracking_number_3', 'event_code_3', 'event_description_3', TIMESTAMP'2026-11-03 09:00:00', 'event_city_3', 'event_country_code_3', 'courier_id_3', 3, TRUE, 'exception_reason_3', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`logistics`.`warehouse_info` (`warehouse_id`, `warehouse_code`, `warehouse_name`, `warehouse_type`, `address_line`, `city`, `country_code`, `latitude`, `longitude`, `storage_capacity_cubic_m`, `operating_status`, `manager_name`, `opened_date`, `created_at`, `updated_at`)
VALUES
  (1, 'warehouse_code_1', 'warehouse_name_1', 'warehouse_type_1', 'address_line_1', 'city_1', 'country_code_1', 1.5, 1.5, 10.00, 'operating_status_1', 'manager_name_1', DATE'2026-11-01', TIMESTAMP'2026-11-01 09:00:00', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 'warehouse_code_2', 'warehouse_name_2', 'warehouse_type_2', 'address_line_2', 'city_2', 'country_code_2', 3.0, 3.0, 20.00, 'operating_status_2', 'manager_name_2', DATE'2026-11-02', TIMESTAMP'2026-11-02 09:00:00', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 'warehouse_code_3', 'warehouse_name_3', 'warehouse_type_3', 'address_line_3', 'city_3', 'country_code_3', 4.5, 4.5, 30.00, 'operating_status_3', 'manager_name_3', DATE'2026-11-03', TIMESTAMP'2026-11-03 09:00:00', TIMESTAMP'2026-11-03 09:00:00');

INSERT OVERWRITE TABLE `ecommerce_dev`.`logistics`.`shipment_details` (`shipment_id`, `order_id`, `warehouse_id`, `carrier_name`, `service_level`, `tracking_number`, `shipment_status`, `package_count`, `total_weight_kg`, `shipping_cost`, `shipped_at`, `estimated_delivery_date`, `actual_delivery_date`, `recipient_name`, `recipient_phone`, `created_at`)
VALUES
  (1, 1, 1, 'carrier_name_1', 'service_level_1', 'tracking_number_1', 'shipment_status_1', 1, 10.000, 10.00, TIMESTAMP'2026-11-01 09:00:00', DATE'2026-11-01', DATE'2026-11-01', 'recipient_name_1', 'recipient_phone_1', TIMESTAMP'2026-11-01 09:00:00'),
  (2, 2, 2, 'carrier_name_2', 'service_level_2', 'tracking_number_2', 'shipment_status_2', 2, 20.000, 20.00, TIMESTAMP'2026-11-02 09:00:00', DATE'2026-11-02', DATE'2026-11-02', 'recipient_name_2', 'recipient_phone_2', TIMESTAMP'2026-11-02 09:00:00'),
  (3, 3, 3, 'carrier_name_3', 'service_level_3', 'tracking_number_3', 'shipment_status_3', 3, 30.000, 30.00, TIMESTAMP'2026-11-03 09:00:00', DATE'2026-11-03', DATE'2026-11-03', 'recipient_name_3', 'recipient_phone_3', TIMESTAMP'2026-11-03 09:00:00');
