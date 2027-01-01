import unittest

from resize import check


class Guard(unittest.TestCase):
    def setUp(self):
        self.node = "unfold-cp-3"
        self.before = dict(name=self.node, server_type="cx23", keep_disk=False)
        self.after = dict(self.before, server_type="cpx32", keep_disk=True)
        self.change = dict(actions=["update"], before=self.before, after=self.after)
        resource = dict(address=f'hcloud_server.control_plane["{self.node}"]', mode="managed", change=self.change)
        self.plan = dict(resource_changes=[resource])

    def test_single(self):
        check(self.plan, self.node)

    def test_wrong_node(self):
        self.assertRaises(ValueError, check, self.plan, "unfold-cp-1")

    def test_second(self):
        self.plan["resource_changes"] *= 2
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_disk(self):
        self.after["keep_disk"] = False
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_extra(self):
        self.after["image"] = "replacement"
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_replace(self):
        self.change["actions"] = ["delete", "create"]
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_drift(self):
        self.plan["resource_drift"] = [{}]
        self.assertRaises(ValueError, check, self.plan, self.node)
