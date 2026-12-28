#!/usr/bin/env python3
"""Registry 规则单一事实来源（登记文件和候选包共用）。

集中维护最新插件契约（2026-12-18）在本仓库侧的校验规则：
- 公开插件类型与类型/运行模式配对（Storage / MediaProcessing + managed；
  其余 external）；
- Storage 清单约束（storage_type / storage_protocol_version / transport /
  runtime / health / config_schema）；
- MediaProcessing 清单约束（media_protocol_version / transport / runtime /
  health；与 Storage 共用托管 gRPC 约束，不得声明 Storage 专属字段，
  暂不支持 config_schema）；
- 完整 SemVer 优先级解析与比较；
- ZIP / 图标 / 配置 Schema 基础校验；
- 历史已批准版本（example-plugin 1.0.0）的精确指纹豁免。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import struct
import zipfile
import zlib
from dataclasses import dataclass
from functools import total_ordering


SUPPORTED_TYPES = (
    "Storage",
    "MediaProcessing",
    "FaceDetect",
    "ImageTextToVector",
    "GeoDetect",
)
# 使用托管 gRPC（grpc/1/mtls）运行的类型；仅这些类型可声明 managed。
MANAGED_TYPES = ("Storage", "MediaProcessing")
# 登记 / manifest / catalog 中随类型出现的托管元数据字段。
MANAGED_META_KEYS = (
    "storage_type",
    "storage_protocol_version",
    "media_protocol_version",
    "transport",
)
TYPE_MODE = {
    "Storage": "managed",
    "MediaProcessing": "managed",
    "FaceDetect": "external",
    "ImageTextToVector": "external",
    "GeoDetect": "external",
}
MODES = ("managed", "external")
STORAGE_ENV_TYPES = ("binary", "venv", "system")
MAX_NAME_BYTES = 32
MAX_ARTIFACT_BYTES = 512 * 1024 * 1024
MAX_ZIP_ENTRIES = 10000
MAX_ZIP_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_MANIFEST_BYTES = 256 * 1024
MAX_CONFIG_SCHEMA_BYTES = 32 * 1024
MAX_CONFIG_FIELDS = 64
MAX_CONFIG_GROUPS = 16
ICON_MAX_BYTES = 1024 * 1024
ICON_MAX_DIM = 1024
STORAGE_MIN_SERVICE_VERSION = "1.5.0"
_SUPPORTED_PROTOCOL_VERSION = "1"
_SUPPORTED_STORAGE_PROTOCOL_VERSION = "1"
_TRANSPORT_FIELD_VALUES = (("protocol", "grpc"), ("version", "1"), ("security", "mtls"))
_TRANSPORT_KEYS = frozenset({"protocol", "version", "security"})
_CONFIG_SCHEMA_TOP_KEYS = frozenset(
    {
        "schema_version",
        "driver_type",
        "auth_mode",
        "location_contract_version",
        "location_guards",
        "root",
        "groups",
        "fields",
    }
)
_WINDOWS_PATHEXT = (".com", ".exe", ".bat", ".cmd")

STORAGE_TYPE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}\Z", re.ASCII)
PLATFORM_TOKEN_RE = re.compile(r"^[a-z0-9_-]{1,32}\Z", re.ASCII)
SHA256_RE = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)

_CORE = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
STRICT_SEMVER_RE = re.compile(
    rf"^{_CORE}(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?\Z", re.ASCII
)
FULL_SEMVER_RE = re.compile(
    rf"^(?:v)?{_CORE}(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?"
    rf"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z",
    re.ASCII,
)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# 精确指纹豁免：仅原样、已批准的 example-plugin 1.0.0（历史 managed FaceDetect）。
# 不依赖 Git 上下文；任一指纹字段变化都不再匹配。
LEGACY_EXEMPTIONS = (
    {
        "plugin_id": "example-plugin",
        "version": "1.0.0",
        "approved": True,
        "type": "FaceDetect",
        "mode": "managed",
        "commit_sha": "d1492f6a904c73ea43d61b25b9bef8866b3ba053",
        "release_id": 464333270,
        "assets": frozenset(
            {
                (
                    815977922,
                    1762,
                    "24be1e4aedb57ccf490342ff3a7d44fe43cdc74c3207635d2df64ec18e07e653",
                )
            }
        ),
    },
)


class RegistryRuleError(ValueError):
    """登记或候选包不符合 Registry 规则。"""


def is_strict_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@total_ordering
@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: str = ""

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return _compare_semver(self, other) == 0

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return _compare_semver(self, other) < 0


def _is_numeric_ident(ident: str) -> bool:
    return bool(ident) and all("0" <= ch <= "9" for ch in ident)


def _compare_semver(a: SemVer, b: SemVer) -> int:
    for lhs, rhs in ((a.major, b.major), (a.minor, b.minor), (a.patch, b.patch)):
        if lhs != rhs:
            return -1 if lhs < rhs else 1
    a_pre = a.prerelease
    b_pre = b.prerelease
    if not a_pre and not b_pre:
        return 0
    if a_pre and not b_pre:
        return -1
    if not a_pre and b_pre:
        return 1
    for x, y in zip(a_pre, b_pre):
        if x == y:
            continue
        x_num, y_num = _is_numeric_ident(x), _is_numeric_ident(y)
        if x_num and y_num:
            xi, yi = int(x), int(y)
            if xi != yi:
                return -1 if xi < yi else 1
        elif x_num and not y_num:
            return -1
        elif not x_num and y_num:
            return 1
        else:
            return -1 if x < y else 1
    if len(a_pre) != len(b_pre):
        return -1 if len(a_pre) < len(b_pre) else 1
    return 0


def compare_semver(a: SemVer, b: SemVer) -> int:
    return _compare_semver(a, b)


def _parse_semver_with_regex(raw, regex) -> SemVer | None:
    if not isinstance(raw, str):
        return None
    m = regex.fullmatch(raw)
    if not m:
        return None
    pre = m.group(4)
    build = m.group(5) if regex is FULL_SEMVER_RE else ""
    return SemVer(
        major=int(m.group(1)),
        minor=int(m.group(2)),
        patch=int(m.group(3)),
        prerelease=tuple(pre.split(".")) if pre is not None else (),
        build=build or "",
    )


def parse_strict_semver(raw) -> SemVer | None:
    """官方 Registry 版本号/边界：严格字符串 SemVer，禁止 v 前缀、+build、首尾空白。"""
    return _parse_semver_with_regex(raw, STRICT_SEMVER_RE)


def parse_manifest_semver(raw) -> SemVer:
    """manifest.compatibility 版本：trim 后允许可选小写 v 前缀、预发布与 +build。"""
    if not isinstance(raw, str):
        raise ValueError("必须是字符串")
    s = raw.strip()
    if not s:
        raise ValueError("版本号不能为空")
    sv = _parse_semver_with_regex(s, FULL_SEMVER_RE)
    if sv is None:
        raise ValueError(f"不是合法 SemVer：{raw!r}")
    return sv


def _is_valid_strict_semver_str(raw) -> bool:
    return parse_strict_semver(raw) is not None


def normalize_storage_type(raw) -> str:
    if not isinstance(raw, str):
        raise ValueError("storage_type 必须是字符串")
    norm = raw.strip().lower()
    if not STORAGE_TYPE_RE.fullmatch(norm):
        raise ValueError(f"storage_type 格式非法：{raw!r}")
    if norm == "local":
        raise ValueError("storage_type 禁止为 local")
    return norm


def normalize_protocol_version(raw, *, field_name: str = "protocol_version") -> str:
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} 必须是字符串")
    if raw.strip() != _SUPPORTED_PROTOCOL_VERSION:
        raise ValueError(
            f"不支持的 {field_name} {raw!r}，当前仅支持 {_SUPPORTED_PROTOCOL_VERSION!r}"
        )
    return _SUPPORTED_PROTOCOL_VERSION


def normalize_storage_protocol_version(raw) -> str:
    return normalize_protocol_version(raw, field_name="storage_protocol_version")


def normalize_media_protocol_version(raw) -> str:
    return normalize_protocol_version(raw, field_name="media_protocol_version")


def empty_managed_meta() -> dict:
    return {key: None for key in MANAGED_META_KEYS}


def normalize_transport(raw) -> dict:
    """规范化 transport 对象（manifest/登记/catalog 三处统一为对象形态）。"""
    if not isinstance(raw, dict):
        raise ValueError("transport 必须是对象 {protocol, version, security}")
    keys = set(raw.keys())
    missing = _TRANSPORT_KEYS - keys
    unknown = keys - _TRANSPORT_KEYS
    if missing:
        raise ValueError(f"transport 缺少字段：{', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"transport 包含未知字段：{', '.join(sorted(str(k) for k in unknown))}")
    out = {}
    for key, expected in _TRANSPORT_FIELD_VALUES:
        val = raw.get(key)
        if not isinstance(val, str):
            raise ValueError(f"transport.{key} 必须是字符串")
        norm = val.strip()
        if key in ("protocol", "security"):
            norm = norm.lower()
        if norm != expected:
            raise ValueError(
                f"transport.{key}={val!r} 非法，仅支持 {expected!r}（grpc/1/mtls）"
            )
        out[key] = expected
    return out


def is_valid_platform_token(raw) -> bool:
    return isinstance(raw, str) and PLATFORM_TOKEN_RE.fullmatch(raw) is not None


def is_valid_sha256_hex(raw) -> bool:
    return isinstance(raw, str) and SHA256_RE.fullmatch(raw) is not None


def is_valid_zip_filename(raw) -> bool:
    if not isinstance(raw, str) or not raw or not raw.endswith(".zip"):
        return False
    if raw != raw.strip():
        return False
    if raw in (".", "..") or "/" in raw or "\\" in raw or "\x00" in raw:
        return False
    if re.match(r"^[A-Za-z]:", raw):
        return False
    return True


def is_legacy_exempt(plugin_id, version, entry, assets=None, *, reg_type=None) -> bool:
    """精确指纹匹配历史已批准的 example-plugin 1.0.0（只放宽类型↔模式）。"""
    if not isinstance(entry, dict):
        return False
    if not isinstance(assets, list):
        assets = entry.get("assets")
    if not isinstance(assets, list):
        return False
    actual_assets = set()
    for a in assets:
        if not isinstance(a, dict):
            return False
        actual_assets.add((a.get("asset_id"), a.get("size"), a.get("sha256")))
    entry_type = entry.get("type") if "type" in entry else reg_type
    for fp in LEGACY_EXEMPTIONS:
        if (
            plugin_id == fp["plugin_id"]
            and version == fp["version"]
            and entry.get("approved") is fp["approved"]
            and entry_type == fp["type"]
            and entry.get("mode") == fp["mode"]
            and entry.get("commit_sha") == fp["commit_sha"]
            and entry.get("release_id") == fp["release_id"]
            and actual_assets == fp["assets"]
        ):
            return True
    return False


def normalize_rel_path(raw, *, allow_dot: bool = False, field_name: str = "路径") -> str:
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} 必须是字符串")
    value = raw.strip()
    if not value:
        if allow_dot:
            return "."
        raise ValueError(f"{field_name} 不能为空")
    if "\x00" in value:
        raise ValueError(f"{field_name} 包含非法空字符")
    if value.startswith(("/", "\\")):
        raise ValueError(f"{field_name} 不能为绝对路径：{raw!r}")
    first = value.split("/", 1)[0].split("\\", 1)[0]
    if ":" in first:
        raise ValueError(f"{field_name} 不能包含盘符：{raw!r}")
    posix = value.replace("\\", "/")
    parts = [p for p in posix.split("/") if p != ""]
    if any(p == ".." for p in parts):
        raise ValueError(f"{field_name} 禁止包含 '..' 越界：{raw!r}")
    cleaned = [p for p in parts if p != "."]
    if not cleaned:
        if allow_dot:
            return "."
        raise ValueError(f"{field_name} 无效：{raw!r}")
    return "/".join(cleaned)


def _normalize_zip_entry_path(raw: str) -> tuple[str, bool]:
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError(f"ZIP 包含空路径或非法空字符条目: {raw!r}")
    if raw.startswith(("/", "\\")):
        raise ValueError(f"ZIP 禁止绝对路径条目: {raw!r}")
    first = raw.split("/", 1)[0].split("\\", 1)[0]
    if ":" in first:
        raise ValueError(f"ZIP 禁止盘符或绝对路径条目: {raw!r}")
    is_dir = raw.endswith(("/", "\\"))
    posix = raw.replace("\\", "/")
    raw_parts = [part for part in posix.split("/") if part != ""]
    if any(part == ".." for part in raw_parts):
        raise ValueError(f"ZIP 禁止路径穿越条目 ('..'): {raw!r}")
    cleaned = [part for part in raw_parts if part != "."]
    if not cleaned:
        if is_dir or posix.strip("/") in {".", ""}:
            return "", True
        raise ValueError(f"ZIP 包含非法条目路径: {raw!r}")
    return "/".join(cleaned), is_dir


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _zip_container_problems(
    zf: zipfile.ZipFile, *, compressed_size: int | None = None
) -> list[str]:
    problems: list[str] = []
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        problems.append(f"ZIP 条目数 {len(infos)} 超过上限 {MAX_ZIP_ENTRIES}")
    if compressed_size is not None and compressed_size > MAX_ARTIFACT_BYTES:
        problems.append("ZIP 压缩后大小超过 512 MiB")
    total_declared = sum(max(0, int(i.file_size)) for i in infos)
    if total_declared > MAX_ZIP_UNCOMPRESSED_BYTES:
        problems.append("ZIP 解压总大小超过 512 MiB")
    seen_raw: set[str] = set()
    seen_norm_files: set[str] = set()
    seen_norm_dirs: set[str] = set()
    for info in infos:
        if info.filename in seen_raw:
            problems.append(f"ZIP 内条目重复：{info.filename}")
        seen_raw.add(info.filename)
        if _is_zip_symlink(info):
            problems.append(f"ZIP 禁止符号链接条目：{info.filename}")
        try:
            norm, is_dir = _normalize_zip_entry_path(info.filename)
        except ValueError as e:
            problems.append(str(e))
            continue
        if is_dir:
            if norm in seen_norm_files or norm in seen_norm_dirs:
                problems.append(f"ZIP 内条目路径重复：{info.filename}")
            seen_norm_dirs.add(norm)
        elif norm:
            if norm in seen_norm_files or norm in seen_norm_dirs:
                problems.append(f"ZIP 内条目路径重复：{info.filename}")
            seen_norm_files.add(norm)
    return problems


def zip_safety_problems(
    zf: zipfile.ZipFile, *, compressed_size: int | None = None
) -> list[str]:
    """verify_release 等只需要 ZIP 容量/条目/路径安全检查时复用。"""
    return _zip_container_problems(zf, compressed_size=compressed_size)


def registry_icon_problem(icon_name, data: bytes) -> str | None:
    """官方静态目录图标规范：PNG 扩展名、合法签名/IHDR、<=1 MiB、宽高 1..1024。"""
    if not isinstance(icon_name, str) or not icon_name:
        return "图标文件名无效"
    if icon_name.lower().rsplit(".", 1)[-1:] != ["png"]:
        return "图标不是 .png 文件"
    if not isinstance(data, (bytes, bytearray)):
        return "图标数据无效"
    if len(data) > ICON_MAX_BYTES:
        return "图标超过 1 MiB"
    if len(data) < 33 or not bytes(data).startswith(_PNG_SIGNATURE):
        return "图标不是合法 PNG（文件头损坏）"
    chunk_len = struct.unpack(">I", data[8:12])[0]
    chunk_type = bytes(data[12:16])
    if chunk_len != 13 or chunk_type != b"IHDR":
        return "图标 PNG 缺少有效的 IHDR 块"
    ihdr_body = bytes(data[16:29])
    expected_crc = struct.unpack(">I", data[29:33])[0]
    if zlib.crc32(chunk_type + ihdr_body) & 0xFFFFFFFF != expected_crc:
        return "图标 PNG 的 IHDR 块 CRC32 校验失败"
    width, height = struct.unpack(">II", ihdr_body[:8])
    if width <= 0 or height <= 0 or width > ICON_MAX_DIM or height > ICON_MAX_DIM:
        return f"图标尺寸 {width}x{height} 不在 1..{ICON_MAX_DIM} 范围内"
    return None


validate_icon_png = registry_icon_problem


class _ZipContext:
    def __init__(self, zf: zipfile.ZipFile):
        self.zf = zf
        self.files: dict[str, zipfile.ZipInfo] = {}
        self.dirs: set[str] = set()
        self.names: list[str] = list(zf.namelist())
        for info in zf.infolist():
            norm, is_dir = _normalize_zip_entry_path(info.filename)
            if is_dir:
                if norm:
                    self.dirs.add(norm)
            elif norm:
                self.files.setdefault(norm, info)

    def has_file(self, path: str) -> bool:
        return path in self.files

    def has_command(self, path: str) -> bool:
        if path in self.files:
            return True
        if "." in path.rsplit("/", 1)[-1]:
            return False
        lower_map = {k.lower(): k for k in self.files}
        for ext in _WINDOWS_PATHEXT:
            if (path + ext).lower() in lower_map:
                return True
        return False

    def read(self, path: str) -> bytes:
        return self.zf.read(self.files[path])

    def read_by_info(self, info: zipfile.ZipInfo) -> bytes:
        return self.zf.read(info)


def _strict_json_loads(text: str):
    def no_duplicates(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"JSON 对象键重复：{k!r}")
            out[k] = v
        return out

    def reject_constant(token):
        raise ValueError(f"JSON 禁止非常量：{token}")

    return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=reject_constant)


def _validate_storage_args(args, *, field_name: str, require_bootstrap: bool) -> list[str]:
    problems: list[str] = []
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return [f"{field_name} 必须是字符串数组"]
    for arg in args:
        low = arg.strip().lower()
        if "${token}" in low:
            problems.append(f"{field_name} 禁止包含 ${{TOKEN}}：{arg!r}")
        if low in ("--token", "-token") or low.startswith("--token=") or low.startswith("-token="):
            problems.append(f"{field_name} 禁止旧 REST 参数 {arg!r}")
        if "${service_url}" in low:
            problems.append(f"{field_name} 禁止包含 ${{SERVICE_URL}}：{arg!r}")
        if low == "--service-url" or low.startswith("--service-url="):
            problems.append(f"{field_name} 禁止旧 REST 参数 {arg!r}")
        if low == "--register" or low.startswith("--register="):
            problems.append(f"{field_name} 禁止旧 REST 参数 {arg!r}")
    if require_bootstrap and "--bootstrap-stdin" not in args:
        problems.append(f"{field_name} 必须包含 --bootstrap-stdin")
    if require_bootstrap and not any("${PORT}" in a for a in args):
        problems.append(f"{field_name} 必须有一个参数包含 ${{PORT}}")
    return problems


def _empty_health_path(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def _validate_config_schema(
    path: str, raw: bytes, storage_type: str, problems: list[str]
) -> None:
    if len(raw) > MAX_CONFIG_SCHEMA_BYTES:
        problems.append(f"config_schema {path} 超过 32 KiB")
        return
    if raw.startswith(b"\xef\xbb\xbf"):
        problems.append(f"config_schema {path} 禁止 UTF-8 BOM")
        return
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        problems.append(f"config_schema {path} 不是合法 UTF-8")
        return
    if "\r" in text:
        problems.append(f"config_schema {path} 必须统一使用 LF 换行（禁止 CR）")
        return
    try:
        doc = _strict_json_loads(text)
    except ValueError as e:
        problems.append(f"config_schema {path} 不是严格 JSON：{e}")
        return
    if not isinstance(doc, dict):
        problems.append(f"config_schema {path} 顶层必须是 JSON 对象")
        return
    unknown = sorted(k for k in doc if k not in _CONFIG_SCHEMA_TOP_KEYS)
    if unknown:
        problems.append(
            f"config_schema {path} 包含未知顶层字段：{', '.join(repr(k) for k in unknown)}"
        )
    if not is_strict_int(doc.get("schema_version")) or doc.get("schema_version") != 1:
        problems.append(f"config_schema {path} 的 schema_version 必须为整数 1")
    driver_type = doc.get("driver_type")
    if not isinstance(driver_type, str):
        problems.append(f"config_schema {path} 的 driver_type 必须是字符串")
    else:
        norm_driver = driver_type.strip().lower()
        if norm_driver != storage_type:
            problems.append(
                f"config_schema {path} 的 driver_type {driver_type!r} 与 "
                f"storage_type {storage_type!r} 不一致"
            )
    for key, limit in (("fields", MAX_CONFIG_FIELDS), ("groups", MAX_CONFIG_GROUPS)):
        if key not in doc:
            continue
        val = doc.get(key)
        if not isinstance(val, list):
            problems.append(f"config_schema {path} 的 {key} 必须是数组")
            continue
        if len(val) > limit:
            problems.append(f"config_schema {path} 的 {key} 数量 {len(val)} 超过上限 {limit}")
        for idx, item in enumerate(val):
            if not isinstance(item, dict):
                problems.append(f"config_schema {path} 的 {key}[{idx}] 必须是对象")
                break


def _extract_storage_meta(manifest: dict, problems: list[str]) -> dict:
    meta = empty_managed_meta()
    try:
        meta["storage_type"] = normalize_storage_type(manifest.get("storage_type"))
    except ValueError as e:
        problems.append(str(e))
    try:
        meta["storage_protocol_version"] = normalize_storage_protocol_version(
            manifest.get("storage_protocol_version")
        )
    except ValueError as e:
        problems.append(str(e))
    try:
        meta["transport"] = normalize_transport(manifest.get("transport"))
    except ValueError as e:
        problems.append(str(e))
    for key in ("media_protocol_version",):
        if key in manifest:
            problems.append(f"Storage 插件不得声明 {key}")
    return meta


def _extract_media_meta(manifest: dict, problems: list[str]) -> dict:
    meta = empty_managed_meta()
    try:
        meta["media_protocol_version"] = normalize_media_protocol_version(
            manifest.get("media_protocol_version")
        )
    except ValueError as e:
        problems.append(str(e))
    try:
        meta["transport"] = normalize_transport(manifest.get("transport"))
    except ValueError as e:
        problems.append(str(e))
    for key in ("storage_type", "storage_protocol_version"):
        if key in manifest:
            problems.append(f"MediaProcessing 插件不得声明 {key}")
    return meta


def _extract_managed_meta(manifest: dict, raw_type, problems: list[str]) -> dict:
    if raw_type == "Storage":
        return _extract_storage_meta(manifest, problems)
    if raw_type == "MediaProcessing":
        return _extract_media_meta(manifest, problems)
    return empty_managed_meta()


def _manifest_compat(manifest: dict, problems: list[str]) -> dict:
    out = {"min_raw": None, "max_raw": None, "min": None, "max": None}
    compat = manifest.get("compatibility")
    if compat is None:
        return out
    if not isinstance(compat, dict):
        problems.append("compatibility 必须是对象")
        return out
    for key, raw_key, parsed_key in (
        ("min_service_version", "min_raw", "min"),
        ("max_service_version", "max_raw", "max"),
    ):
        raw = compat.get(key)
        if raw is None or raw == "":
            continue
        if not isinstance(raw, str):
            problems.append(f"compatibility.{key} 必须是字符串")
            continue
        try:
            sv = parse_manifest_semver(raw)
        except ValueError as e:
            problems.append(f"compatibility.{key} 无效：{e}")
            continue
        out[raw_key] = raw
        out[parsed_key] = sv
    if out["min"] is not None and out["max"] is not None:
        if compare_semver(out["min"], out["max"]) > 0:
            problems.append(
                f"compatibility 下界 {out['min_raw']!r} 大于上界 {out['max_raw']!r}"
            )
    return out


def validate_manifest(
    manifest,
    *,
    plugin_id=None,
    version=None,
    reg_type=None,
    reg_name=None,
    reg_mode=None,
    legacy_exempt: bool = False,
    ctx: _ZipContext | None = None,
) -> dict:
    """校验 Manifest 语义；返回规范化 info（供 verify_package/discover 复用）。"""
    problems: list[str] = []
    if not isinstance(manifest, dict):
        raise RegistryRuleError("manifest.json 根节点必须是 JSON 对象")

    if not is_strict_int(manifest.get("schema_version")) or manifest.get("schema_version") != 1:
        problems.append("manifest schema_version must be 1")
    if manifest.get("kind") != "expand":
        problems.append("manifest kind 必须为 'expand'")
    try:
        protocol_version = normalize_protocol_version(manifest.get("protocol_version"))
    except ValueError as e:
        protocol_version = None
        problems.append(f"manifest {e}")

    raw_id = manifest.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        problems.append("manifest id 必须是非空字符串")
    elif plugin_id is not None and raw_id != plugin_id:
        problems.append(f"manifest id {raw_id!r} != {plugin_id!r}")

    raw_version = manifest.get("version")
    if not isinstance(raw_version, str):
        problems.append("manifest version 必须是字符串")
        raw_version = None
    else:
        if parse_strict_semver(raw_version) is None:
            problems.append(f"manifest version {raw_version!r} 不是严格 SemVer")
        if version is not None and raw_version != version:
            problems.append(f"manifest version {raw_version!r} != {version!r}")

    raw_name = manifest.get("name")
    name_ok = False
    if not isinstance(raw_name, str) or not raw_name.strip():
        problems.append("manifest name 必须是非空字符串")
    else:
        stripped_name = raw_name.strip()
        if len(stripped_name.encode("utf-8")) > MAX_NAME_BYTES:
            problems.append(f"manifest name 超过 {MAX_NAME_BYTES} UTF-8 字节")
        if reg_name is not None and stripped_name != reg_name:
            problems.append(f"manifest name {raw_name!r} != {reg_name!r}")
        name_ok = True

    raw_type = manifest.get("type")
    if not isinstance(raw_type, str):
        problems.append("manifest type 必须是字符串")
        type_ok = False
    elif raw_type == "Backup":
        problems.append("manifest type='Backup' 已收回内置，禁止用于新版本")
        type_ok = False
    elif raw_type not in TYPE_MODE:
        problems.append(
            f"manifest type {raw_type!r} 不受支持（允许：{', '.join(SUPPORTED_TYPES)}）"
        )
        type_ok = False
    else:
        type_ok = True
    if reg_type is not None and raw_type != reg_type:
        problems.append(f"manifest type {raw_type!r} != {reg_type!r}")

    raw_mode = manifest.get("mode")
    if not isinstance(raw_mode, str) or raw_mode not in MODES:
        problems.append(f"manifest mode {raw_mode!r} 无效（必须是 managed 或 external）")
        mode_ok = False
    else:
        mode_ok = True
    if reg_mode is not None and raw_mode != reg_mode:
        problems.append(f"manifest mode {raw_mode!r} != 登记 mode {reg_mode!r}")

    if type_ok and mode_ok and not legacy_exempt:
        expected_mode = TYPE_MODE[raw_type]
        if raw_type not in MANAGED_TYPES and raw_mode == "managed":
            problems.append(
                f"ErrManagedNonStorage: 非 Storage / MediaProcessing 类型 {raw_type} "
                "不得声明 managed"
            )
        elif raw_type in MANAGED_TYPES and raw_mode != "managed":
            problems.append(f"{raw_type} 类型仅支持 managed 模式")
        elif raw_mode != expected_mode:
            problems.append(f"类型 {raw_type} 必须使用 {expected_mode} 模式")

    if "storage_drivers" in manifest:
        problems.append("旧 storage_drivers 字段不再接受")

    is_storage = raw_type == "Storage"
    # 托管 gRPC 类型（Storage / MediaProcessing）共用 runtime / health / transport 约束。
    is_managed = raw_type in MANAGED_TYPES
    managed_label = raw_type if is_managed else ""
    storage_meta = empty_managed_meta()

    if is_managed:
        storage_meta = _extract_managed_meta(manifest, raw_type, problems)
    else:
        for key in MANAGED_META_KEYS:
            if key in manifest:
                problems.append(f"非 Storage / MediaProcessing 插件不得声明 {key}")
        if mode_ok and raw_mode == "external":
            if "config_schema" in manifest:
                problems.append("external 插件不得声明 config_schema")
            runtime_raw = manifest.get("runtime")
            if isinstance(runtime_raw, dict) and "env_type" in runtime_raw:
                problems.append("external 插件不得声明 runtime.env_type")

    # compatibility
    compat = _manifest_compat(manifest, problems)

    # health
    health = manifest.get("health")
    health_dict = {}
    if health is not None:
        if not isinstance(health, dict):
            problems.append("health 必须是对象")
        else:
            health_dict = health
    if is_managed:
        path_val = health_dict.get("path") if isinstance(health_dict, dict) else None
        if not _empty_health_path(path_val):
            problems.append(f"{managed_label} 的 health.path 必须为空")
    else:
        if isinstance(health_dict, dict) and "path" in health_dict:
            hp = health_dict.get("path")
            if hp is not None:
                if not isinstance(hp, str):
                    problems.append("health.path 必须是字符串")
                elif hp.strip() and not hp.strip().startswith("/"):
                    problems.append("health.path 必须以 '/' 开头")
    for hkey, maximum in (
        ("interval_sec", 3600),
        ("timeout_sec", 300),
        ("ready_timeout_sec", 3600),
    ):
        if isinstance(health_dict, dict) and hkey in health_dict and health_dict[hkey] is not None:
            hv = health_dict[hkey]
            if not is_strict_int(hv):
                problems.append(f"health.{hkey} 必须是整数")
            elif hv < 0 or hv > maximum:
                problems.append(f"health.{hkey} 超出范围 0..{maximum}")

    # runtime / config_schema（托管 gRPC 约束；Storage 与 MediaProcessing 共用）
    config_schema_path = None
    if is_managed:
        rt = manifest.get("runtime")
        if not isinstance(rt, dict):
            problems.append(f"{managed_label} manifest 必须声明 runtime 对象")
            rt = {}
        env_type = rt.get("env_type")
        if not isinstance(env_type, str):
            problems.append(f"{managed_label} runtime.env_type 必填且必须是字符串")
            env_norm = None
        else:
            env_norm = env_type.strip().lower()
            if env_norm not in STORAGE_ENV_TYPES:
                problems.append(
                    f"{managed_label} runtime.env_type {env_type!r} 必须是 binary/venv/system"
                )
        command = rt.get("command")
        if not isinstance(command, str) or not command.strip():
            problems.append(f"{managed_label} runtime.command 必填且必须是字符串")
        elif env_norm in ("binary", "venv"):
            try:
                cmd_path = normalize_rel_path(
                    command, allow_dot=False, field_name="runtime.command"
                )
                if ctx is not None and not ctx.has_command(cmd_path):
                    problems.append(f"runtime.command {command!r} 在包内不存在")
            except ValueError as e:
                problems.append(str(e))
        elif env_norm == "system":
            c = command.strip()
            if (
                "/" in c or "\\" in c or ":" in c or c in (".", "..")
            ):
                problems.append(
                    f"runtime.env_type=system 时 command 必须为裸命令名：{command!r}"
                )

        if "args" not in rt:
            problems.append(f"{managed_label} runtime.args 必填")
        else:
            problems.extend(
                _validate_storage_args(
                    rt.get("args"), field_name="runtime.args", require_bootstrap=True
                )
            )
        if "check_args" in rt:
            ca = rt.get("check_args")
            problems.extend(
                _validate_storage_args(
                    ca, field_name="runtime.check_args", require_bootstrap=False
                )
            )
            if isinstance(ca, list) and any(isinstance(a, str) and "${PORT}" in a for a in ca):
                problems.append("runtime.check_args 禁止包含 ${PORT}")
        if "auto_start" in rt:
            auto = rt.get("auto_start")
            if not isinstance(auto, bool):
                problems.append("runtime.auto_start 必须是布尔值")
            elif auto is False:
                problems.append(f"{managed_label} 的 runtime.auto_start 不得为 false")
        if "required_files" in rt:
            req = rt.get("required_files")
            if not isinstance(req, list) or not all(isinstance(x, str) for x in req):
                problems.append("runtime.required_files 必须是字符串数组")
            else:
                for rf in req:
                    try:
                        norm_rf = normalize_rel_path(
                            rf, allow_dot=False, field_name="runtime.required_files"
                        )
                    except ValueError as e:
                        problems.append(str(e))
                        continue
                    if rf.strip().endswith(("/", "\\")):
                        problems.append(f"runtime.required_files 必须指向文件：{rf!r}")
                    elif ctx is not None and not ctx.has_file(norm_rf):
                        problems.append(f"runtime.required_files {rf!r} 在包内不存在")
        if "workdir" in rt:
            wd = rt.get("workdir")
            if wd is not None:
                try:
                    normalize_rel_path(wd, allow_dot=True, field_name="runtime.workdir")
                except ValueError as e:
                    problems.append(str(e))
        if "env" in rt and rt.get("env") is not None:
            env_doc = rt.get("env")
            if not isinstance(env_doc, dict) or not all(
                isinstance(k, str) and k.strip() and isinstance(v, str)
                for k, v in env_doc.items()
            ):
                problems.append("runtime.env 必须是字符串键值对对象")

        if (
            not is_storage
            and "config_schema" in manifest
            and manifest.get("config_schema") is not None
        ):
            # config_schema 的 driver_type 契约仅定义于 Storage；MediaProcessing 暂不接受。
            problems.append(f"{managed_label} 暂不支持 config_schema")
        elif "config_schema" in manifest and manifest.get("config_schema") is not None:
            cs = manifest.get("config_schema")
            if not isinstance(cs, str) or not cs.strip():
                problems.append("config_schema 必须是非空字符串路径")
            else:
                try:
                    config_schema_path = normalize_rel_path(
                        cs, allow_dot=False, field_name="config_schema"
                    )
                except ValueError as e:
                    problems.append(str(e))
                else:
                    if ctx is not None:
                        if not ctx.has_file(config_schema_path):
                            problems.append(f"config_schema {cs!r} 在 ZIP 内不存在")
                        else:
                            _validate_config_schema(
                                config_schema_path,
                                ctx.read(config_schema_path),
                                storage_meta.get("storage_type") or "",
                                problems,
                            )
        if is_storage and not manifest.get("config_schema"):
            problems.append("Storage 插件必须声明 config_schema")

    # icon 路径与图标校验
    icon_name = None
    icon_sha256 = None
    raw_icon = manifest.get("icon")
    if raw_icon is not None and raw_icon != "":
        if not isinstance(raw_icon, str):
            problems.append("manifest icon 必须是字符串")
        else:
            try:
                icon_name = normalize_rel_path(raw_icon, allow_dot=False, field_name="icon")
            except ValueError as e:
                problems.append(str(e))
    elif ctx is not None and ctx.has_file("icon.png"):
        icon_name = "icon.png"
    if icon_name is not None and ctx is not None:
        if not ctx.has_file(icon_name):
            problems.append(f"manifest 声明的图标 {raw_icon!r} 不在 ZIP 内")
        else:
            icon_bytes = ctx.read(icon_name)
            icon_problem = registry_icon_problem(icon_name, icon_bytes)
            if icon_problem:
                problems.append(f"图标 {icon_name!r} 不合规：{icon_problem}")
            else:
                icon_sha256 = hashlib.sha256(icon_bytes).hexdigest()

    if problems:
        raise RegistryRuleError("package ZIP manifest mismatch: " + "; ".join(problems))

    return {
        "id": raw_id,
        "version": raw_version,
        "name": raw_name,
        "type": raw_type,
        "mode": raw_mode,
        "schema_version": 1,
        "protocol_version": protocol_version,
        "kind": "expand",
        "storage_type": storage_meta.get("storage_type"),
        "storage_protocol_version": storage_meta.get("storage_protocol_version"),
        "media_protocol_version": storage_meta.get("media_protocol_version"),
        "transport": storage_meta.get("transport"),
        "compatibility": compat,
        "icon_name": icon_name,
        "icon_sha256": icon_sha256,
        "config_schema": config_schema_path,
    }


def validate_package_zip(
    data: bytes,
    *,
    plugin_id=None,
    version=None,
    reg_type=None,
    reg_name=None,
    reg_mode=None,
    legacy_exempt: bool = False,
):
    """完整校验候选 ZIP；返回 (manifest, info)。"""
    if not isinstance(data, (bytes, bytearray)):
        raise RegistryRuleError("package ZIP 数据无效")
    if len(data) > MAX_ARTIFACT_BYTES:
        raise RegistryRuleError("package ZIP: 大小超过 512 MiB")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise RegistryRuleError(f"package ZIP: 不是合法 ZIP（{e}）") from e
    with zf:
        container_problems = _zip_container_problems(zf, compressed_size=len(data))
        if container_problems:
            raise RegistryRuleError("package ZIP: " + "; ".join(container_problems))
        ctx = _ZipContext(zf)
        if "manifest.json" not in ctx.files:
            raise RegistryRuleError("package ZIP: manifest.json missing at ZIP root")
        manifest_info = ctx.files["manifest.json"]
        if manifest_info.file_size > MAX_MANIFEST_BYTES:
            raise RegistryRuleError("package ZIP: manifest.json 超过 256 KiB")
        raw_manifest = ctx.read("manifest.json")
        if len(raw_manifest) > MAX_MANIFEST_BYTES:
            raise RegistryRuleError("package ZIP: manifest.json 超过 256 KiB")
        try:
            manifest = json.loads(raw_manifest.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise RegistryRuleError(f"package ZIP: manifest.json 解析失败：{e}") from e
        if not isinstance(manifest, dict):
            raise RegistryRuleError("package ZIP: manifest.json 根节点必须是对象")
        info = validate_manifest(
            manifest,
            plugin_id=plugin_id,
            version=version,
            reg_type=reg_type,
            reg_name=reg_name,
            reg_mode=reg_mode,
            legacy_exempt=legacy_exempt,
            ctx=ctx,
        )
        info["names"] = list(ctx.names)
        return manifest, info


def extract_manifest_info(manifest: dict) -> dict:
    """从已校验的 Manifest 提取 info（无 ZIP 上下文；仅用于登记侧比对）。"""
    storage_meta = empty_managed_meta()
    if manifest.get("type") in MANAGED_TYPES:
        problems: list[str] = []
        storage_meta = _extract_managed_meta(manifest, manifest.get("type"), problems)
    compat = _manifest_compat(manifest, [])
    return {
        "id": manifest.get("id"),
        "version": manifest.get("version"),
        "name": manifest.get("name"),
        "type": manifest.get("type"),
        "mode": manifest.get("mode"),
        "schema_version": manifest.get("schema_version"),
        "protocol_version": manifest.get("protocol_version"),
        "storage_type": storage_meta.get("storage_type"),
        "storage_protocol_version": storage_meta.get("storage_protocol_version"),
        "media_protocol_version": storage_meta.get("media_protocol_version"),
        "transport": storage_meta.get("transport"),
        "compatibility": compat,
        "icon_name": manifest.get("icon"),
        "icon_sha256": None,
    }


def normalize_registration_storage(entry: dict):
    """归一化登记版本条目的 Storage 字段，返回 (meta, problems)。"""
    problems: list[str] = []
    meta = empty_managed_meta()
    if not isinstance(entry, dict):
        return meta, ["版本条目必须是映射"]
    if "storage_drivers" in entry:
        problems.append("旧 storage_drivers 数组不再接受")
    if "media_protocol_version" in entry and entry.get("media_protocol_version") is not None:
        try:
            meta["media_protocol_version"] = normalize_media_protocol_version(
                entry.get("media_protocol_version")
            )
        except ValueError as e:
            problems.append(str(e))
    if "storage_type" in entry and entry.get("storage_type") is not None:
        try:
            meta["storage_type"] = normalize_storage_type(entry.get("storage_type"))
        except ValueError as e:
            problems.append(str(e))
    if "storage_protocol_version" in entry and entry.get("storage_protocol_version") is not None:
        try:
            meta["storage_protocol_version"] = normalize_storage_protocol_version(
                entry.get("storage_protocol_version")
            )
        except ValueError as e:
            problems.append(str(e))
    if "transport" in entry and entry.get("transport") is not None:
        try:
            meta["transport"] = normalize_transport(entry.get("transport"))
        except ValueError as e:
            problems.append(str(e))
    return meta, problems


def first_storage_diff(meta_a: dict, meta_b: dict) -> str | None:
    for key in MANAGED_META_KEYS:
        if meta_a.get(key) != meta_b.get(key):
            return f"{key}: {meta_a.get(key)!r} != {meta_b.get(key)!r}"
    return None


def normalize_asset_bound(raw, *, field_name: str) -> SemVer | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} 必须是字符串或空值")
    if raw.strip() != raw:
        raise ValueError(f"{field_name}={raw!r} 禁止首尾空白")
    sv = parse_strict_semver(raw)
    if sv is None:
        raise ValueError(
            f"{field_name}={raw!r} 不是严格 SemVer（禁止 v 前缀、+build、首尾空白）"
        )
    return sv


def validate_bound_pair(min_raw, max_raw, *, label: str) -> list[str]:
    problems: list[str] = []
    try:
        lo = normalize_asset_bound(min_raw, field_name=f"{label} min_service_version")
    except ValueError as e:
        problems.append(str(e))
        lo = None
    try:
        hi = normalize_asset_bound(max_raw, field_name=f"{label} max_service_version")
    except ValueError as e:
        problems.append(str(e))
        hi = None
    if lo is not None and hi is not None and compare_semver(lo, hi) > 0:
        problems.append(f"{label} 的 min_service_version 大于 max_service_version")
    return problems


CATALOG_METADATA_KEYS = ("description", "author", "homepage")


def catalog_metadata(data: dict) -> dict:
    """写入签名目录的展示元数据（目录构建与修订检查共用同一规范化）。"""
    out = {}
    for key in CATALOG_METADATA_KEYS:
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()
    return out


# 撤销规则以宿主（lumichera_service core/app/registry_policy.go）的解析为准：
# 任何一条规则不合法，宿主都会拒绝整份 revocations.json。
REVOCATION_SCOPES = ("plugin", "version", "sha256")
# plugin_id 不在其中：它由登记文件决定，规则内填写会覆盖目录构建写入的值。
REVOCATION_RULE_KEYS = ("id", "scope", "version_range", "sha256", "reason")
_RANGE_OPERATORS = (">=", "<=", "==", ">", "<", "=")
_HOST_INT_MAX = 2**63 - 1  # 宿主用 Go strconv.Atoi 解析版本号数字段


def is_host_plugin_id(value) -> bool:
    """宿主 IsValidAppID 的约束。"""
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value) is not None
        and value != "."
        and ".." not in value
    )


def version_range_problem(expr: str) -> str | None:
    """逗号分隔的 AND 子句；不得含空白，运算符可省略（精确匹配），版本须为严格 SemVer。"""
    if any(ch.isspace() for ch in expr):
        return f"version_range {expr!r} 不得含空白"
    for clause in expr.split(","):
        for op in _RANGE_OPERATORS:
            if clause.startswith(op):
                clause = clause[len(op):]
                break
        sv = parse_strict_semver(clause)
        if sv is None:
            return f"version_range {expr!r} 语法无效（示例：'>=1.0.0,<1.0.3'）"
        if max(sv.major, sv.minor, sv.patch) > _HOST_INT_MAX:
            return f"version_range {expr!r} 的版本号数值超出宿主可解析范围"
    return None


def revocation_rule_problems(rule: dict) -> list[str]:
    """单条撤销规则的问题列表（ID 唯一性由调用方检查）。"""
    problems: list[str] = []
    rid = rule.get("id")
    if not isinstance(rid, str) or not rid or rid != rid.strip():
        problems.append("撤销规则缺少非空且无首尾空白的字符串 id")
    label = f"撤销规则 {rid!r}"
    if "lifts" in rule:
        problems.append("撤销规则不支持 lifts 字段，请改用顶层 revocation_releases 列表")
    unknown = sorted(str(k) for k in rule if k not in (*REVOCATION_RULE_KEYS, "lifts"))
    if unknown:
        problems.append(
            f"{label} 含不支持的字段 {', '.join(unknown)}"
            f"（仅允许 {', '.join(REVOCATION_RULE_KEYS)}）"
        )

    # 宿主按字段是否出现判断：不适用的字段即使为空也必须省略。
    scope = rule.get("scope")
    if scope not in REVOCATION_SCOPES:
        problems.append(f"{label} 的 scope 必须是 plugin / version / sha256")
    else:
        required, allowed = {
            "plugin": ((), ()),
            "version": (("version_range",), ("version_range",)),
            "sha256": (("sha256",), ("sha256", "version_range")),
        }[scope]
        for key in ("version_range", "sha256"):
            if key not in rule:
                if key in required:
                    problems.append(f"{label} (scope={scope}) 缺少 {key}")
                continue
            val = rule[key]
            if key not in allowed:
                problems.append(f"{label} (scope={scope}) 不得出现 {key} 字段（空值也不行）")
            elif not isinstance(val, str) or not val:
                problems.append(f"{label} 的 {key} 出现时必须是非空字符串")
            elif key == "sha256":
                if not SHA256_RE.fullmatch(val):
                    problems.append(f"{label} 的 sha256 不是 64 位小写十六进制")
            else:
                problem = version_range_problem(val)
                if problem:
                    problems.append(f"{label}：{problem}")

    reason = rule.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        problems.append(f"{label} 缺少非空的公开原因 reason")
    return problems


def check_artifact_range(
    asset_min_raw,
    asset_max_raw,
    compat: dict,
    *,
    has_transport: bool,
    label: str = "",
) -> list[str]:
    """核对制品兼容区间是包内 compatibility 的子集与托管 transport 下界。

    ``has_transport`` 为真表示托管 gRPC 类型（Storage / MediaProcessing）。
    """
    problems: list[str] = []
    prefix = f"{label} " if label else ""
    try:
        asset_min = normalize_asset_bound(asset_min_raw, field_name="min_service_version")
    except ValueError as e:
        problems.append(f"{prefix}{e}")
        asset_min = None
    try:
        asset_max = normalize_asset_bound(asset_max_raw, field_name="max_service_version")
    except ValueError as e:
        problems.append(f"{prefix}{e}")
        asset_max = None
    if asset_min is not None and asset_max is not None and compare_semver(asset_min, asset_max) > 0:
        problems.append(f"{prefix}制品 min_service_version 大于 max_service_version")
    compat_min = compat.get("min") if isinstance(compat, dict) else None
    compat_max = compat.get("max") if isinstance(compat, dict) else None
    if compat_min is not None:
        if asset_min is None:
            problems.append(f"{prefix}制品未声明 min_service_version，超出包内 compatibility 下界")
        elif compare_semver(asset_min, compat_min) < 0:
            problems.append(f"{prefix}制品 min_service_version 低于包内 compatibility 下界")
    if compat_max is not None:
        if asset_max is None:
            problems.append(f"{prefix}制品未声明 max_service_version，超出包内 compatibility 上界")
        elif compare_semver(asset_max, compat_max) > 0:
            problems.append(f"{prefix}制品 max_service_version 高于包内 compatibility 上界")
    if has_transport:
        floor = SemVer(1, 5, 0)
        if asset_min is None:
            problems.append(f"{prefix}托管制品必须声明 min_service_version（>= 1.5.0）")
        else:
            if compare_semver(asset_min, floor) < 0:
                problems.append(f"{prefix}托管制品 min_service_version 必须 >= 1.5.0")
            if compat_min is None:
                problems.append(
                    f"{prefix}声明 transport 时必须提供 manifest.compatibility.min_service_version"
                )
            elif compare_semver(asset_min, compat_min) != 0:
                problems.append(
                    f"{prefix}制品 min_service_version 与 "
                    f"manifest.compatibility.min_service_version 不一致"
                )
    return problems


def interval_overlaps(assets: list[dict]):
    """同 (os, arch) 的宿主闭区间是否交叠（含相接端点）；空边界为无界。"""
    groups: dict[tuple, list] = {}
    for a in assets:
        if not isinstance(a, dict):
            continue
        groups.setdefault((a.get("os"), a.get("arch")), []).append(a)
    for key, items in groups.items():
        spans = []
        for a in items:
            try:
                lo = normalize_asset_bound(
                    a.get("min_service_version"), field_name="min_service_version"
                )
            except ValueError:
                lo = None
            try:
                hi = normalize_asset_bound(
                    a.get("max_service_version"), field_name="max_service_version"
                )
            except ValueError:
                hi = None
            spans.append((lo, hi, a.get("file")))
        # 无界下界排最前
        spans.sort(
            key=lambda x: (
                0,
                SemVer(0, 0, 0),
            )
            if x[0] is None
            else (1, x[0])
        )
        for i in range(1, len(spans)):
            prev_lo, prev_hi, prev_file = spans[i - 1]
            cur_lo, cur_hi, cur_file = spans[i]
            # prev 与 cur 交叠当且仅当 prev_hi 无界或 cur_lo 无界或 prev_hi >= cur_lo
            if prev_hi is None or cur_lo is None or compare_semver(prev_hi, cur_lo) >= 0:
                return key, prev_file, cur_file
    return None


def resolve_release_bound(rec: dict, new_field: str, old_field: str, *, v1: bool):
    """V1 release-assets 字段优先级：新版字段存在即用，否则回退旧字段。"""
    if new_field in rec:
        return rec.get(new_field)
    if v1 and old_field in rec:
        return rec.get(old_field)
    return None


_REGISTRATION_ASSET_FIELDS = (
    "file",
    "asset_id",
    "sha256",
    "size",
    "download_url",
    "os",
    "arch",
    "min_service_version",
    "max_service_version",
)


def validate_registration_version(
    v: dict,
    *,
    plugin_id,
    repo,
    reg_type,
    legacy_exempt: bool | None = None,
):
    """校验单个登记版本条目；返回 (problems, meta)。"""
    problems: list[str] = []
    meta = {"legacy_exempt": False, **empty_managed_meta()}
    if not isinstance(v, dict):
        return ["版本条目必须是映射"], meta

    raw_ver = v.get("version")
    if not isinstance(raw_ver, str):
        problems.append(f"版本号 {raw_ver!r} 必须是字符串")
        ver = str(raw_ver) if raw_ver is not None else ""
        ver_ok = False
    else:
        ver = raw_ver
        ver_ok = True
    m = STRICT_SEMVER_RE.fullmatch(ver) if ver_ok else None
    if ver_ok and not m:
        problems.append(f"版本 {ver!r} 不是严格 SemVer（禁止 v 前缀、+build、首尾空白）")
    if ver_ok and "+" in ver:
        problems.append(f"版本 {ver} 含 +build 元数据，新 Registry 拒绝")
    has_prerelease = bool(m and m.group(4) is not None)
    if "prerelease" in v and not isinstance(v.get("prerelease"), bool):
        problems.append(f"版本 {ver} 的 prerelease 必须是布尔值")
    elif bool(v.get("prerelease")) != has_prerelease and m:
        problems.append(f"版本 {ver} 的预发布后缀与 prerelease 标记不符")
    if "approved" in v and not isinstance(v.get("approved"), bool):
        problems.append(f"版本 {ver} 的 approved 必须是布尔值")

    tag = v.get("tag")
    if not isinstance(tag, str) or tag != f"v{ver}":
        problems.append(f"{ver} 的 tag {tag!r} 与版本不一致（应为 v{ver}）")

    commit_sha = v.get("commit_sha")
    if not isinstance(commit_sha, str) or not commit_sha.strip():
        problems.append(f"{ver} 缺少 commit_sha（必须是非空字符串）")
    release_id = v.get("release_id")
    if not is_strict_int(release_id) or release_id <= 0:
        problems.append(f"{ver} 的 release_id 必须是正整数")

    mode = v.get("mode")
    if not isinstance(mode, str) or mode not in MODES:
        problems.append(f"{ver} 的 mode 必须是 managed 或 external")
        mode_ok = False
    else:
        mode_ok = True

    if legacy_exempt is None:
        legacy_exempt = is_legacy_exempt(
            plugin_id, ver, v, v.get("assets"), reg_type=reg_type
        )
    meta["legacy_exempt"] = bool(legacy_exempt)

    if isinstance(reg_type, str) and reg_type not in TYPE_MODE:
        # 顶层类型错误由 check_file 统一报告；这里避免重复。
        pass
    elif isinstance(reg_type, str) and mode_ok:
        if not legacy_exempt:
            if reg_type not in MANAGED_TYPES and mode == "managed":
                problems.append(
                    f"{ver}：ErrManagedNonStorage：非 Storage / MediaProcessing 类型 "
                    f"{reg_type} 不得声明 managed"
                )
            elif reg_type in MANAGED_TYPES and mode != "managed":
                problems.append(f"{ver}：{reg_type} 类型仅支持 managed 模式")
            elif mode != TYPE_MODE[reg_type]:
                problems.append(
                    f"{ver}：类型 {reg_type} 必须使用 {TYPE_MODE[reg_type]} 模式"
                )

    # Storage 版本级字段
    storage_meta, storage_problems = normalize_registration_storage(v)
    problems.extend(f"{ver}：{p}" for p in storage_problems)
    required_fields = {
        "Storage": ("storage_type", "storage_protocol_version", "transport"),
        "MediaProcessing": ("media_protocol_version", "transport"),
    }.get(reg_type if isinstance(reg_type, str) else "", ())
    if required_fields:
        for field in required_fields:
            if field not in v or v.get(field) is None:
                problems.append(f"{ver}：{reg_type} 版本必须声明 {field}")
        for field in MANAGED_META_KEYS:
            if field in required_fields:
                if storage_meta[field] is not None:
                    meta[field] = storage_meta[field]
            elif field in v:
                problems.append(f"{ver}：{reg_type} 版本不得声明 {field}")
    else:
        for field in MANAGED_META_KEYS:
            if field in v:
                problems.append(f"{ver}：非 Storage / MediaProcessing 版本不得声明 {field}")

    # 制品
    assets = v.get("assets")
    if not isinstance(assets, list) or not assets:
        problems.append(f"{ver} 没有制品")
        assets = []
    files = []
    for a in assets:
        if not isinstance(a, dict):
            problems.append(f"{ver} 制品条目必须是映射")
            continue
        for field in _REGISTRATION_ASSET_FIELDS:
            if field not in a:
                problems.append(f"{ver} 制品缺少字段 {field}（空边界也要显式声明）")
        fname = a.get("file")
        if not is_valid_zip_filename(fname):
            problems.append(f"{ver} 制品 file {fname!r} 必须是纯文件名且以 .zip 结尾")
        files.append(fname)

        sha = a.get("sha256")
        if not is_valid_sha256_hex(sha):
            problems.append(f"{ver} 制品 {fname} 的 sha256 不是 64 位小写十六进制")
        size = a.get("size")
        if not is_strict_int(size) or size <= 0 or size > MAX_ARTIFACT_BYTES:
            problems.append(f"{ver} 制品 {fname} 的 size 必须是 1..512 MiB 的整数")
        asset_id = a.get("asset_id")
        if not is_strict_int(asset_id) or asset_id <= 0:
            problems.append(f"{ver} 制品 {fname} 的 asset_id 必须是正整数")

        if isinstance(repo, str) and isinstance(tag, str) and is_valid_zip_filename(fname):
            expected_url = f"https://github.com/{repo}/releases/download/{tag}/{fname}"
            if a.get("download_url") != expected_url:
                problems.append(
                    f"{ver} 制品 {fname} 的 download_url 必须是 {expected_url!r}（无查询串）"
                )

        os_val = a.get("os")
        arch_val = a.get("arch")
        if not is_valid_platform_token(os_val):
            problems.append(f"{ver} 制品 {fname} 的 os {os_val!r} 必须是小写 token（1–32 字符）")
        if not is_valid_platform_token(arch_val):
            problems.append(f"{ver} 制品 {fname} 的 arch {arch_val!r} 必须是小写 token（1–32 字符）")
        if mode == "managed":
            if os_val == "any":
                problems.append(f"{ver} 是 managed 制品，必须指定具体 os（{fname}）")
            if arch_val == "any":
                problems.append(f"{ver} 是 managed 制品，必须指定具体 arch（{fname}）")
        elif mode == "external":
            if os_val == "any" and arch_val != "any":
                problems.append(f"{ver} 制品 {fname} 是 os=any 搭配具体 arch，拒绝")
            if arch_val == "any" and os_val != "any":
                problems.append(f"{ver} 制品 {fname} 是 arch=any 搭配具体 os，拒绝")
        if os_val == "any" or arch_val == "any":
            if mode != "external":
                problems.append(f"{ver} 制品 {fname} 的 any/any 仅允许 external")

        problems.extend(
            f"{ver} 制品 {fname}：{p}"
            for p in validate_bound_pair(
                a.get("min_service_version"),
                a.get("max_service_version"),
                label="制品",
            )
        )
        if isinstance(reg_type, str) and reg_type in MANAGED_TYPES:
            try:
                lo = normalize_asset_bound(
                    a.get("min_service_version"), field_name="min_service_version"
                )
            except ValueError:
                lo = None
            if lo is None or compare_semver(lo, SemVer(1, 5, 0)) < 0:
                problems.append(
                    f"{ver} 制品 {fname} 的 min_service_version 必须非空且 >= 1.5.0"
                )
    if len(files) != len(set(files)):
        problems.append(f"{ver} 的制品 file 重复（必须唯一匹配附件）")
    overlap = interval_overlaps([a for a in assets if isinstance(a, dict)])
    if overlap:
        key, f1, f2 = overlap
        problems.append(f"{ver} 平台 {key} 的宿主闭区间交叠：{f1} 与 {f2}")

    return problems, meta


def canonical_storage_meta(entry: dict) -> dict:
    """登记/候选条目的托管元数据归一化（用于比较；非法时保守回退原值）。"""
    if not isinstance(entry, dict):
        return empty_managed_meta()
    meta, _problems = normalize_registration_storage(entry)
    for key in MANAGED_META_KEYS:
        if meta.get(key) is None and entry.get(key) is not None:
            meta[key] = entry.get(key)
    return meta
