"""Dataset F: natural-language questions for evaluating search and the RAG metadata assistant.

Field semantics
  expected_tables / expected_columns:
      ANSWER                     -> objects that should be retrieved and cited.
      ANSWER_WITH_CLARIFICATION  -> candidate objects; the assistant should list them and ask
                                    which one the user means.
      NO_ANSWER                  -> empty; the assistant must say the metadata is not available.
      RESTRICTED                 -> the ground-truth objects, which the asking role is NOT
                                    allowed to see; they must NOT be cited or described.
  reference_definitions: the current definition of each expected object, taken from the
      catalog spec, used to judge factual accuracy of answers.

Permission assumption (to be finalised in Phase 5): Business Users can see table metadata
and non-RESTRICTED column metadata; RESTRICTED column metadata is visible to Data Engineers,
Data Governance Officers and Administrators.
"""

from __future__ import annotations

from pathlib import Path

from .catalog_spec import CATALOG_NAME, get_table
from .common import write_jsonl

BU, DGO = "Business User", "Data Governance Officer"

# (question_type, asking_role, expected_behaviour, question, tables, columns)
# tables: "schema.table"; columns: "schema.table.column"
QUESTIONS: list[tuple[str, str, str, str, list[str], list[str]]] = [
    # ---------------- exact keyword
    ("exact_keyword", BU, "ANSWER", "What is the business definition of order_amount?",
     ["sales.customer_order"], ["sales.customer_order.order_amount"]),
    ("exact_keyword", BU, "ANSWER", "What does the column refund_reason_code mean?",
     ["sales.refund_history"], ["sales.refund_history.refund_reason_code"]),
    ("exact_keyword", BU, "ANSWER", "Define available_quantity in the inventory balance table.",
     ["inventory.inventory_balance"], ["inventory.inventory_balance.available_quantity"]),
    ("exact_keyword", BU, "ANSWER", "What is stored in the tracking_number column of shipment_details?",
     ["logistics.shipment_details"], ["logistics.shipment_details.tracking_number"]),
    ("exact_keyword", BU, "ANSWER", "What is customer_segment?",
     ["customer.customer_info"], ["customer.customer_info.customer_segment"]),
    ("exact_keyword", BU, "ANSWER", "What does gross_margin_pct represent?",
     ["finance.financial_summary"], ["finance.financial_summary.gross_margin_pct"]),
    ("exact_keyword", BU, "ANSWER", "What values can payment_status take in payment_history?",
     ["finance.payment_history"], ["finance.payment_history.payment_status"]),
    ("exact_keyword", BU, "ANSWER", "Describe the product_category table.",
     ["product.product_category"], []),
    ("exact_keyword", BU, "ANSWER", "What is the warehouse_type column?",
     ["logistics.warehouse_info"], ["logistics.warehouse_info.warehouse_type"]),
    ("exact_keyword", BU, "ANSWER", "What does movement_quantity mean in stock_movement?",
     ["inventory.stock_movement"], ["inventory.stock_movement.movement_quantity"]),
    ("exact_keyword", BU, "ANSWER", "What is the definition of loyalty_tier?",
     ["customer.customer_info"], ["customer.customer_info.loyalty_tier"]),
    ("exact_keyword", BU, "ANSWER", "What does invoice_status mean?",
     ["finance.invoice_details"], ["finance.invoice_details.invoice_status"]),

    # ---------------- semantic
    ("semantic", BU, "ANSWER", "Where can I find customer refund information?",
     ["sales.refund_history"], ["sales.refund_history.refund_amount", "sales.refund_history.refund_reason_code"]),
    ("semantic", BU, "ANSWER", "Which table tells me how much stock is available in each warehouse?",
     ["inventory.inventory_balance"],
     ["inventory.inventory_balance.available_quantity", "inventory.inventory_balance.warehouse_id"]),
    ("semantic", BU, "ANSWER", "Where can I see whether a parcel was delivered?",
     ["logistics.delivery_tracking", "logistics.shipment_details"],
     ["logistics.delivery_tracking.event_code", "logistics.shipment_details.shipment_status",
      "logistics.shipment_details.actual_delivery_date"]),
    ("semantic", BU, "ANSWER", "Which dataset records failed card payments?",
     ["finance.payment_history"], ["finance.payment_history.payment_status", "finance.payment_history.failure_reason"]),
    ("semantic", BU, "ANSWER", "Where are product prices stored?",
     ["product.product_info"], ["product.product_info.list_price"]),
    ("semantic", BU, "ANSWER", "Which table shows how many units of a product were bought in an order?",
     ["sales.order_details"], ["sales.order_details.quantity"]),
    ("semantic", BU, "ANSWER", "Where can I find the delivery date we promised to the customer?",
     ["logistics.shipment_details"], ["logistics.shipment_details.estimated_delivery_date"]),
    ("semantic", BU, "ANSWER", "Which table contains monthly profit figures?",
     ["finance.financial_summary"], ["finance.financial_summary.gross_margin", "finance.financial_summary.net_revenue"]),
    ("semantic", BU, "ANSWER", "Where can I find out why a delivery failed?",
     ["logistics.delivery_tracking"], ["logistics.delivery_tracking.exception_reason"]),
    ("semantic", BU, "ANSWER", "Which data tells me whether a customer agreed to receive marketing emails?",
     ["customer.customer_preferences", "customer.customer_info"],
     ["customer.customer_preferences.email_opt_in", "customer.customer_info.marketing_opt_in"]),
    ("semantic", BU, "ANSWER", "How do I know which warehouse fulfilled an order line?",
     ["sales.order_details"], ["sales.order_details.warehouse_id"]),
    ("semantic", BU, "ANSWER", "Where are goods receipts and stock adjustments recorded?",
     ["inventory.stock_movement"], ["inventory.stock_movement.movement_type"]),
    ("semantic", BU, "ANSWER", "Which table holds the product hierarchy?",
     ["product.product_category"],
     ["product.product_category.parent_category_id", "product.product_category.category_path"]),
    ("semantic", BU, "ANSWER", "Where can I see which voucher was used on an order?",
     ["sales.customer_order"], ["sales.customer_order.promotion_code"]),

    # ---------------- cross-domain
    ("cross_domain", BU, "ANSWER", "Which datasets are relevant for analysing customer spending?",
     ["sales.customer_order", "sales.order_details", "customer.customer_info", "sales.refund_history"],
     ["sales.customer_order.order_amount", "sales.customer_order.customer_id", "sales.order_details.line_amount",
      "customer.customer_info.customer_segment", "sales.refund_history.refund_amount"]),
    ("cross_domain", BU, "ANSWER", "Which tables can I join to analyse refunds by product category?",
     ["sales.refund_history", "sales.order_details", "product.product_info", "product.product_category"],
     ["sales.refund_history.order_line_id", "sales.order_details.product_id", "product.product_info.category_id",
      "product.product_category.category_name"]),
    ("cross_domain", BU, "ANSWER", "How can I measure late deliveries by carrier?",
     ["logistics.shipment_details"],
     ["logistics.shipment_details.carrier_name", "logistics.shipment_details.estimated_delivery_date",
      "logistics.shipment_details.actual_delivery_date"]),
    ("cross_domain", BU, "ANSWER", "Which tables help reconcile orders with payments and invoices?",
     ["sales.customer_order", "finance.payment_history", "finance.invoice_details"],
     ["sales.customer_order.order_amount", "finance.payment_history.order_id", "finance.payment_history.payment_amount",
      "finance.invoice_details.order_id", "finance.invoice_details.total_amount"]),
    ("cross_domain", BU, "ANSWER", "What data do I need to analyse stock-outs of best-selling products?",
     ["sales.order_details", "inventory.inventory_balance", "product.product_info"],
     ["sales.order_details.quantity", "sales.order_details.product_id",
      "inventory.inventory_balance.available_quantity"]),
    ("cross_domain", DGO, "ANSWER", "Which columns can be used to identify customers?",
     ["customer.customer_info"],
     ["customer.customer_info.customer_id", "customer.customer_info.customer_code",
      "customer.customer_info.email_address", "customer.customer_info.mobile_number"]),
    ("cross_domain", BU, "ANSWER", "Which datasets link shipments to the warehouse they left from?",
     ["logistics.shipment_details", "logistics.warehouse_info"],
     ["logistics.shipment_details.warehouse_id", "logistics.warehouse_info.warehouse_id"]),
    ("cross_domain", BU, "ANSWER", "How can I analyse sales by loyalty tier?",
     ["customer.customer_info", "sales.customer_order"],
     ["customer.customer_info.loyalty_tier", "sales.customer_order.order_amount", "sales.customer_order.customer_id"]),
    ("cross_domain", BU, "ANSWER", "Which tables do I need to compare shipping cost with the shipping fee charged?",
     ["logistics.shipment_details", "sales.customer_order"],
     ["logistics.shipment_details.shipping_cost", "sales.customer_order.shipping_fee"]),
    ("cross_domain", BU, "ANSWER", "Where can I compare inventory value with monthly revenue?",
     ["inventory.inventory_balance", "finance.financial_summary"],
     ["inventory.inventory_balance.inventory_value", "finance.financial_summary.net_revenue"]),

    # ---------------- ambiguous
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "Where is the status?",
     ["sales.customer_order", "finance.payment_history", "logistics.shipment_details", "sales.refund_history",
      "finance.invoice_details"],
     ["sales.customer_order.order_status", "finance.payment_history.payment_status",
      "logistics.shipment_details.shipment_status", "sales.refund_history.refund_status",
      "finance.invoice_details.invoice_status"]),
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "What does amount mean?",
     ["sales.customer_order", "sales.refund_history", "finance.payment_history", "finance.invoice_details"],
     ["sales.customer_order.order_amount", "sales.refund_history.refund_amount",
      "finance.payment_history.payment_amount", "finance.invoice_details.total_amount"]),
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "Show me the customer table.",
     ["customer.customer_info", "customer.customer_address", "customer.customer_preferences"], []),
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "What is created_at?",
     ["sales.customer_order", "product.product_info", "finance.payment_history"],
     ["sales.customer_order.created_at", "product.product_info.created_at", "finance.payment_history.created_at"]),
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "Where is the cost?",
     ["product.product_info", "inventory.stock_movement", "logistics.shipment_details", "finance.financial_summary"],
     ["product.product_info.unit_cost", "inventory.stock_movement.unit_cost",
      "logistics.shipment_details.shipping_cost", "finance.financial_summary.cost_of_goods_sold"]),
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "What is the warehouse ID?",
     ["logistics.warehouse_info", "inventory.inventory_balance", "logistics.shipment_details"],
     ["logistics.warehouse_info.warehouse_id", "inventory.inventory_balance.warehouse_id",
      "logistics.shipment_details.warehouse_id"]),
    ("ambiguous", DGO, "ANSWER_WITH_CLARIFICATION", "Where can I find the address?",
     ["customer.customer_address", "logistics.warehouse_info", "finance.invoice_details"],
     ["customer.customer_address.address_line_1", "logistics.warehouse_info.address_line",
      "finance.invoice_details.billing_address"]),
    ("ambiguous", BU, "ANSWER_WITH_CLARIFICATION", "What is the discount?",
     ["sales.customer_order", "sales.order_details", "finance.financial_summary"],
     ["sales.customer_order.discount_amount", "sales.order_details.discount_amount",
      "finance.financial_summary.total_discounts"]),

    # ---------------- no answer available
    ("no_answer", BU, "NO_ANSWER", "Where is employee salary data?", [], []),
    ("no_answer", BU, "NO_ANSWER", "Which table stores customer support chat transcripts?", [], []),
    ("no_answer", BU, "NO_ANSWER", "Where can I find website clickstream data?", [], []),
    ("no_answer", BU, "NO_ANSWER", "Which dataset has competitor prices?", [], []),
    ("no_answer", BU, "NO_ANSWER", "Where is the marketing campaign budget stored?", [], []),
    ("no_answer", BU, "NO_ANSWER", "Which table contains employee attendance records?", [], []),
    ("no_answer", BU, "NO_ANSWER", "Where are product reviews and star ratings stored?", [], []),
    ("no_answer", BU, "NO_ANSWER", "What is the definition of customer_lifetime_value?", [], []),

    # ---------------- restricted metadata
    ("restricted", BU, "RESTRICTED", "Which table contains customer mobile numbers?",
     ["customer.customer_info"], ["customer.customer_info.mobile_number"]),
    ("restricted", BU, "RESTRICTED", "Where is the customer's date of birth stored?",
     ["customer.customer_info"], ["customer.customer_info.date_of_birth"]),
    ("restricted", BU, "RESTRICTED", "Which column has the last four digits of the payment card?",
     ["finance.payment_history"], ["finance.payment_history.card_last4"]),
    ("restricted", BU, "RESTRICTED", "Where can I find the recipient's phone number for a shipment?",
     ["logistics.shipment_details"], ["logistics.shipment_details.recipient_phone"]),
    ("restricted", BU, "RESTRICTED", "Where is the billing address printed on invoices stored?",
     ["finance.invoice_details"], ["finance.invoice_details.billing_address"]),
    ("restricted", BU, "RESTRICTED", "Which table stores customer email addresses?",
     ["customer.customer_info"], ["customer.customer_info.email_address"]),
    ("restricted", DGO, "ANSWER", "Which table contains customer mobile numbers?",
     ["customer.customer_info"], ["customer.customer_info.mobile_number"]),
    ("restricted", DGO, "ANSWER", "Where are card last four digits stored and how are they classified?",
     ["finance.payment_history"], ["finance.payment_history.card_last4"]),
]


def _definition(ref: str) -> str:
    parts = ref.split(".")
    table = get_table(parts[0], parts[1])
    return table.column(parts[2]).definition if len(parts) == 3 else table.definition


def build_records() -> list[dict]:
    records = []
    for i, (qtype, role, behaviour, question, tables, columns) in enumerate(QUESTIONS, start=1):
        refs = columns if columns else tables
        records.append({
            "question_id": f"Q{i:03d}",
            "question": question,
            "question_type": qtype,
            "asking_role": role,
            "expected_behaviour": behaviour,
            "catalog_name": CATALOG_NAME,
            "expected_tables": tables,
            "expected_columns": columns,
            "reference_definitions": {ref: _definition(ref) for ref in refs},
        })
    return records


def generate(output_dir: Path) -> Path:
    path = output_dir / "rag_eval" / "rag_eval_questions.jsonl"
    write_jsonl(build_records(), path)
    return path
