"""Emit a psql test for a disposable PostgreSQL 18 database."""

import json
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
job = root / "kubernetes/apps/unfold-staging/litellm/app/finops.yaml"
sql = subprocess.check_output([
    "yq", "-r", 'select(.kind == "HelmRelease").spec.values.controllers.setup.containers.setup.args[-1]', job
], text=True)
usage = root / "kubernetes/platform/ops-consoles/dashboards/usage.yaml"
panels = json.loads(usage.read_text().split("  json: |", 1)[1])["panels"]
queries = [t["rawSql"] for p in panels for t in p.get("targets", [])
           if t.get("datasource", {}).get("uid") == "litellm-staging" and "finops.hourly_spend" in t["rawSql"]
           and "finops.fireworks_daily" not in t["rawSql"]]
assert len(queries) == 3
assert sum(p.get("datasource", {}).get("uid") == "litellm-staging" for p in panels) == 5
summaries = [p for p in panels if p.get("datasource", {}).get("uid") == "litellm-staging" and p["type"] == "stat"]
assert len(summaries) == 2
for summary in summaries:
    options = summary["options"]["reduceOptions"]
    assert options == {"fields": "/.*/", "values": False, "calcs": ["lastNotNull"]}
    assert len(summary["fieldConfig"]["overrides"]) == 4
print("""
CREATE ROLE litellm;
CREATE ROLE litellm_grafana;
CREATE DATABASE litellm OWNER litellm;
\\connect litellm
SET ROLE litellm;
CREATE TABLE public."LiteLLM_SpendLogs" (
    "startTime" timestamp, model_group text, model text, custom_llm_provider text, api_base text,
    prompt_tokens int, completion_tokens int, total_tokens int, spend float8
);
INSERT INTO public."LiteLLM_SpendLogs" VALUES
('2026-11-01 03:20', 'fireworks-glm-5p3-flash', '', '', '', 7, 3, 10, 0.125),
('2026-11-01 03:45', '', 'accounts/fireworks/models/glm-5p3-flash', '', '', 2, 1, 3, 0.25),
('2026-11-01 04:00', '', 'openai/Qwen3.8-27B', 'openai', '', 20, 1, 21, 0),
('2026-11-01 05:00', '', 'private', 'private', '', 1, 1, 2, 1),
('2026-10-31 23:59', '', 'private', 'fireworks_ai', '', 2, 2, 4, 9);
""")
print(sql, sql)
print("""
SET ROLE litellm_grafana;
DO $$
BEGIN
    IF has_table_privilege('public."LiteLLM_SpendLogs"', 'SELECT')
       OR has_schema_privilege('finops', 'CREATE')
       OR (SELECT count(*) FROM finops.hourly_spend) <> 4
       OR NOT EXISTS (SELECT FROM finops.hourly_spend WHERE provider = 'Fireworks'
                      AND calls = 2 AND usd = 0.375 AND input_tokens = 9 AND output_tokens = 4)
       OR NOT EXISTS (SELECT FROM finops.hourly_spend WHERE provider = 'Hetzner' AND review = 1)
       OR NOT EXISTS (SELECT FROM finops.hourly_spend WHERE provider = 'Other' AND route = 'Unmapped')
    THEN RAISE EXCEPTION 'Invalid grant or aggregation'; END IF;
END $$;
""")
for index, query in enumerate(queries):
    query = query.replace("$__timeFilter(bucket)", "bucket >= '2026-11-01T00:00Z' AND bucket < '2026-12-01T00:00Z'")
    if index == 0:
        print(f"""SELECT 1 / ("LiteLLM USD" = 1.375 AND "Fireworks included USD" = 0.375
            AND "Gateway calls" = 4 AND "Calls to review" = 1)::int FROM ({query}) stats;""")
    else:
        print(query + ";")

provider = [t["rawSql"] for p in panels for t in p.get("targets", []) if "finops.fireworks_daily" in t.get("rawSql", "")]
assert len(provider) == 2
amount_query = f'SELECT "Reported USD" FROM ({provider[0]}) stats'
status_query = f'SELECT "Status" FROM ({provider[0]}) stats'
assert "Unavailable" not in usage.read_text()
import_sql = (job.parent / "fireworks.sql").read_text()
print("RESET ROLE; SET ROLE litellm;")
for amount in [15, 15, 28]:
    sample = f"2026-11-01,{amount},true,true,2026-11-01T10:00:{amount}Z"
    print(import_sql.replace("FROM '/exchange/daily.csv' WITH (FORMAT csv)",
                             "FROM STDIN WITH (FORMAT csv)\n" + sample + "\n\\."))
print("SET ROLE litellm_grafana;")
print("SELECT 1 / (count(*) = 1 AND sum(nanos) = 28)::int FROM finops.fireworks_daily;")
for query in provider:
    print(query.replace("$__timeFilter(day::timestamp AT TIME ZONE 'UTC')", "day = '2026-11-01'") + ";")

print("RESET ROLE; SET ROLE litellm; TRUNCATE finops.fireworks_daily;")
print("""
INSERT INTO finops.fireworks_daily
SELECT (now() AT TIME ZONE 'UTC')::date - n, 0, false, false, now()
FROM generate_series(0, extract(day FROM now() AT TIME ZONE 'UTC')::int - 1) n;
""")
for update, value, status in [
    ("", "NULL", "No matching usage · coverage incomplete"),
    ("complete = true", "NULL", "No usage reported for staging key"),
    ("observed = true", "0", "Staging key · no matching gateway calls"),
    ("complete = false, observed = true, nanos = 1000000000", "1", "Partial · known charges only"),
    ("synced_at = now() - interval '4 hours'", "NULL", "Sync overdue"),
]:
    if update:
        where = " WHERE day = (now() AT TIME ZONE 'UTC')::date" if "observed" in update else ""
        print(f"UPDATE finops.fireworks_daily SET {update}{where};")
    print(f"SELECT 1 / (({amount_query}) IS NOT DISTINCT FROM {value}::float8)::int;")
    print(f"SELECT 1 / (({status_query}) = '{status}')::int;")

print("""UPDATE finops.fireworks_daily SET observed = false, complete = true, nanos = 0, synced_at = now();
INSERT INTO public."LiteLLM_SpendLogs" VALUES
(now() AT TIME ZONE 'UTC', 'fireworks-glm-5p3-flash', '', '', '', 7, 3, 10, 0.125);
SET ROLE litellm_grafana;""")
print(f"SELECT 1 / (({amount_query}) IS NULL)::int;")
print(f"SELECT 1 / (({status_query}) = 'Gateway calls without staging key costs')::int;")
print("RESET ROLE; SET ROLE litellm; UPDATE finops.fireworks_daily SET observed = true, nanos = 125000000 WHERE day = (now() AT TIME ZONE 'UTC')::date; SET ROLE litellm_grafana;")
print(f"SELECT 1 / (({amount_query}) = 0.125)::int;")
print(f"SELECT 1 / (({status_query}) = 'Staging key · matched by UTC day')::int;")
print(f"""SELECT 1 / ("Days covered" = 1 AND "Last sync" BETWEEN 0 AND 120)::int FROM ({provider[0]}) stats;""")
