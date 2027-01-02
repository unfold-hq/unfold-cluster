import copy
import unittest

from join_plan import FIREWALL, MACHINE, NODES, REINSTALL, TAILNET, approved, check, encrypted_nodes, node_servers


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
        self.tracked = {1, 2}

    def membership(self, old, new, **fields):
        def side(servers):
            return dict(id="7", name="unfold-nodes", rule=[self.rule],
                        apply_to=[dict(label_selector="", server=s) for s in servers])
        return dict(address=NODES, change=dict(actions=["update"], before=side(old), after=dict(side(new), **fields)))

    def test_exact_connection(self):
        check(self.plan, self.ip, self.tracked)

    def test_firewall_scope(self):
        for fields in [dict(port="22"), dict(direction="out"), dict(protocol="udp"),
                       dict(source_ips=["0.0.0.0/0"]), dict(source_ips=["192.0.2.4/32"])]:
            plan = copy.deepcopy(self.plan)
            plan["resource_changes"][0]["change"]["after"]["rule"][0].update(fields)
            with self.assertRaises(ValueError):
                check(plan, self.ip, self.tracked)
        self.delta["after_unknown"] = {"rule": True}
        with self.assertRaises(ValueError):
            check(self.plan, self.ip, self.tracked)

    def test_reject_other_actions(self):
        for change in [dict(actions=["delete", "create"]), dict(after=dict(triggers_replace=[False])),
                       dict(importing={"id": "1"})]:
            plan = copy.deepcopy(self.plan)
            plan["resource_changes"][1]["change"].update(change)
            with self.assertRaises(ValueError):
                check(plan, self.ip, self.tracked)
        for plan in [dict(self.plan, resource_drift=[dict(address="other", change=dict(actions=["update"], before={}, after={}))]),
                     dict(resource_changes=self.changes[:-1]), dict(resource_changes=self.changes * 2)]:
            with self.assertRaises(ValueError):
                check(plan, self.ip, self.tracked)
        self.changes[-1]["change"]["after"]["node"] = "192.0.2.3"
        with self.assertRaises(ValueError):
            check(self.plan, self.ip, self.tracked)

    def test_only_the_approved_digest_connects(self):
        digest = "a" * 64
        self.assertFalse(approved("", digest))
        self.assertTrue(approved(digest, digest))
        for other in ("b" * 64, digest[:-1], digest.upper(), " "):
            with self.assertRaises(ValueError):
                approved(other, digest)

    def test_existing_encryption_is_preserved(self):
        resources = {'terraform_data.disk_encryption_reinstall["unfold-app-1"]': dict(triggers_replace=[True]),
                     'terraform_data.disk_encryption_reinstall["unfold-ci-1"]': dict(triggers_replace=[False])}
        self.assertEqual(encrypted_nodes(resources), ["unfold-app-1", "unfold-app-2"])
        resources[REINSTALL] = dict(triggers_replace=[False])
        with self.assertRaises(ValueError):
            encrypted_nodes(resources)

    def test_ordered_server_joined_the_nodes_firewall(self):
        for old, new in [([1], [1, 2]), ([1, 9], [1, 2]), ([1], [1, 2, 9])]:
            check(dict(self.plan, resource_drift=[self.membership(old, new)]), self.ip, self.tracked)

    def test_reject_other_nodes_firewall_drift(self):
        selector = [dict(label_selector="role=worker", server=0)]
        for entry in [self.membership([1, 2], [1]), self.membership([1], [1, 2], rule=[]),
                      self.membership([1], [1, 2], name="other"),
                      self.membership([1], [], apply_to=self.membership([], [1, 2])["change"]["after"]["apply_to"] + selector),
                      dict(self.membership([1], [1, 2]), address=FIREWALL),
                      dict(address=NODES, change=dict(actions=["delete"], before={}, after=None))]:
            with self.assertRaises(ValueError):
                check(dict(self.plan, resource_drift=[entry]), self.ip, self.tracked)
        with self.assertRaises(ValueError):
            check(dict(self.plan, resource_drift=[self.membership([1], [1, 2])]), self.ip, set())

    def test_tracked_servers_come_from_state(self):
        resources = {NODES: dict(id="7"), 'hcloud_server.control_plane["unfold-cp-1"]': dict(id="1", firewall_ids=[7]),
                     'hcloud_server.worker["unfold-app-2"]': dict(id="2", firewall_ids=[7]),
                     "hcloud_server.headscale": dict(id="3", firewall_ids=[8])}
        self.assertEqual(node_servers(resources), {1, 2})
