import unittest
from unittest.mock import patch

import reconcile as r


class Governance(unittest.TestCase):
    def test_cluster_checks_run_on_both_events(self):
        names = set()
        for file in (r.ROOT.parent / ".github/workflows").glob("*.yml"):
            names.update(r.checks(file.read_text()))
        required = r.parameters(r.TEMPLATE, "required_status_checks")
        self.assertEqual(names - {"reconcile"}, {c["context"] for c in required["required_status_checks"]})
        self.assertFalse(required["strict_required_status_checks_policy"])
        self.assertTrue(r.parameters(r.TEMPLATE, "pull_request")["required_review_thread_resolution"])

    def test_missing_or_filtered_triggers(self):
        for events in ["pull_request: {}", "merge_group: {}", "pull_request: {paths: [src/**]}, merge_group: {}"]:
            self.assertFalse(r.checks(f"on: {{{events}}}\njobs: {{gate: {{}}}}"))

    @patch("reconcile.api")
    def test_discovery_and_second_pass(self, api):
        repo = {"name": "new", "default_branch": "trunk", "allow_merge_commit": True,
                "allow_auto_merge": False}
        with patch("reconcile.ready", return_value=True):
            api.side_effect = [[], {"protected": False}, repo]
            create, enable = r.plan(repo)
            self.assertEqual(create[1], "POST")
            self.assertEqual(enable[2], {"allow_auto_merge": True})
            policy = create[2]
            self.assertEqual(policy["bypass_actors"], [])
            self.assertEqual(policy["conditions"]["ref_name"]["include"], ["refs/heads/trunk"])
            self.assertEqual(r.parameters(policy, "merge_queue")["grouping_strategy"], "ALLGREEN")
            api.side_effect = [[{"name": policy["name"], "id": 42}], policy, repo | {"allow_auto_merge": True}]
            self.assertEqual(r.plan(repo), [])

    @patch("reconcile.api", return_value=[{"name": "Other"}])
    def test_does_not_replace_unknown_rules(self, api):
        with self.assertRaises(ValueError):
            r.plan({"name": "new", "default_branch": "trunk"})

    @patch("reconcile.api")
    @patch("reconcile.plan", return_value=[("endpoint", "PUT", {})])
    @patch("reconcile.pages")
    def test_preview_never_writes(self, pages, plan, api):
        pages.return_value = [dict(name=name, archived=False, private=False, fork=name == "unfold-client")
                              for name in r.CONFIG["repositories"]]
        with patch.dict(r.CONFIG, apply=False):
            r.main()
        api.assert_not_called()
        self.assertEqual(plan.call_count, 3)

    @patch("reconcile.pages")
    @patch("reconcile.plan")
    @patch("reconcile.api")
    def test_apply_verifies_each_change(self, api, plan, pages):
        pages.return_value = [dict(name="new", archived=False, private=False, fork=False)]
        change = ("endpoint", "POST", {})
        plan.side_effect = [[change], []]
        with patch.dict(r.CONFIG, apply=True, repositories={}):
            r.main()
        api.assert_called_once_with(*change)
        self.assertEqual(plan.call_count, 2)

    @patch("reconcile.ready", return_value=False)
    def test_missing_ci_blocks_existing_repository(self, ready):
        with self.assertRaisesRegex(ValueError, "missing unfiltered"):
            r.plan({"name": "unfold", "default_branch": "development"})
