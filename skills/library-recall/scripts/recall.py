"""Compatibility entry point. The maintained implementation lives in omnirealm-recall."""
from pathlib import Path
import runpy

implementation = Path(__file__).resolve().parents[2] / "omnirealm-recall/scripts/recall.py"
if not implementation.is_file():
    raise SystemExit("旧命令需要同级的 omnirealm-recall 技能，请安装完整目录。")
api = runpy.run_path(str(implementation))
lookup, main = (api[name] for name in ('lookup', 'main'))

if __name__ == "__main__":
    main()
