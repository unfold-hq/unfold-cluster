import json
import sys

from resize import unknown


def check(plan):
    if (plan.get("errored") or plan.get("complete", True) is not True or plan.get("deferred_changes")
            or plan.get("resource_drift") or plan.get("applyable", True) is not True):
        raise ValueError("Incomplete plan or drift")

    changes = []
    for resource in plan["resource_changes"]:
        change = resource["change"]
        if resource.get("previous_address") or change.get("importing") is not None:
            raise ValueError("Unexpected move or import")
        if resource["mode"] == "data" and change["actions"] == ["read"]:
            continue
        if change["actions"] != ["no-op"]:
            changes.append(resource)

    if len(changes) != 1 or changes[0]["address"] != 'hcloud_server.worker["unfold-ci-1"]':
        raise ValueError("Expected only the fixed CI worker")
    change = changes[0]["change"]
    if changes[0]["mode"] != "managed" or change["actions"] != ["update"] or unknown(change.get("after_unknown", {})):
        raise ValueError("Expected a fully known in-place update")
    before = change["before"]
    if (not before["id"] or before["name"] != "unfold-ci-1" or before["location"] != "nbg1"
            or before["labels"]["pool"] != "ci" or before["server_type"] != "cpx42"
            or before["delete_protection"] is not True or before["rebuild_protection"] is not True):
        raise ValueError("Unexpected source")
    after = change["after"]
    if after["keep_disk"] is not True or after != dict(before, server_type="cx53", keep_disk=True):
        raise ValueError("Unexpected attribute change")


if __name__ == "__main__":
    try:
        check(json.load(sys.stdin))
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.exit("Rejected CI resize plan")
