#!/usr/bin/env python3
"""TUF 发布/续签辅助（供 sign-publish.yml 与 renew.yml 调用）。

工具选型（2026-12-02 定）：签名用 go-tuf 官方 CLI（旧模块 v0.7.0，cmd/tuf），
与离线根密钥仪式同一工具链；本脚本负责 CI 里 CLI 不覆盖的发布与验收环节：

  fetch                 从线上 Pages 拉回已发布元数据与目标到本地 TUF 仓库；
                        传入 --trusted-root 时使用 python-tuf Updater 完整验签，
                        仅在 --allow-expired-recovery 且遇到过期元数据时退回
                        受信根签名链与引用链校验（仍拒绝任何签名或摘要错误）。
  verify-assets         签名前复核 Release 附件，可选通过 --cache-dir 缓存
                        已复核 ZIP 供同一次运行的 build_catalog.py 复用。
  flip-approved         把登记里全部已审批版本置 approved: true（保留排版注释）。
  build-panel-manifest  签名前调用固定上游 verify-panel 校验静态面板并生成
                        带版本的签名清单 dist/targets/panel-manifest.json。
  check-publish         发布/续签前预检：核对 TUF 角色版本单调性/未变约束、
                        原始字节级目录/撤销修订递增、候选输入与已提交目标一致、
                        面板清单与上游契约、本地完整 Updater 新鲜度验收，并导出
                        --expected-out 供部署后线上批次核对。
  preserve-panel        续签前以受信根核实目标清单成员关系，按签名清单在隔离
                        暂存目录完整拉取并复核线上完整面板；仅当无签名清单且双
                        入口均明确返回 404 时进入旧站模式。
  assemble              commit 后组装 Pages 站点 dist/（metadata/、targets/、
                        targets/icons/ 无前缀别名、完整面板或旧 panel.json 与
                        .nojekyll），并复核组装结果。
  expiry                只读线上元数据，输出各角色 expires 与剩余天数（JSON）。
  verify                用 python-tuf ngclient（新客户端 + 旧缓存客户端）对线上
                        站点做独立验签、预期批次版本/摘要核对，以及基于 TUF 签名
                        清单的线上完整面板验收。

仅标准库（verify / 受信根校验额外需要 pip 包 `tuf`；verify-assets /
flip-approved 需要 PyYAML）。
"""
import argparse
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import registry_rules as _registry_rules

UA = {"User-Agent": "lumichera-registry-tuf-publish"}
HTTP_TIMEOUT = 120

PANEL_MANIFEST_TARGET = "panel-manifest.json"
PANEL_MANIFEST_FORMAT = "lumichera-registry-panel-manifest/1"
LEGACY_PANEL_FILE = "panel.json"

EXPECTED_PANEL_CONFIG_URLS = {
    "catalog_url": "./data/catalog.json",
    "revocations_url": "./data/revocations.json",
    "verifications_url": "./data/verifications.json",
    "panel_meta_url": "./data/panel-meta.json",
    "icons_base_url": "./",
}

PANEL_CORE_FILES = (
    "index.html",
    "panel-config.json",
    "assets/panel.css",
    "assets/panel.js",
    "assets/placeholder-icon.svg",
    "data/catalog.json",
    "data/revocations.json",
    "data/verifications.json",
    "data/panel-meta.json",
)

_SHA256_LOWER_RE = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)
_SHA512_LOWER_RE = re.compile(r"^[0-9a-f]{128}\Z", re.ASCII)


def http_get(url):
    """返回 (status, bytes)；HTTP 错误返回 (code, b'')；网络错误抛 SystemExit。"""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SystemExit(f"网络错误 {url}: {e}")


def meta_name(versioned, version, role):
    return f"{version}.{role}.json" if versioned else f"{role}.json"


def parse_meta(raw):
    return json.loads(raw.decode("utf-8"))["signed"]


def _is_strict_int(val):
    return isinstance(val, int) and not isinstance(val, bool)


def _digest_info(raw):
    return {
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "sha512": hashlib.sha512(raw).hexdigest(),
    }


def _write_json(path, payload):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _unsafe_component(name):
    if name is None:
        return True
    s = str(name)
    return not s or s in (".", "..") or "/" in s or "\\" in s or os.path.isabs(s)


def _validate_site_rel_path(rel_path, label="路径"):
    """严格校验站点相对路径（POSIX 斜杠、无绝对路径/穿越/空段/控制符）。"""
    if not isinstance(rel_path, str) or not rel_path:
        raise SystemExit(f"{label} 非法（空路径）")
    if rel_path != rel_path.strip():
        raise SystemExit(f"{label} 含首尾空白: {rel_path!r}")
    if "\x00" in rel_path or "\\" in rel_path or ":" in rel_path or rel_path.startswith("/"):
        raise SystemExit(f"{label} 含非法字符或绝对路径: {rel_path!r}")
    parts = rel_path.split("/")
    for part in parts:
        if not part or part in (".", ".."):
            raise SystemExit(f"{label} 含非法路径片段: {rel_path!r}")
    return "/".join(parts)


def _safe_join_under(base_dir, rel_path, *, label="路径", allow_missing=False):
    """在 base_dir 边界内解析相对路径，拒绝任何符号链接与目录逃逸。"""
    norm_rel = _validate_site_rel_path(rel_path, label=label)
    if os.path.islink(base_dir):
        raise SystemExit(f"{label}: 基目录不允许为符号链接 ({base_dir})")
    base_real = os.path.realpath(base_dir)
    cur = base_dir
    for part in norm_rel.split("/"):
        cur = os.path.join(cur, part)
        if os.path.lexists(cur) and os.path.islink(cur):
            raise SystemExit(f"{label}: 拒绝符号链接 {norm_rel!r}")
    target_real = os.path.realpath(cur)
    try:
        common = os.path.commonpath([base_real, target_real])
    except ValueError:
        raise SystemExit(f"{label}: 路径逃出目录边界 {norm_rel!r}")
    if common != base_real or target_real == base_real:
        raise SystemExit(f"{label}: 路径逃出目录边界 {norm_rel!r}")
    if not allow_missing and not os.path.isfile(cur):
        raise SystemExit(f"{label}: 文件不存在 {norm_rel!r}")
    return cur


def _read_regular_file(path, label):
    if os.path.islink(path) or not os.path.isfile(path):
        raise SystemExit(f"缺少常规文件 {label}: {path}")
    with open(path, "rb") as f:
        return f.read()


def _read_updater_cached_root(meta_dir, label="Updater root.json"):
    """读取 python-tuf Updater 缓存目录中的已验证 root.json。

    python-tuf 7.x 在 POSIX 上将 root.json 作为符号链接指向同缓存内的
    root_history/<version>.root.json；此处仅允许缓存目录内部的链接目标，
    且仍严格保留所有对外/面板文件的符号链接拒绝策略。
    """
    if os.path.islink(meta_dir) or not os.path.isdir(meta_dir):
        raise SystemExit(f"缺少有效的 Updater 缓存目录 ({label}): {meta_dir}")
    meta_real = os.path.realpath(meta_dir)
    root_path = os.path.join(meta_dir, "root.json")
    if not os.path.lexists(root_path):
        raise SystemExit(f"Updater 缓存缺少 {label}: {root_path}")
    resolved = os.path.realpath(root_path)
    try:
        common = os.path.commonpath([meta_real, resolved])
    except ValueError:
        raise SystemExit(f"{label}: 缓存根链接逃出目录边界 ({root_path})")
    if common != meta_real or resolved == meta_real:
        raise SystemExit(f"{label}: 缓存根链接逃出目录边界 ({root_path})")
    if os.path.islink(resolved) or not os.path.isfile(resolved):
        raise SystemExit(f"{label}: 缓存根目标不是常规文件 ({resolved})")
    with open(resolved, "rb") as f:
        return f.read()


def _verify_expected_hashes(raw, length, hashes, label):
    """核对长度（若给出）及全部受支持的摘要，拒绝空摘要集或不受支持的算法。"""
    if length is not None:
        if not _is_strict_int(length) or len(raw) != length:
            raise SystemExit(f"{label} 长度不符（实际 {len(raw)} != 预期 {length!r}）")
    if not isinstance(hashes, dict) or not hashes:
        raise SystemExit(f"{label} 缺少摘要记录")
    for algo, expected in hashes.items():
        if not isinstance(algo, str) or algo.lower() not in hashlib.algorithms_available:
            raise SystemExit(f"{label} 包含不受支持的摘要算法 {algo!r}")
        if not isinstance(expected, str) or not expected:
            raise SystemExit(f"{label} 的 {algo} 摘要为空")
        actual = hashlib.new(algo.lower(), raw).hexdigest()
        if actual != expected.lower():
            raise SystemExit(f"{label} {algo} 摘要不符")


def _consistent_snapshot_rel(target_name, hashes):
    """按 consistent snapshot 规则从目标名与摘要字典生成带前缀的相对路径。"""
    norm_name = _validate_site_rel_path(target_name, label=f"目标 {target_name!r}")
    if not isinstance(hashes, dict) or not hashes:
        raise SystemExit(f"目标 {target_name} 缺少摘要")
    algo = None
    for cand in ("sha256", "sha512"):
        if cand in hashes:
            algo = cand
            break
    if algo is None:
        algo = sorted(hashes.keys())[0]
    digest = hashes.get(algo)
    if not isinstance(digest, str) or not digest:
        raise SystemExit(f"目标 {target_name} 缺少 {algo} 摘要")
    directory, _, fname = norm_name.rpartition("/")
    hashed = f"{digest}.{fname}"
    return f"{directory}/{hashed}" if directory else hashed


def _read_committed_targets_meta(repo_dir):
    rep = os.path.join(repo_dir, "repository")
    vers = _read_local_repo_state(repo_dir)
    tgt_path = os.path.join(rep, f"{vers['targets_version']}.targets.json")
    tgt_raw = _read_regular_file(tgt_path, f"{vers['targets_version']}.targets.json")
    return vers, parse_meta(tgt_raw)


def _load_committed_target_bytes(repo_dir, target_name, *, required=True):
    """读取已 commit 到 repository/ 且被最新 targets.json 引用的逻辑目标原始字节。"""
    rep = os.path.join(repo_dir, "repository")
    _vers, tgt = _read_committed_targets_meta(repo_dir)
    info = (tgt.get("targets") or {}).get(target_name)
    if not isinstance(info, dict):
        if required:
            raise SystemExit(f"已签名 targets 元数据缺少目标 {target_name}")
        return None
    hashes = info.get("hashes")
    length = info.get("length")
    if not _is_strict_int(length) or length < 0:
        raise SystemExit(f"已签名目标 {target_name} 缺少有效 length")
    rel = _consistent_snapshot_rel(target_name, hashes)
    targets_root = os.path.join(rep, "targets")
    fpath = _safe_join_under(targets_root, rel, label=f"已签名目标 {target_name}")
    raw = _read_regular_file(fpath, f"已签名目标 {target_name}")
    _verify_expected_hashes(raw, length, hashes, f"已签名目标 {target_name}")
    return raw


def _verify_root_chain_bytes(trusted_root_bytes, root_bytes_by_ver, *, check_expiry=True):
    """从本地受信根锚点出发验证历史及最新 N.root.json 连续轮换链，返回最新验证后的 Root Metadata。

    同版本远端根（base_ver.root.json）必须与本地受信根已签名内容完全一致且通过验签，
    绝不以远端同版本副本替换本地锚点。
    """
    from tuf.api.metadata import Metadata

    trusted_root = Metadata.from_bytes(trusted_root_bytes)
    if trusted_root.signed.type != "root":
        raise SystemExit("受信根文件类型不是 root")
    base_ver = trusted_root.signed.version
    trusted_signed_dict = trusted_root.signed.to_dict()
    now = datetime.now(timezone.utc)

    # 始终以本地受信根作为起点锚点；若远端提供同版本根，必须核对已签名内容完全一致
    current = trusted_root
    if base_ver in root_bytes_by_ver:
        candidate = Metadata.from_bytes(root_bytes_by_ver[base_ver])
        if candidate.signed.type != "root" or candidate.signed.version != base_ver:
            raise SystemExit(f"线上 {base_ver}.root.json 类型或版本不符")
        if candidate.signed.to_dict() != trusted_signed_dict:
            raise SystemExit(f"线上 {base_ver}.root.json 已签名内容与本地受信根不一致")
        trusted_root.verify_delegate("root", candidate)

    max_ver = max(root_bytes_by_ver.keys()) if root_bytes_by_ver else base_ver
    if max_ver < base_ver:
        raise SystemExit(f"线上最高根版本 {max_ver} 低于受信根版本 {base_ver}")
    for ver in range(base_ver + 1, max_ver + 1):
        if ver not in root_bytes_by_ver:
            raise SystemExit(f"历史根链中断：缺少 {ver}.root.json")
        next_root = Metadata.from_bytes(root_bytes_by_ver[ver])
        if next_root.signed.type != "root" or next_root.signed.version != ver:
            raise SystemExit(f"{ver}.root.json 类型或版本号不符")
        current.verify_delegate("root", next_root)
        next_root.verify_delegate("root", next_root)
        current = next_root

    if check_expiry and current.signed.is_expired(now):
        raise SystemExit(f"最新 root (v{current.signed.version}) 已过期")
    return current


def _verify_metadata_chain_bytes(
    trusted_root_bytes,
    root_bytes_by_ver,
    ts_raw,
    snap_raw,
    tgt_raw,
    *,
    check_expiry=True,
):
    """用受信根核对 root 轮换链、各角色阈值签名、版本号及元数据哈希/长度引用链。"""
    from tuf.api.metadata import Metadata

    now = datetime.now(timezone.utc)
    latest_root = _verify_root_chain_bytes(
        trusted_root_bytes, root_bytes_by_ver, check_expiry=check_expiry
    )

    ts_meta = Metadata.from_bytes(ts_raw)
    if ts_meta.signed.type != "timestamp":
        raise SystemExit("timestamp.json 类型无效")
    latest_root.verify_delegate("timestamp", ts_meta)
    if check_expiry and ts_meta.signed.is_expired(now):
        raise SystemExit(f"timestamp (v{ts_meta.signed.version}) 已过期")

    snap_meta = Metadata.from_bytes(snap_raw)
    if snap_meta.signed.type != "snapshot":
        raise SystemExit("snapshot.json 类型无效")
    latest_root.verify_delegate("snapshot", snap_meta)
    snap_ref = ts_meta.signed.snapshot_meta
    if snap_meta.signed.version != snap_ref.version:
        raise SystemExit(
            f"snapshot 版本与 timestamp 引用不符（{snap_meta.signed.version} != {snap_ref.version}）"
        )
    snap_ref.verify_length_and_hashes(snap_raw)
    if check_expiry and snap_meta.signed.is_expired(now):
        raise SystemExit(f"snapshot (v{snap_meta.signed.version}) 已过期")

    tgt_meta = Metadata.from_bytes(tgt_raw)
    if tgt_meta.signed.type != "targets":
        raise SystemExit("targets.json 类型无效")
    latest_root.verify_delegate("targets", tgt_meta)
    tgt_ref = snap_meta.signed.meta.get("targets.json")
    if tgt_ref is None:
        raise SystemExit("snapshot.json 缺少 targets.json 引用")
    if tgt_meta.signed.version != tgt_ref.version:
        raise SystemExit(
            f"targets 版本与 snapshot 引用不符（{tgt_meta.signed.version} != {tgt_ref.version}）"
        )
    tgt_ref.verify_length_and_hashes(tgt_raw)
    if check_expiry and tgt_meta.signed.is_expired(now):
        raise SystemExit(f"targets (v{tgt_meta.signed.version}) 已过期")

    return latest_root, ts_meta, snap_meta, tgt_meta


def _verify_local_repo_signed_chain(repo_dir, trusted_root_bytes, *, allow_expired=False):
    """使用受信根核验本地 repository/ 中当前已提交元数据链的签名与引用关系。"""
    rep = os.path.join(repo_dir, "repository")
    vers = _read_local_repo_state(repo_dir)
    root_bytes_by_ver = {}
    for n in range(1, vers["root_version"] + 1):
        root_bytes_by_ver[n] = _read_regular_file(
            os.path.join(rep, f"{n}.root.json"), f"{n}.root.json"
        )
    ts_raw = _read_regular_file(os.path.join(rep, "timestamp.json"), "timestamp.json")
    snap_raw = _read_regular_file(
        os.path.join(rep, f"{vers['snapshot_version']}.snapshot.json"),
        f"{vers['snapshot_version']}.snapshot.json",
    )
    tgt_raw = _read_regular_file(
        os.path.join(rep, f"{vers['targets_version']}.targets.json"),
        f"{vers['targets_version']}.targets.json",
    )
    try:
        return _verify_metadata_chain_bytes(
            trusted_root_bytes,
            root_bytes_by_ver,
            ts_raw,
            snap_raw,
            tgt_raw,
            check_expiry=not allow_expired,
        )
    except SystemExit:
        raise
    except Exception as e:
        raise SystemExit(f"本地 TUF 元数据签名链校验失败：{e}")


def _make_local_repo_fetcher(repo_dir):
    """构造只读本地 repository/ 的 python-tuf FetcherInterface，用于离线完整客户端验收。"""
    from tuf.api.exceptions import DownloadHTTPError
    from tuf.ngclient.fetcher import FetcherInterface

    rep_root = os.path.join(repo_dir, "repository")
    targets_root = os.path.join(rep_root, "targets")

    class _LocalRepoFetcher(FetcherInterface):
        def _fetch(self, url):
            if url.startswith("https://local.tuf/metadata/"):
                rel = url[len("https://local.tuf/metadata/"):]
                base = rep_root
            elif url.startswith("https://local.tuf/targets/"):
                rel = url[len("https://local.tuf/targets/"):]
                base = targets_root
            else:
                raise DownloadHTTPError(f"unsupported url: {url}", 404)
            try:
                fpath = _safe_join_under(base, rel, label=f"本地 TUF 对象 {rel}")
            except SystemExit:
                raise DownloadHTTPError(f"not found: {rel}", 404)
            with open(fpath, "rb") as f:
                data = f.read()
            yield data

    return _LocalRepoFetcher()


def _run_local_repo_updater_check(repo_dir, trusted_root_bytes, *, require_panel_manifest=False):
    """使用 python-tuf Updater 对本地已提交 repository/ 运行完整客户端验收（含有效期）。"""
    fetcher = _make_local_repo_fetcher(repo_dir)
    with tempfile.TemporaryDirectory() as td:
        meta_dir = os.path.join(td, "meta")
        tgt_dir = os.path.join(td, "tgt")
        os.makedirs(meta_dir)
        os.makedirs(tgt_dir)
        extra = [PANEL_MANIFEST_TARGET] if require_panel_manifest else []
        try:
            u_vers, u_dl = _run_updater_check(
                "https://local.tuf",
                meta_dir,
                tgt_dir,
                bootstrap_bytes=trusted_root_bytes,
                extra_targets=extra,
                fetcher=fetcher,
            )
            u_bytes = {
                name: _read_regular_file(path, f"verified {name}")
                for name, (path, _length) in u_dl.items()
            }
            return u_vers, u_bytes
        except SystemExit:
            raise
        except Exception as e:
            raise SystemExit(f"候选仓库完整 TUF 客户端验收失败：{e}")


def _require_control_dir(control_dir, context_label):
    """完整面板模式必须显式提供有效的固定上游 lumichera_plugins_control 目录。"""
    if not control_dir or not os.path.isdir(control_dir):
        raise SystemExit(f"{context_label}: 完整面板模式必须提供有效的 --control-dir（收到 {control_dir!r}）")
    cli_py = os.path.join(control_dir, "app", "cli.py")
    if os.path.islink(cli_py) or not os.path.isfile(cli_py):
        raise SystemExit(f"{context_label}: --control-dir 缺少 app/cli.py（{control_dir!r}）")
    return os.path.abspath(control_dir)


def _run_upstream_verify_panel(
    panel_dir, *, signed_catalog_bytes, signed_revocations_bytes, control_dir
):
    """调用固定上游 lumichera_plugins_control 的 verify-panel 共享全部面板契约校验。"""
    abs_control_dir = _require_control_dir(control_dir, "verify-panel")
    with tempfile.TemporaryDirectory() as td:
        cat_fp = os.path.join(td, "catalog.json")
        rev_fp = os.path.join(td, "revocations.json")
        with open(cat_fp, "wb") as f:
            f.write(signed_catalog_bytes)
        with open(rev_fp, "wb") as f:
            f.write(signed_revocations_bytes)
        env = dict(os.environ)
        env["PYTHONPATH"] = abs_control_dir
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.cli",
                "verify-panel",
                "--dir",
                os.path.abspath(panel_dir),
                "--catalog",
                cat_fp,
                "--revocations",
                rev_fp,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        if proc.returncode != 0:
            detail = (proc.stdout or "").strip() or (proc.stderr or "").strip()
            raise SystemExit(f"上游 verify-panel 校验失败: {detail}")


def _expected_panel_manifest_paths(panel_dir, *, require_legacy_panel=True):
    """从面板 data/panel-meta.json 计算签名清单应精确包含的全部文件相对路径（有序唯一）。"""
    meta_path = _safe_join_under(panel_dir, "data/panel-meta.json", label="data/panel-meta.json")
    try:
        meta_doc = json.loads(_read_regular_file(meta_path, "data/panel-meta.json").decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SystemExit(f"解析 data/panel-meta.json 失败: {e}")
    if not isinstance(meta_doc, dict) or meta_doc.get("schema_version") != 1:
        raise SystemExit("data/panel-meta.json schema_version 无效")
    plugins = meta_doc.get("plugins")
    if not isinstance(plugins, dict):
        raise SystemExit("data/panel-meta.json 缺少 plugins 映射")

    paths = set(PANEL_CORE_FILES)
    if require_legacy_panel:
        paths.add(LEGACY_PANEL_FILE)
    for pid, pmeta in plugins.items():
        if not isinstance(pmeta, dict):
            raise SystemExit(f"data/panel-meta.json 插件条目 {pid!r} 无效")
        icon = pmeta.get("icon")
        if not isinstance(icon, dict) or icon.get("eligible") is not True:
            continue
        ipath = _validate_site_rel_path(icon.get("path"), label=f"插件 {pid} 图标路径")
        if not ipath.startswith("icons/") or not ipath.lower().endswith(".png"):
            raise SystemExit(f"插件 {pid} 图标路径不符合规范: {ipath!r}")
        paths.add(ipath)
    return sorted(paths)


def _parse_and_validate_panel_manifest(manifest_bytes):
    """解析并校验 panel-manifest.json 的格式、字段、唯一性与路径稳定排序。"""
    try:
        doc = json.loads(manifest_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SystemExit(f"panel-manifest.json 解析失败: {e}")
    if not isinstance(doc, dict):
        raise SystemExit("panel-manifest.json 顶层必须是 JSON 对象")
    if doc.get("format") != PANEL_MANIFEST_FORMAT:
        raise SystemExit(
            f"panel-manifest.json format 必须为 {PANEL_MANIFEST_FORMAT!r}，收到 {doc.get('format')!r}"
        )
    if not _is_strict_int(doc.get("schema_version")) or doc.get("schema_version") != 1:
        raise SystemExit("panel-manifest.json schema_version 必须为 1")
    files = doc.get("files")
    if not isinstance(files, list) or not files:
        raise SystemExit("panel-manifest.json files 必须是非空数组")

    by_path = {}
    ordered_paths = []
    for idx, item in enumerate(files):
        if not isinstance(item, dict):
            raise SystemExit(f"panel-manifest.json files[{idx}] 必须是对象")
        rel = _validate_site_rel_path(item.get("path"), label=f"panel-manifest.json files[{idx}].path")
        if rel in by_path:
            raise SystemExit(f"panel-manifest.json 包含重复路径: {rel!r}")
        size = item.get("size")
        if not _is_strict_int(size) or size < 0:
            raise SystemExit(f"panel-manifest.json {rel} size 无效: {size!r}")
        sha256 = item.get("sha256")
        if not isinstance(sha256, str) or not _SHA256_LOWER_RE.fullmatch(sha256):
            raise SystemExit(f"panel-manifest.json {rel} sha256 无效: {sha256!r}")
        by_path[rel] = {"path": rel, "size": size, "sha256": sha256}
        ordered_paths.append(rel)

    if ordered_paths != sorted(ordered_paths):
        raise SystemExit("panel-manifest.json files 未按 path 字典序稳定排列")
    return [by_path[p] for p in ordered_paths], by_path


def _validate_legacy_panel_json_bytes(raw, label="panel.json"):
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SystemExit(f"{label} 解析失败: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("plugins"), list):
        raise SystemExit(f"{label} 必须是包含 plugins 数组的 JSON 对象")
    return doc


def _extract_catalog_declared_icons(catalog_bytes):
    """提取签名 catalog.json 中所有插件声明的图标目标：{target_name: expected_sha256}。"""
    try:
        doc = json.loads(catalog_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SystemExit(f"catalog.json 解析失败: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("plugins"), list):
        raise SystemExit("catalog.json 缺少有效的 plugins 数组")
    icons = {}
    for idx, plugin in enumerate(doc["plugins"]):
        if not isinstance(plugin, dict):
            continue
        icon = plugin.get("icon")
        if icon is None:
            continue
        pid = plugin.get("plugin_id") or f"plugins[{idx}]"
        if not isinstance(icon, dict):
            raise SystemExit(f"catalog.json 插件 {pid} 的 icon 必须是对象")
        tname = _validate_site_rel_path(icon.get("path"), label=f"catalog.json 插件 {pid} 图标路径")
        if not tname.startswith("icons/") or not tname.lower().endswith(".png"):
            raise SystemExit(f"catalog.json 插件 {pid} 图标路径不符合规范: {tname!r}")
        sha256 = icon.get("sha256")
        if not isinstance(sha256, str) or not _SHA256_LOWER_RE.fullmatch(sha256):
            raise SystemExit(f"catalog.json 插件 {pid} 图标 sha256 无效: {sha256!r}")
        prev_sha = icons.get(tname)
        if prev_sha is not None and prev_sha != sha256:
            raise SystemExit(f"catalog.json 图标路径 {tname!r} 对应冲突的 sha256")
        icons[tname] = sha256
    return icons


def _extract_legacy_panel_icons(panel_json_bytes, label="panel.json"):
    """提取兼容 panel.json 中声明的图标别名：{alias_rel_path: tuf_target_name}。"""
    doc = _validate_legacy_panel_json_bytes(panel_json_bytes, label=label)
    aliases = {}
    for idx, entry in enumerate(doc["plugins"]):
        if not isinstance(entry, dict):
            continue
        icon = entry.get("icon")
        if icon is None:
            continue
        pid = entry.get("plugin_id") or f"plugins[{idx}]"
        rel = _validate_site_rel_path(icon, label=f"{label} 插件 {pid} 图标别名")
        if not rel.startswith("targets/icons/") or not rel.lower().endswith(".png"):
            raise SystemExit(f"{label} 插件 {pid} 图标别名路径不符合规范: {rel!r}")
        aliases[rel] = rel[len("targets/"):]
    return aliases


def _verify_committed_catalog_icons(repo_dir, signed_cat_bytes):
    """核对 catalog.json 声明的全部图标均存在于已提交 TUF targets 且 sha256 匹配，返回 {target_name: raw_bytes}。"""
    declared = _extract_catalog_declared_icons(signed_cat_bytes)
    icon_bytes = {}
    for tname, exp_sha in sorted(declared.items()):
        raw = _load_committed_target_bytes(repo_dir, tname, required=True)
        if hashlib.sha256(raw).hexdigest() != exp_sha:
            raise SystemExit(f"已提交签名图标目标 {tname} 的 SHA-256 与 catalog.json 声明不符")
        icon_bytes[tname] = raw
    return icon_bytes


def _verify_assembled_icon_targets_and_aliases(dist_dir, repo_dir, signed_cat_bytes, legacy_panel_bytes):
    """核对已组装站点目录中带摘要前缀的签名图标目标与 panel.json 图标别名全部存在且字节一致。"""
    signed_icons = _verify_committed_catalog_icons(repo_dir, signed_cat_bytes)
    _vers, tgt_signed = _read_committed_targets_meta(repo_dir)
    tgt_map = tgt_signed.get("targets") or {}

    # 1. 每个签名目录声明的图标目标在 dist/targets/ 中存在带摘要前缀的常规文件且字节一致
    for tname, expected_raw in sorted(signed_icons.items()):
        info = tgt_map.get(tname) or {}
        rel = _consistent_snapshot_rel(tname, info.get("hashes"))
        dist_target_path = _safe_join_under(
            dist_dir, f"targets/{rel}", label=f"组装签名图标目标 targets/{rel}"
        )
        actual_raw = _read_regular_file(dist_target_path, f"targets/{rel}")
        if actual_raw != expected_raw:
            raise SystemExit(f"组装站点中的签名图标目标 targets/{rel} 与已提交目标字节不一致")

    # 2. 兼容 panel.json 声明的每个 targets/icons/... 别名均对应签名目标，且别名文件字节完全一致
    if legacy_panel_bytes is not None:
        aliases = _extract_legacy_panel_icons(legacy_panel_bytes, label="dist/panel.json")
        for alias_rel, tname in sorted(aliases.items()):
            if tname in signed_icons:
                expected_raw = signed_icons[tname]
            else:
                expected_raw = _load_committed_target_bytes(repo_dir, tname, required=True)
            alias_path = _safe_join_under(dist_dir, alias_rel, label=f"兼容图标别名 {alias_rel}")
            actual_alias = _read_regular_file(alias_path, alias_rel)
            if actual_alias != expected_raw:
                raise SystemExit(f"组装站点中的兼容图标别名 {alias_rel} 与对应签名图标目标字节不一致")


def _verify_panel_with_manifest(
    panel_dir,
    *,
    manifest_bytes,
    signed_catalog_bytes,
    signed_revocations_bytes,
    control_dir,
    legacy_panel_path=None,
    require_nojekyll=False,
):
    """按签名 panel-manifest.json 逐文件校验面板目录，并统一调用固定上游 verify-panel。"""
    _require_control_dir(control_dir, "完整面板校验")
    if os.path.islink(panel_dir) or not os.path.isdir(panel_dir):
        raise SystemExit(f"面板目录不存在或为符号链接: {panel_dir}")

    entries, by_path = _parse_and_validate_panel_manifest(manifest_bytes)

    for entry in entries:
        rel = entry["path"]
        if rel == LEGACY_PANEL_FILE and legacy_panel_path is not None:
            if os.path.islink(legacy_panel_path) or not os.path.isfile(legacy_panel_path):
                raise SystemExit(f"兼容面板摘要不存在或为符号链接: {legacy_panel_path}")
            fpath = legacy_panel_path
        else:
            fpath = _safe_join_under(panel_dir, rel, label=f"面板文件 {rel}")
        raw = _read_regular_file(fpath, rel)
        if len(raw) != entry["size"]:
            raise SystemExit(
                f"面板文件 {rel} 字节长度与 panel-manifest.json 不符（实际 {len(raw)} != 清单 {entry['size']}）"
            )
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise SystemExit(f"面板文件 {rel} SHA-256 与 panel-manifest.json 不符")
        if rel == LEGACY_PANEL_FILE:
            _validate_legacy_panel_json_bytes(raw, label="panel.json")
        elif rel == "data/catalog.json" and raw != signed_catalog_bytes:
            raise SystemExit("面板 data/catalog.json 与同批次已签名目标字节不一致")
        elif rel == "data/revocations.json" and raw != signed_revocations_bytes:
            raise SystemExit("面板 data/revocations.json 与同批次已签名目标字节不一致")

    expected_paths = _expected_panel_manifest_paths(panel_dir, require_legacy_panel=True)
    if sorted(by_path.keys()) != expected_paths:
        missing = sorted(set(expected_paths) - set(by_path.keys()))
        extra = sorted(set(by_path.keys()) - set(expected_paths))
        raise SystemExit(
            f"panel-manifest.json 文件集合不完整或包含未预期条目（缺少: {missing}, 多余: {extra}）"
        )

    placeholder_path = _safe_join_under(
        panel_dir, "assets/placeholder-icon.svg", label="assets/placeholder-icon.svg"
    )
    if not _read_regular_file(placeholder_path, "assets/placeholder-icon.svg").strip():
        raise SystemExit("面板占位图 assets/placeholder-icon.svg 为空")

    if require_nojekyll:
        _safe_join_under(panel_dir, ".nojekyll", label=".nojekyll")

    _run_upstream_verify_panel(
        panel_dir,
        signed_catalog_bytes=signed_catalog_bytes,
        signed_revocations_bytes=signed_revocations_bytes,
        control_dir=control_dir,
    )
    return entries


def cmd_build_panel_manifest(args):
    """签名前调用固定上游 verify-panel 校验面板目录与待签目标并生成带版本的 panel-manifest.json。"""
    _require_control_dir(args.control_dir, "build-panel-manifest")
    cat_bytes = _read_regular_file(args.catalog, "catalog.json")
    rev_bytes = _read_regular_file(args.revocations, "revocations.json")
    legacy_path = args.legacy_panel or os.path.join(args.panel_dir, LEGACY_PANEL_FILE)
    legacy_raw = _read_regular_file(legacy_path, "panel.json")
    _validate_legacy_panel_json_bytes(legacy_raw, label="panel.json")

    _run_upstream_verify_panel(
        args.panel_dir,
        signed_catalog_bytes=cat_bytes,
        signed_revocations_bytes=rev_bytes,
        control_dir=args.control_dir,
    )

    placeholder_path = _safe_join_under(
        args.panel_dir, "assets/placeholder-icon.svg", label="assets/placeholder-icon.svg"
    )
    if not _read_regular_file(placeholder_path, "assets/placeholder-icon.svg").strip():
        raise SystemExit("面板占位图 assets/placeholder-icon.svg 为空")

    expected_paths = _expected_panel_manifest_paths(args.panel_dir, require_legacy_panel=True)
    file_entries = []
    for rel in expected_paths:
        if rel == LEGACY_PANEL_FILE:
            raw = legacy_raw
        else:
            fpath = _safe_join_under(args.panel_dir, rel, label=f"面板文件 {rel}")
            raw = _read_regular_file(fpath, rel)
        file_entries.append({
            "path": rel,
            "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })

    manifest_doc = {
        "format": PANEL_MANIFEST_FORMAT,
        "schema_version": 1,
        "files": file_entries,
    }
    manifest_bytes = (json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    # 立即自检生成出的清单
    _verify_panel_with_manifest(
        args.panel_dir,
        manifest_bytes=manifest_bytes,
        signed_catalog_bytes=cat_bytes,
        signed_revocations_bytes=rev_bytes,
        control_dir=args.control_dir,
        legacy_panel_path=legacy_path,
        require_nojekyll=False,
    )

    out_parent = os.path.dirname(os.path.abspath(args.out))
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(manifest_bytes)
    print(
        json.dumps(
            {
                "ok": True,
                "out": args.out,
                "file_count": len(file_entries),
                "sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            }
        )
    )
    return 0


def _seed_bootstrap_state(args, repo, root_raw, extra=None):
    """把 bootstrap 根写入本地仓库并产出 bootstrap 基线状态。"""
    root = parse_meta(root_raw)
    ver = root["version"]
    if not _is_strict_int(ver) or ver < 1:
        raise SystemExit(f"bootstrap root 版本号无效：{ver!r}")
    with open(os.path.join(repo, "repository", f"{ver}.root.json"), "wb") as f:
        f.write(root_raw)
    with open(os.path.join(repo, "repository", "root.json"), "wb") as f:
        f.write(root_raw)
    state = {"mode": "bootstrap", "root_version": ver}
    if extra:
        state.update(extra)
    if args.state_out:
        _write_json(args.state_out, state)
    print(json.dumps(state))
    return 0


def cmd_fetch(args):
    base = args.base_url.rstrip("/")
    repo = args.repo_dir
    for d in ("keys", "staged/targets", "repository/targets"):
        os.makedirs(os.path.join(repo, d), exist_ok=True)

    status, raw = http_get(f"{base}/metadata/timestamp.json")
    if status == 404:
        if not args.bootstrap_root:
            raise SystemExit("线上尚无发布且未提供 --bootstrap-root，无法播种")
        root_raw = _read_regular_file(args.bootstrap_root, "bootstrap root")
        return _seed_bootstrap_state(args, repo, root_raw)
    if status != 200:
        raise SystemExit(f"获取线上 timestamp.json 失败（HTTP {status}）")
    if args.bootstrap_root:
        # 线上已有发布时，bootstrap 仅用于信任根整体重做（rebootstrap）：
        # 仓库内的根必须与线上 1.root.json 不同，且新根版本必须为 1。
        # 同根误勾 bootstrap 仍拒绝，避免常规发布误入播种路径。
        root_raw = _read_regular_file(args.bootstrap_root, "bootstrap root")
        root = parse_meta(root_raw)
        if root.get("_type") != "root" or root.get("version") != 1:
            raise SystemExit(
                "线上已有发布，bootstrap 重播种要求仓库内根为 version=1 的新信任根"
            )
        st_root, online_root_raw = http_get(f"{base}/metadata/1.root.json")
        if st_root != 200:
            raise SystemExit(
                f"线上已有 timestamp 但取不到 1.root.json（HTTP {st_root}），拒绝重播种"
            )
        online_sha256 = hashlib.sha256(online_root_raw).hexdigest()
        if online_sha256 == hashlib.sha256(root_raw).hexdigest():
            raise SystemExit(
                "线上已有发布元数据且仓库内根与线上根相同，拒绝在 bootstrap 模式下继续"
                "（常规发布请勿传 --bootstrap-root）"
            )
        print(
            "::warning::信任根重播种（rebootstrap）：线上旧根 "
            f"sha256={online_sha256} 将被仓库内新根取代，"
            "旧链元数据版本连续性不再适用"
        )
        return _seed_bootstrap_state(
            args,
            repo,
            root_raw,
            extra={"rebootstrap": True, "replaced_root_sha256": online_sha256},
        )

    # 先拉回所有历史 N.root.json（静态站保留全部历史根）
    root_bytes_by_ver = {}
    n = 1
    while True:
        st_n, raw_n = http_get(f"{base}/metadata/{n}.root.json")
        if st_n == 404:
            break
        if st_n != 200:
            raise SystemExit(f"获取线上 {n}.root.json 失败（HTTP {st_n}）")
        root_bytes_by_ver[n] = raw_n
        n += 1
    if not root_bytes_by_ver:
        raise SystemExit("线上取不到任何 N.root.json，拒绝继续")
    root_ver = max(root_bytes_by_ver.keys())
    latest_root_raw = root_bytes_by_ver[root_ver]

    used_expired_recovery = False
    if args.trusted_root:
        trusted_root_bytes = _read_regular_file(args.trusted_root, "trusted root")
        from tuf.api.exceptions import ExpiredMetadataError

        updater_ok = False
        try:
            with tempfile.TemporaryDirectory() as td:
                u_meta = os.path.join(td, "meta")
                u_tgt = os.path.join(td, "tgt")
                os.makedirs(u_meta)
                os.makedirs(u_tgt)
                _run_updater_check(
                    base, u_meta, u_tgt, bootstrap_bytes=trusted_root_bytes
                )
                ts_raw = _read_regular_file(os.path.join(u_meta, "timestamp.json"), "timestamp.json")
                snap_raw = _read_regular_file(os.path.join(u_meta, "snapshot.json"), "snapshot.json")
                tgt_raw = _read_regular_file(os.path.join(u_meta, "targets.json"), "targets.json")
                # 同时核验全部历史根链与客户端最终根的已签名内容完全一致
                from tuf.api.metadata import Metadata

                verified_latest_root = _verify_root_chain_bytes(
                    trusted_root_bytes, root_bytes_by_ver, check_expiry=True
                )
                u_root_meta = Metadata.from_bytes(
                    _read_updater_cached_root(u_meta, "Updater root.json")
                )
                if verified_latest_root.signed.version != u_root_meta.signed.version:
                    raise SystemExit(
                        f"历史根链最新版本 ({verified_latest_root.signed.version}) "
                        f"与客户端验证根版本 ({u_root_meta.signed.version}) 不一致"
                    )
                if verified_latest_root.signed.to_dict() != u_root_meta.signed.to_dict():
                    raise SystemExit("历史根链最新根的已签名内容与客户端验证根不一致")
                updater_ok = True
        except ExpiredMetadataError as exc:
            if not args.allow_expired_recovery:
                raise SystemExit(f"线上 TUF 元数据已过期且未启用过期恢复：{exc}")
            used_expired_recovery = True
            print(
                f"::warning::线上 TUF 元数据已过期（{exc}），进入受信根签名链校验的过期恢复模式"
            )
        except SystemExit:
            raise
        except Exception as exc:
            raise SystemExit(f"使用受信根验证线上 TUF 状态失败：{exc}")

        if not updater_ok:
            ts_raw = raw
            ts_tmp = parse_meta(ts_raw)
            snap_meta = ts_tmp["meta"]["snapshot.json"]
            snap_ver = snap_meta["version"]
            snap_raw = get_verified(base, meta_name(True, snap_ver, "snapshot"), snap_meta)
            snap_tmp = parse_meta(snap_raw)
            tgt_meta = snap_tmp["meta"]["targets.json"]
            tgt_ver = tgt_meta["version"]
            tgt_raw = get_verified(base, meta_name(True, tgt_ver, "targets"), tgt_meta)
            try:
                _verify_metadata_chain_bytes(
                    trusted_root_bytes,
                    root_bytes_by_ver,
                    ts_raw,
                    snap_raw,
                    tgt_raw,
                    check_expiry=False,
                )
            except SystemExit:
                raise
            except Exception as exc:
                raise SystemExit(f"过期恢复路径的签名链与引用链校验失败：{exc}")
    else:
        ts_raw = raw
        ts_tmp = parse_meta(ts_raw)
        snap_meta = ts_tmp["meta"]["snapshot.json"]
        snap_ver = snap_meta["version"]
        snap_raw = get_verified(base, meta_name(True, snap_ver, "snapshot"), snap_meta)
        snap_tmp = parse_meta(snap_raw)
        tgt_meta = snap_tmp["meta"]["targets.json"]
        tgt_ver = tgt_meta["version"]
        tgt_raw = get_verified(base, meta_name(True, tgt_ver, "targets"), tgt_meta)

    ts = parse_meta(ts_raw)
    snap = parse_meta(snap_raw)
    tgt = parse_meta(tgt_raw)
    ts_ver = ts["version"]
    snap_ver = snap["version"]
    tgt_ver = tgt["version"]

    save_committed(repo, "timestamp.json", ts_raw)
    save_committed(repo, f"{snap_ver}.snapshot.json", snap_raw, unversioned_name="snapshot.json")
    save_committed(repo, f"{tgt_ver}.targets.json", tgt_raw, unversioned_name="targets.json")
    for ver_n, raw_n in sorted(root_bytes_by_ver.items()):
        with open(os.path.join(repo, "repository", f"{ver_n}.root.json"), "wb") as f:
            f.write(raw_n)
    with open(os.path.join(repo, "repository", "root.json"), "wb") as f:
        f.write(latest_root_raw)

    downloaded_targets = {}
    targets_root = os.path.join(repo, "repository", "targets")
    for path, info in (tgt.get("targets") or {}).items():
        hashes = info.get("hashes") or {}
        length = info.get("length")
        rel = _consistent_snapshot_rel(path, hashes)
        st_t, data = http_get(f"{base}/targets/{rel}")
        if st_t != 200:
            raise SystemExit(f"目标 {rel} 取不到（HTTP {st_t}）")
        _verify_expected_hashes(data, length, hashes, f"线上目标 {path}")
        dest = _safe_join_under(targets_root, rel, label=f"目标 {path}", allow_missing=True)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)
        downloaded_targets[path] = data

    if args.client_cache_dir:
        os.makedirs(args.client_cache_dir, exist_ok=True)
        for cname, cbytes in (
            ("root.json", latest_root_raw),
            ("timestamp.json", ts_raw),
            ("snapshot.json", snap_raw),
            ("targets.json", tgt_raw),
        ):
            with open(os.path.join(args.client_cache_dir, cname), "wb") as f:
                f.write(cbytes)

    state = {
        "mode": "fetched",
        "expired_recovery": used_expired_recovery,
        "root_version": root_ver,
        "targets_version": tgt_ver,
        "snapshot_version": snap_ver,
        "timestamp_version": ts_ver,
        "targets_expires": tgt["expires"],
        "snapshot_expires": snap["expires"],
        "timestamp_expires": ts["expires"],
        "has_panel_manifest": PANEL_MANIFEST_TARGET in downloaded_targets,
        "metadata": {
            "root": _digest_info(latest_root_raw),
            "targets": _digest_info(tgt_raw),
            "snapshot": _digest_info(snap_raw),
            "timestamp": _digest_info(ts_raw),
        },
        "root_chain": {
            str(ver_n): _digest_info(raw_n)
            for ver_n, raw_n in sorted(root_bytes_by_ver.items())
        },
    }
    if "catalog.json" in downloaded_targets:
        cat_raw = downloaded_targets["catalog.json"]
        cat_doc = json.loads(cat_raw.decode("utf-8-sig"))
        state["catalog"] = {
            "revision": cat_doc.get("revision"),
            "plugins": cat_doc.get("plugins"),
            **_digest_info(cat_raw),
        }
    if "revocations.json" in downloaded_targets:
        rev_raw = downloaded_targets["revocations.json"]
        rev_doc = json.loads(rev_raw.decode("utf-8-sig"))
        state["revocations"] = {
            "revision": rev_doc.get("revision"),
            "rules": rev_doc.get("rules"),
            "releases": rev_doc.get("releases"),
            **_digest_info(rev_raw),
        }
    if PANEL_MANIFEST_TARGET in downloaded_targets:
        state["panel_manifest"] = _digest_info(downloaded_targets[PANEL_MANIFEST_TARGET])
    if args.state_out:
        _write_json(args.state_out, state)

    summary = {
        k: state[k]
        for k in (
            "mode",
            "expired_recovery",
            "root_version",
            "targets_version",
            "snapshot_version",
            "timestamp_version",
            "targets_expires",
            "snapshot_expires",
            "timestamp_expires",
            "has_panel_manifest",
        )
    }
    print(json.dumps(summary))
    return 0


def get_verified(base, name, meta):
    status, raw = http_get(f"{base}/metadata/{name}")
    if status != 200:
        raise SystemExit(f"元数据 {name} 取不到（HTTP {status}）")
    hashes = meta.get("hashes") or {}
    length = meta.get("length")
    if length is not None or hashes:
        if hashes:
            _verify_expected_hashes(raw, length, hashes, f"元数据 {name}")
        elif length is not None and len(raw) != length:
            raise SystemExit(f"元数据 {name} 长度不符")
    return raw


def save_committed(repo, versioned_name, raw, unversioned_name=None):
    """写入 repository/（已提交区），不写入 staged/（避免 go-tuf 跳过版本递增）。"""
    with open(os.path.join(repo, "repository", versioned_name), "wb") as f:
        f.write(raw)
    if unversioned_name and unversioned_name != versioned_name:
        with open(os.path.join(repo, "repository", unversioned_name), "wb") as f:
            f.write(raw)


def cmd_verify_assets(args):
    import yaml  # PyYAML，工作流里安装

    script_dir = os.path.dirname(os.path.abspath(__file__))
    verify_release_py = os.path.join(script_dir, "verify_release.py")
    cache_dir = os.path.abspath(args.cache_dir) if args.cache_dir else None
    if cache_dir:
        shutil.rmtree(cache_dir, ignore_errors=True)
        os.makedirs(cache_dir, exist_ok=True)
    failures = 0
    for reg in sorted(os.listdir(args.registry_dir)):
        if not reg.endswith(".yaml") or reg.startswith("_"):
            continue
        reg_path = os.path.join(args.registry_dir, reg)
        with open(reg_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        plugin_id = data.get("plugin_id")
        repo = data.get("repo")
        versions = data.get("versions") or []
        if not versions:
            print(f"SKIP {reg}: 无已登记版本，跳过制品复核")
            continue
        if cache_dir and _unsafe_component(plugin_id):
            print(f"非法 plugin_id {plugin_id!r} ({reg})")
            failures += 1
            continue
        for v in versions:
            ver = str(v.get("version"))
            tag = v.get("tag") or f"v{ver}"
            if cache_dir and _unsafe_component(ver):
                print(f"非法版本号 {ver!r} ({reg})")
                failures += 1
                continue
            # 每个版本使用独立的临时目录，避免多版本 release-assets.json 互相覆盖。
            with tempfile.TemporaryDirectory() as vdir:
                downloaded_files = []
                for a in v.get("assets") or []:
                    fname = a.get("file")
                    if _unsafe_component(fname):
                        print(f"非法制品文件名 {fname!r} ({reg} {ver})")
                        failures += 1
                        continue
                    url = a.get("download_url")
                    status, blob = http_get(url)
                    if status != 200:
                        print(f"下载失败 {url}（HTTP {status}）")
                        failures += 1
                        continue
                    with open(os.path.join(vdir, fname), "wb") as f:
                        f.write(blob)
                    downloaded_files.append(fname)
                ra_url = f"https://github.com/{repo}/releases/download/{tag}/release-assets.json"
                status, blob = http_get(ra_url)
                if status == 200:
                    with open(os.path.join(vdir, "release-assets.json"), "wb") as f:
                        f.write(blob)
                else:
                    print(f"WARN {reg} {ver}: 获取 release-assets.json 返回 HTTP {status}")
                env = dict(os.environ)
                env["PYTHONUTF8"] = "1"
                r = subprocess.run(
                    [sys.executable, verify_release_py, reg_path, vdir, "--version", ver],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                )
                out = r.stdout.strip() or r.stderr.strip()
                if out:
                    print(out)
                if r.returncode != 0:
                    failures += 1
                elif cache_dir:
                    dest_vdir = os.path.join(cache_dir, str(plugin_id), ver)
                    os.makedirs(dest_vdir, exist_ok=True)
                    for fname in downloaded_files:
                        shutil.copy2(os.path.join(vdir, fname), os.path.join(dest_vdir, fname))
    if failures:
        print(f"verify-assets: {failures} 项失败，中止")
        return 1
    print("verify-assets: 全部登记附件复核通过")
    return 0


def _norm_published_artifact(a):
    return (
        a.get("file"),
        a.get("asset_id"),
        a.get("download_url"),
        a.get("os"),
        a.get("arch"),
        a.get("min_service_version") or None,
        a.get("max_service_version") or None,
        a.get("size"),
        a.get("sha256"),
    )


def _norm_reg_asset(a):
    return (
        a.get("file"),
        a.get("asset_id"),
        a.get("download_url"),
        a.get("os"),
        a.get("arch"),
        a.get("min_service_version") or None,
        a.get("max_service_version") or None,
        a.get("size"),
        a.get("sha256"),
    )


def _version_matches_catalog(reg_v, cat_v):
    if (
        reg_v.get("tag") != cat_v.get("tag")
        or reg_v.get("mode") != cat_v.get("mode")
        or reg_v.get("commit_sha") != cat_v.get("commit_sha")
        or reg_v.get("release_id") != cat_v.get("release_id")
    ):
        return False
    reg_storage = _registry_rules.canonical_storage_meta(reg_v)
    cat_storage = _registry_rules.canonical_storage_meta(cat_v)
    if any(
        reg_storage.get(key) != cat_storage.get(key)
        for key in _registry_rules.MANAGED_META_KEYS
    ):
        return False
    expected_channel = "prerelease" if reg_v.get("prerelease") else "stable"
    if expected_channel != cat_v.get("channel"):
        return False
    reg_arts = sorted(_norm_reg_asset(a) for a in (reg_v.get("assets") or []))
    cat_arts = sorted(_norm_published_artifact(a) for a in (cat_v.get("artifacts") or []))
    return reg_arts == cat_arts


def _skip_yaml_node(events, idx):
    """从 events[idx] 跳过一个完整 YAML 节点，返回 (start_event, end_event, next_idx)。"""
    import yaml

    start_ev = events[idx]
    if isinstance(start_ev, (yaml.ScalarEvent, yaml.AliasEvent)):
        return start_ev, start_ev, idx + 1
    if isinstance(start_ev, (yaml.SequenceStartEvent, yaml.MappingStartEvent)):
        depth = 1
        j = idx + 1
        while j < len(events):
            ev = events[j]
            if isinstance(ev, (yaml.SequenceStartEvent, yaml.MappingStartEvent)):
                depth += 1
            elif isinstance(ev, (yaml.SequenceEndEvent, yaml.MappingEndEvent)):
                depth -= 1
                if depth == 0:
                    return start_ev, ev, j + 1
            j += 1
        raise SystemExit("flip-approved: YAML 节点结构未闭合")
    raise SystemExit(f"flip-approved: 非预期的 YAML 事件 {type(start_ev).__name__}")


def _flip_approved_yaml_ast(text, target_versions, path_label):
    """基于 YAML 事件流精确替换或补全 target_versions 中每个版本的 approved: true。

    支持块状与流式映射、任意字段顺序、以及 YAML 锚点/别名；保留原文件注释与排版。
    """
    import yaml

    orig_doc = yaml.safe_load(text) or {}
    orig_versions = orig_doc.get("versions") or []
    orig_approved_by_ver = {
        str(v.get("version")): v.get("approved")
        for v in orig_versions
        if isinstance(v, dict)
    }

    events = list(yaml.parse(text))
    tokens = list(yaml.scan(text))
    all_aliases = [
        (ev.anchor, ev.start_mark.index, ev.end_mark.index)
        for ev in events
        if isinstance(ev, yaml.AliasEvent)
    ]

    i = 0
    while i < len(events) and not isinstance(events[i], yaml.MappingStartEvent):
        i += 1
    if i >= len(events):
        raise SystemExit(f"flip-approved: {path_label} 顶层不是 YAML 映射")

    i += 1
    versions_seq_idx = None
    while i < len(events) and not isinstance(events[i], yaml.MappingEndEvent):
        k_ev, _k_end, next_i = _skip_yaml_node(events, i)
        _v_ev, _v_end, after_v = _skip_yaml_node(events, next_i)
        if isinstance(k_ev, yaml.ScalarEvent) and k_ev.value == "versions":
            versions_seq_idx = next_i
            break
        i = after_v

    if versions_seq_idx is None or not isinstance(
        events[versions_seq_idx], yaml.SequenceStartEvent
    ):
        raise SystemExit(f"flip-approved: {path_label} 缺少 versions 序列")

    edits = []
    eol = "\r\n" if "\r\n" in text else "\n"
    matched_versions = set()
    moved_anchors = {}
    consumed_alias_spans = set()

    j = versions_seq_idx + 1
    v_idx = 0
    while j < len(events) and not isinstance(events[j], yaml.SequenceEndEvent):
        item_start, item_end, next_item = _skip_yaml_node(events, j)
        ver_val = None
        if v_idx < len(orig_versions) and isinstance(orig_versions[v_idx], dict):
            ver_val = str(orig_versions[v_idx].get("version"))
        v_idx += 1

        if not isinstance(item_start, yaml.MappingStartEvent):
            if ver_val in target_versions:
                raise SystemExit(
                    f"flip-approved: {path_label} 版本 {ver_val} 不是映射节点，无法安全更新 approved"
                )
            j = next_item
            continue

        if ver_val not in target_versions:
            j = next_item
            continue
        matched_versions.add(ver_val)

        first_key_col = None
        assets_line_start = None
        safe_key_line_start = None
        approved_val_ev = None
        last_val_end_idx = item_start.end_mark.index
        k = j + 1
        while k < next_item - 1:
            k_ev, _k_end, val_idx = _skip_yaml_node(events, k)
            v_ev, v_end, after_val = _skip_yaml_node(events, val_idx)
            last_val_end_idx = v_end.end_mark.index
            if isinstance(k_ev, yaml.ScalarEvent):
                if first_key_col is None:
                    first_key_col = k_ev.start_mark.column
                line_start = k_ev.start_mark.index - k_ev.start_mark.column
                is_own_line = text[line_start : k_ev.start_mark.index].strip() == ""
                if is_own_line and safe_key_line_start is None:
                    safe_key_line_start = line_start
                if k_ev.value == "approved":
                    approved_val_ev = v_ev
                elif k_ev.value == "assets" and is_own_line and assets_line_start is None:
                    assets_line_start = line_start
            k = after_val

        if approved_val_ev is not None:
            if not isinstance(approved_val_ev, (yaml.ScalarEvent, yaml.AliasEvent)):
                raise SystemExit(
                    f"flip-approved: {path_label} 版本 {ver_val} 的 approved 不是标量或别名"
                )
            s = approved_val_ev.start_mark.index
            e = approved_val_ev.end_mark.index
            prefix = " " if s > 0 and text[s - 1] not in (" ", "\t", "\n", "\r") else ""
            suffix = (
                " "
                if e < len(text)
                and (
                    text[e] == "#"
                    or (s == e and text[e] not in (" ", "\t", "\n", "\r", ",", "}", "]"))
                )
                else ""
            )
            edits.append((s, e, f"{prefix}true{suffix}"))
            if isinstance(approved_val_ev, yaml.AliasEvent):
                consumed_alias_spans.add((s, e))
            elif approved_val_ev.anchor:
                moved_anchors[approved_val_ev.anchor] = text[s:e]
        elif item_start.flow_style:
            end_tok_idx = None
            for idx, tok in enumerate(tokens):
                if (
                    isinstance(tok, yaml.FlowMappingEndToken)
                    and tok.start_mark.index == item_end.start_mark.index
                    and tok.end_mark.index == item_end.end_mark.index
                ):
                    end_tok_idx = idx
                    break
            if end_tok_idx is None or end_tok_idx == 0:
                raise SystemExit(
                    f"flip-approved: {path_label} 版本 {ver_val} 流式映射缺少闭合花括号"
                )
            close_idx = tokens[end_tok_idx].start_mark.index
            prev_tok = tokens[end_tok_idx - 1]
            if isinstance(prev_tok, yaml.FlowMappingStartToken):
                ins = "approved: true"
            elif isinstance(prev_tok, yaml.FlowEntryToken):
                ins = " approved: true"
            else:
                ins = ", approved: true"
            edits.append((close_idx, close_idx, ins))
        else:
            indent = " " * (first_key_col if first_key_col is not None else 4)
            insert_at = assets_line_start if assets_line_start is not None else safe_key_line_start
            if insert_at is not None:
                edits.append((insert_at, insert_at, f"{indent}approved: true{eol}"))
            else:
                nl_idx = text.find("\n", last_val_end_idx)
                if nl_idx >= 0:
                    edits.append((nl_idx + 1, nl_idx + 1, f"{indent}approved: true{eol}"))
                else:
                    edits.append((len(text), len(text), f"{eol}{indent}approved: true{eol}"))

        j = next_item

    missing_nodes = sorted(set(target_versions) - matched_versions)
    if missing_nodes:
        raise SystemExit(
            f"flip-approved: {path_label} 中版本 {missing_nodes} 未在 YAML 事件流中定位"
        )

    for anchor_name, anchored_text in moved_anchors.items():
        remaining = [
            (s, e)
            for a, s, e in all_aliases
            if a == anchor_name and (s, e) not in consumed_alias_spans
        ]
        if remaining:
            first_s, first_e = remaining[0]
            edits.append((first_s, first_e, anchored_text))

    new_text = text
    for start, end, repl in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        new_text = new_text[:start] + repl + new_text[end:]

    try:
        reloaded = yaml.safe_load(new_text) or {}
    except Exception as e:
        raise SystemExit(f"flip-approved: {path_label} 更新后 YAML 解析失败：{e}")

    reloaded_by_ver = {str(v.get("version")): v for v in (reloaded.get("versions") or [])}
    not_true = [
        ver
        for ver in sorted(target_versions)
        if reloaded_by_ver.get(ver, {}).get("approved") is not True
    ]
    if not_true:
        raise SystemExit(
            f"flip-approved: {path_label} 中版本 {not_true} 未能更新为 approved: true"
        )
    unintended = [
        ver
        for ver, orig_val in orig_approved_by_ver.items()
        if ver not in target_versions and reloaded_by_ver.get(ver, {}).get("approved") != orig_val
    ]
    if unintended:
        raise SystemExit(
            f"flip-approved: {path_label} 中非目标版本 {unintended} 的 approved 被意外修改"
        )
    return new_text


def cmd_flip_approved(args):
    import yaml

    verified_map = None
    if args.verified_catalog:
        with open(args.verified_catalog, encoding="utf-8") as f:
            cat_doc = json.load(f)
        verified_map = {}
        for p in cat_doc.get("plugins") or []:
            pid = p.get("plugin_id")
            for v in p.get("versions") or []:
                verified_map[(pid, str(v.get("version")))] = v

    changed = []
    for reg in sorted(os.listdir(args.registry_dir)):
        if not reg.endswith(".yaml") or reg.startswith("_"):
            continue
        path = os.path.join(args.registry_dir, reg)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        data = yaml.safe_load(text) or {}
        pid = data.get("plugin_id")
        targets = set()
        for v in data.get("versions") or []:
            if v.get("approved") is True:
                continue
            ver = str(v.get("version"))
            if verified_map is None:
                targets.add(ver)
            else:
                cat_v = verified_map.get((pid, ver))
                if cat_v and _version_matches_catalog(v, cat_v):
                    targets.add(ver)
        if not targets:
            continue
        new_text = _flip_approved_yaml_ast(text, targets, path)
        if new_text != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_text)
            changed.append(path)
    print(json.dumps({"flipped_files": changed}))
    return 0


def fetch_chain(base):
    """只读线上链，返回 {role: signed} 或 None（尚无发布）。"""
    status, raw = http_get(f"{base}/metadata/timestamp.json")
    if status == 404:
        return None
    if status != 200:
        raise SystemExit(f"获取线上 timestamp.json 失败（HTTP {status}）")
    ts = parse_meta(raw)
    snap_ver = ts["meta"]["snapshot.json"]["version"]
    status, raw = http_get(f"{base}/metadata/{snap_ver}.snapshot.json")
    if status != 200:
        raise SystemExit("snapshot 取不到")
    snap = parse_meta(raw)
    tgt_ver = snap["meta"]["targets.json"]["version"]
    status, raw = http_get(f"{base}/metadata/{tgt_ver}.targets.json")
    if status != 200:
        raise SystemExit("targets 取不到")
    tgt = parse_meta(raw)
    root_ver = 0
    while True:
        status, raw = http_get(f"{base}/metadata/{root_ver + 1}.root.json")
        if status != 200:
            break
        root_ver += 1
        root_raw = raw
    if root_ver == 0:
        raise SystemExit("root 取不到")
    root = parse_meta(root_raw)
    return {"timestamp": ts, "snapshot": snap, "targets": tgt, "root": root}


def days_left(expires):
    t = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    return (t - datetime.now(timezone.utc)).total_seconds() / 86400.0


def cmd_expiry(args):
    chain = fetch_chain(args.base_url.rstrip("/"))
    if chain is None:
        print(json.dumps({"published": False}))
        return 0
    out = {"published": True}
    for role in ("root", "targets", "snapshot", "timestamp"):
        out[role] = {
            "version": chain[role]["version"],
            "expires": chain[role]["expires"],
            "days_left": round(days_left(chain[role]["expires"]), 2),
        }
    print(json.dumps(out))
    return 0


def _read_local_repo_state(repo_dir):
    rep = os.path.join(repo_dir, "repository")
    ts_path = os.path.join(rep, "timestamp.json")
    if not os.path.exists(ts_path):
        raise SystemExit(f"缺少提交后元数据 {ts_path}")
    with open(ts_path, "rb") as f:
        ts = parse_meta(f.read())
    snap_ver = ts["meta"]["snapshot.json"]["version"]
    snap_path = os.path.join(rep, f"{snap_ver}.snapshot.json")
    if not os.path.exists(snap_path):
        raise SystemExit(f"缺少提交后元数据 {snap_path}")
    with open(snap_path, "rb") as f:
        snap = parse_meta(f.read())
    tgt_ver = snap["meta"]["targets.json"]["version"]
    tgt_path = os.path.join(rep, f"{tgt_ver}.targets.json")
    if not os.path.exists(tgt_path):
        raise SystemExit(f"缺少提交后元数据 {tgt_path}")
    with open(tgt_path, "rb") as f:
        parse_meta(f.read())
    root_ver = 0
    while os.path.exists(os.path.join(rep, f"{root_ver + 1}.root.json")):
        root_ver += 1
    if root_ver == 0:
        raise SystemExit(f"repository 中缺少 N.root.json：{rep}")
    return {
        "root_version": root_ver,
        "targets_version": tgt_ver,
        "snapshot_version": snap_ver,
        "timestamp_version": ts["version"],
    }


def _check_version_monotonicity(
    prev_state,
    new_vers,
    *,
    require_targets_bump=False,
    require_snapshot_bump=False,
    require_root_unchanged=False,
    require_targets_unchanged=False,
    require_snapshot_unchanged=False,
):
    if not prev_state or prev_state.get("mode") != "fetched":
        return
    if require_root_unchanged:
        if new_vers["root_version"] != prev_state["root_version"]:
            raise SystemExit(
                f"续签不应修改 root 版本号：{prev_state['root_version']} -> {new_vers['root_version']}"
            )
    elif new_vers["root_version"] < prev_state["root_version"]:
        raise SystemExit(
            f"root 版本号回退：{prev_state['root_version']} -> {new_vers['root_version']}"
        )
    if new_vers["timestamp_version"] <= prev_state["timestamp_version"]:
        raise SystemExit(
            f"timestamp 版本号未递增：{prev_state['timestamp_version']} -> {new_vers['timestamp_version']}"
        )
    if require_snapshot_bump and require_snapshot_unchanged:
        raise SystemExit("参数冲突：--require-snapshot-bump 与 --require-snapshot-unchanged 不能同时启用")
    if require_targets_bump and require_targets_unchanged:
        raise SystemExit("参数冲突：--require-targets-bump 与 --require-targets-unchanged 不能同时启用")

    if require_snapshot_bump:
        if new_vers["snapshot_version"] <= prev_state["snapshot_version"]:
            raise SystemExit(
                f"snapshot 版本号未递增：{prev_state['snapshot_version']} -> {new_vers['snapshot_version']}"
            )
    elif require_snapshot_unchanged:
        if new_vers["snapshot_version"] != prev_state["snapshot_version"]:
            raise SystemExit(
                f"未续签 snapshot 但版本号发生变化：{prev_state['snapshot_version']} -> {new_vers['snapshot_version']}"
            )
    elif new_vers["snapshot_version"] < prev_state["snapshot_version"]:
        raise SystemExit(
            f"snapshot 版本号回退：{prev_state['snapshot_version']} -> {new_vers['snapshot_version']}"
        )

    if require_targets_bump:
        if new_vers["targets_version"] <= prev_state["targets_version"]:
            raise SystemExit(
                f"targets 版本号未递增：{prev_state['targets_version']} -> {new_vers['targets_version']}"
            )
    elif require_targets_unchanged:
        if new_vers["targets_version"] != prev_state["targets_version"]:
            raise SystemExit(
                f"续签不应修改 targets 版本号：{prev_state['targets_version']} -> {new_vers['targets_version']}"
            )
    elif new_vers["targets_version"] < prev_state["targets_version"]:
        raise SystemExit(
            f"targets 版本号回退：{prev_state['targets_version']} -> {new_vers['targets_version']}"
        )


def _validate_digest_entry(entry, label):
    if not isinstance(entry, dict):
        raise SystemExit(f"{label}: 缺少有效的原始字节摘要对象")
    size = entry.get("size")
    sha256 = entry.get("sha256")
    sha512 = entry.get("sha512")
    if not _is_strict_int(size) or size < 0:
        raise SystemExit(f"{label}: size 无效 ({size!r})")
    if not isinstance(sha256, str) or not _SHA256_LOWER_RE.fullmatch(sha256):
        raise SystemExit(f"{label}: sha256 无效 ({sha256!r})")
    if not isinstance(sha512, str) or not _SHA512_LOWER_RE.fullmatch(sha512):
        raise SystemExit(f"{label}: sha512 无效 ({sha512!r})")


def _validate_unchanged_baseline_state(
    prev_state,
    *,
    require_root_unchanged=False,
    require_targets_unchanged=False,
    require_snapshot_unchanged=False,
):
    """启用任一 --require-*-unchanged 时，强制要求完整且合法的 fetched 基线状态。"""
    if not (require_root_unchanged or require_targets_unchanged or require_snapshot_unchanged):
        return
    if not isinstance(prev_state, dict) or prev_state.get("mode") != "fetched":
        mode = prev_state.get("mode") if isinstance(prev_state, dict) else None
        raise SystemExit(
            f"启用未重签角色原样保留校验时，必须提供 mode='fetched' 的完整基线状态（收到 {mode!r}）"
        )
    for role in ("root", "targets", "snapshot", "timestamp"):
        k = f"{role}_version"
        val = prev_state.get(k)
        if not _is_strict_int(val) or val < 1:
            raise SystemExit(f"基线状态缺少有效的正整数 {k}: {val!r}")

    prev_meta = prev_state.get("metadata")
    if not isinstance(prev_meta, dict):
        raise SystemExit("基线状态缺少 metadata 原始字节摘要映射")

    if require_root_unchanged:
        _validate_digest_entry(prev_meta.get("root"), "基线 metadata.root")
        chain = prev_state.get("root_chain")
        if not isinstance(chain, dict) or not chain:
            raise SystemExit("启用 --require-root-unchanged 时，基线状态必须包含完整的 root_chain 映射")
        root_ver = prev_state["root_version"]
        expected_chain_keys = {str(v) for v in range(1, root_ver + 1)}
        if set(chain.keys()) != expected_chain_keys:
            missing = sorted(expected_chain_keys - set(chain.keys()), key=int)
            extra = sorted(set(chain.keys()) - expected_chain_keys)
            raise SystemExit(
                f"基线状态 root_chain 必须精确包含版本 1..{root_ver} 的规范化键"
                f"（缺少: {missing}, 多余: {extra}）"
            )
        for ver_n in range(1, root_ver + 1):
            ver_key = str(ver_n)
            _validate_digest_entry(chain[ver_key], f"基线 root_chain[{ver_key}]")
        if chain[str(root_ver)] != prev_meta["root"]:
            raise SystemExit(
                f"基线状态 root_chain[{root_ver}] 摘要与 metadata.root 不一致"
            )

    if require_targets_unchanged:
        _validate_digest_entry(prev_meta.get("targets"), "基线 metadata.targets")
        _validate_digest_entry(prev_state.get("catalog"), "基线 catalog")
        _validate_digest_entry(prev_state.get("revocations"), "基线 revocations")
        has_pm = prev_state.get("has_panel_manifest")
        if not isinstance(has_pm, bool):
            raise SystemExit(f"基线状态缺少布尔型 has_panel_manifest: {has_pm!r}")
        if has_pm:
            _validate_digest_entry(prev_state.get("panel_manifest"), "基线 panel_manifest")

    if require_snapshot_unchanged:
        _validate_digest_entry(prev_meta.get("snapshot"), "基线 metadata.snapshot")


def _assert_digest_dict_matches(actual_raw, expected_digest, label):
    _validate_digest_entry(expected_digest, label)
    actual = _digest_info(actual_raw)
    for field in ("size", "sha256", "sha512"):
        if actual[field] != expected_digest[field]:
            raise SystemExit(
                f"{label}: 原始字节 {field} 与基线不一致（预期未重签角色保持原样）"
            )


def _assert_unchanged_local_roles(
    repo_dir,
    prev_state,
    new_vers,
    *,
    require_root_unchanged,
    require_targets_unchanged,
    require_snapshot_unchanged,
    signed_cat,
    signed_rev,
    signed_manifest,
):
    """校验未重签角色（root / targets / snapshot）及其引用的目标字节与已验签基线逐字节一致。"""
    if not (require_root_unchanged or require_targets_unchanged or require_snapshot_unchanged):
        return
    _validate_unchanged_baseline_state(
        prev_state,
        require_root_unchanged=require_root_unchanged,
        require_targets_unchanged=require_targets_unchanged,
        require_snapshot_unchanged=require_snapshot_unchanged,
    )
    rep = os.path.join(repo_dir, "repository")
    prev_meta = prev_state["metadata"]

    if require_root_unchanged:
        root_ver = new_vers["root_version"]
        ver_raw = _read_regular_file(
            os.path.join(rep, f"{root_ver}.root.json"), f"{root_ver}.root.json"
        )
        _assert_digest_dict_matches(ver_raw, prev_meta.get("root"), f"候选 {root_ver}.root.json")
        unver_path = os.path.join(rep, "root.json")
        if os.path.exists(unver_path):
            unver_raw = _read_regular_file(unver_path, "root.json")
            _assert_digest_dict_matches(unver_raw, prev_meta.get("root"), "候选 root.json")
        prev_chain = prev_state.get("root_chain")
        if isinstance(prev_chain, dict):
            for ver_key, exp_dig in sorted(prev_chain.items(), key=lambda kv: int(kv[0])):
                hist_raw = _read_regular_file(
                    os.path.join(rep, f"{ver_key}.root.json"), f"{ver_key}.root.json"
                )
                _assert_digest_dict_matches(hist_raw, exp_dig, f"历史根 {ver_key}.root.json")

    if require_targets_unchanged:
        tgt_ver = new_vers["targets_version"]
        tgt_raw = _read_regular_file(
            os.path.join(rep, f"{tgt_ver}.targets.json"), f"{tgt_ver}.targets.json"
        )
        _assert_digest_dict_matches(tgt_raw, prev_meta.get("targets"), f"候选 {tgt_ver}.targets.json")
        unver_tgt = os.path.join(rep, "targets.json")
        if os.path.exists(unver_tgt):
            _assert_digest_dict_matches(
                _read_regular_file(unver_tgt, "targets.json"),
                prev_meta.get("targets"),
                "候选 targets.json",
            )
        _assert_digest_dict_matches(signed_cat, prev_state.get("catalog"), "候选 catalog.json")
        _assert_digest_dict_matches(signed_rev, prev_state.get("revocations"), "候选 revocations.json")
        prev_has_manifest = prev_state["has_panel_manifest"]
        if prev_has_manifest != (signed_manifest is not None):
            raise SystemExit("续签前后 panel-manifest.json 存在状态发生变化")
        if prev_has_manifest:
            _assert_digest_dict_matches(
                signed_manifest, prev_state.get("panel_manifest"), "候选 panel-manifest.json"
            )
        # 核对已提交 targets.json 引用的全部目标（含图标与清单）在 repository/targets/ 中完好且摘要一致
        _v, tgt_signed = _read_committed_targets_meta(repo_dir)
        for tname in sorted((tgt_signed.get("targets") or {}).keys()):
            _load_committed_target_bytes(repo_dir, tname, required=True)

    if require_snapshot_unchanged:
        snap_ver = new_vers["snapshot_version"]
        snap_raw = _read_regular_file(
            os.path.join(rep, f"{snap_ver}.snapshot.json"), f"{snap_ver}.snapshot.json"
        )
        _assert_digest_dict_matches(
            snap_raw, prev_meta.get("snapshot"), f"候选 {snap_ver}.snapshot.json"
        )
        unver_snap = os.path.join(rep, "snapshot.json")
        if os.path.exists(unver_snap):
            _assert_digest_dict_matches(
                _read_regular_file(unver_snap, "snapshot.json"),
                prev_meta.get("snapshot"),
                "候选 snapshot.json",
            )


def _assert_unchanged_verified_meta_dir(
    meta_dir,
    prev_state,
    *,
    base_url,
    require_root_unchanged,
    require_targets_unchanged,
    require_snapshot_unchanged,
    label,
):
    if not (require_root_unchanged or require_targets_unchanged or require_snapshot_unchanged):
        return
    _validate_unchanged_baseline_state(
        prev_state,
        require_root_unchanged=require_root_unchanged,
        require_targets_unchanged=require_targets_unchanged,
        require_snapshot_unchanged=require_snapshot_unchanged,
    )
    prev_meta = prev_state["metadata"]
    if require_root_unchanged:
        from tuf.api.metadata import Metadata

        client_root_raw = _read_updater_cached_root(meta_dir, f"{label} root.json")
        client_root_meta = Metadata.from_bytes(client_root_raw)
        root_ver = client_root_meta.signed.version
        base = base_url.rstrip("/")
        st_r, live_root_raw = http_get(f"{base}/metadata/{root_ver}.root.json")
        if st_r != 200:
            raise SystemExit(
                f"{label}: 无法获取线上实际发布的 {root_ver}.root.json（HTTP {st_r}）"
            )
        live_root_meta = Metadata.from_bytes(live_root_raw)
        if live_root_meta.signed.type != "root" or live_root_meta.signed.version != root_ver:
            raise SystemExit(f"{label}: 线上 {root_ver}.root.json 类型或版本无效")
        if live_root_meta.signed.to_dict() != client_root_meta.signed.to_dict():
            raise SystemExit(
                f"{label}: 线上 {root_ver}.root.json 已签名内容与客户端验证根不一致"
            )
        client_root_meta.verify_delegate("root", live_root_meta)
        _assert_digest_dict_matches(
            live_root_raw, prev_meta.get("root"), f"{label} 线上 {root_ver}.root.json"
        )
        prev_chain = prev_state.get("root_chain")
        if isinstance(prev_chain, dict):
            for ver_key, exp_dig in sorted(prev_chain.items(), key=lambda kv: int(kv[0])):
                if int(ver_key) == root_ver:
                    _assert_digest_dict_matches(
                        live_root_raw, exp_dig, f"{label} 线上历史根 {ver_key}.root.json"
                    )
                    continue
                st_h, hist_raw = http_get(f"{base}/metadata/{ver_key}.root.json")
                if st_h != 200:
                    raise SystemExit(
                        f"{label}: 无法获取线上历史根 {ver_key}.root.json（HTTP {st_h}）"
                    )
                _assert_digest_dict_matches(
                    hist_raw, exp_dig, f"{label} 线上历史根 {ver_key}.root.json"
                )

    for role, required in (
        ("targets", require_targets_unchanged),
        ("snapshot", require_snapshot_unchanged),
    ):
        if not required:
            continue
        raw = _read_regular_file(os.path.join(meta_dir, f"{role}.json"), f"{label} {role}.json")
        _assert_digest_dict_matches(raw, prev_meta.get(role), f"{label} {role}.json")


def _check_target_revision_constraint(label, prev_entry, candidate_bytes, structural_keys):
    """独立校验目录/撤销目标的修订单调性与原始字节变化约束。

    只要 prev_entry 记录了任一摘要字段（sha256/sha512/size），就按原始字节严格比对；
    仅当历史状态完全无摘要字段时回退到既有结构字段比对。
    """
    if prev_entry is None:
        return
    try:
        new_doc = json.loads(candidate_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SystemExit(f"{label} 解析失败: {e}")

    prev_rev = prev_entry.get("revision") or 0
    new_rev = new_doc.get("revision") or 0
    if not _is_strict_int(new_rev) or new_rev < 1:
        raise SystemExit(f"{label} revision 无效: {new_rev!r}")
    if new_rev < prev_rev:
        raise SystemExit(f"{label} revision 回退：{prev_rev} -> {new_rev}")

    has_digest = any(prev_entry.get(k) is not None for k in ("sha256", "sha512", "size"))
    if has_digest:
        cand_digests = _digest_info(candidate_bytes)
        changed = False
        for k in ("size", "sha256", "sha512"):
            prev_val = prev_entry.get(k)
            if prev_val is not None and prev_val != cand_digests[k]:
                changed = True
                break
    else:
        changed = any(new_doc.get(k) != prev_entry.get(k) for k in structural_keys)

    if changed and new_rev <= prev_rev:
        raise SystemExit(f"{label} 内容已变更，但 revision 未递增（{prev_rev} -> {new_rev}）")


def _validate_explicit_prev_state(prev_state, *, expected_mode=None, label="--prev-state"):
    """显式提供基线状态文件时，必须为合法的 bootstrap 或 fetched 状态，拒绝空对象、非法或错配 mode。"""
    if not isinstance(prev_state, dict):
        raise SystemExit(f"{label}: 基线状态顶层必须是 JSON 对象")
    mode = prev_state.get("mode")
    if mode not in ("bootstrap", "fetched"):
        raise SystemExit(f"{label}: 基线状态 mode 必须为 'bootstrap' 或 'fetched'（收到 {mode!r}）")
    if expected_mode is not None and mode != expected_mode:
        raise SystemExit(
            f"{label}: 基线状态 mode={mode!r} 与本次运行预期模式 {expected_mode!r} 不符"
        )
    if mode == "bootstrap":
        rv = prev_state.get("root_version")
        if not _is_strict_int(rv) or rv < 1:
            raise SystemExit(f"{label}: bootstrap 基线缺少有效的正整数 root_version: {rv!r}")
        return
    for role in ("root", "targets", "snapshot", "timestamp"):
        k = f"{role}_version"
        val = prev_state.get(k)
        if not _is_strict_int(val) or val < 1:
            raise SystemExit(f"{label}: fetched 基线缺少有效的正整数 {k}: {val!r}")


def cmd_check_publish(args):
    try:
        with open(args.prev_state, encoding="utf-8") as f:
            prev_state = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SystemExit(f"读取基线状态文件失败 ({args.prev_state}): {e}")
    _validate_explicit_prev_state(
        prev_state,
        expected_mode=args.expected_prev_mode,
        label="check-publish --prev-state",
    )
    _validate_unchanged_baseline_state(
        prev_state,
        require_root_unchanged=args.require_root_unchanged,
        require_targets_unchanged=args.require_targets_unchanged,
        require_snapshot_unchanged=args.require_snapshot_unchanged,
    )
    new_vers = _read_local_repo_state(args.repo_dir)
    _check_version_monotonicity(
        prev_state,
        new_vers,
        require_targets_bump=args.require_targets_bump,
        require_snapshot_bump=args.require_snapshot_bump,
        require_root_unchanged=args.require_root_unchanged,
        require_targets_unchanged=args.require_targets_unchanged,
        require_snapshot_unchanged=args.require_snapshot_unchanged,
    )

    signed_cat = _load_committed_target_bytes(args.repo_dir, "catalog.json")
    signed_rev = _load_committed_target_bytes(args.repo_dir, "revocations.json")
    signed_manifest = _load_committed_target_bytes(
        args.repo_dir, PANEL_MANIFEST_TARGET, required=False
    )

    _assert_unchanged_local_roles(
        args.repo_dir,
        prev_state,
        new_vers,
        require_root_unchanged=args.require_root_unchanged,
        require_targets_unchanged=args.require_targets_unchanged,
        require_snapshot_unchanged=args.require_snapshot_unchanged,
        signed_cat=signed_cat,
        signed_rev=signed_rev,
        signed_manifest=signed_manifest,
    )

    if args.catalog:
        input_cat = _read_regular_file(args.catalog, "候选 catalog.json")
        if input_cat != signed_cat:
            raise SystemExit("候选 catalog.json 输入与已提交 TUF 目标字节不一致")
    if args.revocations:
        input_rev = _read_regular_file(args.revocations, "候选 revocations.json")
        if input_rev != signed_rev:
            raise SystemExit("候选 revocations.json 输入与已提交 TUF 目标字节不一致")

    if prev_state.get("mode") == "fetched":
        _check_target_revision_constraint(
            "catalog.json", prev_state.get("catalog"), signed_cat, ("plugins",)
        )
        _check_target_revision_constraint(
            "revocations.json",
            prev_state.get("revocations"),
            signed_rev,
            ("rules", "releases"),
        )

    if args.panel_dir:
        if signed_manifest is None:
            raise SystemExit("已提交 targets 缺少签名清单 panel-manifest.json，无法通过完整面板预检")
        _verify_panel_with_manifest(
            args.panel_dir,
            manifest_bytes=signed_manifest,
            signed_catalog_bytes=signed_cat,
            signed_revocations_bytes=signed_rev,
            control_dir=args.control_dir,
            legacy_panel_path=args.legacy_panel,
            require_nojekyll=args.require_nojekyll,
        )
        # 当 --panel-dir 为已组装站点目录（含 targets/ 或启用 --require-nojekyll）时，
        # 同时核对带摘要前缀的签名图标目标与 panel.json 图标别名
        if args.require_nojekyll or os.path.isdir(os.path.join(args.panel_dir, "targets")):
            legacy_path = args.legacy_panel or _safe_join_under(
                args.panel_dir, LEGACY_PANEL_FILE, label="panel.json"
            )
            legacy_bytes = _read_regular_file(legacy_path, "panel.json")
            _verify_assembled_icon_targets_and_aliases(
                args.panel_dir, args.repo_dir, signed_cat, legacy_bytes
            )
        else:
            _verify_committed_catalog_icons(args.repo_dir, signed_cat)
    else:
        _verify_committed_catalog_icons(args.repo_dir, signed_cat)

    if args.trusted_root:
        trusted_root_bytes = _read_regular_file(args.trusted_root, "trusted root")
        u_vers, u_bytes = _run_local_repo_updater_check(
            args.repo_dir,
            trusted_root_bytes,
            require_panel_manifest=signed_manifest is not None,
        )
        for role in ("root", "targets", "snapshot", "timestamp"):
            k = f"{role}_version"
            if u_vers[k] != new_vers[k]:
                raise SystemExit(
                    f"本地完整客户端验证得到的 {k}={u_vers[k]} 与提交状态 {new_vers[k]} 不符"
                )
        if u_bytes["catalog.json"] != signed_cat:
            raise SystemExit("本地完整客户端验证得到的 catalog.json 字节不符")
        if u_bytes["revocations.json"] != signed_rev:
            raise SystemExit("本地完整客户端验证得到的 revocations.json 字节不符")
        if signed_manifest is not None and u_bytes[PANEL_MANIFEST_TARGET] != signed_manifest:
            raise SystemExit("本地完整客户端验证得到的 panel-manifest.json 字节不符")

    expected_targets = {
        "catalog.json": _digest_info(signed_cat),
        "revocations.json": _digest_info(signed_rev),
    }
    if signed_manifest is not None:
        expected_targets[PANEL_MANIFEST_TARGET] = _digest_info(signed_manifest)

    expected_payload = {
        **new_vers,
        "has_panel_manifest": signed_manifest is not None,
        "targets": expected_targets,
    }
    if args.expected_out:
        _write_json(args.expected_out, expected_payload)

    print(json.dumps({"ok": True, **new_vers, "has_panel_manifest": signed_manifest is not None}))
    return 0


def _publish_staged_dir(stage_dir, out_dir):
    """将已验证的隔离暂存目录发布到 out_dir（目标目录已有内容时先清理再替换）。"""
    out_abs = os.path.abspath(out_dir)
    if os.path.islink(out_abs):
        raise SystemExit(f"输出目录不能为符号链接: {out_abs}")
    if os.path.exists(out_abs):
        shutil.rmtree(out_abs)
    os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
    shutil.move(stage_dir, out_abs)


def cmd_preserve_panel(args):
    """续签前以受信根核实目标清单，并在隔离暂存目录完整拉取与验证线上完整面板。"""
    base = args.base_url.rstrip("/")
    if args.trusted_root:
        trusted_root_bytes = _read_regular_file(args.trusted_root, "trusted root")
        _verify_local_repo_signed_chain(
            args.repo_dir, trusted_root_bytes, allow_expired=args.allow_expired_recovery
        )

    signed_cat = _load_committed_target_bytes(args.repo_dir, "catalog.json")
    signed_rev = _load_committed_target_bytes(args.repo_dir, "revocations.json")
    signed_manifest = _load_committed_target_bytes(
        args.repo_dir, PANEL_MANIFEST_TARGET, required=False
    )

    out_abs = os.path.abspath(args.out)
    out_parent = os.path.dirname(out_abs) or "."
    os.makedirs(out_parent, exist_ok=True)
    stage_dir = tempfile.mkdtemp(prefix=".panel-preserve-stage-", dir=out_parent)
    try:
        if signed_manifest is not None:
            _require_control_dir(args.control_dir, "preserve-panel")
            entries, _by_path = _parse_and_validate_panel_manifest(signed_manifest)
            for entry in entries:
                rel = entry["path"]
                st, raw = http_get(f"{base}/{rel}")
                if st != 200:
                    raise SystemExit(
                        f"::error::已签名 targets 包含 {PANEL_MANIFEST_TARGET}，但线上缺少或无法获取 {rel}（HTTP {st}），中止续签"
                    )
                if len(raw) != entry["size"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                    raise SystemExit(
                        f"::error::线上文件 {rel} 字节长度或 SHA-256 与签名清单 panel-manifest.json 不符，中止续签"
                    )
                dest = _safe_join_under(stage_dir, rel, label=f"保留面板文件 {rel}", allow_missing=True)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(raw)

            with open(os.path.join(stage_dir, ".nojekyll"), "wb") as f:
                f.write(b"")

            _verify_panel_with_manifest(
                stage_dir,
                manifest_bytes=signed_manifest,
                signed_catalog_bytes=signed_cat,
                signed_revocations_bytes=signed_rev,
                control_dir=args.control_dir,
                require_nojekyll=True,
            )

            _publish_staged_dir(stage_dir, out_abs)
            stage_dir = None
            state = {
                "mode": "full",
                "has_full_panel": True,
                "has_legacy_panel": True,
                "panel_manifest_sha256": hashlib.sha256(signed_manifest).hexdigest(),
                "file_count": len(entries),
            }
            _write_json(args.state_out, state)
            print(json.dumps(state))
            return 0

        # 当前签名目标没有 panel-manifest.json：仅当双入口同时明确返回 404 时才允许旧站模式
        st_idx, _ = http_get(f"{base}/index.html")
        st_cfg, _ = http_get(f"{base}/panel-config.json")
        if st_idx == 404 and st_cfg == 404:
            print(
                "::warning::当前已签名 targets 未包含 panel-manifest.json 且 index.html 与 panel-config.json 均返回 404，本次续签按旧站模式继续"
            )
            st_legacy, legacy_raw = http_get(f"{base}/{LEGACY_PANEL_FILE}")
            has_legacy_panel = False
            if st_legacy == 200:
                _validate_legacy_panel_json_bytes(legacy_raw, label="线上 panel.json")
                with open(os.path.join(stage_dir, LEGACY_PANEL_FILE), "wb") as f:
                    f.write(legacy_raw)
                has_legacy_panel = True
            elif st_legacy == 404:
                print("::warning::旧站模式线上 panel.json 返回 404，续签站点将缺少旧版面板摘要")
            else:
                raise SystemExit(
                    f"::error::旧站模式获取线上 panel.json 返回异常状态（HTTP {st_legacy}），中止续签"
                )

            _publish_staged_dir(stage_dir, out_abs)
            stage_dir = None
            state = {
                "mode": "legacy",
                "has_full_panel": False,
                "has_legacy_panel": has_legacy_panel,
            }
            _write_json(args.state_out, state)
            print(json.dumps(state))
            return 0

        raise SystemExit(
            f"::error::当前 targets 未签有 panel-manifest.json，但线上站点并非明确旧站状态"
            f"（index.html HTTP {st_idx}，panel-config.json HTTP {st_cfg}），中止续签"
        )
    finally:
        if stage_dir and os.path.exists(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)


def cmd_assemble(args):
    repo, dist = args.repo_dir, args.dist
    os.makedirs(dist, exist_ok=True)
    meta_out = os.path.join(dist, "metadata")
    tgt_out = os.path.join(dist, "targets")
    shutil.rmtree(meta_out, ignore_errors=True)
    shutil.rmtree(tgt_out, ignore_errors=True)
    os.makedirs(meta_out)
    os.makedirs(tgt_out)
    rep = os.path.join(repo, "repository")
    for name in sorted(os.listdir(rep)):
        if name.endswith(".json"):
            shutil.copy2(os.path.join(rep, name), os.path.join(meta_out, name))
    src_targets = os.path.join(rep, "targets")
    for root_dir, _dirs, files in os.walk(src_targets):
        for name in files:
            rel = os.path.relpath(os.path.join(root_dir, name), src_targets)
            dest = os.path.join(tgt_out, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(root_dir, name), dest)

    # 为 icons/ 下带摘要前缀的目标文件写一份无前缀别名，保持旧版 panel.json 兼容
    icons_out = os.path.join(tgt_out, "icons")
    if os.path.isdir(icons_out):
        for name in sorted(os.listdir(icons_out)):
            digest, dot, rest = name.partition(".")
            if (
                dot
                and rest
                and len(digest) in (64, 128)
                and all(c in "0123456789abcdef" for c in digest)
            ):
                alias = os.path.join(icons_out, rest)
                if not os.path.exists(alias):
                    shutil.copy2(os.path.join(icons_out, name), alias)

    signed_manifest = _load_committed_target_bytes(repo, PANEL_MANIFEST_TARGET, required=False)
    if args.panel_dir:
        if os.path.islink(args.panel_dir) or not os.path.isdir(args.panel_dir):
            raise SystemExit(f"assemble: 面板目录不存在或为符号链接: {args.panel_dir}")
        if signed_manifest is not None:
            _require_control_dir(args.control_dir, "assemble")
            entries, _by_path = _parse_and_validate_panel_manifest(signed_manifest)
            # 先清理旧面板文件/目录（保留 dist/panel.json 若 panel_dir 未携带它）
            for sub in ("assets", "data", "icons"):
                shutil.rmtree(os.path.join(dist, sub), ignore_errors=True)
            for fname in ("index.html", "panel-config.json"):
                fp = os.path.join(dist, fname)
                if os.path.lexists(fp):
                    os.unlink(fp)

            for entry in entries:
                rel = entry["path"]
                if rel == LEGACY_PANEL_FILE:
                    src_legacy = os.path.join(args.panel_dir, LEGACY_PANEL_FILE)
                    if os.path.lexists(src_legacy):
                        src = _safe_join_under(args.panel_dir, rel, label="panel.json")
                        dst = _safe_join_under(dist, rel, label="dist/panel.json", allow_missing=True)
                        shutil.copy2(src, dst)
                    else:
                        # sign-publish 场景中 build_catalog.py 已写出 dist/panel.json
                        _safe_join_under(dist, rel, label="dist/panel.json")
                    continue
                src = _safe_join_under(args.panel_dir, rel, label=f"面板源文件 {rel}")
                dst = _safe_join_under(dist, rel, label=f"面板目标文件 {rel}", allow_missing=True)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)

            nojekyll_dst = _safe_join_under(dist, ".nojekyll", label="dist/.nojekyll", allow_missing=True)
            with open(nojekyll_dst, "wb") as f:
                f.write(b"")

            signed_cat = _load_committed_target_bytes(repo, "catalog.json")
            signed_rev = _load_committed_target_bytes(repo, "revocations.json")
            _verify_panel_with_manifest(
                dist,
                manifest_bytes=signed_manifest,
                signed_catalog_bytes=signed_cat,
                signed_revocations_bytes=signed_rev,
                control_dir=args.control_dir,
                require_nojekyll=True,
            )
            legacy_bytes = _read_regular_file(
                _safe_join_under(dist, LEGACY_PANEL_FILE, label="dist/panel.json"),
                "dist/panel.json",
            )
            _verify_assembled_icon_targets_and_aliases(dist, repo, signed_cat, legacy_bytes)
        else:
            # 旧站续签模式：若 panel_dir 中保留有旧 panel.json 则合入 dist/
            src_legacy = os.path.join(args.panel_dir, LEGACY_PANEL_FILE)
            legacy_bytes = None
            if os.path.lexists(src_legacy):
                src = _safe_join_under(args.panel_dir, LEGACY_PANEL_FILE, label="旧站 panel.json")
                dst = _safe_join_under(dist, LEGACY_PANEL_FILE, label="dist/panel.json", allow_missing=True)
                shutil.copy2(src, dst)
                legacy_bytes = _read_regular_file(dst, "dist/panel.json")
            signed_cat = _load_committed_target_bytes(repo, "catalog.json")
            _verify_assembled_icon_targets_and_aliases(dist, repo, signed_cat, legacy_bytes)
    elif signed_manifest is not None:
        raise SystemExit("assemble: 已签名 targets 包含 panel-manifest.json，但未传入 --panel-dir")
    else:
        signed_cat = _load_committed_target_bytes(repo, "catalog.json")
        legacy_path = os.path.join(dist, LEGACY_PANEL_FILE)
        legacy_bytes = (
            _read_regular_file(legacy_path, "dist/panel.json")
            if os.path.lexists(legacy_path)
            else None
        )
        _verify_assembled_icon_targets_and_aliases(dist, repo, signed_cat, legacy_bytes)

    print(f"assemble: 站点产物已组装到 {dist}")
    return 0


def _run_updater_check(
    base_url,
    meta_dir,
    tgt_dir,
    bootstrap_bytes=None,
    *,
    extra_targets=(),
    fetcher=None,
):
    from tuf.ngclient import Updater  # pip 包 tuf，工作流里安装

    kwargs = {}
    params = inspect.signature(Updater.__init__).parameters
    if bootstrap_bytes is not None:
        with open(os.path.join(meta_dir, "root.json"), "wb") as f:
            f.write(bootstrap_bytes)
        if "bootstrap" in params:
            kwargs["bootstrap"] = bootstrap_bytes
        elif "trusted_root" in params:
            kwargs["trusted_root"] = bootstrap_bytes
    else:
        if "bootstrap" in params:
            kwargs["bootstrap"] = None
    if fetcher is not None and "fetcher" in params:
        kwargs["fetcher"] = fetcher

    updater = Updater(
        metadata_dir=meta_dir,
        metadata_base_url=base_url.rstrip("/") + "/metadata/",
        target_dir=tgt_dir,
        target_base_url=base_url.rstrip("/") + "/targets/",
        **kwargs,
    )
    updater.refresh()
    downloaded = {}
    target_names = ["catalog.json", "revocations.json"]
    for extra in extra_targets:
        if extra not in target_names:
            target_names.append(extra)
    for name in target_names:
        info = updater.get_targetinfo(name)
        if info is None:
            raise SystemExit(f"线上缺少目标 {name}")
        path = updater.find_cached_target(info) or updater.download_target(info)
        if not path or not os.path.exists(path):
            raise SystemExit(f"目标 {name} 下载失败")
        downloaded[name] = (path, info.length)

    # 同步下载并由 TUF 验签 catalog.json 声明的全部图标目标（保障 sync-preview 与图标完整性）
    cat_raw = _read_regular_file(downloaded["catalog.json"][0], "catalog.json")
    declared_icons = _extract_catalog_declared_icons(cat_raw)
    for icon_target, exp_sha in sorted(declared_icons.items()):
        info = updater.get_targetinfo(icon_target)
        if info is None:
            raise SystemExit(f"线上已签名 targets 缺少 catalog.json 声明的图标目标 {icon_target}")
        path = updater.find_cached_target(info) or updater.download_target(info)
        if not path or not os.path.exists(path):
            raise SystemExit(f"图标目标 {icon_target} 下载失败")
        icon_raw = _read_regular_file(path, icon_target)
        if hashlib.sha256(icon_raw).hexdigest() != exp_sha:
            raise SystemExit(f"线上签名图标目标 {icon_target} 的 SHA-256 与 catalog.json 声明不符")
        downloaded[icon_target] = (path, info.length)

    versions = {
        "root_version": parse_meta(_read_updater_cached_root(meta_dir, "Updater root.json"))["version"]
    }
    for role in ("targets", "snapshot", "timestamp"):
        raw_role = _read_regular_file(os.path.join(meta_dir, f"{role}.json"), f"Updater {role}.json")
        versions[f"{role}_version"] = parse_meta(raw_role)["version"]
    return versions, downloaded


def _validate_expected_state_schema(expected_state, *, panel_mode):
    """在访问线上 Pages 之前严格校验显式传入的 --expected-state 结构与模式一致性。"""
    if not isinstance(expected_state, dict):
        raise SystemExit("预期批次状态文件顶层必须是 JSON 对象")
    for role in ("root", "targets", "snapshot", "timestamp"):
        k = f"{role}_version"
        val = expected_state.get(k)
        if not _is_strict_int(val) or val < 1:
            raise SystemExit(f"预期批次状态缺少有效的正整数 {k}: {val!r}")
    has_manifest = expected_state.get("has_panel_manifest")
    if not isinstance(has_manifest, bool):
        raise SystemExit(f"预期批次状态缺少布尔型 has_panel_manifest: {has_manifest!r}")
    if panel_mode == "required" and not has_manifest:
        raise SystemExit("预期批次状态 has_panel_manifest=false 与 --panel-mode required 矛盾")
    if panel_mode == "none" and has_manifest:
        raise SystemExit("预期批次状态 has_panel_manifest=true 与 --panel-mode none 矛盾")

    targets = expected_state.get("targets")
    if not isinstance(targets, dict):
        raise SystemExit("预期批次状态缺少有效的 targets 映射")
    expected_keys = {"catalog.json", "revocations.json"}
    if has_manifest:
        expected_keys.add(PANEL_MANIFEST_TARGET)
    if set(targets.keys()) != expected_keys:
        missing = sorted(expected_keys - set(targets.keys()))
        extra = sorted(set(targets.keys()) - expected_keys)
        raise SystemExit(
            f"预期批次状态 targets 集合与 has_panel_manifest={has_manifest} 不一致"
            f"（缺少: {missing}, 多余: {extra}）"
        )
    for tname in sorted(expected_keys):
        entry = targets.get(tname)
        if not isinstance(entry, dict):
            raise SystemExit(f"预期批次状态 targets[{tname!r}] 必须是对象")
        size = entry.get("size")
        sha256 = entry.get("sha256")
        sha512 = entry.get("sha512")
        if not _is_strict_int(size) or size < 0:
            raise SystemExit(f"预期批次状态 targets[{tname!r}].size 无效: {size!r}")
        if not isinstance(sha256, str) or not _SHA256_LOWER_RE.fullmatch(sha256):
            raise SystemExit(f"预期批次状态 targets[{tname!r}].sha256 无效: {sha256!r}")
        if not isinstance(sha512, str) or not _SHA512_LOWER_RE.fullmatch(sha512):
            raise SystemExit(f"预期批次状态 targets[{tname!r}].sha512 无效: {sha512!r}")


def _check_expected_batch(expected_state, versions, downloaded, label):
    """核对线上返回的角色版本与已验证目标字节摘要是否精确匹配本次候选批次。"""
    if expected_state is None:
        return
    for role in ("root", "targets", "snapshot", "timestamp"):
        k = f"{role}_version"
        exp_v = expected_state[k]
        if versions.get(k) != exp_v:
            raise SystemExit(
                f"{label}: 线上 {k}={versions.get(k)} 与本次预期批次 {exp_v} 不符（Pages 可能仍返回旧批次）"
            )
    exp_targets = expected_state["targets"]
    for tname, exp_dig in exp_targets.items():
        if tname not in downloaded:
            raise SystemExit(f"{label}: 线上验证结果缺少预期目标 {tname}")
        raw = _read_regular_file(downloaded[tname][0], f"{label} {tname}")
        actual = _digest_info(raw)
        for field in ("size", "sha256", "sha512"):
            if actual[field] != exp_dig[field]:
                raise SystemExit(
                    f"{label}: 线上目标 {tname} 的 {field} 与本次预期批次不符（Pages 可能仍返回旧批次）"
                )


def _validate_prev_metadata_dir(prev_metadata_dir, prev_state):
    """决定是否运行旧缓存客户端；已有站点更新时强制将旧缓存与 fetched 基线绑定。

    - 未传 --prev-metadata-dir：仅运行新客户端（返回 False）。
    - prev_state.mode == 'bootstrap'：首次播种无历史缓存，跳过旧缓存客户端（返回 False）。
    - 其他情况（含 mode == 'fetched' 或显式传入 --prev-metadata-dir 验证升级）：
      强制要求缓存目录存在且包含全部 4 份合法角色元数据（root / timestamp / snapshot / targets）；
      当 prev_state 为 fetched 时，进一步逐一核对每份角色类型、版本号与原始字节摘要与基线完全一致，
      防止将候选批次或错误批次的缓存误作旧缓存通过验收（返回 True）。
    """
    if not prev_metadata_dir:
        return False
    if isinstance(prev_state, dict) and prev_state.get("mode") == "bootstrap":
        return False
    if os.path.islink(prev_metadata_dir) or not os.path.isdir(prev_metadata_dir):
        raise SystemExit(
            f"verify: 已有站点升级/续签验收缺少有效的旧客户端缓存目录 --prev-metadata-dir: {prev_metadata_dir}"
        )

    is_fetched = isinstance(prev_state, dict) and prev_state.get("mode") == "fetched"
    prev_meta = prev_state.get("metadata") if is_fetched else None
    if is_fetched and not isinstance(prev_meta, dict):
        raise SystemExit("verify: fetched 基线状态缺少 metadata 原始字节摘要，无法绑定旧客户端缓存")

    for role in ("root", "timestamp", "snapshot", "targets"):
        if role == "root":
            raw = _read_updater_cached_root(prev_metadata_dir, "旧缓存 root.json")
        else:
            raw = _read_regular_file(
                os.path.join(prev_metadata_dir, f"{role}.json"),
                f"旧缓存 {role}.json",
            )
        try:
            signed = parse_meta(raw)
        except Exception as e:
            raise SystemExit(f"verify: 旧缓存 {role}.json 解析失败: {e}")
        if not isinstance(signed, dict) or signed.get("_type") != role:
            raise SystemExit(
                f"verify: 旧缓存 {role}.json 角色类型无效（期望 {role!r}，收到 {signed.get('_type') if isinstance(signed, dict) else None!r}）"
            )
        ver = signed.get("version")
        if not _is_strict_int(ver) or ver < 1:
            raise SystemExit(f"verify: 旧缓存 {role}.json 版本号无效: {ver!r}")
        if is_fetched:
            exp_ver = prev_state.get(f"{role}_version")
            if not _is_strict_int(exp_ver) or exp_ver < 1:
                raise SystemExit(f"verify: fetched 基线缺少有效的 {role}_version: {exp_ver!r}")
            if ver != exp_ver:
                raise SystemExit(
                    f"verify: 旧缓存 {role}.json 版本 {ver} 与基线 {role}_version={exp_ver} 不符（禁止将候选或错误批次缓存当作旧缓存）"
                )
            _assert_digest_dict_matches(raw, prev_meta.get(role), f"旧缓存 {role}.json")
    return True


def cmd_verify(args):
    trusted = _read_regular_file(args.root, "trusted root")
    if args.panel_mode == "required":
        _require_control_dir(args.control_dir, "verify (--panel-mode required)")
    any_unchanged = (
        args.require_root_unchanged
        or args.require_targets_unchanged
        or args.require_snapshot_unchanged
    )
    any_baseline_constraint = (
        any_unchanged
        or args.require_targets_bump
        or args.require_snapshot_bump
        or bool(args.expected_prev_mode)
    )
    prev_state = None
    if args.prev_state:
        if not os.path.isfile(args.prev_state):
            raise SystemExit(f"缺少显式指定的基线状态文件 --prev-state: {args.prev_state}")
        try:
            with open(args.prev_state, encoding="utf-8") as f:
                prev_state = json.load(f)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise SystemExit(f"解析基线状态文件失败 ({args.prev_state}): {e}")
        _validate_explicit_prev_state(
            prev_state,
            expected_mode=args.expected_prev_mode,
            label="verify --prev-state",
        )
    elif any_baseline_constraint:
        raise SystemExit(
            "启用版本递增、未重签角色原样保留或 --expected-prev-mode 校验时，必须显式传入 --prev-state 基线状态文件"
        )

    _validate_unchanged_baseline_state(
        prev_state,
        require_root_unchanged=args.require_root_unchanged,
        require_targets_unchanged=args.require_targets_unchanged,
        require_snapshot_unchanged=args.require_snapshot_unchanged,
    )

    run_cached_client = _validate_prev_metadata_dir(args.prev_metadata_dir, prev_state)

    expected_state = None
    if args.expected_state:
        if not os.path.isfile(args.expected_state):
            raise SystemExit(f"缺少预期批次状态文件: {args.expected_state}")
        try:
            with open(args.expected_state, encoding="utf-8") as f:
                expected_state = json.load(f)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise SystemExit(f"解析预期批次状态文件失败: {e}")
        _validate_expected_state_schema(expected_state, panel_mode=args.panel_mode)

    need_manifest_target = args.panel_mode == "required" or bool(
        expected_state and expected_state.get("has_panel_manifest")
    )
    extra_targets = [PANEL_MANIFEST_TARGET] if need_manifest_target else []

    with tempfile.TemporaryDirectory() as td:
        fresh_meta = os.path.join(td, "fresh-meta")
        fresh_tgt = os.path.join(td, "fresh-tgt")
        os.makedirs(fresh_meta)
        os.makedirs(fresh_tgt)
        versions, downloaded = _run_updater_check(
            args.base_url,
            fresh_meta,
            fresh_tgt,
            bootstrap_bytes=trusted,
            extra_targets=extra_targets,
        )
        for name, (_path, length) in downloaded.items():
            print(f"verify (fresh): {name} 验签与下载通过（{length} 字节）")
        if prev_state:
            _check_version_monotonicity(
                prev_state,
                versions,
                require_targets_bump=args.require_targets_bump,
                require_snapshot_bump=args.require_snapshot_bump,
                require_root_unchanged=args.require_root_unchanged,
                require_targets_unchanged=args.require_targets_unchanged,
                require_snapshot_unchanged=args.require_snapshot_unchanged,
            )
            _assert_unchanged_verified_meta_dir(
                fresh_meta,
                prev_state,
                base_url=args.base_url,
                require_root_unchanged=args.require_root_unchanged,
                require_targets_unchanged=args.require_targets_unchanged,
                require_snapshot_unchanged=args.require_snapshot_unchanged,
                label="verify (fresh)",
            )
        _check_expected_batch(expected_state, versions, downloaded, "verify (fresh)")

        if run_cached_client:
            cached_meta = os.path.join(td, "cached-meta")
            cached_tgt = os.path.join(td, "cached-tgt")
            shutil.copytree(args.prev_metadata_dir, cached_meta)
            os.makedirs(cached_tgt)
            cached_vers, cached_dl = _run_updater_check(
                args.base_url,
                cached_meta,
                cached_tgt,
                bootstrap_bytes=None,
                extra_targets=extra_targets,
            )
            if prev_state:
                _check_version_monotonicity(
                    prev_state,
                    cached_vers,
                    require_targets_bump=args.require_targets_bump,
                    require_snapshot_bump=args.require_snapshot_bump,
                    require_root_unchanged=args.require_root_unchanged,
                    require_targets_unchanged=args.require_targets_unchanged,
                    require_snapshot_unchanged=args.require_snapshot_unchanged,
                )
                _assert_unchanged_verified_meta_dir(
                    cached_meta,
                    prev_state,
                    base_url=args.base_url,
                    require_root_unchanged=args.require_root_unchanged,
                    require_targets_unchanged=args.require_targets_unchanged,
                    require_snapshot_unchanged=args.require_snapshot_unchanged,
                    label="verify (cached client)",
                )
            _check_expected_batch(expected_state, cached_vers, cached_dl, "verify (cached client)")
            for name, (_path, length) in cached_dl.items():
                print(f"verify (cached client): {name} 验签与增量升级通过（{length} 字节）")

        if args.panel_mode == "required":
            live_cat_bytes = _read_regular_file(downloaded["catalog.json"][0], "catalog.json")
            live_rev_bytes = _read_regular_file(downloaded["revocations.json"][0], "revocations.json")
            live_manifest_bytes = _read_regular_file(
                downloaded[PANEL_MANIFEST_TARGET][0], PANEL_MANIFEST_TARGET
            )
            entries, _by_path = _parse_and_validate_panel_manifest(live_manifest_bytes)
            live_panel_dir = os.path.join(td, "live-panel")
            os.makedirs(live_panel_dir)
            base = args.base_url.rstrip("/")
            for entry in entries:
                rel = entry["path"]
                st, raw = http_get(f"{base}/{rel}")
                if st != 200:
                    raise SystemExit(f"verify (panel): 线上缺少或无法获取 {rel}（HTTP {st}）")
                dest = _safe_join_under(
                    live_panel_dir, rel, label=f"线上文件 {rel}", allow_missing=True
                )
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(raw)
            _verify_panel_with_manifest(
                live_panel_dir,
                manifest_bytes=live_manifest_bytes,
                signed_catalog_bytes=live_cat_bytes,
                signed_revocations_bytes=live_rev_bytes,
                control_dir=args.control_dir,
                require_nojekyll=False,
            )
            # 核对兼容 panel.json 引用的全部 targets/icons/<sha256>.png 别名在线可达且与 TUF 签名图标字节一致
            live_legacy_bytes = _read_regular_file(
                _safe_join_under(live_panel_dir, LEGACY_PANEL_FILE, label="线上 panel.json"),
                "panel.json",
            )
            legacy_aliases = _extract_legacy_panel_icons(live_legacy_bytes, label="线上 panel.json")
            for alias_rel, tname in sorted(legacy_aliases.items()):
                if tname not in downloaded:
                    raise SystemExit(
                        f"verify (panel): 线上 panel.json 图标别名 {alias_rel} 缺少对应的签名图标目标 {tname}"
                    )
                signed_icon_raw = _read_regular_file(downloaded[tname][0], tname)
                st_a, alias_raw = http_get(f"{base}/{alias_rel}")
                if st_a != 200:
                    raise SystemExit(
                        f"verify (panel): 线上缺少兼容图标别名 {alias_rel}（HTTP {st_a}）"
                    )
                if alias_raw != signed_icon_raw:
                    raise SystemExit(
                        f"verify (panel): 线上兼容图标别名 {alias_rel} 与签名图标目标 {tname} 字节不一致"
                    )
            print(
                f"verify (panel): 线上完整面板与签名清单全部 {len(entries)} 个文件"
                f"（及 {len(legacy_aliases)} 个兼容图标别名）核对通过"
            )

        if args.dump_catalog:
            cat_path = downloaded["catalog.json"][0]
            parent = os.path.dirname(os.path.abspath(args.dump_catalog))
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.copy2(cat_path, args.dump_catalog)
    print("verify: 线上验签探测通过")
    return 0


def main():
    p = argparse.ArgumentParser(description="TUF 发布/续签辅助")
    sub = p.add_subparsers(dest="cmd", required=True)

    q = sub.add_parser("fetch")
    q.add_argument("--base-url", required=True)
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--bootstrap-root")
    q.add_argument("--trusted-root")
    q.add_argument("--allow-expired-recovery", action="store_true")
    q.add_argument("--state-out")
    q.add_argument("--client-cache-dir")
    q.set_defaults(fn=cmd_fetch)

    q = sub.add_parser("verify-assets")
    q.add_argument("--registry-dir", default="registry/plugins")
    q.add_argument("--cache-dir")
    q.set_defaults(fn=cmd_verify_assets)

    q = sub.add_parser("flip-approved")
    q.add_argument("--registry-dir", default="registry/plugins")
    q.add_argument("--verified-catalog")
    q.set_defaults(fn=cmd_flip_approved)

    q = sub.add_parser("build-panel-manifest")
    q.add_argument("--panel-dir", required=True)
    q.add_argument("--catalog", required=True)
    q.add_argument("--revocations", required=True)
    q.add_argument("--legacy-panel")
    q.add_argument("--control-dir", required=True)
    q.add_argument("--out", required=True)
    q.set_defaults(fn=cmd_build_panel_manifest)

    q = sub.add_parser("check-publish")
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--prev-state", required=True)
    q.add_argument("--expected-prev-mode", choices=("bootstrap", "fetched"))
    q.add_argument("--require-targets-bump", action="store_true")
    q.add_argument("--require-snapshot-bump", action="store_true")
    q.add_argument("--require-root-unchanged", action="store_true")
    q.add_argument("--require-targets-unchanged", action="store_true")
    q.add_argument("--require-snapshot-unchanged", action="store_true")
    q.add_argument("--catalog")
    q.add_argument("--revocations")
    q.add_argument("--panel-dir")
    q.add_argument("--legacy-panel")
    q.add_argument("--control-dir")
    q.add_argument("--require-nojekyll", action="store_true")
    q.add_argument("--trusted-root")
    q.add_argument("--expected-out")
    q.set_defaults(fn=cmd_check_publish)

    q = sub.add_parser("preserve-panel")
    q.add_argument("--base-url", required=True)
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--out", required=True)
    q.add_argument("--state-out", required=True)
    q.add_argument("--trusted-root")
    q.add_argument("--allow-expired-recovery", action="store_true")
    q.add_argument("--control-dir")
    q.set_defaults(fn=cmd_preserve_panel)

    q = sub.add_parser("expiry")
    q.add_argument("--base-url", required=True)
    q.set_defaults(fn=cmd_expiry)

    q = sub.add_parser("assemble")
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--dist", default="dist")
    q.add_argument("--panel-dir")
    q.add_argument("--control-dir")
    q.set_defaults(fn=cmd_assemble)

    q = sub.add_parser("verify")
    q.add_argument("--base-url", required=True)
    q.add_argument("--root", required=True)
    q.add_argument("--prev-metadata-dir")
    q.add_argument("--prev-state")
    q.add_argument("--expected-prev-mode", choices=("bootstrap", "fetched"))
    q.add_argument("--expected-state")
    q.add_argument("--require-targets-bump", action="store_true")
    q.add_argument("--require-snapshot-bump", action="store_true")
    q.add_argument("--require-root-unchanged", action="store_true")
    q.add_argument("--require-targets-unchanged", action="store_true")
    q.add_argument("--require-snapshot-unchanged", action="store_true")
    q.add_argument("--panel-mode", choices=("none", "required"), default="none")
    q.add_argument("--control-dir")
    q.add_argument("--dump-catalog")
    q.set_defaults(fn=cmd_verify)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
