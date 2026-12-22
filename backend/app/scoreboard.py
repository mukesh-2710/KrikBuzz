"""Pure cricket scoreboard and match fact-sheet computation from stored Ball rows."""
import collections
from typing import Any


TEAM_NAMES = ("Mumbai Titans", "Chennai Kings")


def batting_team_for_innings(innings: int) -> str:
    return TEAM_NAMES[(innings - 1) % 2]


def bowling_team_for_innings(innings: int) -> str:
    return TEAM_NAMES[innings % 2]


def format_overs(legal_balls: int) -> str:
    return f"{legal_balls // 6}.{legal_balls % 6}"


def compute_over_summary(balls: list[Any]) -> list[dict]:
    over_totals: dict[int, dict] = collections.OrderedDict()
    cum_runs = 0
    for b in balls:
        cum_runs += b.total
        ov = over_totals.setdefault(
            b.over_number,
            {"over": b.over_number, "runs": 0, "wickets": 0, "legalBalls": 0, "bowler": b.bowler, "cumRuns": cum_runs},
        )
        ov["runs"] += b.total
        ov["cumRuns"] = cum_runs
        if b.wicket:
            ov["wickets"] += 1
        if b.legal:
            ov["legalBalls"] += 1
    return list(over_totals.values())


def compute_scoreboard(
    balls: list[Any],
    innings: int,
    prev_innings_runs: int | None = None,
    prev_over_summary: list[dict] | None = None,
) -> dict:
    """Compute scorecard, batter/bowler stats, over totals, and rates strictly from Ball rows."""
    if not balls or innings <= 0:
        return {
            "innings": 0,
            "battingTeam": TEAM_NAMES[0],
            "bowlingTeam": TEAM_NAMES[1],
            "runs": 0,
            "wickets": 0,
            "legalBalls": 0,
            "overs": "0.0",
            "currentOver": 1,
            "runRate": 0.0,
            "target": None,
            "requiredRate": None,
            "extras": 0,
            "batters": [],
            "bowlers": [],
            "overSummary": [],
            "prevOverSummary": [],
            "recentBalls": [],
            "fallOfWickets": [],
            "lastSeq": 0,
        }

    runs = sum(b.total for b in balls)
    wickets = sum(1 for b in balls if b.wicket)
    legal_balls = sum(1 for b in balls if b.legal)
    extras = sum(b.extras for b in balls)

    batters: dict[str, dict] = {}
    bowlers: dict[str, dict] = {}
    over_totals: dict[int, dict] = collections.OrderedDict()
    fall_of_wickets: list[dict] = []

    running_runs = 0
    running_wickets = 0
    for b in balls:
        running_runs += b.total
        if b.wicket:
            running_wickets += 1

        bat = batters.setdefault(
            b.batter,
            {"name": b.batter, "runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": False, "dismissedBy": None},
        )
        if b.kind in ("ok", "nb"):
            bat["runs"] += b.bat_runs
            if b.bat_runs == 4:
                bat["fours"] += 1
            elif b.bat_runs == 6:
                bat["sixes"] += 1
        if b.kind != "wd":
            bat["balls"] += 1
        if b.wicket:
            bat["out"] = True
            bat["dismissedBy"] = b.bowler
            fall_of_wickets.append(
                {
                    "wicket": running_wickets,
                    "score": running_runs,
                    "over": f"{b.over_number - 1}.{b.ball_in_over}",
                    "batter": b.batter,
                    "bowler": b.bowler,
                }
            )

        bowl = bowlers.setdefault(
            b.bowler,
            {"name": b.bowler, "legal": 0, "runs": 0, "wickets": 0, "wides": 0, "noBalls": 0},
        )
        if b.legal:
            bowl["legal"] += 1
        if b.kind not in ("bye", "lb"):
            bowl["runs"] += b.total
        if b.wicket:
            bowl["wickets"] += 1
        if b.kind == "wd":
            bowl["wides"] += 1
        elif b.kind == "nb":
            bowl["noBalls"] += 1

        ov = over_totals.setdefault(
            b.over_number,
            {"over": b.over_number, "runs": 0, "wickets": 0, "legalBalls": 0, "bowler": b.bowler, "cumRuns": running_runs},
        )
        ov["runs"] += b.total
        ov["cumRuns"] = running_runs
        if b.wicket:
            ov["wickets"] += 1
        if b.legal:
            ov["legalBalls"] += 1

    for bat in batters.values():
        bat["strikeRate"] = round((bat["runs"] / bat["balls"]) * 100, 1) if bat["balls"] else 0.0
    for bowl in bowlers.values():
        bowl["overs"] = format_overs(bowl["legal"])
        bowl["economy"] = round(bowl["runs"] / (bowl["legal"] / 6), 2) if bowl["legal"] else 0.0

    target = (prev_innings_runs + 1) if (innings % 2 == 0 and prev_innings_runs is not None) else None
    req_rate = None
    if target is not None and legal_balls < 120:
        runs_needed = max(0, target - runs)
        overs_left = (120 - legal_balls) / 6
        req_rate = round(runs_needed / overs_left, 2) if overs_left > 0 else None

    last_ball = balls[-1]
    current_over = last_ball.over_number + (1 if last_ball.legal and last_ball.ball_in_over == 6 else 0)
    if current_over > 20:
        current_over = 20

    recent_balls = [
        {
            "seq": b.seq,
            "over": b.over_number,
            "ball": b.ball_in_over,
            "label": "W" if b.wicket else (f"{b.total}wd" if b.kind == "wd" else f"{b.total}nb" if b.kind == "nb" else str(b.total)),
            "total": b.total,
            "wicket": b.wicket,
            "kind": b.kind,
        }
        for b in balls[-12:]
    ]

    return {
        "innings": innings,
        "battingTeam": batting_team_for_innings(innings),
        "bowlingTeam": bowling_team_for_innings(innings),
        "runs": runs,
        "wickets": wickets,
        "legalBalls": legal_balls,
        "overs": format_overs(legal_balls),
        "currentOver": current_over,
        "runRate": round(runs / (legal_balls / 6), 2) if legal_balls else 0.0,
        "target": target,
        "requiredRate": req_rate,
        "extras": extras,
        "batters": list(batters.values()),
        "bowlers": list(bowlers.values()),
        "overSummary": list(over_totals.values()),
        "prevOverSummary": prev_over_summary or [],
        "recentBalls": recent_balls,
        "fallOfWickets": fall_of_wickets,
        "lastSeq": last_ball.seq,
    }


def ball_to_dict(b: Any, scoreboard: dict | None = None) -> dict:
    d = {
        "type": "ball",
        "seq": b.seq,
        "matchId": b.match_id,
        "innings": b.innings,
        "over": b.over_number,
        "ball": b.ball_in_over,
        "batter": b.batter,
        "bowler": b.bowler,
        "kind": b.kind,
        "batRuns": b.bat_runs,
        "extras": b.extras,
        "total": b.total,
        "wicket": b.wicket,
        "legal": b.legal,
        "commentary": b.commentary,
    }
    if scoreboard is not None:
        d["scoreboard"] = scoreboard
    return d
