#!/usr/bin/env python3
"""从已批准登记生成签名目录的目标文件与面板数据。

输入：registry/plugins/*.yaml（只取 approved=true 的版本）
输出（默认 dist/ 即 Pages 站点根，TUF 目标布局见总修订计划 §2.2）：
  dist/targets/catalog.json      逻辑目标：已批准目录（命中合规图标时写入
                                 plugin.icon = {"path": "icons/<sha256>.png",
                                 "sha256": "<sha256>"}；无合规图标时省略）
  dist/targets/revocations.json  逻辑目标：撤销清单
  dist/targets/icons/            图标目标：从已批准版本的已复核 ZIP 提取图标，
                                 按图标字节 SHA-256 归一化命名为
                                 targets/icons/<sha256>.png；提取前先核对 ZIP
                                 与登记的大小/SHA-256 一致，再按官方静态图标
                                 规范校验（PNG、<=1 MiB、IHDR 合法、宽高
                                 1..1024）。正式发布通过 --verified-assets-dir
                                 与 --no-download 复用 verify-assets 已复核 ZIP，
                                 避免重复下载导致目录抖动。
  dist/panel.json                兼容旧版静态只读面板摘要（每个插件条目带
                                 targets/icons/<sha256>.png，无图标时省略）

目录记录（总修订计划 §2）：插件 ID、版本、渠道（stable/prerelease）、
commit SHA、Release ID、Asset ID，以及每个制品的下载地址、平台
（os/arch）、宿主兼容范围（min/max_service_version）、大小和 SHA-256。
type=="Storage" 的已批准版本还输出版本级 storage_type、
storage_protocol_version 与对象形态 transport（缺少必填字段直接失败）；
type=="MediaProcessing" 的已批准版本改为输出版本级 media_protocol_version
与对象形态 transport（该目录字段形态为本仓库先行约定，需与宿主商店及
控制仓库的目录解析保持一致）；其余版本不输出这些字段。
未审批版本永不进产物。启用 consistent snapshots 后，带摘要的
目标文件名由签名步骤的 TUF 工具生成，本脚本只产逻辑目标。
"""
import argparse
import glob
import hashlib
import io
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
import zipfile

try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML 未安装：pip install pyyaml")

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import registry_rules as rules
from registry_rules import registry_icon_problem

REGISTRY_DIR = "registry/plugins"
REVISION_FILE = os.path.join("registry", "revision.yaml")
OUT_DIR = "dist"
DOWNLOAD_TIMEOUT = 180

_SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z",
    re.ASCII,
)


def _unsafe_component(name):
    if name is None:
        return True
    s = str(name)
    return not s or s in (".", "..") or "/" in s or "\\" in s or os.path.isabs(s)


def _version_sort_key(version_entry):
    """可复现的版本排序键：稳定版优先于预发布版，按 SemVer 升序（调用方 reverse=True）。"""
    ver_str = str(version_entry.get("version") or "")
    channel = version_entry.get("channel")
    is_stable = 1 if channel == "stable" else 0
    m = _SEMVER_RE.fullmatch(ver_str)
    if not m:
        return (is_stable, 0, (0, 0, 0), 0, (), ver_str)
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = m.group(4)
    if pre is None:
        return (is_stable, 1, (major, minor, patch), 1, (), ver_str)
    pre_parts = []
    for ident in pre.split("."):
        if ident.isdigit():
            pre_parts.append((0, int(ident), ""))
        else:
            pre_parts.append((1, 0, ident))
    return (is_stable, 1, (major, minor, patch), 0, tuple(pre_parts), ver_str)


def _load_artifact_zip_bytes(
    plugin_id, version_str, asset, *, verified_assets_dir=None, no_download=False
):
    """按配置从本地已复核缓存或远程地址读取制品 ZIP 字节并核对大小与 SHA-256。"""
    fname = asset.get("file")
    exp_size = asset.get("size")
    exp_sha = asset.get("sha256")
    blob = None

    if verified_assets_dir:
        if (
            _unsafe_component(plugin_id)
            or _unsafe_component(version_str)
            or _unsafe_component(fname)
        ):
            raise SystemExit(
                f"build_catalog: 非法缓存路径组件 ({plugin_id!r}, {version_str!r}, {fname!r})"
            )
        cached_path = os.path.join(verified_assets_dir, plugin_id, version_str, fname)
        if os.path.islink(cached_path):
            raise SystemExit(f"build_catalog: 拒绝读取符号链接缓存制品 {cached_path}")
        if os.path.isfile(cached_path):
            with open(cached_path, "rb") as f:
                blob = f.read()
        elif no_download:
            raise SystemExit(
                f"build_catalog: 已复核制品缓存缺少 {plugin_id} {version_str} {fname} ({cached_path})"
            )

    if blob is None:
        if no_download:
            print(f"WARN {plugin_id} {version_str}：离线模式未提供本地制品，跳过图标")
            return None
        url = asset.get("download_url")
        if not url:
            print(f"WARN {plugin_id} {version_str}：制品 {fname} 无 download_url，跳过图标")
            return None
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "lumichera-registry-catalog/1.0"}
            )
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
                blob = resp.read()
        except (urllib.error.HTTPError, urllib.error.URLError, OSError) as e:
            print(f"WARN {plugin_id} {version_str}：图标下载失败 ({url} -> {e})，跳过图标")
            return None

    size_ok = exp_size is None or len(blob) == exp_size
    sha_ok = not exp_sha or hashlib.sha256(blob).hexdigest() == exp_sha
    if not size_ok or not sha_ok:
        if verified_assets_dir and no_download:
            raise SystemExit(
                f"build_catalog: 已复核制品 {plugin_id} {version_str} {fname} 与登记的大小/SHA-256 不符"
            )
        print(
            f"WARN {plugin_id} {version_str}：制品 {fname} 与登记的大小/SHA-256 不符，跳过图标"
        )
        return None
    return blob


def extract_icon(
    plugin_id, version, icons_dir, *, verified_assets_dir=None, no_download=False
):
    """从某已批准版本的 ZIP 里可复现地提取合规 PNG 图标。

    返回 dict: {"path": "icons/<sha256>.png", "sha256": "<sha256>",
    "legacy_path": "targets/icons/<sha256>.png"}；无合规图标返回 None。
    """
    version_str = str(version.get("version") or "")
    assets = list(version.get("artifacts") or [])
    if not assets:
        print(f"WARN {plugin_id} {version_str}：无制品，跳过图标")
        return None

    # 按文件名/摘要/平台稳定排序，避免列表顺序抖动影响图标选取
    ordered_assets = sorted(
        assets,
        key=lambda a: (
            str(a.get("file") or ""),
            str(a.get("sha256") or ""),
            str(a.get("os") or ""),
            str(a.get("arch") or ""),
        ),
    )

    for asset in ordered_assets:
        blob = _load_artifact_zip_bytes(
            plugin_id,
            version_str,
            asset,
            verified_assets_dir=verified_assets_dir,
            no_download=no_download,
        )
        if blob is None:
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                names = zf.namelist()
                if "manifest.json" not in names:
                    print(f"WARN {plugin_id} {version_str}：ZIP 内无 manifest.json，跳过图标")
                    continue
                manifest = json.loads(zf.read("manifest.json").decode("utf-8-sig"))
                icon_name = manifest.get("icon") or "icon.png"
                if icon_name not in names:
                    print(
                        f"WARN {plugin_id} {version_str}：图标 {icon_name!r} 不在 ZIP 内，跳过图标"
                    )
                    continue
                icon_bytes = zf.read(icon_name)
        except (zipfile.BadZipFile, UnicodeDecodeError, ValueError, KeyError) as e:
            print(f"WARN {plugin_id} {version_str}：读取图标失败 ({e})，跳过图标")
            continue

        problem = registry_icon_problem(icon_name, icon_bytes)
        if problem:
            print(f"WARN {plugin_id} {version_str}：{problem}，跳过图标")
            continue

        digest = hashlib.sha256(icon_bytes).hexdigest()
        fname = f"{digest}.png"
        dest = os.path.join(icons_dir, fname)
        if not os.path.exists(dest):
            with open(dest, "wb") as f:
                f.write(icon_bytes)
        return {
            "path": f"icons/{fname}",
            "sha256": digest,
            "legacy_path": f"targets/icons/{fname}",
        }
    return None


def load_registrations(registry_dir=REGISTRY_DIR):
    plugins = []
    for path in sorted(glob.glob(os.path.join(registry_dir, "*.yaml"))):
        if os.path.basename(path).startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        reg_type = data.get("type")
        versions = []
        for v in data.get("versions") or []:
            if not v.get("approved"):
                continue
            version_entry = {
                "version": v.get("version"),
                "channel": "prerelease" if v.get("prerelease") else "stable",
                "mode": v.get("mode"),
                "tag": v.get("tag"),
                "commit_sha": v.get("commit_sha"),
                "release_id": v.get("release_id"),
            }
            if reg_type in rules.MANAGED_TYPES:
                try:
                    if reg_type == "Storage":
                        version_entry["storage_type"] = rules.normalize_storage_type(
                            v.get("storage_type")
                        )
                        version_entry["storage_protocol_version"] = (
                            rules.normalize_storage_protocol_version(
                                v.get("storage_protocol_version")
                            )
                        )
                    else:
                        version_entry["media_protocol_version"] = (
                            rules.normalize_media_protocol_version(
                                v.get("media_protocol_version")
                            )
                        )
                    version_entry["transport"] = rules.normalize_transport(
                        v.get("transport")
                    )
                except ValueError as e:
                    raise SystemExit(
                        f"build_catalog: {path} 版本 {v.get('version')!r} "
                        f"{reg_type} 元数据无效：{e}"
                    ) from e
            version_entry["artifacts"] = [{
                "file": a.get("file"),
                "asset_id": a.get("asset_id"),
                "download_url": a.get("download_url"),
                "os": a.get("os"),
                "arch": a.get("arch"),
                "min_service_version": a.get("min_service_version") or None,
                "max_service_version": a.get("max_service_version") or None,
                "size": a.get("size"),
                "sha256": a.get("sha256"),
            } for a in v.get("assets") or []]
            versions.append(version_entry)
        entry = {
            "plugin_id": data.get("plugin_id"),
            "repo": data.get("repo"),
            "schema_version": data.get("schema_version"),
            "type": data.get("type"),
            "name": data.get("name"),
            "versions": versions,
        }
        for meta_key in ("description", "author", "homepage"):
            meta_val = data.get(meta_key)
            if isinstance(meta_val, str) and meta_val.strip():
                entry[meta_key] = meta_val.strip()
        plugins.append(entry)
    return plugins


def load_revisions(revision_file=REVISION_FILE):
    """目录/撤销的 revision 来源：registry/revision.yaml。

    revision 每次发布「已审批目录变更」时递增：改登记并准备发布的
    同一个 PR 里把对应数字 +1。首次符合服务端契约的发布为 1。
    文件缺失时默认 1（仅供本地试生成，正式发布必须带此文件）。
    """
    if os.path.exists(revision_file):
        with open(revision_file, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return int(data.get("catalog_revision") or 1), int(data.get("revocations_revision") or 1)
    return 1, 1


def load_revocations(registry_dir=REGISTRY_DIR):
    """返回 (rules, releases)：rules 为仍生效的撤销规则；releases 为明确
    解除的规则 ID（登记文件顶层可选字段 revocation_releases，缺省为空）。
    普通刷新或省略规则不会自动解除已生效规则，解除必须显式列入 releases。"""
    rules = []
    releases = []
    seen_releases = set()
    for path in sorted(glob.glob(os.path.join(registry_dir, "*.yaml"))):
        if os.path.basename(path).startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        for rule in data.get("revocations") or []:
            if isinstance(rule, dict) and "lifts" in rule:
                raise SystemExit(
                    f"{path}: 撤销规则不支持 lifts 字段，请改用顶层 revocation_releases 列表"
                )
            rules.append({"plugin_id": data.get("plugin_id"), **rule})
        for rid in data.get("revocation_releases") or []:
            if rid not in seen_releases:
                seen_releases.add(rid)
                releases.append(rid)
    return rules, releases


def build_catalog(
    *,
    registry_dir=REGISTRY_DIR,
    revision_file=REVISION_FILE,
    out_dir=OUT_DIR,
    verified_assets_dir=None,
    no_download=False,
):
    plugins = load_registrations(registry_dir)
    rules, releases = load_revocations(registry_dir)
    catalog_revision, revocations_revision = load_revisions(revision_file)
    targets_dir = os.path.join(out_dir, "targets")
    icons_dir = os.path.join(targets_dir, "icons")
    os.makedirs(targets_dir, exist_ok=True)
    shutil.rmtree(icons_dir, ignore_errors=True)
    os.makedirs(icons_dir, exist_ok=True)

    panel_plugins = []
    for p in plugins:
        icon_info = None
        ordered_versions = sorted(p["versions"], key=_version_sort_key, reverse=True)
        for v in ordered_versions:
            icon_info = extract_icon(
                p["plugin_id"],
                v,
                icons_dir,
                verified_assets_dir=verified_assets_dir,
                no_download=no_download,
            )
            if icon_info:
                break
        if icon_info:
            p["icon"] = {
                "path": icon_info["path"],
                "sha256": icon_info["sha256"],
            }
        entry = {
            "plugin_id": p["plugin_id"],
            "repo": p["repo"],
            "versions": [v["version"] for v in p["versions"]],
            "revoked_rules": sum(1 for r in rules if r["plugin_id"] == p["plugin_id"]),
        }
        if icon_info:
            entry["icon"] = icon_info["legacy_path"]
        panel_plugins.append(entry)

    with open(os.path.join(targets_dir, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "format": "lumichera-registry-catalog/1",
                "schema_version": 1,
                "revision": catalog_revision,
                "plugins": plugins,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    with open(os.path.join(targets_dir, "revocations.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "format": "lumichera-registry-revocations/1",
                "schema_version": 1,
                "revision": revocations_revision,
                "rules": rules,
                "releases": releases,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    with open(os.path.join(out_dir, "panel.json"), "w", encoding="utf-8") as f:
        json.dump({"plugins": panel_plugins}, f, ensure_ascii=False, indent=2)
    n = sum(len(p["versions"]) for p in plugins)
    print(
        f"生成目录：{len(plugins)} 个插件，{n} 个已批准版本，"
        f"{len(rules)} 条撤销规则 -> {out_dir}/"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="从已批准登记生成签名目录目标与兼容面板摘要")
    parser.add_argument("--registry-dir", default=REGISTRY_DIR)
    parser.add_argument("--revision-file", default=REVISION_FILE)
    parser.add_argument("--out-dir", default=OUT_DIR)
    parser.add_argument(
        "--verified-assets-dir",
        default=None,
        help="复用 verify-assets --cache-dir 已复核 ZIP 的目录（避免重复下载）",
    )
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="禁止联网下载 ZIP（配合 --verified-assets-dir 时缺缓存或摘要不符直接失败）",
    )
    args = parser.parse_args(argv)
    build_catalog(
        registry_dir=args.registry_dir,
        revision_file=args.revision_file,
        out_dir=args.out_dir,
        verified_assets_dir=args.verified_assets_dir,
        no_download=args.no_download,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
