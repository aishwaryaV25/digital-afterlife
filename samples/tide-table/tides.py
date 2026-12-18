"""Hourly tides for Lantern Harbour, measured above the harbour chart datum."""

from math import cos, radians

from tabulate import tabulate

# Name, amplitude in metres, angular speed in degrees/hour, phase at midnight.
CONSTITUENTS = (
    ("Principal lunar", 1.18, 28.9841042, 42.0),
    ("Principal solar", 0.41, 30.0, 68.0),
    ("Lunisolar diurnal", 0.23, 15.0410686, 135.0),
)
MEAN_HEIGHT = 2.4


def height(hour: int) -> float:
    return MEAN_HEIGHT + sum(
        amplitude * cos(radians(speed * hour - phase)) for _, amplitude, speed, phase in CONSTITUENTS
    )


def main() -> None:
    rows = [(f"{hour:02d}:00", height(hour)) for hour in range(24)]
    print("Lantern Harbour | Example day")
    print(tabulate(rows, headers=("Local time", "Height (m)"), tablefmt="simple", floatfmt=".2f"))


if __name__ == "__main__":
    main()
