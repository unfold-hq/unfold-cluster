import unittest
from unittest.mock import patch

from production_edge import REVIEWED, approved, deliver
from production_edge import ACCESS, DNS, HOST, ORIGIN, POLICY, RANDOM, ROUTE, TUNNEL, check, inventory


class ProductionEdge(unittest.TestCase):
    def setUp(self):
        self.mailbox = "owner@example.org"
        self.data = {
            RANDOM: {"length": 32},
            TUNNEL: {"account_id": "a", "name": "unfold-production"},
            POLICY: {"account_id": "a", "decision": "allow", "include": [{"email": {"email": self.mailbox}}]},
            ROUTE: {"account_id": "a", "config": {"ingress": [
                {"hostname": HOST, "service": ORIGIN}, {"service": "http_status:404"}]}},
            DNS: {"name": HOST, "zone_id": "z", "type": "CNAME", "proxied": True},
            ACCESS: {"account_id": "a", "type": "self_hosted", "domain": HOST, "allowed_idps": ["pin"],
                     "destinations": [{"type": "public", "uri": HOST}], "policies": [{}]},
        }
        self.plan = {"resource_changes": [{"address": k, "change": {"actions": ["create"], "after": v}}
                                         for k, v in self.data.items()]}

    def validate(self):
        return check(self.plan, "a", "z", self.mailbox, "pin")

    def test_exact_plan(self):
        self.assertEqual(len(self.validate()), 64)

    def test_extra_change(self):
        self.plan["resource_changes"].append({"address": "other"})
        with self.assertRaises(ValueError):
            self.validate()

    def test_no_replace(self):
        self.plan["resource_changes"][0]["change"]["actions"] = ["delete", "create"]
        with self.assertRaises(ValueError):
            self.validate()

    def test_wrong_owner(self):
        self.mailbox = "different@example.org"
        with self.assertRaises(ValueError):
            self.validate()

    def test_bypass(self):
        self.data[POLICY]["decision"] = "bypass"
        with self.assertRaises(ValueError):
            self.validate()

    def test_staging(self):
        self.data[ROUTE]["config"]["ingress"][0]["service"] = ORIGIN.replace("production", "staging")
        with self.assertRaises(ValueError):
            self.validate()

    def test_unproxied(self):
        self.data[DNS]["proxied"] = False
        with self.assertRaises(ValueError):
            self.validate()

    @patch("production_edge.request")
    def test_existing_route(self, get):
        get.side_effect = [{"success": True, "result": value} for value in [
            {"name": "unfoldhq.dev", "account": {"id": "a"}}, [], [], [{"domain": HOST + "/api"}]]]
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            inventory("a", "z", "mock")

    def test_digest_required(self):
        self.assertFalse(approved("", REVIEWED))
        self.assertTrue(approved(REVIEWED, REVIEWED))
        for supplied, actual in (("x", REVIEWED), (REVIEWED, "x"), ("x", "x")):
            with self.assertRaises(ValueError):
                approved(supplied, actual)

    @patch("production_edge.request")
    @patch("production_edge.login")
    def test_initial_version_only(self, login, post):
        post.return_value = {"data": {"version": 1}}
        deliver("fixture", ("url", "token"))
        login.assert_called_once_with("connector", ("url", "token"))
        self.assertEqual(post.call_args.args[2], {"options": {"cas": 0}, "data": {"token": "fixture"}})
        self.assertTrue(post.call_args.args[0].endswith("/secret/data/unfold-production-edge/connector"))
        post.return_value = {"data": {"version": 2}}
        with self.assertRaises(ValueError):
            deliver("fixture", ("url", "token"))
