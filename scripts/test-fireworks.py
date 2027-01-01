import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kubernetes/apps/unfold-staging/litellm/app"))
from fireworks_cost import collect, nanodollars

now = datetime(2026, 12, 4, 10, tzinfo=timezone.utc)
since = now.date() - timedelta(days=1)


def page(key="key_test", day="2026-12-03", **kwargs):
    row = dict(dimensions=dict(apiKeyId=key, startTime=day + "T00:00:00Z"),
               subtotal=dict(currencyCode="USD", units="1", nanos=27))
    return dict(rows=[row], evaluationTime="2026-12-04T10:00:00Z", **kwargs)


class FireworksTests(unittest.TestCase):
    def test_exact_key_and_partial_pages(self):
        requests = []

        def fetch(account, body):
            requests.append(body)
            return page(nextPageToken="more") if len(requests) == 1 else page(day="2026-12-04")

        result = collect("example", "key_test", since, now, fetch)
        self.assertEqual(requests[0]["filter"], {"apiKeyId": "key_test"})
        self.assertEqual(requests[0]["scope"], "SELF")
        self.assertEqual(requests[1]["pageToken"], "more")
        self.assertEqual(result[since], (1000000027, False, True))
        self.assertEqual(len(result), 2)

    def test_coverage_and_windows(self):
        for status in ("COMPLETE", "INCOMPLETE"):
            def empty(account, body):
                return dict(evaluationTime="2026-12-04T10:00:00Z", attributionCompleteness=status)

            result = collect("example", "key_test", since - timedelta(days=90), now, empty)
            self.assertEqual(len(result), 62)
            self.assertEqual(result[since], (0, status == "COMPLETE", False))

    def test_rejects_misattribution(self):
        for response in [page(key="key_other"), page(day="2026-12-02"), page(nextPageToken="loop"), {}]:
            with self.assertRaises(ValueError):
                collect("example", "key_test", since, now, lambda a, b: response)
        for money in [dict(currencyCode="EUR"), dict(currencyCode="USD", nanos=10**9),
                      dict(currencyCode="USD", units="1", nanos=-1)]:
            with self.assertRaises(ValueError):
                nanodollars(money)


if __name__ == "__main__":
    unittest.main()
