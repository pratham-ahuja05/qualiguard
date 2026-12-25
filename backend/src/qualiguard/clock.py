"""Injectable time, so business-date rules can be tested with a frozen clock."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


class Clock:
    def __init__(self, business_timezone: str) -> None:
        self.timezone = ZoneInfo(business_timezone)

    def now(self) -> datetime:
        return datetime.now(UTC)

    def business_date(self) -> date:
        return self.now().astimezone(self.timezone).date()


class FrozenClock(Clock):
    def __init__(self, business_timezone: str, instant: datetime) -> None:
        super().__init__(business_timezone)
        self.instant = instant

    def now(self) -> datetime:
        return self.instant
