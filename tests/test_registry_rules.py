#!/usr/bin/env python3
"""Registry 共享规则与脚本单测（无需控制仓库/go-tuf）。"""
import contextlib
import hashlib
import io
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_catalog  # noqa: E402
import check_registration  # noqa: E402
import discover  # noqa: E402
import registry_rules as rules  # noqa: E402
import tuf_publish  # noqa: E402
import verify_control  # noqa: E402
import verify_package  # noqa: E402
import verify_release  # noqa: E402


def _make_png(width=16, height=16, color=(0x20, 0x80, 0xE0, 0xFF)):
    def chunk(ctype, body):
        crc = zlib.crc32(ctype + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    row = b"\x00" + bytes(color) * width
    idat = zlib.compress(row * height)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def _make_zip(files, *, extra_infos=None, compression=zipfile.ZIP_DEFLATED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        for info, data in extra_infos or []:
            zf.writestr(info, data)
    return buf.getvalue()


def _storage_manifest(**overrides):
    manifest = {
        "schema_version": 1,
        "kind": "expand",
        "id": "s3-plugin",
        "name": "S3 Storage",
        "type": "Storage",
        "version": "1.0.0",
        "mode": "managed",
        "protocol_version": "1",
        "storage_type": "s3",
        "storage_protocol_version": "1",
        "transport": {"protocol": "grpc", "version": "1", "security": "mtls"},
        "runtime": {
            "env_type": "binary",
            "command": "bin/worker.exe",
            "args": ["--bootstrap-stdin", "--port", "${PORT}"],
        },
        "health": {"path": "", "interval_sec": 15, "timeout_sec": 5, "ready_timeout_sec": 120},
        "compatibility": {"min_service_version": "1.5.0", "max_service_version": "2.0.0"},
        "config_schema": "config.schema.json",
    }
    manifest.update(overrides)
    return manifest


def _storage_zip(manifest=None, files=None, icon=None):
    m = manifest if manifest is not None else _storage_manifest()
    # 默认 Schema 的 driver_type 与清单 storage_type 一致（规范化后）。
    schema = {
        "schema_version": 1,
        "driver_type": str(m.get("storage_type", "")).strip().lower(),
        "auth_mode": "static",
        "location_contract_version": 1,
        "location_guards": [],
        "root": {"supported": True, "required": False},
        "fields": [{"name": "bucket"}],
        "groups": [{"name": "basic"}],
    }
    all_files = {
        "manifest.json": json.dumps(m, ensure_ascii=False),
        "bin/worker.exe": b"binary",
        "config.schema.json": json.dumps(schema, ensure_ascii=False).encode("utf-8"),
    }
    all_files.update(files or {})
    if icon is not None:
        all_files["icon.png"] = icon
    return _make_zip(all_files)


def _external_manifest(**overrides):
    manifest = {
        "schema_version": 1,
        "kind": "expand",
        "id": "demo-ext",
        "name": "Demo External",
        "type": "ImageTextToVector",
        "version": "1.0.0",
        "mode": "external",
        "protocol_version": "1",
        "health": {"path": "/model/status", "interval_sec": 15},
        "compatibility": {"min_service_version": "1.0.0"},
    }
    manifest.update(overrides)
    return manifest


def _external_zip(manifest=None, files=None, icon=None):
    m = manifest if manifest is not None else _external_manifest()
    all_files = {"manifest.json": json.dumps(m, ensure_ascii=False)}
    all_files.update(files or {})
    if icon is not None:
        all_files["icon.png"] = icon
    return _make_zip(all_files)


def _external_registration(plugin_id="demo-ext", version="1.0.0"):
    file = f"{plugin_id}-{version}-any-any.zip"
    return {
        "plugin_id": plugin_id,
        "repo": f"Lumichera/{plugin_id}",
        "schema_version": 1,
        "type": "ImageTextToVector",
        "name": "Demo External",
        "description": "Demo external plugin.",
        "author": "Lumichera",
        "versions": [
            {
                "version": version,
                "tag": f"v{version}",
                "mode": "external",
                "commit_sha": "a" * 40,
                "release_id": 1,
                "prerelease": False,
                "approved": False,
                "assets": [
                    {
                        "file": file,
                        "asset_id": 2,
                        "download_url": (
                            f"https://github.com/Lumichera/{plugin_id}/releases/download/"
                            f"v{version}/{file}"
                        ),
                        "sha256": "b" * 64,
                        "size": 128,
                        "os": "any",
                        "arch": "any",
                        "min_service_version": "",
                        "max_service_version": None,
                    }
                ],
            }
        ],
        "revocations": [],
    }


def _storage_registration(plugin_id="s3-plugin", version="1.0.0"):
    file = f"{plugin_id}-{version}-linux-amd64.zip"
    return {
        "plugin_id": plugin_id,
        "repo": f"Lumichera/{plugin_id}",
        "schema_version": 1,
        "type": "Storage",
        "name": "S3 Storage",
        "description": "Demo storage plugin.",
        "author": "Lumichera",
        "versions": [
            {
                "version": version,
                "tag": f"v{version}",
                "mode": "managed",
                "commit_sha": "a" * 40,
                "release_id": 1,
                "prerelease": False,
                "approved": False,
                "storage_type": "s3",
                "storage_protocol_version": "1",
                "transport": {
                    "protocol": "grpc",
                    "version": "1",
                    "security": "mtls",
                },
                "assets": [
                    {
                        "file": file,
                        "asset_id": 2,
                        "download_url": (
                            f"https://github.com/Lumichera/{plugin_id}/releases/download/"
                            f"v{version}/{file}"
                        ),
                        "sha256": "b" * 64,
                        "size": 128,
                        "os": "linux",
                        "arch": "amd64",
                        "min_service_version": "1.5.0",
                        "max_service_version": "2.0.0",
                    }
                ],
            }
        ],
        "revocations": [],
    }


def _media_manifest(**overrides):
    manifest = {
        "schema_version": 1,
        "kind": "expand",
        "id": "media-ffmpeg",
        "name": "FFmpeg Media",
        "type": "MediaProcessing",
        "version": "1.0.0",
        "mode": "managed",
        "protocol_version": "1",
        "media_protocol_version": "1",
        "transport": {"protocol": "grpc", "version": "1", "security": "mtls"},
        "runtime": {
            "env_type": "binary",
            "command": "media-plugin.exe",
            "args": ["--port", "${PORT}", "--bootstrap-stdin"],
            "check_args": ["--check"],
            "required_files": ["media-plugin.exe", "avcodec-61.dll"],
            "auto_start": True,
        },
        "health": {"interval_sec": 15, "timeout_sec": 5, "ready_timeout_sec": 30},
        "compatibility": {"min_service_version": "1.5.0"},
    }
    manifest.update(overrides)
    return manifest


def _media_zip(manifest=None, files=None):
    m = manifest if manifest is not None else _media_manifest()
    all_files = {
        "manifest.json": json.dumps(m, ensure_ascii=False),
        "media-plugin.exe": b"binary",
        "avcodec-61.dll": b"dll",
    }
    all_files.update(files or {})
    return _make_zip(all_files)


def _media_registration(plugin_id="media-ffmpeg", version="1.0.0"):
    file = f"{plugin_id}-{version}-windows-amd64.zip"
    reg = _storage_registration(plugin_id=plugin_id, version=version)
    reg.update(type="MediaProcessing", name="FFmpeg Media", description="Demo media plugin.")
    v = reg["versions"][0]
    for key in ("storage_type", "storage_protocol_version"):
        v.pop(key)
    v["media_protocol_version"] = "1"
    asset = v["assets"][0]
    asset.update(
        file=file,
        os="windows",
        arch="amd64",
        min_service_version="1.5.0",
        max_service_version=None,
        download_url=(
            f"https://github.com/Lumichera/{plugin_id}/releases/download/"
            f"v{version}/{file}"
        ),
    )
    return reg


def _write_yaml(tmpdir, name, data):
    path = Path(tmpdir) / name
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return str(path)


class SemverTests(unittest.TestCase):
    def test_strict_vs_manifest_semver_and_precedence(self):
        self.assertIsNotNone(rules.parse_strict_semver("1.0.0-alpha.1"))
        self.assertIsNone(rules.parse_strict_semver("v1.0.0"))
        self.assertIsNone(rules.parse_strict_semver("1.0.0+build"))
        self.assertIsNone(rules.parse_strict_semver(" 1.0.0"))
        self.assertIsNone(rules.parse_strict_semver(1))
        self.assertIsNotNone(rules.parse_manifest_semver(" v1.5.0-alpha.1+build.7 "))
        self.assertLess(
            rules.parse_manifest_semver("1.5.0-alpha.1"),
            rules.parse_manifest_semver("1.5.0"),
        )
        self.assertLess(
            rules.parse_manifest_semver("1.5.0-alpha.1"),
            rules.parse_manifest_semver("1.5.0-alpha.beta"),
        )
        self.assertEqual(
            rules.parse_manifest_semver("v1.5.0+abc"),
            rules.parse_manifest_semver("1.5.0+xyz"),
        )

    def test_bound_pair_and_strict_types(self):
        self.assertEqual(rules.validate_bound_pair("", None, label="x"), [])
        self.assertEqual(rules.validate_bound_pair("1.0.0", "1.0.0", label="x"), [])
        self.assertTrue(rules.validate_bound_pair("2.0.0", "1.0.0", label="x"))
        self.assertTrue(rules.validate_bound_pair(1, None, label="x"))
        self.assertTrue(rules.validate_bound_pair("v1.0.0", None, label="x"))
        self.assertFalse(rules.is_strict_int(True))
        self.assertFalse(rules.is_strict_int("1"))
        self.assertTrue(rules.is_strict_int(1))


class ManifestValidationTests(unittest.TestCase):
    def test_valid_storage_and_external_packages(self):
        manifest, info = rules.validate_package_zip(
            _storage_zip(),
            plugin_id="s3-plugin",
            version="1.0.0",
            reg_type="Storage",
            reg_name="S3 Storage",
            reg_mode="managed",
        )
        self.assertEqual(manifest["storage_type"], "s3")
        self.assertEqual(info["storage_type"], "s3")
        self.assertEqual(info["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})
        manifest, info = rules.validate_package_zip(
            _external_zip(icon=_make_png()),
            plugin_id="demo-ext",
            version="1.0.0",
            reg_type="ImageTextToVector",
            reg_name="Demo External",
            reg_mode="external",
        )
        self.assertIsNone(info["storage_type"])
        self.assertEqual(
            info["icon_sha256"], hashlib.sha256(_make_png()).hexdigest()
        )

    def test_common_manifest_constraints(self):
        cases = [
            (_storage_manifest(protocol_version=1), "protocol_version"),
            (_storage_manifest(protocol_version=" "), "protocol_version"),
            (_storage_manifest(kind="other"), "kind"),
            (_storage_manifest(schema_version=True), "schema_version"),
            (_storage_manifest(name="x" * 33), "name"),
            (_storage_manifest(type="Backup"), "Backup"),
            (_storage_manifest(version="v1.0.0"), "version"),
            (_storage_manifest(name=123), "name"),
        ]
        for manifest, label in cases:
            with self.subTest(label=label):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(
                        _storage_zip(manifest),
                        plugin_id=manifest.get("id"),
                        version="1.0.0",
                    )

    def test_type_mode_pairs(self):
        for typ, mode in (("FaceDetect", "managed"), ("ImageTextToVector", "managed"), ("GeoDetect", "managed")):
            with self.subTest(typ=typ):
                manifest = _external_manifest(type=typ, mode=mode)
                with self.assertRaisesRegex(rules.RegistryRuleError, "ErrManagedNonStorage"):
                    rules.validate_package_zip(_external_zip(manifest), plugin_id="demo-ext", version="1.0.0")
        m = _storage_manifest(mode="external")
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(_storage_zip(m), plugin_id="s3-plugin", version="1.0.0")
        m = _external_manifest(type="Backup")
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(_external_zip(m), plugin_id="demo-ext", version="1.0.0")

    def test_storage_field_rules(self):
        cases = []
        cases.append((_storage_manifest(storage_type="local"), "local"))
        cases.append((_storage_manifest(storage_type="1bad"), "storage_type"))
        cases.append((_storage_manifest(storage_type=123), "storage_type"))
        cases.append((_storage_manifest(storage_protocol_version="2"), "storage_protocol_version"))
        cases.append((_storage_manifest(storage_protocol_version=1), "storage_protocol_version"))
        cases.append((_storage_manifest(transport="grpc/1/mtls"), "transport"))
        cases.append((_storage_manifest(transport={"protocol": "http", "version": "1", "security": "mtls"}), "transport"))
        cases.append((_storage_manifest(transport={"protocol": "grpc", "version": "1"}), "transport"))
        cases.append((_storage_manifest(storage_drivers=["s3"]), "storage_drivers"))
        for manifest, label in cases:
            with self.subTest(label=label):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(_storage_zip(manifest), plugin_id="s3-plugin", version="1.0.0")
        # 去首尾空白/小写规范化
        manifest, info = rules.validate_package_zip(
            _storage_zip(_storage_manifest(
                storage_type="  S3-Driver ",
                transport={"protocol": " GRPC ", "version": " 1 ", "security": " MTLS "},
            )),
            plugin_id="s3-plugin",
            version="1.0.0",
        )
        self.assertEqual(info["storage_type"], "s3-driver")
        self.assertEqual(info["transport"]["protocol"], "grpc")

    def test_external_forbidden_fields(self):
        for extra in (
            {"storage_type": "s3"},
            {"storage_protocol_version": "1"},
            {"transport": {"protocol": "grpc", "version": "1", "security": "mtls"}},
            {"config_schema": "config.schema.json"},
            {"runtime": {"env_type": "binary"}},
        ):
            manifest = _external_manifest(**extra)
            with self.subTest(extra=list(extra)):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(
                        _external_zip(manifest, files={"config.schema.json": b"{}"}),
                        plugin_id="demo-ext",
                        version="1.0.0",
                    )

    def test_storage_runtime_rules(self):
        bad_runtimes = [
            {"command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"]},  # env_type missing
            {"env_type": "binary", "command": "bin/missing.exe", "args": ["--bootstrap-stdin", "${PORT}"]},
            {"env_type": "binary", "command": "/abs/worker", "args": ["--bootstrap-stdin", "${PORT}"]},
            {"env_type": "binary", "command": "../worker", "args": ["--bootstrap-stdin", "${PORT}"]},
            {"env_type": "system", "command": "bin/worker", "args": ["--bootstrap-stdin", "${PORT}"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["${PORT}"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}", "--token", "x"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}", "-token", "x"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}", "--token=x"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}", "--token", "${TOKEN}"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}", "--service-url", "http://x"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}", "--register"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "auto_start": False},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "auto_start": 1},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "required_files": ["missing.dat"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "workdir": "../out"},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "check_args": ["${PORT}"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "check_args": ["--token", "x"]},
            {"env_type": "binary", "command": "bin/worker.exe", "args": ["--bootstrap-stdin", "${PORT}"], "check_args": "x"},
        ]
        for rt in bad_runtimes:
            with self.subTest(rt=rt):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(
                        _storage_zip(_storage_manifest(runtime=rt)),
                        plugin_id="s3-plugin",
                        version="1.0.0",
                    )
        good = {
            "env_type": " binary ",
            "command": "bin/worker.exe",
            "args": ["--bootstrap-stdin", "--port", "${PORT}"],
            "auto_start": True,
            "check_args": ["--check"],
            "required_files": ["bin/worker.exe"],
            "workdir": ".",
        }
        rules.validate_package_zip(
            _storage_zip(_storage_manifest(runtime=good)),
            plugin_id="s3-plugin",
            version="1.0.0",
        )

    def test_media_processing_package_rules(self):
        manifest, info = rules.validate_package_zip(
            _media_zip(),
            plugin_id="media-ffmpeg",
            version="1.0.0",
            reg_type="MediaProcessing",
            reg_name="FFmpeg Media",
            reg_mode="managed",
        )
        self.assertEqual(info["media_protocol_version"], "1")
        self.assertIsNone(info["storage_type"])
        self.assertEqual(info["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})
        # Storage 包不带 media 字段
        _, st_info = rules.validate_package_zip(_storage_zip(), plugin_id="s3-plugin", version="1.0.0")
        self.assertIsNone(st_info["media_protocol_version"])

        def runtime(**kw):
            rt = _media_manifest()["runtime"]
            rt.update(kw)
            return rt

        bad_cases = {
            "missing-media-version": {"media_protocol_version": None},
            "media-version-2": {"media_protocol_version": "2"},
            "media-version-int": {"media_protocol_version": 1},
            "missing-transport": {"transport": None},
            "bad-transport": {"transport": {"protocol": "http", "version": "1", "security": "mtls"}},
            "storage-type": {"storage_type": "s3"},
            "storage-protocol": {"storage_protocol_version": "1"},
            "external-mode": {"mode": "external"},
            "health-path": {"health": {"path": "/model/status"}},
            "config-schema": {"config_schema": "config.schema.json"},
            "no-bootstrap": {"runtime": runtime(args=["--port", "${PORT}"])},
            "no-port": {"runtime": runtime(args=["--bootstrap-stdin"])},
            "legacy-token-arg": {"runtime": runtime(args=["--port", "${PORT}", "--bootstrap-stdin", "--token", "x"])},
            "auto-start-false": {"runtime": runtime(auto_start=False)},
            "missing-required-file": {"runtime": runtime(required_files=["media-plugin.exe", "missing.dll"])},
            "missing-command": {"runtime": runtime(command="missing.exe")},
        }
        for label, overrides in bad_cases.items():
            manifest = _media_manifest()
            for key, value in overrides.items():
                if value is None:
                    manifest.pop(key)
                else:
                    manifest[key] = value
            with self.subTest(label=label):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(
                        _media_zip(manifest, files={"config.schema.json": b"{}"}),
                        plugin_id="media-ffmpeg",
                        version="1.0.0",
                    )
        # Storage 与 external 不得声明 media_protocol_version
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _storage_zip(_storage_manifest(media_protocol_version="1")),
                plugin_id="s3-plugin", version="1.0.0",
            )
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _external_zip(_external_manifest(media_protocol_version="1")),
                plugin_id="demo-ext", version="1.0.0",
            )
        # 登记类型与 manifest 类型不一致
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _media_zip(), plugin_id="media-ffmpeg", version="1.0.0", reg_type="Storage",
            )

    def test_storage_health_rules(self):
        for health in (
            {"path": "/model/status"},
            {"path": "/"},
            {"path": 123},
            {"path": {}},
            {"path": "", "interval_sec": True},
            {"path": "", "timeout_sec": 301},
            {"path": "", "interval_sec": 3601},
            {"path": "", "ready_timeout_sec": -1},
        ):
            with self.subTest(health=health):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(
                        _storage_zip(_storage_manifest(health=health)),
                        plugin_id="s3-plugin",
                        version="1.0.0",
                    )
        for health in (None, {}, {"path": ""}, {"path": "   "}, {"path": None}):
            m = _storage_manifest()
            if health is None:
                m.pop("health", None)
            else:
                m["health"] = health
            rules.validate_package_zip(_storage_zip(m), plugin_id="s3-plugin", version="1.0.0")

    def test_config_schema_rules(self):
        base = {
            "schema_version": 1,
            "driver_type": "s3",
            "auth_mode": "static",
            "location_contract_version": 1,
            "location_guards": [],
            "root": {"supported": True, "required": False},
            "fields": [{"name": "bucket"}],
            "groups": [{"name": "basic"}],
        }
        good = json.dumps(base, ensure_ascii=False).encode("utf-8")
        rules.validate_package_zip(
            _storage_zip(_storage_manifest(config_schema="config.schema.json"),
                         {"config.schema.json": good}),
            plugin_id="s3-plugin", version="1.0.0",
        )
        crlf = json.dumps(base, ensure_ascii=False, indent=2).encode("utf-8").replace(b"\n", b"\r\n")
        bad_schemas = [
            b"\xef\xbb\xbf" + good,
            crlf,
            b" " * (32 * 1024 + 1),
            b"{} trailing",
            b'{"schema_version": 1, "driver_type": "s3", "extra": 1}',
            b'{"schema_version": 1, "driver_type": "s3", "title": "legacy"}',
            b'{"schema_version": 1, "driver_type": "s3", "description": "legacy"}',
            json.dumps({**base, "schema_version": True}).encode(),
            json.dumps({**base, "driver_type": "minio"}).encode(),
            json.dumps({**base, "fields": {}}).encode(),
            json.dumps({**base, "fields": [1]}).encode(),
            json.dumps({**base, "fields": [{}] * 65}).encode(),
            json.dumps({**base, "groups": [{}] * 17}).encode(),
            json.dumps({**base, "groups": [[]]}).encode(),
            b'{"schema_version":1,"driver_type":"s3","fields":[{"a":NaN}]}',
        ]
        for raw in bad_schemas:
            with self.subTest(raw=raw[:40]):
                with self.assertRaises(rules.RegistryRuleError):
                    rules.validate_package_zip(
                        _storage_zip(_storage_manifest(config_schema="config.schema.json"),
                                     {"config.schema.json": raw}),
                        plugin_id="s3-plugin", version="1.0.0",
                    )
        missing_declaration = _storage_manifest()
        missing_declaration.pop("config_schema")
        with self.assertRaisesRegex(rules.RegistryRuleError, "config_schema"):
            rules.validate_package_zip(
                _storage_zip(missing_declaration), plugin_id="s3-plugin", version="1.0.0",
            )
        for path in ("/abs.json", "../schema.json"):
            with self.assertRaises(rules.RegistryRuleError):
                rules.validate_package_zip(
                    _storage_zip(_storage_manifest(config_schema=path), {"config.schema.json": good}),
                    plugin_id="s3-plugin", version="1.0.0",
                )
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _storage_zip(_storage_manifest(config_schema="missing.json")),
                plugin_id="s3-plugin", version="1.0.0",
            )


class ZipAndIconTests(unittest.TestCase):
    def test_zip_safety_and_icon(self):
        # manifest 必须在 ZIP 根部
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _make_zip({"wrapper/manifest.json": json.dumps(_external_manifest())}),
                plugin_id="demo-ext", version="1.0.0",
            )
        # 路径穿越 / 绝对路径 / 符号链接 / 重名
        for name in ("../evil", "/abs", "a/../../b"):
            with self.assertRaises(rules.RegistryRuleError):
                rules.validate_package_zip(
                    _external_zip(files={name: "x"}),
                    plugin_id="demo-ext", version="1.0.0",
                )
        link = zipfile.ZipInfo("link.txt")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _make_zip({"manifest.json": json.dumps(_external_manifest())},
                          extra_infos=[(link, "target")]),
                plugin_id="demo-ext", version="1.0.0",
            )
        path = Path(tempfile.mkdtemp()) / "dup.zip"
        try:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr("manifest.json", json.dumps(_external_manifest()))
                    zf.writestr("manifest.json", json.dumps(_external_manifest()))
            with self.assertRaises(rules.RegistryRuleError):
                rules.validate_package_zip(
                    path.read_bytes(), plugin_id="demo-ext", version="1.0.0"
                )
        finally:
            try:
                path.unlink()
                path.parent.rmdir()
            except OSError:
                pass
        self.assertIsNone(rules.registry_icon_problem("ICON.PNG", _make_png()))
        self.assertTrue(rules.registry_icon_problem("icon.jpg", _make_png()))
        self.assertTrue(rules.registry_icon_problem("icon.png", b"not-png"))
        self.assertTrue(rules.registry_icon_problem("icon.png", _make_png(1025, 16)))
        self.assertTrue(rules.registry_icon_problem("icon.png", b"\x89PNG\r\n\x1a\n" + b"x" * (1024 * 1024)))
        with self.assertRaises(rules.RegistryRuleError):
            rules.validate_package_zip(
                _external_zip(manifest=_external_manifest(icon="icon.png"), files={"icon.png": b"bad"}),
                plugin_id="demo-ext", version="1.0.0",
            )


class RegistrationTests(unittest.TestCase):
    def test_repository_files_and_template(self):
        for name in ("_example.yaml", "example-plugin.yaml", "lumichera_plugin_imgtext_to_vector.yaml"):
            with self.subTest(name=name):
                self.assertTrue(check_registration.check_file(str(REPO_ROOT / "registry" / "plugins" / name)))

    def test_legacy_exemption_fingerprint(self):
        data = yaml.safe_load((REPO_ROOT / "registry/plugins/example-plugin.yaml").read_text(encoding="utf-8"))
        v = data["versions"][0]
        self.assertTrue(rules.is_legacy_exempt(
            data["plugin_id"], "1.0.0", v, v["assets"], reg_type=data["type"]
        ))
        modified = dict(v)
        modified["commit_sha"] = "0" * 40
        self.assertFalse(rules.is_legacy_exempt(
            data["plugin_id"], "1.0.0", modified, modified["assets"], reg_type=data["type"]
        ))
        assets2 = [dict(v["assets"][0], size=1763)]
        self.assertFalse(rules.is_legacy_exempt(
            data["plugin_id"], "1.0.0", v, assets2, reg_type=data["type"]
        ))
        modified_v = dict(v, approved=False)
        self.assertFalse(rules.is_legacy_exempt(
            data["plugin_id"], "1.0.0", modified_v, modified_v["assets"], reg_type=data["type"]
        ))
        # 模板改用不同 plugin_id 且合法，不能依赖豁免
        tpl = yaml.safe_load((REPO_ROOT / "registry/plugins/_example.yaml").read_text(encoding="utf-8"))
        self.assertNotEqual(tpl["plugin_id"], "example-plugin")
        self.assertFalse(rules.is_legacy_exempt(
            tpl["plugin_id"], "1.0.0", tpl["versions"][0], tpl["versions"][0]["assets"], reg_type=tpl["type"]
        ))

    def test_registration_asset_rules(self):
        with tempfile.TemporaryDirectory() as td:
            # 合法 external / Storage
            self.assertTrue(check_registration.check_file(
                _write_yaml(td, "ext.yaml", _external_registration())))
            self.assertTrue(check_registration.check_file(
                _write_yaml(td, "st.yaml", _storage_registration())))
            mutate_cases = []
            def add_case(label, fn, base=_external_registration):
                d = base()
                fn(d["versions"][0], d["versions"][0]["assets"][0])
                mutate_cases.append((label, d))
            add_case("bad-url-query", lambda v, a: a.update(download_url=a["download_url"] + "?x=1"))
            add_case("bad-url-host", lambda v, a: a.update(download_url=a["download_url"].replace("github.com", "example.com")))
            add_case("bad-file-path", lambda v, a: a.update(file="../x.zip"))
            add_case("bad-file-ext", lambda v, a: a.update(file="x.tar"))
            add_case("zero-size", lambda v, a: a.update(size=0))
            add_case("bool-size", lambda v, a: a.update(size=True))
            add_case("too-large", lambda v, a: a.update(size=512 * 1024 * 1024 + 1))
            add_case("bool-asset-id", lambda v, a: a.update(asset_id=True))
            add_case("zero-release-id", lambda v, a: v.update(release_id=0))
            add_case("bad-os-upper", lambda v, a: a.update(os="Linux", arch="amd64"))
            add_case("any-concrete-arch", lambda v, a: a.update(os="any", arch="amd64"))
            add_case("concrete-os-any-arch", lambda v, a: a.update(os="linux", arch="any"))
            add_case("v-bound", lambda v, a: a.update(min_service_version="v1.0.0"))
            add_case("build-bound", lambda v, a: a.update(min_service_version="1.0.0+b"))
            add_case("min-gt-max", lambda v, a: a.update(min_service_version="2.0.0", max_service_version="1.0.0"))
            add_case("overlap", lambda v, a: v["assets"].append(dict(a, file="overlap.zip", os="any", arch="any")), _external_registration)
            add_case("storage-local", lambda v, a: v.update(storage_type="Local"), _storage_registration)
            add_case("storage-missing-transport", lambda v, a: v.pop("transport"), _storage_registration)
            add_case("storage-min-too-low", lambda v, a: a.update(min_service_version="1.4.0"), _storage_registration)
            add_case("storage-managed-any", lambda v, a: a.update(os="any", arch="any"), _storage_registration)
            add_case("storage-legacy-drivers", lambda v, a: v.update(storage_drivers=["s3"]), _storage_registration)
            add_case("external-storage-field", lambda v, a: v.update(storage_type="s3"))
            add_case("bool-prerelease", lambda v, a: v.update(prerelease="false"))
            add_case("tag-mismatch", lambda v, a: v.update(tag="v1.0.1"))
            add_case("build-version", lambda v, a: v.update(version="1.0.0+build", tag="v1.0.0+build"))
            for label, data in mutate_cases:
                with self.subTest(label=label):
                    self.assertFalse(check_registration.check_file(
                        _write_yaml(td, "bad.yaml", data)))

    def test_media_processing_registration_rules(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertTrue(check_registration.check_file(
                _write_yaml(td, "media.yaml", _media_registration())))
            cases = []

            def add_case(label, fn):
                d = _media_registration()
                fn(d["versions"][0], d["versions"][0]["assets"][0])
                cases.append((label, d))

            add_case("missing-media-version", lambda v, a: v.pop("media_protocol_version"))
            add_case("media-version-2", lambda v, a: v.update(media_protocol_version="2"))
            add_case("missing-transport", lambda v, a: v.pop("transport"))
            add_case("bad-transport", lambda v, a: v.update(
                transport={"protocol": "grpc", "version": "1", "security": "none"}))
            add_case("storage-type", lambda v, a: v.update(storage_type="s3"))
            add_case("storage-protocol", lambda v, a: v.update(storage_protocol_version="1"))
            add_case("external-mode", lambda v, a: v.update(mode="external"))
            add_case("min-too-low", lambda v, a: a.update(min_service_version="1.4.0"))
            add_case("min-unbounded", lambda v, a: a.update(min_service_version=""))
            add_case("any-platform", lambda v, a: a.update(os="any", arch="any"))
            for label, data in cases:
                with self.subTest(label=label):
                    self.assertFalse(check_registration.check_file(
                        _write_yaml(td, "bad.yaml", data)))
            # 非 Storage / MediaProcessing 版本及 Storage 版本不得声明 media_protocol_version
            ext = _external_registration()
            ext["versions"][0]["media_protocol_version"] = "1"
            self.assertFalse(check_registration.check_file(_write_yaml(td, "bad.yaml", ext)))
            st = _storage_registration()
            st["versions"][0]["media_protocol_version"] = "1"
            self.assertFalse(check_registration.check_file(_write_yaml(td, "bad.yaml", st)))
            # managed 仍不适用于其他类型
            face = _external_registration()
            face["type"] = "FaceDetect"
            face["versions"][0]["mode"] = "managed"
            self.assertFalse(check_registration.check_file(_write_yaml(td, "bad.yaml", face)))

    def test_plugin_metadata_required_fields(self):
        with tempfile.TemporaryDirectory() as td:
            reg = _external_registration()
            reg.update(description="Demo plugin", author="Lumichera", homepage="https://github.com/Lumichera/example")
            self.assertTrue(check_registration.check_file(_write_yaml(td, "ok.yaml", reg)))
            # description/author 缺失时一律拒绝；homepage 可缺省或留空
            for field in ("description", "author"):
                with self.subTest(missing=field):
                    bad = _external_registration()
                    bad.pop(field)
                    self.assertFalse(check_registration.check_file(_write_yaml(td, "bad.yaml", bad)))
                with self.subTest(legacy_missing=field):
                    legacy_path = REPO_ROOT / "registry/plugins/example-plugin.yaml"
                    legacy = yaml.safe_load(legacy_path.read_text(encoding="utf-8"))
                    legacy.pop(field)
                    self.assertFalse(check_registration.check_file(
                        _write_yaml(td, "legacy.yaml", legacy)))
            no_homepage = _external_registration()
            self.assertNotIn("homepage", no_homepage)
            self.assertTrue(check_registration.check_file(_write_yaml(td, "ok.yaml", no_homepage)))
            empty_homepage = _external_registration()
            empty_homepage["homepage"] = ""
            self.assertTrue(check_registration.check_file(_write_yaml(td, "ok.yaml", empty_homepage)))
            for field, value in (
                ("description", ""),
                ("description", " padded "),
                ("description", "x" * 513),
                ("author", "y" * 129),
                ("homepage", " "),
                ("homepage", "ftp://example.com"),
                ("author", 123),
            ):
                with self.subTest(field=field, value=value):
                    bad = _external_registration()
                    bad[field] = value
                    self.assertFalse(check_registration.check_file(_write_yaml(td, "bad.yaml", bad)))

    def test_non_overlapping_intervals(self):
        reg = _external_registration()
        v = reg["versions"][0]
        a1 = v["assets"][0]
        base_url = f"https://github.com/{reg['repo']}/releases/download/v{reg['versions'][0]['version']}"
        v["assets"] = [
            dict(a1, file="a.zip", download_url=f"{base_url}/a.zip", os="linux", arch="amd64",
                 min_service_version="1.0.0", max_service_version="2.0.0"),
            dict(a1, file="b.zip", download_url=f"{base_url}/b.zip", os="linux", arch="amd64",
                 min_service_version="2.0.0", max_service_version="3.0.0"),
        ]
        self.assertFalse(check_registration.check_file(_write_yaml(tempfile.mkdtemp(), "r.yaml", reg)))
        v["assets"][1]["min_service_version"] = "2.0.1"
        self.assertTrue(check_registration.check_file(_write_yaml(tempfile.mkdtemp(), "r.yaml", reg)))

    def test_no_repack_storage_fields_not_in_unit_git(self):
        old = _storage_registration()["versions"][0]
        new = _storage_registration()["versions"][0]
        self.assertEqual(
            rules.canonical_storage_meta(old), rules.canonical_storage_meta(new)
        )
        new["transport"] = {"protocol": "grpc", "version": "1", "security": "none"}
        self.assertNotEqual(
            rules.canonical_storage_meta(old), rules.canonical_storage_meta(new)
        )


class ScriptIntegrationUnitTests(unittest.TestCase):
    def test_discover_parse_assets_priority(self):
        raw_v1 = {
            "schema_version": 1,
            "artifacts": [
                {
                    "file": "a.zip", "os": "linux", "arch": "amd64",
                    "min_service_version": "1.5.0", "max_service_version": "",
                    "min_nas_version": "1.0.0", "max_nas_version": "9.0.0",
                },
                {
                    "file": "b.zip", "os": "linux", "arch": "amd64",
                    "min_nas_version": "1.2.0", "max_nas_version": "2.0.0",
                },
            ],
        }
        out = discover.parse_assets_doc(raw_v1)
        self.assertEqual(out[0]["min_service_version"], "1.5.0")
        self.assertIsNone(out[0]["max_service_version"])
        self.assertEqual(out[1]["min_service_version"], "1.2.0")
        self.assertEqual(out[1]["max_service_version"], "2.0.0")
        raw_old = [{"file": "a.zip", "os": "any", "arch": "any",
                    "min_service_version": "", "max_service_version": "2.0.0"}]
        out = discover.parse_assets_doc(raw_old)
        self.assertIsNone(out[0]["min_service_version"])
        self.assertEqual(out[0]["max_service_version"], "2.0.0")

    def test_discover_render_insert_storage_and_mismatch(self):
        entry = _storage_registration()["versions"][0]
        entry["approved"] = False
        entry["asset_id"] = None
        # render_version_block expects entry asset fields; build from registration entry
        block = discover.render_version_block(entry)
        parsed = yaml.safe_load(block)
        self.assertEqual(parsed[0]["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})
        base = _storage_registration()
        base["versions"] = []
        text = yaml.safe_dump(base, allow_unicode=True, sort_keys=False)
        new_text = discover.insert_version_block(text, block)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "s.yaml"
            path.write_text(new_text, encoding="utf-8")
            self.assertTrue(check_registration.check_file(str(path)))
        # flow style insertion too
        flow_text = "plugin_id: s3-plugin\nrepo: Lumichera/s3-plugin\nschema_version: 1\ntype: Storage\nname: S3 Storage\nversions: []\nrevocations: []\n"
        flow_new = discover.insert_version_block(flow_text, block)
        self.assertEqual(yaml.safe_load(flow_new)["versions"][0]["storage_type"], "s3")
        branch_v = _storage_registration()["versions"][0]
        changed = dict(entry, transport={"protocol": "grpc", "version": "1", "security": "none"})
        self.assertTrue(discover._candidate_version_mismatches(changed, entry))
        self.assertEqual(discover._candidate_version_mismatches(branch_v, entry), [])

    def test_discover_validate_package_zip_and_manifests_against_registration(self):
        manifest = _external_manifest()
        self.assertEqual(
            discover.validate_package_zip(_external_zip(manifest), plugin_id="demo-ext", version="1.0.0")["id"],
            "demo-ext",
        )
        with self.assertRaises(RuntimeError):
            discover.validate_package_zip(
                _external_zip(_external_manifest(protocol_version=1)),
                plugin_id="demo-ext", version="1.0.0",
            )
        storage_m = _storage_manifest()
        doc = _storage_registration()
        problems = discover._check_manifests_against_registration(
            [("a.zip", storage_m)], doc, "origin/main"
        )
        self.assertEqual(problems, [])
        doc_bad = _storage_registration()
        doc_bad["versions"][0]["storage_type"] = "minio"
        problems = discover._check_manifests_against_registration(
            [("a.zip", storage_m)], doc_bad, "origin/main"
        )
        self.assertTrue(problems)

    def test_verify_package_script_and_cross_zip(self):
        with tempfile.TemporaryDirectory() as td:
            reg = _storage_registration()
            manifest = _storage_manifest()
            zbytes = _storage_zip(manifest)
            reg["versions"][0]["assets"][0]["size"] = len(zbytes)
            reg["versions"][0]["assets"][0]["sha256"] = hashlib.sha256(zbytes).hexdigest()
            path = _write_yaml(td, "s3-plugin.yaml", reg)
            asset_dir = Path(td) / "assets" / "1.0.0"
            asset_dir.mkdir(parents=True)
            (asset_dir / reg["versions"][0]["assets"][0]["file"]).write_bytes(zbytes)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_package.main(["verify_package.py", path, str(asset_dir)])
            self.assertEqual(rc, 0, out.getvalue())
            # 变更 Storage 元数据 -> 失败
            reg["versions"][0]["storage_type"] = "minio"
            path2 = _write_yaml(td, "bad.yaml", reg)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_package.main(["verify_package.py", path2, str(asset_dir)])
            self.assertEqual(rc, 1)

    def test_verify_release_v1_priority_and_zip_checks(self):
        with tempfile.TemporaryDirectory() as td:
            reg = _external_registration()
            v = reg["versions"][0]
            a = v["assets"][0]
            zbytes = _external_zip()
            a["size"] = len(zbytes)
            a["sha256"] = hashlib.sha256(zbytes).hexdigest()
            reg_path = _write_yaml(td, "ext.yaml", reg)
            asset_dir = Path(td) / "assets"
            asset_dir.mkdir()
            (asset_dir / a["file"]).write_bytes(zbytes)
            ra = {
                "schema_version": 1,
                "artifacts": [
                    {
                        "file": a["file"], "os": "any", "arch": "any",
                        "min_service_version": "1.5.0", "max_service_version": "",
                        "min_nas_version": "1.0.0", "max_nas_version": "9.0.0",
                    }
                ],
            }
            (asset_dir / "release-assets.json").write_text(json.dumps(ra), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_release.main(["verify_release.py", reg_path, str(asset_dir)])
            self.assertEqual(rc, 1)  # 1.5.0 与登记空边界不符，说明新版字段优先
            ra["artifacts"][0]["min_service_version"] = ""
            (asset_dir / "release-assets.json").write_text(json.dumps(ra), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_release.main(["verify_release.py", reg_path, str(asset_dir)])
            self.assertEqual(rc, 0, out.getvalue())
            # 旧字段回退
            ra2 = {"schema_version": 1, "artifacts": [{
                "file": a["file"], "os": "any", "arch": "any",
                "min_nas_version": "", "max_nas_version": "",
            }]}
            (asset_dir / "release-assets.json").write_text(json.dumps(ra2), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_release.main(["verify_release.py", reg_path, str(asset_dir)])
            self.assertEqual(rc, 0, out.getvalue())

    def test_build_catalog_storage_fields_and_missing_fail(self):
        with tempfile.TemporaryDirectory() as td:
            reg = _storage_registration()
            reg["versions"][0]["approved"] = True
            reg_dir = Path(td) / "reg"
            reg_dir.mkdir()
            (reg_dir / "s3-plugin.yaml").write_text(
                yaml.safe_dump(reg, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
            out_dir = Path(td) / "dist"
            rev = Path(td) / "revision.yaml"
            rev.write_text("catalog_revision: 1\nrevocations_revision: 1\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                build_catalog.build_catalog(
                    registry_dir=str(reg_dir), revision_file=str(rev),
                    out_dir=str(out_dir), no_download=True,
                )
            cat = json.loads((out_dir / "targets" / "catalog.json").read_text(encoding="utf-8"))
            ver = cat["plugins"][0]["versions"][0]
            self.assertEqual(ver["storage_type"], "s3")
            self.assertEqual(ver["storage_protocol_version"], "1")
            self.assertEqual(ver["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})
            # 缺字段直接失败
            bad = _storage_registration()
            bad["versions"][0]["approved"] = True
            bad["versions"][0].pop("transport")
            (reg_dir / "s3-plugin.yaml").write_text(
                yaml.safe_dump(bad, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
            with self.assertRaises(SystemExit):
                build_catalog.load_registrations(str(reg_dir))
            # 非 Storage 不输出 Storage 字段
            (reg_dir / "s3-plugin.yaml").unlink()
            ext = _external_registration()
            ext["versions"][0]["approved"] = True
            ext.update(description="Demo plugin", author="Lumichera", homepage="https://github.com/Lumichera/example")
            (reg_dir / "ext.yaml").write_text(
                yaml.safe_dump(ext, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
            loaded = build_catalog.load_registrations(str(reg_dir))
            self.assertNotIn("storage_type", loaded[0]["versions"][0])
            self.assertEqual(loaded[0]["description"], "Demo plugin")
            self.assertEqual(loaded[0]["author"], "Lumichera")
            self.assertEqual(loaded[0]["homepage"], "https://github.com/Lumichera/example")

    def test_media_processing_script_integration(self):
        # discover：渲染登记块并回读；元数据不一致被识别
        entry = _media_registration()["versions"][0]
        block = discover.render_version_block(entry)
        parsed = yaml.safe_load(block)[0]
        self.assertEqual(parsed["media_protocol_version"], "1")
        self.assertNotIn("storage_type", parsed)
        self.assertEqual(parsed["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})
        base = _media_registration()
        base["versions"] = []
        new_text = discover.insert_version_block(
            yaml.safe_dump(base, allow_unicode=True, sort_keys=False), block)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "media.yaml"
            path.write_text(new_text, encoding="utf-8")
            self.assertTrue(check_registration.check_file(str(path)))
        changed = dict(entry, media_protocol_version="2")
        self.assertTrue(discover._candidate_version_mismatches(changed, entry))
        self.assertEqual(discover._candidate_version_mismatches(
            _media_registration()["versions"][0], entry), [])
        doc = _media_registration()
        self.assertEqual(discover._check_manifests_against_registration(
            [("a.zip", _media_manifest())], doc, "origin/main"), [])
        doc_bad = _media_registration()
        doc_bad["versions"][0]["media_protocol_version"] = "2"
        self.assertTrue(discover._check_manifests_against_registration(
            [("a.zip", _media_manifest())], doc_bad, "origin/main"))

        with tempfile.TemporaryDirectory() as td:
            # verify_package：包内字段与登记一致 -> 通过；篡改登记 -> 失败
            reg = _media_registration()
            zbytes = _media_zip()
            asset = reg["versions"][0]["assets"][0]
            asset["size"] = len(zbytes)
            asset["sha256"] = hashlib.sha256(zbytes).hexdigest()
            asset_dir = Path(td) / "assets" / "1.0.0"
            asset_dir.mkdir(parents=True)
            (asset_dir / asset["file"]).write_bytes(zbytes)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_package.main(
                    ["verify_package.py", _write_yaml(td, "media.yaml", reg), str(asset_dir)])
            self.assertEqual(rc, 0, out.getvalue())
            reg["versions"][0]["media_protocol_version"] = "2"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = verify_package.main(
                    ["verify_package.py", _write_yaml(td, "bad.yaml", reg), str(asset_dir)])
            self.assertEqual(rc, 1)

            # build_catalog：输出 media_protocol_version，不输出 Storage 字段；缺字段失败
            good = _media_registration()
            good["versions"][0]["approved"] = True
            reg_dir = Path(td) / "reg"
            reg_dir.mkdir()
            (reg_dir / "media.yaml").write_text(
                yaml.safe_dump(good, allow_unicode=True, sort_keys=False), encoding="utf-8")
            ver = build_catalog.load_registrations(str(reg_dir))[0]["versions"][0]
            self.assertEqual(ver["media_protocol_version"], "1")
            self.assertEqual(ver["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})
            self.assertNotIn("storage_type", ver)
            bad = _media_registration()
            bad["versions"][0]["approved"] = True
            bad["versions"][0].pop("media_protocol_version")
            (reg_dir / "media.yaml").write_text(
                yaml.safe_dump(bad, allow_unicode=True, sort_keys=False), encoding="utf-8")
            with self.assertRaises(SystemExit):
                build_catalog.load_registrations(str(reg_dir))

        # tuf_publish：目录与登记的 media_protocol_version 比对
        reg_v = _media_registration()["versions"][0]
        cat_v = {
            "version": "1.0.0", "channel": "stable", "mode": "managed",
            "tag": "v1.0.0", "commit_sha": "a" * 40, "release_id": 1,
            "media_protocol_version": "1",
            "transport": {"protocol": "grpc", "version": "1", "security": "mtls"},
            "artifacts": [{
                "file": reg_v["assets"][0]["file"], "asset_id": 2,
                "download_url": reg_v["assets"][0]["download_url"],
                "os": "windows", "arch": "amd64",
                "min_service_version": "1.5.0", "max_service_version": None,
                "size": 128, "sha256": "b" * 64,
            }],
        }
        self.assertTrue(tuf_publish._version_matches_catalog(reg_v, cat_v))
        self.assertFalse(tuf_publish._version_matches_catalog(
            reg_v, dict(cat_v, media_protocol_version="2")))

    def test_tuf_publish_catalog_storage_compare(self):
        reg_v = _storage_registration()["versions"][0]
        cat_v = {
            "version": "1.0.0", "channel": "stable", "mode": "managed",
            "tag": "v1.0.0", "commit_sha": "a" * 40, "release_id": 1,
            "storage_type": "s3", "storage_protocol_version": "1",
            "transport": {"protocol": "grpc", "version": "1", "security": "mtls"},
            "artifacts": [{
                "file": reg_v["assets"][0]["file"], "asset_id": 2,
                "download_url": reg_v["assets"][0]["download_url"],
                "os": "linux", "arch": "amd64",
                "min_service_version": "1.5.0", "max_service_version": "2.0.0",
                "size": 128, "sha256": "b" * 64,
            }],
        }
        self.assertTrue(tuf_publish._version_matches_catalog(reg_v, cat_v))
        cat_bad = dict(cat_v, storage_type="minio")
        self.assertFalse(tuf_publish._version_matches_catalog(reg_v, cat_bad))
        cat_transport_bad = dict(cat_v, transport={"protocol": "grpc", "version": "1", "security": "none"})
        self.assertFalse(tuf_publish._version_matches_catalog(reg_v, cat_transport_bad))


class RevisionCheckTests(unittest.TestCase):
    """在临时 Git 仓库里运行 check_revision.py。"""

    def _run_check(self, mutate, *, catalog=1, revocations=1):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            plugins = repo / "registry" / "plugins"
            plugins.mkdir(parents=True)
            reg = _external_registration()
            reg["revocations"] = [
                {"id": "rev-1", "scope": "plugin", "reason": "demo"}
            ]
            reg["revocation_releases"] = ["rev-0"]
            other = _external_registration(plugin_id="other-ext")

            def write(cat, rev):
                _write_yaml(plugins, "demo-ext.yaml", reg)
                _write_yaml(plugins, "other-ext.yaml", other)
                _write_yaml(plugins.parent, "revision.yaml", {
                    "catalog_revision": cat, "revocations_revision": rev})

            def git(*args):
                subprocess.run(
                    ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                     "-c", "commit.gpgsign=false", *args],
                    cwd=repo, check=True, capture_output=True)

            write(1, 1)
            git("init", "-q")
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            mutate(reg, other)
            write(catalog, revocations)
            return subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "check_revision.py"),
                 "--base-ref", "HEAD"],
                cwd=repo, capture_output=True).returncode

    def test_display_metadata_requires_catalog_bump(self):
        for key in ("description", "author", "homepage"):
            with self.subTest(key=key):
                def change(reg, _other, key=key):
                    reg[key] = "https://example.invalid/changed"

                self.assertEqual(self._run_check(change), 1)
                self.assertEqual(self._run_check(change, catalog=2), 0)

    def test_removed_revocation_rule_must_be_released(self):
        def drop(reg, _other):
            reg["revocations"] = []

        def release(reg, _other):
            reg["revocations"] = []
            reg["revocation_releases"].append("rev-1")

        self.assertEqual(self._run_check(drop, revocations=2), 1)
        self.assertEqual(self._run_check(release, revocations=2), 0)

    def test_published_rules_and_releases_are_immutable(self):
        def edit(reg, _other):
            reg["revocations"][0]["reason"] = "typo fixed"

        def move(reg, other):
            other["revocations"] = reg.pop("revocations")

        def reactivate(reg, _other):
            reg["revocations"].append(
                {"id": "rev-0", "scope": "plugin", "reason": "again"})
            reg["revocation_releases"] = []

        def forget_release(reg, _other):
            reg["revocation_releases"] = []

        def replace(reg, _other):
            reg["revocations"][0].update(id="rev-2", reason="typo fixed")
            reg["revocation_releases"].append("rev-1")

        for change in (edit, move, reactivate, forget_release):
            with self.subTest(change=change.__name__):
                self.assertEqual(self._run_check(change, revocations=2), 1)
        self.assertEqual(self._run_check(replace, revocations=2), 0)


class RevocationRuleTests(unittest.TestCase):
    def _check(self, *rules_list):
        reg = _external_registration()
        reg["revocations"] = list(rules_list)
        with tempfile.TemporaryDirectory() as td:
            with contextlib.redirect_stderr(io.StringIO()):
                return check_registration.check_file(_write_yaml(td, "r.yaml", reg))

    def test_rule_fields_match_host_constraints(self):
        version = {"id": "rev-1", "scope": "version", "reason": "demo",
                   "version_range": ">=1.0.0,<1.0.3"}
        plugin = {"id": "rev-1", "scope": "plugin", "reason": "demo"}
        digest = {"id": "rev-1", "scope": "sha256", "reason": "demo",
                  "sha256": "a" * 64}
        for good in (version, plugin, digest,
                     dict(version, version_range="1.0.0-rc.1"),
                     dict(digest, version_range="==1.0.0")):
            with self.subTest(good=good):
                self.assertTrue(self._check(good))
        for bad in (
            dict(version, version_range=">=1.0.0, <1.0.3"),
            dict(version, version_range=">= 1.0.0"),
            dict(version, version_range="1.0.0\n"),
            dict(version, version_range="not-a-range"),
            dict(version, version_range=">=v1.0.0"),
            dict(version, version_range=">=1.0.0,"),
            dict(version, version_range="99999999999999999999.0.0"),
            dict(version, sha256=""),
            dict(version, sha256=None),
            dict(version, note="n"),
            dict(version, plugin_id="other-ext"),
            dict(version, reason=" "),
            dict(version, id=" rev-1"),
            dict(plugin, version_range=""),
            dict(plugin, sha256=""),
            dict(digest, version_range=""),
            dict(digest, version_range=None),
            dict(digest, sha256="A" * 64),
        ):
            with self.subTest(bad=bad):
                self.assertFalse(self._check(bad))

    def test_rules_require_host_compatible_plugin_id(self):
        rule = {"id": "rev-1", "scope": "plugin", "reason": "demo"}
        for plugin_id in ("demo ext", "demo..ext", "x" * 129):
            with self.subTest(plugin_id=plugin_id):
                self.assertFalse(rules.is_host_plugin_id(plugin_id))
        reg = _external_registration(plugin_id="demo..ext")
        reg["revocations"] = [rule]
        with tempfile.TemporaryDirectory() as td:
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertFalse(
                    check_registration.check_file(_write_yaml(td, "r.yaml", reg)))

    def test_rule_ids_are_unique_across_files(self):
        rule = {"id": "rev-1", "scope": "plugin", "reason": "demo"}
        with tempfile.TemporaryDirectory() as td:
            first = _write_yaml(td, "a.yaml", {"revocations": [rule]})
            for second_data in ({"revocations": [rule]},
                                {"revocation_releases": ["rev-1"]}):
                with self.subTest(second=second_data):
                    second = _write_yaml(td, "b.yaml", second_data)
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertFalse(
                            check_registration.check_revocation_ids([first, second]))
            self.assertTrue(check_registration.check_revocation_ids([first]))


class AssetIdentityTests(unittest.TestCase):
    def test_missing_identities_fail_unless_explicitly_allowed(self):
        reg = _external_registration()
        version = reg["versions"][0]
        with tempfile.TemporaryDirectory() as td:
            vdir = Path(td) / "demo-ext" / "1.0.0"
            vdir.mkdir(parents=True)
            (vdir / "release-assets.json").write_text("{}", encoding="utf-8")
            for allow, expected_runs in ((False, 0), (True, 1)):
                with self.subTest(allow=allow):
                    failures = []
                    with mock.patch.object(verify_control, "fetch_identities",
                                           return_value=False), \
                            mock.patch.object(verify_control.subprocess, "run") as run, \
                            contextlib.redirect_stdout(io.StringIO()):
                        run.return_value.returncode = 0
                        verify_control.verify_version(
                            reg, version, td, td, failures, None, None, allow)
                    self.assertEqual(run.call_count, expected_runs)
                    self.assertEqual(bool(failures), not allow)


class DiscoverHardeningTests(unittest.TestCase):
    def test_download_sends_no_token(self):
        with mock.patch.object(discover.urllib.request, "urlopen") as urlopen:
            discover.GitHub("secret").download("https://github.com/o/r/releases/x.zip")
        self.assertIsNone(urlopen.call_args.args[0].get_header("Authorization"))

    def test_repack_alert_not_duplicated(self):
        calls = []

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(
                cmd, 0, "[discover] possible repack: demo 1.0.0\n", "")

        alerts = ["REPACK-ALERT demo 1.0.0: a", "REPACK-ALERT demo 1.1.0: b",
                  "REPACK-ALERT demo 1.1.0: c"]
        with mock.patch.object(discover, "run", fake_run), \
                contextlib.redirect_stdout(io.StringIO()):
            discover.open_repack_alerts(
                alerts, cwd=REPO_ROOT, app_slug="registry-app")
        listed = calls[0]
        self.assertEqual(listed[listed.index("--app") + 1], "registry-app")
        created = [c[c.index("--title") + 1] for c in calls if c[2] == "create"]
        self.assertEqual(created, ["[discover] possible repack: demo 1.1.0"])

        # 不知道 App 身份时不查重，外部用户的同名 issue 不能抑制告警
        calls.clear()
        with mock.patch.object(discover, "run", fake_run), \
                contextlib.redirect_stdout(io.StringIO()):
            discover.open_repack_alerts(alerts[:1], cwd=REPO_ROOT)
        self.assertEqual([c[2] for c in calls], ["create"])

    def test_find_open_same_repo_pr_ignores_forks(self):
        calls = []

        def make_run(payload):
            def fake_run(cmd, **_kwargs):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")
            return fake_run

        branch = "discover/demo-1.0.0"
        # 仅存在来自 fork 的同名分支 PR 时，不应视为已创建候选 PR
        fork_only = [
            {
                "number": 101,
                "url": "https://github.com/o/r/pull/101",
                "isCrossRepository": True,
                "headRefName": branch,
            },
            {
                "number": 102,
                "url": "https://github.com/o/r/pull/102",
                "headRefName": branch,
            },
        ]
        with mock.patch.object(discover, "run", make_run(fork_only)):
            self.assertIsNone(discover.find_open_same_repo_pr(branch, cwd=REPO_ROOT))
        cmd = calls[-1]
        self.assertEqual(cmd[:3], ["gh", "pr", "list"])
        self.assertEqual(cmd[cmd.index("--base") + 1], "main")
        self.assertEqual(cmd[cmd.index("--head") + 1], branch)
        self.assertIn("isCrossRepository", cmd[cmd.index("--json") + 1].split(","))

        # 同时存在 fork PR 与同仓库 PR 时，返回同仓库 PR
        mixed = [
            *fork_only,
            {
                "number": 103,
                "url": "https://github.com/o/r/pull/103",
                "isCrossRepository": False,
                "headRefName": "discover/other-1.0.0",
            },
            {
                "number": 104,
                "url": "https://github.com/o/r/pull/104",
                "isCrossRepository": False,
                "headRefName": branch,
            },
        ]
        with mock.patch.object(discover, "run", make_run(mixed)):
            found = discover.find_open_same_repo_pr(branch, cwd=REPO_ROOT)
        self.assertIsNotNone(found)
        self.assertEqual(found["number"], 104)

    def test_ignored_version_is_not_processed(self):
        # 仓库内的清单必须始终可解析
        discover.load_ignored_versions(REPO_ROOT / discover.IGNORE_FILE)
        gh = mock.Mock()
        gh.releases.return_value = [{"tag_name": "v1.0.0"}, {"tag_name": "v1.1.0"}]
        with tempfile.TemporaryDirectory() as td:
            ignore = _write_yaml(td, "ignore.yaml", {
                "ignore": [{"plugin_id": "demo", "version": "1.0.0"}]})
            ignored = discover.load_ignored_versions(Path(ignore))
            path = Path(_write_yaml(td, "demo.yaml",
                                    {"plugin_id": "demo", "repo": "o/demo"}))
            with mock.patch.object(discover, "_discover_release") as handled, \
                    contextlib.redirect_stdout(io.StringIO()):
                discover.discover_plugin(
                    gh, path, dry_run=True, write=False, branch_prefix="discover",
                    ignored=ignored)
        self.assertEqual(
            [c.kwargs["version"] for c in handled.call_args_list], ["1.1.0"])


class WorkflowHardeningTests(unittest.TestCase):
    def test_actions_are_sha_pinned_and_secret_jobs_use_environments(self):
        for path in sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml")):
            jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
            for name, job in jobs.items():
                with self.subTest(workflow=path.name, job=name):
                    for step in job["steps"]:
                        if "uses" in step:
                            self.assertRegex(step["uses"], r"@[0-9a-f]{40}$")
                        self.assertNotRegex(
                            step.get("run", ""), r"pip install (?!--require-hashes)")
                    if "secrets." in json.dumps(job):
                        self.assertIn("environment", job)
        sign_publish = (REPO_ROOT / ".github" / "workflows" / "sign-publish.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("select(.isCrossRepository == false)", sign_publish)


if __name__ == "__main__":
    unittest.main()
