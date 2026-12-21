"""タブごとの挙動の再生状態。制作データには書き込まない。"""

from dataclasses import dataclass

from ..core.behaviors import find
from ..core.particle_scene import ParticleScene
from ..core.particles import Player, choose_seed

# 発生原点の移動履歴の上限。超えた分は古い順に捨てる。
TRAIL = 4096


@dataclass(frozen=True, eq=False)
class Shot:
    """描画に渡す 1 時点。作成後は変わらないため、描画中に設定を変更できる。"""
    player: Player
    time: float
    origin: tuple | None
    trail: tuple | None
    emitters: frozenset

    @property
    def glows(self):
        return any(e["blendMode"] == "Additive" for e in self.player.behavior["emitters"])

    def scene(self, width, height, pixel_snap):
        return ParticleScene(self.player, self.time, width, height, pixel_snap=pixel_snap, origin=self.origin,
                             emitters=self.emitters, trail=self.trail)


class Playback:
    def __init__(self, session):
        self.session = session
        self.origin = None
        self.canvas = None                  # origin と trail の座標が基準とする解像度
        self.speed = 1.
        self.behavior = self.emitter = None
        self._player = self._shot = None
        self._key = self._shown = None
        self.reset()

    def reset(self):
        self.time = 0.
        self.running = False
        self.loop = None
        self.hidden = set()
        self.solo = None
        self.trail = []
        self.drawn = self.override = None

    def select(self, behavior, emitter=None):
        if behavior != self.behavior:
            self.reset()
        self.behavior, self.emitter = behavior, emitter

    def refresh(self):
        """編集や取り消しで対象がなくなった場合だけ選択を直す。"""
        rows = {b["id"]: b for b in self.session.doc.definition["behaviors"]}
        if self.behavior is not None and self.behavior not in rows:
            self.select(next(iter(rows), None))
        ids = {e["id"] for e in rows[self.behavior]["emitters"]} if self.behavior else set()
        if self.emitter not in ids:
            self.emitter = None
        if self.solo not in ids:
            self.solo = None
        self.hidden &= ids

    def definition(self, doc=None):
        doc = doc or self.session.pending or self.session.doc
        return find(doc.definition["behaviors"], self.behavior, "BEHAVIOR_NOT_FOUND")

    def emitter_of(self, doc=None):
        return find(self.definition(doc)["emitters"], self.emitter, "EMITTER_NOT_FOUND") if self.emitter else None

    @property
    def seed(self):
        random = self.definition()["random"]
        if self.override is not None:
            return self.override
        if random["mode"] == "Fixed":
            return random["seed"]
        if self.drawn is None:
            self.drawn = choose_seed(self.definition())
        return self.drawn

    def player(self):
        doc = self.session.pending or self.session.doc
        key = doc, self.behavior, self.seed, self.loop
        if self._key is None or self._key[0] is not doc or self._key[1:] != key[1:]:
            self._player = Player(doc, self.behavior, self.seed, self.loop)
            self._finish = self._player.finish()
            self._key = key
        return self._player

    @property
    def span(self):
        """時刻欄の長さ。ループは 1 周期、1 回再生は最後の粒子が消えるまで。"""
        play = self.player()
        return play.behavior["duration"] if play.loop else self._finish

    @property
    def position(self):
        return self.time % self.span if self.player().loop else self.time

    @property
    def shown(self):
        ids = [e["id"] for e in self.definition()["emitters"]]
        return frozenset([self.solo] if self.solo else [k for k in ids if k not in self.hidden])

    def shot(self):
        play = self.player()
        key = play, self.time, self.origin, len(self.trail), self.shown
        if self._shot is None or self._shown != key:
            trail = tuple(self.trail) if len(self.trail) > 1 and play.behavior["simulationSpace"] == "World" else None
            self._shot = Shot(play, self.time, self.origin, trail, self.shown)
            self._shown = key
        return self._shot

    def start(self):
        if self.span is not None and not self.player().loop and self.time >= self.span:
            self.restart()
        self.running = True

    def restart(self, seed=None):
        """最初に戻す。毎回変更の場合は次の値を選ぶ。"""
        self.time = 0.
        self.trail.clear()
        self.drawn, self.override = None, seed

    def another(self):
        """保存値を変えずに、別の乱数の値で最初から再生する。"""
        old = self.seed
        value = choose_seed(dict(random=dict(mode="Time")))
        self.restart(value if value != old else (value+1) & 0x7FFFFFFF)
        self.running = True

    def seek(self, time):
        self.running = False
        self.time = min(max(0., float(time)), self.span)
        self.trail.clear()

    def advance(self, seconds):
        if not self.running:
            return
        self.time += seconds*self.speed
        if not self.player().loop and self.time >= self.span:
            self.time = self.span
            self.running = False
        elif self.trail:
            self._trace()

    def fit_canvas(self, size):
        """解像度が変わったら、発生原点を画面に対する割合で移す。端にあっても画面の外へ出さない。"""
        old, self.canvas = self.canvas, tuple(size)
        if old in (None, self.canvas):
            return
        x, y = (new/before for new, before in zip(size, old))
        if self.origin:
            self.origin = self.origin[0]*x, self.origin[1]*y
        self.trail = [(time, a*x, b*y) for time, a, b in self.trail]

    def move_origin(self, point, size):
        """再生中は通過点を残し、World の粒子を発生時の位置に置く。停止中は全体を移す。"""
        if not self.running:
            self.trail.clear()
        elif not self.trail:
            self.trail.append((self.time, *(self.origin or (size[0]/2, size[1]/2))))
        self.origin = float(point[0]), float(point[1])
        self.canvas = tuple(size)
        if self.running:
            self._trace()

    def _trace(self):
        if len(self.trail) > 1 and self.trail[-1][0] == self.time:
            self.trail.pop()
        self.trail.append((self.time, *self.origin))
        del self.trail[:-TRAIL]
