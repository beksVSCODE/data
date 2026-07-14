-- Pharmacy chain BI database schema (star schema)
-- Grain notes:
--   fact_sales        : one row per SKU line in a POS receipt (Чек ККМ)
--   fact_receipt      : one row per SKU line in a supplier goods-receipt document
--   fact_daily_stock  : one row per (date, pharmacy, product) daily stock ledger entry
--   fact_kaspi_payment: one row per card/QR payment operation (Kaspi acquiring report)

CREATE SCHEMA IF NOT EXISTS bi;
SET search_path TO bi;

-- =========================== DIMENSIONS ===========================

CREATE TABLE dim_pharmacy (
    pharmacy_id     INTEGER PRIMARY KEY,       -- code, e.g. 100001
    name            TEXT NOT NULL,
    address         TEXT,
    legal_entity    TEXT,
    price_region    TEXT,
    area            TEXT,                      -- Область
    city            TEXT
);

CREATE TABLE dim_product (
    ware_id         TEXT PRIMARY KEY,          -- SKU code, e.g. SKU005487
    name            TEXT NOT NULL,
    manufacturer    TEXT,
    country         TEXT,
    barcode         TEXT,
    mnn             TEXT,                      -- международное непатентованное наименование
    is_from_catalog BOOLEAN NOT NULL DEFAULT TRUE  -- false = auto-created placeholder (seen only in facts)
);

CREATE TABLE dim_employee (
    owner_id        INTEGER PRIMARY KEY,
    username        TEXT
);

CREATE TABLE dim_supplier (
    supplier_id     SERIAL PRIMARY KEY,
    name            TEXT UNIQUE NOT NULL
);

-- ============================== FACTS ==============================

CREATE TABLE fact_sales (
    id              BIGSERIAL PRIMARY KEY,
    sale_ts         TIMESTAMP NOT NULL,
    sale_date       DATE NOT NULL,
    pharmacy_id     INTEGER NOT NULL REFERENCES dim_pharmacy(pharmacy_id),
    owner_id        INTEGER REFERENCES dim_employee(owner_id),
    supplier_id     INTEGER REFERENCES dim_supplier(supplier_id),
    doc_num         TEXT NOT NULL,
    ware_id         TEXT NOT NULL REFERENCES dim_product(ware_id),
    price            NUMERIC(12,2) NOT NULL,
    qty              NUMERIC(12,3) NOT NULL,
    zakup_price      NUMERIC(12,2),
    expiry_date      DATE
);

CREATE TABLE fact_receipt (
    id              BIGSERIAL PRIMARY KEY,
    receipt_ts      TIMESTAMP NOT NULL,
    receipt_date    DATE NOT NULL,
    pharmacy_id     INTEGER NOT NULL REFERENCES dim_pharmacy(pharmacy_id),
    supplier_id     INTEGER REFERENCES dim_supplier(supplier_id),
    doc_num         TEXT NOT NULL,
    ware_id         TEXT NOT NULL REFERENCES dim_product(ware_id),
    price            NUMERIC(12,2) NOT NULL,
    qty              NUMERIC(12,3) NOT NULL,
    zakup_price      NUMERIC(12,2),
    expiry_date      DATE
);

CREATE TABLE fact_daily_stock (
    id                BIGSERIAL PRIMARY KEY,
    stock_date        DATE NOT NULL,
    pharmacy_id       INTEGER NOT NULL REFERENCES dim_pharmacy(pharmacy_id),
    ware_id           TEXT NOT NULL REFERENCES dim_product(ware_id),
    supplier_id       INTEGER REFERENCES dim_supplier(supplier_id),
    qty_start         REAL NOT NULL,
    qty_in            REAL NOT NULL,
    qty_sold          REAL NOT NULL,
    qty_return        REAL NOT NULL,
    qty_writeoff      REAL NOT NULL,
    qty_transfer_in   REAL NOT NULL,
    qty_transfer_out  REAL NOT NULL,
    qty_end           REAL NOT NULL,
    cost_price        REAL,
    retail_price      REAL
);

CREATE TABLE dim_legal_entity (
    legal_entity    TEXT PRIMARY KEY,
    iin_bin         TEXT
);

CREATE TABLE fact_kaspi_payment (
    id                      BIGSERIAL PRIMARY KEY,
    legal_entity            TEXT NOT NULL REFERENCES dim_legal_entity(legal_entity),
    point_address           TEXT,
    point_id                TEXT,
    terminal_id             TEXT,
    brand                   TEXT,
    order_num               TEXT,
    op_date                 DATE,
    op_time                 TIME,
    op_type                 TEXT,           -- Тип операции (Покупка/Возврат/Комиссия...)
    payment_type            TEXT,           -- Kaspi GOLD / Карта другого банка ...
    payment_type2            TEXT,           -- QR / Карта
    card_bank                TEXT,
    mps                      TEXT,
    amount                   NUMERIC(12,2),  -- Сумма операции
    amount_settled           NUMERIC(12,2),  -- Сумма к зачислению/списанию
    commission_amount        NUMERIC(12,2),
    commission_pct           NUMERIC(6,3),
    card_commission_amount   NUMERIC(12,2),
    card_commission_pct      NUMERIC(6,3)
);

-- =============================== INDEXES ==============================

CREATE INDEX ix_sales_date       ON fact_sales(sale_date);
CREATE INDEX ix_sales_pharmacy   ON fact_sales(pharmacy_id);
CREATE INDEX ix_sales_ware       ON fact_sales(ware_id);
CREATE INDEX ix_sales_doc        ON fact_sales(doc_num);
CREATE INDEX ix_sales_owner      ON fact_sales(owner_id);

CREATE INDEX ix_receipt_date     ON fact_receipt(receipt_date);
CREATE INDEX ix_receipt_pharmacy ON fact_receipt(pharmacy_id);
CREATE INDEX ix_receipt_ware     ON fact_receipt(ware_id);

CREATE INDEX ix_stock_date       ON fact_daily_stock(stock_date);
CREATE INDEX ix_stock_pharmacy   ON fact_daily_stock(pharmacy_id);
CREATE INDEX ix_stock_ware       ON fact_daily_stock(ware_id);
CREATE INDEX ix_stock_pharm_ware ON fact_daily_stock(pharmacy_id, ware_id);

CREATE INDEX ix_kaspi_date       ON fact_kaspi_payment(op_date);
CREATE INDEX ix_kaspi_entity     ON fact_kaspi_payment(legal_entity);
