import copy
import unittest

from unittest.mock import Mock
from personal_host_controller import run

from personal_host import reconcile, identity


class PersonalHostTest(unittest.TestCase):
    def setUp(self):
        self.spec = dict(owner="one", project="p", image="registry.example/companion:1@sha256:" + "a"*64,
                         idleSeconds=900, storageGiB=10, cpu=1, memoryGiB=2, storageCentsPerMonth=40)
        self.wake = dict(action="wake", operation="first", generation=0, approved=True)

    def plan(self, action, current=None, activity=None, who="one"):
        return reconcile(self.spec, who, action, current, activity, 2000)

    def test_isolation_and_duplicate_starts(self):
        first = self.plan(self.wake)
        other = self.plan(self.wake)
        self.assertEqual(first, other)
        resources = {o["kind"]: o for o in first["create"]}
        self.assertEqual(len(resources), len(first["create"]))
        self.assertNotEqual(identity(self.spec), identity(dict(self.spec, owner="two")))
        self.assertNotEqual(identity(self.spec), identity(dict(self.spec, project="other")))
        pod = resources["StatefulSet"]["spec"]["template"]["spec"]
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual(pod["runtimeClassName"], "gvisor-runs")
        self.assertEqual(resources["ResourceQuota"]["spec"]["hard"]["pods"], "1")
        self.assertEqual(resources["Service"]["spec"]["type"], "ClusterIP")
        self.assertEqual(resources["NetworkPolicy"]["spec"]["egress"], [])
        self.assertEqual(resources["PersistentVolumeClaim"]["spec"]["resources"]["requests"]["storage"], "10Gi")
        self.assertFalse(self.plan(self.wake, resources["StatefulSet"])["patch"])
        self.assertRaises(PermissionError, self.plan, self.wake, who="two")
        self.assertRaises(ValueError, self.plan, dict(self.wake, approved=False))

    def test_sleep_requires_fresh_drained_host_and_no_work(self):
        current = self.plan(self.wake)["create"][-1]
        current["metadata"]["resourceVersion"] = "94"
        action = dict(action="idle", operation="sleep", generation=1)
        activity = dict(host=identity(self.spec), generation=1, observed=1998, lastInteraction=900,
                        calls=0, transfers=0, writes=0, connections=0, drained=True)
        for override in [dict(calls=1), dict(transfers=1), dict(writes=1), dict(connections=1),
                         dict(drained=False), dict(observed=1900), dict(generation=0),
                         dict(lastInteraction=1900), dict(host="another")]:
            self.assertFalse(self.plan(action, current, activity | override)["patch"])
        self.assertFalse(self.plan(action, current)["patch"])
        sleep = self.plan(action, current, activity)
        self.assertEqual(sleep["patch"][0], dict(op="test", path="/metadata/resourceVersion", value="94"))
        self.assertEqual(sleep["patch"][-1]["value"], 0)
        self.assertEqual(sleep["usage"]["storageCentsPerMonth"], 400)
        self.assertEqual(sleep["usage"]["cpu"], 0)
        self.assertFalse(sleep["create"])
        asleep = copy.deepcopy(current)
        asleep["spec"]["replicas"] = 0
        asleep["metadata"]["annotations"] = sleep["patch"][1]["value"]
        self.assertFalse(self.plan(dict(action="status"), asleep)["patch"])
        self.assertRaises(ValueError, self.plan, self.wake, asleep)
        wake = self.plan(dict(self.wake, operation="wake-again", generation=2), asleep)
        self.assertEqual(wake["patch"][-1]["value"], 1)
        self.assertFalse(wake["create"])

    def test_simultaneous_starts_only_one_claim(self):
        cluster = Mock()
        stored = {}
        reads = [None, None]
        cluster.get.side_effect = lambda name: reads.pop() if reads else stored.get("StatefulSet")

        def create(resource):
            kind = resource["kind"]
            if not stored and reads:
                run(cluster, self.spec, "one", self.wake)
            if kind in stored:
                raise RuntimeError("AlreadyExists")
            stored[kind] = resource

        cluster.create.side_effect = create
        result = run(cluster, self.spec, "one", self.wake)
        self.assertEqual(result["requestedReplicas"], 1)
        self.assertEqual(result["readyReplicas"], 0)
        self.assertEqual(cluster.create.call_count, 7)
        self.assertEqual(len(stored), 6)
        self.assertEqual(result["usage"]["storageGiB"], 10)
        cluster.patch.assert_not_called()

    def test_partial_bootstrap_and_lost_scale_race_stop(self):
        cluster = Mock()
        cluster.get.return_value = None
        cluster.create.side_effect = RuntimeError("AlreadyExists")
        run(cluster, self.spec, "one", dict(action="status"))
        cluster.create.assert_not_called()
        self.assertRaises(RuntimeError, run, cluster, self.spec, "one", self.wake)
        self.assertEqual(cluster.create.call_count, 1)
        current = self.plan(self.wake)["create"][-1]
        current["metadata"]["resourceVersion"] = "94"
        cluster.get.return_value = current
        cluster.patch.side_effect = RuntimeError("Conflict")
        activity = dict(host=identity(self.spec), generation=1, observed=1998, lastInteraction=900,
                        calls=0, transfers=0, writes=0, connections=0, drained=True)
        self.assertRaises(RuntimeError, run, cluster, self.spec, "one",
                          dict(action="idle", operation="sleep", generation=1), activity, 2000)
        cluster.patch.assert_called_once()
        self.assertEqual(current["spec"]["replicas"], 1)

    def test_foreign_resource_and_excess_cost_are_rejected(self):
        current = self.plan(self.wake)["create"][-1]
        current["metadata"]["namespace"] = "foreign"
        self.assertRaises(ValueError, self.plan, self.wake, current)
        for name, value in [("cpu", 20), ("image", "latest"), ("storageGiB", 300), ("memoryGiB", -1)]:
            old = self.spec[name]
            self.spec[name] = value
            self.assertRaises(ValueError, self.plan, self.wake)
            self.spec[name] = old


if __name__ == "__main__":
    unittest.main()
