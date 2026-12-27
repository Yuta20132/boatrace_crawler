from dataclasses import dataclass, field
from datetime import datetime, timedelta

from boatrace_crawler.clients.official import STADIUM_PAGES
from boatrace_crawler.odds_types import PAGES
from boatrace_crawler.services.collect_odds import (
    OFFSETS,
    can_reach_before_close,
    due,
)

# 締切直後は発売中の表示が残りやすい。
CLOSING_DELAY = timedelta(minutes=1)
# 結果の掲載は締切から数分後。運用実績の最早は7.5分後だった。
RESULT_DELAY = timedelta(minutes=6)
RESULT_RETRY = timedelta(minutes=2)
RESULT_SLOW_AFTER = timedelta(minutes=30)
RESULT_SLOW_RETRY = timedelta(minutes=10)

# CLI の collect-stadium と同じく、場によって画面名を読み替える。
DAILY_STADIUM_PAGES = {
    4: ("ratings",),
    7: ("ratings", "comments"),
    24: ("comments",),
}


def stadium_page_key(stadium: int, page: str) -> str:
    if stadium == 17 and page in ("ratings", "comments"):
        return "race"
    if stadium == 3 and page == "ratings":
        return "race"
    if stadium in (14, 16, 18, 20, 22) and page == "comments":
        return "ratings"
    return page


def exhibition_page_keys(stadium: int) -> tuple[str, ...]:
    pages = STADIUM_PAGES.get(stadium)
    if not pages:
        return ()
    return tuple(key for key in ("race", "before") if key in pages)


def morning_detail_page_keys(stadium: int) -> tuple[str, ...]:
    pages = STADIUM_PAGES.get(stadium)
    if not pages:
        return ()
    keys = []
    for page in ("comments", "ratings"):
        key = stadium_page_key(stadium, page)
        if key in pages and key not in keys:
            keys.append(key)
    return tuple(keys)


def in_operating_hours(now_jst: datetime) -> bool:
    minutes = now_jst.hour * 60 + now_jst.minute
    return 6 * 60 <= minutes <= 23 * 60 + 59


def missed_slots(
    close: datetime | None, now: datetime, collected: set[datetime]
) -> list[datetime]:
    """予定枠の取得窓が過ぎ、観測が無い締切前オッズ。補完対象にはしない。"""
    if close is None:
        return []
    missed = []
    for minutes in OFFSETS:
        slot = close - timedelta(minutes=minutes)
        if now >= slot + timedelta(minutes=1) and slot not in collected:
            missed.append(slot)
    return missed


@dataclass
class RaceClock:
    id: int
    day: object
    stadium: int
    race: int
    close: datetime | None
    has_exhibition: bool = False
    beforeinfo_ready: bool = False
    stadium_exhibition_ready: bool = False
    result_ready: bool = False
    closing_pages: set[str] = field(default_factory=set)
    scheduled_slots: set[tuple[str, datetime]] = field(default_factory=set)
    result_checked_at: datetime | None = None


def result_due(now: datetime, race: RaceClock) -> bool:
    """未確定の結果を確認する時刻か。未掲載が続く間は間隔を空ける。"""
    close = race.close
    if close is None or race.result_ready or now < close + RESULT_DELAY:
        return False
    if race.result_checked_at is None:
        return True
    retry = RESULT_SLOW_RETRY if now >= close + RESULT_SLOW_AFTER else RESULT_RETRY
    return now - race.result_checked_at >= retry


@dataclass(frozen=True)
class Action:
    kind: str
    stadium: int
    race: int
    page: str | None = None
    slot: datetime | None = None
    race_id: int | None = None


def plan_realtime(now: datetime, races: list[RaceClock]) -> list[Action]:
    """毎分の対象。過ぎた予定枠は選ばず、締切後は未公開分だけ再試行する。"""
    actions: list[Action] = []
    pages = tuple(PAGES)
    closes: dict[int, datetime] = {}
    for race in races:
        close = race.close
        if close is None:
            continue
        closes[race.id] = close
        slot = due(close, now)
        if slot is not None and can_reach_before_close(close, now):
            for page in pages:
                if (page, slot) not in race.scheduled_slots:
                    actions.append(
                        Action(
                            "odds_scheduled",
                            race.stadium,
                            race.race,
                            page,
                            slot,
                            race.id,
                        )
                    )
        if now < close:
            if race.has_exhibition and not race.beforeinfo_ready:
                actions.append(
                    Action(
                        "beforeinfo",
                        race.stadium,
                        race.race,
                        "beforeinfo",
                        None,
                        race.id,
                    )
                )
            if (
                race.has_exhibition
                and exhibition_page_keys(race.stadium)
                and not race.stadium_exhibition_ready
            ):
                actions.append(
                    Action(
                        "stadium_exhibition",
                        race.stadium,
                        race.race,
                        None,
                        None,
                        race.id,
                    )
                )
        else:
            for page in pages if now >= close + CLOSING_DELAY else ():
                if page not in race.closing_pages:
                    actions.append(
                        Action(
                            "odds_closing",
                            race.stadium,
                            race.race,
                            page,
                            None,
                            race.id,
                        )
                    )
            if result_due(now, race):
                actions.append(
                    Action(
                        "raceresult",
                        race.stadium,
                        race.race,
                        "raceresult",
                        None,
                        race.id,
                    )
                )

    def priority(action: Action) -> tuple[int, int, datetime]:
        close = closes[action.race_id or 0]
        # 予定枠は締切で失効する。3連単を全レース分先に取り、締切後の処理は後に回す。
        if action.kind == "odds_scheduled":
            return 0, pages.index(action.page or pages[0]), close
        if action.kind in ("beforeinfo", "stadium_exhibition"):
            return 1, 0, close
        return 2, 0, close

    return sorted(actions, key=priority)
