#!/usr/bin/env python3
import hashlib
import json
import ssl
import re
import subprocess
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "kubernetes/apps/zitadel-lab"


def documents(name):
    return list(yaml.safe_load_all((APP / name).read_text()))


def render(area):
    output = subprocess.check_output(["kubectl", "kustomize", str(APP / area)], text=True)
    return list(yaml.safe_load_all(output))


def named(name):
    return {entry["metadata"]["name"]: entry["spec"] for entry in documents(name)}


def of_kind(objects, kind):
    return {entry["metadata"]["name"]: entry["spec"] for entry in objects if entry["kind"] == kind}


GENERATED_READY = [{
    "apiVersion": "external-secrets.io/v1", "kind": "ExternalSecret",
    "current": "has(status.conditions) && status.conditions.exists(c, c.type == 'Ready' && c.status == 'True')"}]


class Broker(unittest.TestCase):
    def setUp(self):
        self.release = named("app/helmrelease.yaml")["zitadel"]
        self.values = self.release["values"]
        self.service = self.values["zitadel"]
        self.config = self.service["configmapConfig"]

    def test_isolated_units(self):
        self.assertIn("apps/zitadel-lab", (ROOT / "kubernetes/clusters/main/kustomization.yaml").read_text())
        units = named("ks.yaml")
        self.assertEqual({name for name, spec in units.items() if spec["suspend"]}, set())
        store = units["zitadel-lab-store"]
        self.assertTrue(store["wait"])
        self.assertEqual(store["healthCheckExprs"], [{
            "apiVersion": "external-secrets.io/v1", "kind": "SecretStore",
            "current": "has(status.conditions) && status.conditions.exists(c, c.type == 'Ready' && c.status == 'True')"}])
        self.assertEqual({x["name"] for x in store["dependsOn"]},
                         {"zitadel-lab-namespace", "external-secrets", "openbao"})
        for child, expected in (
                ("zitadel-lab-storage", {"external-secrets"}),
                ("zitadel-lab-secrets", {"zitadel-lab-namespace", "external-secrets", "cert-manager"}),
                ("zitadel-lab-db", {"zitadel-lab-namespace", "zitadel-lab-storage", "cloudnative-pg"})):
            self.assertEqual({x["name"] for x in units[child]["dependsOn"]}, expected)
        for child in ("zitadel-lab-storage", "zitadel-lab-secrets"):
            self.assertEqual(units[child]["healthCheckExprs"], GENERATED_READY)
        for unit in units.values():
            self.assertIsInstance(unit["suspend"], bool)
            location = ROOT / unit["path"]
            self.assertEqual(location.parent, APP)
            configuration = yaml.safe_load((location / "kustomization.yaml").read_text())
            for resource in configuration["resources"] + configuration.get("components", []):
                self.assertTrue((location / resource).exists(), resource)
        self.assertEqual({d["name"] for d in units["zitadel-lab"]["dependsOn"]}, {"zitadel-lab-db", "zitadel-lab-secrets"})

    def test_no_default_automation_owner_or_embedded_secrets(self):
        self.assertIsNone(self.config["FirstInstance"]["Org"]["Machine"])
        self.assertNotIn("masterkey", self.service)
        self.assertNotIn("secretConfig", self.service)
        refs = of_kind(documents("secrets/external.yaml"), "ExternalSecret")
        for ref, key in [(self.service["masterkeySecretName"], "masterkey"),
                         (self.values["login"]["sessionCookieSecretName"], "ZITADEL_SESSION_COOKIE_SECRET"),
                         (self.service["configSecretName"], self.service["configSecretKey"])]:
            self.assertEqual(set(refs[ref]["target"]["template"]["data"]), {key})
        self.assertEqual(named("secrets/signing.yaml")["zitadel-login"]["secretName"], self.values["login"]["loginServiceKeySecretName"])
        for path in APP.rglob("*.yaml"):
            for obj in yaml.safe_load_all(path.read_text()):
                self.assertNotEqual(obj["kind"], "Secret")

    def test_dedicated_postgres(self):
        self.assertFalse(self.values["postgresql"]["enabled"])
        self.assertNotIn("components", documents("db/kustomization.yaml")[0])
        self.assertEqual(self.values["initJob"]["command"], "zitadel")
        db = self.config["Database"]["Postgres"]
        self.assertEqual(db["User"]["SSL"]["Mode"], "verify-full")
        self.assertNotIn("Admin", db)
        cluster = named("ks.yaml")["zitadel-lab-db"]["postBuild"]["substitute"]["CNPG_CLUSTER"]
        self.assertEqual(db["Host"], cluster + "-rw.zitadel-lab.svc.cluster.local")
        self.assertEqual(self.service["dbSslCaCrtSecret"], cluster + "-ca")
        self.assertEqual(self.values["env"][0]["valueFrom"]["secretKeyRef"], {"name": cluster + "-app", "key": "password"})
        for obj in [self.values, self.values["initJob"], self.values["setupJob"]]:
            self.assertEqual(obj["podAdditionalLabels"]["cnpg.webgrip.io/client"], cluster)

    def test_image_pins_and_replication(self):
        self.assertEqual(self.release["chart"]["spec"]["version"], "10.5.0")
        for obj in [self.values, self.values["login"]]:
            self.assertEqual(obj["replicaCount"], 2)
            self.assertEqual(obj["nodeSelector"]["node.webgrip.io/pool"], "unfold")
            self.assertFalse(obj["ingress"]["enabled"])
            self.assertTrue(re.fullmatch(r"v4\.23\.2@sha256:[0-9a-f]{64}", obj["image"]["tag"]))
        self.assertRegex(self.values["tools"]["wait4x"]["image"]["tag"], r"^3\.6@sha256:[0-9a-f]{64}$")
        self.assertFalse(self.values["securityContext"]["allowPrivilegeEscalation"])

    def test_only_login_reaches_api_and_only_api_and_jobs_reach_postgres(self):
        policies = named("app/networkpolicy.yaml")
        for key in ["api", "login", "setup"]:
            spec = policies["zitadel-" + key]
            self.assertEqual(spec["policyTypes"], ["Ingress", "Egress"])
            self.assertEqual(spec["podSelector"],
                             {"matchLabels": {"identity.unfoldhq.dev/part": key}})
            self.assertEqual([port["port"] for rule in spec["egress"] for port in rule["ports"]],
                             [5432] if key == "api" else [53, 53, 8080 if key == "login" else 5432])
            self.assertEqual(len(spec["ingress"]), 1 if key == "api" else 0)
        self.assertEqual(policies["zitadel-api"]["ingress"][0]["from"], [{"podSelector": policies["zitadel-login"]["podSelector"]}])
        self.assertEqual(self.config["ExternalDomain"], "auth-lab.unfoldhq.dev")
        self.assertTrue(self.config["ExternalSecure"])
        first = self.config["DefaultInstance"]
        self.assertFalse(first["LoginPolicy"]["AllowRegister"])
        self.assertTrue(first["Restrictions"]["DisallowPublicOrgRegistration"])
        self.assertEqual(first["OIDCSettings"]["AccessTokenLifetime"], "5m")


    def assert_generated_once(self, objects, lengths):
        secrets = of_kind(objects, "ExternalSecret")
        generators = of_kind(objects, "Password")
        self.assertEqual(set(secrets), set(lengths))
        self.assertEqual(set(generators), set(lengths))
        for name, length in lengths.items():
            spec = secrets[name]
            self.assertEqual(generators[name]["length"], length)
            self.assertEqual((spec["refreshPolicy"], spec["refreshInterval"]), ("CreatedOnce", "0"))
            self.assertEqual(spec["dataFrom"], [{"sourceRef": {"generatorRef": {
                "apiVersion": "generators.external-secrets.io/v1alpha1", "kind": "Password", "name": name}}}])
            self.assertNotIn("data", spec)
            self.assertNotIn("secretStoreRef", spec)
            self.assertEqual(spec["target"]["name"], name)
            self.assertEqual(spec["target"]["deletionPolicy"], "Retain")
            for value in spec["target"]["template"]["data"].values():
                self.assertEqual(value.count("{{ .password }}"), 1)
        return secrets

    def test_lab_credentials_are_generated_in_the_cluster(self):
        labels = documents("namespace/namespace.yaml")[0]["metadata"]["labels"]
        self.assertFalse(any("openbao-homelab" in key for key in labels))
        self.assertEqual(of_kind(render("db"), "ExternalSecret"), {})
        objects = render("secrets")
        for obj in objects:
            self.assertEqual(obj["metadata"]["namespace"], "zitadel-lab")
        secrets = self.assert_generated_once(
            objects, {"zitadel-master": 32, "zitadel-cookie": 48, "zitadel-first-owner": 32})
        master = secrets["zitadel-master"]["target"]
        self.assertTrue(master["immutable"])
        self.assertEqual(master["creationPolicy"], "Orphan")
        self.assertEqual(of_kind(objects, "Password")["zitadel-master"]["symbols"], 0)
        owner = yaml.safe_load(secrets["zitadel-first-owner"]["target"]["template"]["data"]["config-yaml"])
        self.assertEqual(set(owner), {"FirstInstance"})
        self.assertEqual(set(owner["FirstInstance"]["Org"]), {"Human"})
        self.assertTrue(owner["FirstInstance"]["Org"]["Human"]["PasswordChangeRequired"])
        characters = of_kind(objects, "Password")["zitadel-first-owner"]["symbolCharacters"]
        self.assertFalse(set(characters) & set("\"\\"))

    def test_private_vault_public_ca(self):
        bundle, = [item for item in render("store") if item["kind"] == "ConfigMap"]
        self.assertEqual(bundle["metadata"]["name"], "openbao-ca")
        self.assertEqual(bundle["metadata"]["namespace"], "zitadel-lab")
        self.assertEqual(set(bundle["data"]), {"ca.crt"})
        pem = bundle["data"]["ca.crt"]
        self.assertEqual(pem.count("-----BEGIN"), 1)
        self.assertEqual(hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest(),
                         "b9aa139cc723f9516425810fb80c3afecb02c0fe504bc80877edb9fd6bcb2e7d")

    def test_lab_store_uses_a_single_namespaced_identity(self):
        rendered = render("store")
        by_kind = {item["kind"]: item for item in rendered}
        self.assertEqual(len(rendered), 6)
        for obj in rendered:
            expected = "external-secrets" if obj["kind"] == "CiliumNetworkPolicy" else "zitadel-lab"
            self.assertEqual(obj["metadata"]["namespace"], expected)
        store = by_kind["SecretStore"]
        self.assertEqual(store["metadata"]["name"], "zitadel-lab")
        vault = store["spec"]["provider"]["vault"]
        self.assertEqual(vault["server"], "https://openbao.openbao.svc.cluster.local:8200")
        self.assertEqual((vault["path"], vault["version"]), ("secret", "v2"))
        self.assertEqual(vault["caProvider"], {"type": "ConfigMap", "name": "openbao-ca", "key": "ca.crt"})
        self.assertEqual(vault["auth"], {"jwt": {
            "path": "jwt-zitadel-lab", "role": "zitadel-lab",
            "kubernetesServiceAccountToken": {"serviceAccountRef": {
                "name": "zitadel-lab-reader", "audiences": ["openbao-zitadel-lab"]},
                "audiences": [], "expirationSeconds": 600}}})
        self.assertFalse(by_kind["ServiceAccount"]["automountServiceAccountToken"])
        account = by_kind["ServiceAccount"]["metadata"]["name"]
        self.assertEqual(account, "zitadel-lab-reader")
        role = by_kind["Role"]
        self.assertEqual(role["rules"], [{"apiGroups": [""], "resources": ["serviceaccounts/token"],
                                         "verbs": ["create"], "resourceNames": [account]}])
        binding = by_kind["RoleBinding"]
        self.assertEqual(binding["roleRef"], {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
                                               "name": role["metadata"]["name"]})
        self.assertEqual(binding["subjects"], [{"kind": "ServiceAccount", "name": "external-secrets",
                                                 "namespace": "external-secrets"}])
        policy = by_kind["CiliumNetworkPolicy"]["spec"]
        self.assertEqual(policy["endpointSelector"]["matchLabels"], {"app.kubernetes.io/name": "external-secrets"})
        dns, api = policy["egress"]
        self.assertEqual(dns["toPorts"][0]["rules"]["dns"], [{"matchName": "openbao.openbao.svc.cluster.local"}])
        self.assertEqual(api, {"toEndpoints": [{"matchLabels": {"k8s:io.kubernetes.pod.namespace": "openbao",
                           "app.kubernetes.io/name": "openbao"}}],
                           "toPorts": [{"ports": [{"port": "8200", "protocol": "TCP"}]}]})

    def test_bao_grants_stay_inside_the_lab(self):
        auth = APP / "openbao"
        role = json.loads((auth / "role.json").read_text())
        self.assertEqual(role, {
            "role_type": "jwt", "user_claim": "sub", "bound_audiences": ["openbao-zitadel-lab"],
            "bound_subject": "system:serviceaccount:zitadel-lab:zitadel-lab-reader",
            "token_policies": ["zitadel-lab"], "token_no_default_policy": True,
            "token_ttl": "5m", "token_explicit_max_ttl": "5m", "clock_skew_leeway": -1,
            "expiration_leeway": -1, "not_before_leeway": -1})
        grants = {"secret/data/identity/lab/zitadel/" + key: "read"
                  for key in ["bootstrap", "backup-reader", "backup-writer"]}
        grants["auth/token/lookup-self"] = "read"
        grants["auth/token/revoke-self"] = "update"
        grants["sys/capabilities-self"] = "update"
        expected = '\n'.join(f'path "{path}" {{\n  capabilities = ["{verb}"]\n}}\n'
                             for path, verb in grants.items())
        self.assertEqual((auth / "policy.hcl").read_text(), expected)
        for area in ("store", "secrets", "db", "app", "namespace"):
            for obj in render(area):
                self.assertNotIn("openbao-homelab", json.dumps(obj))
                self.assertNotIn("unfold-gateway", json.dumps(obj))

    def test_volume_key_is_separate_from_the_application(self):
        units = named("ks.yaml")
        unit = units["zitadel-lab-storage"]
        self.assertFalse(unit["prune"])
        self.assertTrue(unit["wait"])
        self.assertIn({"name": "zitadel-lab-storage"}, units["zitadel-lab-db"]["dependsOn"])
        objects = render("storage")
        self.assertNotIn("openbao-homelab", json.dumps(objects))
        namespace = "zitadel-lab-storage"
        for obj in objects:
            if obj["kind"] not in ("Namespace", "StorageClass"):
                self.assertEqual(obj["metadata"]["namespace"], namespace)
        by_kind = {item["kind"]: item for item in objects}
        self.assertEqual(by_kind["Namespace"]["metadata"]["name"], namespace)
        self.assertEqual(by_kind["Namespace"]["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/prune"], "disabled")
        self.assertEqual(set(by_kind), {"Namespace", "Password", "ExternalSecret", "StorageClass"})
        role = json.loads((APP / "openbao/storage-role.json").read_text())
        self.assertEqual(role, {**json.loads((APP / "openbao/role.json").read_text()),
                               "bound_subject": "system:serviceaccount:zitadel-lab-storage:volume-reader",
                               "bound_audiences": ["openbao-zitadel-lab-storage"], "token_policies": [namespace]})
        grants = {"secret/data/storage/lab/zitadel": "read", "auth/token/lookup-self": "read",
                  "auth/token/revoke-self": "update"}
        expected = '\n'.join(f'path "{path}" {{\n  capabilities = ["{verb}"]\n}}\n'
                             for path, verb in grants.items())
        self.assertEqual((APP / "openbao/storage-policy.hcl").read_text(), expected)
        target = self.assert_generated_once(objects, {"volume-key": 64})["volume-key"]["target"]
        self.assertEqual(target["template"]["data"], {"encryption-passphrase": "{{ .password }}"})
        self.assertTrue(target["immutable"])
        self.assertEqual(target["creationPolicy"], "Orphan")
        classes = {o["metadata"]["name"]: o for o in objects if o["kind"] == "StorageClass"}
        self.assertEqual(set(classes), {"zitadel-lab-luks", "zitadel-lab-luks-drill"})
        for name, spec in classes.items():
            self.assertEqual(spec["reclaimPolicy"], "Delete" if name.endswith("-drill") else "Retain")
            self.assertEqual(spec["provisioner"], "csi.hetzner.cloud")
            self.assertEqual(spec["volumeBindingMode"], "WaitForFirstConsumer")
            self.assertEqual(spec["parameters"], {"csi.storage.k8s.io/node-publish-secret-name": "volume-key",
                                                  "csi.storage.k8s.io/node-publish-secret-namespace": namespace})
            self.assertNotIn("storageclass.kubernetes.io/is-default-class", spec["metadata"].get("annotations", {}))

    def test_lab_database_runs_on_two_hosts_without_a_backup(self):
        settings = named("ks.yaml")["zitadel-lab-db"]["postBuild"]["substitute"]
        self.assertEqual(settings["CNPG_INSTANCES"], "2")
        self.assertEqual(settings["CNPG_ENABLE_PDB"], "true")
        objects = render("db")
        db = next(obj["spec"] for obj in objects if obj["kind"] == "Cluster")
        self.assertEqual(db["affinity"]["podAntiAffinityType"], "required")
        self.assertEqual(db["affinity"]["topologyKey"], "kubernetes.io/hostname")
        self.assertEqual(db["affinity"]["nodeSelector"], {"node.webgrip.io/pool": "unfold"})
        self.assertEqual(settings["CNPG_STORAGE_CLASS"], "zitadel-lab-luks")
        self.assertFalse([name for name in settings if "BACKUP" in name or "DRILL" in name])
        for volume in ("storage", "walStorage"):
            self.assertEqual(db[volume]["storageClass"], "${CNPG_STORAGE_CLASS:=hcloud-luks}")
        self.assertEqual({obj["kind"] for obj in objects}, {"CiliumNetworkPolicy", "Cluster"})

    def test_lab_boundaries(self):
        self.assertEqual(self.config["ExternalPort"], 8443)
        self.assertEqual(documents("namespace/namespace.yaml")[0]["metadata"]["name"], "zitadel-lab")
        for area in ["app", "db", "secrets"]:
            self.assertEqual(documents(area + "/kustomization.yaml")[0]["namespace"], "zitadel-lab")
        google = named("app/google.yaml")["google-oidc"]
        self.assertEqual(google["endpointSelector"], named("app/networkpolicy.yaml")["zitadel-api"]["podSelector"])
        dns, https = google["egress"]
        self.assertEqual(https["toPorts"][0]["ports"], [{"protocol":"TCP", "port":"443"}])
        self.assertEqual(https["toFQDNs"], dns["toPorts"][0]["rules"]["dns"][1:])
        self.assertEqual({item["matchName"] for item in https["toFQDNs"]},
                         {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com", "openidconnect.googleapis.com"})


if __name__ == "__main__":
    unittest.main()
