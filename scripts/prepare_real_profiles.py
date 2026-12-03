#!/usr/bin/env python3
"""Prepare GridLAB-D players from the supplied household and water-draw profiles.

The course package provides pools of one-minute profiles in ``data/input``:

* ``house_profile_<id>.csv`` -- household real power in kW, excluding water
  heating;
* ``water_draw_<id>.csv`` -- hot-water draw in gallons per minute (gpm).

The three-house model uses three household profiles and three distinct water
draw profiles.  By default the script selects IDs 1, 2, and 3 for both pools, so
house ``N`` receives ``house_profile_N.csv`` and ``water_draw_N.csv``.  The
selection is deterministic and is recorded in ``data/selected_profiles.json``.

Units and conversions
---------------------
household demand : kW, nominal real power excluding water heating
water draw       : gal/min (gpm), hot-water draw entering the water heater

``triplex_load`` base powers are apparent power in VA.  With a common 0.95
lagging power factor the conversion is

    base_power_leg = (demand_kw * 1000 / 2) / 0.95

for a balanced split between the two 120 V legs.

The water-draw player drives ``waterheater.water_demand`` directly in gpm; it is
not an electrical power input.  Missing or invalid inputs are rejected rather
than silently replaced with zero demand.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "data" / "input"
SELECTED_DIR = ROOT / "data" / "selected"
PLAYER_DIR = ROOT / "data" / "players"

# The supplied profiles all cover this day.  Keep this in sync with glm/model.glm.
DEFAULT_START = pd.Timestamp("2025-09-01 00:00:00")
PERIODS = 24 * 60 + 1  # inclusive 00:00 through 24:00
POWER_FACTOR = 0.95
DEFAULT_HOUSE_IDS = (1, 2, 3)
DEFAULT_WATER_IDS = (1, 2, 3)


def available_profile_ids(directory: Path, prefix: str) -> list[int]:
    """Return sorted integer IDs for files named ``<prefix>_<id>.csv``."""
    ids = []
    for path in directory.glob(f"{prefix}_*.csv"):
        match = re.fullmatch(rf"{re.escape(prefix)}_(\d+)\.csv", path.name)
        if match:
            ids.append(int(match.group(1)))
    return sorted(ids)


def read_house_profile(path: Path, start: pd.Timestamp) -> pd.Series:
    """Read and validate one supplied household demand profile."""
    frame = pd.read_csv(path)
    time_column = next(
        (column for column in frame.columns
         if column.strip().lower() in {"time", "timestamp"}),
        None,
    )
    power_columns = [
        column for column in frame.columns
        if column != time_column and "power" in column.lower()
    ]
    if time_column is None or len(power_columns) != 1:
        raise ValueError(
            f"{path.name}: expected one time column and one house-power column; "
            f"found {list(frame.columns)}"
        )

    timestamps = pd.to_datetime(frame[time_column], errors="raise")
    values = pd.to_numeric(frame[power_columns[0]], errors="raise")
    series = pd.Series(values.to_numpy(), index=timestamps, name=path.stem)

    if len(series) != 1440:
        raise ValueError(
            f"{path.name}: expected 1440 minute samples, found {len(series)}"
        )
    if series.index.has_duplicates:
        raise ValueError(f"{path.name}: duplicate timestamps")
    if not series.index.is_monotonic_increasing:
        raise ValueError(f"{path.name}: timestamps are not strictly increasing")
    expected = pd.date_range(start, periods=1440, freq="1min")
    if not series.index.equals(expected):
        raise ValueError(
            f"{path.name}: expected {expected[0]} through {expected[-1]}, "
            f"found {series.index[0]} through {series.index[-1]}"
        )
    if series.isna().any():
        raise ValueError(f"{path.name}: missing demand values")
    if (series < 0).any():
        raise ValueError(f"{path.name}: negative demand values")
    return series


def read_water_draw(path: Path, start: pd.Timestamp) -> tuple[pd.Series, int]:
    """Read, validate, and de-duplicate a minute-by-minute water-draw file.

    The supplied files have no header and two columns: timestamp and gpm.
    Duplicate timestamps are summed because they represent simultaneous draw
    events (for example two fixtures in the same minute).
    """
    frame = pd.read_csv(path, header=None, names=["timestamp", "water_gpm"])
    # Tolerate a header row if one is present.
    if not pd.api.types.is_datetime64_any_dtype(frame["timestamp"]):
        first = pd.to_datetime(frame["timestamp"].iloc[0], errors="coerce")
        if pd.isna(first):
            frame = pd.read_csv(path)
            time_column = next(
                (column for column in frame.columns
                 if column.strip().lower() in {"time", "timestamp"}),
                None,
            )
            water_columns = [
                column for column in frame.columns
                if column != time_column
                and ("water" in column.lower() or "gpm" in column.lower())
            ]
            if time_column is None or len(water_columns) != 1:
                raise ValueError(
                    f"{path.name}: expected one time column and one water-gpm "
                    f"column; found {list(frame.columns)}"
                )
            frame = frame.rename(columns={time_column: "timestamp",
                                          water_columns[0]: "water_gpm"})

    timestamps = pd.to_datetime(frame["timestamp"], errors="raise")
    values = pd.to_numeric(frame["water_gpm"], errors="raise")
    if values.isna().any():
        raise ValueError(f"{path.name}: missing water-draw values")
    if (values < 0).any():
        raise ValueError(f"{path.name}: negative water-draw values")

    series = pd.Series(values.to_numpy(), index=timestamps, name="water_gpm")
    duplicate_count = int(series.index.duplicated().sum())
    if duplicate_count:
        series = series.groupby(level=0).sum()

    expected = pd.date_range(start, periods=1440, freq="1min")
    missing = expected.difference(series.index)
    extra = series.index.difference(expected)
    if len(missing) or len(extra):
        raise ValueError(
            f"{path.name}: expected the full minute grid {expected[0]} through "
            f"{expected[-1]}; missing={len(missing)} extra={len(extra)}"
        )
    series = series.reindex(expected)
    return series, duplicate_count


def write_player_load(path: Path, demand_kw: pd.Series) -> None:
    values_va = demand_kw.to_numpy() * 1000.0 / 2.0 / POWER_FACTOR
    lines = ["# timestamp,base_power_1_VA,base_power_2_VA"]
    for timestamp, value in zip(demand_kw.index, values_va):
        lines.append(f"{timestamp:%Y-%m-%d %H:%M:%S},{value:.6f},{value:.6f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_player_water(path: Path, water_gpm: pd.Series) -> None:
    lines = ["# timestamp,water_demand_gpm"]
    for timestamp, value in zip(water_gpm.index, water_gpm.to_numpy()):
        lines.append(f"{timestamp:%Y-%m-%d %H:%M:%S},{value:.6f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_ids(text: str, label: str) -> list[int]:
    values = [int(value) for value in text.split(",") if value.strip()]
    if len(values) != 3:
        raise SystemExit(f"Exactly three {label} are required; got {values}.")
    if len(set(values)) != 3:
        raise SystemExit(f"The three {label} must be distinct; got {values}.")
    return values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--house-ids",
        default=",".join(str(value) for value in DEFAULT_HOUSE_IDS),
        help="Comma-separated household profile IDs from data/input (default: 1,2,3).",
    )
    parser.add_argument(
        "--water-ids",
        default="",
        help=(
            "Comma-separated water-draw profile IDs from data/input. "
            "Default: use the same IDs as --house-ids."
        ),
    )
    parser.add_argument(
        "--water-files",
        default="",
        help=(
            "Optional comma-separated water-draw paths, one per house, instead "
            "of --water-ids."
        ),
    )
    parser.add_argument(
        "--start",
        default=DEFAULT_START.strftime("%Y-%m-%d %H:%M:%S"),
        help="Simulation start timestamp (default: 2025-09-01 00:00:00).",
    )
    args = parser.parse_args()

    start = pd.Timestamp(args.start)
    if start != DEFAULT_START:
        raise SystemExit(
            f"This model clock is fixed to {DEFAULT_START}; got --start {start}."
        )

    house_ids = parse_ids(args.house_ids, "house profile IDs")
    available_houses = set(available_profile_ids(INPUT_DIR, "house_profile"))
    missing_houses = [value for value in house_ids if value not in available_houses]
    if missing_houses:
        raise SystemExit(
            f"Missing house profile IDs in {INPUT_DIR}: {missing_houses}"
        )

    if args.water_files and args.water_ids:
        raise SystemExit("Use either --water-ids or --water-files, not both.")

    if args.water_files:
        water_paths = []
        for value in args.water_files.split(","):
            if not value.strip():
                continue
            path = Path(value.strip()).expanduser()
            water_paths.append(path if path.is_absolute() else ROOT / path)
        if len(water_paths) != 3:
            raise SystemExit(
                f"Exactly three water-draw files are required; got {len(water_paths)}."
            )
        if len({path.resolve() for path in water_paths}) != 3:
            raise SystemExit("The three water-draw files must be distinct.")
    else:
        water_ids = (
            parse_ids(args.water_ids, "water-draw profile IDs")
            if args.water_ids
            else list(house_ids)
        )
        available_water = set(available_profile_ids(INPUT_DIR, "water_draw"))
        missing_water = [value for value in water_ids if value not in available_water]
        if missing_water:
            raise SystemExit(
                f"Missing water-draw profile IDs in {INPUT_DIR}: {missing_water}"
            )
        water_paths = [
            INPUT_DIR / f"water_draw_{value}.csv" for value in water_ids
        ]

    for path in water_paths:
        if not path.exists():
            raise SystemExit(f"Water-draw file not found: {path}")

    SELECTED_DIR.mkdir(parents=True, exist_ok=True)
    PLAYER_DIR.mkdir(parents=True, exist_ok=True)

    metadata = {
        "selection_rule": (
            "house N <- house_profile_<id>.csv and water_draw_<id>.csv for the "
            "three selected IDs"
        ),
        "selected_house_ids": house_ids,
        "source_dir": "data/input",
        "simulation_start": str(start),
        "periods": PERIODS,
        "power_factor": POWER_FACTOR,
        "conversion": "base_power_1 = base_power_2 = demand_kw*1000/2/0.95 VA",
        "water_assignment": (
            "one distinct supplied water-draw profile per water heater; "
            "water_demand is driven in gpm"
        ),
        "water_files": [str(path.relative_to(ROOT)) for path in water_paths],
        "houses": {},
    }

    for service, (house_id, water_path) in enumerate(
        zip(house_ids, water_paths), start=1
    ):
        source = INPUT_DIR / f"house_profile_{house_id}.csv"
        demand = read_house_profile(source, start)
        # The supplied files end at 23:59.  Add the closing 24:00 sample so the
        # player covers the full simulated day.
        demand = pd.concat([
            demand,
            pd.Series([demand.iloc[-1]], index=[start + pd.Timedelta(days=1)]),
        ])

        water_base, duplicate_count = read_water_draw(water_path, start)
        water = pd.concat([
            water_base,
            pd.Series([0.0], index=[start + pd.Timedelta(days=1)]),
        ])

        # Keep a normalized copy of the selected inputs alongside the players.
        pd.DataFrame({
            "timestamp": demand.index,
            "demand_kw": demand.to_numpy(),
        }).to_csv(SELECTED_DIR / f"house{service}_demand.csv", index=False,
                  float_format="%.9f")
        pd.DataFrame({
            "timestamp": water.index,
            "water_gpm": water.to_numpy(),
        }).to_csv(SELECTED_DIR / f"house{service}_water.csv", index=False,
                  float_format="%.9f")

        write_player_load(PLAYER_DIR / f"house{service}_load.player", demand)
        write_player_water(PLAYER_DIR / f"house{service}_water.player", water)

        metadata["houses"][f"house{service}"] = {
            "source_file": str(source.relative_to(ROOT)),
            "peak_demand_kw": round(float(demand.max()), 6),
            "daily_energy_kwh": round(float(demand.iloc[:-1].sum() / 60.0), 6),
            "minimum_demand_kw": round(float(demand.min()), 6),
            "water_source_file": str(water_path.relative_to(ROOT)),
            "peak_water_gpm": round(float(water_base.max()), 6),
            "daily_water_gal": round(float(water_base.sum()), 6),
            "water_nonzero_minutes": int((water_base > 0).sum()),
            "water_duplicate_timestamps_summed": duplicate_count,
        }
        print(
            f"house{service}: {source.name}  peak={demand.max():.3f} kW  "
            f"energy={demand.iloc[:-1].sum() / 60.0:.3f} kWh/day  |  "
            f"{water_path.name}  {water_base.sum():.3f} gal/day  "
            f"peak={water_base.max():.3f} gpm  "
            f"duplicates={duplicate_count}"
        )

    (ROOT / "data" / "selected_profiles.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote selected CSVs to {SELECTED_DIR.relative_to(ROOT)}")
    print(f"Wrote player files to {PLAYER_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
