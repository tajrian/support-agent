-- Safe to run more than once.

CREATE TABLE IF NOT EXISTS orders (
    brand       text   NOT NULL,
    order_id    text   NOT NULL,
    phone       text   NOT NULL CHECK (phone ~ '^\+8801[3-9][0-9]{8}$'),
    item        text   NOT NULL,
    qty         integer CHECK (qty > 0),
    total_bdt   integer CHECK (total_bdt > 0),
    order_date  date,
    status      text   CHECK (status IN ('placed', 'packed', 'shipped', 'delivered', 'cancelled')),
    payment     text   CHECK (payment IN ('card', 'bKash', 'COD')),
    -- Any flag means a change or refund must go to a human.
    flags       text[] NOT NULL DEFAULT '{}',
    -- Order numbers repeat between brands, so the number alone is not a key.
    PRIMARY KEY (brand, order_id)
);

CREATE INDEX IF NOT EXISTS orders_by_customer ON orders (brand, phone);
