import calendar
import fcntl
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from pathlib import Path
from urllib.parse import urlencode

directory = Path.home() / "Library/Application Support/Unfold/FinOps"
projects = ("Unfold", "Unfold Backups", "Unfold Backup Writer", "unfold-inference-staging")
money = r"€\s*(\d+\.\d\d)"
amounts = money + r"\s+" + money + r"(?:[A-Z]\d+)?\s+" + money
categories = ("Servers", "IPv4", "Volumes", "Snapshots", "Traffic", "Other")


def cents(value):
    return int(Decimal(value) * 100)


def category(label):
    for marker, kind in (("Cloud Server", "Servers"), ("Primary IPv4", "IPv4"), ("Volume", "Volumes"),
                         ("Snapshot", "Snapshots"), ("Traffic", "Traffic")):
        if marker in label:
            return kind
    return "Other"


def parse(text):
    lines = [" ".join(line.split()) for line in text.splitlines()]
    result = {}
    for project in projects:
        heading = f'Project "{project}"'
        summary = [line for line in lines if line.startswith(heading + " ")]
        if not summary and heading not in lines:
            continue
        if len(summary) != 1 or lines.count(heading) != 1:
            raise ValueError("Missing or repeated project section")
        match = re.fullmatch(re.escape(heading) + r" (0[1-9]|1[0-2])/(20\d\d) " + amounts, summary[0])
        if not match:
            raise ValueError("Unknown statement format")
        month, year, net, tax, gross = match.groups()
        period = year + "-" + month
        if cents(net) + cents(tax) != cents(gross):
            raise ValueError("Tax mismatch")
        parts = dict.fromkeys(categories, 0)
        line_tax = 0
        positions = set()
        for line in lines[lines.index(heading) + 1:]:
            if not line or re.fullmatch(r"[A-Z]\d+", line):
                continue
            subtotal = re.fullmatch(r"Subtotal \(excl\. VAT\) " + amounts, line)
            if subtotal:
                if subtotal.groups() != (net, tax, gross) or not positions:
                    raise ValueError("Invalid subtotal")
                if sum(parts.values()) != cents(net) or line_tax != cents(tax):
                    raise ValueError("Invoice totals do not reconcile")
                break
            row = re.fullmatch(r"(\d+) (.+?) €\s*\d+\.\d{4} " + amounts, line)
            if not row or row[1] in positions or cents(row[3]) + cents(row[4]) != cents(row[5]):
                raise ValueError("Unrecognised or duplicate line item")
            positions.add(row[1])
            line_tax += cents(row[4])
            parts[category(row[2])] += cents(row[3])
        else:
            raise ValueError("Missing subtotal")
        result[project] = dict(period=period, net=cents(net), tax=cents(tax), parts=parts)
    if "Unfold" not in result or len({r["period"] for r in result.values()}) != 1:
        raise ValueError("Missing Unfold project or mixed periods")
    return result


def euro(value):
    return f"€{value // 100},{value % 100:02d}"


def grafana(period, dashboard):
    year, month = map(int, period.split("-"))
    start = int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * 1000
    end = start + calendar.monthrange(year, month)[1] * 86400000 - 1
    query = urlencode({"from": start, "to": end, "timezone": "utc"})
    return escape(f"https://grafana.ops.unfoldhq.dev/d/{dashboard}?{query}")


def render(records):
    rows = []
    for period, projects_in_month in sorted(records.items(), reverse=True):
        totals = [sum(r["parts"][k] for r in projects_in_month.values()) for k in categories]
        net = sum(r["net"] for r in projects_in_month.values())
        tax = sum(r["tax"] for r in projects_in_month.values())
        fields = "".join(f"<td>{euro(value)}</td>" for value in totals + [tax])
        rows.append(f'<tr><th>{escape(period)}</th><td><strong>{euro(net)}</strong></td>{fields}'
                    f'<td><a href="{grafana(period, "ploeg-spend")}">AI</a> · '
                    f'<a href="{grafana(period, "unfold-usage")}">Verbruik</a></td></tr>')
    return """<!doctype html><html lang="nl"><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Unfold · Facturen</title><style>
body{font:16px system-ui;margin:6vw;color:#132b38;background:#f3f6f7}
main{overflow:auto}table{width:100%;border-collapse:collapse;background:white;font-variant-numeric:tabular-nums}
td,th{padding:16px 12px;text-align:right;white-space:nowrap;border-bottom:1px solid #d5e0e3}
th:first-child{text-align:left}thead{background:#163743;color:white}strong,a{color:#00685b}
p{max-width:76ch;line-height:1.55}small{letter-spacing:2px}</style>
<small>UNFOLD / FINOPS</small><h1>Hetzner per factuurmaand</h1>
<p>Elke rij toont de gecontroleerde projectregels voor de verbruiksmaand in euro’s.
De bedragen zijn exclusief btw. De laatste kolom opent dezelfde periode in Grafana.</p>
<main><table><thead><tr><th>Maand</th><th>Netto</th><th>Servers</th><th>IPv4</th><th>Volumes</th>
<th>Snapshots</th><th>Verkeer</th><th>Overig</th><th>Btw</th><th>Grafana</th></tr></thead><tbody>""" + "".join(rows) + """
</tbody></table></main><p>Inclusief tijdelijke servers die Hetzner in de projectregels heeft opgenomen.
Tel de serverraming er niet bij op. Accountbrede objectopslag, domein en AI-facturen vallen buiten deze tabel.
Grafana bewaart clustermetingen 30 dagen. Oudere periodes kunnen leeg zijn.</p></html>"""


def replace(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as temp:
        temp.write(text)
    os.replace(temp.name, path)


def ingest(text, base=directory):
    items = parse(text)
    period = items["Unfold"]["period"]
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.is_symlink() or base.stat().st_mode & 0o077:
        raise ValueError("Expected a private directory")
    ledger = base / "months.json"
    with (base / ".lock").open("a") as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = json.loads(ledger.read_text()) if ledger.exists() else {}
        if period in records and records[period] != items:
            raise ValueError("Conflicting statement for an existing month")
        changed = period not in records
        records[period] = items
        if changed:
            replace(ledger, json.dumps(records, sort_keys=True, indent=2))
        replace(base / "index.html", render(records))
        return period, changed


if __name__ == "__main__":
    try:
        month, changed = ingest(sys.stdin.read())
        print(month, "imported" if changed else "unchanged")
    except (ValueError, OSError):
        sys.exit("Invoice import stopped. Check statement format, duplicate months, totals and directory permissions.")
