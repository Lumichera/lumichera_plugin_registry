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
            "versions": versions,
        })
    return plugins


def load_revocations():
    revocations = []
    for path in sorted(glob.glob(os.path.join(REGISTRY_DIR, "*.yaml"))):
        if os.path.basename(path).startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        for rule in data.get("revocations") or []:
            revocations.append({"plugin_id": data.get("plugin_id"), **rule})
    return revocations


def main():
    plugins = load_registrations()
    revocations = load_revocations()
    os.makedirs(TARGETS_DIR, exist_ok=True)
    os.makedirs(os.path.join(TARGETS_DIR, "icons"), exist_ok=True)
    with open(os.path.join(TARGETS_DIR, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"format": "lumichera-registry-catalog/1",
                   "plugins": plugins}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(TARGETS_DIR, "revocations.json"), "w", encoding="utf-8") as f:
        json.dump({"format": "lumichera-registry-revocations/1",
                   "revocations": revocations}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "panel.json"), "w", encoding="utf-8") as f:
        json.dump({"plugins": [
            {"plugin_id": p["plugin_id"], "repo": p["repo"],
             "versions": [v["version"] for v in p["versions"]],
             "revoked_rules": sum(1 for r in revocations
                                  if r["plugin_id"] == p["plugin_id"])}
            for p in plugins]}, f, ensure_ascii=False, indent=2)
    n = sum(len(p["versions"]) for p in plugins)
    print(f"生成目录：{len(plugins)} 个插件，{n} 个已批准版本，"
          f"{len(revocations)} 条撤销规则 -> {OUT_DIR}/")


if __name__ == "__main__":
    main()
