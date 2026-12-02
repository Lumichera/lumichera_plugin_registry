#!/usr/bin/env python3
"""从已批准登记生成签名目录的目标文件与面板数据。

输入：registry/plugins/*.yaml（只取 approved=true 的版本）
输出（dist/ 即 Pages 站点根，TUF 目标布局见总修订计划 §2.2）：
  dist/targets/catalog.json      逻辑目标：已批准目录
  dist/targets/revocations.json  逻辑目标：撤销清单
  dist/targets/icons/            图标目标（由验包步骤提取后放入，按内容摘要命名）
  dist/panel.json                静态只读面板数据（与同一次发布一致）

目录记录（总修订计划 §2）：插件 ID、版本、渠道（stable/prerelease）、
commit SHA、Release ID、Asset ID，以及每个制品的下载地址、平台
（os/arch）、宿主兼容范围（min/max_service_version）、大小和 SHA-256。
未审批版本永不进产物。启用 consistent snapshots 后，带摘要的
目标文件名由签名步骤的 TUF 工具生成，本脚本只产逻辑目标。
"""
import glob
import json
import os

try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML 未安装：pip install pyyaml")

REGISTRY_DIR = "registry/plugins"
OUT_DIR = "dist"
TARGETS_DIR = os.path.join(OUT_DIR, "targets")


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
    for path in sorted(glob.glob(os.path.join(REGISTRY_DIR, "*.yaml"))):
        if os.path.basename(path).startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        for rule in data.get("revocations") or []:
            rules.append({"plugin_id": data.get("plugin_id"), **rule})
        releases.extend(data.get("revocation_releases") or [])
    return rules, releases


def main():
    plugins = load_registrations()
    rules, releases = load_revocations()
    catalog_revision, revocations_revision = load_revisions()
    os.makedirs(TARGETS_DIR, exist_ok=True)
    os.makedirs(os.path.join(TARGETS_DIR, "icons"), exist_ok=True)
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
        json.dump({"plugins": [
            {"plugin_id": p["plugin_id"], "repo": p["repo"],
             "versions": [v["version"] for v in p["versions"]],
             "revoked_rules": sum(1 for r in rules
                                  if r["plugin_id"] == p["plugin_id"])}
            for p in plugins]}, f, ensure_ascii=False, indent=2)
    n = sum(len(p["versions"]) for p in plugins)
    print(f"生成目录：{len(plugins)} 个插件，{n} 个已批准版本，"
          f"{len(rules)} 条撤销规则 -> {OUT_DIR}/")


if __name__ == "__main__":
    main()
