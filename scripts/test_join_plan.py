import copy
import unittest

from join_plan import FIREWALL, MACHINE, REINSTALL, TAILNET, check, encrypted_nodes


class JoinPlan(unittest.TestCase):
    def setUp(self):
        self.ip = "192.0.2.4"
        self.rule = dict(direction="in", protocol="tcp", port="4050", source_ips=["192.0.2.3/32"])
        self.before = dict(name="unfold-disk-kms", rule=[self.rule])
        new = dict(self.rule, source_ips=["192.0.2.4/32", "192.0.2.3/32"])
        self.delta = dict(actions=["update"], before=self.before, after=dict(self.before, rule=[new]))
        self.changes = [dict(address=FIREWALL, mode="managed", change=self.delta)]
        for addr, fields in [(REINSTALL, dict(triggers_replace=[True])), (TAILNET, {}),
                             (MACHINE, dict(endpoint=self.ip, node=self.ip))]:
            self.changes.append(dict(address=addr, mode="managed",
                                     change=dict(actions=["create"], before=None, after=fields)))
        self.plan = dict(resource_changes=self.changes)

    def test_exact_connection(self):
        check(self.plan, self.ip)

    def test_firewall_scope(self):
        for fields in [dict(port="22"), dict(direction="out"), dict(protocol="udp"),
                       dict(source_ips=["0.0.0.0/0"]), dict(source_ips=["192.0.2.4/32"])]:
            plan = copy.deepcopy(self.plan)
            plan["resource_changes"][0]["change"]["after"]["rule"][0].update(fields)
            with self.assertRaises(ValueError):
                check(plan, self.ip)
        self.delta["after_unknown"] = {"rule": True}
        with self.assertRaises(ValueError):
            check(self.plan, self.ip)

    def test_reject_other_actions(self):
        for change in [dict(actions=["delete", "create"]), dict(after=dict(triggers_replace=[False])),
                       dict(importing={"id": "1"})]:
            plan = copy.deepcopy(self.plan)
            plan["resource_changes"][1]["change"].update(change)
            with self.assertRaises(ValueError):
                check(plan, self.ip)
        for plan in [dict(self.plan, resource_drift=[dict(address="other")]),
                     dict(resource_changes=self.changes[:-1]), dict(resource_changes=self.changes * 2)]:
            with self.assertRaises(ValueError):
                check(plan, self.ip)
        self.changes[-1]["change"]["after"]["node"] = "192.0.2.3"
        with self.assertRaises(ValueError):
            check(self.plan, self.ip)

    def test_existing_encryption_is_preserved(self):
        resources = {'terraform_data.disk_encryption_reinstall["unfold-app-1"]': dict(triggers_replace=[True]),
                     'terraform_data.disk_encryption_reinstall["unfold-ci-1"]': dict(triggers_replace=[False])}
        self.assertEqual(encrypted_nodes(resources), ["unfold-app-1", "unfold-app-2"])
        resources[REINSTALL] = dict(triggers_replace=[False])
        with self.assertRaises(ValueError):
            encrypted_nodes(resources)
