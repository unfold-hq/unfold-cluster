import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request_page(account, body):
    url = f"https://api.fireworks.ai/v1/accounts/{account}/usageCosts:query"
    headers = {"Authorization": "Bearer " + os.environ["FIREWORKS_AI_API_KEY"], "Content-Type": "application/json"}
    request = Request(url, json.dumps(body).encode(), headers)
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=20) as response:
        if response.status != 200:
            raise ValueError
        return json.loads(response.read(4194305))


def nanodollars(money):
    units, nanos = money.get("units", "0"), money.get("nanos", 0)
    if money["currencyCode"] != "USD" or not re.fullmatch(r"-?[0-9]{1,14}", units):
        raise ValueError
    if type(nanos) is not int or abs(nanos) >= 10**9 or int(units) * nanos < 0:
        raise ValueError
    return int(units) * 10**9 + nanos


def stamp(moment):
    return moment.isoformat().replace("+00:00", "Z")


def collect(account, key, since, now, fetch=request_page):
    try:
        return collect_scoped(account, key, since, now, fetch, "ACCOUNT")
    except HTTPError as error:
        error.close()
        if error.code != 403:
            raise
    print("Account cost access denied. Retrying the same key with SELF scope.")
    return collect_scoped(account, key, since, now, fetch, "SELF")


def collect_scoped(account, key, since, now, fetch, scope):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", account) or not re.fullmatch(r"key_[A-Za-z0-9_-]+", key):
        raise ValueError
    start = max(datetime.combine(since, datetime.min.time(), timezone.utc),
                now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=61))
    if start >= now:
        raise ValueError
    rows = {}
    while start < now:
        end = min(start + timedelta(days=28), now)
        body = dict(scope=scope, product="SERVERLESS_INFERENCE", groupBy=["DAY", "API_KEY"],
                    filter={"apiKeyId": key}, startTime=stamp(start), endTime=stamp(end))
        seen = set()
        complete = True
        amounts = {}
        while True:
            page = fetch(account, body.copy())
            if not isinstance(page.get("rows", []), list) or not page.get("evaluationTime"):
                raise ValueError
            complete &= page.get("attributionCompleteness") == "COMPLETE"
            for row in page.get("rows", []):
                dims = row["dimensions"]
                day = datetime.fromisoformat(dims["startTime"].replace("Z", "+00:00"))
                if (dims["apiKeyId"] != key or dims.get("unattributedDimensions") or not start <= day < end
                        or day.utcoffset() != timedelta() or day.time() != datetime.min.time() or day in amounts):
                    raise ValueError
                amounts[day] = nanodollars(row["subtotal"])
            token = page.get("nextPageToken", "")
            if not token:
                break
            if token in seen or len(seen) >= 20:
                raise ValueError
            seen.add(token)
            body["pageToken"] = token
        while start < end:
            rows[start.date()] = (amounts.get(start, 0), complete, start in amounts)
            start += timedelta(days=1)
    print(f"Fireworks {scope}: {len(rows)} days, {sum(v[1] for v in rows.values())} fully covered")
    return rows


def main():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    since = datetime.strptime(os.environ["ATTRIBUTION_FROM"], "%Y-%m-%d").date()
    rows = collect(os.environ["ACCOUNT_ID"], os.environ["API_KEY_ID"], since, now)
    with Path("/exchange/daily.csv").open("x", encoding="ascii") as output:
        for day, (amount, complete, observed) in rows.items():
            output.write(f"{day},{amount},{complete},{observed},{stamp(now)}\n")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        sys.exit(f"Fireworks cost query failed with HTTP {error.code}")
    except Exception:
        sys.exit("Fireworks attribution or response could not be verified")
