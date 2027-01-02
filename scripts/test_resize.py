import hashlib
import unittest
from unittest.mock import patch
import resize

from resize import admin_inputs, check


class IndependentDelivery(unittest.TestCase):
    def test_refuse_vault_override_before_github_authentication(self):
        for addr in ("https://legacy.invalid", "http://openbao.openbao.svc.cluster.local:8200",
                     "https://openbao.openbao.svc.cluster.local:18200@other.invalid"):
            with patch.dict(resize.os.environ, {"OPENBAO_ADDR": addr}, clear=True), patch.object(resize, "request") as fetch:
                with self.assertRaises(ValueError):
                    resize.credentials("hub")
                fetch.assert_not_called()

    def test_only_the_independent_ca_is_trusted(self):
        for port in (8200, 18200):
            base = f"https://openbao.openbao.svc.cluster.local:{port}"
            ctx = resize.vault_context(base)
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(len(ctx.get_ca_certs(binary_form=True)), 1)
            self.assertEqual(hashlib.sha256(ctx.get_ca_certs(binary_form=True)[0]).hexdigest(),
                             "b9aa139cc723f9516425810fb80c3afecb02c0fe504bc80877edb9fd6bcb2e7d")

    def test_exclusive_hub_claims_and_paths(self):
        directory = resize.Path(__file__).resolve().parents[1] / "kubernetes/platform/openbao/delivery"
        role = resize.json.loads((directory / "hub.json").read_text())
        self.assertEqual(role["bound_claims"], dict(repository_id="1424322320", repository_owner_id="355276777",
                         repository="unfold-hq/unfold-cluster", ref="refs/heads/main", actor_id="3602480",
                         workflow_ref="unfold-hq/unfold-cluster/.github/workflows/hub.yml@refs/heads/main",
                         environment="infra-hub", event_name="workflow_dispatch", runner_environment="self-hosted",
                         run_attempt="1"))
        self.assertEqual(role["bound_audiences"], ["unfold-hub"])
        self.assertEqual(role["token_policies"], ["unfold-hub"])
        self.assertTrue(role["token_no_default_policy"])
        self.assertEqual(role["token_explicit_max_ttl"], "90s")
        self.assertEqual(role["token_num_uses"], 4)
        paths = ["hetzner/unfold-tofu", "unfold-cluster/tofu-state", "unfold-cluster/disk-kms", "unfold-cluster/vars"]
        self.assertEqual((directory / "hub.hcl").read_text(),
                         "".join('path "secret/data/' + path + '" {\n  capabilities = ["read"]\n}\n' for path in paths))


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

    def test_vip_observation_only(self):
        old = dict(network=[dict(ip="stable", alias_ips=[])])
        new = dict(network=[dict(ip="stable", alias_ips=["10.64.0.10"])])
        self.plan["resource_drift"] = [dict(address=self.plan["resource_changes"][0]["address"], change=dict(before=old, after=new, actions=["update"]))]
        check(self.plan, self.node)
        new["network"][0]["ip"] = "changed"
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_planned_network_change(self):
        self.after["network"] = [dict(alias_ips=["10.64.0.10"])]
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_unknown(self):
        self.change["after_unknown"] = {"network": [{"ip": False}]}
        check(self.plan, self.node)
        self.change["after_unknown"]["network"][0]["ip"] = True
        self.assertRaises(ValueError, check, self.plan, self.node)

    def test_admin_inputs(self):
        rules = [dict(direction="in", protocol="tcp", port=p, source_ips=["192.0.2.1/32"]) for p in ("50000", "6443")]
        state = dict(values=dict(root_module=dict(resources=[
            dict(address="hcloud_firewall.nodes", values=dict(rule=rules)),
            dict(address="hcloud_ssh_key.admin", values=dict(public_key="fixture"))])))
        self.assertEqual(admin_inputs(state)["TF_VAR_admin_ssh_public_key"], "fixture")
        self.assertEqual(admin_inputs(state)["TF_VAR_enable_direct_tailnet_ingress"], "false")
        rules.append(dict(direction="in", protocol="udp", port="41641"))
        self.assertEqual(admin_inputs(state)["TF_VAR_enable_direct_tailnet_ingress"], "true")
        rules[0]["source_ips"] = []
        self.assertRaises(ValueError, admin_inputs, state)


class Recovery(unittest.TestCase):
    def test_reboot_only_failed_original_boot(self):
        boot = "34cc020e-231b-49f1-8d90-3eef02266427"
        with patch.object(resize, "check_survivors") as survivors, patch.object(resize, "talos") as cli, patch.object(resize, "machine_body", return_value="version: v1alpha1"):
            for identity, service in [("changed", "Waiting Fail"), (boot, "Running OK")]:
                cli.side_effect = [identity, "etcd " + service]
                with self.assertRaises(ValueError):
                    resize.reboot_cp3(None)
            cli.side_effect = [boot, "etcd Waiting Fail", ""]
            resize.reboot_cp3(None)
            survivors.assert_called_with(None)
            cli.assert_called_with(None, 3, "reboot", "--wait=false")

    def invoke(self, survivor, target):
        def fake(config, index, *args):
            if args == ("etcd", "members"):
                return "header" + "".join(f"\nnode id unfold-cp-{i}" for i in (1, 2, 3))
            if args == ("containers",):
                return "node system etcd image 123 RUNNING"
            if args == ("service",):
                return survivor if index != 3 else target
            if "restart" in args:
                self.requests.append((index, args))

        self.requests = []
        with patch("resize.talos", fake), patch("resize.time.sleep"):
            resize.restart_cp3(None)

    def test_only_cp3_once(self):
        self.invoke("etcd Running OK", "etcd Running Fail")
        self.assertEqual(self.requests, [(3, ("restart", "--namespace", "system", "etcd"))])

    def test_refuse_unhealthy_survivor(self):
        self.assertRaises(ValueError, self.invoke, "etcd Running Fail", "etcd Running Fail")
        self.assertFalse(self.requests)

    def test_refuse_healthy_target(self):
        self.assertRaises(ValueError, self.invoke, "etcd Running OK", "etcd Running OK")
        self.assertFalse(self.requests)

    def test_waiting_process_is_not_restarted(self):
        self.assertRaises(ValueError, self.invoke, "etcd Running OK", "etcd Waiting Fail")
        self.assertFalse(self.requests)


class Listener(unittest.TestCase):
    body = """version: v1alpha1
cluster:
    etcd:
        extraArgs:
            listen-metrics-urls: http://0.0.0.0:2383
            other: retained
---
kind: HostnameConfig
hostname: example
"""

    def test_only_listener_removed(self):
        self.assertEqual(resize.remove_listener(self.body), self.body.replace("            listen-metrics-urls: http://0.0.0.0:2383\n", ""))

    def test_refuse_other_locations_and_values(self):
        for body in (self.body * 2, self.body.replace("2383", "9000"), self.body.replace("etcd:", "other:")):
            self.assertRaises(ValueError, resize.remove_listener, body)

    def test_survivors_exclude_target(self):
        for target in (1, 2, 3):
            with patch("resize.talos") as command:
                command.side_effect = lambda config, index, *args: "header\nnode id unfold-cp-1\nnode id unfold-cp-2\nnode id unfold-cp-3" if args == ("etcd", "members") else "etcd Running OK"
                resize.check_survivors(None, target)
                self.assertEqual({call.args[1] for call in command.call_args_list}, {1, 2, 3} - {target})
