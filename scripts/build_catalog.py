#!/usr/bin/env python3
"""从已批准登记生成签名目录的目标文件与面板数据。

输入：registry/plugins/*.yaml（只取 approved=true 的版本）
输出（dist/ 即 Pages 站点根，TUF 目标布局见总修订计划 §2.2）：
  dist/targets/catalog.json      逻辑目标：已批准目录
  dist/targets/revocations.json  逻辑目标：撤销清单
  dist/targets/icons/            图标目标：本脚本从已批准版本的 ZIP
                                 里提取图标，按图标字节的 SHA-256 内容
                                 命名（targets/icons/<sha256>.<ext>）；
                                 提取前先核对下载的 ZIP 与登记的大小/
                                 SHA-256 一致，不一致则跳过该图标；
                                 图标本身还须通过官方静态图标规范
                                 （PNG、<=1 MiB、IHDR 合法、宽高
                                 <=1024，与控制侧同一套规则），不达标
                                 只警告并跳过；
                                 下载失败或包内无图标时只警告、跳过该
                                 版本的图标，目录照常生成（离线也可构建）
  dist/panel.json                静态只读面板数据（与同一次发布一致；
                                 每个插件条目带其最新已批准版本的 icon
                                 字段，无图标时省略该字段）

目录记录（总修订计划 §2）：插件 ID、版本、渠道（stable/prerelease）、
commit SHA、Release ID、Asset ID，以及每个制品的下载地址、平台
（os/arch）、宿主兼容范围（min/max_service_version）、大小和 SHA-256。
未审批版本永不进产物。启用 consistent snapshots 后，带摘要的
目标文件名由签名步骤的 TUF 工具生成，本脚本只产逻辑目标。
"""
import glob
import hashlib
import io
import json
import os
import struct
import urllib.error
import urllib.request
import zipfile
import zlib

try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML 未安装：pip install pyyaml")

REGISTRY_DIR = "registry/plugins"
OUT_DIR = "dist"
TARGETS_DIR = os.path.join(OUT_DIR, "targets")
ICONS_DIR = os.path.join(TARGETS_DIR, "icons")
DOWNLOAD_TIMEOUT = 180

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ICON_MAX_BYTES = 1024 * 1024
ICON_MAX_DIM = 1024


def registry_icon_problem(icon_name, data):
    """官方静态目录图标规范（与控制侧 validate_registry_png_icon 同
    一套规则）：扩展名须为 png、字节须为合法 PNG（签名 + IHDR 块
    CRC32 正确）、体积 <= 1 MiB、宽高在 1..1024 之间。合格返回
    None，否则返回问题描述。控制侧验包对不合格图标只给资格警告，
    目录发布不能因此把未达标的图标（包括缺省回退的 icon.png）
    直接发出去，故在本脚本提取时按同一标准把关。"""
    if os.path.splitext(icon_name)[1].lower() != ".png":
        return "图标不是 .png 文件"
    if len(data) > ICON_MAX_BYTES:
        return "图标超过 1 MiB"
    if len(data) < 33 or not data.startswith(_PNG_SIGNATURE):
        return "图标不是合法 PNG（文件头损坏）"
    chunk_len = struct.unpack(">I", data[8:12])[0]
    chunk_type = data[12:16]
    if chunk_len != 13 or chunk_type != b"IHDR":
        return "图标 PNG 缺少有效的 IHDR 块"
    ihdr_body = data[16:29]
    expected_crc = struct.unpack(">I", data[29:33])[0]
    if zlib.crc32(chunk_type + ihdr_body) & 0xFFFFFFFF != expected_crc:
        return "图标 PNG 的 IHDR 块 CRC32 校验失败"
    width, height = struct.unpack(">II", ihdr_body[:8])
    if width <= 0 or height <= 0 or width > ICON_MAX_DIM or height > ICON_MAX_DIM:
        return f"图标尺寸 {width}x{height} 不在 1..{ICON_MAX_DIM} 范围内"
    return None


def extract_icon(plugin_id, version, icons_dir):
    """从某已批准版本的 ZIP 里提取图标，返回 panel.json 用的相对路径。

    图标文件名取包内 manifest 的 icon 字段，缺省时退回 ZIP 根部的
    icon.png。文件按图标字节的 SHA-256 内容命名：
    targets/icons/<sha256>.<ext>（已存在则复用）。下载失败、ZIP 打不开、
    无 manifest 或无图标时只打印警告并返回 None——图标缺失绝不能让
    目录构建失败（离线构建也必须能产出目录）。
    """
    assets = version.get("artifacts") or []
    if not assets:
        print(f"WARN {plugin_id} {version.get('version')}：无制品，跳过图标")
        return None
    url = assets[0].get("download_url")
    if not url:
        print(f"WARN {plugin_id} {version.get('version')}：制品无 download_url，"
              f"跳过图标")
        return None
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "lumichera-registry-catalog/1.0"})
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
            blob = resp.read()
    except (urllib.error.HTTPError, urllib.error.URLError, OSError) as e:
        print(f"WARN {plugin_id} {version.get('version')}：图标下载失败 "
              f"({url} -> {e})，跳过图标")
        return None
    # 图标要随目录一起签名发布，必须先核对这份下载与已批准制品是
    # 同一个文件（大小 + SHA-256 与登记一致）；不一致说明 Release
    # 附件已被替换，宁可无图标也不能把未核对的字节发出去。
    exp_size = assets[0].get("size")
    exp_sha = assets[0].get("sha256")
    if (exp_size is not None and len(blob) != exp_size) or \
            (exp_sha and hashlib.sha256(blob).hexdigest() != exp_sha):
        print(f"WARN {plugin_id} {version.get('version')}：图标下载与登记的"
              f"大小/SHA-256 不符，跳过图标")
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            names = zf.namelist()
            if "manifest.json" not in names:
                print(f"WARN {plugin_id} {version.get('version')}：ZIP 内无 "
                      f"manifest.json，跳过图标")
                return None
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            icon_name = manifest.get("icon") or "icon.png"
            if icon_name not in names:
                print(f"WARN {plugin_id} {version.get('version')}：图标 "
                      f"{icon_name!r} 不在 ZIP 内，跳过图标")
                return None
            icon_bytes = zf.read(icon_name)
    except (zipfile.BadZipFile, ValueError, KeyError) as e:
        print(f"WARN {plugin_id} {version.get('version')}：读取图标失败 "
              f"({e})，跳过图标")
        return None
    problem = registry_icon_problem(icon_name, icon_bytes)
    if problem:
        print(f"WARN {plugin_id} {version.get('version')}：{problem}，跳过图标")
        return None
    ext = os.path.splitext(icon_name)[1].lstrip(".") or "png"
    digest = hashlib.sha256(icon_bytes).hexdigest()
    fname = f"{digest}.{ext}"
    dest = os.path.join(icons_dir, fname)
    if not os.path.exists(dest):
        with open(dest, "wb") as f:
            f.write(icon_bytes)
    return f"targets/icons/{fname}"


def load_registrations():
    plugins = []
    for path in sorted(glob.glob(os.path.join(REGISTRY_DIR, "*.yaml"))):
        if os.path.basename(path).startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        versions = []
        for v in data.get("versions") or []:
            if not v.get("approved"):
                continue
            versions.append({
                "version": v.get("version"),
                "channel": "prerelease" if v.get("prerelease") else "stable",
                "mode": v.get("mode"),
                "tag": v.get("tag"),
                "commit_sha": v.get("commit_sha"),
                "release_id": v.get("release_id"),
                "artifacts": [{
                    "file": a.get("file"),
                    "asset_id": a.get("asset_id"),
                    "download_url": a.get("download_url"),
                    "os": a.get("os"),
                    "arch": a.get("arch"),
                    "min_service_version": a.get("min_service_version") or None,
                    "max_service_version": a.get("max_service_version") or None,
                    "size": a.get("size"),
                    "sha256": a.get("sha256"),
                } for a in v.get("assets") or []],
            })
        plugins.append({
            "plugin_id": data.get("plugin_id"),
            "repo": data.get("repo"),
            "schema_version": data.get("schema_version"),
            "type": data.get("type"),
            "name": data.get("name"),
            "versions": versions,
        })
    return plugins


def load_revisions():
    """目录/撤销的 revision 来源：registry/revision.yaml。

    revision 每次发布「已审批目录变更」时递增：改登记并准备发布的
    同一个 PR 里把对应数字 +1。首次符合服务端契约的发布为 1。
    文件缺失时默认 1（仅供本地试生成，正式发布必须带此文件）。
    """
    path = os.path.join("registry", "revision.yaml")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return int(data.get("catalog_revision") or 1), int(data.get("revocations_revision") or 1)
    return 1, 1


def load_revocations():
    """返回 (rules, releases)：rules 为仍生效的撤销规则；releases 为明确
    解除的规则 ID（登记文件顶层可选字段 revocation_releases，缺省为空）。
    普通刷新或省略规则不会自动解除已生效规则，解除必须显式列入 releases。"""
    rules = []
    releases = []
    seen_releases = set()
    for path in sorted(glob.glob(os.path.join(REGISTRY_DIR, "*.yaml"))):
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


def main():
    plugins = load_registrations()
    rules, releases = load_revocations()
    catalog_revision, revocations_revision = load_revisions()
    os.makedirs(TARGETS_DIR, exist_ok=True)
    os.makedirs(ICONS_DIR, exist_ok=True)
    # 每个插件取最新已批准版本的图标（版本按登记顺序，最后一个最新）。
    panel_plugins = []
    for p in plugins:
        icon = None
        for v in reversed(p["versions"]):
            icon = extract_icon(p["plugin_id"], v, ICONS_DIR)
            if icon:
                break
        entry = {"plugin_id": p["plugin_id"], "repo": p["repo"],
                 "versions": [v["version"] for v in p["versions"]],
                 "revoked_rules": sum(1 for r in rules
                                      if r["plugin_id"] == p["plugin_id"])}
        if icon:
            entry["icon"] = icon
        panel_plugins.append(entry)
    with open(os.path.join(TARGETS_DIR, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"format": "lumichera-registry-catalog/1",
                   "schema_version": 1,
                   "revision": catalog_revision,
                   "plugins": plugins}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(TARGETS_DIR, "revocations.json"), "w", encoding="utf-8") as f:
        json.dump({"format": "lumichera-registry-revocations/1",
                   "schema_version": 1,
                   "revision": revocations_revision,
                   "rules": rules,
                   "releases": releases}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "panel.json"), "w", encoding="utf-8") as f:
        json.dump({"plugins": panel_plugins}, f, ensure_ascii=False, indent=2)
    n = sum(len(p["versions"]) for p in plugins)
    print(f"生成目录：{len(plugins)} 个插件，{n} 个已批准版本，"
          f"{len(rules)} 条撤销规则 -> {OUT_DIR}/")


if __name__ == "__main__":
    main()
