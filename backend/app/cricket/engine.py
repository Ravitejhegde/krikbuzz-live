"""Cricket scoring rules, with no network or database code.

Everything the scoreboard shows comes from `Innings.apply()`, so these rules
are unit tested on their own (tests/unit/test_engine.py).

Rules used here:
- A wide or a no-ball is not a legal ball: it adds a run and is bowled again.
- Overs count legal balls only: 87 legal balls is "14.3" overs.
- Byes and leg byes are legal balls whose runs go to extras.
- The batters swap ends when they physically run an odd number of runs,
  and again at the end of every over.
- An innings ends after 10 wickets, after the last over, or when the
  chasing side passes the target.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BALLS_PER_OVER = 6
EXTRA_TYPES = ("wide", "noball", "legbye", "bye")
WICKET_KINDS = ("bowled", "caught", "lbw", "run out", "stumped")


@dataclass(frozen=True)
class Delivery:
    """One ball as decided by the simulator, before it is applied."""

    bowler: str
    bat_runs: int = 0  # runs scored off the bat
    extra_type: str | None = None  # None, "wide", "noball", "legbye" or "bye"
    extra_runs: int = 0  # all extras on this ball, including the 1-run penalty
    wicket_kind: str | None = None
    fielder: str | None = None
    shot: str | None = None  # flavour for commentary, e.g. "cover drive"

    @property
    def legal(self) -> bool:
        return self.extra_type not in ("wide", "noball")

    @property
    def total(self) -> int:
        return self.bat_runs + self.extra_runs

    @property
    def runs_run(self) -> int:
        """Runs the batters physically ran, which decides who faces next."""
        if self.bat_runs in (4, 6):
            return 0
        if self.extra_type == "wide":
            return self.extra_runs - 1
        if self.extra_type == "noball":
            return self.bat_runs
        if self.extra_type in ("legbye", "bye"):
            return self.extra_runs
        return self.bat_runs


def overs_label(legal_balls: int) -> str:
    return f"{legal_balls // BALLS_PER_OVER}.{legal_balls % BALLS_PER_OVER}"


def run_rate(runs: int, legal_balls: int) -> float:
    if legal_balls == 0:
        return 0.0
    return round(runs * BALLS_PER_OVER / legal_balls, 2)


@dataclass
class Innings:
    number: int  # 1 or 2
    batting_team: str
    bowling_team: str
    batting_order: list[str]
    max_overs: int = 20
    target: int | None = None  # runs needed to win, second innings only

    runs: int = 0
    wickets: int = 0
    legal_balls: int = 0
    extras: int = 0
    striker: str = ""
    non_striker: str = ""
    next_batter: int = 2
    last_bowler: str | None = None
    bowler_balls: dict[str, int] = field(default_factory=dict)
    over_runs: int = 0  # runs so far in the over being bowled
    over_conceded: int = 0  # runs charged to the bowler in this over (no byes), for maidens
    # Figures, kept ball by ball so the mini scorecard is exact after every ball.
    batters: dict[str, dict] = field(default_factory=dict)
    bowlers: dict[str, dict] = field(default_factory=dict)
    partnership_runs: int = 0
    partnership_balls: int = 0
    last_wicket: dict | None = None
    current_bowler: str | None = None

    def __post_init__(self) -> None:
        if not self.striker:
            self.striker, self.non_striker = self.batting_order[0], self.batting_order[1]
        self._batter(self.striker)
        self._batter(self.non_striker)

    def _batter(self, name: str) -> dict | None:
        if name and name not in self.batters:
            self.batters[name] = {"runs": 0, "balls": 0, "fours": 0, "sixes": 0}
        return self.batters.get(name)

    def _bowler(self, name: str) -> dict:
        return self.bowlers.setdefault(name, {"balls": 0, "maidens": 0, "runs": 0, "wickets": 0})

    # ---- read-only views -------------------------------------------------
    @property
    def overs(self) -> str:
        return overs_label(self.legal_balls)

    @property
    def balls_left(self) -> int:
        return self.max_overs * BALLS_PER_OVER - self.legal_balls

    @property
    def finished(self) -> bool:
        if self.wickets >= 10 or self.balls_left <= 0:
            return True
        return self.target is not None and self.runs >= self.target

    @property
    def current_over(self) -> int:
        """0-based index of the over the next legal ball belongs to."""
        return self.legal_balls // BALLS_PER_OVER

    def bowler_overs_done(self, bowler: str) -> int:
        return self.bowler_balls.get(bowler, 0) // BALLS_PER_OVER

    def crease(self) -> dict:
        """Who is in and their figures: what a mini scorecard shows."""
        batters = []
        for name in (self.striker, self.non_striker):
            if name:
                b = self.batters[name]
                batters.append({"name": name, **b, "onStrike": name == self.striker})
        bowler = None
        name = self.current_bowler
        if name:
            bw = self.bowlers[name]
            bowler = {"name": name, "overs": overs_label(bw["balls"]), "maidens": bw["maidens"],
                      "runs": bw["runs"], "wickets": bw["wickets"]}
        return {"batters": batters, "bowler": bowler,
                "partnership": {"runs": self.partnership_runs, "balls": self.partnership_balls},
                "lastWicket": self.last_wicket}

    def score(self) -> dict:
        """The scoreboard after the latest ball, as sent to every fan."""
        out = {
            "innings": self.number,
            "battingTeam": self.batting_team,
            "bowlingTeam": self.bowling_team,
            "runs": self.runs,
            "wickets": self.wickets,
            "overs": self.overs,
            "legalBalls": self.legal_balls,
            "runRate": run_rate(self.runs, self.legal_balls),
            "maxOvers": self.max_overs,
            "target": self.target,
        }
        if self.target is not None:
            need = max(self.target - self.runs, 0)
            out["need"] = need
            out["ballsLeft"] = self.balls_left
            out["requiredRate"] = (
                round(need * BALLS_PER_OVER / self.balls_left, 2) if self.balls_left > 0 else None
            )
        return out

    # ---- the one place the score changes ---------------------------------
    def apply(self, d: Delivery) -> dict:
        """Apply one delivery and return the facts about it.

        The returned dict is what gets stored and broadcast for this ball,
        apart from seq, time and commentary.
        """
        if self.finished:
            raise ValueError("innings is already over")
        if d.extra_type is not None and d.extra_type not in EXTRA_TYPES:
            raise ValueError(f"unknown extra type {d.extra_type}")
        if d.wicket_kind is not None and d.wicket_kind not in WICKET_KINDS:
            raise ValueError(f"unknown wicket kind {d.wicket_kind}")

        legal_before = self.legal_balls
        over_no = legal_before // BALLS_PER_OVER
        ball_in_over = legal_before % BALLS_PER_OVER + 1
        batter, non_striker = self.striker, self.non_striker

        self.runs += d.total
        self.extras += d.extra_runs
        self.over_runs += d.total
        if d.legal:
            self.legal_balls += 1
            self.bowler_balls[d.bowler] = self.bowler_balls.get(d.bowler, 0) + 1

        # Batter: a wide is not a ball faced; byes and leg byes are not his runs.
        bat = self._batter(batter)
        if d.extra_type != "wide":
            bat["balls"] += 1
        if d.extra_type in (None, "noball"):
            bat["runs"] += d.bat_runs
            bat["fours"] += d.bat_runs == 4
            bat["sixes"] += d.bat_runs == 6
        # Bowler: byes and leg byes are not charged to him; run outs are not his wickets.
        bowl = self._bowler(d.bowler)
        conceded = 0 if d.extra_type in ("legbye", "bye") else d.total
        bowl["runs"] += conceded
        bowl["balls"] += 1 if d.legal else 0
        self.over_conceded += conceded
        self.current_bowler = d.bowler
        self.partnership_runs += d.total
        self.partnership_balls += 1 if d.legal else 0

        wicket = None
        if d.wicket_kind:
            self.wickets += 1
            if d.wicket_kind != "run out":
                bowl["wickets"] += 1
            wicket = {
                "kind": d.wicket_kind,
                "playerOut": batter,
                "fielder": d.fielder,
                "bowlerCredited": d.wicket_kind != "run out",
                # The dismissed batter's innings, for "S. Rao b Shah 36 (23)".
                "runs": bat["runs"], "balls": bat["balls"], "fours": bat["fours"], "sixes": bat["sixes"],
            }
            self.last_wicket = {"name": batter, "runs": bat["runs"], "balls": bat["balls"],
                                "score": f"{self.runs}/{self.wickets}",
                                # The ball it fell on ("15.6"), as fall-of-wicket lists write it.
                                "overs": f"{over_no}.{ball_in_over}"}
            self.partnership_runs = self.partnership_balls = 0

        if d.runs_run % 2 == 1:
            self.striker, self.non_striker = self.non_striker, self.striker

        if wicket:
            # The new batter comes in where the dismissed batter was, unless
            # this wicket ended the innings (then nobody walks out).
            new = None
            if not self.finished and self.next_batter < len(self.batting_order):
                new = self.batting_order[self.next_batter]
                self.next_batter += 1
            if self.striker == batter:
                self.striker = new or ""
            else:
                self.non_striker = new or ""
            self._batter(new or "")

        over_complete = d.legal and self.legal_balls % BALLS_PER_OVER == 0
        over_runs = self.over_runs
        if over_complete:
            self.striker, self.non_striker = self.non_striker, self.striker
            self.last_bowler = d.bowler
            self.over_runs = 0
            if self.over_conceded == 0:
                bowl["maidens"] += 1
            self.over_conceded = 0

        finished = self.finished
        # An over "ends" when its 6th legal ball is bowled, or early when the
        # innings ends inside it. Predictions for it are scored at that moment.
        over_ended = over_complete or finished
        return {
            "innings": self.number,
            "over": over_no,
            "ballInOver": ball_in_over,
            "label": f"{over_no}.{ball_in_over}",
            "legal": d.legal,
            "bowler": d.bowler,
            "batter": batter,
            "nonStriker": non_striker,
            "runs": {"bat": d.bat_runs, "extras": d.extra_runs, "total": d.total},
            "extraType": d.extra_type,
            "isFour": d.bat_runs == 4,
            "isSix": d.bat_runs == 6,
            "wicket": wicket,
            "shot": d.shot,
            "overEnded": over_ended,
            "overRuns": over_runs if over_ended else None,
            "inningsComplete": finished,
            "score": self.score(),
            "crease": self.crease(),
        }


def runs_bucket(runs: int) -> str:
    """The prediction bucket a number of runs in an over falls into."""
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


BUCKETS = ("0-5", "6-10", "11+")


def prediction_points(bucket: str, runs: int) -> int:
    """10 for the right bucket, 3 for the bucket next to it, else 0."""
    actual = BUCKETS.index(runs_bucket(runs))
    picked = BUCKETS.index(bucket)
    if picked == actual:
        return 10
    if abs(picked - actual) == 1:
        return 3
    return 0
