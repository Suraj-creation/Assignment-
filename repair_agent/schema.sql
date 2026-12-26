-- PostgreSQL: facts the business runs on. Constraints, not code, keep them true.

CREATE TABLE IF NOT EXISTS customers (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    phone        TEXT NOT NULL UNIQUE,
    language     TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'hi')),
    address      TEXT NOT NULL,
    do_not_call  BOOLEAN NOT NULL DEFAULT FALSE,
    do_not_call_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS technicians (
    id      TEXT PRIMARY KEY,
    name    TEXT NOT NULL,
    skills  TEXT[] NOT NULL
);

-- Which windows each technician works. The schedule can only use these.
CREATE TABLE IF NOT EXISTS technician_slots (
    technician_id TEXT NOT NULL REFERENCES technicians(id),
    slot          TEXT NOT NULL CHECK (slot IN ('09-11', '11-13', '14-16', '16-18')),
    PRIMARY KEY (technician_id, slot)
);

CREATE TABLE IF NOT EXISTS visits (
    id           TEXT PRIMARY KEY,
    customer_id  TEXT NOT NULL REFERENCES customers(id),
    appliance    TEXT NOT NULL,
    problem      TEXT,
    landmark     TEXT,
    source       TEXT NOT NULL DEFAULT 'booking' CHECK (source IN ('booking', 'waiting_list')),
    status       TEXT NOT NULL DEFAULT 'booked' CHECK (status IN
                 ('booked', 'offered', 'confirmed', 'rescheduled', 'cancelled', 'declined',
                  'needs_human')),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS waiting_list (
    id              TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers(id),
    appliance       TEXT NOT NULL,
    problem         TEXT,
    preferred_slots TEXT[] NOT NULL,
    waiting_since   TIMESTAMPTZ NOT NULL,
    status          TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN
                    ('waiting', 'offered', 'scheduled', 'declined', 'needs_human')),
    visit_id        TEXT REFERENCES visits(id)
);

-- One row per thing the customer did on a call, including no answer and wrong keys.
CREATE TABLE IF NOT EXISTS call_responses (
    call_id      TEXT NOT NULL,
    turn         INT  NOT NULL,
    visit_id     TEXT NOT NULL REFERENCES visits(id),
    customer_id  TEXT NOT NULL REFERENCES customers(id),
    attempt      INT  NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('key', 'speech', 'silence', 'hangup', 'no_answer')),
    key_pressed  TEXT,
    meaning      TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (call_id, turn)          -- a repeated webhook cannot save the same turn twice
);

-- The final schedule. A row exists only while the slot is taken.
CREATE TABLE IF NOT EXISTS schedule (
    visit_id       TEXT PRIMARY KEY REFERENCES visits(id),     -- one slot per visit
    technician_id  TEXT NOT NULL,
    service_date   DATE NOT NULL,
    slot           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'booked' CHECK (status IN
                   ('booked', 'offered', 'confirmed', 'held')),
    reason         TEXT NOT NULL DEFAULT 'Original booking',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (technician_id, slot) REFERENCES technician_slots (technician_id, slot),
    -- The same technician slot cannot be booked twice, whoever writes to this table.
    CONSTRAINT one_visit_per_technician_slot UNIQUE (technician_id, service_date, slot)
);
