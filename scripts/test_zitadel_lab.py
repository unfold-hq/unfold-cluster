#!/usr/bin/env python3
import re
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "kubernetes/apps/zitadel-lab"


def documents(name):
    return list(yaml.safe_load_all((APP / name).read_text()))


def named(name):
    return {entry["metadata"]["name"]: entry["spec"] for entry in documents(name)}


class Broker(unittest.TestCase):
    def setUp(self):
        self.release = named("app/helmrelease.yaml")["zitadel"]
        self.values = self.release["values"]
        self.service = self.values["zitadel"]
        self.config = self.service["configmapConfig"]

    def test_isolated_units(self):
        self.assertIn("apps/zitadel-lab", (ROOT / "kubernetes/clusters/main/kustomization.yaml").read_text())
        units = named("ks.yaml")
        self.assertEqual(len(units), 4)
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
        refs = named("secrets/external.yaml")
        for ref, key in [(self.service["masterkeySecretName"], "masterkey"),
                         (self.values["login"]["sessionCookieSecretName"], "ZITADEL_SESSION_COOKIE_SECRET"),
                         (self.service["configSecretName"], "config-yaml")]:
            self.assertEqual(refs[ref]["data"][0]["secretKey"], key)
            self.assertEqual(refs[ref]["target"]["deletionPolicy"], "Retain")
        self.assertEqual(named("secrets/signing.yaml")["zitadel-login"]["secretName"], self.values["login"]["loginServiceKeySecretName"])
        for path in APP.rglob("*.yaml"):
            for obj in yaml.safe_load_all(path.read_text()):
                self.assertNotEqual(obj["kind"], "Secret")

    def test_dedicated_postgres(self):
        self.assertFalse(self.values["postgresql"]["enabled"])
        self.assertTrue(documents("db/kustomization.yaml")[0]["components"][0].endswith("/backup"))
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


    def test_lab_store_and_backup_credentials(self):
        import subprocess
        labels = documents("namespace/namespace.yaml")[0]["metadata"]["labels"]
        self.assertFalse(any("openbao-homelab" in key for key in labels))
        variables = named("ks.yaml")["zitadel-lab-db"]["postBuild"]["substitute"]
        for area, count in (("db", 2), ("secrets", 3)):
            output = subprocess.check_output(["kubectl", "kustomize", str(APP / area)], text=True)
            refs = [obj for obj in yaml.safe_load_all(output) if obj["kind"] == "ExternalSecret"]
            self.assertEqual(len(refs), count)
            for obj in refs:
                self.assertEqual(obj["metadata"]["namespace"], "zitadel-lab")
                self.assertEqual(obj["spec"]["secretStoreRef"], {"name": "zitadel-lab", "kind": "SecretStore"})
                if area == "db":
                    role = "reader" if obj["metadata"]["name"].endswith("-reader") else "writer"
                    variable = "CNPG_BACKUP_" + role.upper() + "_CREDENTIALS_KEY"
                    self.assertEqual(variables[variable], "identity/lab/zitadel/backup-" + role)
                    for item in obj["spec"]["data"]:
                        self.assertTrue(item["remoteRef"]["key"].startswith("${" + variable + ":="))

    def test_lab_boundaries(self):
        self.assertEqual(self.config["ExternalPort"], 8443)
        self.assertEqual(documents("namespace/namespace.yaml")[0]["metadata"]["name"], "zitadel-lab")
        for area in ["app", "db", "secrets"]:
            self.assertEqual(documents(area + "/kustomization.yaml")[0]["namespace"], "zitadel-lab")
        for obj in named("secrets/external.yaml").values():
            self.assertEqual(obj["data"][0]["remoteRef"]["key"], "identity/lab/zitadel/bootstrap")
        google = named("app/google.yaml")["google-oidc"]
        self.assertEqual(google["endpointSelector"], named("app/networkpolicy.yaml")["zitadel-api"]["podSelector"])
        dns, https = google["egress"]
        self.assertEqual(https["toPorts"][0]["ports"], [{"protocol":"TCP", "port":"443"}])
        self.assertEqual(https["toFQDNs"], dns["toPorts"][0]["rules"]["dns"][1:])
        self.assertEqual({item["matchName"] for item in https["toFQDNs"]},
                         {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com", "openidconnect.googleapis.com"})


if __name__ == "__main__":
    unittest.main()
