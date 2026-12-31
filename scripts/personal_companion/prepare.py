import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from compression import zstd
from pathlib import Path, PurePosixPath

RELEASE = "a79e40a756f3a3cc54222697e544bb989c57774c5e73082c7842576488364824"
VERSION = "0.1.0+16bb3fd99efb"
ROOT = PurePosixPath("opt/Unfold/resources")
TARGET = "linux-x64-glibc"


def inventory(manifest):
    if manifest["schemaVersion"] != 5:
        raise ValueError("Unexpected companion format")
    aliases = manifest["packagedCommonPaths"]
    common = manifest["commonSha256"]
    paths = {aliases.get(name, "orcad-template/" + name): (name, digest)
             for name, digest in common.items()}
    platform = manifest["targets"][TARGET]
    for name, digest in platform["files"].items():
        source = name if platform["packagedRipgrep"] and name.startswith("ripgrep/") else (
            "orcad-template/targets/" + TARGET + "/" + name)
        paths[source] = (name, digest)
    if len(paths) != len(common) + len(platform["files"]):
        raise ValueError("Duplicate companion path")
    browser = platform["browserName"]
    if not platform["packagedBrowser"] or browser in paths:
        raise ValueError("Unexpected browser layout")
    paths[browser] = (browser, platform["browserSha256"])
    return paths


def assemble(package, destination):
    content = package.read_bytes()
    if hashlib.sha256(content).hexdigest() != RELEASE:
        raise ValueError("Unexpected Desktop release")
    payload = subprocess.check_output(["bsdtar", "-xOf", "-", "data.tar.zst"], input=content)
    del content

    def archive():
        return tarfile.open(fileobj=zstd.ZstdFile(io.BytesIO(payload)), mode="r|")

    with archive() as files:
        for member in files:
            if PurePosixPath(member.name) == ROOT / "orcad-template/orcad-template.json":
                wanted = inventory(json.load(files.extractfile(member)))
                break
        else:
            raise ValueError("Companion manifest missing")

    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp, archive() as files:
        runtime = Path(temp) / "runtime"
        runtime.mkdir(mode=0o755)
        for member in files:
            path = PurePosixPath(member.name)
            if not path.is_relative_to(ROOT):
                continue
            entry = wanted.pop(str(path.relative_to(ROOT)), None)
            if not entry:
                continue
            name, digest = entry
            if not member.isfile() or Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError("Unsafe companion file")
            data = files.extractfile(member).read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Companion checksum mismatch")
            output = runtime / name
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as handle:
                handle.write(data)
            executable = name.startswith(("bin/", "ripgrep/", "agent-browser-")) or name.endswith("/journal-file-lock")
            output.chmod(0o755 if executable else 0o644)
        if wanted:
            raise ValueError("Companion files missing", list(wanted)[:3])
        (runtime / ".version").write_text(VERSION + "\n")
        runtime.rename(destination)


if __name__ == "__main__":
    assemble(Path(sys.argv[1]), Path(sys.argv[2]))
