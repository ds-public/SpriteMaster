"""CLI の入口。sm.bat から `-m sprite_master` で呼び出す。"""

from .bootstrap import main

if __name__ == "__main__":
    raise SystemExit(main())
