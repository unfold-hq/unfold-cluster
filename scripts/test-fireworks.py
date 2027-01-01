import io
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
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
    def test_rate_limit_and_timeout_retry_the_same_query(self):
        limited = HTTPError("", 429, "", {"Retry-After": "75"}, io.BytesIO())
        fetch = Mock()
        with patch("time.sleep") as wait:
            fetch.side_effect = [limited, TimeoutError(), page()]
            result = collect("example", "key_test", since, now, fetch)
        self.assertEqual(result[since][0], 1000000027)
        self.assertEqual([c.args[0] for c in wait.call_args_list], [75, 60])
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(fetch.call_args_list, [fetch.call_args_list[0]] * 3)

    def test_stop_after_three_attempts(self):
        fetch = Mock()
        with patch("time.sleep") as wait:
            fetch.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                collect("example", "key_test", since, now, fetch)
        self.assertEqual(wait.call_count, 2)
        self.assertEqual(fetch.call_count, 3)

    def test_long_retry_after_defers_to_next_run(self):
        fetch = Mock()
        with patch("time.sleep") as wait:
            fetch.side_effect = HTTPError("", 429, "", {"Retry-After": "600"}, io.BytesIO())
            with self.assertRaises(HTTPError):
                collect("example", "key_test", since, now, fetch)
        wait.assert_not_called()
        self.assertEqual(fetch.call_count, 1)

    def test_exact_key_and_partial_pages(self):
        requests = []

        def fetch(account, body):
            requests.append(body)
            return page(nextPageToken="more") if len(requests) == 1 else page(day="2026-12-04")

        result = collect("example", "key_test", since, now, fetch)
        self.assertEqual(requests[0]["filter"], {"apiKeyId": "key_test"})
        self.assertEqual(requests[0]["scope"], "ACCOUNT")
        self.assertEqual(requests[1]["pageToken"], "more")
        self.assertEqual(result[since], (1000000027, False, True))
        self.assertEqual(len(result), 2)

    def test_denied_account_restarts_with_same_key(self):
        requests = []

        def fetch(account, body):
            requests.append(body)
            if body["scope"] == "ACCOUNT":
                if "pageToken" not in body:
                    return page(nextPageToken="more")
                raise HTTPError("", 403, "denied", {}, io.BytesIO())
            return dict(evaluationTime="2026-12-04T10:00:00Z", attributionCompleteness="INCOMPLETE")

        rows = collect("example", "key_test", since, now, fetch)
        self.assertEqual([r["scope"] for r in requests], ["ACCOUNT", "ACCOUNT", "SELF"])
        self.assertTrue(all(r["filter"] == {"apiKeyId": "key_test"} for r in requests))
        self.assertNotIn("pageToken", requests[-1])
        self.assertEqual(rows[since], (0, False, False))

    def test_auth_failure_does_not_change_scope(self):
        def fetch(account, body):
            self.assertEqual(body["scope"], "ACCOUNT")
            raise HTTPError("", 401, "unauthorized", {}, io.BytesIO())

        with self.assertRaises(HTTPError):
            collect("example", "key_test", since, now, fetch)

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
