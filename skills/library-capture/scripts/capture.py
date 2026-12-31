"""Compatibility entry point. The maintained implementation lives in omnirealm-capture."""
from pathlib import Path
import runpy

implementation = Path(__file__).resolve().parents[2] / "omnirealm-capture/scripts/capture.py"
if not implementation.is_file():
    raise SystemExit("旧命令需要同级的 omnirealm-capture 技能，请安装完整目录。")
api = runpy.run_path(str(implementation))
locate, add, review, main = (api[name] for name in ('locate', 'add', 'review', 'main'))

if __name__ == "__main__":
    main()
