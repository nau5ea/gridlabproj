#!/usr/bin/env python3
"""Independently validate the GridLAB-D recorder output.

Checks
------
* every expected recorder file has 1440 one-minute rows and no missing values;
* constant-power household demand reproduces the supplied input profiles;
* service-meter real power equals household load + water-heater demand;
* transformer primary input exceeds the sum of service meters by the losses;
* transformer current agrees with apparent power / primary voltage;
* all service voltages stay inside the 0.95-1.05 p.u. window;
* water-heater draws match the selected players and element state is consistent;
* every run in ``outputs/runs.csv`` exited successfully.

Writes ``outputs/analysis/validation_checks.json``.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from gridlab_io import (
    OUTPUT_DIR,
    ROOT,
    load_house_load,
    load_service,
    load_transformer,
    load_water_heater,
    output_prefix,
)

ANALYSIS_DIR = OUTPUT_DIR / "analysis"
CASES = ["constant_power", "constant_current", "constant_impedance", "mixed"]
CANDIDATES = [10.0, 15.0, 25.0, 37.5]
NOMINAL_LEG_V = 120.0
V_MIN_PU = 0.95
V_MAX_PU = 1.05
PRIMARY_V = 7200.0


def _expected_recorders(case: str, rating: float) -> list[Path]:
    prefix = output_prefix(case, rating)
    names = ["transformer"] + [f"service{i}" for i in (1, 2, 3)]
    names += [f"house{i}_load" for i in (1, 2, 3)]
    names += [f"house{i}_thermal" for i in (1, 2, 3)]
    names += [f"wh{i}" for i in (1, 2, 3)]
    return [OUTPUT_DIR / f"{prefix}_{name}.csv" for name in names]


def _read_inputs() -> tuple[list[pd.DataFrame], list[pd.DataFrame]]:
    demand = [
        pd.read_csv(ROOT / "data" / "selected" / f"house{i}_demand.csv")
        for i in (1, 2, 3)
    ]
    water = [
        pd.read_csv(ROOT / "data" / "selected" / f"house{i}_water.csv")
        for i in (1, 2, 3)
    ]
    return demand, water


def check_run(case: str, rating: float, demand_inputs, water_inputs) -> dict:
    transformer = load_transformer(case, rating)
    services = [load_service(case, rating, i) for i in (1, 2, 3)]
    loads = [load_house_load(case, rating, i) for i in (1, 2, 3)]
    heaters = [load_water_heater(case, rating, i) for i in (1, 2, 3)]

    timestamps = transformer["timestamp"]
    n = len(timestamps)
    p_in = transformer["power_in"].to_numpy().real
    s_in = np.abs(transformer["power_in"].to_numpy())
    p_services = sum(frame["measured_power"].to_numpy().real for frame in services)
    diff = p_in - p_services

    current = np.maximum.reduce([
        np.abs(transformer[f"current_in_{phase}"].to_numpy())
        for phase in ("A", "B", "C")
    ])
    current_error = float(np.max(np.abs(current - s_in / PRIMARY_V)))

    voltages = np.concatenate([
        np.abs(frame[column].to_numpy())
        for frame in services for column in ("voltage_1", "voltage_2")
    ])
    voltage_pu = voltages / NOMINAL_LEG_V
    voltage_violations = int(
        ((voltage_pu < V_MIN_PU) | (voltage_pu > V_MAX_PU)).sum()
    )

    houses = []
    for index, (service, load, heater) in enumerate(
        zip(services, loads, heaters), start=1
    ):
        service_p = service["measured_power"].to_numpy().real
        load_p = load["measured_power"].to_numpy().real
        wh_p = heater["actual_load_kw"].to_numpy() * 1000.0
        component_diff = service_p - (load_p + wh_p)

        input_demand = demand_inputs[index - 1]["demand_kw"].to_numpy()[:n] * 1000.0
        input_water = water_inputs[index - 1]["water_gpm"].to_numpy()[:n]
        demand_error = (
            float(np.max(np.abs(load_p - input_demand)) / 1000.0)
            if case == "constant_power" else None
        )
        water_error = float(np.max(np.abs(
            heater["water_demand_gpm"].to_numpy() - input_water
        )))

        on = heater["is_on"].to_numpy().astype(bool)
        element_on = heater["actual_load_kw"].to_numpy() > 0.1
        state_mismatch = int((on != element_on).sum())

        houses.append({
            "house": index,
            "input_demand_max_abs_error_kw": demand_error,
            "input_water_max_abs_error_gpm": water_error,
            "service_minus_components_max_abs_kw": float(
                np.max(np.abs(component_diff)) / 1000.0
            ),
            "service_minus_components_energy_kwh": float(
                component_diff.sum() / 60.0 / 1000.0
            ),
            "water_heater_energy_kwh": float(heater["actual_load_kw"].sum() / 60.0),
            "water_heater_on_minutes": int(on.sum()),
            "water_heater_state_mismatches": state_mismatch,
            "water_heater_min_temperature_degF": float(
                heater["temperature_degF"].min()
            ),
            "water_heater_max_temperature_degF": float(
                heater["temperature_degF"].max()
            ),
            "water_draw_gal": float(heater["water_demand_gpm"].sum()),
        })

    return {
        "case": case,
        "xfmr_kva": rating,
        "rows": n,
        "start": str(timestamps.iloc[0]),
        "end": str(timestamps.iloc[-1]),
        "transformer_peak_kva": float(s_in.max() / 1000.0),
        "transformer_peak_loading_pct": float(100.0 * s_in.max() / (rating * 1000.0)),
        "transformer_peak_current_a": float(current.max()),
        "transformer_current_vs_s_over_v_max_error_a": current_error,
        "source_minus_service_max_kw": float(diff.max() / 1000.0),
        "source_minus_service_min_kw": float(diff.min() / 1000.0),
        "source_minus_service_energy_kwh": float(diff.sum() / 60.0 / 1000.0),
        "min_voltage_pu": float(voltage_pu.min()),
        "max_voltage_pu": float(voltage_pu.max()),
        "voltage_violation_samples": voltage_violations,
        "houses": houses,
    }


def main() -> None:
    demand_inputs, water_inputs = _read_inputs()
    checks = []
    missing_files = []
    bad_rows = []
    nan_files = []

    for rating in CANDIDATES:
        for case in CASES:
            for path in _expected_recorders(case, rating):
                if not path.exists():
                    missing_files.append(str(path.relative_to(ROOT)))
                    continue
                raw = pd.read_csv(path, comment="#", header=None)
                if len(raw) != 1440:
                    bad_rows.append({
                        "file": str(path.relative_to(ROOT)),
                        "rows": int(len(raw)),
                    })
                if raw.isna().any().any():
                    nan_files.append(str(path.relative_to(ROOT)))

            if any(not path.exists() for path in _expected_recorders(case, rating)):
                continue
            checks.append(check_run(case, rating, demand_inputs, water_inputs))

    runs = pd.read_csv(OUTPUT_DIR / "runs.csv")
    failed_runs = runs[runs["exit_code"] != 0][["case", "xfmr_kva", "exit_code"]]
    failed_runs = failed_runs.to_dict("records")

    report = {
        "checks": checks,
        "missing_files": missing_files,
        "recorder_row_count_errors": bad_rows,
        "recorder_nan_files": nan_files,
        "run_manifest_failures": failed_runs,
        "summary": {
            "runs_checked": len(checks),
            "max_input_demand_error_kw": max(
                (house["input_demand_max_abs_error_kw"] or 0.0)
                for check in checks for house in check["houses"]
            ),
            "max_input_water_error_gpm": max(
                house["input_water_max_abs_error_gpm"]
                for check in checks for house in check["houses"]
            ),
            "max_source_service_difference_kw": max(
                check["source_minus_service_max_kw"] for check in checks
            ),
            "min_source_service_difference_kw": min(
                check["source_minus_service_min_kw"] for check in checks
            ),
            "max_service_component_difference_kw": max(
                house["service_minus_components_max_abs_kw"]
                for check in checks for house in check["houses"]
            ),
            "max_transformer_current_error_a": max(
                check["transformer_current_vs_s_over_v_max_error_a"]
                for check in checks
            ),
            "min_voltage_pu_all_runs": min(
                check["min_voltage_pu"] for check in checks
            ),
            "max_voltage_pu_all_runs": max(
                check["max_voltage_pu"] for check in checks
            ),
            "voltage_violation_samples_all_runs": sum(
                check["voltage_violation_samples"] for check in checks
            ),
            "water_heater_state_mismatches_all_runs": sum(
                house["water_heater_state_mismatches"]
                for check in checks for house in check["houses"]
            ),
        },
    }

    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    path = ANALYSIS_DIR / "validation_checks.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    summary = report["summary"]
    print(f"Runs checked: {summary['runs_checked']}")
    print(f"Missing recorder files: {len(missing_files)}")
    print(f"Recorder row-count errors: {len(bad_rows)}")
    print(f"Recorder files with NaNs: {len(nan_files)}")
    print(f"Failed runs in manifest: {len(failed_runs)}")
    print(f"Max household input error: {summary['max_input_demand_error_kw']:.3e} kW")
    print(f"Max water input error: {summary['max_input_water_error_gpm']:.3e} gpm")
    print(
        "Source - service difference: "
        f"{summary['min_source_service_difference_kw']:.4f} to "
        f"{summary['max_source_service_difference_kw']:.4f} kW"
    )
    print(
        "Max service component difference: "
        f"{summary['max_service_component_difference_kw']:.4f} kW"
    )
    print(
        "Max transformer current error: "
        f"{summary['max_transformer_current_error_a']:.4f} A"
    )
    print(
        "Voltage range: "
        f"{summary['min_voltage_pu_all_runs']:.5f} to "
        f"{summary['max_voltage_pu_all_runs']:.5f} p.u.; "
        f"violations={summary['voltage_violation_samples_all_runs']}"
    )
    print(
        "Water-heater state mismatches: "
        f"{summary['water_heater_state_mismatches_all_runs']}"
    )
    print(f"Wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
