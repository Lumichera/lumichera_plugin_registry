#!/usr/bin/env python3
"""完整面板接入、签名清单与 TUF 发布/续签离线回归测试。

使用固定上游 lumichera_plugins_control、go-tuf CLI、python-tuf、临时测试密钥
与本机 HTTP 服务进行全离线端到端验证，不依赖公网或生产密钥。
"""
import contextlib
import functools
import hashlib
import http.server
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_catalog  # noqa: E402
import tuf_publish  # noqa: E402


def _resolve_control_dir() -> Path:
    env_dir = os.environ.get("PLUGINS_CONTROL_DIR")
    if env_dir:
        p = Path(env_dir).resolve()
        if (p / "app" / "cli.py").is_file():
            return p
    default = REPO_ROOT / "plugins-control"
    if (default / "app" / "cli.py").is_file():
        return default
    raise unittest.SkipTest(
        "未找到 lumichera_plugins_control 检出目录（请设置 PLUGINS_CONTROL_DIR 或检出到 plugins-control/）"
    )


def _make_valid_png(width=16, height=16, color=(0x20, 0x80, 0xE0, 0xFF)) -> bytes:
    """生成最小合规 RGBA PNG 字节。"""
    def _chunk(ctype: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(ctype + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    row = b"\x00" + bytes(color) * width
    idat = zlib.compress(row * height)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _make_plugin_zip(
    plugin_id: str,
    version: str,
    *,
    name: str,
    plugin_type: str = "ImageTextToVector",
    mode: str = "external",
    icon_name: str | None = None,
    icon_bytes: bytes | None = None,
) -> bytes:
    buf = io.BytesIO()
    manifest = {
        "schema_version": 1,
        "id": plugin_id,
        "kind": "expand",
        "name": name,
        "type": plugin_type,
        "version": version,
        "mode": mode,
        "protocol_version": "1",
    }
    if icon_name:
        manifest["icon"] = icon_name
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        if icon_name and icon_bytes is not None:
            zf.writestr(icon_name, icon_bytes)
    return buf.getvalue()


class _MutableStaticServer:
    """支持动态切换静态根目录或按路径覆写响应码的本机 HTTP 服务。"""

    def __init__(self, initial_dir: Path):
        self.root_dir = Path(initial_dir)
        self.status_overrides: dict[str, tuple[int, bytes]] = {}
        parent = self

        class _Handler(http.server.SimpleHTTPRequestHandler):
            def translate_path(self, path):
                clean = path.split("?", 1)[0].split("#", 1)[0].lstrip("/")
                return str(parent.root_dir / clean)

            def do_GET(self):
                clean = self.path.split("?", 1)[0].split("#", 1)[0]
                if clean in parent.status_overrides:
                    code, body = parent.status_overrides[clean]
                    self.send_response(code)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if body:
                        self.wfile.write(body)
                    return
                super().do_GET()

            def log_message(self, fmt, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def set_root(self, new_dir: Path):
        self.root_dir = Path(new_dir)

    def close(self):
        self._server.shutdown()
        self._server.server_close()


class _TufTestHarness:
    """封装临时 go-tuf 仓库、密钥初始化、面板构建、签名与组装流程。"""

    def __init__(self, workdir: Path, control_dir: Path):
        self.workdir = workdir
        self.control_dir = control_dir
        self.tuf_bin = shutil.which("tuf")
        if not self.tuf_bin:
            raise unittest.SkipTest("未找到 go-tuf CLI (`tuf`)")
        self.keys_dir = workdir / "test-keys"
        self.root_json = workdir / "1.root.json"
        self._init_keys_and_root()

    def _run_tuf(self, repo_dir: Path, args: list[str]):
        proc = subprocess.run(
            [self.tuf_bin, "--insecure-plaintext", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"tuf {' '.join(args)} 失败 (rc={proc.returncode}): {proc.stdout}\n{proc.stderr}"
            )
        return proc

    def _init_keys_and_root(self):
        init_repo = self.workdir / "init-repo"
        init_repo.mkdir(parents=True, exist_ok=True)
        self._run_tuf(init_repo, ["init"])
        for role in ("root", "targets", "snapshot", "timestamp"):
            self._run_tuf(init_repo, ["gen-key", role])
        # 提交一次空初始状态拿到合法 1.root.json 与在线密钥
        self._run_tuf(init_repo, ["sign", "targets.json"])
        self._run_tuf(init_repo, ["snapshot", "--expires=14"])
        self._run_tuf(init_repo, ["timestamp", "--expires=3"])
        self._run_tuf(init_repo, ["commit"])
        shutil.copy2(init_repo / "repository" / "1.root.json", self.root_json)
        self.keys_dir.mkdir(parents=True, exist_ok=True)
        for role in ("root", "targets", "snapshot", "timestamp"):
            shutil.copy2(init_repo / "keys" / f"{role}.json", self.keys_dir / f"{role}.json")

    def run_cli(self, *args: str, expect_ok: bool = True) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "tuf_publish.py"), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        if expect_ok and proc.returncode != 0:
            raise AssertionError(
                f"tuf_publish.py {' '.join(args)} 预期成功但失败 (rc={proc.returncode}):\n"
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        if not expect_ok and proc.returncode == 0:
            raise AssertionError(
                f"tuf_publish.py {' '.join(args)} 预期失败但成功:\nSTDOUT:\n{proc.stdout}"
            )
        return proc

    def run_build_panel(
        self,
        *,
        catalog: Path,
        revocations: Path,
        output_dir: Path,
        icons_dir: Path | None = None,
        verifications: Path | None = None,
        published_at: str = "2026-12-07T06:00:00Z",
    ) -> dict:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.control_dir)
        env["PYTHONUTF8"] = "1"
        cmd = [
            sys.executable,
            "-m",
            "app.cli",
            "build-panel",
            "--catalog",
            str(catalog),
            "--revocations",
            str(revocations),
            "--output-dir",
            str(output_dir),
            "--registry-repo",
            "https://github.com/Lumichera/lumichera_plugin_registry",
            "--published-at",
            published_at,
        ]
        if icons_dir and icons_dir.is_dir():
            cmd += ["--icons-dir", str(icons_dir)]
        if verifications and verifications.exists():
            cmd += ["--verifications", str(verifications)]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)
        if proc.returncode != 0:
            raise AssertionError(f"build-panel 失败:\n{proc.stdout}\n{proc.stderr}")
        return json.loads(proc.stdout)

    def copy_online_keys(self, repo_dir: Path, roles=("targets", "snapshot", "timestamp")):
        kdir = repo_dir / "keys"
        kdir.mkdir(parents=True, exist_ok=True)
        for role in roles:
            shutil.copy2(self.keys_dir / f"{role}.json", kdir / f"{role}.json")

    def sign_targets_and_commit(
        self,
        repo_dir: Path,
        targets_src_dir: Path,
        *,
        snapshot_expires: int = 14,
        timestamp_expires: int = 3,
    ):
        staged = repo_dir / "staged" / "targets"
        staged.mkdir(parents=True, exist_ok=True)
        for item in targets_src_dir.iterdir():
            dst = staged / item.name
            if item.is_dir():
                if any(item.iterdir()):
                    shutil.copytree(item, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dst)
        self._run_tuf(repo_dir, ["add"])
        self._run_tuf(repo_dir, ["snapshot", f"--expires={snapshot_expires}"])
        self._run_tuf(repo_dir, ["timestamp", f"--expires={timestamp_expires}"])
        self._run_tuf(repo_dir, ["commit"])

    def resign_online_and_commit(self, repo_dir: Path, *, renew_snapshot: bool):
        if renew_snapshot:
            self._run_tuf(repo_dir, ["snapshot", "--expires=14"])
        self._run_tuf(repo_dir, ["timestamp", "--expires=3"])
        self._run_tuf(repo_dir, ["commit"])

    def write_registry_fixture(
        self,
        reg_root: Path,
        *,
        catalog_revision: int,
        revocations_revision: int,
        include_revocation: bool = False,
        icon_bytes: bytes | None = None,
        icon_filename: str = "ICON.PNG",
        extra_plugin_no_icon: bool = True,
    ) -> tuple[Path, Path, Path]:
        plugins_dir = reg_root / "plugins"
        plugins_dir.mkdir(parents=True, exist_ok=True)
        cache_dir = reg_root / "verified-assets"
        cache_dir.mkdir(parents=True, exist_ok=True)
        rev_file = reg_root / "revision.yaml"
        rev_file.write_text(
            f"catalog_revision: {catalog_revision}\nrevocations_revision: {revocations_revision}\n",
            encoding="utf-8",
        )

        # 插件 1：含真实合规图标（测试大写扩展名 .PNG 归一化为 .png）
        zip1 = _make_plugin_zip(
            "demo_with_icon",
            "1.0.0",
            name="带图标演示插件",
            icon_name=icon_filename if icon_bytes is not None else None,
            icon_bytes=icon_bytes,
        )
        sha1 = hashlib.sha256(zip1).hexdigest()
        fname1 = "demo_with_icon-1.0.0-any-any.zip"
        zpath1 = cache_dir / "demo_with_icon" / "1.0.0" / fname1
        zpath1.parent.mkdir(parents=True, exist_ok=True)
        zpath1.write_bytes(zip1)

        p1 = {
            "plugin_id": "demo_with_icon",
            "repo": "Lumichera/demo_with_icon",
            "schema_version": 1,
            "type": "ImageTextToVector",
            "name": "带图标演示插件",
            "versions": [
                {
                    "version": "1.0.0",
                    "tag": "v1.0.0",
                    "mode": "external",
                    "commit_sha": "a" * 40,
                    "release_id": 10001,
                    "prerelease": False,
                    "approved": True,
                    "assets": [
                        {
                            "file": fname1,
                            "asset_id": 20001,
                            "download_url": f"https://github.com/Lumichera/demo_with_icon/releases/download/v1.0.0/{fname1}",
                            "sha256": sha1,
                            "size": len(zip1),
                            "os": "any",
                            "arch": "any",
                            "min_service_version": "",
                            "max_service_version": "",
                        }
                    ],
                }
            ],
            "revocations": [],
        }
        (plugins_dir / "demo_with_icon.yaml").write_text(
            yaml.safe_dump(p1, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

        # 插件 2：无图标或损坏图标（验证占位图回退与撤销规则）
        if extra_plugin_no_icon:
            zip2 = _make_plugin_zip(
                "example-plugin",
                "1.0.0",
                name="示例插件",
                plugin_type="FaceDetect",
                mode="external",
                icon_name="icon.png",
                icon_bytes=b"not-a-valid-png",
            )
            sha2 = hashlib.sha256(zip2).hexdigest()
            fname2 = "example-plugin-1.0.0-linux-amd64.zip"
            zpath2 = cache_dir / "example-plugin" / "1.0.0" / fname2
            zpath2.parent.mkdir(parents=True, exist_ok=True)
            zpath2.write_bytes(zip2)
            revs = []
            if include_revocation:
                revs.append(
                    {
                        "id": "rev-drill-001",
                        "scope": "version",
                        "version_range": ">=1.0.0,<1.0.1",
                        "reason": "撤销演练规则",
                    }
                )
            p2 = {
                "plugin_id": "example-plugin",
                "repo": "Lumichera/example-plugin",
                "schema_version": 1,
                "type": "FaceDetect",
                "name": "示例插件",
                "versions": [
                    {
                        "version": "1.0.0",
                        "tag": "v1.0.0",
                        "mode": "external",
                        "commit_sha": "b" * 40,
                        "release_id": 10002,
                        "prerelease": False,
                        "approved": True,
                        "assets": [
                            {
                                "file": fname2,
                                "asset_id": 20002,
                                "download_url": f"https://github.com/Lumichera/example-plugin/releases/download/v1.0.0/{fname2}",
                                "sha256": sha2,
                                "size": len(zip2),
                                "os": "linux",
                                "arch": "amd64",
                                "min_service_version": "",
                                "max_service_version": "",
                            }
                        ],
                    }
                ],
                "revocations": revs,
            }
            (plugins_dir / "example-plugin.yaml").write_text(
                yaml.safe_dump(p2, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )

        return plugins_dir, rev_file, cache_dir


class PanelAndTufIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control_dir = _resolve_control_dir()
        if not shutil.which("tuf"):
            raise unittest.SkipTest("未找到 go-tuf CLI (`tuf`)")

    def _build_publish_batch(
        self,
        harness: _TufTestHarness,
        batch_dir: Path,
        *,
        base_url: str,
        bootstrap: bool,
        catalog_revision: int,
        revocations_revision: int,
        include_revocation: bool,
        icon_bytes: bytes | None,
        with_panel: bool = True,
        published_at: str = "2026-12-07T06:00:00Z",
    ) -> dict:
        reg_root = batch_dir / "reg"
        plugins_dir, rev_file, cache_dir = harness.write_registry_fixture(
            reg_root,
            catalog_revision=catalog_revision,
            revocations_revision=revocations_revision,
            include_revocation=include_revocation,
            icon_bytes=icon_bytes,
        )
        dist_dir = batch_dir / "dist"
        build_catalog.build_catalog(
            registry_dir=str(plugins_dir),
            revision_file=str(rev_file),
            out_dir=str(dist_dir),
            verified_assets_dir=str(cache_dir),
            no_download=True,
        )
        panel_staging = batch_dir / "panel-staging"
        if with_panel:
            build_summary = harness.run_build_panel(
                catalog=dist_dir / "targets" / "catalog.json",
                revocations=dist_dir / "targets" / "revocations.json",
                output_dir=panel_staging,
                icons_dir=dist_dir / "targets" / "icons",
                published_at=published_at,
            )
            harness.run_cli(
                "build-panel-manifest",
                "--panel-dir",
                str(panel_staging),
                "--catalog",
                str(dist_dir / "targets" / "catalog.json"),
                "--revocations",
                str(dist_dir / "targets" / "revocations.json"),
                "--legacy-panel",
                str(dist_dir / "panel.json"),
                "--control-dir",
                str(self.control_dir),
                "--out",
                str(dist_dir / "targets" / "panel-manifest.json"),
            )
        else:
            build_summary = None

        repo_dir = batch_dir / "tufrepo"
        prev_state = batch_dir / "prev-state.json"
        prev_cache = batch_dir / "prev-cache"
        expected_out = batch_dir / "expected.json"
        harness.copy_online_keys(repo_dir)

        fetch_args = [
            "fetch",
            "--base-url",
            base_url,
            "--repo-dir",
            str(repo_dir),
            "--state-out",
            str(prev_state),
            "--client-cache-dir",
            str(prev_cache),
        ]
        if bootstrap:
            fetch_args += ["--bootstrap-root", str(harness.root_json)]
        else:
            fetch_args += ["--trusted-root", str(harness.root_json), "--allow-expired-recovery"]
        harness.run_cli(*fetch_args)

        harness.sign_targets_and_commit(repo_dir, dist_dir / "targets")

        check_args = [
            "check-publish",
            "--repo-dir",
            str(repo_dir),
            "--prev-state",
            str(prev_state),
            "--require-targets-bump",
            "--require-snapshot-bump",
            "--catalog",
            str(dist_dir / "targets" / "catalog.json"),
            "--revocations",
            str(dist_dir / "targets" / "revocations.json"),
            "--trusted-root",
            str(harness.root_json),
            "--expected-out",
            str(expected_out),
        ]
        if with_panel:
            check_args += [
                "--panel-dir",
                str(panel_staging),
                "--legacy-panel",
                str(dist_dir / "panel.json"),
                "--control-dir",
                str(self.control_dir),
            ]
        harness.run_cli(*check_args)

        asm_args = ["assemble", "--repo-dir", str(repo_dir), "--dist", str(dist_dir)]
        if with_panel:
            asm_args += ["--panel-dir", str(panel_staging), "--control-dir", str(self.control_dir)]
        harness.run_cli(*asm_args)

        return {
            "dist": dist_dir,
            "repo": repo_dir,
            "plugins_dir": plugins_dir,
            "panel_staging": panel_staging,
            "prev_state": prev_state,
            "prev_cache": prev_cache,
            "expected": expected_out,
            "build_summary": build_summary,
        }

    def test_01_bootstrap_publish_1_to_2_icons_placeholder_and_sync_preview(self):
        """覆盖：首次播种、1->2 发布、合规真实图标 + 占位图回退、旧摘要与别名兼容、Pages 滞后旧批次失败、控制侧 sync-preview。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty_dir = work / "empty-site"
            empty_dir.mkdir()
            server = _MutableStaticServer(empty_dir)
            try:
                png1 = _make_valid_png(32, 32, (0x10, 0x90, 0xD0, 0xFF))
                sha1 = hashlib.sha256(png1).hexdigest()

                # 1. 首次播种（修订 1/1，含真实合规 PNG 图标 + 无效图标占位回退）
                b1 = self._build_publish_batch(
                    harness,
                    work / "batch1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=png1,
                )
                # 检查签名目录中的 icon 引用、归一化 .png 扩展名、占位图插件省略 icon、旧摘要和无前缀别名
                cat1 = json.loads((b1["dist"] / "data" / "catalog.json").read_text(encoding="utf-8"))
                by_id = {p["plugin_id"]: p for p in cat1["plugins"]}
                self.assertEqual(
                    by_id["demo_with_icon"]["icon"],
                    {"path": f"icons/{sha1}.png", "sha256": sha1},
                )
                self.assertNotIn("icon", by_id["example-plugin"])
                self.assertEqual(b1["build_summary"]["copied_icons"], [f"icons/{sha1}.png"])
                self.assertIn("example-plugin", b1["build_summary"]["fallback_placeholder_plugins"])
                # 旧 panel.json 与 targets/icons/<sha256>.png 无前缀别名
                legacy1 = json.loads((b1["dist"] / "panel.json").read_text(encoding="utf-8"))
                legacy_by_id = {p["plugin_id"]: p for p in legacy1["plugins"]}
                self.assertEqual(legacy_by_id["demo_with_icon"]["icon"], f"targets/icons/{sha1}.png")
                self.assertNotIn("icon", legacy_by_id["example-plugin"])
                self.assertTrue((b1["dist"] / "targets" / "icons" / f"{sha1}.png").is_file())
                self.assertTrue((b1["dist"] / ".nojekyll").is_file())

                # 上线批次 1 并验收
                server.set_root(b1["dist"])
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--expected-state",
                    str(b1["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # 2. 合法 1 -> 2 发布（新图标 + 撤销规则 rev-drill-001）
                png2 = _make_valid_png(48, 48, (0xE0, 0x40, 0x30, 0xFF))
                b2 = self._build_publish_batch(
                    harness,
                    work / "batch2",
                    base_url=server.base_url,
                    bootstrap=False,
                    catalog_revision=2,
                    revocations_revision=2,
                    include_revocation=True,
                    icon_bytes=png2,
                )

                # 模拟 Pages CDN 仍返回上一批次（批次 1）：verify 必须失败！
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(b2["prev_cache"]),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )

                # 切换 Pages 到批次 2，新/旧缓存客户端均通过
                server.set_root(b2["dist"])
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(b2["prev_cache"]),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # 3. 核对控制侧 sync-preview 能直接消费本次签名目录（含新 icon 字段与撤销规则）
                env = dict(os.environ)
                env["PYTHONPATH"] = str(self.control_dir)
                env["PYTHONUTF8"] = "1"
                sync_proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "app.cli",
                        "sync-preview",
                        "--registry-url",
                        server.base_url,
                        "--root",
                        str(harness.root_json),
                        "--cache-dir",
                        str(work / "sync-preview-cache"),
                        "--sync-only",
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                )
                self.assertEqual(sync_proc.returncode, 0, sync_proc.stdout + sync_proc.stderr)
                sync_doc = json.loads(sync_proc.stdout)
                self.assertTrue(sync_doc["ok"])
                self.assertEqual(sync_doc["catalog_revision"], 2)
                self.assertEqual(sync_doc["revocations_revision"], 2)
                self.assertFalse(sync_doc["used_fallback"])
            finally:
                server.close()

    def test_02_revision_byte_constraints_rollbacks_and_legacy_prev_state(self):
        """覆盖：独立修订回退、同修订改字节（含非结构变化）、历史无摘要 prev_state 回退、候选输入不一致。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty_dir = work / "empty"
            empty_dir.mkdir()
            server = _MutableStaticServer(empty_dir)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=2,
                    revocations_revision=2,
                    include_revocation=True,
                    icon_bytes=_make_valid_png(),
                )
                server.set_root(b1["dist"])

                # 拉回作为 prev_state（含 sha256/sha512/size）
                base_fetch_repo = work / "base-fetch"
                base_prev_state = work / "base-prev-state.json"
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(base_fetch_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(base_prev_state),
                )
                prev_doc = json.loads(base_prev_state.read_text(encoding="utf-8"))
                self.assertIn("sha256", prev_doc["catalog"])
                self.assertIn("sha512", prev_doc["catalog"])
                self.assertIn("size", prev_doc["catalog"])
                self.assertIn("sha256", prev_doc["revocations"])

                def _stage_and_check(
                    case_name: str,
                    cat_bytes: bytes,
                    rev_bytes: bytes,
                    *,
                    custom_prev: dict | None = None,
                    expect_ok: bool,
                ):
                    cdir = work / case_name
                    repo = cdir / "repo"
                    shutil.copytree(base_fetch_repo, repo)
                    harness.copy_online_keys(repo)
                    tdir = cdir / "targets"
                    tdir.mkdir(parents=True)
                    (tdir / "catalog.json").write_bytes(cat_bytes)
                    (tdir / "revocations.json").write_bytes(rev_bytes)
                    harness.sign_targets_and_commit(repo, tdir)
                    ps = cdir / "prev.json"
                    ps.write_text(
                        json.dumps(custom_prev if custom_prev is not None else prev_doc),
                        encoding="utf-8",
                    )
                    harness.run_cli(
                        "check-publish",
                        "--repo-dir",
                        str(repo),
                        "--prev-state",
                        str(ps),
                        "--require-targets-bump",
                        "--require-snapshot-bump",
                        "--catalog",
                        str(tdir / "catalog.json"),
                        "--revocations",
                        str(tdir / "revocations.json"),
                        expect_ok=expect_ok,
                    )

                orig_cat_bytes = (b1["dist"] / "data" / "catalog.json").read_bytes()
                orig_rev_bytes = (b1["dist"] / "data" / "revocations.json").read_bytes()
                orig_cat = json.loads(orig_cat_bytes.decode("utf-8"))
                orig_rev = json.loads(orig_rev_bytes.decode("utf-8"))

                # 1) 同字节同修订（例如仅人工续签 targets）-> 通过
                _stage_and_check("same-bytes-ok", orig_cat_bytes, orig_rev_bytes, expect_ok=True)

                # 2) catalog 同修订改原始字节（仅加尾随换行，plugins 未变）-> 必须失败！
                _stage_and_check(
                    "cat-same-rev-byte-change",
                    orig_cat_bytes + b"\n",
                    orig_rev_bytes,
                    expect_ok=False,
                )

                # 3) revocations 同修订改原始字节（仅加空格，rules/releases 未变）-> 必须失败！
                _stage_and_check(
                    "rev-same-rev-byte-change",
                    orig_cat_bytes,
                    orig_rev_bytes + b" ",
                    expect_ok=False,
                )

                # 4) catalog 独立修订回退（2 -> 1），即使 revocations 递增 -> 必须失败！
                cat_rb = dict(orig_cat, revision=1)
                rev_inc = dict(orig_rev, revision=3)
                _stage_and_check(
                    "cat-rollback",
                    json.dumps(cat_rb).encode("utf-8"),
                    json.dumps(rev_inc).encode("utf-8"),
                    expect_ok=False,
                )

                # 5) revocations 独立修订回退（2 -> 1），即使 catalog 递增 -> 必须失败！
                cat_inc = dict(orig_cat, revision=3)
                rev_rb = dict(orig_rev, revision=1)
                _stage_and_check(
                    "rev-rollback",
                    json.dumps(cat_inc).encode("utf-8"),
                    json.dumps(rev_rb).encode("utf-8"),
                    expect_ok=False,
                )

                # 6) 历史无摘要 prev_state：移除 sha256/sha512/size 后回退结构比对
                legacy_prev = json.loads(json.dumps(prev_doc))
                for sec in ("catalog", "revocations"):
                    for k in ("sha256", "sha512", "size"):
                        legacy_prev[sec].pop(k, None)
                # 仅空白变化且结构未变 -> 兼容旧状态允许通过
                _stage_and_check(
                    "legacy-no-digest-ws-ok",
                    orig_cat_bytes + b"\n",
                    orig_rev_bytes + b"\n",
                    custom_prev=legacy_prev,
                    expect_ok=True,
                )
                # 结构改变但 revision 未递增 -> 仍失败
                mutated_rev = dict(orig_rev, releases=["rev-old-000"])
                _stage_and_check(
                    "legacy-no-digest-struct-fail",
                    orig_cat_bytes,
                    json.dumps(mutated_rev).encode("utf-8"),
                    custom_prev=legacy_prev,
                    expect_ok=False,
                )
            finally:
                server.close()

    def test_03_panel_tampering_manifest_and_cross_batch_rejections(self):
        """覆盖：URL 错误、跨批替换、HTML/JS/CSS 篡改、清单缺项、图标坏、旧摘要缺失、符号链接拒绝。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty_dir = work / "empty"
            empty_dir.mkdir()
            server = _MutableStaticServer(empty_dir)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(16, 16, (1, 2, 3, 255)),
                )
                server.set_root(b1["dist"])
                b2 = self._build_publish_batch(
                    harness,
                    work / "b2",
                    base_url=server.base_url,
                    bootstrap=False,
                    catalog_revision=2,
                    revocations_revision=2,
                    include_revocation=True,
                    icon_bytes=_make_valid_png(16, 16, (9, 8, 7, 255)),
                )

                def _copy_dist(name: str) -> Path:
                    dst = work / name
                    shutil.copytree(b2["dist"], dst)
                    return dst

                def _check_dist(d: Path, *, expect_ok: bool):
                    harness.run_cli(
                        "check-publish",
                        "--repo-dir",
                        str(b2["repo"]),
                        "--prev-state",
                        str(b2["prev_state"]),
                        "--require-targets-bump",
                        "--require-snapshot-bump",
                        "--panel-dir",
                        str(d),
                        "--control-dir",
                        str(self.control_dir),
                        "--require-nojekyll",
                        expect_ok=expect_ok,
                    )

                # 基线通过
                _check_dist(b2["dist"], expect_ok=True)

                # 1) panel-config.json URL 篡改
                d_url = _copy_dist("bad-url")
                cfg = json.loads((d_url / "panel-config.json").read_text(encoding="utf-8"))
                cfg["catalog_url"] = "./data/catalog-v2.json"
                (d_url / "panel-config.json").write_text(json.dumps(cfg), encoding="utf-8")
                _check_dist(d_url, expect_ok=False)

                # 2) 跨批次替换 panel-config.json（批次 1 替换批次 2）
                d_cross = _copy_dist("cross-batch")
                shutil.copy2(b1["dist"] / "panel-config.json", d_cross / "panel-config.json")
                _check_dist(d_cross, expect_ok=False)

                # 3) HTML / JS / CSS 任意字节篡改
                for rel in ("index.html", "assets/panel.js", "assets/panel.css"):
                    d_t = _copy_dist("tamper-" + rel.replace("/", "-"))
                    (d_t / rel).write_bytes((d_t / rel).read_bytes() + b"\n/* tamper */\n")
                    _check_dist(d_t, expect_ok=False)

                # 4) 图标字节损坏
                d_icon = _copy_dist("bad-icon")
                icon_files = list((d_icon / "icons").glob("*.png"))
                self.assertEqual(len(icon_files), 1)
                icon_files[0].write_bytes(b"corrupt-icon-bytes")
                _check_dist(d_icon, expect_ok=False)

                # 5) 旧兼容 panel.json 缺失
                d_nolegacy = _copy_dist("missing-legacy")
                (d_nolegacy / "panel.json").unlink()
                _check_dist(d_nolegacy, expect_ok=False)

                # 6) .nojekyll 缺失在本地组装预检失败
                d_noj = _copy_dist("missing-nojekyll")
                (d_noj / ".nojekyll").unlink()
                _check_dist(d_noj, expect_ok=False)

                # 7) 清单缺项（从 panel-manifest.json 删掉一条并重新签名，check-publish 必须拒绝）
                bad_manifest_dir = work / "bad-manifest-case"
                bad_repo = bad_manifest_dir / "repo"
                shutil.copytree(b1["repo"], bad_repo)
                harness.copy_online_keys(bad_repo)
                bad_targets = bad_manifest_dir / "targets"
                bad_targets.mkdir(parents=True)
                shutil.copy2(b2["dist"] / "data" / "catalog.json", bad_targets / "catalog.json")
                shutil.copy2(b2["dist"] / "data" / "revocations.json", bad_targets / "revocations.json")
                m_doc = json.loads(
                    tuf_publish._load_committed_target_bytes(str(b2["repo"]), "panel-manifest.json").decode("utf-8")
                )
                m_doc["files"] = [e for e in m_doc["files"] if e["path"] != "assets/panel.js"]
                (bad_targets / "panel-manifest.json").write_text(json.dumps(m_doc), encoding="utf-8")
                harness.sign_targets_and_commit(bad_repo, bad_targets)
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(bad_repo),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-dir",
                    str(b2["dist"]),
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
            finally:
                server.close()

    def test_04_renewal_preserve_full_panel_dual_404_and_legacy_compat(self):
        """覆盖：续签保留完整面板（timestamp-only 与 snapshot+timestamp）、有清单时双 404 必败、无清单旧站双 404 兼容与半套失败。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty_dir = work / "empty"
            empty_dir.mkdir()
            server = _MutableStaticServer(empty_dir)
            try:
                # === A. 完整面板站点续签 ===
                b1 = self._build_publish_batch(
                    harness,
                    work / "full-b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(),
                )
                server.set_root(b1["dist"])

                # A1: 有签名清单但双入口均返回 404 -> preserve-panel 必须失败！
                r_fail_dir = work / "renew-signed-dual404"
                r_fail_repo = r_fail_dir / "tufrepo"
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_fail_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(r_fail_dir / "prev.json"),
                )
                server.status_overrides["/index.html"] = (404, b"")
                server.status_overrides["/panel-config.json"] = (404, b"")
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_fail_repo),
                    "--out",
                    str(r_fail_dir / "preserved"),
                    "--state-out",
                    str(r_fail_dir / "state.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertFalse((r_fail_dir / "preserved").exists())
                self.assertFalse((r_fail_dir / "state.json").exists())
                server.status_overrides.clear()

                # A2: 有签名清单且线上某静态资产（panel.js）被篡改 -> preserve-panel 失败且不输出半成品
                server.status_overrides["/assets/panel.js"] = (200, b"// tampered")
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_fail_repo),
                    "--out",
                    str(r_fail_dir / "preserved2"),
                    "--state-out",
                    str(r_fail_dir / "state2.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertFalse((r_fail_dir / "preserved2").exists())
                server.status_overrides.clear()

                # A3: 正常续签（仅 timestamp 续签，snapshot 与 targets 版本均不变）
                r_ts = work / "renew-ts-only"
                r_ts_repo = r_ts / "tufrepo"
                harness.copy_online_keys(r_ts_repo, roles=("snapshot", "timestamp"))
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_ts_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(r_ts / "prev.json"),
                    "--client-cache-dir",
                    str(r_ts / "prev-cache"),
                )
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_ts_repo),
                    "--out",
                    str(r_ts / "preserved"),
                    "--state-out",
                    str(r_ts / "state.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--control-dir",
                    str(self.control_dir),
                )
                st_doc = json.loads((r_ts / "state.json").read_text(encoding="utf-8"))
                self.assertEqual(st_doc["mode"], "full")
                self.assertTrue(st_doc["has_full_panel"])

                harness.resign_online_and_commit(r_ts_repo, renew_snapshot=False)
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(r_ts_repo),
                    "--dist",
                    str(r_ts / "dist"),
                    "--panel-dir",
                    str(r_ts / "preserved"),
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(r_ts_repo),
                    "--prev-state",
                    str(r_ts / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-dir",
                    str(r_ts / "dist"),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    "--trusted-root",
                    str(harness.root_json),
                    "--expected-out",
                    str(r_ts / "expected.json"),
                )
                server.set_root(r_ts / "dist")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(r_ts / "prev.json"),
                    "--prev-metadata-dir",
                    str(r_ts / "prev-cache"),
                    "--expected-state",
                    str(r_ts / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )
                # 验证续签后线上删掉 index.html 会被 verify --panel-mode required 拦截
                server.status_overrides["/index.html"] = (404, b"")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--expected-state",
                    str(r_ts / "expected.json"),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                server.status_overrides.clear()

                # === B. 无签名清单的旧站模式（新独立服务器 + 独立 harness） ===
                h_legacy = _TufTestHarness(work / "legacy-harness", self.control_dir)
                empty2 = work / "empty2"
                empty2.mkdir()
                srv_legacy = _MutableStaticServer(empty2)
                try:
                    bl = self._build_publish_batch(
                        h_legacy,
                        work / "legacy-b1",
                        base_url=srv_legacy.base_url,
                        bootstrap=True,
                        catalog_revision=1,
                        revocations_revision=1,
                        include_revocation=False,
                        icon_bytes=_make_valid_png(),
                        with_panel=False,
                    )
                    srv_legacy.set_root(bl["dist"])

                    rl = work / "renew-legacy"
                    rl_repo = rl / "tufrepo"
                    h_legacy.copy_online_keys(rl_repo, roles=("snapshot", "timestamp"))
                    h_legacy.run_cli(
                        "fetch",
                        "--base-url",
                        srv_legacy.base_url,
                        "--repo-dir",
                        str(rl_repo),
                        "--trusted-root",
                        str(h_legacy.root_json),
                        "--state-out",
                        str(rl / "prev.json"),
                        "--client-cache-dir",
                        str(rl / "prev-cache"),
                    )

                    # B1: 半套站点（index.html 200，panel-config.json 404）-> 必须失败
                    srv_legacy.status_overrides["/index.html"] = (200, b"<html></html>")
                    h_legacy.run_cli(
                        "preserve-panel",
                        "--base-url",
                        srv_legacy.base_url,
                        "--repo-dir",
                        str(rl_repo),
                        "--out",
                        str(rl / "preserved-half"),
                        "--state-out",
                        str(rl / "state-half.json"),
                        "--trusted-root",
                        str(h_legacy.root_json),
                        expect_ok=False,
                    )
                    srv_legacy.status_overrides.clear()

                    # B2: 旧站 panel.json 返回 HTTP 500 -> 必须失败
                    srv_legacy.status_overrides["/panel.json"] = (500, b"err")
                    h_legacy.run_cli(
                        "preserve-panel",
                        "--base-url",
                        srv_legacy.base_url,
                        "--repo-dir",
                        str(rl_repo),
                        "--out",
                        str(rl / "preserved-500"),
                        "--state-out",
                        str(rl / "state-500.json"),
                        "--trusted-root",
                        str(h_legacy.root_json),
                        expect_ok=False,
                    )
                    srv_legacy.status_overrides.clear()

                    # B3: 旧站双入口 404 且 panel.json 200 -> 保留 panel.json 并续签成功
                    h_legacy.run_cli(
                        "preserve-panel",
                        "--base-url",
                        srv_legacy.base_url,
                        "--repo-dir",
                        str(rl_repo),
                        "--out",
                        str(rl / "preserved"),
                        "--state-out",
                        str(rl / "state.json"),
                        "--trusted-root",
                        str(h_legacy.root_json),
                    )
                    l_state = json.loads((rl / "state.json").read_text(encoding="utf-8"))
                    self.assertEqual(l_state["mode"], "legacy")
                    self.assertFalse(l_state["has_full_panel"])
                    self.assertTrue(l_state["has_legacy_panel"])

                    h_legacy.resign_online_and_commit(rl_repo, renew_snapshot=True)
                    h_legacy.run_cli(
                        "assemble",
                        "--repo-dir",
                        str(rl_repo),
                        "--dist",
                        str(rl / "dist"),
                        "--panel-dir",
                        str(rl / "preserved"),
                    )
                    self.assertTrue((rl / "dist" / "panel.json").is_file())
                    h_legacy.run_cli(
                        "check-publish",
                        "--repo-dir",
                        str(rl_repo),
                        "--prev-state",
                        str(rl / "prev.json"),
                        "--require-root-unchanged",
                        "--require-targets-unchanged",
                        "--require-snapshot-bump",
                        "--trusted-root",
                        str(h_legacy.root_json),
                        "--expected-out",
                        str(rl / "expected.json"),
                    )
                    srv_legacy.set_root(rl / "dist")
                    h_legacy.run_cli(
                        "verify",
                        "--base-url",
                        srv_legacy.base_url,
                        "--root",
                        str(h_legacy.root_json),
                        "--prev-state",
                        str(rl / "prev.json"),
                        "--prev-metadata-dir",
                        str(rl / "prev-cache"),
                        "--expected-state",
                        str(rl / "expected.json"),
                        "--require-root-unchanged",
                        "--require-targets-unchanged",
                        "--require-snapshot-bump",
                        "--panel-mode",
                        "none",
                    )

                    # B4: 旧站 panel.json 明确返回 404 -> 告警并允许继续
                    srv_legacy.status_overrides["/panel.json"] = (404, b"")
                    proc404 = h_legacy.run_cli(
                        "preserve-panel",
                        "--base-url",
                        srv_legacy.base_url,
                        "--repo-dir",
                        str(rl_repo),
                        "--out",
                        str(rl / "preserved-no-legacy"),
                        "--state-out",
                        str(rl / "state-no-legacy.json"),
                        "--trusted-root",
                        str(h_legacy.root_json),
                    )
                    self.assertIn("::warning::", proc404.stdout)
                    l_state404 = json.loads(
                        (rl / "state-no-legacy.json").read_text(encoding="utf-8")
                    )
                    self.assertFalse(l_state404["has_legacy_panel"])
                finally:
                    srv_legacy.close()
            finally:
                server.close()

    def test_05_expired_recovery_verifies_signatures_and_candidate_freshness(self):
        """覆盖：过期恢复路径仍验证签名链，篡改签名必败，重签后对候选新鲜元数据运行完整客户端验收。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty_dir = work / "empty"
            empty_dir.mkdir()
            server = _MutableStaticServer(empty_dir)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "exp-b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(),
                )
                # 构造一份已过期但由真实 timestamp 测试私钥通过 go-tuf sign-payload 签名的 timestamp.json
                expired_dist = work / "expired-dist"
                shutil.copytree(b1["dist"], expired_dist)
                ts_path = expired_dist / "metadata" / "timestamp.json"
                ts_doc = json.loads(ts_path.read_text(encoding="utf-8"))
                ts_doc["signed"]["expires"] = (
                    datetime.now(timezone.utc) - timedelta(days=2)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                canonical_payload = json.dumps(
                    ts_doc["signed"], separators=(",", ":"), sort_keys=True
                ).encode("utf-8")
                payload_fp = work / "expired-ts.payload"
                payload_fp.write_bytes(canonical_payload)
                sig_proc = harness._run_tuf(
                    b1["repo"], ["sign-payload", "--role=timestamp", str(payload_fp)]
                )
                ts_doc["signatures"] = json.loads(sig_proc.stdout)
                ts_path.write_text(
                    json.dumps(ts_doc, separators=(",", ":")), encoding="utf-8"
                )

                server.set_root(expired_dist)

                # 1) 不开启 --allow-expired-recovery 时 fetch 必须失败
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "no-rec-repo"),
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )

                # 2) 篡改过期 timestamp 签名后，即使开启 --allow-expired-recovery 也必须失败！
                bad_sig_bytes = ts_path.read_bytes()
                bad_ts_doc = json.loads(bad_sig_bytes.decode("utf-8"))
                bad_ts_doc["signatures"][0]["sig"] = "00" * 64
                server.status_overrides["/metadata/timestamp.json"] = (
                    200,
                    json.dumps(bad_ts_doc).encode("utf-8"),
                )
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "bad-sig-repo"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    expect_ok=False,
                )
                server.status_overrides.clear()

                # 3) 合法过期恢复：fetch + preserve-panel -> 重签新鲜 timestamp -> check-publish 完整新鲜客户端验收 -> 线上验收
                rec_dir = work / "rec-ok"
                rec_repo = rec_dir / "tufrepo"
                harness.copy_online_keys(rec_repo, roles=("snapshot", "timestamp"))
                proc = harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(rec_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    "--state-out",
                    str(rec_dir / "prev.json"),
                    "--client-cache-dir",
                    str(rec_dir / "prev-cache"),
                )
                self.assertIn("过期恢复", proc.stdout)
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(rec_repo),
                    "--out",
                    str(rec_dir / "preserved"),
                    "--state-out",
                    str(rec_dir / "state.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.resign_online_and_commit(rec_repo, renew_snapshot=False)
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(rec_repo),
                    "--dist",
                    str(rec_dir / "dist"),
                    "--panel-dir",
                    str(rec_dir / "preserved"),
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(rec_repo),
                    "--prev-state",
                    str(rec_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-dir",
                    str(rec_dir / "dist"),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    "--trusted-root",
                    str(harness.root_json),
                    "--expected-out",
                    str(rec_dir / "expected.json"),
                )
                server.set_root(rec_dir / "dist")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(rec_dir / "prev.json"),
                    "--prev-metadata-dir",
                    str(rec_dir / "prev-cache"),
                    "--expected-state",
                    str(rec_dir / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )
            finally:
                server.close()

    def test_06_build_catalog_strict_verified_cache_and_workflows_contract(self):
        """覆盖：build_catalog --verified-assets-dir --no-download 缺缓存必败，及工作流固定提交与密钥顺序约束。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            plugins_dir, rev_file, cache_dir = harness.write_registry_fixture(
                work / "reg",
                catalog_revision=1,
                revocations_revision=1,
                icon_bytes=_make_valid_png(),
            )
            # 删除一个缓存 ZIP 后 --no-download 必须报错，不能静默回退
            shutil.rmtree(cache_dir / "demo_with_icon")
            with self.assertRaises(SystemExit):
                build_catalog.build_catalog(
                    registry_dir=str(plugins_dir),
                    revision_file=str(rev_file),
                    out_dir=str(work / "out"),
                    verified_assets_dir=str(cache_dir),
                    no_download=True,
                )

        # 核对工作流固定提交、外部检出置于密钥物化前且 persist-credentials: false
        pinned_control_sha = "b6bdad1d4b1a8bf831c2545ff65df60e994ebbf6"
        for wf_name in ("sign-publish.yml", "renew.yml"):
            wf_path = REPO_ROOT / ".github" / "workflows" / wf_name
            wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
            job = next(iter(wf["jobs"].values()))
            steps = job["steps"]
            checkout_idx = next(
                i
                for i, s in enumerate(steps)
                if str(s.get("uses", "")).startswith("actions/checkout@")
                and (s.get("with") or {}).get("repository") == "Lumichera/lumichera_plugins_control"
            )
            key_idx = next(
                i for i, s in enumerate(steps) if "Materialize" in (s.get("name") or "")
            )
            self.assertLess(
                checkout_idx,
                key_idx,
                f"{wf_name}: 外部控制仓库检出必须置于密钥物化之前",
            )
            with_cfg = steps[checkout_idx]["with"]
            self.assertEqual(with_cfg["ref"], pinned_control_sha)
            self.assertIs(with_cfg.get("persist-credentials"), False)

        # validate.yml 已与面板/签名/续签工作流统一至同一固定提交
        val_wf = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
        )
        val_checkout = next(
            s
            for s in val_wf["jobs"]["validate"]["steps"]
            if (s.get("with") or {}).get("repository") == "Lumichera/lumichera_plugins_control"
        )
        self.assertEqual(val_checkout["with"]["ref"], pinned_control_sha)
        self.assertIs(val_checkout["with"].get("persist-credentials"), False)

        # panel-ci.yml 为只读权限且固定提交一致
        ci_wf = yaml.safe_load(
            (REPO_ROOT / ".github" / "workflows" / "panel-ci.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(ci_wf["permissions"], {"contents": "read"})
        ci_checkout = next(
            s
            for s in ci_wf["jobs"]["panel-tuf-tests"]["steps"]
            if (s.get("with") or {}).get("repository") == "Lumichera/lumichera_plugins_control"
        )
        self.assertEqual(ci_checkout["with"]["ref"], pinned_control_sha)
        self.assertIs(ci_checkout["with"].get("persist-credentials"), False)

        # renew.yml 与 sign-publish.yml 必须显式传递 --expected-prev-mode
        renew_text = (REPO_ROOT / ".github" / "workflows" / "renew.yml").read_text(encoding="utf-8")
        self.assertGreaterEqual(renew_text.count("--require-root-unchanged"), 2)
        self.assertGreaterEqual(renew_text.count("--require-targets-unchanged"), 2)
        self.assertGreaterEqual(renew_text.count("--expected-prev-mode fetched"), 2)
        pub_text = (REPO_ROOT / ".github" / "workflows" / "sign-publish.yml").read_text(encoding="utf-8")
        self.assertGreaterEqual(pub_text.count("--expected-prev-mode"), 3)

    def _sign_role_doc(self, harness: _TufTestHarness, repo_dir: Path, role: str, doc: dict) -> bytes:
        canonical = json.dumps(doc["signed"], separators=(",", ":"), sort_keys=True).encode("utf-8")
        payload_fp = repo_dir / f".sign-{role}.payload"
        payload_fp.write_bytes(canonical)
        sig_proc = harness._run_tuf(repo_dir, ["sign-payload", f"--role={role}", str(payload_fp)])
        payload_fp.unlink(missing_ok=True)
        out_doc = {"signed": doc["signed"], "signatures": json.loads(sig_proc.stdout)}
        return json.dumps(out_doc, separators=(",", ":")).encode("utf-8")

    def test_07_renewal_rejects_same_version_different_bytes_for_unchanged_roles(self):
        """P1 回归：续签时同版本号但不同原始字节的 targets / snapshot / root 均必须被拦截。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty = work / "empty"
            empty.mkdir()
            server = _MutableStaticServer(empty)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(),
                )
                server.set_root(b1["dist"])

                # 拉回合法基线并执行一次正常 timestamp 续签作为修改底座
                base_dir = work / "renew-base"
                base_repo = base_dir / "tufrepo"
                harness.copy_online_keys(base_repo, roles=("root", "targets", "snapshot", "timestamp"))
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(base_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(base_dir / "prev.json"),
                )
                harness.resign_online_and_commit(base_repo, renew_snapshot=False)
                # 基线通过
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(base_repo),
                    "--prev-state",
                    str(base_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--trusted-root",
                    str(harness.root_json),
                )

                # 1) 同版本号修改 targets.json 原始字节（改 expires 后用真实 targets 密钥重签，并同步更新 snapshot/timestamp）
                mut_tgt = work / "mut-targets"
                shutil.copytree(base_repo, mut_tgt)
                rep = mut_tgt / "repository"
                vers = tuf_publish._read_local_repo_state(str(mut_tgt))
                t_ver = vers["targets_version"]
                t_doc = json.loads((rep / f"{t_ver}.targets.json").read_text(encoding="utf-8"))
                t_doc["signed"]["expires"] = (
                    datetime.now(timezone.utc) + timedelta(days=80)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                new_t_bytes = self._sign_role_doc(harness, mut_tgt, "targets", t_doc)
                (rep / f"{t_ver}.targets.json").write_bytes(new_t_bytes)
                (rep / "targets.json").write_bytes(new_t_bytes)
                # 同步重签 snapshot（递增版本）与 timestamp 使其仍为合法 TUF 签名链
                s_ver = vers["snapshot_version"]
                s_doc = json.loads((rep / f"{s_ver}.snapshot.json").read_text(encoding="utf-8"))
                s_doc["signed"]["version"] = s_ver + 1
                s_doc["signed"]["meta"]["targets.json"] = {
                    "version": t_ver,
                    "length": len(new_t_bytes),
                    "hashes": {"sha512": hashlib.sha512(new_t_bytes).hexdigest()},
                }
                new_s_bytes = self._sign_role_doc(harness, mut_tgt, "snapshot", s_doc)
                (rep / f"{s_ver + 1}.snapshot.json").write_bytes(new_s_bytes)
                (rep / "snapshot.json").write_bytes(new_s_bytes)
                ts_doc = json.loads((rep / "timestamp.json").read_text(encoding="utf-8"))
                ts_doc["signed"]["version"] = vers["timestamp_version"] + 1
                ts_doc["signed"]["meta"]["snapshot.json"] = {
                    "version": s_ver + 1,
                    "length": len(new_s_bytes),
                    "hashes": {"sha512": hashlib.sha512(new_s_bytes).hexdigest()},
                }
                (rep / "timestamp.json").write_bytes(
                    self._sign_role_doc(harness, mut_tgt, "timestamp", ts_doc)
                )
                # 版本号 targets_version 未变，但字节已变 -> --require-targets-unchanged 必须拒绝！
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(mut_tgt),
                    "--prev-state",
                    str(base_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-bump",
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )

                # 2) 同版本号修改 snapshot.json 原始字节（仅重签 snapshot 同版本，不改版本号）-> --require-snapshot-unchanged 必须拒绝！
                mut_snap = work / "mut-snapshot"
                shutil.copytree(base_repo, mut_snap)
                rep_s = mut_snap / "repository"
                s_doc2 = json.loads((rep_s / f"{s_ver}.snapshot.json").read_text(encoding="utf-8"))
                s_doc2["signed"]["expires"] = (
                    datetime.now(timezone.utc) + timedelta(days=10)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                new_s2 = self._sign_role_doc(harness, mut_snap, "snapshot", s_doc2)
                (rep_s / f"{s_ver}.snapshot.json").write_bytes(new_s2)
                (rep_s / "snapshot.json").write_bytes(new_s2)
                ts_doc2 = json.loads((rep_s / "timestamp.json").read_text(encoding="utf-8"))
                ts_doc2["signed"]["meta"]["snapshot.json"] = {
                    "version": s_ver,
                    "length": len(new_s2),
                    "hashes": {"sha512": hashlib.sha512(new_s2).hexdigest()},
                }
                (rep_s / "timestamp.json").write_bytes(
                    self._sign_role_doc(harness, mut_snap, "timestamp", ts_doc2)
                )
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(mut_snap),
                    "--prev-state",
                    str(base_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )

                # 3) 同版本号修改 1.root.json 原始字节 -> --require-root-unchanged 必须拒绝！
                mut_root = work / "mut-root"
                shutil.copytree(base_repo, mut_root)
                rep_r = mut_root / "repository"
                (rep_r / "1.root.json").write_bytes((rep_r / "1.root.json").read_bytes() + b"\n")
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(mut_root),
                    "--prev-state",
                    str(base_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    expect_ok=False,
                )
            finally:
                server.close()

    def test_08_expected_state_schema_and_control_dir_required_in_full_mode(self):
        """P1 & P2 回归：--expected-state 必须完整且与 --panel-mode 一致；完整面板模式缺少 --control-dir 必败。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)

            # A. --expected-state 结构校验在访问任何远端 URL 前即失败（使用不可达地址证明未发网络请求）
            valid_dig = {"size": 10, "sha256": "a" * 64, "sha512": "b" * 128}
            base_full = {
                "root_version": 1,
                "targets_version": 1,
                "snapshot_version": 1,
                "timestamp_version": 1,
                "has_panel_manifest": True,
                "targets": {
                    "catalog.json": dict(valid_dig),
                    "revocations.json": dict(valid_dig),
                    "panel-manifest.json": dict(valid_dig),
                },
            }
            bad_cases = [
                ("empty", {}, "none"),
                ("missing-role", {k: v for k, v in base_full.items() if k != "snapshot_version"}, "required"),
                ("bool-version", {**base_full, "root_version": True}, "required"),
                ("missing-sha512", {
                    **base_full,
                    "targets": {
                        **base_full["targets"],
                        "catalog.json": {"size": 10, "sha256": "a" * 64},
                    },
                }, "required"),
                ("bad-sha256", {
                    **base_full,
                    "targets": {
                        **base_full["targets"],
                        "revocations.json": {"size": 10, "sha256": "not-hex", "sha512": "b" * 128},
                    },
                }, "required"),
                ("mode-required-but-flag-false", {
                    **base_full,
                    "has_panel_manifest": False,
                    "targets": {
                        "catalog.json": dict(valid_dig),
                        "revocations.json": dict(valid_dig),
                    },
                }, "required"),
                ("mode-none-but-flag-true", base_full, "none"),
                ("flag-true-but-missing-manifest-target", {
                    **base_full,
                    "targets": {
                        "catalog.json": dict(valid_dig),
                        "revocations.json": dict(valid_dig),
                    },
                }, "required"),
                ("flag-false-but-has-manifest-target", {
                    **base_full,
                    "has_panel_manifest": False,
                }, "none"),
            ]
            for name, payload, pmode in bad_cases:
                ep = work / f"bad-exp-{name}.json"
                ep.write_text(json.dumps(payload), encoding="utf-8")
                args = [
                    "verify",
                    "--base-url",
                    "http://127.0.0.1:1",
                    "--root",
                    str(harness.root_json),
                    "--expected-state",
                    str(ep),
                    "--panel-mode",
                    pmode,
                ]
                if pmode == "required":
                    args += ["--control-dir", str(self.control_dir)]
                proc = harness.run_cli(*args, expect_ok=False)
                self.assertNotIn("网络错误", proc.stderr, f"{name} 不应访问网络才失败")

            # B. 完整面板子命令缺少有效 --control-dir 必须失败
            empty = work / "empty"
            empty.mkdir()
            server = _MutableStaticServer(empty)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(),
                )
                server.set_root(b1["dist"])
                bogus_ctrl = work / "not-a-control-dir"
                bogus_ctrl.mkdir()

                # 1) build-panel-manifest 缺 --control-dir / 无效目录 -> 失败
                harness.run_cli(
                    "build-panel-manifest",
                    "--panel-dir",
                    str(b1["panel_staging"]),
                    "--catalog",
                    str(b1["dist"] / "data" / "catalog.json"),
                    "--revocations",
                    str(b1["dist"] / "data" / "revocations.json"),
                    "--legacy-panel",
                    str(b1["dist"] / "panel.json"),
                    "--out",
                    str(work / "m1.json"),
                    expect_ok=False,
                )
                harness.run_cli(
                    "build-panel-manifest",
                    "--panel-dir",
                    str(b1["panel_staging"]),
                    "--catalog",
                    str(b1["dist"] / "data" / "catalog.json"),
                    "--revocations",
                    str(b1["dist"] / "data" / "revocations.json"),
                    "--legacy-panel",
                    str(b1["dist"] / "panel.json"),
                    "--control-dir",
                    str(bogus_ctrl),
                    "--out",
                    str(work / "m2.json"),
                    expect_ok=False,
                )

                # 2) check-publish --panel-dir 缺 --control-dir -> 失败
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(b1["repo"]),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--panel-dir",
                    str(b1["dist"]),
                    expect_ok=False,
                )

                # 3) assemble（已签 panel-manifest）缺 --control-dir -> 失败
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(b1["repo"]),
                    "--dist",
                    str(work / "asm-no-ctrl"),
                    "--panel-dir",
                    str(b1["dist"]),
                    expect_ok=False,
                )

                # 4) preserve-panel（已签 panel-manifest）缺 --control-dir -> 失败
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(b1["repo"]),
                    "--out",
                    str(work / "pres-no-ctrl"),
                    "--state-out",
                    str(work / "pres-no-ctrl.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )

                # 5) verify --panel-mode required 缺 --control-dir -> 失败
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--panel-mode",
                    "required",
                    expect_ok=False,
                )
                # 6) 纯 TUF verify（不传 --expected-state，--panel-mode none）仍可独立运行
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--panel-mode",
                    "none",
                )
            finally:
                server.close()

    def test_09_root_rotation_same_version_root_mismatch_and_expired_snapshot_recovery(self):
        """P2 回归：合法根轮换（1->2）、同版本远端根内容不一致必败、以及过期 snapshot.json 恢复路径。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty = work / "empty"
            empty.mkdir()
            server = _MutableStaticServer(empty)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(),
                )
                server.set_root(b1["dist"])

                # === Case A: 同版本远端 1.root.json 签名合法但 signed 内容与本地受信根不一致 -> 正常与恢复路径均必须拒绝 ===
                tampered_root_repo = work / "tampered-root-repo"
                shutil.copytree(b1["repo"], tampered_root_repo)
                harness.copy_online_keys(tampered_root_repo, roles=("root",))
                r1_doc = json.loads(harness.root_json.read_text(encoding="utf-8"))
                r1_doc["signed"]["expires"] = (
                    datetime.now(timezone.utc) + timedelta(days=500)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                fake_r1_bytes = self._sign_role_doc(harness, tampered_root_repo, "root", r1_doc)
                server.status_overrides["/metadata/1.root.json"] = (200, fake_r1_bytes)
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "fetch-fake-r1-normal"),
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )
                # 同时使 timestamp 过期进入恢复路径，同版本根内容不符也必须失败
                ts_doc = json.loads(
                    (b1["dist"] / "metadata" / "timestamp.json").read_text(encoding="utf-8")
                )
                ts_doc["signed"]["expires"] = (
                    datetime.now(timezone.utc) - timedelta(days=1)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                exp_ts_bytes = self._sign_role_doc(harness, b1["repo"], "timestamp", ts_doc)
                server.status_overrides["/metadata/timestamp.json"] = (200, exp_ts_bytes)
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "fetch-fake-r1-rec"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    expect_ok=False,
                )
                server.status_overrides.clear()

                # === Case B: 过期 snapshot.json 恢复路径 ===
                exp_snap_dist = work / "exp-snap-dist"
                shutil.copytree(b1["dist"], exp_snap_dist)
                vers_b1 = tuf_publish._read_local_repo_state(str(b1["repo"]))
                s_ver = vers_b1["snapshot_version"]
                snap_fp = exp_snap_dist / "metadata" / f"{s_ver}.snapshot.json"
                snap_doc = json.loads(snap_fp.read_text(encoding="utf-8"))
                snap_doc["signed"]["expires"] = (
                    datetime.now(timezone.utc) - timedelta(days=2)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                exp_snap_bytes = self._sign_role_doc(harness, b1["repo"], "snapshot", snap_doc)
                snap_fp.write_bytes(exp_snap_bytes)
                (exp_snap_dist / "metadata" / "snapshot.json").write_bytes(exp_snap_bytes)
                # timestamp 指向这份已过期的 snapshot.json（timestamp 本身仍新鲜，确保触发 snapshot 过期恢复）
                ts_doc_s = json.loads(
                    (exp_snap_dist / "metadata" / "timestamp.json").read_text(encoding="utf-8")
                )
                ts_doc_s["signed"]["meta"]["snapshot.json"] = {
                    "version": s_ver,
                    "length": len(exp_snap_bytes),
                    "hashes": {"sha512": hashlib.sha512(exp_snap_bytes).hexdigest()},
                }
                (exp_snap_dist / "metadata" / "timestamp.json").write_bytes(
                    self._sign_role_doc(harness, b1["repo"], "timestamp", ts_doc_s)
                )
                server.set_root(exp_snap_dist)

                # 未启用 --allow-expired-recovery 失败
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "exp-snap-no-rec"),
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )
                # 启用恢复：拉回 -> preserve-panel -> 重签 snapshot + timestamp -> check-publish -> 线上验证
                rec_s_dir = work / "rec-snap-ok"
                rec_s_repo = rec_s_dir / "tufrepo"
                harness.copy_online_keys(rec_s_repo, roles=("snapshot", "timestamp"))
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(rec_s_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    "--state-out",
                    str(rec_s_dir / "prev.json"),
                    "--client-cache-dir",
                    str(rec_s_dir / "prev-cache"),
                )
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(rec_s_repo),
                    "--out",
                    str(rec_s_dir / "preserved"),
                    "--state-out",
                    str(rec_s_dir / "state.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.resign_online_and_commit(rec_s_repo, renew_snapshot=True)
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(rec_s_repo),
                    "--dist",
                    str(rec_s_dir / "dist"),
                    "--panel-dir",
                    str(rec_s_dir / "preserved"),
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(rec_s_repo),
                    "--prev-state",
                    str(rec_s_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-bump",
                    "--panel-dir",
                    str(rec_s_dir / "dist"),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    "--trusted-root",
                    str(harness.root_json),
                    "--expected-out",
                    str(rec_s_dir / "expected.json"),
                )
                server.set_root(rec_s_dir / "dist")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(rec_s_dir / "prev.json"),
                    "--prev-metadata-dir",
                    str(rec_s_dir / "prev-cache"),
                    "--expected-state",
                    str(rec_s_dir / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # === Case C: 合法根轮换（1.root.json -> 2.root.json），正常路径与过期恢复路径均基于本地 1.root.json 通过 ===
                rot_repo = work / "rot-repo"
                shutil.copytree(rec_s_repo, rot_repo)
                harness.copy_online_keys(rot_repo, roles=("root", "targets", "snapshot", "timestamp"))
                # 生成一把新 root 密钥触发 root 版本 1 -> 2（go-tuf 自动以旧根与新根共同签名）
                harness._run_tuf(rot_repo, ["gen-key", "root"])
                harness._run_tuf(rot_repo, ["snapshot", "--expires=14"])
                harness._run_tuf(rot_repo, ["timestamp", "--expires=3"])
                harness._run_tuf(rot_repo, ["commit"])
                rot_dist = work / "rot-dist"
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(rot_repo),
                    "--dist",
                    str(rot_dist),
                    "--panel-dir",
                    str(rec_s_dir / "preserved"),
                    "--control-dir",
                    str(self.control_dir),
                )
                self.assertTrue((rot_dist / "metadata" / "1.root.json").is_file())
                self.assertTrue((rot_dist / "metadata" / "2.root.json").is_file())
                server.set_root(rot_dist)

                # 正常路径：以 1.root.json 为锚点跨 1 -> 2 轮换 fetch 与 verify 均通过
                rot_fetch_state = work / "rot-fetch-state.json"
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "rot-fetched"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(rot_fetch_state),
                )
                rot_st = json.loads(rot_fetch_state.read_text(encoding="utf-8"))
                self.assertEqual(rot_st["root_version"], 2)
                self.assertIn("1", rot_st["root_chain"])
                self.assertIn("2", rot_st["root_chain"])
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # 过期恢复路径：在 root=2 状态下使 timestamp 过期，以 1.root.json 为锚点恢复同样通过
                ts_rot = json.loads(
                    (rot_dist / "metadata" / "timestamp.json").read_text(encoding="utf-8")
                )
                ts_rot["signed"]["expires"] = (
                    datetime.now(timezone.utc) - timedelta(days=1)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                server.status_overrides["/metadata/timestamp.json"] = (
                    200,
                    self._sign_role_doc(harness, rot_repo, "timestamp", ts_rot),
                )
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(work / "rot-fetched-exp"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--allow-expired-recovery",
                    "--state-out",
                    str(work / "rot-exp-state.json"),
                )
                rot_exp_st = json.loads((work / "rot-exp-state.json").read_text(encoding="utf-8"))
                self.assertEqual(rot_exp_st["root_version"], 2)
                self.assertTrue(rot_exp_st["expired_recovery"])
            finally:
                server.close()

    def test_10_updater_root_symlink_live_root_format_and_missing_unchanged_baseline(self):
        """复审 P1 & P2 回归：Updater 内部 root.json 符号链接（POSIX）、不同封装的合法远端同版本根、以及原样保留缺基线必败。"""
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            work = Path(td)

            # A. 模拟 POSIX python-tuf 7.0.1：meta_dir/root.json 为指向同目录 root_history/1.root.json 的符号链接
            meta_dir = work / "updater-meta"
            hist_dir = meta_dir / "root_history"
            hist_dir.mkdir(parents=True)
            hist_root = hist_dir / "1.root.json"
            hist_root.write_bytes(b'{"signed":{"_type":"root","version":1}}')
            link_path = meta_dir / "root.json"
            outside_file = work / "outside-root.json"
            outside_file.write_bytes(b'{"signed":{"_type":"root","version":99}}')
            link_path.write_bytes(b"placeholder")

            real_islink = os.path.islink
            real_realpath = os.path.realpath

            # A1: 缓存内部符号链接 -> _read_updater_cached_root 允许并读到 root_history/1.root.json，
            #     而 _read_regular_file 仍严格拒绝符号链接
            with mock.patch(
                "os.path.islink",
                side_effect=lambda p: True if os.path.abspath(p) == str(link_path) else real_islink(p),
            ), mock.patch(
                "os.path.realpath",
                side_effect=lambda p: str(hist_root)
                if os.path.abspath(p) == str(link_path)
                else real_realpath(p),
            ):
                got = tuf_publish._read_updater_cached_root(str(meta_dir))
                self.assertEqual(got, hist_root.read_bytes())
                with self.assertRaises(SystemExit):
                    tuf_publish._read_regular_file(str(link_path), "panel-or-published-file")

            # A2: 指向缓存目录外部的符号链接 -> _read_updater_cached_root 必须拒绝！
            with mock.patch(
                "os.path.islink",
                side_effect=lambda p: True if os.path.abspath(p) == str(link_path) else real_islink(p),
            ), mock.patch(
                "os.path.realpath",
                side_effect=lambda p: str(outside_file)
                if os.path.abspath(p) == str(link_path)
                else real_realpath(p),
            ):
                with self.assertRaises(SystemExit):
                    tuf_publish._read_updater_cached_root(str(meta_dir))

            # B. 远端同版本 1.root.json 与本地引导根已签名内容相同但外层 JSON 序列化不同：
            #    fetch + 续签 + verify --require-root-unchanged 须按实际线上字节核对并通过；
            #    若续签后远端 1.root.json 字节变化，verify --require-root-unchanged 必须失败
            harness = _TufTestHarness(work / "h", self.control_dir)
            empty = work / "empty"
            empty.mkdir()
            server = _MutableStaticServer(empty)
            try:
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=_make_valid_png(),
                )
                pretty_dist = work / "pretty-dist"
                shutil.copytree(b1["dist"], pretty_dist)
                # 仅改变外层缩进/换行，不改 signed 内容和签名
                orig_r1 = json.loads(harness.root_json.read_text(encoding="utf-8"))
                pretty_r1_bytes = (json.dumps(orig_r1, indent=2) + "\n").encode("utf-8")
                self.assertNotEqual(pretty_r1_bytes, harness.root_json.read_bytes())
                (pretty_dist / "metadata" / "1.root.json").write_bytes(pretty_r1_bytes)
                (pretty_dist / "metadata" / "root.json").write_bytes(pretty_r1_bytes)
                server.set_root(pretty_dist)

                r_dir = work / "renew-pretty-root"
                r_repo = r_dir / "tufrepo"
                harness.copy_online_keys(r_repo, roles=("snapshot", "timestamp"))
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(r_dir / "prev.json"),
                    "--client-cache-dir",
                    str(r_dir / "prev-cache"),
                )
                harness.run_cli(
                    "preserve-panel",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r_repo),
                    "--out",
                    str(r_dir / "preserved"),
                    "--state-out",
                    str(r_dir / "state.json"),
                    "--trusted-root",
                    str(harness.root_json),
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.resign_online_and_commit(r_repo, renew_snapshot=False)
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(r_repo),
                    "--dist",
                    str(r_dir / "dist"),
                    "--panel-dir",
                    str(r_dir / "preserved"),
                    "--control-dir",
                    str(self.control_dir),
                )
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(r_repo),
                    "--prev-state",
                    str(r_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-dir",
                    str(r_dir / "dist"),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    "--trusted-root",
                    str(harness.root_json),
                    "--expected-out",
                    str(r_dir / "expected.json"),
                )
                server.set_root(r_dir / "dist")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(r_dir / "prev.json"),
                    "--prev-metadata-dir",
                    str(r_dir / "prev-cache"),
                    "--expected-state",
                    str(r_dir / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )
                # 若线上 1.root.json 字节再变成另一套封装 -> verify --require-root-unchanged 必须失败
                server.status_overrides["/metadata/1.root.json"] = (200, harness.root_json.read_bytes())
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(r_dir / "prev.json"),
                    "--expected-state",
                    str(r_dir / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                server.status_overrides.clear()

                # C. P2 回归：启用 --require-*-unchanged 时缺少/空/非 fetched/不完整基线必须在访问网络前失败
                empty_state = work / "empty-prev.json"
                empty_state.write_text("{}", encoding="utf-8")
                boot_state = work / "boot-prev.json"
                boot_state.write_text(
                    json.dumps({"mode": "bootstrap", "root_version": 1}), encoding="utf-8"
                )
                incomplete_fetched = json.loads((r_dir / "prev.json").read_text(encoding="utf-8"))
                incomplete_fetched["metadata"].pop("targets", None)
                inc_state = work / "inc-prev.json"
                inc_state.write_text(json.dumps(incomplete_fetched), encoding="utf-8")

                verify_bad_baselines = [
                    ("no-prev-arg", ["--require-root-unchanged"]),
                    ("missing-file", ["--prev-state", str(work / "does-not-exist.json"), "--require-targets-unchanged"]),
                    ("empty-json", ["--prev-state", str(empty_state), "--require-snapshot-unchanged"]),
                    ("bootstrap-mode", ["--prev-state", str(boot_state), "--require-root-unchanged"]),
                    ("missing-meta-targets", ["--prev-state", str(inc_state), "--require-targets-unchanged"]),
                ]
                for label, extra in verify_bad_baselines:
                    proc = harness.run_cli(
                        "verify",
                        "--base-url",
                        "http://127.0.0.1:1",
                        "--root",
                        str(harness.root_json),
                        *extra,
                        expect_ok=False,
                    )
                    self.assertNotIn("网络错误", proc.stderr, f"{label} 不应先访问网络")

                # check-publish 在基线为空/bootstrap/缺字段时启用 --require-*-unchanged 必败且不写出 --expected-out
                for label, st_fp, flag in (
                    ("cp-empty", empty_state, "--require-root-unchanged"),
                    ("cp-boot", boot_state, "--require-targets-unchanged"),
                    ("cp-inc", inc_state, "--require-targets-unchanged"),
                ):
                    exp_fp = work / f"should-not-exist-{label}.json"
                    harness.run_cli(
                        "check-publish",
                        "--repo-dir",
                        str(r_repo),
                        "--prev-state",
                        str(st_fp),
                        flag,
                        "--expected-out",
                        str(exp_fp),
                        expect_ok=False,
                    )
                    self.assertFalse(exp_fp.exists(), f"{label} 失败时不应导出 expected-out")
            finally:
                server.close()

    def test_11_icon_targets_aliases_prev_cache_and_complete_root_chain(self):
        """第三轮审阅回归：图标别名/带摘要目标缺失必败、fetched 下缺旧缓存目录必败、根轮换后 root_chain 必须完整包含 1..N。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty = work / "empty"
            empty.mkdir()
            server = _MutableStaticServer(empty)
            try:
                png = _make_valid_png(32, 32, (0x30, 0xA0, 0x60, 0xFF))
                sha = hashlib.sha256(png).hexdigest()
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=png,
                )
                server.set_root(b1["dist"])

                # 确认 bootstrap 状态下显式传入 --expected-prev-mode bootstrap 且不存在 --prev-metadata-dir 仍允许通过（仅跑新客户端）
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--expected-prev-mode",
                    "bootstrap",
                    "--prev-metadata-dir",
                    str(work / "bootstrap-nonexistent-cache"),
                    "--expected-state",
                    str(b1["expected"]),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # === 1. 图标别名与带摘要前缀签名图标目标的上传前 + 发布后负例 ===
                alias_rel = f"targets/icons/{sha}.png"
                hashed_candidates = [
                    p
                    for p in (b1["dist"] / "targets" / "icons").glob(f"*.{sha}.png")
                    if p.name != f"{sha}.png"
                ]
                self.assertEqual(len(hashed_candidates), 1)
                hashed_rel = f"targets/icons/{hashed_candidates[0].name}"

                # 1a) 移除旧摘要图标别名（保留网页 /icons/<sha>.png 与签名目标）-> 上传前 check-publish 与线上 verify 均失败
                dist_no_alias = work / "dist-no-alias"
                shutil.copytree(b1["dist"], dist_no_alias)
                (dist_no_alias / alias_rel).unlink()
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(b1["repo"]),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--panel-dir",
                    str(dist_no_alias),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    expect_ok=False,
                )
                server.status_overrides[f"/{alias_rel}"] = (404, b"")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--expected-state",
                    str(b1["expected"]),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                # 别名返回篡改字节 -> 同样失败
                server.status_overrides[f"/{alias_rel}"] = (200, b"tampered-alias")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--expected-state",
                    str(b1["expected"]),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                server.status_overrides.clear()

                # 1b) 移除带摘要前缀的签名图标目标（保留网页 /icons/<sha>.png 与别名）-> 上传前 check-publish 与线上 verify 均失败
                dist_no_hashed = work / "dist-no-hashed"
                shutil.copytree(b1["dist"], dist_no_hashed)
                (dist_no_hashed / hashed_rel).unlink()
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(b1["repo"]),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--panel-dir",
                    str(dist_no_hashed),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    expect_ok=False,
                )
                server.status_overrides[f"/{hashed_rel}"] = (404, b"")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--expected-state",
                    str(b1["expected"]),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                server.status_overrides.clear()

                # === 2. fetched 基线下缺失或残缺 --prev-metadata-dir 必须失败 ===
                b2 = self._build_publish_batch(
                    harness,
                    work / "b2",
                    base_url=server.base_url,
                    bootstrap=False,
                    catalog_revision=2,
                    revocations_revision=2,
                    include_revocation=True,
                    icon_bytes=png,
                )
                server.set_root(b2["dist"])

                # 2a) 目录不存在 -> 失败（且在访问网络前即失败）
                proc_missing = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(work / "missing-prev-cache"),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("旧客户端缓存目录", proc_missing.stderr)

                # 2b) 目录存在但缺少 timestamp.json -> 失败
                broken_cache = work / "broken-prev-cache"
                shutil.copytree(b2["prev_cache"], broken_cache)
                (broken_cache / "timestamp.json").unlink()
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(broken_cache),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )

                # 2c) 第四轮/第五轮审阅回归：面对已启动的测试站点，将候选批次（批次 2）元数据目录误传作批次 1 基线旧缓存 -> 必败并断言版本不符错误
                proc_wrong_batch = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(b2["dist"] / "metadata"),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("与基线", proc_wrong_batch.stderr)
                # 同时验证传入真实旧缓存（b2["prev_cache"]）针对已上线批次 2 仍正常通过
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(b2["prev_cache"]),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )
                # 2d) 同版本号但字节被修改的旧缓存（仅给 timestamp.json 加换行）-> 面对已启动站点，摘要绑定必须拦截
                tampered_cache = work / "tampered-prev-cache"
                shutil.copytree(b2["prev_cache"], tampered_cache)
                (tampered_cache / "timestamp.json").write_bytes(
                    (tampered_cache / "timestamp.json").read_bytes() + b"\n"
                )
                proc_tampered_cache = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--prev-metadata-dir",
                    str(tampered_cache),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("原始字节", proc_tampered_cache.stderr)
                # 2e) 第五轮审阅回归：面对已启动站点与签名发布参数（--require-targets-bump --require-snapshot-bump），
                #     显式指定但不存在的 --prev-state 或内容为 {} 的 --prev-state 均必须直接失败，绝不放行候选缓存！
                proc_missing_ps = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(work / "nonexistent-prev-state.json"),
                    "--prev-metadata-dir",
                    str(b2["dist"] / "metadata"),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("缺少显式指定的基线状态文件", proc_missing_ps.stderr)

                empty_ps = work / "empty-publish-prev.json"
                empty_ps.write_text("{}", encoding="utf-8")
                proc_empty_ps = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(empty_ps),
                    "--prev-metadata-dir",
                    str(b2["dist"] / "metadata"),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("mode 必须为", proc_empty_ps.stderr)

                # check-publish 传入 {} 基线同样必须失败
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(b2["repo"]),
                    "--prev-state",
                    str(empty_ps),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    expect_ok=False,
                )

                # 2f) 第六轮审阅回归：常规发布（--expected-prev-mode fetched）误传真实首次播种基线（b1["prev_state"]）
                #     时，上传前 check-publish 与线上 verify（即使指定不存在的旧缓存目录）均必须失败；
                #     反之将 fetched 基线传给 --expected-prev-mode bootstrap 也必须失败；正确模式均通过。
                proc_cp_boot_as_fetched = harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(b2["repo"]),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-dir",
                    str(b2["dist"]),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    "--trusted-root",
                    str(harness.root_json),
                    expect_ok=False,
                )
                self.assertIn("预期模式", proc_cp_boot_as_fetched.stderr)

                proc_v_boot_as_fetched = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b1["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(work / "nonexistent-cache-in-wrong-bootstrap"),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("预期模式", proc_v_boot_as_fetched.stderr)

                proc_v_fetched_as_boot = harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--expected-prev-mode",
                    "bootstrap",
                    "--expected-state",
                    str(b2["expected"]),
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )
                self.assertIn("预期模式", proc_v_fetched_as_boot.stderr)

                # 正确 fetched 模式 + 真实旧缓存：check-publish 与 verify 均通过
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(b2["repo"]),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-dir",
                    str(b2["dist"]),
                    "--control-dir",
                    str(self.control_dir),
                    "--require-nojekyll",
                    "--trusted-root",
                    str(harness.root_json),
                )
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(b2["prev_cache"]),
                    "--expected-state",
                    str(b2["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # === 3. 根轮换（1 -> 2）后，基线省略 root_chain 或删除历史根 "1" 均必须失败 ===
                rot_repo = work / "rot-repo"
                shutil.copytree(b2["repo"], rot_repo)
                harness.copy_online_keys(rot_repo, roles=("root", "targets", "snapshot", "timestamp"))
                harness._run_tuf(rot_repo, ["gen-key", "root"])
                harness._run_tuf(rot_repo, ["snapshot", "--expires=14"])
                harness._run_tuf(rot_repo, ["timestamp", "--expires=3"])
                harness._run_tuf(rot_repo, ["commit"])
                rot_dist = work / "rot-dist"
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(rot_repo),
                    "--dist",
                    str(rot_dist),
                    "--panel-dir",
                    str(b2["dist"]),
                    "--control-dir",
                    str(self.control_dir),
                )
                server.set_root(rot_dist)

                # 拉回 root_version=2 基线并续签 timestamp
                r2_dir = work / "r2-renew"
                r2_repo = r2_dir / "tufrepo"
                harness.copy_online_keys(r2_repo, roles=("snapshot", "timestamp"))
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(r2_repo),
                    "--trusted-root",
                    str(harness.root_json),
                    "--state-out",
                    str(r2_dir / "prev.json"),
                    "--client-cache-dir",
                    str(r2_dir / "prev-cache"),
                )
                harness.resign_online_and_commit(r2_repo, renew_snapshot=False)
                prev_r2 = json.loads((r2_dir / "prev.json").read_text(encoding="utf-8"))
                self.assertEqual(prev_r2["root_version"], 2)
                self.assertEqual(set(prev_r2["root_chain"].keys()), {"1", "2"})

                # 3a) 完整基线通过
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(r2_repo),
                    "--prev-state",
                    str(r2_dir / "prev.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--trusted-root",
                    str(harness.root_json),
                )

                # 3b) 基线删除 root_chain -> 失败
                st_no_chain = json.loads(json.dumps(prev_r2))
                st_no_chain.pop("root_chain")
                fp_no_chain = work / "r2-no-chain.json"
                fp_no_chain.write_text(json.dumps(st_no_chain), encoding="utf-8")
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(r2_repo),
                    "--prev-state",
                    str(fp_no_chain),
                    "--require-root-unchanged",
                    expect_ok=False,
                )

                # 3c) 基线仅保留 "2" 而删除首个历史根 "1" -> check-publish 与 verify 均必须失败
                st_missing_r1 = json.loads(json.dumps(prev_r2))
                st_missing_r1["root_chain"].pop("1")
                fp_missing_r1 = work / "r2-missing-r1.json"
                fp_missing_r1.write_text(json.dumps(st_missing_r1), encoding="utf-8")
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(r2_repo),
                    "--prev-state",
                    str(fp_missing_r1),
                    "--require-root-unchanged",
                    expect_ok=False,
                )
                harness.run_cli(
                    "verify",
                    "--base-url",
                    "http://127.0.0.1:1",
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(fp_missing_r1),
                    "--require-root-unchanged",
                    expect_ok=False,
                )

                # 3d) root_chain["2"] 与 metadata.root 摘要不一致 -> 失败
                st_mismatch = json.loads(json.dumps(prev_r2))
                st_mismatch["root_chain"]["2"]["sha256"] = "0" * 64
                fp_mismatch = work / "r2-mismatch.json"
                fp_mismatch.write_text(json.dumps(st_mismatch), encoding="utf-8")
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(r2_repo),
                    "--prev-state",
                    str(fp_mismatch),
                    "--require-root-unchanged",
                    expect_ok=False,
                )
            finally:
                server.close()

    def test_12_interrupted_deployment_and_persist_approved_recovery(self):
        """覆盖部署中断恢复全路径：发布/续签部署前中断重跑、部署后 persist_approved_only 回写恢复及工作流 attempt 保护契约。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            harness = _TufTestHarness(work, self.control_dir)
            empty_dir = work / "empty"
            empty_dir.mkdir()
            server = _MutableStaticServer(empty_dir)
            try:
                png1 = _make_valid_png(32, 32, (0x10, 0x90, 0xD0, 0xFF))
                png2 = _make_valid_png(48, 48, (0xE0, 0x40, 0x30, 0xFF))

                # 1. 基线批次 1 上线
                b1 = self._build_publish_batch(
                    harness,
                    work / "b1",
                    base_url=server.base_url,
                    bootstrap=True,
                    catalog_revision=1,
                    revocations_revision=1,
                    include_revocation=False,
                    icon_bytes=png1,
                    published_at="2026-12-22T00:00:00Z",
                )
                server.set_root(b1["dist"])

                # 2. 模拟 Sign and publish 在 deploy 前中断：b2_aborted 已签名组装，但未切换线上站点
                b2_aborted = self._build_publish_batch(
                    harness,
                    work / "b2-aborted",
                    base_url=server.base_url,
                    bootstrap=False,
                    catalog_revision=2,
                    revocations_revision=2,
                    include_revocation=True,
                    icon_bytes=png2,
                    published_at="2026-12-22T01:00:00Z",
                )
                # 线上仍停留在批次 1，按中断批次 expected 验签必须失败
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2_aborted["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(b2_aborted["prev_cache"]),
                    "--expected-state",
                    str(b2_aborted["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )

                # 3. 从 main 发起新的 Sign and publish 运行重新拉取线上基线、签名并部署，新/旧缓存客户端均应通过
                b2_recovered = self._build_publish_batch(
                    harness,
                    work / "b2-recovered",
                    base_url=server.base_url,
                    bootstrap=False,
                    catalog_revision=2,
                    revocations_revision=2,
                    include_revocation=True,
                    icon_bytes=png2,
                    published_at="2026-12-22T01:05:00Z",
                )
                server.set_root(b2_recovered["dist"])
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2_recovered["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(b2_recovered["prev_cache"]),
                    "--expected-state",
                    str(b2_recovered["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )
                # 已废弃批次 b2_aborted 的 expected 状态与新部署批次面板清单摘要不同，必须被精确拦截
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(b2_aborted["prev_state"]),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(b2_aborted["prev_cache"]),
                    "--expected-state",
                    str(b2_aborted["expected"]),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )

                # 4. 模拟 Renew online roles 在 deploy 前中断后重跑恢复
                def _prepare_renew(rdir: Path) -> Path:
                    rrepo = rdir / "tufrepo"
                    harness.copy_online_keys(rrepo, roles=("snapshot", "timestamp"))
                    harness.run_cli(
                        "fetch",
                        "--base-url",
                        server.base_url,
                        "--repo-dir",
                        str(rrepo),
                        "--trusted-root",
                        str(harness.root_json),
                        "--allow-expired-recovery",
                        "--state-out",
                        str(rdir / "prev.json"),
                        "--client-cache-dir",
                        str(rdir / "prev-cache"),
                    )
                    harness.run_cli(
                        "preserve-panel",
                        "--base-url",
                        server.base_url,
                        "--repo-dir",
                        str(rrepo),
                        "--out",
                        str(rdir / "preserved"),
                        "--state-out",
                        str(rdir / "panel-state.json"),
                        "--trusted-root",
                        str(harness.root_json),
                        "--allow-expired-recovery",
                        "--control-dir",
                        str(self.control_dir),
                    )
                    harness.resign_online_and_commit(rrepo, renew_snapshot=False)
                    harness.run_cli(
                        "assemble",
                        "--repo-dir",
                        str(rrepo),
                        "--dist",
                        str(rdir / "dist"),
                        "--panel-dir",
                        str(rdir / "preserved"),
                        "--control-dir",
                        str(self.control_dir),
                    )
                    harness.run_cli(
                        "check-publish",
                        "--repo-dir",
                        str(rrepo),
                        "--prev-state",
                        str(rdir / "prev.json"),
                        "--expected-prev-mode",
                        "fetched",
                        "--require-root-unchanged",
                        "--require-targets-unchanged",
                        "--require-snapshot-unchanged",
                        "--panel-dir",
                        str(rdir / "dist"),
                        "--control-dir",
                        str(self.control_dir),
                        "--require-nojekyll",
                        "--trusted-root",
                        str(harness.root_json),
                        "--expected-out",
                        str(rdir / "expected.json"),
                    )
                    return rdir

                r_aborted = _prepare_renew(work / "renew-aborted")
                # 未部署时，续签验收失败；随后重新发起续签运行并部署应恢复成功
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(r_aborted / "prev.json"),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(r_aborted / "prev-cache"),
                    "--expected-state",
                    str(r_aborted / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                    expect_ok=False,
                )

                r_recovered = _prepare_renew(work / "renew-recovered")
                server.set_root(r_recovered / "dist")
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(r_recovered / "prev.json"),
                    "--expected-prev-mode",
                    "fetched",
                    "--prev-metadata-dir",
                    str(r_recovered / "prev-cache"),
                    "--expected-state",
                    str(r_recovered / "expected.json"),
                    "--require-root-unchanged",
                    "--require-targets-unchanged",
                    "--require-snapshot-unchanged",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )

                # 5. 模拟 deploy 已成功但 approved 回写 PR 中断：通过 persist_approved_only 路径恢复
                pending_reg = work / "pending-reg"
                shutil.copytree(b2_recovered["plugins_dir"], pending_reg)
                demo_yaml = pending_reg / "demo_with_icon.yaml"
                demo_doc = yaml.safe_load(demo_yaml.read_text(encoding="utf-8"))
                demo_doc["versions"][0]["approved"] = False
                unpublished_v = json.loads(json.dumps(demo_doc["versions"][0]))
                unpublished_v["version"] = "2.0.0"
                unpublished_v["tag"] = "v2.0.0"
                unpublished_v["approved"] = False
                demo_doc["versions"].append(unpublished_v)
                demo_yaml.write_text(
                    yaml.safe_dump(demo_doc, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )

                live_catalog = work / "live-catalog.json"
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--dump-catalog",
                    str(live_catalog),
                )
                flip_proc = harness.run_cli(
                    "flip-approved",
                    "--registry-dir",
                    str(pending_reg),
                    "--verified-catalog",
                    str(live_catalog),
                )
                flip_out = json.loads(flip_proc.stdout)
                self.assertEqual(
                    [Path(p).name for p in flip_out["flipped_files"]],
                    ["demo_with_icon.yaml"],
                )
                after_doc = yaml.safe_load(demo_yaml.read_text(encoding="utf-8"))
                by_ver = {v["version"]: v["approved"] for v in after_doc["versions"]}
                self.assertIs(by_ver["1.0.0"], True)
                self.assertIs(by_ver["2.0.0"], False)
                # 再次执行应保持幂等
                flip_proc2 = harness.run_cli(
                    "flip-approved",
                    "--registry-dir",
                    str(pending_reg),
                    "--verified-catalog",
                    str(live_catalog),
                )
                self.assertEqual(json.loads(flip_proc2.stdout)["flipped_files"], [])
            finally:
                server.close()

        # 6. 核对工作流部署中断保护与恢复契约
        for wf_name, sign_job in (("sign-publish.yml", "sign-publish"), ("renew.yml", "renew")):
            wf_path = REPO_ROOT / ".github" / "workflows" / wf_name
            wf_text = wf_path.read_text(encoding="utf-8")
            wf = yaml.safe_load(wf_text)
            self.assertEqual(
                wf["concurrency"],
                {"group": "pages", "cancel-in-progress": False},
                f"{wf_name}: 必须串行且禁止取消进行中的部署",
            )
            self.assertEqual(
                wf["jobs"][sign_job]["outputs"]["upload_attempt"],
                "${{ github.run_attempt }}",
            )
            deploy_steps = wf["jobs"]["deploy"]["steps"]
            self.assertTrue(
                any(
                    f"github.run_attempt != needs.{sign_job}.outputs.upload_attempt"
                    in str(s.get("if", ""))
                    for s in deploy_steps
                ),
                f"{wf_name}: deploy 作业必须阻止跨 attempt 复用旧产物",
            )
            self.assertIn("artifact_name: github-pages-${{ github.run_attempt }}", wf_text)

        pub_text = (REPO_ROOT / ".github" / "workflows" / "sign-publish.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("persist_approved_only", pub_text)
        self.assertIn("--dump-catalog /tmp/live-catalog.json", pub_text)
        self.assertIn("flip-approved --verified-catalog /tmp/live-catalog.json", pub_text)

    def test_13_storage_plugin_verify_release_publish_panel_and_sync_preview(self):
        """端到端回归：Storage 托管插件经控制侧 verify-release（v3 + 公开摘要）→
        build_catalog → build-panel（含新旧公开验包摘要兼容）→ TUF 签名发布 →
        线上验签 → sync-preview 全链路通过。"""
        with tempfile.TemporaryDirectory(prefix="lumichera-tuf-t13-") as td:
            work = Path(td)
            harness = _TufTestHarness(work / "harness", self.control_dir)
            icon_png = _make_valid_png(16, 16, (0x10, 0xA0, 0x60, 0xFF))
            schema_bytes = (
                json.dumps(
                    {
                        "schema_version": 1,
                        "driver_type": "s3",
                        "auth_mode": "static",
                        "location_contract_version": 1,
                        "location_guards": [],
                        "root": {"supported": True, "required": False},
                        "groups": [],
                        "fields": [],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            ).encode("utf-8")

            # 1. 构造合规 Storage ZIP（含可执行位、config.schema.json、合规 PNG 图标）
            storage_manifest = {
                "schema_version": 1,
                "id": "acme_storage",
                "kind": "expand",
                "name": "Acme Storage",
                "type": "Storage",
                "version": "1.0.0",
                "mode": "managed",
                "protocol_version": "1",
                "storage_type": "s3",
                "storage_protocol_version": "1",
                "transport": {
                    "protocol": "grpc",
                    "version": "1",
                    "security": "mtls",
                },
                "compatibility": {"min_service_version": "1.5.0"},
                "runtime": {
                    "env_type": "binary",
                    "command": "bin/acme-storage",
                    "args": ["--bootstrap-stdin", "--port", "${PORT}"],
                    "auto_start": True,
                    "check_args": ["--check"],
                    "required_files": ["bin/acme-storage", "config.schema.json"],
                },
                "config_schema": "config.schema.json",
                "icon": "icon.png",
            }
            s_buf = io.BytesIO()
            with zipfile.ZipFile(s_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("manifest.json", json.dumps(storage_manifest, ensure_ascii=False))
                zf.writestr("config.schema.json", schema_bytes)
                zf.writestr("icon.png", icon_png)
                bin_info = zipfile.ZipInfo("bin/acme-storage")
                bin_info.create_system = 3  # Unix
                bin_info.external_attr = 0o100755 << 16
                zf.writestr(bin_info, b"#!/bin/sh\necho ok\n")
            storage_zip = s_buf.getvalue()
            storage_sha = hashlib.sha256(storage_zip).hexdigest()
            storage_fname = "acme_storage-1.0.0-linux-amd64.zip"

            # 2. 写入登记与验证目录，包含 Storage 与 External 混合目录
            reg_root = work / "reg"
            plugins_dir, rev_file, cache_dir = harness.write_registry_fixture(
                reg_root,
                catalog_revision=1,
                revocations_revision=1,
                include_revocation=False,
                icon_bytes=icon_png,
                extra_plugin_no_icon=False,
            )
            s_vdir = cache_dir / "acme_storage" / "1.0.0"
            s_vdir.mkdir(parents=True, exist_ok=True)
            (s_vdir / storage_fname).write_bytes(storage_zip)
            s_ra_path = s_vdir / "release-assets.json"
            s_ra_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "artifacts": [
                            {
                                "file": storage_fname,
                                "os": "linux",
                                "arch": "amd64",
                                "min_service_version": "1.5.0",
                                "max_service_version": "",
                            }
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            s_reg_path = plugins_dir / "acme_storage.yaml"
            s_reg_doc = {
                "plugin_id": "acme_storage",
                "repo": "Lumichera/acme_storage",
                "schema_version": 1,
                "type": "Storage",
                "name": "Acme Storage",
                "description": "Acme storage plugin.",
                "author": "Lumichera",
                "versions": [
                    {
                        "version": "1.0.0",
                        "tag": "v1.0.0",
                        "mode": "managed",
                        "commit_sha": "c" * 40,
                        "release_id": 10003,
                        "prerelease": False,
                        "approved": True,
                        "storage_type": "s3",
                        "storage_protocol_version": "1",
                        "transport": {
                            "protocol": "grpc",
                            "version": "1",
                            "security": "mtls",
                        },
                        "assets": [
                            {
                                "file": storage_fname,
                                "asset_id": 20003,
                                "download_url": f"https://github.com/Lumichera/acme_storage/releases/download/v1.0.0/{storage_fname}",
                                "sha256": storage_sha,
                                "size": len(storage_zip),
                                "os": "linux",
                                "arch": "amd64",
                                "min_service_version": "1.5.0",
                                "max_service_version": "",
                            }
                        ],
                    }
                ],
                "revocations": [],
            }
            s_reg_path.write_text(
                yaml.safe_dump(s_reg_doc, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

            # 3. 登记侧脚本校验（check_registration / verify_release / verify_package）
            env = dict(os.environ)
            env["PYTHONPATH"] = str(self.control_dir)
            env["PYTHONUTF8"] = "1"
            for cmd in (
                [sys.executable, str(SCRIPTS_DIR / "check_registration.py"), str(s_reg_path)],
                [sys.executable, str(SCRIPTS_DIR / "verify_release.py"), str(s_reg_path), str(s_vdir), "--version", "1.0.0"],
                [sys.executable, str(SCRIPTS_DIR / "verify_package.py"), str(s_reg_path), str(s_vdir), "--version", "1.0.0"],
            ):
                p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)
                self.assertEqual(p.returncode, 0, f"{cmd} 失败:\n{p.stdout}\n{p.stderr}")

            # 4. 控制侧 verify-release 生成完整报告与公开摘要（lumichera-verification-public/1，含 Storage 字段）
            verifications_dir = work / "verifications"
            verifications_dir.mkdir(parents=True, exist_ok=True)
            pub_storage_path = verifications_dir / "acme_storage-1.0.0.public.json"
            vr_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.cli",
                    "verify-release",
                    "--plugin-id",
                    "acme_storage",
                    "--release-assets",
                    str(s_ra_path),
                    "--assets-dir",
                    str(s_vdir),
                    "--tag",
                    "v1.0.0",
                    "--expected-version",
                    "1.0.0",
                    "--expected-type",
                    "Storage",
                    "--expected-mode",
                    "managed",
                    "--repo",
                    "Lumichera/acme_storage",
                    "--commit-sha",
                    "c" * 40,
                    "--release-id",
                    "10003",
                    "--no-prerelease",
                    "--public-output",
                    str(pub_storage_path),
                    "--quiet",
                ],
                cwd=str(self.control_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
            )
            self.assertEqual(vr_proc.returncode, 0, vr_proc.stdout + vr_proc.stderr)
            pub_storage = json.loads(pub_storage_path.read_text(encoding="utf-8"))
            self.assertEqual(pub_storage["format"], "lumichera-verification-public/1")
            self.assertEqual(pub_storage["rule_version"], "v3")
            self.assertEqual(pub_storage["storage_type"], "s3")
            self.assertEqual(pub_storage["storage_protocol_version"], "1")
            self.assertEqual(
                pub_storage["transport"],
                {"protocol": "grpc", "version": "1", "security": "mtls"},
            )

            # 同目录附带一份旧版（无 Storage 字段、rule_version=v2）的 external 公开摘要，验证新旧摘要共存兼容
            ext_doc = yaml.safe_load((plugins_dir / "demo_with_icon.yaml").read_text(encoding="utf-8"))
            ext_asset = ext_doc["versions"][0]["assets"][0]
            pub_legacy_path = verifications_dir / "demo_with_icon-1.0.0.public.json"
            pub_legacy_path.write_text(
                json.dumps(
                    {
                        "format": "lumichera-verification-public/1",
                        "schema_version": 1,
                        "rule_version": "v2",
                        "ok": True,
                        "checked_at": "2026-12-22T08:00:00Z",
                        "plugin_id": "demo_with_icon",
                        "version": "1.0.0",
                        "tag": "v1.0.0",
                        "channel": "stable",
                        "prerelease": False,
                        "type": "ImageTextToVector",
                        "mode": "external",
                        "name": "带图标演示插件",
                        "protocol_version": "1",
                        "release": {
                            "repo": "Lumichera/demo_with_icon",
                            "commit_sha": "a" * 40,
                            "release_id": 10001,
                            "tag": "v1.0.0",
                        },
                        "artifacts": [
                            {
                                "file": ext_asset["file"],
                                "os": "any",
                                "arch": "any",
                                "file_size": ext_asset["size"],
                                "sha256": ext_asset["sha256"],
                                "asset_id": ext_asset["asset_id"],
                                "download_url": ext_asset["download_url"],
                                "min_service_version": "",
                                "max_service_version": "",
                                "ok": True,
                                "warning_count": 0,
                                "error_count": 0,
                            }
                        ],
                        "warning_count": 0,
                        "error_count": 0,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            # 5. build_catalog + build-panel（消费 Storage + legacy 公开验包摘要）+ TUF 签名发布 + 线上验签 + sync-preview
            dist_dir = work / "dist"
            build_catalog.build_catalog(
                registry_dir=str(plugins_dir),
                revision_file=str(rev_file),
                out_dir=str(dist_dir),
                verified_assets_dir=str(cache_dir),
                no_download=True,
            )
            cat_doc = json.loads((dist_dir / "targets" / "catalog.json").read_text(encoding="utf-8"))
            by_id = {p["plugin_id"]: p for p in cat_doc["plugins"]}
            self.assertIn("acme_storage", by_id)
            sv = by_id["acme_storage"]["versions"][0]
            self.assertEqual(sv["storage_type"], "s3")
            self.assertEqual(sv["storage_protocol_version"], "1")
            self.assertEqual(sv["transport"], {"protocol": "grpc", "version": "1", "security": "mtls"})

            panel_staging = work / "panel-staging"
            harness.run_build_panel(
                catalog=dist_dir / "targets" / "catalog.json",
                revocations=dist_dir / "targets" / "revocations.json",
                output_dir=panel_staging,
                icons_dir=dist_dir / "targets" / "icons",
                verifications=verifications_dir,
                published_at="2026-12-22T08:00:00Z",
            )
            harness.run_cli(
                "build-panel-manifest",
                "--panel-dir",
                str(panel_staging),
                "--catalog",
                str(dist_dir / "targets" / "catalog.json"),
                "--revocations",
                str(dist_dir / "targets" / "revocations.json"),
                "--legacy-panel",
                str(dist_dir / "panel.json"),
                "--control-dir",
                str(self.control_dir),
                "--out",
                str(dist_dir / "targets" / "panel-manifest.json"),
            )

            empty_site = work / "empty-site"
            empty_site.mkdir()
            server = _MutableStaticServer(empty_site)
            try:
                repo_dir = work / "tufrepo"
                prev_state = work / "prev-state.json"
                expected_out = work / "expected.json"
                harness.copy_online_keys(repo_dir)
                harness.run_cli(
                    "fetch",
                    "--base-url",
                    server.base_url,
                    "--repo-dir",
                    str(repo_dir),
                    "--state-out",
                    str(prev_state),
                    "--bootstrap-root",
                    str(harness.root_json),
                )
                harness.sign_targets_and_commit(repo_dir, dist_dir / "targets")
                harness.run_cli(
                    "check-publish",
                    "--repo-dir",
                    str(repo_dir),
                    "--prev-state",
                    str(prev_state),
                    "--expected-prev-mode",
                    "bootstrap",
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--catalog",
                    str(dist_dir / "targets" / "catalog.json"),
                    "--revocations",
                    str(dist_dir / "targets" / "revocations.json"),
                    "--panel-dir",
                    str(panel_staging),
                    "--legacy-panel",
                    str(dist_dir / "panel.json"),
                    "--control-dir",
                    str(self.control_dir),
                    "--trusted-root",
                    str(harness.root_json),
                    "--expected-out",
                    str(expected_out),
                )
                harness.run_cli(
                    "assemble",
                    "--repo-dir",
                    str(repo_dir),
                    "--dist",
                    str(dist_dir),
                    "--panel-dir",
                    str(panel_staging),
                    "--control-dir",
                    str(self.control_dir),
                )
                server.set_root(dist_dir)
                harness.run_cli(
                    "verify",
                    "--base-url",
                    server.base_url,
                    "--root",
                    str(harness.root_json),
                    "--prev-state",
                    str(prev_state),
                    "--expected-prev-mode",
                    "bootstrap",
                    "--expected-state",
                    str(expected_out),
                    "--require-targets-bump",
                    "--require-snapshot-bump",
                    "--panel-mode",
                    "required",
                    "--control-dir",
                    str(self.control_dir),
                )
                sync_proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "app.cli",
                        "sync-preview",
                        "--registry-url",
                        server.base_url,
                        "--root",
                        str(harness.root_json),
                        "--cache-dir",
                        str(work / "sync-preview-cache"),
                        "--sync-only",
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                )
                self.assertEqual(sync_proc.returncode, 0, sync_proc.stdout + sync_proc.stderr)
                sync_doc = json.loads(sync_proc.stdout)
                self.assertTrue(sync_doc["ok"])
                self.assertEqual(sync_doc["catalog_revision"], 1)
                self.assertFalse(sync_doc["used_fallback"])
            finally:
                server.close()


class FetchRebootstrapTests(unittest.TestCase):
    """fetch 的 bootstrap 播种与信任根重播种（rebootstrap）离线单元测试。"""

    def _root_bytes(self, marker):
        return json.dumps(
            {"signed": {"_type": "root", "version": 1, "marker": marker},
             "signatures": []}
        ).encode("utf-8")

    def _run_fetch(self, tmp, *, online, bootstrap_root_bytes):
        root_path = Path(tmp) / "1.root.json"
        root_path.write_bytes(bootstrap_root_bytes)
        state_out = Path(tmp) / "state.json"
        args = mock.Mock(
            base_url="https://example.invalid/registry",
            repo_dir=str(Path(tmp) / "tufrepo"),
            bootstrap_root=str(root_path),
            trusted_root=None,
            allow_expired_recovery=False,
            state_out=str(state_out),
            client_cache_dir=None,
        )

        def fake_http_get(url):
            return online.get(url.rsplit("/", 1)[-1], (404, b""))

        with mock.patch.object(tuf_publish, "http_get", fake_http_get):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = tuf_publish.cmd_fetch(args)
        return rc, json.loads(state_out.read_text(encoding="utf-8")), Path(args.repo_dir)

    def test_blank_site_bootstrap_seeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, state, repo = self._run_fetch(
                tmp, online={}, bootstrap_root_bytes=self._root_bytes("new")
            )
            self.assertEqual(rc, 0)
            self.assertEqual(state, {"mode": "bootstrap", "root_version": 1})
            self.assertTrue((repo / "repository" / "1.root.json").is_file())

    def test_same_root_bootstrap_on_published_site_refused(self):
        root = self._root_bytes("same")
        online = {
            "timestamp.json": (200, b"{}"),
            "1.root.json": (200, root),
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                self._run_fetch(tmp, online=online, bootstrap_root_bytes=root)

    def test_different_root_rebootstrap_seeds_and_records_replaced(self):
        old_root = self._root_bytes("old")
        online = {
            "timestamp.json": (200, b"{}"),
            "1.root.json": (200, old_root),
        }
        with tempfile.TemporaryDirectory() as tmp:
            rc, state, repo = self._run_fetch(
                tmp, online=online, bootstrap_root_bytes=self._root_bytes("new")
            )
            self.assertEqual(rc, 0)
            self.assertEqual(state["mode"], "bootstrap")
            self.assertEqual(state["root_version"], 1)
            self.assertTrue(state["rebootstrap"])
            self.assertEqual(
                state["replaced_root_sha256"],
                hashlib.sha256(old_root).hexdigest(),
            )
            seeded = (repo / "repository" / "1.root.json").read_bytes()
            self.assertEqual(seeded, self._root_bytes("new"))

    def test_rebootstrap_requires_online_root(self):
        online = {"timestamp.json": (200, b"{}")}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                self._run_fetch(
                    tmp, online=online, bootstrap_root_bytes=self._root_bytes("new")
                )

    def test_rebootstrap_rejects_non_v1_root(self):
        bad_root = json.dumps(
            {"signed": {"_type": "root", "version": 2}, "signatures": []}
        ).encode("utf-8")
        online = {
            "timestamp.json": (200, b"{}"),
            "1.root.json": (200, self._root_bytes("old")),
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                self._run_fetch(tmp, online=online, bootstrap_root_bytes=bad_root)


if __name__ == "__main__":
    unittest.main()
