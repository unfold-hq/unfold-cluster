import unittest

from check_ci_resize import check


def candidate():
    before = dict(id="123", name="unfold-ci-1", location="nbg1", labels={"pool": "ci"},
                  server_type="cpx42", keep_disk=False, delete_protection=True, rebuild_protection=True)
    change = dict(actions=["update"], before=before, after=dict(before, server_type="cx53", keep_disk=True))
    return dict(resource_changes=[dict(address='hcloud_server.worker["unfold-ci-1"]', mode="managed", change=change)])


class ResizeTests(unittest.TestCase):
    def test_isolated_update(self):
        check(candidate())

    def test_rejects_unsafe_plans(self):
        for mutate in [
            lambda p, r, c: p.update(resource_drift=[r]),
            lambda p, r, c: p.update(deferred_changes=[r]),
            lambda p, r, c: p.update(complete=False),
            lambda p, r, c: p.update(errored=True),
            lambda p, r, c: p["resource_changes"].append(dict(r, address="other")),
            lambda p, r, c: r.update(previous_address="other"),
            lambda p, r, c: r.update(address="other"),
            lambda p, r, c: c.update(importing={"id": "123"}),
            lambda p, r, c: c.update(actions=["delete", "create"]),
            lambda p, r, c: c.update(after_unknown={"network": [{"ip": True}]}),
            lambda p, r, c: c["after"].update(keep_disk=False),
            lambda p, r, c: c["after"].update(id="456"),
            lambda p, r, c: c["after"].update(server_type="cx33"),
            lambda p, r, c: c["before"].update(server_type="cx23"),
            lambda p, r, c: c["before"]["labels"].update(pool="unfold"),
            lambda p, r, c: [v.update(delete_protection=False) for v in (c["before"], c["after"])],
        ]:
            plan = candidate()
            resource = plan["resource_changes"][0]
            mutate(plan, resource, resource["change"])
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                check(plan)
