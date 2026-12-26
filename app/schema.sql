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

-- The date as the file has it, when we can't say which day it is.
ALTER TABLE orders ADD COLUMN IF NOT EXISTS date_as_written text;

CREATE INDEX IF NOT EXISTS orders_by_customer ON orders (brand, phone);

-- Rows are never edited, so old addresses are kept and orders can safely share one.
CREATE TABLE IF NOT EXISTS addresses (
    id         bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    brand      text        NOT NULL,
    phone      text        NOT NULL,
    address    text        NOT NULL CHECK (length(address) BETWEEN 5 AND 300),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (brand, phone, address),
    UNIQUE (brand, phone, id)
);

-- Empty until the customer gives an address, because the order export has none.
ALTER TABLE orders ADD COLUMN IF NOT EXISTS address_id bigint;
-- Brand and phone are part of the key, so an order can't point to someone else's address.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'orders_own_address'
                   AND conrelid = 'orders'::regclass) THEN
        ALTER TABLE orders ADD CONSTRAINT orders_own_address
            FOREIGN KEY (brand, phone, address_id) REFERENCES addresses (brand, phone, id);
    END IF;
END $$;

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

-- The orders and the last exchange as they were when we decided, so a reply can be explained
-- after the order has changed.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS inputs jsonb;

CREATE INDEX IF NOT EXISTS messages_by_customer ON messages (brand, phone, seq);
CREATE INDEX IF NOT EXISTS messages_unfinished ON messages (received_at) WHERE handled_at IS NULL;

-- Every call to an AI, also the failed ones, with what it cost.
CREATE TABLE IF NOT EXISTS ai_calls (
    id         bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id bigint      NOT NULL REFERENCES messages (id),
    model      text        NOT NULL,
    result     text        NOT NULL,
    seconds    real        NOT NULL,
    tokens_in  integer     NOT NULL,
    tokens_out integer     NOT NULL,
    usd        numeric     NOT NULL,
    at         timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS ai_calls_by_day ON ai_calls (at);

CREATE TABLE IF NOT EXISTS refunds (
    id               bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    brand            text        NOT NULL,
    order_id         text        NOT NULL,
    amount_bdt       integer     NOT NULL CHECK (amount_bdt > 0),
    reason           text        NOT NULL,
    state            text        NOT NULL CHECK (state IN ('awaiting_decision', 'rejected',
                                     'queued', 'sending', 'paid', 'needs_human',
                                     'settled_by_hand')),
    idempotency_key  text        NOT NULL UNIQUE,
    attempts         integer     NOT NULL DEFAULT 0,
    failed_checks    integer     NOT NULL DEFAULT 0,
    provider_ref     text,
    decided_by       text,
    -- Why it was rejected. The customer is told this.
    decision_note    text,
    next_try_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- Which worker holds this refund, and until when.
    lease_token      uuid,
    lease_until      timestamptz,
    created_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- One refund per brand and order, ever.
    UNIQUE (brand, order_id),
    FOREIGN KEY (brand, order_id) REFERENCES orders
);

-- The policy version in force when the refund was opened.
ALTER TABLE refunds ADD COLUMN IF NOT EXISTS policy_version integer;

CREATE INDEX IF NOT EXISTS refunds_to_do ON refunds (next_try_at)
    WHERE state IN ('queued', 'sending');

-- Work for a person that isn't an approval.
CREATE TABLE IF NOT EXISTS cases (
    id         bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    brand      text        NOT NULL,
    phone      text        NOT NULL,
    order_id   text        NOT NULL DEFAULT '',
    kind       text        NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_at  timestamptz,
    closed_by  text
);

ALTER TABLE cases ADD COLUMN IF NOT EXISTS detail text NOT NULL DEFAULT '';

-- Writing again keeps the open case instead of opening another. A security alert is
-- counted apart, so it can't hide a customer's request for a person, or the reverse.
-- Every cancel and address change is its own task, so none can hide another.
DROP INDEX IF EXISTS one_open_case;
DROP INDEX IF EXISTS one_open_case_or_alert;
CREATE UNIQUE INDEX IF NOT EXISTS one_open_request
    ON cases (brand, phone, order_id, (kind = 'security_alert'))
    WHERE closed_at IS NULL AND kind NOT IN ('order_cancelled', 'address_changed');

-- Each brand's policy text and the rules our code follows. A change is a new version.
CREATE TABLE IF NOT EXISTS policies (
    brand          text        NOT NULL,
    version        integer     NOT NULL,
    starts_on      date        NOT NULL,
    body           text        NOT NULL,
    cancel_prepaid text        NOT NULL,
    cancel_cod     text        NOT NULL,
    address_change text        NOT NULL,
    added_by       text        NOT NULL,
    added_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (brand, version)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id        bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at        timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor     text        NOT NULL,
    event     text        NOT NULL,
    brand     text        NOT NULL,
    order_id  text,
    detail    jsonb       NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS audit_by_order ON audit_log (brand, order_id, id);

CREATE OR REPLACE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION 'rows in % can not be changed', TG_TABLE_NAME; END $$;

CREATE OR REPLACE TRIGGER audit_log_is_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION refuse_change();

CREATE OR REPLACE TRIGGER addresses_are_never_edited BEFORE UPDATE ON addresses
    FOR EACH ROW EXECUTE FUNCTION refuse_change();

CREATE OR REPLACE TRIGGER policies_are_never_edited BEFORE UPDATE OR DELETE ON policies
    FOR EACH ROW EXECUTE FUNCTION refuse_change();
