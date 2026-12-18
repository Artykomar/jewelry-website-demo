BEGIN;

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    name_zh TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL CHECK (category IN ('jewelry', 'watches')),
    description TEXT NOT NULL,
    description_zh TEXT NOT NULL DEFAULT '',
    price_kopecks INTEGER NOT NULL CHECK (price_kopecks >= 0),
    image TEXT,
    visible INTEGER NOT NULL DEFAULT 1 CHECK (visible IN (0, 1)),
    stock INTEGER NOT NULL DEFAULT 0 CHECK (stock BETWEEN 0 AND 9999),
    revision INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    session_token TEXT,
    production_password INTEGER NOT NULL DEFAULT 0 CHECK (production_password IN (0, 1))
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    contact TEXT NOT NULL,
    description TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'website' CHECK (source IN ('website', 'manual')),
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'quoted', 'in_progress', 'ready', 'completed', 'cancelled')),
    price_kopecks INTEGER CHECK (price_kopecks >= 0),
    deposit_kopecks INTEGER NOT NULL DEFAULT 0 CHECK (deposit_kopecks >= 0),
    due_date TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    submission_id TEXT,
    revision INTEGER NOT NULL DEFAULT 0,
    CHECK (deposit_kopecks = 0 OR (price_kopecks IS NOT NULL AND deposit_kopecks <= price_kopecks))
);

CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    workshop_name TEXT NOT NULL,
    legal_name TEXT NOT NULL DEFAULT '',
    logo TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    opening_hours TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0
);

INSERT INTO settings (id, workshop_name) VALUES (1, '')
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS pricing_currency (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    code TEXT NOT NULL CHECK (code IN ('USD', 'CNY', 'EUR'))
);

COMMIT;
