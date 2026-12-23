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

CREATE TABLE IF NOT EXISTS messages (
    id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    brand       text        NOT NULL,
    event_id    text        NOT NULL,
    phone       text        NOT NULL,
    seq         integer     NOT NULL,
    sent_at     timestamptz NOT NULL,
    body        text        NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- Empty until handled, so a crash leaves a visible unfinished message.
    handled_at  timestamptz,
    reply       text,
    action      jsonb,
    CHECK ((handled_at IS NULL) = (reply IS NULL)),
    -- The same delivery twice is one message. seq can repeat, so it is no key.
    UNIQUE (brand, event_id)
);

CREATE INDEX IF NOT EXISTS messages_by_customer ON messages (brand, phone, seq);
CREATE INDEX IF NOT EXISTS messages_unfinished ON messages (received_at) WHERE handled_at IS NULL;
