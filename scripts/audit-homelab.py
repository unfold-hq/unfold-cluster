"""Report candidate dependencies in tracked configuration without printing values."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import subprocess

RULES = {
    "vault": r"openbao-homelab|unfold-main-reader|jwt-unfold-main|openbao\.security\.svc|openbao-kv\.sh",
    "gateway": r"unfold-gateway|homelab[-_]gateway",
    "identity": r"authentik\.webgrip\.dev|authentik-relay",
    "delivery": r"forgejo(?:-ssh)?\.webgrip\.dev|forgejo-runner-queue|harbor\.webgrip\.dev",
    "telemetry": r"ntfy\.webgrip\.dev|homelab_(?:logs|audit)|grafana\.webgrip\.dev",
    "review": r"homelab|webgrip\.dev|cosign-webgrip",
}
ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--files", action="store_true", help="include paths and matching line numbers")
args = parser.parse_args()
paths = subprocess.check_output(
    ["git", "ls-files", "-z", "--", "kubernetes", "infra", "scripts", "access",
     "talos", ".forgejo", ".github", "mise.toml", "renovate.json"], cwd=ROOT
).decode().split("\0")
hits = defaultdict(lambda: defaultdict(list))
patterns = [(k, re.compile(v, re.I)) for k, v in RULES.items()]
for path in sorted(filter(None, paths)):
    f = ROOT / path
    if f == Path(__file__).resolve() or f.is_symlink() or not f.is_file():
        continue
    data = f.read_bytes()
    if b"\0" in data:
        continue
    for line_no, line in enumerate(data.decode(errors="replace").splitlines(), 1):
        for kind, pattern in patterns:
            if pattern.search(line):
                if kind == "review" and any(p.search(line) for _, p in patterns[:-1]):
                    continue
                hits[kind][path].append(line_no)
print("Tracked working tree, including dormant manifests, comments and tests. Review each hit.")
for kind in RULES:
    print(f"{kind:12} {len(hits[kind]):4} files")
    if args.files:
        for path, numbers in sorted(hits[kind].items()):
            print(f"  {path}  {','.join(map(str, numbers))}")
print("No runtime traffic, DNS, access grants, vault contents or external systems inspected.")
