"""Read-only lookup for the library's single-line Markdown properties. Python 3.9+."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import unicodedata

SECTIONS = {"01 个人", "02 学业", "03 工作与实习", "04 项目", "05 专题知识", "06 生活", "07 思考与决策"}
MEMORY = {"08 AI 长期记忆", "02 AI 长期记忆"}
NOTES = {"source", "project", "decision", "knowledge", "experience", "course", "repository"}
TYPES = {"用户更正": "correction", "回答偏好": "preference", "已验证的方法": "method",
         "用户画像": "profile"}
MAX_BYTES = 2 * 1024 * 1024


def fold(text):
    return unicodedata.normalize("NFC", text).casefold()


def location(root, relative):
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(p.startswith(".") for p in parts):
        raise ValueError("请指定库内相对路径，不允许整库、隐藏路径或上级路径")
    normalized = tuple(unicodedata.normalize("NFC", p) for p in parts)
    if normalized[0] == "01 常规知识":
        normalized = normalized[1:]
        if not normalized or normalized[0] not in SECTIONS:
            raise ValueError("旧库须指定具体知识分类")
    memory = normalized[0] in MEMORY
    if memory:
        if len(normalized) < 2 or normalized[1] not in TYPES:
            raise ValueError("长期记忆须指定可用的子分类")
    elif normalized[0] not in SECTIONS:
        raise ValueError("只允许资料分类或指定的长期记忆子分类")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("不读取符号链接")
    if not path.exists() or (not path.is_dir() and path.suffix != ".md"):
        raise ValueError("请核对指定的目录或 Markdown 文件")
    return path, TYPES[normalized[1]] if memory else None


def files(path):
    if path.is_symlink() or path.name.startswith("."):
        return
    if path.is_dir():
        for item in sorted(path.iterdir()):
            yield from files(item)
    elif path.suffix == ".md" and path.is_file():
        yield path


def parse(text):
    """Accept only flat template properties, never execute YAML tags or aliases."""
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise ValueError
    props = {}
    for i, line in enumerate(lines[1:], 1):
        if line == "---":
            return props, list(enumerate(lines[i + 1:], i + 2))
        if not line.strip() or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", key) or key in props:
            raise ValueError
        value = value.strip()
        if value.startswith('"'):
            value = json.loads(value)
        elif value.startswith("'"):
            if len(value) < 2 or not value.endswith("'"):
                raise ValueError
            value = value[1:-1].replace("''", "'")
        elif key not in ("tags", "related_ids") and value.startswith(("*", "&", "!", ">", "|", "[", "{")):
            raise ValueError
        props[key] = value.strip()
    raise ValueError


def valid_memory(meta, scope, today):
    if not scope or meta.get("scope") != scope or meta.get("status") != "confirmed":
        return False
    if not meta.get("source") or "valid_until" not in meta or "supersedes" not in meta:
        return False
    until = meta["valid_until"]
    return date.fromisoformat(meta["created"]) <= today and (not until or date.fromisoformat(until) >= today)


def lookup(root, within, query="", scope="", limit=6):
    root = Path(root).expanduser()
    if root.is_symlink() or not root.is_dir() or not (root / "90 模板").is_dir():
        raise ValueError("请指定实际的 Library 目录")
    if not within or not 1 <= limit <= 20:
        raise ValueError("请指定检索范围。返回条数应为 1 到 20")
    root = root.resolve()
    terms = set(fold(query).split())
    scope = scope.strip()
    targets = [location(root, part) for part in within]
    for _, kind in targets:
        if kind in (None, "profile") and not terms:
            raise ValueError("查找知识或画像导航需要关键词或编号")
        if kind not in (None, "profile") and not scope:
            raise ValueError("读取记忆需要明确指定任务范围")
    seen, replaced, matches = set(), set(), []
    ids = Counter()
    incomplete = False
    today = date.today()
    for path, kind in targets:
        for file in files(path):
            if file in seen:
                continue
            seen.add(file)
            try:
                with file.open("rb") as stream:
                    raw = stream.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ValueError
                meta, lines = parse(raw.decode("utf-8-sig"))
                if meta.get("visibility", "private") not in ("private", "shareable"):
                    continue
                ident, record_type = meta["id"], meta["type"]
                if not ident or (kind and kind != record_type) or (not kind and record_type not in NOTES):
                    continue
                memory = kind in ("preference", "correction", "method")
                if memory and meta.get("scope") != scope:
                    continue
                ids[ident] += 1
                if memory:
                    # A previously confirmed replacement must not resurrect its predecessor.
                    if meta.get("status") in ("confirmed", "expired", "superseded", "withdrawn") and meta.get("supersedes"):
                        replaced.add(meta["supersedes"])
                    if not valid_memory(meta, scope, today):
                        continue
                elif meta["status"] not in (("active",) if kind else ("active", "draft")):
                    continue
                title = file.stem
                headings = [(n, line) for n, line in lines if line.startswith("# ")]
                if kind == "profile":
                    lines = headings
                haystack = fold(" ".join([ident, title, meta.get("tags", "")] + [s for _, s in lines]))
                if not memory and not all(t in haystack for t in terms):
                    continue
                score = sum(8 * (t in fold(title)) + (t in haystack) for t in terms)
                priority = {"correction": 4, "preference": 3, "method": 2}.get(record_type, 1)
                if fold(ident) in terms:
                    score += 100
                if meta["status"] == "draft":
                    priority = 0
                if not lines:
                    continue
                # Prefer a supporting line over repeating a filename or heading.
                evidence = [(n, line) for n, line in lines if line.strip() and not line.startswith("#")]
                number, snippet = max(evidence or lines,
                                      key=lambda pair: sum(t in fold(pair[1]) for t in terms))
                hit = dict(id=ident, type=record_type, status=meta["status"],
                           path=file.relative_to(root).as_posix(), line=number,
                           source=meta.get("source", "")[:180])
                if kind == "profile":
                    hit["navigation_only"] = True
                else:
                    hit["excerpt"] = snippet[:180]
                if memory:
                    hit["scope"] = scope
                    hit["valid_until"] = meta["valid_until"]
                matches.append((priority, score, hit))
            except (OSError, KeyError, ValueError):
                incomplete = True
    matches.sort(key=lambda v: (-v[0], -v[1], v[2]["path"]))
    hits = [hit for _, _, hit in matches if ids[hit["id"]] == 1 and hit["id"] not in replaced]
    return {"results": hits[:limit], "more": len(hits) > limit,
            "needs_review": incomplete or any(n > 1 for n in ids.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--within", action="append", required=True)
    parser.add_argument("--query", default="")
    parser.add_argument("--scope", default="")
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args()
    try:
        result = lookup(args.library, args.within, args.query, args.scope, args.limit)
    except ValueError as exc:
        parser.exit(1, str(exc) + "\n")
    except OSError:
        parser.exit(1, "无法访问指定范围，请核对本机权限。\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
