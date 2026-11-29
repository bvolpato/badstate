"""Coarse times."""

DAY = 86_400


def day_of(moment: float) -> float:
    return moment - moment % DAY
