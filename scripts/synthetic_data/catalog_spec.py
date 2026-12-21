"""Single source of truth for the fictional `ecommerce_dev` Unity Catalog.

Every synthetic dataset (data dictionary, approval requests, user activity,
validation cases, RAG evaluation set) and, from Phase 1, the Databricks DDL
are generated from the specification in this module. Keeping one spec
guarantees that all artefacts reference the same tables and columns.

All names, definitions and owners are fictional.
"""

from __future__ import annotations

from dataclasses import dataclass

CATALOG_NAME = "ecommerce_dev"

# Ordered from least to most sensitive; the order is used to derive table sensitivity.
SENSITIVITY_LEVELS: tuple[str, ...] = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED")

DOMAIN_BY_SCHEMA: dict[str, str] = {
    "customer": "Customer",
    "sales": "Sales",
    "finance": "Finance",
    "product": "Product",
    "inventory": "Inventory",
    "logistics": "Logistics",
}

OWNER_BY_SCHEMA: dict[str, str] = {
    "customer": "Customer Data Team",
    "sales": "Sales Analytics Team",
    "finance": "Finance Data Team",
    "product": "Product Data Team",
    "inventory": "Supply Chain Data Team",
    "logistics": "Logistics Data Team",
}


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    data_type: str
    business_name: str
    definition: str
    sensitivity: str = "INTERNAL"
    nullable: bool = True
    primary_key: bool = False
    foreign_key: str | None = None  # "schema.table.column"


@dataclass(frozen=True)
class TableSpec:
    schema: str
    name: str
    business_name: str
    definition: str
    search_terms: tuple[str, ...]
    columns: tuple[ColumnSpec, ...]

    @property
    def catalog(self) -> str:
        return CATALOG_NAME

    @property
    def full_name(self) -> str:
        return f"{CATALOG_NAME}.{self.schema}.{self.name}"

    @property
    def domain(self) -> str:
        return DOMAIN_BY_SCHEMA[self.schema]

    @property
    def owner(self) -> str:
        return OWNER_BY_SCHEMA[self.schema]

    @property
    def sensitivity(self) -> str:
        """A table is as sensitive as its most sensitive column."""
        return max((c.sensitivity for c in self.columns), key=SENSITIVITY_LEVELS.index)

    def column(self, name: str) -> ColumnSpec:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(f"{self.full_name}.{name}")


# --------------------------------------------------------------------------- helpers

def col(name: str, data_type: str, business_name: str, definition: str,
        sens: str = "INTERNAL", nullable: bool = True, fk: str | None = None) -> ColumnSpec:
    return ColumnSpec(name, data_type, business_name, definition, sens, nullable, False, fk)


def pk(name: str, business_name: str, definition: str) -> ColumnSpec:
    return ColumnSpec(name, "BIGINT", business_name, definition, "INTERNAL", False, True, None)


def fk(name: str, ref: str, business_name: str, definition: str,
       nullable: bool = False, sens: str = "INTERNAL") -> ColumnSpec:
    return ColumnSpec(name, "BIGINT", business_name, definition, sens, nullable, False, ref)


def audit(entity: str) -> tuple[ColumnSpec, ColumnSpec]:
    return (
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            f"Timestamp (UTC) when the {entity} record was first created in the source system.",
            nullable=False),
        col("updated_at", "TIMESTAMP", "Record Updated Timestamp",
            f"Timestamp (UTC) when the {entity} record was last modified in the source system."),
    )


MONEY = "DECIMAL(18,2)"

# --------------------------------------------------------------------------- customer

CUSTOMER_INFO = TableSpec(
    "customer", "customer_info", "Customer Profile",
    "Master record of every registered customer, holding identity, contact details, "
    "segmentation and account status. One row per customer.",
    ("customer", "customer profile", "mobile number", "email address", "loyalty tier"),
    (
        pk("customer_id", "Customer ID", "System-generated surrogate key that uniquely identifies a customer."),
        col("customer_code", "STRING", "Customer Code",
            "Business identifier of the customer shown in customer service tools, e.g. CUS-000123.", nullable=False),
        col("first_name", "STRING", "First Name", "Given name of the customer as provided at registration.", "RESTRICTED"),
        col("last_name", "STRING", "Last Name", "Family name of the customer as provided at registration.", "RESTRICTED"),
        col("email_address", "STRING", "Email Address",
            "Primary email address used for login, order notifications and marketing communications.", "RESTRICTED"),
        col("mobile_number", "STRING", "Mobile Number",
            "Customer mobile phone number in E.164 format, used for delivery updates and two-factor authentication.",
            "RESTRICTED"),
        col("date_of_birth", "DATE", "Date of Birth",
            "Customer date of birth, used for age verification and birthday promotions.", "RESTRICTED"),
        col("gender", "STRING", "Gender", "Self-declared gender of the customer; optional at registration.", "CONFIDENTIAL"),
        col("customer_segment", "STRING", "Customer Segment",
            "Marketing segment assigned by the segmentation model, e.g. NEW, ACTIVE, AT_RISK, CHURNED."),
        col("loyalty_tier", "STRING", "Loyalty Tier",
            "Current loyalty programme tier of the customer: BRONZE, SILVER, GOLD or PLATINUM."),
        col("registration_channel", "STRING", "Registration Channel",
            "Channel through which the customer registered: WEB, MOBILE_APP or MARKETPLACE."),
        col("registration_date", "DATE", "Registration Date", "Date on which the customer account was created.",
            nullable=False),
        col("account_status", "STRING", "Account Status",
            "Lifecycle status of the customer account: ACTIVE, SUSPENDED or CLOSED.", nullable=False),
        col("marketing_opt_in", "BOOLEAN", "Marketing Opt-in Flag",
            "True when the customer has consented to receive marketing communications."),
        *audit("customer profile"),
    ),
)

CUSTOMER_ADDRESS = TableSpec(
    "customer", "customer_address", "Customer Address",
    "Postal addresses registered by customers for billing and delivery. A customer can have "
    "multiple addresses with validity periods.",
    ("customer address", "delivery address", "billing address", "postal code"),
    (
        pk("address_id", "Address ID", "System-generated surrogate key that uniquely identifies a customer address."),
        fk("customer_id", "customer.customer_info.customer_id", "Customer ID",
           "Customer who owns the address; references customer_info."),
        col("address_type", "STRING", "Address Type", "Purpose of the address: BILLING, SHIPPING or BOTH.", nullable=False),
        col("address_line_1", "STRING", "Address Line 1", "First line of the street address, including house number.",
            "RESTRICTED", nullable=False),
        col("address_line_2", "STRING", "Address Line 2", "Optional second line of the street address, e.g. unit number.",
            "RESTRICTED"),
        col("city", "STRING", "City", "City or town of the address."),
        col("state_province", "STRING", "State or Province", "State, province or region of the address."),
        col("postal_code", "STRING", "Postal Code", "Postal or ZIP code of the address.", "CONFIDENTIAL"),
        col("country_code", "STRING", "Country Code", "ISO 3166-1 alpha-2 country code of the address.", nullable=False),
        col("is_default", "BOOLEAN", "Default Address Flag",
            "True when this is the customer's default address for its address type."),
        col("latitude", "DOUBLE", "Latitude", "Geocoded latitude of the address in decimal degrees.", "CONFIDENTIAL"),
        col("longitude", "DOUBLE", "Longitude", "Geocoded longitude of the address in decimal degrees.", "CONFIDENTIAL"),
        col("valid_from", "DATE", "Valid From Date", "Date from which the address is valid.", nullable=False),
        col("valid_to", "DATE", "Valid To Date", "Date until which the address is valid; null when currently valid."),
        *audit("customer address"),
    ),
)

CUSTOMER_PREFERENCES = TableSpec(
    "customer", "customer_preferences", "Customer Preferences",
    "Communication, language, payment and delivery preferences and consents captured for each customer.",
    ("customer preferences", "consent", "communication preference", "opt in"),
    (
        pk("preference_id", "Preference ID", "System-generated surrogate key of the customer preference record."),
        fk("customer_id", "customer.customer_info.customer_id", "Customer ID",
           "Customer to whom the preferences belong; references customer_info."),
        col("preferred_language", "STRING", "Preferred Language", "Preferred language for communications as an ISO 639-1 code."),
        col("preferred_currency", "STRING", "Preferred Currency", "Preferred display currency as an ISO 4217 code."),
        col("preferred_contact_channel", "STRING", "Preferred Contact Channel",
            "Preferred channel for service communications: EMAIL, SMS, PUSH or PHONE."),
        col("email_opt_in", "BOOLEAN", "Email Opt-in Flag", "True when the customer consents to marketing emails."),
        col("sms_opt_in", "BOOLEAN", "SMS Opt-in Flag", "True when the customer consents to marketing SMS messages."),
        col("push_notification_opt_in", "BOOLEAN", "Push Notification Opt-in Flag",
            "True when the customer consents to mobile app push notifications."),
        fk("favourite_category_id", "product.product_category.category_id", "Favourite Category ID",
           "Product category the customer marked as a favourite; references product_category.", nullable=True),
        col("preferred_payment_method", "STRING", "Preferred Payment Method",
            "Payment method the customer selects by default at checkout, e.g. CARD, WALLET or BANK_TRANSFER."),
        col("preferred_delivery_slot", "STRING", "Preferred Delivery Slot",
            "Preferred delivery time window: MORNING, AFTERNOON or EVENING."),
        col("consent_updated_at", "TIMESTAMP", "Consent Updated Timestamp",
            "Timestamp when any marketing consent flag was last changed by the customer."),
        *audit("customer preference"),
    ),
)

# --------------------------------------------------------------------------- sales

CUSTOMER_ORDER = TableSpec(
    "sales", "customer_order", "Customer Order",
    "Header-level record of every order placed by a customer, including order status, channel "
    "and monetary totals. One row per order.",
    ("order", "customer order", "order amount", "sales", "customer spending"),
    (
        pk("order_id", "Order ID", "System-generated surrogate key that uniquely identifies an order."),
        col("order_number", "STRING", "Order Number",
            "Customer-facing order reference shown on receipts and emails, e.g. ORD-2026-0001234.", nullable=False),
        fk("customer_id", "customer.customer_info.customer_id", "Customer ID",
           "Customer who placed the order; references customer_info."),
        col("order_date", "DATE", "Order Date", "Calendar date (store time zone) on which the order was placed.", nullable=False),
        col("order_timestamp", "TIMESTAMP", "Order Timestamp", "Exact timestamp (UTC) when the order was submitted.",
            nullable=False),
        col("order_status", "STRING", "Order Status",
            "Current fulfilment status of the order: PENDING, PAID, SHIPPED, DELIVERED, CANCELLED or RETURNED.",
            nullable=False),
        col("sales_channel", "STRING", "Sales Channel", "Channel where the order was placed: WEB, MOBILE_APP or MARKETPLACE.",
            nullable=False),
        col("currency_code", "STRING", "Currency Code", "ISO 4217 currency code of all monetary amounts on the order.",
            nullable=False),
        col("subtotal_amount", MONEY, "Subtotal Amount", "Sum of line amounts before order-level discounts, tax and shipping."),
        col("discount_amount", MONEY, "Discount Amount", "Total discount applied to the order, including promotion codes."),
        col("tax_amount", MONEY, "Tax Amount", "Total sales tax charged on the order."),
        col("shipping_fee", MONEY, "Shipping Fee", "Delivery fee charged to the customer for the order."),
        col("order_amount", MONEY, "Order Amount",
            "Total amount payable by the customer for the order: subtotal minus discounts plus tax and shipping fee.",
            nullable=False),
        col("promotion_code", "STRING", "Promotion Code", "Promotion or voucher code redeemed on the order, if any."),
        fk("shipping_address_id", "customer.customer_address.address_id", "Shipping Address ID",
           "Delivery address selected for the order; references customer_address."),
        *audit("order"),
    ),
)

ORDER_DETAILS = TableSpec(
    "sales", "order_details", "Order Line Details",
    "Line-level detail of each order, one row per product purchased, with quantity, price and line amount.",
    ("order line", "order details", "quantity", "unit price", "product sold"),
    (
        pk("order_line_id", "Order Line ID", "System-generated surrogate key that uniquely identifies an order line."),
        fk("order_id", "sales.customer_order.order_id", "Order ID", "Order to which the line belongs; references customer_order."),
        col("line_number", "INT", "Line Number", "Sequence number of the line within the order, starting at 1.", nullable=False),
        fk("product_id", "product.product_info.product_id", "Product ID", "Product purchased on the line; references product_info."),
        col("quantity", "INT", "Quantity", "Number of units of the product ordered on the line.", nullable=False),
        col("unit_price", MONEY, "Unit Price", "Selling price per unit at the time of order, before line discount.",
            nullable=False),
        col("discount_amount", MONEY, "Line Discount Amount", "Discount applied to this order line."),
        col("line_amount", MONEY, "Line Amount", "Net value of the line: quantity multiplied by unit price minus line discount.",
            nullable=False),
        col("tax_amount", MONEY, "Line Tax Amount", "Sales tax charged on this order line."),
        col("line_status", "STRING", "Line Status",
            "Fulfilment status of the line: ALLOCATED, SHIPPED, DELIVERED, CANCELLED or RETURNED."),
        fk("warehouse_id", "logistics.warehouse_info.warehouse_id", "Fulfilment Warehouse ID",
           "Warehouse allocated to fulfil the line; references warehouse_info.", nullable=True),
        *audit("order line"),
    ),
)

REFUND_HISTORY = TableSpec(
    "sales", "refund_history", "Refund History",
    "History of refund requests raised against orders, including reason, amount, method and processing status.",
    ("refund", "return", "refund reason", "refund amount", "customer refund"),
    (
        pk("refund_id", "Refund ID", "System-generated surrogate key that uniquely identifies a refund."),
        fk("order_id", "sales.customer_order.order_id", "Order ID", "Order being refunded; references customer_order."),
        fk("order_line_id", "sales.order_details.order_line_id", "Order Line ID",
           "Specific order line being refunded; null when the whole order is refunded.", nullable=True),
        fk("customer_id", "customer.customer_info.customer_id", "Customer ID",
           "Customer receiving the refund; references customer_info."),
        col("refund_request_date", "DATE", "Refund Request Date", "Date on which the customer requested the refund.",
            nullable=False),
        col("refund_reason_code", "STRING", "Refund Reason Code",
            "Standardised reason for the refund: DAMAGED, WRONG_ITEM, LATE_DELIVERY, CHANGED_MIND or OTHER.",
            nullable=False),
        col("refund_reason_description", "STRING", "Refund Reason Description",
            "Free-text explanation of the refund reason provided by the customer or agent."),
        col("refund_amount", MONEY, "Refund Amount", "Amount refunded to the customer in the order currency.",
            nullable=False),
        col("refund_method", "STRING", "Refund Method",
            "Method used to return the money: ORIGINAL_PAYMENT, STORE_CREDIT or BANK_TRANSFER."),
        col("refund_status", "STRING", "Refund Status",
            "Processing status of the refund: REQUESTED, APPROVED, REJECTED or COMPLETED.", nullable=False),
        col("approved_by_agent", "STRING", "Approving Agent",
            "Identifier of the customer service agent who approved the refund."),
        col("processed_at", "TIMESTAMP", "Processed Timestamp", "Timestamp when the refund was completed."),
        fk("payment_id", "finance.payment_history.payment_id", "Original Payment ID",
           "Payment being reversed by the refund; references payment_history.", nullable=True),
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            "Timestamp (UTC) when the refund record was first created in the source system.", nullable=False),
    ),
)

# --------------------------------------------------------------------------- finance

PAYMENT_HISTORY = TableSpec(
    "finance", "payment_history", "Payment History",
    "Record of every payment transaction attempted for orders, including method, gateway, amount and outcome.",
    ("payment", "transaction", "payment method", "card", "payment status"),
    (
        pk("payment_id", "Payment ID", "System-generated surrogate key that uniquely identifies a payment transaction."),
        fk("order_id", "sales.customer_order.order_id", "Order ID", "Order paid by the transaction; references customer_order."),
        fk("customer_id", "customer.customer_info.customer_id", "Customer ID",
           "Customer who made the payment; references customer_info."),
        col("payment_reference", "STRING", "Payment Reference", "Reference number returned by the payment gateway.",
            nullable=False),
        col("payment_method", "STRING", "Payment Method",
            "Instrument used for the payment: CARD, WALLET, BANK_TRANSFER or BUY_NOW_PAY_LATER.", nullable=False),
        col("card_brand", "STRING", "Card Brand", "Card scheme for card payments, e.g. VISA or MASTERCARD."),
        col("card_last4", "STRING", "Card Last Four Digits",
            "Last four digits of the payment card; full card numbers are never stored.", "RESTRICTED"),
        col("payment_amount", MONEY, "Payment Amount", "Amount charged in the transaction currency.", "CONFIDENTIAL",
            nullable=False),
        col("currency_code", "STRING", "Currency Code", "ISO 4217 currency code of the payment amount.", nullable=False),
        col("payment_status", "STRING", "Payment Status",
            "Outcome of the transaction: AUTHORISED, CAPTURED, FAILED or REFUNDED.", nullable=False),
        col("payment_gateway", "STRING", "Payment Gateway", "Name of the payment service provider that processed the payment."),
        col("transaction_timestamp", "TIMESTAMP", "Transaction Timestamp",
            "Timestamp (UTC) when the gateway processed the transaction.", nullable=False),
        col("settlement_date", "DATE", "Settlement Date", "Date on which the funds were settled to the company bank account."),
        col("failure_reason", "STRING", "Failure Reason", "Gateway reason code when the payment failed; null otherwise."),
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            "Timestamp (UTC) when the payment record was first created in the source system.", nullable=False),
    ),
)

INVOICE_DETAILS = TableSpec(
    "finance", "invoice_details", "Invoice Details",
    "Tax invoices issued to customers for orders, including billing details, amounts and payment status.",
    ("invoice", "billing", "tax invoice", "accounts receivable"),
    (
        pk("invoice_id", "Invoice ID", "System-generated surrogate key that uniquely identifies an invoice."),
        col("invoice_number", "STRING", "Invoice Number", "Legal sequential invoice number printed on the tax invoice.",
            nullable=False),
        fk("order_id", "sales.customer_order.order_id", "Order ID", "Order covered by the invoice; references customer_order."),
        fk("customer_id", "customer.customer_info.customer_id", "Customer ID",
           "Customer billed by the invoice; references customer_info."),
        col("invoice_date", "DATE", "Invoice Date", "Date on which the invoice was issued.", nullable=False),
        col("due_date", "DATE", "Due Date", "Date by which the invoice must be paid."),
        col("billing_name", "STRING", "Billing Name", "Name of the person or company printed on the invoice.", "RESTRICTED"),
        col("billing_address", "STRING", "Billing Address", "Full billing address printed on the invoice.", "RESTRICTED"),
        col("tax_registration_number", "STRING", "Tax Registration Number",
            "Tax registration number of a business customer, when provided.", "CONFIDENTIAL"),
        col("subtotal_amount", MONEY, "Invoice Subtotal", "Invoice amount before tax.", "CONFIDENTIAL"),
        col("tax_amount", MONEY, "Invoice Tax Amount", "Total tax shown on the invoice.", "CONFIDENTIAL"),
        col("total_amount", MONEY, "Invoice Total Amount", "Total amount due on the invoice including tax.", "CONFIDENTIAL",
            nullable=False),
        col("currency_code", "STRING", "Currency Code", "ISO 4217 currency code of the invoice amounts.", nullable=False),
        col("invoice_status", "STRING", "Invoice Status", "Payment status of the invoice: ISSUED, PAID, OVERDUE or VOID.",
            nullable=False),
        col("paid_date", "DATE", "Paid Date", "Date on which the invoice was fully paid."),
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            "Timestamp (UTC) when the invoice record was first created in the source system.", nullable=False),
    ),
)

FINANCIAL_SUMMARY = TableSpec(
    "finance", "financial_summary", "Monthly Financial Summary",
    "Monthly aggregated financial results by business unit and sales channel, used for management reporting.",
    ("revenue", "gross margin", "financial summary", "profit", "monthly results"),
    (
        pk("summary_id", "Summary ID", "System-generated surrogate key of the monthly summary record."),
        col("fiscal_year", "INT", "Fiscal Year", "Fiscal year of the reporting period.", nullable=False),
        col("fiscal_month", "INT", "Fiscal Month", "Fiscal month number (1-12) of the reporting period.", nullable=False),
        col("business_unit", "STRING", "Business Unit", "Business unit the figures relate to, e.g. ELECTRONICS or HOME.",
            nullable=False),
        col("sales_channel", "STRING", "Sales Channel", "Sales channel the figures relate to: WEB, MOBILE_APP or MARKETPLACE."),
        col("gross_revenue", MONEY, "Gross Revenue", "Total order value before discounts and refunds for the period.",
            "CONFIDENTIAL"),
        col("total_discounts", MONEY, "Total Discounts", "Total discounts granted in the period.", "CONFIDENTIAL"),
        col("total_refunds", MONEY, "Total Refunds", "Total refunds completed in the period.", "CONFIDENTIAL"),
        col("net_revenue", MONEY, "Net Revenue", "Gross revenue minus discounts and refunds for the period.", "CONFIDENTIAL"),
        col("cost_of_goods_sold", MONEY, "Cost of Goods Sold", "Purchase cost of the products sold in the period.",
            "CONFIDENTIAL"),
        col("gross_margin", MONEY, "Gross Margin", "Net revenue minus cost of goods sold for the period.", "CONFIDENTIAL"),
        col("gross_margin_pct", "DECIMAL(5,2)", "Gross Margin Percentage",
            "Gross margin as a percentage of net revenue.", "CONFIDENTIAL"),
        col("operating_expenses", MONEY, "Operating Expenses",
            "Operating expenses allocated to the business unit for the period.", "CONFIDENTIAL"),
        col("currency_code", "STRING", "Reporting Currency", "ISO 4217 reporting currency of all amounts.", nullable=False),
        col("report_generated_at", "TIMESTAMP", "Report Generated Timestamp",
            "Timestamp when the summary was produced by the month-end close pipeline.", nullable=False),
    ),
)

# --------------------------------------------------------------------------- product

PRODUCT_INFO = TableSpec(
    "product", "product_info", "Product Master",
    "Master data of every product sold, including SKU, brand, category, pricing and lifecycle status.",
    ("product", "sku", "product price", "brand", "product catalogue"),
    (
        pk("product_id", "Product ID", "System-generated surrogate key that uniquely identifies a product."),
        col("sku", "STRING", "Stock Keeping Unit", "Unique stock keeping unit code of the product.", nullable=False),
        col("product_name", "STRING", "Product Name", "Display name of the product shown to customers.", nullable=False),
        col("brand_name", "STRING", "Brand Name", "Brand under which the product is sold."),
        fk("category_id", "product.product_category.category_id", "Category ID",
           "Lowest-level category of the product; references product_category."),
        col("product_description", "STRING", "Product Description", "Marketing description of the product.", "PUBLIC"),
        col("unit_cost", MONEY, "Unit Cost", "Latest purchase cost per unit paid to the supplier.", "CONFIDENTIAL"),
        col("list_price", MONEY, "List Price", "Standard selling price per unit before promotions.", "PUBLIC", nullable=False),
        col("currency_code", "STRING", "Currency Code", "ISO 4217 currency code of cost and price.", nullable=False),
        col("weight_kg", "DECIMAL(10,3)", "Weight (kg)", "Shipping weight of one unit in kilograms."),
        col("product_status", "STRING", "Product Status", "Lifecycle status: ACTIVE, DISCONTINUED or COMING_SOON.",
            nullable=False),
        col("launch_date", "DATE", "Launch Date", "Date on which the product was first available for sale."),
        col("discontinued_date", "DATE", "Discontinued Date", "Date on which the product stopped being sold."),
        col("supplier_name", "STRING", "Supplier Name", "Name of the primary supplier of the product."),
        *audit("product"),
    ),
)

PRODUCT_CATEGORY = TableSpec(
    "product", "product_category", "Product Category",
    "Hierarchical product category tree used for navigation, merchandising and reporting.",
    ("category", "product category", "category hierarchy", "merchandising"),
    (
        pk("category_id", "Category ID", "System-generated surrogate key that uniquely identifies a category."),
        col("category_code", "STRING", "Category Code", "Stable business code of the category, e.g. ELEC-PHONE.", "PUBLIC",
            nullable=False),
        col("category_name", "STRING", "Category Name", "Display name of the category.", "PUBLIC", nullable=False),
        fk("parent_category_id", "product.product_category.category_id", "Parent Category ID",
           "Parent category in the hierarchy; null for top-level categories.", nullable=True),
        col("category_level", "INT", "Category Level", "Depth of the category in the hierarchy, where 1 is top level.",
            "PUBLIC", nullable=False),
        col("category_path", "STRING", "Category Path", "Full path of category names from the root, e.g. Electronics > Phones.",
            "PUBLIC"),
        col("is_active", "BOOLEAN", "Active Flag", "True when the category is visible on the storefront."),
        col("display_order", "INT", "Display Order", "Sort order of the category among its siblings."),
        *audit("product category"),
    ),
)

# --------------------------------------------------------------------------- inventory

INVENTORY_BALANCE = TableSpec(
    "inventory", "inventory_balance", "Inventory Balance",
    "Daily snapshot of stock levels per product and warehouse, including available, reserved and in-transit quantities.",
    ("inventory", "stock level", "stock on hand", "available stock", "reorder point"),
    (
        pk("balance_id", "Balance ID", "System-generated surrogate key of the inventory snapshot record."),
        fk("product_id", "product.product_info.product_id", "Product ID", "Product being counted; references product_info."),
        fk("warehouse_id", "logistics.warehouse_info.warehouse_id", "Warehouse ID",
           "Warehouse holding the stock; references warehouse_info."),
        col("snapshot_date", "DATE", "Snapshot Date", "Business date of the end-of-day stock snapshot.", nullable=False),
        col("on_hand_quantity", "INT", "On-hand Quantity", "Physical units in the warehouse at the end of the day.",
            nullable=False),
        col("reserved_quantity", "INT", "Reserved Quantity", "Units allocated to open orders but not yet shipped."),
        col("available_quantity", "INT", "Available Quantity",
            "Units available to sell: on-hand quantity minus reserved quantity.", nullable=False),
        col("in_transit_quantity", "INT", "In-transit Quantity", "Units on inbound transfers or purchase orders not yet received."),
        col("reorder_point", "INT", "Reorder Point", "Available quantity at which replenishment should be triggered."),
        col("safety_stock_quantity", "INT", "Safety Stock Quantity", "Minimum buffer stock to cover demand variability."),
        col("inventory_value", MONEY, "Inventory Value", "On-hand quantity valued at unit cost.", "CONFIDENTIAL"),
        col("last_stock_count_date", "DATE", "Last Stock Count Date", "Date of the most recent physical stock count."),
        col("updated_at", "TIMESTAMP", "Record Updated Timestamp",
            "Timestamp (UTC) when the inventory balance record was last modified."),
    ),
)

STOCK_MOVEMENT = TableSpec(
    "inventory", "stock_movement", "Stock Movement",
    "Transaction log of every stock movement: goods receipts, sales issues, transfers, returns and adjustments.",
    ("stock movement", "goods receipt", "stock transfer", "inventory adjustment"),
    (
        pk("movement_id", "Movement ID", "System-generated surrogate key that uniquely identifies a stock movement."),
        fk("product_id", "product.product_info.product_id", "Product ID", "Product moved; references product_info."),
        fk("warehouse_id", "logistics.warehouse_info.warehouse_id", "Warehouse ID",
           "Warehouse where the movement was recorded; references warehouse_info."),
        col("movement_type", "STRING", "Movement Type",
            "Type of movement: RECEIPT, SALE, TRANSFER_IN, TRANSFER_OUT, RETURN or ADJUSTMENT.", nullable=False),
        col("movement_quantity", "INT", "Movement Quantity",
            "Signed number of units moved; positive increases stock, negative decreases stock.", nullable=False),
        col("movement_timestamp", "TIMESTAMP", "Movement Timestamp", "Timestamp (UTC) when the movement was posted.",
            nullable=False),
        col("reference_type", "STRING", "Reference Type",
            "Type of source document: PURCHASE_ORDER, SALES_ORDER, TRANSFER_ORDER or STOCK_COUNT."),
        col("reference_id", "STRING", "Reference ID", "Identifier of the source document that caused the movement."),
        fk("from_warehouse_id", "logistics.warehouse_info.warehouse_id", "From Warehouse ID",
           "Source warehouse for transfers; null for other movement types.", nullable=True),
        fk("to_warehouse_id", "logistics.warehouse_info.warehouse_id", "To Warehouse ID",
           "Destination warehouse for transfers; null for other movement types.", nullable=True),
        col("unit_cost", MONEY, "Unit Cost", "Cost per unit used to value the movement.", "CONFIDENTIAL"),
        col("reason_code", "STRING", "Reason Code", "Reason for manual adjustments, e.g. DAMAGE, THEFT or COUNT_CORRECTION."),
        col("created_by", "STRING", "Created By", "System or user identifier that posted the movement."),
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            "Timestamp (UTC) when the movement record was first created in the source system.", nullable=False),
    ),
)

# --------------------------------------------------------------------------- logistics

WAREHOUSE_INFO = TableSpec(
    "logistics", "warehouse_info", "Warehouse Master",
    "Master data of fulfilment centres and warehouses, including location, capacity and operating status.",
    ("warehouse", "fulfilment centre", "warehouse location", "capacity"),
    (
        pk("warehouse_id", "Warehouse ID", "System-generated surrogate key that uniquely identifies a warehouse."),
        col("warehouse_code", "STRING", "Warehouse Code", "Short business code of the warehouse, e.g. WH-SG-01.",
            nullable=False),
        col("warehouse_name", "STRING", "Warehouse Name", "Descriptive name of the warehouse.", nullable=False),
        col("warehouse_type", "STRING", "Warehouse Type",
            "Type of facility: FULFILMENT_CENTRE, RETURNS_CENTRE or CROSS_DOCK.", nullable=False),
        col("address_line", "STRING", "Warehouse Address", "Street address of the warehouse."),
        col("city", "STRING", "City", "City where the warehouse is located."),
        col("country_code", "STRING", "Country Code", "ISO 3166-1 alpha-2 country code of the warehouse.", nullable=False),
        col("latitude", "DOUBLE", "Latitude", "Latitude of the warehouse in decimal degrees."),
        col("longitude", "DOUBLE", "Longitude", "Longitude of the warehouse in decimal degrees."),
        col("storage_capacity_cubic_m", "DECIMAL(12,2)", "Storage Capacity (m3)",
            "Usable storage capacity of the warehouse in cubic metres."),
        col("operating_status", "STRING", "Operating Status", "Current status: OPERATIONAL, MAINTENANCE or CLOSED.",
            nullable=False),
        col("manager_name", "STRING", "Warehouse Manager", "Name of the warehouse manager on duty.", "CONFIDENTIAL"),
        col("opened_date", "DATE", "Opened Date", "Date on which the warehouse started operating."),
        *audit("warehouse"),
    ),
)

SHIPMENT_DETAILS = TableSpec(
    "logistics", "shipment_details", "Shipment Details",
    "Outbound shipments created to deliver orders, including carrier, tracking number, costs and delivery dates.",
    ("shipment", "carrier", "tracking number", "delivery date", "shipping cost"),
    (
        pk("shipment_id", "Shipment ID", "System-generated surrogate key that uniquely identifies a shipment."),
        fk("order_id", "sales.customer_order.order_id", "Order ID", "Order delivered by the shipment; references customer_order."),
        fk("warehouse_id", "logistics.warehouse_info.warehouse_id", "Origin Warehouse ID",
           "Warehouse from which the shipment was dispatched; references warehouse_info."),
        col("carrier_name", "STRING", "Carrier Name", "Logistics carrier responsible for delivery.", nullable=False),
        col("service_level", "STRING", "Service Level", "Delivery service purchased: STANDARD, EXPRESS or SAME_DAY."),
        col("tracking_number", "STRING", "Tracking Number", "Carrier tracking number used to follow the parcel.",
            nullable=False),
        col("shipment_status", "STRING", "Shipment Status",
            "Current status: CREATED, PICKED_UP, IN_TRANSIT, DELIVERED, FAILED or RETURNED.", nullable=False),
        col("package_count", "INT", "Package Count", "Number of parcels in the shipment."),
        col("total_weight_kg", "DECIMAL(10,3)", "Total Weight (kg)", "Total weight of all parcels in kilograms."),
        col("shipping_cost", MONEY, "Shipping Cost", "Cost charged by the carrier to the company for the shipment.",
            "CONFIDENTIAL"),
        col("shipped_at", "TIMESTAMP", "Shipped Timestamp", "Timestamp when the carrier collected the shipment."),
        col("estimated_delivery_date", "DATE", "Estimated Delivery Date", "Delivery date promised to the customer."),
        col("actual_delivery_date", "DATE", "Actual Delivery Date", "Date on which the shipment was delivered."),
        col("recipient_name", "STRING", "Recipient Name", "Name of the person receiving the parcel.", "RESTRICTED"),
        col("recipient_phone", "STRING", "Recipient Phone Number", "Phone number the courier uses to contact the recipient.",
            "RESTRICTED"),
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            "Timestamp (UTC) when the shipment record was first created in the source system.", nullable=False),
    ),
)

DELIVERY_TRACKING = TableSpec(
    "logistics", "delivery_tracking", "Delivery Tracking Events",
    "Event-level tracking updates received from carriers for each shipment, from pickup to final delivery.",
    ("delivery tracking", "tracking event", "delivery status", "failed delivery", "late delivery"),
    (
        pk("tracking_event_id", "Tracking Event ID", "System-generated surrogate key of the tracking event."),
        fk("shipment_id", "logistics.shipment_details.shipment_id", "Shipment ID",
           "Shipment the event relates to; references shipment_details."),
        col("tracking_number", "STRING", "Tracking Number", "Carrier tracking number reported with the event.",
            nullable=False),
        col("event_code", "STRING", "Event Code",
            "Standardised carrier event: PICKED_UP, ARRIVED_HUB, OUT_FOR_DELIVERY, DELIVERED or EXCEPTION.", nullable=False),
        col("event_description", "STRING", "Event Description", "Human-readable description of the tracking event."),
        col("event_timestamp", "TIMESTAMP", "Event Timestamp", "Timestamp (UTC) when the event occurred at the carrier.",
            nullable=False),
        col("event_city", "STRING", "Event City", "City where the event was recorded."),
        col("event_country_code", "STRING", "Event Country Code", "ISO 3166-1 alpha-2 country code where the event occurred."),
        col("courier_id", "STRING", "Courier ID", "Carrier-assigned identifier of the courier handling the parcel."),
        col("delivery_attempt_number", "INT", "Delivery Attempt Number", "Sequence number of the delivery attempt."),
        col("proof_of_delivery_flag", "BOOLEAN", "Proof of Delivery Flag",
            "True when a signature or photo proof of delivery was captured."),
        col("exception_reason", "STRING", "Exception Reason",
            "Reason reported for failed or delayed delivery, e.g. RECIPIENT_ABSENT or ADDRESS_ISSUE."),
        col("created_at", "TIMESTAMP", "Record Created Timestamp",
            "Timestamp (UTC) when the tracking event was loaded into the platform.", nullable=False),
    ),
)

TABLES: tuple[TableSpec, ...] = (
    CUSTOMER_INFO, CUSTOMER_ADDRESS, CUSTOMER_PREFERENCES,
    CUSTOMER_ORDER, ORDER_DETAILS, REFUND_HISTORY,
    PAYMENT_HISTORY, INVOICE_DETAILS, FINANCIAL_SUMMARY,
    PRODUCT_INFO, PRODUCT_CATEGORY,
    INVENTORY_BALANCE, STOCK_MOVEMENT,
    DELIVERY_TRACKING, WAREHOUSE_INFO, SHIPMENT_DETAILS,
)

TABLES_BY_KEY: dict[tuple[str, str], TableSpec] = {(t.schema, t.name): t for t in TABLES}


def get_table(schema: str, name: str) -> TableSpec:
    return TABLES_BY_KEY[(schema, name)]


def iter_columns():
    """Yield (table, column) pairs for every column in the catalog."""
    for t in TABLES:
        for c in t.columns:
            yield t, c
