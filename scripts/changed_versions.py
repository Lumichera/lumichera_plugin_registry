#!/usr/bin/env python3
"""列出相对基线新增或变化的版本（供 validate.yml 限定下载与验包作用域）。

用法：
  python3 scripts/changed_versions.py <登记文件.yaml>... --base-ref <git 引用>

输出（每行一条，制表符分隔）：
  <登记文件路径>\t<版本号>

「变化」的判定与 verify_control.py 的豁免判定同一套逻辑
（version_unchanged），但插件级比对字段用 ARTIFACT_CONTEXT_KEYS
（repo/type/name）：基线中不存在、基线版本未批准、或除 approved
外任一字段（版本条目全部字段、插件级 repo/type/name）与基线不同，
都算变化。基线文件不存在（新插件）时全部版本都算新增。

作用域限定后，候选 PR 只下载/复核本次动过的版本：删除某个旧
Release 不再阻断无关登记，连只改撤销规则的 PR 也不会被历史制品
的可用性卡住。登记格式与撤销规则的校验仍由 check_registration.py
全仓执行，不受本脚本影响。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import yaml
except ImportError:
    print("PyYAML 未安装：pip install pyyaml", file=sys.stderr)
    sys.exit(2)

from verify_control import ARTIFACT_CONTEXT_KEYS, load_base_registration, \
    version_unchanged


def main(argv):
    args = []
    base_ref = None
    i = 1
    while i < len(argv):
        if argv[i] == "--base-ref":
            if i + 1 >= len(argv):
                print("用法：changed_versions.py <登记文件.yaml>... "
                      "--base-ref <git 引用>", file=sys.stderr)
                return 2
            base_ref = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if not args or not base_ref:
        print("用法：changed_versions.py <登记文件.yaml>... "
              "--base-ref <git 引用>", file=sys.stderr)
        return 2
    for path in args:
        if os.path.basename(path).startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        base_data = load_base_registration(path, base_ref)
        for v in data.get("versions") or []:
            if not version_unchanged(base_data, data, v,
                                     ARTIFACT_CONTEXT_KEYS):
                print(f"{path}\t{v.get('version')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
