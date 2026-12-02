from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from elysian_fsd import transaction
from elysian_fsd.binary import CfsdFormatError, CfsdHeader, CfsdRootIndex
from elysian_fsd.hashing import sha256_file
from elysian_fsd.models import FsdChangeSet, FsdDocument, FsdKind, FsdSchema
from elysian_fsd.ownership import target_key
from elysian_fsd.project import FsdProject, load_project, save_project
from elysian_fsd.schema import infer_schema
from elysian_fsd.transaction import StagedArtifact, apply_artifacts


class BinaryTests(unittest.TestCase):
    def test_header_and_root_index(self) -> None:
        body = struct.pack("<QQQ", 24, 2, 3) + struct.pack("<QQQ", 0, 48, 72)
        payload = bytes(range(16)) + b"abcdefgh" + struct.pack("<Q", len(body)) + body
        header = CfsdHeader.parse(payload)
        root = CfsdRootIndex.parse(payload, header)
        self.assertEqual(header.body_length, len(body))
        self.assertEqual(root.row_count, 2)
        self.assertEqual(root.bucket_offsets, (0, 48, 72))

    def test_bad_length_is_rejected(self) -> None:
        with self.assertRaises(CfsdFormatError):
            CfsdHeader.parse(b"x" * 32)


class SchemaTests(unittest.TestCase):
    def test_uuid_keyed_object_is_a_mapping(self) -> None:
        value = {
            "d303a692-56af-45ee-9542-ea9ee45d71ca": {"nodeType": 13},
            "01e7fd05-4a56-4d9a-920e-a38b180ff15d": {"nodeType": 1},
        }
        schema = infer_schema(value, "nodes")
        self.assertEqual(schema.kind, FsdKind.MAPPING)
        self.assertEqual(schema.value_schema.kind, FsdKind.OBJECT)


class ProjectTests(unittest.TestCase):
    def test_delta_project_round_trip(self) -> None:
        document = FsdDocument(
            "types",
            "res:/staticdata/types.fsdbinary",
            "abc",
            FsdSchema("types", FsdKind.OBJECT),
            {447: {"name": "base"}},
            FsdChangeSet("types", "abc"),
        )
        document.clone_record(447, 900000)
        project = FsdProject("test", "test", 3444265, "client-3444265")
        project.change_sets["types"] = document.change_set
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "test.elysianfsdproj"
            save_project(project, path)
            loaded = load_project(path)
        self.assertEqual(loaded.change_sets["types"].changes[0].key, 900000)


class TransactionTests(unittest.TestCase):
    def test_atomic_json_retries_a_transient_replace_denial(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "state.json"
            real_replace = transaction.os.replace
            attempts = 0

            def replace_after_two_denials(source, destination) -> None:
                nonlocal attempts
                attempts += 1
                if attempts < 3:
                    raise PermissionError(5, "sharing violation")
                real_replace(source, destination)

            with (
                mock.patch.object(
                    transaction.os,
                    "replace",
                    side_effect=replace_after_two_denials,
                ),
                mock.patch.object(transaction.time, "sleep") as sleep,
            ):
                transaction.atomic_write_json(path, {"state": "active"})

            self.assertEqual(json.loads(path.read_text("utf-8"))["state"], "active")
            self.assertEqual(attempts, 3)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.02, 0.04])
            self.assertFalse(list(path.parent.glob(f".{path.name}.*.tmp")))

    def test_interrupted_version_two_journal_recovers_from_entry_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root / "runtime"
            target = root / "target.bin"
            staged = root / "staged.bin"
            target.write_bytes(b"old")
            staged.write_bytes(b"new")
            artifact = StagedArtifact(
                "target",
                target,
                staged,
                sha256_file(staged),
            )

            def interrupt(_index, _artifact) -> None:
                raise KeyboardInterrupt

            with mock.patch.object(transaction, "SHARED_RUNTIME_ROOT", runtime):
                with self.assertRaises(KeyboardInterrupt):
                    apply_artifacts([artifact], failure_injector=interrupt)

                self.assertEqual(target.read_bytes(), b"new")
                transaction_roots = list((runtime / "transactions").iterdir())
                self.assertEqual(len(transaction_roots), 1)
                transaction_root = transaction_roots[0]
                journal = json.loads(
                    (transaction_root / "journal.json").read_text("utf-8")
                )
                self.assertEqual(journal["version"], 2)
                self.assertNotIn("entries", journal)
                self.assertEqual(
                    len(list((transaction_root / "entries").glob("*.json"))),
                    1,
                )

                recovered = transaction.recover_incomplete_transactions(
                    [target.parent]
                )

            self.assertEqual(recovered, [transaction_root.name])
            self.assertEqual(target.read_bytes(), b"old")
            self.assertFalse(transaction_root.exists())

    def test_version_one_journal_recovery_remains_supported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root / "runtime"
            transaction_root = runtime / "transactions" / "legacy"
            transaction_root.mkdir(parents=True)
            target = root / "target.bin"
            target.write_bytes(b"new")
            backup = transaction_root / "0000.backup"
            backup.write_bytes(b"old")
            journal = {
                "version": 1,
                "kind": "apply",
                "state": "active",
                "entries": [
                    {
                        "target": str(target),
                        "backup": backup.name,
                        "beforeExisted": True,
                        "beforeSha256": sha256_file(backup),
                        "pending": str(root / ".target.bin.pending"),
                    }
                ],
            }
            (transaction_root / "journal.json").write_text(
                json.dumps(journal),
                encoding="utf-8",
            )

            with mock.patch.object(transaction, "SHARED_RUNTIME_ROOT", runtime):
                recovered = transaction.recover_incomplete_transactions(
                    [target.parent]
                )

            self.assertEqual(recovered, ["legacy"])
            self.assertEqual(target.read_bytes(), b"old")
            self.assertFalse(transaction_root.exists())

    def test_identical_target_is_verified_without_copying(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "target.bin"
            staged = root / "staged.bin"
            target.write_bytes(b"already installed")
            staged.write_bytes(b"already installed")
            artifact = StagedArtifact(
                "same",
                target,
                staged,
                sha256_file(staged),
            )
            progress = []

            with mock.patch(
                "elysian_fsd.transaction.shutil.copy2",
                side_effect=AssertionError("identical target must not be copied"),
            ):
                apply_artifacts(
                    [artifact],
                    progress_callback=lambda current, total, item: progress.append(
                        (current, total, item.logical_name)
                    ),
                )

            self.assertEqual(target.read_bytes(), b"already installed")
            self.assertEqual(progress, [(1, 1, "same")])

    def test_failure_rolls_back_every_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.txt"
            second = root / "second.txt"
            stage_first = root / "first.new"
            stage_second = root / "second.new"
            first.write_text("old-first", "utf-8")
            second.write_text("old-second", "utf-8")
            stage_first.write_text("new-first", "utf-8")
            stage_second.write_text("new-second", "utf-8")
            artifacts = [
                StagedArtifact("first", first, stage_first, sha256_file(stage_first)),
                StagedArtifact("second", second, stage_second, sha256_file(stage_second)),
            ]

            def fail(index, _artifact):
                if index == 1:
                    raise RuntimeError("injected")

            with self.assertRaises(RuntimeError):
                apply_artifacts(artifacts, failure_injector=fail)
            self.assertEqual(first.read_text("utf-8"), "old-first")
            self.assertEqual(second.read_text("utf-8"), "old-second")

    def test_every_apply_phase_rolls_back(self) -> None:
        phases = (
            ("client-resource", "client", False, False),
            ("server-data", "server", False, True),
            ("resfileindex", "client", True, True),
            ("prefetch-index", "client", True, True),
            ("client-manifest:manifest.dat", "client", False, True),
        )
        for failure_index in range(len(phases)):
            with self.subTest(failure_index=failure_index):
                with tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    artifacts = []
                    originals: dict[Path, str | None] = {}
                    for number, (name, scope, index_file, existed) in enumerate(phases):
                        target = root / f"{number:02d}.bin"
                        staged = root / f"{number:02d}.new"
                        if existed:
                            target.write_text(f"old-{name}", "utf-8")
                            originals[target] = target.read_text("utf-8")
                        else:
                            originals[target] = None
                        staged.write_text(f"new-{name}", "utf-8")
                        artifacts.append(
                            StagedArtifact(
                                name,
                                target,
                                staged,
                                sha256_file(staged),
                                scope,
                                index_file,
                            )
                        )

                    def fail(index, _artifact):
                        if index == failure_index:
                            raise RuntimeError("phase fault")

                    with self.assertRaises(RuntimeError):
                        apply_artifacts(artifacts, failure_injector=fail)
                    for target, original in originals.items():
                        if original is None:
                            self.assertFalse(target.exists())
                        else:
                            self.assertEqual(target.read_text("utf-8"), original)

    def test_client_manifest_is_published_after_resource_indexes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            definitions = (
                ("client-manifest:manifest.dat", False),
                ("client-index:resfileindex_prefetch.txt", True),
                ("client-index:resfileindex.txt", True),
                ("client-resource:res:/asset.red", False),
            )
            artifacts = []
            for number, (name, index_file) in enumerate(definitions):
                target = root / f"{number}.target"
                staged = root / f"{number}.staged"
                staged.write_text(name, "utf-8")
                artifacts.append(
                    StagedArtifact(
                        name,
                        target,
                        staged,
                        sha256_file(staged),
                        "client",
                        index_file,
                    )
                )
            applied = []

            apply_artifacts(
                artifacts,
                progress_callback=lambda _current, _total, artifact: applied.append(
                    artifact.logical_name
                ),
            )

            self.assertEqual(applied[-1], "client-manifest:manifest.dat")
            self.assertLess(
                applied.index("client-index:resfileindex.txt"),
                applied.index("client-manifest:manifest.dat"),
            )


class OwnershipTests(unittest.TestCase):
    def test_repository_and_server_paths_share_target_key(self) -> None:
        repository = Path(__file__).resolve().parents[3]
        self.assertEqual(
            target_key(repository),
            target_key(repository / "server"),
        )


if __name__ == "__main__":
    unittest.main()
