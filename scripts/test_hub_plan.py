import unittest
from hub_plan import check, prices, stock_status, SERVER


class Guard(unittest.TestCase):
    def setUp(self):
        node = dict(name="unfold-app-2", server_type="cpx32", location="fsn1", image="1234",
                    labels=dict(pool="unfold", role="worker", cluster="unfold-main"),
                    network=[dict(ip="10.64.0.22", network_id=7)], firewall_ids=[8],
                    public_net=[dict(ipv4_enabled=True, ipv6_enabled=True)],
                    delete_protection=True, rebuild_protection=True)
        self.node = node
        self.changes = [dict(mode="managed", address=a, change=dict(actions=["create"], before=None, after={}))
                        for a in [SERVER]]
        self.changes[0]["change"]["after"] = node
        self.plan = dict(resource_changes=self.changes)

    def test_only_second_hub(self):
        check(self.plan, 7, 8)

    def test_reject_other_changes(self):
        for addr in ['hcloud_server.worker["unfold-app-1"]', "hcloud_firewall.nodes", "hcloud_network.cluster"]:
            self.changes[0]["address"] = addr
            with self.assertRaises(ValueError):
                check(self.plan, 7, 8)

    def test_reject_bootstrap_and_firewall(self):
        for addr, action in [('talos_machine_configuration_apply.worker["unfold-app-2"]', "create"),
                             ("hcloud_firewall.disk_kms", "update")]:
            extra = dict(mode="managed", address=addr, change=dict(actions=[action], before=None))
            with self.assertRaises(ValueError):
                check(dict(resource_changes=self.changes + [extra]), 7, 8)

    def test_available_only_in_requested_location(self):
        location = dict(name="fsn1", available=True, deprecation=None)
        for changes, expected in [({}, True), (dict(available=False), False), (dict(name="nbg1"), False),
                                  (dict(deprecation={"announced": "today"}), False)]:
            self.assertEqual(stock_status([dict(name="cx33", locations=[dict(location, **changes)])], "cx33") == "available", expected)

    def test_reject_replacement(self):
        self.changes[0]["change"]["actions"] = ["delete", "create"]
        with self.assertRaises(ValueError):
            check(self.plan, 7, 8)

    def test_reject_drift(self):
        self.plan["resource_drift"] = [dict(address="other")]
        with self.assertRaises(ValueError):
            check(self.plan, 7, 8)

    def test_reject_wrong_server(self):
        for name, value in dict(location="nbg1", server_type="cx33", delete_protection=False,
                                image="placeholder", firewall_ids=[9], network=[dict(ip="10.64.0.23", network_id=7)]).items():
            before = self.node[name]
            self.node[name] = value
            with self.assertRaises(ValueError):
                check(self.plan, 7, 8)
            self.node[name] = before

    def test_report_stock_separately_from_deprecation(self):
        for changes, expected in [({}, "unavailable"), (dict(available=None), "unknown"),
                                  (dict(deprecation={"announced": "today"}), "deprecated"),
                                  (dict(name="nbg1"), "not listed"), (dict(available=True), "available")]:
            location = dict(dict(name="fsn1", available=False), **changes)
            types = [dict(name="cx33", locations=[location])]
            self.assertEqual(stock_status(types, "cx33"), expected)
            self.assertEqual(stock_status(types, "cpx32"), "not listed")

    def test_order_gate(self):
        from decimal import Decimal
        from hub_plan import APPROVED, order_allowed
        price = Decimal("35.99")
        self.assertFalse(order_allowed("", APPROVED, price))
        self.assertTrue(order_allowed(APPROVED, APPROVED, price))
        for args in [(APPROVED, "0" * 64, price), ("0" * 64, "0" * 64, price),
                     ("yes", APPROVED, price), (APPROVED, APPROVED, Decimal("36.00"))]:
            with self.assertRaises(ValueError):
                order_allowed(*args)

    def test_inventory_cost_by_location(self):
        from hub_plan import inventory_cost
        data = dict(currency="EUR",
                    server_types=[dict(name="cpx42", prices=[dict(location="nbg1", price_monthly=dict(net="69.49"))])],
                    primary_ips=[dict(type="ipv4", prices=[dict(location="nbg1", price_monthly=dict(net="0.50"))])],
                    volume=dict(price_per_gb_month=dict(net="0.0572")))
        server = dict(location=dict(name="nbg1"), server_type=dict(name="cpx42"), public_net=dict(ipv4=dict(id=1)))
        self.assertEqual(tuple(map(str, inventory_cost(data, [server], [dict(size=11)]))), ("69.99", "11", "0.6292"))

    def test_price_includes_ipv4(self):
        def price(name, amount):
            return dict(name=name, type=name, prices=[dict(location="fsn1", price_monthly=dict(net=amount))])
        data = dict(currency="EUR", server_types=[price("cx33", "10.00"), price("cpx32", "12.00")],
                    primary_ips=[price("ipv4", "0.50")])
        self.assertEqual(str(prices(data)), "10.50")
        self.assertEqual(str(prices(data, "cpx32")), "12.50")
