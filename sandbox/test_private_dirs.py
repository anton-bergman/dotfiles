"""Offline regression tests for the host registry and mount lifecycle."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from private_dirs import (
    PREFIX,
    SETUP_LABEL,
    atomic_json,
    check_launch,
    load_registry,
    overlay_for,
    provision,
    show_list,
    update,
    volume_name,
)


class PrivateDirectoriesTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.dev = self.home / "dev"
        self.project = self.dev / "project"
        self.project.mkdir(parents=True)
        self.modules = self.project / "node_modules"
        self.target = self.project / "target"
        self.config = self.home / "config"
        self.config.mkdir()
        self.registry = self.config / "private-dirs.json"
        self.perimeter = self.config / "perimeter.conf"
        self.perimeter.write_text(f"{self.dev}:rw\n")
        self.model = {"services": {"sandbox": {"volumes": [
            {"type": "volume", "source": "sandbox-home", "target": str(self.home)},
            {"type": "bind", "source": str(self.dev), "target": str(self.dev)},
        ]}}}

    def register(self, action: str, *paths: Path) -> str:
        with redirect_stdout(io.StringIO()) as out, patch("private_dirs.docker") as docker:
            update(self.registry, self.perimeter, action, list(map(str, paths)))
        docker.assert_not_called()
        return out.getvalue()

    def test_registry_multiple_targets_and_idempotence(self) -> None:
        nested = self.project / "frontend"
        nested.mkdir()
        child = nested / "node_modules"
        output = self.register("add", self.modules, child, self.target)
        self.assertIn("Registered", output)
        self.assertIn("Run `sandbox up`", output)
        self.assertEqual(load_registry(self.registry), {self.modules, child, self.target})
        self.assertFalse(self.modules.exists())
        self.assertIn("Already registered", self.register("add", self.modules))
        self.assertIn("Unregistered", self.register("remove", self.target))
        self.assertIn("No changes saved.", self.register("remove", self.target))

    def test_registry_batch_never_partially_saves(self) -> None:
        self.modules.mkdir()
        self.register("add", self.modules)
        with self.assertRaisesRegex(ValueError, "already covered"):
            self.register("add", self.target, self.modules / "cache")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            self.register("add", self.target, self.project / "missing" / "cache")
        self.assertEqual(load_registry(self.registry), {self.modules})

    def test_registry_rejects_non_directories_symlinks_and_protected_paths(self) -> None:
        self.target.write_text("file")
        symlink = self.project / "alias"
        symlink.symlink_to(self.dev, target_is_directory=True)
        ro = self.project / "readonly"
        ro.mkdir()
        self.perimeter.write_text(f"{self.dev}:rw\n{ro}:ro\n")
        for path, error in (
            (self.target, "not a directory"), (symlink, "symlink"), (symlink / "cache", "symlink"),
            (ro / "cache", "writable perimeter"), (self.dev, "writable perimeter"),
            (self.project / ".git", "unsafe"), (self.home / "outside", "writable perimeter"),
            (self.project / ".." / "cache", "without traversal"),
        ):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, error):
                self.register("add", path)
        self.assertFalse(self.registry.exists())

    def test_registry_cli_relative_and_absolute_paths_match(self) -> None:
        launcher = Path(__file__).parent / "bin" / "sandbox"
        config = self.home / ".config" / "sandbox"
        config.mkdir(parents=True)
        (config / "perimeter.conf").write_text(f"{self.dev}:rw\n")
        env = {**os.environ, "HOME": str(self.home), "DOTFILES_DIR": str(launcher.parents[2])}
        command = ["bash", str(launcher), "private-dir"]
        for action, path, message in (
            ("add", "node_modules", "Registered"),
            ("add", str(self.modules), "Already registered"),
            ("remove", str(self.modules), "Unregistered"),
        ):
            result = subprocess.run(
                [*command, action, path], cwd=self.project, env=env,
                capture_output=True, text=True, check=True,
            )
            self.assertIn(message, result.stdout)
        self.assertEqual(load_registry(config / "private-dirs.json"), set())

    def test_launch_cli_applies_and_removes_mounts_only_on_up(self) -> None:
        launcher = Path(__file__).parent / "bin" / "sandbox"
        config = self.home / ".config" / "sandbox"
        config.mkdir(parents=True)
        (config / "perimeter.conf").write_text(f"{self.dev}:rw\n")
        (config / "routes.json").write_text("{}")
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        colima = bin_dir / "colima"
        colima.write_text("#!/bin/sh\nexit 0\n")
        colima.chmod(0o700)
        docker = bin_dir / "docker"
        docker.write_text('''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
config = Path.home() / ".config" / "sandbox"
state = config / "fake-running-mounts.json"
volume_state = config / "fake-volumes.json"
labels = json.loads(volume_state.read_text()) if volume_state.exists() else {}
if args[0] == "compose" and "config" in args:
    print(os.environ["TEST_COMPOSE_MODEL"])
elif args[0] == "compose" and "up" in args:
    model = json.loads((config / "compose.private-dirs.json").read_text())
    volumes = model['services']['sandbox']['volumes']
    mounts = [{"Type": "volume", "Name": v["source"], "Destination": v["target"],
               "RW": True} for v in volumes]
    state.write_text(json.dumps(mounts))
elif args[:2] == ["container", "inspect"]:
    print(json.dumps([{"Id": "container-id", "State": {"Running": True},
                       "Mounts": json.loads(state.read_text()) if state.exists() else []}]))
elif args[:2] == ["volume", "ls"]:
    print(*labels, sep="\\n")
elif args[:2] == ["volume", "create"]:
    key, token = args[-2].split("=", 1)
    labels[args[-1]] = {key: token}
    volume_state.write_text(json.dumps(labels))
elif args[:2] == ["volume", "inspect"]:
    print(json.dumps(labels[args[-1]]))
elif args[0] == "run":
    failure = config / "fake-helper-failed"
    if not failure.exists():
        failure.touch()
        sys.exit("simulated ownership helper failure")
elif args[:2] == ["image", "inspect"]:
    pass
elif args[0] == "exec" and args[-1] == "bash" and "container-id" in args:
    print("launched")
elif args[:2] == ["exec", "container-id"]:
    pass
else:
    sys.exit(f"Unexpected Docker command: {args}")
''')
        docker.chmod(0o700)
        env = {
            **os.environ, "HOME": str(self.home), "DOTFILES_DIR": str(launcher.parents[2]),
            "PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_TOKEN": "placeholder",
            "TEST_COMPOSE_MODEL": json.dumps(self.model),
        }

        def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["bash", str(launcher), *args], cwd=self.project, env=env,
                capture_output=True, text=True, check=check,
            )

        run("private-dir", "add", "node_modules")
        self.assertIn("Pending add", run("shell", check=False).stderr)
        failed = run("up", check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("ownership setup failed", failed.stderr)
        self.assertFalse((config / "fake-running-mounts.json").exists())
        run("up")
        self.assertIn("Active", run("private-dir", "list").stdout)
        self.assertEqual(run("shell").stdout, "launched\n")
        run("private-dir", "remove", "node_modules")
        self.assertIn("Pending removal", run("shell", check=False).stderr)
        run("up")
        self.assertEqual(run("shell").stdout, "launched\n")

    def test_compose_uses_persistent_distinct_volumes_without_copying(self) -> None:
        paths = {self.modules, self.target}
        model = overlay_for(paths, self.model, self.config)
        self.assertEqual(model, overlay_for(paths, self.model, self.config))
        entries = model["services"]["sandbox"]["volumes"]
        self.assertEqual({entry["target"] for entry in entries}, set(map(str, paths)))
        self.assertEqual(len(model["volumes"]), 2)
        for entry in entries:
            self.assertEqual(entry["volume"], {"nocopy": True})
            self.assertEqual(model["volumes"][entry["source"]], {
                "external": True, "name": entry["source"],
            })
        self.assertEqual(overlay_for(set(), self.model, self.config)["volumes"], {})

    def test_compose_rejects_replaced_protected_or_exposed_config_mounts(self) -> None:
        volumes = self.model["services"]["sandbox"]["volumes"]
        volumes.append({
            "type": "bind", "source": str(self.target), "target": str(self.target),
            "read_only": True,
        })
        with self.assertRaisesRegex(ValueError, "writable perimeter"):
            overlay_for({self.target}, self.model, self.config)
        with self.assertRaisesRegex(ValueError, "conflicts with mount"):
            overlay_for({self.project}, self.model, self.config)
        volumes.append({"type": "bind", "source": str(self.config), "target": "/config"})
        with self.assertRaisesRegex(ValueError, "configuration is inside"):
            overlay_for({self.modules}, self.model, self.config)

    def test_compose_provisions_new_volume_only_with_no_checkout_access(self) -> None:
        paths = {self.modules, self.target}
        overlay = self.config / "overlay.json"
        pending_file = self.config / "pending.json"
        atomic_json(overlay, overlay_for(paths, self.model, self.config))
        fresh, existing = volume_name(self.target), volume_name(self.modules)
        token = UUID(int=1)
        labels = json.dumps({SETUP_LABEL: token.hex})
        responses = [f"{existing}\n", "", labels, ""]
        with (
            patch("private_dirs.uuid4", return_value=token),
            patch("private_dirs.docker_output", side_effect=responses) as cli,
        ):
            provision(overlay, pending_file, "1000", "1000")
        self.assertEqual(len(cli.call_args_list), 4)
        self.assertEqual(cli.call_args_list[1].args, (
            "volume", "create", "--label", f"{SETUP_LABEL}={token.hex}", fresh,
        ))
        self.assertEqual(json.loads(pending_file.read_text()), {})
        args = cli.call_args_list[3].args
        self.assertIn("--network=none", args)
        self.assertEqual(args.count("--mount"), 1)
        self.assertIn(f"type=volume,src={fresh},dst=/private,volume-nocopy", args)
        self.assertNotIn(str(self.project), " ".join(args))
        self.assertEqual(args[-2:], ("1000:1000", "/private"))

    def test_provision_retries_interrupted_ownership_then_leaves_volume_alone(self) -> None:
        name = volume_name(self.target)
        overlay = self.config / "overlay.json"
        pending_file = self.config / "pending.json"
        atomic_json(overlay, overlay_for({self.target}, self.model, self.config))
        token = UUID(int=1)
        labels = json.dumps({SETUP_LABEL: token.hex})
        with (
            patch("private_dirs.uuid4", return_value=token),
            patch("private_dirs.docker_output", side_effect=["", "", labels, ValueError("failed")]),
            self.assertRaisesRegex(ValueError, "ownership setup failed; rerun `sandbox up`"),
        ):
            provision(overlay, pending_file, "1000", "1000")
        self.assertEqual(json.loads(pending_file.read_text()), {
            name: {"owner": "1000:1000", "token": token.hex},
        })
        with patch("private_dirs.docker_output", side_effect=[f"{name}\n", labels, ""]) as cli:
            provision(overlay, pending_file, "1000", "1000")
        self.assertEqual([call.args[:2] for call in cli.call_args_list], [
            ("volume", "ls"), ("volume", "inspect"), ("run", "--rm"),
        ])
        self.assertEqual(json.loads(pending_file.read_text()), {})
        with patch("private_dirs.docker_output", return_value=f"{name}\n") as cli:
            provision(overlay, pending_file, "1000", "1000")
        cli.assert_called_once_with("volume", "ls", "--format", "{{.Name}}")

    def test_provision_rejects_replaced_volume_and_changed_owner(self) -> None:
        name = volume_name(self.target)
        overlay = self.config / "overlay.json"
        pending_file = self.config / "pending.json"
        atomic_json(overlay, overlay_for({self.target}, self.model, self.config))
        record = {name: {"owner": "1000:1000", "token": "original"}}
        atomic_json(pending_file, record)
        for uid, labels, error, calls in (
            ("1000", "null", "does not match pending setup", 2),
            ("1000", json.dumps({SETUP_LABEL: "different"}), "does not match pending setup", 2),
            ("1001", json.dumps({SETUP_LABEL: "original"}), "requires UID:GID 1000:1000", 1),
        ):
            with (
                self.subTest(uid=uid, labels=labels),
                patch("private_dirs.docker_output", side_effect=[f"{name}\n", labels]) as cli,
                self.assertRaisesRegex(ValueError, error),
            ):
                provision(overlay, pending_file, uid, "1000")
            self.assertEqual(cli.call_count, calls)
            self.assertEqual(json.loads(pending_file.read_text()), record)

    def test_launch_blocks_global_pending_add_removal_and_wrong_volume(self) -> None:
        for paths, mounts, label in (
            ({self.modules}, {}, "Pending add"),
            (set(), {self.modules: (volume_name(self.modules), True)}, "Pending removal"),
            ({self.modules}, {self.modules: (PREFIX + "wrong", True)}, "Pending change"),
            ({self.modules}, {self.modules: (volume_name(self.modules), False)}, "Pending change"),
        ):
            with (
                self.subTest(label=label),
                patch("private_dirs.running", return_value=("container-id", "", mounts)),
                self.assertRaisesRegex(ValueError, f"{label}:.*sandbox up"),
            ):
                check_launch(paths)

    def test_launch_checks_writable_mounts_as_container_user(self) -> None:
        mounts = {self.modules: (volume_name(self.modules), True)}
        with (
            patch("private_dirs.running", return_value=("container-id", "", mounts)),
            patch("private_dirs.docker") as cli,
            redirect_stdout(io.StringIO()) as out,
        ):
            cli.return_value = subprocess.CompletedProcess([], 0, "", "")
            check_launch({self.modules})
            self.assertEqual(out.getvalue(), "container-id\n")
            self.assertEqual(cli.call_args.args[:2], ("exec", "container-id"))
            self.assertNotIn("--user", cli.call_args.args)
            cli.return_value = subprocess.CompletedProcess([], 1, f"{self.modules}\n", "")
            with self.assertRaisesRegex(ValueError, "not writable"):
                check_launch({self.modules})

    def test_launch_unregistered_works_and_list_handles_daemon_offline(self) -> None:
        with (
            patch("private_dirs.running", return_value=("container-id", "", {})),
            redirect_stdout(io.StringIO()) as out,
        ):
            check_launch(set())
        self.assertEqual(out.getvalue(), "container-id\n")
        for state in ("Docker unavailable", "Sandbox stopped"):
            with (
                patch("private_dirs.running", return_value=(None, state, {})),
                redirect_stdout(io.StringIO()) as out,
            ):
                show_list({self.modules})
            self.assertIn("Saved", out.getvalue())
            self.assertIn(f"{state}; mount status not checked.", out.getvalue())

    def test_launch_list_detects_pending_removal_from_docker_inspect(self) -> None:
        data = [{"Id": "container-id", "State": {"Running": True}, "Mounts": [
            {"Type": "volume", "Name": volume_name(self.target),
             "Destination": str(self.target), "RW": True},
            {"Type": "bind", "Destination": str(self.dev), "RW": True},
        ]}]
        with (
            patch("private_dirs.docker", return_value=subprocess.CompletedProcess(
                [], 0, json.dumps(data), "",
            )),
            redirect_stdout(io.StringIO()) as out,
        ):
            show_list({self.modules})
        self.assertIn("Pending removal", out.getvalue())
        self.assertIn("Pending add", out.getvalue())
        self.assertIn("Run `sandbox up`", out.getvalue())
