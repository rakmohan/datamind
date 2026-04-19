-- DataMind sample schema — demonstrates semantic type coverage
-- Load into any PostgreSQL instance then point PG_CONNECTOR_DSN at it
--
-- Usage:
--   psql -h localhost -U postgres -d mydb -f samples/sample_schema.sql

-- ── E-commerce: customers and orders ─────────────────────────────────────────

CREATE SCHEMA IF NOT EXISTS ecommerce;

CREATE TABLE IF NOT EXISTS ecommerce.customers (
    customer_id     SERIAL PRIMARY KEY,
    full_name       VARCHAR(120),
    email_address   VARCHAR(255),
    phone_number    VARCHAR(20),
    date_of_birth   DATE,
    street_address  VARCHAR(255),
    city            VARCHAR(100),
    postal_code     VARCHAR(20),
    country_code    CHAR(2),
    ip_address      VARCHAR(45),
    username        VARCHAR(60),
    created_at      TIMESTAMP WITH TIME ZONE DEFAULT now(),
    updated_at      TIMESTAMP WITH TIME ZONE DEFAULT now()
);

COMMENT ON COLUMN ecommerce.customers.email_address  IS 'Primary contact email — used for marketing and order confirmations';
COMMENT ON COLUMN ecommerce.customers.date_of_birth  IS 'Used for age verification and personalised offers';
COMMENT ON COLUMN ecommerce.customers.country_code   IS 'ISO 3166-1 alpha-2 country code';

CREATE TABLE IF NOT EXISTS ecommerce.orders (
    order_id         SERIAL PRIMARY KEY,
    customer_id      INTEGER REFERENCES ecommerce.customers(customer_id),
    order_status     VARCHAR(20),            -- pending, confirmed, shipped, delivered, cancelled
    total_amount     NUMERIC(12, 2),
    currency_code    CHAR(3),
    discount_pct     NUMERIC(5, 2),
    transaction_date TIMESTAMP WITH TIME ZONE,
    created_at       TIMESTAMP WITH TIME ZONE DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ecommerce.order_payments (
    payment_id       SERIAL PRIMARY KEY,
    order_id         INTEGER REFERENCES ecommerce.orders(order_id),
    card_number      VARCHAR(20),            -- credit card number (PCI-DSS scope)
    card_cvv         VARCHAR(4),
    card_expiry      VARCHAR(7),             -- MM/YYYY
    bank_account_no  VARCHAR(34),
    routing_number   VARCHAR(20),
    amount           NUMERIC(12, 2),
    paid_at          TIMESTAMP WITH TIME ZONE
);

-- ── HR: employees ─────────────────────────────────────────────────────────────

CREATE SCHEMA IF NOT EXISTS hr;

CREATE TABLE IF NOT EXISTS hr.employees (
    employee_id      SERIAL PRIMARY KEY,
    first_name       VARCHAR(80),
    last_name        VARCHAR(80),
    work_email       VARCHAR(255),
    mobile_phone     VARCHAR(20),
    ssn              VARCHAR(11),            -- social security number
    passport_number  VARCHAR(20),
    drivers_license  VARCHAR(20),
    annual_salary    NUMERIC(12, 2),
    hire_date        DATE,
    department_code  VARCHAR(20),
    is_active        BOOLEAN DEFAULT TRUE,
    manager_id       INTEGER,
    headcount        INTEGER DEFAULT 1
);

COMMENT ON COLUMN hr.employees.ssn             IS 'US Social Security Number — HIGHLY SENSITIVE, do not expose in reports';
COMMENT ON COLUMN hr.employees.annual_salary   IS 'Annual gross salary in USD';

-- ── Healthcare: patients ──────────────────────────────────────────────────────

CREATE SCHEMA IF NOT EXISTS healthcare;

CREATE TABLE IF NOT EXISTS healthcare.patients (
    patient_id         SERIAL PRIMARY KEY,
    mrn                VARCHAR(20),           -- medical record number
    full_name          VARCHAR(120),
    date_of_birth      DATE,
    gender_code        CHAR(1),
    insurance_id       VARCHAR(30),
    diagnosis_code     VARCHAR(10),           -- ICD-10
    prescription_id    VARCHAR(30),
    admission_date     DATE,
    discharge_date     DATE,
    attending_provider VARCHAR(80)
);

COMMENT ON COLUMN healthcare.patients.mrn            IS 'Medical Record Number — PHI, access restricted to clinical staff';
COMMENT ON COLUMN healthcare.patients.diagnosis_code IS 'ICD-10 diagnosis code';

-- ── Geo: locations ────────────────────────────────────────────────────────────

CREATE SCHEMA IF NOT EXISTS geo;

CREATE TABLE IF NOT EXISTS geo.locations (
    location_id   SERIAL PRIMARY KEY,
    name          VARCHAR(200),
    latitude      NUMERIC(10, 7),
    longitude     NUMERIC(10, 7),
    country_code  CHAR(2),
    postal_code   VARCHAR(20),
    category_code VARCHAR(30),
    url           VARCHAR(500),
    tax_id        VARCHAR(30)
);

-- ── Obfuscated: demonstrates field_mappings.yaml resolution ──────────────────

CREATE SCHEMA IF NOT EXISTS obfuscated;

CREATE TABLE IF NOT EXISTS obfuscated.cst_data (
    cst_id      SERIAL PRIMARY KEY,
    cst_em_ad   VARCHAR(255),   -- mapped in field_mappings.yaml → "customer email address"
    cst_nm      VARCHAR(120),   -- mapped → "customer full name"
    ord_crd_no  VARCHAR(20),    -- mapped → "order credit card number"
    pt_dob      DATE            -- mapped → "patient date of birth"
);
