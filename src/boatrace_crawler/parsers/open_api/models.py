from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, StrictInt, field_validator

from boatrace_crawler.parsers.wind import VERSION, classify_wind

Lane = Annotated[StrictInt, Field(ge=1, le=6)]
Code = Annotated[StrictInt, Field(ge=0, le=255)]
Number = Annotated[StrictInt, Field(ge=0, le=65535)]
Value = Annotated[Decimal, Field(max_digits=5, decimal_places=2)]
Timing = Annotated[Decimal, Field(max_digits=5, decimal_places=3)]
JST = ZoneInfo("Asia/Tokyo")


class EntryProgram(BaseModel):
    entry_number: Lane
    racer_number: Number | None = Field(None, validation_alias="number")
    racer_name: str | None = Field(None, validation_alias="name", max_length=80)
    rank_label: str | None = Field(
        None, validation_alias="rank_number_source", max_length=32
    )
    branch_label: str | None = Field(
        None, validation_alias="branch_number_source", max_length=32
    )
    birthplace_label: str | None = Field(
        None, validation_alias="birthplace_number_source", max_length=32
    )
    rank_number: Code | None = None
    branch_number: Code | None = None
    birthplace_number: Code | None = None
    age: Code | None = None
    weight_kg: Value | None = Field(None, validation_alias="weight")
    flying_count: Code | None = None
    late_count: Code | None = None
    average_st: Timing | None = Field(None, validation_alias="average_start_timing")
    national_win_rate: Value | None = None
    local_win_rate: Value | None = None
    motor_number: Number | None = None
    boat_number: Number | None = None
    national_top_2_percent: Value | None = None
    national_top_3_percent: Value | None = None
    local_top_2_percent: Value | None = None
    local_top_3_percent: Value | None = None
    motor_top_2_percent: Value | None = None
    motor_top_3_percent: Value | None = None
    boat_top_2_percent: Value | None = None
    boat_top_3_percent: Value | None = None
    motor_id: None = None
    boat_id: None = None


class Preview(BaseModel):
    entry_number: Lane
    exhibition_course: Lane | None = Field(None, validation_alias="course_number")
    exhibition_st: Timing | None = Field(None, validation_alias="start_timing")
    exhibition_time_sec: Decimal | None = Field(
        None, validation_alias="exhibition_time", max_digits=6, decimal_places=3
    )
    weight_kg: Value | None = Field(None, validation_alias="weight")
    weight_adjustment_kg: Value | None = Field(
        None, validation_alias="weight_adjustment"
    )
    tilt_deg: Decimal | None = Field(
        None, validation_alias="tilt_adjustment", max_digits=4, decimal_places=2
    )
    propeller_label: str | None = Field(
        None, validation_alias="propeller", max_length=16
    )
    parts: list[dict] | None = None


class Weather(BaseModel):
    phase: Literal["preview", "result"]
    weather_label: str | None = Field(
        None, validation_alias="weather_number_source", max_length=32
    )
    wind_direction_label: str | None = Field(
        None, validation_alias="wind_direction_number_source", max_length=64
    )
    weather_number: Code | None = None
    wind_speed_mps: Number | None = Field(None, validation_alias="wind_speed")
    wind_direction_number: Code | None = None
    wave_height_cm: Number | None = Field(None, validation_alias="wave_height")
    air_temperature_c: Value | None = Field(None, validation_alias="air_temperature")
    water_temperature_c: Value | None = Field(
        None, validation_alias="water_temperature"
    )

    relative_wind_direction: str | None = None
    wind_mapping_version: str | None = None

    def derive_wind(self, source: str) -> None:
        self.relative_wind_direction = classify_wind(
            source, self.wind_direction_number, self.wind_direction_label
        )
        self.wind_mapping_version = VERSION if self.relative_wind_direction else None


class EntryResult(BaseModel):
    entry_number: Lane
    racer_number: Number | None = Field(None, validation_alias="number")
    racer_name: str | None = Field(None, validation_alias="name", max_length=80)
    accident_info: str | None = None
    race_time_label: str | None = None
    race_time_sec: Decimal | None = None
    actual_course: Lane | None = Field(None, validation_alias="course_number")
    actual_st: Timing | None = Field(None, validation_alias="start_timing")
    place_code: Code | None = Field(None, validation_alias="place_number")
    place_label: str | None = Field(
        None, validation_alias="place_number_source", max_length=32
    )


class Payout(BaseModel):
    bet_type: str = Field(min_length=1, max_length=24)
    item_index: Number
    combination: str | None = Field(None, max_length=16)
    popularity: Number | None = Field(None, ge=1)
    amount_yen: StrictInt | None = Field(
        None, validation_alias="amount", ge=0, le=4294967295
    )
    label: str | None = Field(None, max_length=64)


class Result(BaseModel):
    technique_label: str | None = Field(
        None, validation_alias="technique_number_source", max_length=32
    )
    result_status: str | None = None
    technique_number: Code | None = None
    remarks: str | None = None
    refund_entries: list[Lane] | None = Field(None, validation_alias="refunds")
    entries: list[EntryResult]
    payouts: list[Payout]


class RaceProgram(BaseModel):
    closed_at_utc: datetime | None = Field(None, validation_alias="closed_at")
    grade_label: str | None = Field(
        None, validation_alias="grade_number_source", max_length=32
    )
    grade_number: Code | None = None
    title: str | None = Field(None, max_length=255)
    subtitle: str | None = Field(None, max_length=255)
    distance_m: Number | None = Field(None, validation_alias="distance")
    day_number: Code | None = None
    day_label: str | None = Field(
        None, validation_alias="day_number_source", max_length=32
    )

    @field_validator("closed_at_utc", mode="before")
    @classmethod
    def from_jst(cls, value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("締切日時が不正です")
        return (
            datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
            .replace(tzinfo=JST)
            .astimezone(UTC)
        )


class Race(BaseModel):
    race_date: date
    stadium_number: int
    race_number: int
    meeting_id: None = None
    program: RaceProgram
    entries: list[EntryProgram]
    previews: list[Preview]
    weather: list[Weather]
    result: Result | None
