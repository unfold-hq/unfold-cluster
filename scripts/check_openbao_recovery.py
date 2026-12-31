"""Check the retained OpenBao disk before an owner restores the original keys."""
import argparse
import subprocess


def check(context, volume_id):
    def read(resource, *fields, namespace="openbao", name=None):
        command = ["kubectl", "--context", context, "--request-timeout=15s", "get", resource]
        if namespace:
            command.extend(["--namespace", namespace])
        if name:
            command.extend(["--field-selector", "metadata.name=" + name])
        row = '{"|"}'.join("{." + field + "}" for field in fields)
        output = subprocess.check_output(
            [*command, "-o", 'jsonpath={range .items[*]}' + row + '{"\\n"}{end}'],
            text=True, stdin=subprocess.DEVNULL,
        )
        return [line.split("|") for line in output.splitlines()]

    for name, suspend in read("kustomizations.kustomize.toolkit.fluxcd.io",
                              "metadata.name", "spec.suspend", namespace="flux-system"):
        if name == "openbao-volume-key" or (name in {"openbao", "openbao-bootstrap"} and suspend != "true"):
            raise RuntimeError("Remove the key unit and suspend server and bootstrap reconciliation.")
    for name, suspend in read("helmreleases.helm.toolkit.fluxcd.io", "metadata.name", "spec.suspend"):
        if suspend != "true":
            raise RuntimeError("Stop Helm reconciliation before a restore.")
    for name, replicas in read("statefulsets.apps", "metadata.name", "spec.replicas"):
        if replicas != "0":
            raise RuntimeError("The vault must remain offline.")
    for kind in ("pods", "externalsecrets.external-secrets.io", "passwords.generators.external-secrets.io"):
        if read(kind, "metadata.name"):
            raise RuntimeError(f"Unexpected {kind} in the recovery namespace.")

    claims = read("persistentvolumeclaims", "metadata.name", "status.phase", "spec.storageClassName",
                  "spec.volumeName", "metadata.uid", "metadata.deletionTimestamp", name="openbao-data")
    if len(claims) != 1 or claims[0][:3] != ["openbao-data", "Bound", "openbao-luks"]:
        raise RuntimeError("Expected one bound OpenBao claim.")
    pv, uid, deleting = claims[0][3:]
    if not pv or not uid or deleting:
        raise RuntimeError("The claim is incomplete or terminating.")
    volumes = read("persistentvolumes", "metadata.name", "status.phase", "spec.storageClassName",
                   "spec.persistentVolumeReclaimPolicy", "spec.csi.driver", "spec.csi.volumeHandle",
                   "spec.csi.nodePublishSecretRef.namespace", "spec.csi.nodePublishSecretRef.name",
                   "spec.claimRef.namespace", "spec.claimRef.name", "spec.claimRef.uid",
                   "metadata.deletionTimestamp", namespace=None)
    matching = [row for row in volumes if row[4:6] == ["csi.hetzner.cloud", volume_id]]
    if len(matching) != 1:
        raise RuntimeError("Expected exactly one persistent volume for the recorded Hetzner disk.")
    if matching[0] != [pv, "Bound", "openbao-luks", "Retain", "csi.hetzner.cloud", volume_id, "openbao",
                       "openbao-volume-key", "openbao", "openbao-data", uid, ""]:
        raise RuntimeError("The live binding, CSI reference or recorded disk identity differs.")
    if [pv] in read("volumeattachments.storage.k8s.io", "spec.source.persistentVolumeName", namespace=None):
        raise RuntimeError("The disk still has a VolumeAttachment.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="verified target Kubernetes context")
    parser.add_argument("--volume-id", required=True, help="original Hetzner volume ID from offline records")
    args = parser.parse_args()
    if not args.context.strip() or not args.volume_id.isdecimal():
        parser.error("Supply a context and the exact numeric provider volume ID.")
    try:
        check(args.context, args.volume_id)
    except (RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Recovery check stopped: {error}") from None
    print("The retained volume is bound and detached. The owner must still verify both original keys.")
