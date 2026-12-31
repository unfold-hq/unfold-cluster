"""Exercise the recovery gate without a Kubernetes connection."""
import subprocess
import unittest
from unittest.mock import patch

from check_openbao_recovery import check


class Recovery(unittest.TestCase):
    def setUp(self):
        self.items = {
            "kustomizations.kustomize.toolkit.fluxcd.io": "openbao|true\nopenbao-bootstrap|true\n",
            "helmreleases.helm.toolkit.fluxcd.io": "openbao|true\n",
            "statefulsets.apps": "openbao|0\n",
            "pods": "",
            "externalsecrets.external-secrets.io": "",
            "passwords.generators.external-secrets.io": "",
            "persistentvolumeclaims": "openbao-data|Bound|openbao-luks|recovered-pv|new-uid|\n",
            "persistentvolumes": (
                "recovered-pv|Bound|openbao-luks|Retain|csi.hetzner.cloud|5863|openbao|"
                "openbao-volume-key|openbao|openbao-data|new-uid|\n"
            ),
            "volumeattachments.storage.k8s.io": "unrelated-pv\n",
        }

    def get(self, command, **kwargs):
        self.assertEqual(command[:5], ["kubectl", "--context", "recovery", "--request-timeout=15s", "get"])
        self.assertIn(command[5], self.items)
        self.assertTrue(command[-1].startswith("jsonpath="))
        rows = self.items[command[5]]
        if "--field-selector" in command:
            selector = command[command.index("--field-selector") + 1]
            self.assertTrue(selector.startswith("metadata.name="))
            name = selector.split("=", 1)[1]
            return "".join(line for line in rows.splitlines(keepends=True) if line.split("|")[0] == name)
        return rows

    def verify(self):
        with patch("subprocess.check_output", side_effect=self.get) as read:
            check("recovery", "5863")
            self.assertEqual({call.args[0][5] for call in read.call_args_list}, set(self.items))

    def test_only_read_the_known_resources_and_accept_rebound_disk(self):
        self.verify()

    def test_refuse_another_pv_for_the_recorded_disk_even_if_detached(self):
        self.items["persistentvolumes"] += (
            "old-pv|Released|openbao-luks|Retain|csi.hetzner.cloud|5863|openbao|"
            "openbao-volume-key|openbao|openbao-data|old-uid|\n"
        )
        for attachment in ("old-pv\n", ""):
            with self.subTest(attachment=attachment):
                self.items["volumeattachments.storage.k8s.io"] = attachment
                with self.assertRaises(RuntimeError):
                    self.verify()

    def test_ignore_unrelated_disks_and_other_drivers_with_the_same_handle(self):
        self.items["persistentvolumes"] += (
            "unrelated-pv|Bound|other|Retain|csi.hetzner.cloud|5864||||||\n"
            "other-driver|Bound|other|Retain|other.example.org|5863||||||\n"
            "non-csi|Bound|other|Retain||||||||\n"
        )
        self.verify()

    def test_stop_on_automation_mount_or_wrong_binding(self):
        for kind, value in [
            ("kustomizations.kustomize.toolkit.fluxcd.io", "openbao-volume-key|true"),
            ("kustomizations.kustomize.toolkit.fluxcd.io", "openbao|false"),
            ("kustomizations.kustomize.toolkit.fluxcd.io", "openbao-bootstrap|false"),
            ("helmreleases.helm.toolkit.fluxcd.io", "openbao|false"),
            ("statefulsets.apps", "openbao|1"),
            ("pods", "mount"),
            ("externalsecrets.external-secrets.io", "openbao-volume-key"),
            ("passwords.generators.external-secrets.io", "openbao-volume-key"),
            ("volumeattachments.storage.k8s.io", "recovered-pv"),
            ("persistentvolumeclaims", ""),
            ("persistentvolumeclaims", self.items["persistentvolumeclaims"].replace("Bound", "Pending")),
            *[("persistentvolumes", self.items["persistentvolumes"].replace(old, new))
              for old, new in [("new-uid", "stale"), ("5863", "5864"), ("Retain", "Delete"),
                               ("openbao-volume-key", "hcloud-luks"), ("openbao-luks", "hcloud-luks"),
                               ("|\n", "|terminating\n")]],
        ]:
            with self.subTest(kind=kind, value=value), patch.dict(self.items, {kind: value}):
                with self.assertRaises(RuntimeError):
                    self.verify()

    def test_incomplete_checks_fail_closed(self):
        with patch("subprocess.check_output", side_effect=subprocess.CalledProcessError(1, ["kubectl"])):
            with self.assertRaises(subprocess.CalledProcessError):
                check("recovery", "5863")


if __name__ == "__main__":
    unittest.main()
