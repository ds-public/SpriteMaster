"""AI の作業状態。GUI と AI の間で編集権を受け渡すための目印で、編集権そのものは OS のロックが守る。

動作は基本仕様書第 6 章の「AI の作業中の画面ロック」に従う。
"""

from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import json
import time
import uuid

from ..core.model import Problem
from . import working
from .locking import lock
from .transactions import replace as write_file
from .workspace import safe

IDLE, REQUESTED, ACTIVE, REFUSED, RELEASED, EXPIRED = "idle", "requested", "active", "refused", "released", "expired"
# AI のコマンドがこの秒数途絶えたら、中断したものとして扱う
TIMEOUT = 300
# GUI の応答を待つ秒数。人が未保存の変更の扱いを選ぶ時間を含む。要求したまま終了した AI の記録は、少し余裕をみて無効にする
WAIT = 90
MAXIMUM_TEXT = 200


@dataclass(frozen=True)
class Work:
    state: str = IDLE
    text: str = ""
    started: float = 0
    updated: float = 0
    token: str = ""
    reason: str = ""

    # 時計が戻された場合も、いつかは途絶えたと判断できるよう差の大きさを使う
    @property
    def elapsed(self):
        return abs(time.time()-self.started)

    @property
    def quiet(self):
        return abs(time.time()-self.updated)


def _path(root):
    return safe(root, ".SpriteMaster/Work.json")


def _load(root):
    """壊れた記録は作業なしとみなす。編集権は OS のロックで守られている。"""
    try:
        data = json.loads(_path(root).read_bytes())
        work = Work(*(kind(data[key]) for key, kind in Work.__annotations__.items()))
    except (OSError, ValueError, KeyError, TypeError):
        return Work()
    if work.state == ACTIVE and work.quiet >= TIMEOUT:
        return replace(work, state=EXPIRED)
    if work.state == REQUESTED and work.quiet >= WAIT+5:
        return Work()
    return work


def _save(root, work):
    write_file(_path(root), json.dumps(asdict(work), ensure_ascii=False).encode()+b"\n")
    if work.state == ACTIVE:
        working.mark(root)
    elif work.state == IDLE:
        working.unmark(root)
    return work


def read(root):
    if not _path(root).exists():
        return Work()
    with lock(root, work=True):
        return _load(root)


def screen_open(root):
    """GUI は起動中ずっと専用の範囲を保持する。取得できれば、GUI は開いていない。work のロック中に呼ぶ。"""
    try:
        with lock(root, screen=True):
            return False
    except Problem:
        return True


@contextmanager
def screen(root):
    """GUI の起動を記録し、AI の作業中かを渡す。begin の確認と入れ違いにならないよう、状態のロック中に行う。"""
    with lock(root, work=True):
        held = lock(root, screen=True)
        held.__enter__()
        active = _load(root).state == ACTIVE
    try:
        yield active
    finally:
        held.__exit__(None, None, None)


def allow(root):
    """強制解除の後は、作業を始め直すまで AI の書き込みを断る。"""
    if read(root).state == RELEASED:
        raise Problem("SESSION_LOCKED", "利用者が画面のロックを強制解除したため変更できません。利用者に確かめてから work begin を実行してください", 5)


def begin(root, text, wait=WAIT):
    text = text.strip()
    if not 1 <= len(text) <= MAXIMUM_TEXT:
        raise ValueError(f"画面に示す作業の内容を {MAXIMUM_TEXT} 文字以内で指定してください")
    now, token = time.time(), uuid.uuid4().hex
    with lock(root, work=True):
        work = _load(root)
        if work.state == ACTIVE:
            return _save(root, replace(work, text=text, updated=now))
        if work.state == REQUESTED:
            raise Problem("SESSION_LOCKED", "別の作業が開始を待っています", 5)
        state = REQUESTED if screen_open(root) else ACTIVE
        work = _save(root, Work(state, text, now, now, token))
    limit = time.monotonic()+wait
    while work.state == REQUESTED:
        time.sleep(.1)
        with lock(root, work=True):
            work = _load(root)
            if work.token != token:
                raise Problem("SESSION_LOCKED", "作業の開始が取り消されました", 5)
            if work.state == REQUESTED and not screen_open(root):
                work = _save(root, replace(work, state=ACTIVE))
            elif work.state == REQUESTED and time.monotonic() > limit:
                _save(root, Work())
                raise Problem("SESSION_LOCKED", "画面の答えがないため、作業を始められません。画面に出ている確認に答えるか、保存するよう利用者に伝えてからやり直してください", 5)
    if work.state != ACTIVE:
        raise Problem("SESSION_LOCKED", work.reason or "作業の開始が取り消されました", 5)
    return work


def end(root):
    """作業中だった場合だけ True を返す。"""
    if not _path(root).exists():
        return False
    with lock(root, work=True):
        active = _load(root).state == ACTIVE
        _save(root, Work())
        return active


def touch(root, revive=False):
    """AI が動いていることを記録し、作業中かを返す。revive は 5 分を超えたコマンドの終わりで使う。"""
    try:
        if _path(root).exists():
            with lock(root, work=True):
                work = _load(root)
                active = work.state == ACTIVE or revive and work.state == EXPIRED
                if active and work.quiet >= 1:
                    _save(root, replace(work, state=ACTIVE, updated=time.time()))
                return active
    except (OSError, Problem):
        # 記録できないことを理由に、本来のコマンドを失敗させない
        pass
    return False


def answer(root, work, state, reason=""):
    """GUI からの応答。読んだ後に状態が変わっていれば、上書きせず False を返す。"""
    with lock(root, work=True):
        current = _load(root)
        if (current.token, current.state) != (work.token, work.state):
            return False
        _save(root, Work() if state == IDLE else replace(current, state=state, reason=reason))
        return True


def status(root):
    with lock(root, work=True):
        work, opened = _load(root), screen_open(root)
    active = work.state == ACTIVE
    return dict(state=ACTIVE if active else IDLE, text=work.text if active else "", screenOpen=opened,
                elapsedSeconds=int(work.elapsed) if active else 0)
