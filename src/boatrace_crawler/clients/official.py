from datetime import date

from boatrace_crawler.odds_types import PAGES


def odds_url(day: date, stadium: int, race: int, page: str = "odds3t") -> str:
    if page not in PAGES:
        raise ValueError("不明なオッズ画面です")
    if not 1 <= stadium <= 24 or not 1 <= race <= 12:
        raise ValueError("場番号またはレース番号が範囲外です")
    return f"https://boatrace.jp/owpc/pc/race/{page}?hd={day:%Y%m%d}&jcd={stadium:02d}&rno={race}"


RACE_PAGES = ("racelist", "beforeinfo", "raceresult")
MEETING_PAGES = ("meeting_schedule", "rankingmotor", "pointrank", "information")
BASE = "https://www.boatrace.jp"


def official_url(day: date, stadium: int, race: int | None, page: str) -> str:
    if not 1 <= stadium <= 24 or page not in RACE_PAGES + MEETING_PAGES:
        raise ValueError("場または画面が不正です")
    if page == "meeting_schedule":
        return f"{BASE}/owpc/pc/race/monthlyschedule?ym={day:%Y%m}"
    url = f"{BASE}/owpc/pc/race/{page}?hd={day:%Y%m%d}&jcd={stadium:02d}"
    if page in RACE_PAGES:
        if race is None or not 1 <= race <= 12:
            raise ValueError("R番号が不正です")
        url += f"&rno={race}"
    return url


GAMAGORI = "https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml"
HEIWAJIMA = "https://www.heiwajima.gr.jp"
HEIWAJIMA_MARKS = HEIWAJIMA + "/01motor/motor_assessment.htm"
STADIUM_PAGES = {
    5: {"race": "tamagawa_race"},
    4: {"ratings": "heiwajima_ratings"},
    1: {"race": "kiryu_race", "ratings": "kiryu_ratings"},
    3: {"race": "edogawa_race"},
    2: {"race": "toda_race"},
    7: {key: f"gamagori_{key}" for key in ("race", "ratings", "comments")},
    6: {
        "race": "hamanako_race",
        "comments": "hamanako_comments",
        "ratings": "hamanako_ratings",
        "before": "hamanako_before",
    },
    8: {
        "race": "tokoname_race",
        "ratings": "tokoname_ratings",
        "motor": "tokoname_motor_rating",
        "comments": "tokoname_comments",
    },
    9: {key: f"tsu_{key}" for key in ("race", "ratings", "comments")},
    10: {"race": "mikuni_race", "comments": "mikuni_comments"},
    11: {"race": "biwako_race"},
    12: {"comments": "suminoe_comments"},
    13: {key: f"amagasaki_{key}" for key in ("race", "comments", "ratings", "before")},
    14: {"race": "naruto_race", "ratings": "naruto_ratings", "before": "naruto_before"},
    16: {"race": "kojima_race", "ratings": "kojima_ratings"},
    17: {key: f"miyajima_{key}" for key in ("race",)},
    18: {"race": "tokuyama_race", "ratings": "tokuyama_ratings"},
    22: {"race": "fukuoka_race", "ratings": "fukuoka_ratings"},
    19: {key: f"shimonoseki_{key}" for key in ("race", "ratings", "comments")},
    20: {"race": "wakamatsu_race", "ratings": "wakamatsu_ratings"},
    21: {key: f"ashiya_{key}" for key in ("race", "ratings", "comments")},
    23: {key: f"karatsu_{key}" for key in ("race", "ratings", "comments")},
    24: {"race": "omura_race", "comments": "omura_comments"},
}
STADIUM_SOURCES = {
    source for pages in STADIUM_PAGES.values() for source in pages.values()
}


def _site_origin(site: str) -> str:
    if site == "tamagawa":
        return "https://www.boatrace-tamagawa.com"
    if site == "naruto":
        return "https://www.n14.jp"
    if site == "tsu":
        return "https://www.boatrace-tsu.com"
    if site == "ashiya":
        return "https://www.boatrace-ashiya.com"
    return (
        "https://www.wmb.jp"
        if site == "wakamatsu"
        else f"https://www.boatrace-{site}.jp"
    )


def stadium_url(day: date, stadium: int, race: int | None, page: str) -> str:
    if stadium == 5 and page == "tamagawa_race" and race and 1 <= race <= 12:
        return f"https://www.boatrace-tamagawa.com/modules/yosou/oriten.php?day={day:%Y%m%d}&race={race}&if=1"
    if stadium == 12 and page == "suminoe_comments" and race and 1 <= race <= 12:
        return f"https://boatrace-sp.jp/suminoe_yosou_comment/get_data.php?target=&race_no={race}&date={day:%Y%m%d}"
    if (
        stadium == 14
        and page in STADIUM_PAGES[14].values()
        and race
        and 1 <= race <= 12
    ):
        group = "syussou" if page == "naruto_ratings" else "cyokuzen"
        kind = {
            "naruto_race": "&kind=2",
            "naruto_before": "&kind=0",
            "naruto_ratings": "",
        }[page]
        return f"https://www.n14.jp/modules/yosou/group-{group}.php?day={day:%Y%m%d}&race={race}{kind}&if=1"
    if (
        stadium == 16
        and page in STADIUM_PAGES[16].values()
        and race
        and 1 <= race <= 12
    ):
        key = "st02" if page == "kojima_race" else "syusso01"
        return f"https://www.kojimaboat.jp/asp/kyogi/16/pc/{key}{race:02d}.htm"
    if stadium == 17 and page == "miyajima_race" and race and 1 <= race <= 12:
        return f"https://www.boatrace-miyajima.com/race_common/require/kaisai_reload.php?race={race}&date={day:%Y%m%d}"
    if (
        stadium == 18
        and page in STADIUM_PAGES[18].values()
        and race
        and 1 <= race <= 12
    ):
        if page == "tokuyama_race":
            return f"https://www.boatrace-tokuyama.jp/tenji-keisoku/pc/?day={day:%Y%m%d}&race={race:02d}"
        return f"https://www.boatrace-tokuyama.jp/modules/yosou/syussou.php?day={day:%Y%m%d}&race={race}&if=1"
    if (
        stadium == 22
        and page in STADIUM_PAGES[22].values()
        and race
        and 1 <= race <= 12
    ):
        path = "tenji_info" if page == "fukuoka_race" else "syussou"
        return f"https://www.boatrace-fukuoka.com/modules/yosou/{path}.php?day={day:%Y%m%d}&race={race}&if=1"
    if stadium == 11 and page == "biwako_race" and race and 1 <= race <= 12:
        return f"https://www.boatrace-biwako.jp/modules/yosou/cyokuzen.php?day={day:%Y%m%d}&race={race}&if=1&kind=2"
    if stadium == 4 and page == "heiwajima_ratings" and race is None:
        return HEIWAJIMA_MARKS
    if stadium == 1 and page in STADIUM_PAGES[1].values() and race and 1 <= race <= 12:
        group = "cyokuzen" if page == "kiryu_race" else "syussou"
        return f"https://www.kiryu-kyotei.com/sp/ajax/ajax_{group}.php?day={day:%Y%m%d}&race={race}"
    if stadium == 3 and page == "edogawa_race" and race and 1 <= race <= 12:
        return f"https://www.boatrace-edogawa.com/sp/ajax/ajax_syussou.php?day={day:%Y%m%d}&race={race}"
    if stadium == 2 and page == "toda_race" and race and 1 <= race <= 12:
        return f"https://www.boatrace-toda.jp/xml/kaisai/{day:%Y%m%d}/race_table_original_{race:02d}.xml"
    if stadium == 7:
        if page == "gamagori_race" and race and 1 <= race <= 12:
            return f"{GAMAGORI}/time/time{day:%Y%m%d}07{race:02d}.htm"
        if race is None and page in ("gamagori_comments", "gamagori_ratings"):
            kind = "motor" if page == "gamagori_ratings" else "comment"
            return f"{GAMAGORI}/js/{kind}{day:%Y%m%d}07.js"
    if (
        stadium in (6, 8, 9, 10, 13, 19, 20, 21, 23)
        and page in STADIUM_PAGES[stadium].values()
        and race
        and 1 <= race <= 12
    ):
        site = page.split("_")[0]
        base = f"{_site_origin(site)}/modules/yosou"
        query = f"day={day:%Y%m%d}&race={race}"
        group, kind = {
            "race": ("cyokuzen", 2),
            "comments": ("cyokuzen", 3)
            if stadium == 19
            else ("syussou", 1 if stadium == 8 else None),
            "ratings": ("syussou", None) if stadium in (8, 19, 20) else ("yosou", 3),
            "before": ("yosou", 1),
            "motor_rating": ("yosou", 2),
        }[page.removeprefix(site + "_")]
        if stadium == 23:
            group, kind = {
                "karatsu_race": ("cyokuzen", 2),
                "karatsu_comments": ("cyokuzen", 3),
                "karatsu_ratings": ("syussou", 0),
            }[page]
            return f"{base}/group-{group}.php?{query}&if=1&kind={kind}"
        if stadium == 9:
            group = "tenji" if page == "tsu_race" else "syussou"
            kind = None if page == "tsu_ratings" else 1
        if stadium == 21 and page == "ashiya_ratings":
            group, kind = "syussou", 1
        if kind is not None:
            query += f"&kind={kind}"
        return f"{base}/group-{group}.php?{query}&if=1"
    base = "https://omurakyotei.jp/yosou"
    if stadium == 24:
        if page == "omura_comments" and race is None:
            return f"{base}/comment.php?day={day:%Y%m%d}"
        if page == "omura_race" and race and 1 <= race <= 12:
            return f"{base}/sp/syussou/?day={day:%Y%m%d}&race={race:02d}"
    raise ValueError("場番号・対象画面またはR番号が不正です")


def equipment_urls(
    start: date, stadium: int = 24, kind: str | None = None
) -> dict[str, str]:
    if stadium == 17:
        if kind is not None or start != date(2026, 10, 20):
            raise ValueError("宮島は2026-10-20の交換告知に基づき両方を一括取得します")
        return {
            "miyajima_notice": "https://www.boatrace-miyajima.com/news_detail.html?id=763",
            "miyajima_draw": "https://www.boatrace-miyajima.com/raceinfo_timerank.html",
        }
    if stadium == 4:
        if kind != "motor":
            raise ValueError("平和島は --kind motor のみ対応しています")
        return {
            "heiwajima_notice": HEIWAJIMA + "/00news/00news.htm",
            "heiwajima_motor": HEIWAJIMA_MARKS,
        }
    if stadium in (
        3,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        18,
        19,
        20,
        21,
        23,
    ) and kind in (
        "motor",
        "boat",
    ):
        if stadium == 3:
            return {
                f"edogawa_{kind}": f"https://www.boatrace-edogawa.com/modules/kouryaku/{kind}_seiseki.php"
            }
        if stadium == 12:
            path = (
                "suminoe/contents/01history/ranking_motor.php"
                if kind == "motor"
                else "htmlmade/suminoe/01boat/boat02.htm"
            )
            return {f"suminoe_{kind}": f"https://www.boatrace-suminoe.jp/asp/{path}"}
        if stadium == 16:
            return {
                f"kojima_{kind}": f"https://www.kojimaboat.jp/asp/htmlmade/kojima/{kind}/{kind}02.htm"
            }
        if stadium == 15:
            return {
                f"marugame_{kind}": f"https://www.marugameboat.jp/asp/htmlmade/marugame/{kind}/{kind}02.htm"
            }
        if stadium == 7:
            return {
                f"gamagori_{kind}": f"{GAMAGORI}/contents/01history/01history_{kind}0703.htm"
            }
        if stadium == 18:
            base = "https://www.boatrace-tokuyama.jp/modules/datafile/"
            return {
                f"tokuyama_{kind}": base
                if kind == "motor"
                else base + "?page=index_boat"
            }
        site = {
            5: "tamagawa",
            6: "hamanako",
            8: "tokoname",
            9: "tsu",
            10: "mikuni",
            11: "biwako",
            13: "amagasaki",
            14: "naruto",
            19: "shimonoseki",
            20: "wakamatsu",
            21: "ashiya",
            23: "karatsu",
        }[stadium]
        base = f"{_site_origin(site)}/modules/datafile/"
        if stadium in (9, 11) and kind == "motor":
            return {f"{site}_motor": base + "?page=index_motorrank"}
        return {
            f"{site}_{kind}": base if kind == "motor" else base + "?page=index_boat"
        }
    if stadium == 22:
        if kind != "boat":
            raise ValueError("福岡は --kind boat のみ対応しています")
        return {
            "fukuoka_boat": "https://www.boatrace-fukuoka.com/modules/datafile/?page=index_boat"
        }
    if stadium != 24 or kind is not None:
        raise ValueError(
            "江戸川・多摩川・浜名湖・蒲郡・常滑・津・三国・びわこ・住之江・尼崎・鳴門・丸亀・児島・徳山・下関・若松・芦屋・唐津は --kind motor または boat を指定してください。福岡は boat のみです。大村は両方を一括取得します"
        )
    base = "https://omurakyotei.jp"
    return {
        "omura_notice": f"{base}/tenbou_d.php?date={start:%Y%m%d}",
        "omura_motor": f"{base}/data/motor.php",
        "omura_boat": f"{base}/data/boat.php",
    }


def equipment_report_url(stadium: int, kind: str, day: date) -> tuple[str, str]:
    if kind not in ("motor", "boat"):
        raise ValueError("機材は motor または boat を指定してください")
    if stadium == 2:
        # 公式XMLのパスは moter 表記。
        key = "moter" if kind == "motor" else "boat"
        return (
            f"toda_{kind}_report",
            f"https://www.boatrace-toda.jp/xml/ranking/{key}_ranking_{day:%Y%m%d}.xml",
        )
    if stadium == 1:
        return (
            f"kiryu_{kind}_report",
            f"https://www.kiryu-kyotei.com/modules/datafile/?page=index_{kind}rank",
        )
    raise ValueError("機材資料の確認に未対応の場です")
