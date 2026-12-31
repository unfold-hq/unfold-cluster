import json
import subprocess
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1] / "kubernetes/apps/unfold-production"


def render(area):
    return list(yaml.safe_load_all(subprocess.check_output(["kubectl", "kustomize", ROOT / area])))


class ProductionStores(unittest.TestCase):
    def test_isolation(self):
        resources = render("namespaces")
        self.assertNotIn("openbao-homelab", str(resources))
        for namespace, area, keys in [
            ("unfold-production", "unfold", {"clickup", "github-app"}),
            ("litellm-production", "litellm/app", {"litellm"}),
        ]:
            with self.subTest(namespace=namespace):
                objects = [r for r in resources if r["metadata"].get("namespace") == namespace]
                store, = [r for r in objects if r["kind"] == "SecretStore"]
                vault = store["spec"]["provider"]["vault"]
                self.assertEqual(vault["server"], "https://openbao.openbao.svc.cluster.local:8200")
                self.assertEqual(vault["caProvider"]["name"], "openbao-ca")
                jwt = vault["auth"]["jwt"]
                token = jwt["kubernetesServiceAccountToken"]
                self.assertEqual(token["audiences"], [])
                account = token["serviceAccountRef"]
                self.assertEqual(account["audiences"], ["openbao-" + namespace])
                role = json.loads((ROOT / "openbao" / (namespace + ".json")).read_text())
                self.assertEqual(jwt["role"], namespace)
                self.assertEqual(role["bound_subject"], f"system:serviceaccount:{namespace}:{account['name']}")
                self.assertEqual(role["bound_audiences"], account["audiences"])
                self.assertEqual(role["token_policies"], [namespace])
                self.assertTrue(role["token_no_default_policy"])
                paths = {"unfold-main/production/" + key for key in keys}
                grants = {"secret/data/" + path: "read" for path in sorted(paths)}
                grants.update({"auth/token/lookup-self": "read", "auth/token/revoke-self": "update",
                               "sys/capabilities-self": "update"})
                expected = '\n'.join(f'path "{path}" {{\n  capabilities = ["{verb}"]\n}}\n'
                                     for path, verb in grants.items())
                self.assertEqual((ROOT / "openbao" / (namespace + ".hcl")).read_text(), expected)
                seen = set()
                for obj in render(area):
                    if obj["kind"] != "ExternalSecret" or "secretStoreRef" not in obj["spec"]:
                        continue
                    if namespace == "unfold-production" and obj["spec"]["target"]["name"] == "agent-litellm-master":
                        self.assertEqual(obj["spec"]["secretStoreRef"], {"kind": "SecretStore", "name": "litellm-production"})
                        self.assertEqual([e["remoteRef"]["key"] for e in obj["spec"]["data"]], ["litellm-generated"])
                        continue
                    self.assertEqual(obj["spec"]["secretStoreRef"],
                                     {"kind": "SecretStore", "name": store["metadata"]["name"]})
                    seen.update(entry["remoteRef"]["key"] for entry in obj["spec"]["data"])
                self.assertEqual(seen, paths)


if __name__ == "__main__":
    unittest.main()
