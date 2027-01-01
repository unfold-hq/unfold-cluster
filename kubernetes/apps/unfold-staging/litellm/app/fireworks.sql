BEGIN;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';
CREATE SCHEMA IF NOT EXISTS finops;
CREATE TABLE IF NOT EXISTS finops.fireworks_daily (
    day date PRIMARY KEY,
    nanos numeric(24,0) NOT NULL,
    complete boolean NOT NULL,
    observed boolean NOT NULL,
    synced_at timestamptz NOT NULL
);
REVOKE ALL ON finops.fireworks_daily FROM PUBLIC;
GRANT USAGE ON SCHEMA finops TO litellm_grafana;
GRANT SELECT ON finops.fireworks_daily TO litellm_grafana;
CREATE TEMP TABLE incoming (LIKE finops.fireworks_daily INCLUDING ALL) ON COMMIT DROP;
\copy incoming FROM '/exchange/daily.csv' WITH (FORMAT csv)
INSERT INTO finops.fireworks_daily SELECT * FROM incoming
ON CONFLICT (day) DO UPDATE SET nanos = excluded.nanos, complete = excluded.complete,
    observed = excluded.observed, synced_at = excluded.synced_at
WHERE excluded.synced_at > fireworks_daily.synced_at;
COMMIT;
