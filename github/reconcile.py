import base64
import copy
import json
import subprocess
from pathlib import Path
from urllib.parse import quote

import yaml


ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / "repositories.json").read_text())
TEMPLATE = json.loads((ROOT / "main-ruleset.json").read_text())


def api(path, method="GET", body=None):
    args = ["gh", "api", "--method", method, path]
    if body is not None:
        args.extend(["--input", "-"])
    return json.loads(subprocess.check_output(
        args, input=json.dumps(body).encode() if body is not None else None
    ))


def pages(path):
    page = 1
    while True:
        batch = api(f"{path}?per_page=100&page={page}")
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def parameters(policy, kind):
    return next(rule["parameters"] for rule in policy["rules"] if rule["type"] == kind)


def desired(options, branch):
    policy = copy.deepcopy(TEMPLATE)
    if options.get("template"):
        return policy
    policy["name"] = options.get("name", "Unfold merge queue")
    policy["conditions"]["ref_name"]["include"] = [f"refs/heads/{branch}"]
    parameters(policy, "pull_request").update(
        dismiss_stale_reviews_on_push=False, required_review_thread_resolution=False
    )
    parameters(policy, "required_status_checks")["required_status_checks"] = [
        {"context": options["check"], "integration_id": 15368}
    ]
    return policy


def checks(source):
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    triggers = workflow.get("on", {})
    if not isinstance(triggers, dict):
        return set()
    if triggers.get("merge_group", False) not in ("", {}, None):
        return set()
    pull = triggers.get("pull_request", False)
    if pull not in ("", {}, None):
        if not isinstance(pull, dict) or set(pull) != {"types"}:
            return set()
        if not {"opened", "synchronize", "reopened"}.issubset(pull["types"]):
            return set()
    return {job.get("name", key) for key, job in workflow["jobs"].items()}


def ready(path, branch, options, policy):
    folder = f"{path}/contents/.github/workflows"
    ref = quote(branch, safe="")
    files = [options["workflow"]]
    if options.get("template"):
        files = [item["name"] for item in api(f"{folder}?ref={ref}")
                 if item["name"].endswith((".yaml", ".yml"))]
    available = set()
    for filename in files:
        file = api(f"{folder}/{quote(filename)}?ref={ref}")
        available.update(checks(base64.b64decode(file["content"])))
    required = parameters(policy, "required_status_checks")["required_status_checks"]
    return bool(required) and all(check["context"] in available for check in required)


def canonical(policy):
    result = {key: copy.deepcopy(policy[key]) for key in TEMPLATE}
    result["rules"].sort(key=lambda rule: rule["type"])
    for rule in result["rules"]:
        if rule["type"] == "pull_request":
            params = rule["parameters"]
            for key, default in {
                "dismissal_restriction": {"enabled": False, "allowed_actors": []},
                "required_reviewers": [],
                "require_extra_approval_for_unattributed_changes": True,
            }.items():
                if params.get(key) == default:
                    del params[key]
        if rule["type"] == "required_status_checks":
            rule["parameters"]["required_status_checks"].sort(key=lambda item: item["context"])
    return result


def plan(repo):
    name = repo["name"]
    path = f"repos/unfold-hq/{name}"
    options = CONFIG["defaults"] | CONFIG["repositories"].get(name, {})
    branch = options.get("branch", repo["default_branch"])
    if options.get("template") and branch != repo["default_branch"]:
        raise ValueError("unexpected default branch")
    policy = desired(options, branch)
    known = options.get("ruleset")
    if not known:
        existing = list(pages(f"{path}/rulesets"))
        matching = [rule for rule in existing if rule["name"] == policy["name"]]
        if existing and (len(existing) != 1 or len(matching) != 1):
            raise ValueError("review existing rulesets before adoption")
        if matching:
            known = matching[0]["id"]
        elif api(f"{path}/branches/{quote(branch, safe='')}")["protected"]:
            raise ValueError("review existing branch protection")
    if not ready(path, branch, options, policy):
        raise ValueError("missing unfiltered pull_request and merge_group checks")
    changes = []
    if known:
        endpoint = f"{path}/rulesets/{known}"
        current = api(endpoint)
        if current["name"] != policy["name"] or current["target"] != "branch":
            raise ValueError("review ruleset identity")
        if canonical(current) != canonical(policy):
            changes.append((endpoint, "PUT", policy))
    else:
        changes.append((f"{path}/rulesets", "POST", policy))
    settings = api(path)
    if not settings["allow_merge_commit"]:
        raise ValueError("merge commits disabled")
    if not settings["allow_auto_merge"]:
        changes.append((path, "PATCH", {"allow_auto_merge": True}))
    return changes


def main():
    failed = set(CONFIG["repositories"])
    for repo in pages("orgs/unfold-hq/repos"):
        if repo["archived"] or repo["private"] or (repo["fork"] and repo["name"] not in CONFIG["repositories"]):
            continue
        name = repo["name"]
        try:
            changes = plan(repo)
            print(name, json.dumps(changes, indent=2))
            if CONFIG["apply"] is True and changes:
                for change in changes:
                    api(*change)
                if plan(repo):
                    raise ValueError("verification failed")
            failed.discard(name)
        except (ValueError, KeyError, subprocess.CalledProcessError, yaml.YAMLError) as error:
            print(name, str(error))
            failed.add(name)
    if failed:
        raise SystemExit(f"Review repositories: {sorted(failed)}")


if __name__ == "__main__":
    main()
