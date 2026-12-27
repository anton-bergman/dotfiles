"""Host-side registry and Compose integration for Linux-private directories."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

PREFIX = "sandbox_private_"
SETUP_LABEL = "sandbox.private-dir.setup"
CONTAINER = "sandbox-agent"
IMAGE = "sandbox-agent:latest"


def atomic_json(path: Path, data: Any) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def load_registry(path: Path) -> set[Path]:
    if not path.exists():
        return set()
    data = json.loads(path.read_text())
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise ValueError(f"{path}: expected a list of absolute directory paths")
    paths = {Path(item) for item in data}
    if any(not p.is_absolute() or p == p.parent or ".." in p.parts for p in paths):
        raise ValueError(f"{path}: expected absolute directory paths without traversal")
    for p in paths:
        validate_name(p)
    check_overlap(paths)
    return paths


def display(path: Path) -> str:
    home = Path.home()
    return f"~/{path.relative_to(home)}" if path.is_relative_to(home) else str(path)


def location(path: Path) -> Path:
    # APFS is usually case-insensitive. Do not allow two registrations to claim aliases.
    return Path(str(path).casefold()) if sys.platform == "darwin" else path


def within(path: Path, parent: Path) -> bool:
    return location(path).is_relative_to(location(parent))


def validate_name(path: Path) -> None:
    if any(part.casefold() == ".git" for part in path.parts) or any(
        not c.isprintable() for c in str(path)
    ):
        raise ValueError(f"{path!r}: unsafe private directory path")


def validate_directory(path: Path) -> None:
    validate_name(path)
    for part in [*reversed(path.parents), path]:
        try:
            mode = part.lstat().st_mode
        except FileNotFoundError:
            if part == path:
                return
            raise ValueError(f"{display(path)}: parent {display(part)} does not exist") from None
        if stat.S_ISLNK(mode):
            raise ValueError(f"{display(path)}: {display(part)} is a symlink")
        if not stat.S_ISDIR(mode):
            raise ValueError(f"{display(path)}: {display(part)} is not a directory")


def check_overlap(paths: set[Path]) -> None:
    ordered = sorted(paths, key=lambda p: (len(p.parts), str(p)))
    for i, path in enumerate(ordered):
        for parent in ordered[:i]:
            if within(path, parent):
                raise ValueError(f"{display(path)} is already covered by {display(parent)}. "
                                 "Use the existing registration.")


def validate_perimeter(path: Path, perimeter: Path) -> None:
    candidates: dict[Path, bool] = {}
    if perimeter.exists():
        for raw in perimeter.read_text().splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            root, sep, mode = line.rpartition(":")
            parent = Path(os.path.abspath(os.path.expanduser((root if sep else line).strip())))
            if within(path, parent):
                candidates[parent] = location(path) != location(parent) and mode.strip() != "ro"
    parent = max(candidates, key=lambda p: len(p.parts), default=None)
    if parent is None or not candidates[parent]:
        raise ValueError(f"{display(path)}: must be below a writable perimeter mount")


def update(registry: Path, perimeter: Path, action: str, args: list[str]) -> None:
    if not args:
        raise ValueError(f"usage: sandbox private-dir {action} <dir>...")
    targets: list[Path] = []
    for arg in args:
        raw = Path(arg).expanduser() if arg else None
        if raw is None or (action == "add" and ".." in raw.parts):
            raise ValueError(f"{arg!r}: expected a directory path without traversal")
        targets.append(Path(os.path.abspath(raw)))
    with registry.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = load_registry(registry)
        after = before.copy()
        rows = []
        for path in dict.fromkeys(targets):
            if action == "add":
                validate_perimeter(path, perimeter)
                validate_directory(path)
                rows.append(("Already registered" if path in after else "Registered", path))
                after.add(path)
            else:
                rows.append(("Unregistered" if path in after else "Not registered", path))
                after.discard(path)
        check_overlap(after)
        if before != after:
            atomic_json(registry, sorted(map(str, after)))
    print_rows(rows)
    if before != after:
        print("\nRun `sandbox up` to apply the change. This may stop active sandbox sessions.")
    else:
        print("\nNo changes saved.")


def volume_name(path: Path) -> str:
    return PREFIX + hashlib.sha256(os.fsencode(path)).hexdigest()[:32]


def overlay_for(paths: set[Path], model: dict[str, Any], config_dir: Path) -> dict[str, Any]:
    service = model["services"]["sandbox"]
    mounts = service.get("volumes", [])
    protected = [Path(mount.split(":", 1)[0]) for mount in service.get("tmpfs", [])]
    for mount in mounts if paths else []:
        if mount["type"] == "bind" and not mount.get("read_only") and within(
            config_dir.resolve(), Path(mount["source"]).resolve()
        ):
            raise ValueError("sandbox configuration is inside a writable bind mount")
    volumes = {}
    entries = []
    for path in sorted(paths):
        validate_directory(path)
        parents = [mount for mount in mounts if within(path, Path(mount["target"]))]
        parent = max(parents, key=lambda m: len(Path(m["target"]).parts), default=None)
        if (parent is None or parent["type"] != "bind" or parent.get("read_only")
                or path == Path(parent["target"]) or parent["source"] != parent["target"]):
            raise ValueError(f"{display(path)}: must be below a writable perimeter mount")
        for existing in [*protected, *(Path(mount["target"]) for mount in mounts)]:
            if within(existing, path) or (existing in protected and within(path, existing)):
                raise ValueError(f"{display(path)}: conflicts with mount {display(existing)}")
        name = volume_name(path)
        volumes[name] = {"external": True, "name": name}
        entries.append({"type": "volume", "source": name, "target": str(path).replace("$", "$$"),
                        "volume": {"nocopy": True}})
    return {"services": {"sandbox": {"volumes": entries}}, "volumes": volumes}


def docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False)


def docker_output(*args: str) -> str:
    result = docker(*args)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"docker {args[0]} failed")
    return result.stdout


def provision(overlay: Path, pending_file: Path, uid: str, gid: str) -> None:
    if not (uid.isascii() and uid.isdecimal() and gid.isascii() and gid.isdecimal()):
        raise ValueError("sandbox UID and GID must be numeric")
    owner = f"{uid}:{gid}"
    pending = json.loads(pending_file.read_text()) if pending_file.exists() else {}
    if not isinstance(pending, dict):
        raise ValueError(f"{pending_file}: expected pending volume records")
    existing = set(docker_output("volume", "ls", "--format", "{{.Name}}").splitlines())
    for name in json.loads(overlay.read_text())["volumes"]:
        if name not in pending:
            if name in existing:
                continue
            pending[name] = {"owner": owner, "token": uuid4().hex}
            # Persist intent before creating anything; a failed create can also be retried.
            atomic_json(pending_file, pending)
        record = pending[name]
        if not isinstance(record, dict) or not record.get("token"):
            raise ValueError(f"{pending_file}: invalid pending record for {name}")
        if record.get("owner") != owner:
            raise ValueError(
                f"{name}: pending setup requires UID:GID {record.get('owner')}; "
                f"current UID:GID is {owner}. Restore the previous IDs before retrying."
            )
        token = record["token"]
        if name not in existing:
            docker_output("volume", "create", "--label", f"{SETUP_LABEL}={token}", name)
        labels = json.loads(
            docker_output("volume", "inspect", "--format", "{{json .Labels}}", name)
        )
        if not labels or labels.get(SETUP_LABEL) != token:
            raise ValueError(f"{name}: volume does not match pending setup. Check Docker volume.")
        try:
            docker_output(
                "run", "--rm", "--pull=never", "--network=none", "--read-only", "--user=0:0",
                "--cap-drop=ALL", "--cap-add=CHOWN", "--security-opt=no-new-privileges",
                "--mount", f"type=volume,src={name},dst=/private,volume-nocopy",
                "--entrypoint", "/bin/chown", IMAGE, owner, "/private",
            )
        except ValueError as exc:
            raise ValueError(f"{name}: ownership setup failed; rerun `sandbox up`: {exc}") from exc
        del pending[name]
        atomic_json(pending_file, pending)


def running() -> tuple[str | None, str, dict[Path, tuple[str, bool]]]:
    try:
        result = docker("container", "inspect", CONTAINER)
    except FileNotFoundError:
        return None, "Docker unavailable", {}
    if result.returncode:
        if "No such container" in result.stderr or "No such object" in result.stderr:
            return None, "Sandbox stopped", {}
        return None, "Docker unavailable", {}
    container, = json.loads(result.stdout)
    if not container["State"]["Running"]:
        return None, "Sandbox stopped", {}
    mounts = {}
    for mount in container["Mounts"]:
        name = mount.get("Name", "")
        if mount["Type"] == "volume" and name.startswith(PREFIX):
            mounts[Path(mount["Destination"])] = (name, mount["RW"])
    return container["Id"], "", mounts


def status_rows(
    paths: set[Path], mounts: dict[Path, tuple[str, bool]], unavailable: str,
) -> list[tuple[str, Path]]:
    rows = []
    for path in sorted(paths | mounts.keys()):
        if unavailable:
            label = "Saved"
        elif path not in paths:
            label = "Pending removal"
        elif path not in mounts:
            label = "Pending add"
        elif mounts[path] != (volume_name(path), True):
            label = "Pending change"
        else:
            label = "Active"
        rows.append((label, path))
    return rows


def print_rows(rows: list[tuple[str, Path]], *, header: bool = False) -> None:
    width = max((len(label) for label, _ in rows), default=0)
    if header:
        print(f"{'STATUS':<{max(width, 6)}}  PATH")
        width = max(width, 6)
    for label, path in rows:
        print(f"{label:<{width}}  {display(path)}")


def show_list(paths: set[Path]) -> None:
    _, unavailable, mounts = running()
    rows = status_rows(paths, mounts, unavailable)
    if rows:
        print_rows(rows, header=True)
    else:
        print("No private directories registered.")
    if unavailable:
        print(f"{unavailable}; mount status not checked.")
    elif any(label.startswith("Pending") for label, _ in rows):
        print("\nRun `sandbox up` to apply pending changes.")


def check_launch(paths: set[Path]) -> None:
    container_id, unavailable, mounts = running()
    if container_id is None:
        hint = "Run `sandbox up` to start it." if unavailable == "Sandbox stopped" else ""
        raise ValueError(f"{unavailable}. {hint}".rstrip())
    for label, path in status_rows(paths, mounts, unavailable):
        if label != "Active":
            raise ValueError(
                f"{label}: {display(path)}. Run `sandbox up` to apply private directories."
            )
    if paths:
        result = docker(
            "exec", container_id, "sh", "-c",
            'for dir do [ -d "$dir" ] && [ -w "$dir" ] || { printf "%s\\n" "$dir"; exit 1; }; done',
            "sh", *map(str, sorted(paths)),
        )
        if result.returncode:
            detail = result.stdout.strip()
            if detail:
                raise ValueError(f"{display(Path(detail))}: not writable by the sandbox user")
            raise ValueError(result.stderr.strip() or "could not check volume permissions")
    print(container_id)


def main(argv: list[str]) -> int:
    registry, perimeter = map(Path, argv[:2])
    action, *args = argv[2:]
    try:
        if action in {"add", "remove"}:
            update(registry, perimeter, action, args)
        elif action == "list" and not args:
            show_list(load_registry(registry))
        elif action == "render":
            paths = load_registry(registry)
            model = json.load(sys.stdin)
            atomic_json(Path(args[0]), overlay_for(paths, model, registry.parent))
            print("yes" if paths else "no")
        elif action == "provision":
            with registry.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                pending_file = registry.with_name("private-dirs-pending.json")
                provision(Path(args[0]), pending_file, args[1], args[2])
        elif action == "check":
            check_launch(load_registry(registry))
        else:
            raise ValueError("usage: sandbox private-dir {add <dir>...|list|remove <dir>...}")
    except (OSError, ValueError, KeyError) as exc:
        suffix = " No changes saved." if action in {"add", "remove"} else ""
        print(f"Error: {exc}{suffix}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
