import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from finops_invoice import grafana, ingest, parse


def statement(project="Unfold", amount="5.00"):
    return f"""Project "{project}" 02/2024 € {amount} € 0.00A7 € {amount}
Project "{project}"
1 1x CX23 Cloud Server Hours 10 € 0.4000 € 4.00 € 0.00A7 € 4.00
 A7
2 1x Primary IPv4 Hours 10 € 0.1000 € 1.00 € 0.00 € 1.00
Subtotal (excl. VAT) € {amount} € 0.00 € {amount}"""


class InvoiceTests(unittest.TestCase):
    def test_selects_project_and_keeps_cents(self):
        rows = parse(statement("Other") + "\n" + statement() + "\n" + statement("Unfold Backups"))
        self.assertEqual(set(rows), {"Unfold", "Unfold Backups"})
        self.assertEqual(rows["Unfold"]["parts"]["Servers"], 400)
        self.assertEqual(rows["Unfold"]["parts"]["IPv4"], 100)
        self.assertEqual(rows["Unfold"]["net"], 500)

    def test_rejects_bad_statements(self):
        for text in (statement("Unfold extra"), statement(amount="5.01"), statement() * 2,
                     statement().split("Subtotal")[0], statement().replace("02/2024", "13/2024"),
                     statement().replace("2 1x", "1 1x"), statement().replace("0.00A7", "0.01A7"),
                     statement().replace("€ 0.00 € 1.00", "€ 0.01 € 1.01"),
                     statement().replace("Subtotal", "Unknown\nSubtotal")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse(text)

    def test_idempotent_and_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assertEqual(ingest(statement("Other") + "\n" + statement(), base), ("2024-02", True))
            self.assertEqual(ingest(statement(), base), ("2024-02", False))
            before = (base / "months.json").read_bytes()
            with self.assertRaises(ValueError):
                ingest(statement().replace("4.00 ", "3.00 ").replace("5.00 ", "4.00 "), base)
            self.assertEqual((base / "months.json").read_bytes(), before)
            for path in (base / "months.json", base / "index.html"):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertNotIn("Cloud Server", path.read_text())

    def test_period_links(self):
        params = parse_qs(urlsplit(grafana("2024-02", "unfold-usage").replace("&amp;", "&")).query)
        self.assertEqual(set(params), {"from", "to", "timezone"})
        self.assertEqual(int(params["to"][0]) - int(params["from"][0]) + 1, 29 * 86400000)
