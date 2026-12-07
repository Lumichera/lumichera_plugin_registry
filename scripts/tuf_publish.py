#!/usr/bin/env python3
"""TUF 发布/续签辅助（供 sign-publish.yml 与 renew.yml 调用）。

工具选型（2026-12-02 定）：签名用 go-tuf 官方 CLI（旧模块 v0.7.0，cmd/tuf），
与离线根密钥仪式同一工具链；本脚本只做 CI 里 CLI 不负责的部分：

  fetch         从线上 Pages 把当前已发布元数据/目标拉回成本地 TUF 仓库
                的已提交布局（repository/ 版本化与无版本号副本，staged/ 不
                写入旧角色元数据，避免 go-tuf 复用旧版本号）；线上还没有
                任何发布时，用 --bootstrap-root 指定的信任根（如 tuf/1.root.json）
                播种。另把历史 N.root.json 全部取回（静态站须保留全部历史根）。
  verify-assets 签名前复核：按登记逐个下载 Release 附件到临时目录，
                调 scripts/verify_release.py 核对大小与 SHA-256。
  flip-approved 把登记里全部版本的 approved 置 true（仅改工作区副本，
                供同一次运行的 build_catalog 使用；持久化由工作流另开 PR）。
  expiry        只读线上元数据，输出各角色 expires 与剩余天数（JSON）。
  assemble      commit 后把 repository/ 组装成 Pages 站点 dist/
                （metadata/ + 带摘要 targets/；panel.json 由调用方保留；
                icons/ 下另写无前缀别名，使 panel.json 的逻辑图标路径
                在一致性快照下也能命中）。
  verify        用 python-tuf ngclient 以信任根对线上站点做一次完整客户端
                更新并下载 catalog.json / revocations.json，独立验签探测。

仅标准库（verify 子命令额外需要 pip 包 `tuf`；verify-assets 需要 PyYAML）。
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

UA = {"User-Agent": "lumichera-registry-tuf-publish"}
HTTP_TIMEOUT = 120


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


def cmd_fetch(args):
    base = args.base_url.rstrip("/")
    repo = args.repo_dir
    for d in ("keys", "staged/targets", "repository/targets"):
        os.makedirs(os.path.join(repo, d), exist_ok=True)

    status, raw = http_get(f"{base}/metadata/timestamp.json")
    if status == 404:
        if not args.bootstrap_root:
            raise SystemExit("线上尚无发布且未提供 --bootstrap-root，无法播种")
        with open(args.bootstrap_root, "rb") as f:
            root_raw = f.read()
        root = parse_meta(root_raw)
        ver = root["version"]
        with open(os.path.join(repo, "repository", f"{ver}.root.json"), "wb") as f:
            f.write(root_raw)
        with open(os.path.join(repo, "repository", "root.json"), "wb") as f:
            f.write(root_raw)
        state = {"mode": "bootstrap", "root_version": ver}
        if args.state_out:
            _write_json(args.state_out, state)
        print(json.dumps(state))
        return 0
    if status != 200:
        raise SystemExit(f"获取线上 timestamp.json 失败（HTTP {status}）")
    if args.bootstrap_root:
        raise SystemExit(
            "线上已有发布元数据，拒绝在 bootstrap 模式下继续（常规发布请勿传 --bootstrap-root）"
        )

    ts_raw = raw
    ts = parse_meta(ts_raw)
    ts_ver = ts["version"]
    save_committed(repo, "timestamp.json", ts_raw)

    snap_meta = ts["meta"]["snapshot.json"]
    snap_ver = snap_meta["version"]
    snap_raw = get_verified(base, meta_name(True, snap_ver, "snapshot"), snap_meta)
    snap = parse_meta(snap_raw)
    save_committed(repo, f"{snap_ver}.snapshot.json", snap_raw, unversioned_name="snapshot.json")

    tgt_meta = snap["meta"]["targets.json"]
    tgt_ver = tgt_meta["version"]
    tgt_raw = get_verified(base, meta_name(True, tgt_ver, "targets"), tgt_meta)
    tgt = parse_meta(tgt_raw)
    save_committed(repo, f"{tgt_ver}.targets.json", tgt_raw, unversioned_name="targets.json")

    # go-tuf 生成的 snapshot meta 不含 root.json 条目（2026-12-02 线上实测），
    # 当前根版本靠逐个探测 N.root.json 直到 404 来确定，并取回全部历史根。
    root_ver = 0
    latest_root_raw = None
    n = 1
    while True:
        status, raw_n = http_get(f"{base}/metadata/{n}.root.json")
        if status != 200:
            break
        root_ver = n
        latest_root_raw = raw_n
        with open(os.path.join(repo, "repository", f"{n}.root.json"), "wb") as f:
            f.write(raw_n)
        n += 1
    if root_ver == 0 or latest_root_raw is None:
        raise SystemExit("线上取不到任何 N.root.json，拒绝继续")
    with open(os.path.join(repo, "repository", "root.json"), "wb") as f:
        f.write(latest_root_raw)

    downloaded_targets = {}
    for path, info in (tgt.get("targets") or {}).items():
        hashes = info["hashes"]
        # go-tuf 只写 sha512（2026-12-02 线上实测）；有一致性快照文件名
        # 前缀用元数据里给出的摘要，优先 sha256、否则 sha512。
        algo = "sha256" if "sha256" in hashes else "sha512"
        digest = hashes[algo]
        directory, _, fname = path.rpartition("/")
        hashed = f"{digest}.{fname}"
        rel = f"{directory}/{hashed}" if directory else hashed
        status, data = http_get(f"{base}/targets/{rel}")
        if status != 200:
            raise SystemExit(f"目标 {rel} 取不到（HTTP {status}）")
        if hashlib.new(algo, data).hexdigest() != digest:
            raise SystemExit(f"目标 {rel} 摘要不符")
        dest = os.path.join(repo, "repository", "targets", rel)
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
        "root_version": root_ver,
        "targets_version": tgt_ver,
        "snapshot_version": snap_ver,
        "timestamp_version": ts_ver,
        "targets_expires": tgt["expires"],
        "snapshot_expires": snap["expires"],
        "timestamp_expires": ts["expires"],
    }
    if "catalog.json" in downloaded_targets:
        cat_doc = json.loads(downloaded_targets["catalog.json"].decode("utf-8"))
        state["catalog"] = {
            "revision": cat_doc.get("revision"),
            "plugins": cat_doc.get("plugins"),
        }
    if "revocations.json" in downloaded_targets:
        rev_doc = json.loads(downloaded_targets["revocations.json"].decode("utf-8"))
        state["revocations"] = {
            "revision": rev_doc.get("revision"),
            "rules": rev_doc.get("rules"),
            "releases": rev_doc.get("releases"),
        }
    if args.state_out:
        _write_json(args.state_out, state)

    summary = {k: state[k] for k in (
        "mode", "root_version", "targets_version", "snapshot_version",
        "timestamp_version", "targets_expires", "snapshot_expires", "timestamp_expires"
    )}
    print(json.dumps(summary))
    return 0


def get_verified(base, name, meta):
    status, raw = http_get(f"{base}/metadata/{name}")
    if status != 200:
        raise SystemExit(f"元数据 {name} 取不到（HTTP {status}）")
    digest = (meta.get("hashes") or {}).get("sha512")
    if digest and hashlib.sha512(raw).hexdigest() != digest:
        raise SystemExit(f"元数据 {name} sha512 不符")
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
    failures = 0
    for reg in sorted(os.listdir(args.registry_dir)):
        if not reg.endswith(".yaml") or reg.startswith("_"):
            continue
        reg_path = os.path.join(args.registry_dir, reg)
        with open(reg_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        repo = data.get("repo")
        versions = data.get("versions") or []
        if not versions:
            print(f"SKIP {reg}: 无已登记版本，跳过制品复核")
            continue
        for v in versions:
            ver = str(v.get("version"))
            tag = v.get("tag") or f"v{ver}"
            # 每个版本使用独立的临时目录，避免多版本 release-assets.json 互相覆盖。
            with tempfile.TemporaryDirectory() as vdir:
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
                    capture_output=True, text=True, encoding="utf-8", env=env)
                out = r.stdout.strip() or r.stderr.strip()
                if out:
                    print(out)
                if r.returncode != 0:
                    failures += 1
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
        for v in orig_versions if isinstance(v, dict)
    }

    events = list(yaml.parse(text))
    tokens = list(yaml.scan(text))
    all_aliases = [
        (ev.anchor, ev.start_mark.index, ev.end_mark.index)
        for ev in events if isinstance(ev, yaml.AliasEvent)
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
        v_ev, _v_end, after_v = _skip_yaml_node(events, next_i)
        if isinstance(k_ev, yaml.ScalarEvent) and k_ev.value == "versions":
            versions_seq_idx = next_i
            break
        i = after_v

    if versions_seq_idx is None or not isinstance(events[versions_seq_idx], yaml.SequenceStartEvent):
        raise SystemExit(f"flip-approved: {path_label} 缺少 versions 序列")

    edits = []  # (start_idx, end_idx, replacement_text)
    eol = "\r\n" if "\r\n" in text else "\n"
    matched_versions = set()
    moved_anchors = {}       # anchor_name -> original "&anchor ..." slice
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
            (s, e) for a, s, e in all_aliases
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
        ver for ver in sorted(target_versions)
        if reloaded_by_ver.get(ver, {}).get("approved") is not True
    ]
    if not_true:
        raise SystemExit(
            f"flip-approved: {path_label} 中版本 {not_true} 未能更新为 approved: true"
        )
    unintended = [
        ver for ver, orig_val in orig_approved_by_ver.items()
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
    # snapshot meta 不含 root.json 条目：逐个探测 N.root.json 定当前版本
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


def _check_version_monotonicity(prev_state, new_vers, *, require_targets_bump, require_snapshot_bump):
    if not prev_state or prev_state.get("mode") != "fetched":
        return
    if new_vers["root_version"] < prev_state["root_version"]:
        raise SystemExit(
            f"root 版本号回退：{prev_state['root_version']} -> {new_vers['root_version']}"
        )
    if new_vers["timestamp_version"] <= prev_state["timestamp_version"]:
        raise SystemExit(
            f"timestamp 版本号未递增：{prev_state['timestamp_version']} -> {new_vers['timestamp_version']}"
        )
    if require_snapshot_bump:
        if new_vers["snapshot_version"] <= prev_state["snapshot_version"]:
            raise SystemExit(
                f"snapshot 版本号未递增：{prev_state['snapshot_version']} -> {new_vers['snapshot_version']}"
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
    elif new_vers["targets_version"] < prev_state["targets_version"]:
        raise SystemExit(
            f"targets 版本号回退：{prev_state['targets_version']} -> {new_vers['targets_version']}"
        )


def cmd_check_publish(args):
    with open(args.prev_state, encoding="utf-8") as f:
        prev_state = json.load(f)
    new_vers = _read_local_repo_state(args.repo_dir)
    _check_version_monotonicity(
        prev_state,
        new_vers,
        require_targets_bump=args.require_targets_bump,
        require_snapshot_bump=args.require_snapshot_bump,
    )
    if prev_state.get("mode") == "fetched":
        prev_cat = prev_state.get("catalog")
        if args.catalog and prev_cat is not None:
            with open(args.catalog, encoding="utf-8") as f:
                new_cat = json.load(f)
            prev_rev = prev_cat.get("revision") or 0
            new_rev = new_cat.get("revision") or 0
            if new_rev < prev_rev:
                raise SystemExit(f"catalog.json revision 回退：{prev_rev} -> {new_rev}")
            if new_cat.get("plugins") != prev_cat.get("plugins") and new_rev <= prev_rev:
                raise SystemExit(
                    f"catalog.json 内容已变更，但 revision 未递增（{prev_rev} -> {new_rev}）"
                )
        prev_rev_doc = prev_state.get("revocations")
        if args.revocations and prev_rev_doc is not None:
            with open(args.revocations, encoding="utf-8") as f:
                new_rev_doc = json.load(f)
            prev_r = prev_rev_doc.get("revision") or 0
            new_r = new_rev_doc.get("revision") or 0
            if new_r < prev_r:
                raise SystemExit(f"revocations.json revision 回退：{prev_r} -> {new_r}")
            changed = (
                new_rev_doc.get("rules") != prev_rev_doc.get("rules")
                or new_rev_doc.get("releases") != prev_rev_doc.get("releases")
            )
            if changed and new_r <= prev_r:
                raise SystemExit(
                    f"revocations.json 内容已变更，但 revision 未递增（{prev_r} -> {new_r}）"
                )
    print(json.dumps({"ok": True, **new_vers}))
    return 0


def cmd_assemble(args):
    repo, dist = args.repo_dir, args.dist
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
    # panel.json 引用的是图标的逻辑路径 targets/icons/<name>，但一致性
    # 快照下 repository 里的图标文件名带摘要前缀（<sha512>.<name>），
    # 直接发布会让面板图标 404。故为 icons/ 下带摘要前缀的文件额外
    # 写一份无前缀别名（与带前缀文件字节完全相同，图标本身仍以带
    # 前缀的目标形式受 targets 元数据签名保护；别名只是静态站点的
    # 便利路径）。sign-publish 与 renew 都经 assemble，此修复两边生效。
    icons_out = os.path.join(tgt_out, "icons")
    if os.path.isdir(icons_out):
        for name in sorted(os.listdir(icons_out)):
            digest, dot, rest = name.partition(".")
            if dot and rest and len(digest) in (64, 128) and \
                    all(c in "0123456789abcdef" for c in digest):
                alias = os.path.join(icons_out, rest)
                if not os.path.exists(alias):
                    shutil.copy2(os.path.join(icons_out, name), alias)
    print(f"assemble: metadata 与 targets 已组装到 {dist}")
    return 0


def _run_updater_check(base_url, meta_dir, tgt_dir, bootstrap_bytes=None):
    from tuf.ngclient import Updater  # pip 包 tuf，工作流里安装
    # 信任根的传入方式随 python-tuf 版本不同：v7 用 bootstrap= 参数，
    # 更早版本用 metadata_dir/root.json 文件（个别版本用 trusted_root=）。
    # 对全新客户端传信任根字节；对已有缓存客户端传 bootstrap=None（v7）
    # 以启用本地缓存的 root/timestamp/snapshot/targets 滚动升级校验。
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
    updater = Updater(
        metadata_dir=meta_dir,
        metadata_base_url=base_url.rstrip("/") + "/metadata/",
        target_dir=tgt_dir,
        target_base_url=base_url.rstrip("/") + "/targets/",
        **kwargs,
    )
    updater.refresh()
    downloaded = {}
    for name in ("catalog.json", "revocations.json"):
        info = updater.get_targetinfo(name)
        if info is None:
            raise SystemExit(f"线上缺少目标 {name}")
        path = updater.find_cached_target(info) or updater.download_target(info)
        if not path or not os.path.exists(path):
            raise SystemExit(f"目标 {name} 下载失败")
        downloaded[name] = (path, info.length)
    versions = {}
    for role in ("root", "targets", "snapshot", "timestamp"):
        with open(os.path.join(meta_dir, f"{role}.json"), "rb") as f:
            versions[f"{role}_version"] = parse_meta(f.read())["version"]
    return versions, downloaded


def cmd_verify(args):
    with open(args.root, "rb") as f:
        trusted = f.read()
    prev_state = None
    if args.prev_state and os.path.exists(args.prev_state):
        with open(args.prev_state, encoding="utf-8") as f:
            prev_state = json.load(f)

    with tempfile.TemporaryDirectory() as td:
        fresh_meta = os.path.join(td, "fresh-meta")
        fresh_tgt = os.path.join(td, "fresh-tgt")
        os.makedirs(fresh_meta)
        os.makedirs(fresh_tgt)
        versions, downloaded = _run_updater_check(
            args.base_url, fresh_meta, fresh_tgt, bootstrap_bytes=trusted
        )
        for name, (path, length) in downloaded.items():
            print(f"verify (fresh): {name} 验签与下载通过（{length} 字节）")
        if prev_state:
            _check_version_monotonicity(
                prev_state,
                versions,
                require_targets_bump=args.require_targets_bump,
                require_snapshot_bump=args.require_snapshot_bump,
            )

        if args.prev_metadata_dir and os.path.exists(
            os.path.join(args.prev_metadata_dir, "timestamp.json")
        ):
            cached_meta = os.path.join(td, "cached-meta")
            cached_tgt = os.path.join(td, "cached-tgt")
            shutil.copytree(args.prev_metadata_dir, cached_meta)
            os.makedirs(cached_tgt)
            cached_vers, cached_dl = _run_updater_check(
                args.base_url, cached_meta, cached_tgt, bootstrap_bytes=None
            )
            if prev_state:
                _check_version_monotonicity(
                    prev_state,
                    cached_vers,
                    require_targets_bump=args.require_targets_bump,
                    require_snapshot_bump=args.require_snapshot_bump,
                )
            for name, (_path, length) in cached_dl.items():
                print(f"verify (cached client): {name} 验签与增量升级通过（{length} 字节）")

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
    q.add_argument("--state-out")
    q.add_argument("--client-cache-dir")
    q.set_defaults(fn=cmd_fetch)

    q = sub.add_parser("verify-assets")
    q.add_argument("--registry-dir", default="registry/plugins")
    q.set_defaults(fn=cmd_verify_assets)

    q = sub.add_parser("flip-approved")
    q.add_argument("--registry-dir", default="registry/plugins")
    q.add_argument("--verified-catalog")
    q.set_defaults(fn=cmd_flip_approved)

    q = sub.add_parser("check-publish")
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--prev-state", required=True)
    q.add_argument("--require-targets-bump", action="store_true")
    q.add_argument("--require-snapshot-bump", action="store_true")
    q.add_argument("--catalog")
    q.add_argument("--revocations")
    q.set_defaults(fn=cmd_check_publish)

    q = sub.add_parser("expiry")
    q.add_argument("--base-url", required=True)
    q.set_defaults(fn=cmd_expiry)

    q = sub.add_parser("assemble")
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--dist", default="dist")
    q.set_defaults(fn=cmd_assemble)

    q = sub.add_parser("verify")
    q.add_argument("--base-url", required=True)
    q.add_argument("--root", required=True)
    q.add_argument("--prev-metadata-dir")
    q.add_argument("--prev-state")
    q.add_argument("--require-targets-bump", action="store_true")
    q.add_argument("--require-snapshot-bump", action="store_true")
    q.add_argument("--dump-catalog")
    q.set_defaults(fn=cmd_verify)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
