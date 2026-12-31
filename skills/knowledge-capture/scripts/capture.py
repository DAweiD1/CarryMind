"""Create private Markdown candidates and list outstanding reviews. Python 3.9+."""
import argparse
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import sys
import tempfile

KINDS = {"知识", "项目", "决定", "想法", "偏好", "更正", "方法", "侧写"}
FIELDS = {"source", "topic", "kind", "summary", "scope"}
PREFIX = "拾取-"


def locate(root):
    root = root.expanduser()
    if root.is_symlink():
        raise ValueError("请指定 Library 实际目录")
    root = root.resolve(strict=True)
    if any(p.is_symlink() for p in root.iterdir()):
        raise ValueError("库根有符号链接，请先核对")
    memories = [p for p in root.iterdir() if p.name.endswith(" AI 长期记忆") and p.is_dir()]
    if len(memories) != 1 or not (root / "90 模板").is_dir():
        raise ValueError("未找到唯一的 AI 长期记忆分区和模板目录")
    boxes = [root / parent / "00 收件箱" for parent in ("", "01 常规知识")]
    if any(p.is_symlink() for p in boxes) or sum(p.is_dir() for p in boxes) != 1:
        raise ValueError("须有唯一的收件箱，不能跨符号链接")
    parent = next(p for p in boxes if p.is_dir()) / "临时记录"
    queue = parent / "对话拾取"
    for path in (parent, queue):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError("候选目录异常")
    if not parent.is_dir():
        raise ValueError("缺少临时记录目录")
    return root, queue


def read_header(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("候选文件异常")
    with path.open(encoding="utf-8") as stream:
        if stream.readline().strip() != "---":
            raise ValueError("缺少属性")
        data = {}
        for line in stream:
            if line.strip() == "---":
                break
            key, sep, value = line.partition(":")
            if not sep or key in data:
                raise ValueError("属性异常")
            value = value.strip()
            data[key] = json.loads(value) if value.startswith('"') else value
        else:
            raise ValueError("属性不完整")
    if (data.get("status") not in ("inbox", "archived") or not data.get("id")
            or data.get("type") != "inbox" or not data.get("source") or not data.get("topic")
            or data.get("visibility") != "private"):
        raise ValueError("请核对候选属性")
    return data


def add(root, queue, record):
    if not isinstance(record, dict) or set(record) != FIELDS:
        raise ValueError("需要 source、topic、kind、summary、scope 五个字段")
    if any(not isinstance(v, str) or not v.strip() or len(v.splitlines()) > 1
           or len(v) > 1000 for v in record.values()):
        raise ValueError("字段须为简短的非空单行文字")
    record = {k: v.strip() for k, v in record.items()}
    if record["kind"] not in KINDS:
        raise ValueError("未知类别")
    key = json.dumps([record["source"], record["topic"]], ensure_ascii=False)
    token = hashlib.sha256(key.encode()).hexdigest()[:24]
    title = PREFIX + token
    path = queue / (title + ".md")
    now = datetime.now().astimezone()
    fields = dict(id=f"CM-{now:%Y%m%d-%H%M%S%f}"[:-3] + "-" + token[:8],
                  created=now.date().isoformat(), type="inbox", status="inbox",
                  visibility="private", tags=["对话拾取", record["kind"]],
                  source=record["source"], topic=record["topic"], scope=record["scope"])
    attrs = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in fields.items())
    body = (f"---\n{attrs}---\n\n# {title}\n\n## 随手记下\n\n"
            f"{record['topic']}\n\n{record['summary']}\n\n## 以后用它做什么\n\n"
            f"复核后按「{record['kind']}」归类。范围为{record['scope']}。\n")
    queue.mkdir(exist_ok=True, mode=0o700)
    # Publish a complete file once, even if two agents submit the same source.
    with tempfile.NamedTemporaryFile(dir=queue, mode="w", encoding="utf-8") as tmp:
        tmp.write(body)
        tmp.flush()
        try:
            os.link(tmp.name, path)
            result = "created"
        except FileExistsError:
            previous = read_header(path)
            if previous["source"] != fields["source"] or previous.get("topic") != fields["topic"]:
                raise ValueError("旧记录与来源或主题不符，未覆盖")
            heading = "\n# " + title + "\n"
            old_body = path.read_text(encoding="utf-8").partition(heading)[2]
            same = old_body == body.partition(heading)[2] and previous["status"] == "inbox"
            result = "existing" if same else "compare"
    return {"result": result, "path": str(path.relative_to(root))}


def review(root, queue):
    result = {"pending": [], "invalid": [], "archived": 0}
    if queue.is_dir():
        for path in sorted(p for p in queue.iterdir() if p.suffix == ".md"):
            rel = str(path.relative_to(root))
            try:
                item = read_header(path)
            except (OSError, ValueError):
                result["invalid"].append(rel)
                continue
            if item["status"] == "archived":
                result["archived"] += 1
            else:
                result["pending"].append(rel)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["add", "review"])
    parser.add_argument("--library", type=Path, required=True)
    args = parser.parse_args()
    try:
        root, queue = locate(args.library)
        result = review(root, queue) if args.action == "review" else add(root, queue, json.load(sys.stdin))
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"操作未完成，请核对输入和目录。{exc}\n")


if __name__ == "__main__":
    main()
