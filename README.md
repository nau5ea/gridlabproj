# EE 5/430 Term Project: Load Modeling Using GridLAB-D

Implementation of the three-house residential load study described in
`GridLAB-D Project.pdf`.

The model represents three houses on the secondary of one shared single-phase
center-tapped transformer.  Each house has:

- one `triplex_load` for household demand excluding water heating, driven by a
  player;
- one explicit `waterheater` for water-heating demand, driven by a gpm
  water-draw player;
- one `triplex_meter` upstream of both loads.

The project includes the four required ZIP cases, a transformer-candidate
runner, measurement extraction, an independent validation pass, plots, a
one-line diagram, and the final report.

## GridLAB-D version

This project was executed with:

```text
GridLAB-D 5.3.0-20236 (e1841e1e:master) 64-bit LINUX RELEASE
```

The runner uses `gridlabd` from `PATH`, the `GRIDLABD` environment variable, or
the sibling build tree `../gridlab-d/cmake-build/bin/gridlabd`.

## Quick start

From the repository root, either run the steps below or use `make all`.

```bash
# 1. Select three supplied house profiles and three distinct water-draw files.
python3 scripts/prepare_real_profiles.py

# 2. Run the four ZIP cases for all transformer candidates.
python3 scripts/run_cases.py --all-candidates

# 3. Compute Task 2/3 metrics and the candidate comparison.
python3 scripts/analyze.py

# 4. Create the figures.
python3 scripts/plot_results.py

# 5. Validate the recorder output independently.
python3 scripts/verify_results.py

# 6. Optional: rebuild the one-line diagrams.
make diagram
```

A single case can be run directly:

```bash
gridlabd -W . glm/cases/constant_power.glm
```

Run GridLAB-D from the repository root.  The model references player files and
writes recorder output with paths relative to the working directory.
`scripts/run_cases.py` writes the generated wrapper GLMs for each
(case, rating) pair to `glm/cases/generated/` and records their commands in
`outputs/runs.csv`.

The house objects emit a `no climate data found, using static data` warning
because HVAC is disabled and no weather file is supplied.  That warning does not
affect the electrical results.

## Selected data

The supplied pool contains 120 one-minute household profiles and 120 one-minute
water-draw profiles for 2025-09-01.  The model uses IDs 1, 2, and 3
deterministically, so house `N` receives:

| House | Household profile | Water-draw profile |
|---:|---|---|
| 1 | `data/input/house_profile_1.csv` | `data/input/water_draw_1.csv` |
| 2 | `data/input/house_profile_2.csv` | `data/input/water_draw_2.csv` |
| 3 | `data/input/house_profile_3.csv` | `data/input/water_draw_3.csv` |

The three water-draw files are distinct.  They are applied one per water heater
through `waterheater.water_demand` in gpm; they are not electrical power inputs.
The selection is recorded in `data/selected_profiles.json`, and normalized
copies are in `data/selected/`.

Household demand is nominal real power in kW.  It is converted to per-leg
apparent power for the balanced `triplex_load`:

```text
base_power_leg = (P_kW * 1000 / 2) / 0.95  VA
```

The 0.95 lagging power factor is a study assumption applied to every ZIP
component, not a property inferred from the data.

## Repository layout

```text
glm/
  model.glm                 three-house model, shared transformer, recorders
  cases/
    constant_power.glm      ZIP case 1
    constant_current.glm    ZIP case 2
    constant_impedance.glm  ZIP case 3
    mixed.glm               ZIP case 4 (30% P, 30% I, 40% Z)

data/
  input/                    supplied house_profile_<id>.csv and water_draw_<id>.csv pools
  selected/                 normalized copies of the three selected demand and water profiles
  players/                  GridLAB-D player files (VA and gpm)
  selected_profiles.json    selected IDs, units, conversions, and water assignment
  profiles_metadata.json    legacy placeholder metadata (not used for the run)

scripts/
  prepare_real_profiles.py  select supplied profiles -> player files
  generate_profiles.py      legacy synthetic fallback generator
  run_cases.py              ZIP/candidate runner and outputs/runs.csv manifest
  gridlab_io.py             recorder readers and complex-value parser
  analyze.py                ZIP and candidate metrics, recommendation
  verify_results.py         independent numerical and completeness checks
  plot_results.py           Task 2/3 figures

docs/
  one_line_diagram.dot/.png/.svg        Graphviz version
  one_line_diagram_tikz.tex/.pdf/.png   LaTeX/TikZ version
  input_assignment_table.md

outputs/
  *.csv                     recorder output (one set per case and rating)
  runs.csv                  run manifest
  analysis/                 metrics tables, validation checks, recommendation
  logs/                     GridLAB-D console logs

figures/                    generated Task 2/3 plots
report/                     IEEE-style report source and PDF
```

## Model details

### Network

- 7.2 kV primary swing node (`source_bus`, phase C-N).
- Shared `transformer_configuration` with
  `connect_type SINGLE_PHASE_CENTER_TAPPED`, 7200 V primary, 120 V secondary
  leg-to-neutral (240 V leg-to-leg).
- Transformer candidates: 10, 15, 25, and 37.5 kVA.  The case files and the
  model default use the selected 15 kVA rating.
- 240/120 V triplex secondary bus and 50/75/100 ft triplex service drops.
- One `triplex_meter` per service.  The household `triplex_load` and the
  water-heater `house` are both downstream of that meter.

### Load objects

- `house_load_1/2/3` are `triplex_load` objects.  Their `base_power_1` and
  `base_power_2` are driven by `data/players/houseN_load.player`.
- The player values are apparent power in VA:
  `base_power_leg = (P_kW * 1000 / 2) / 0.95`.
- The household demand is split equally between the two 120 V legs.  Phase
  redistribution is not performed.
- A common 0.95 lagging power factor is used for all ZIP components.
- `house_1/2/3` are used only as thermal hosts for the water heaters.  HVAC is
  disabled with `heating_system_type NONE`, `cooling_system_type NONE`,
  `auxiliary_system_type NONE`, `system_mode OFF`, and
  `thermostat_control NONE`.  `module residential { implicit_enduses NONE; }`
  disables implicit appliance demand.
- `wh_1/2/3` are explicit `waterheater` objects with the required settings:
  indoor, 120 degF setpoint, 50 gal tank, 2 degF dead band, 4.5 kW element,
  60 degF inlet, and tank UA 3.3 Btu/(h*degF).
- The initial tank state is 120 degF and a full tank.  This is documented in the
  GLM and in `docs/input_assignment_table.md`.

### Measurement boundaries

- Transformer loading: `xfmr.power_in` (primary-side input apparent power).
- Transformer losses: `xfmr.power_in - xfmr.power_out`.
- Service combined demand: `service_meter_N.measured_power`, downstream of the
  service drop and upstream of both the household load and water heater.
- Source-to-service balance: transformer primary input real power minus the sum
  of the three service-meter real powers.  The difference contains transformer
  and service-drop losses inside that boundary.
- Service voltage: `measured_voltage_1` and `measured_voltage_2`, interpreted as
  line-to-neutral magnitudes on a 120 V base.  The reported line-to-line value
  is the sum of the two leg-to-neutral magnitudes, with a 240 V base.

### ZIP cases

All four cases use the same nominal household profiles, water draws,
water-heater settings, initial conditions, and network configuration:

| Case | P | I | Z |
|---|---:|---:|---:|
| `constant_power` | 1.00 | 0.00 | 0.00 |
| `constant_current` | 0.00 | 1.00 | 0.00 |
| `constant_impedance` | 0.00 | 0.00 | 1.00 |
| `mixed` | 0.30 | 0.30 | 0.40 |

Only the three `triplex_load` objects receive the ZIP fractions.  The explicit
water-heater models are unchanged and may respond electrically to the changed
voltage.

## Results

`scripts/analyze.py` writes:

- `outputs/analysis/case_metrics.csv`
- `outputs/analysis/candidate_comparison.csv`
- `outputs/analysis/zip_comparison.csv`
- `outputs/analysis/recommendation.json`
- `outputs/analysis/summary_<case>_xfmr<rating>kva.json`

`scripts/verify_results.py` writes
`outputs/analysis/validation_checks.json`.

`scripts/plot_results.py` writes:

- `figures/demand_components_<case>.png`
- `figures/source_service_balance_<case>.png`
- `figures/water_heaters_<case>.png`
- `figures/zip_comparison.png`
- `figures/candidate_loading.png`
- `figures/candidate_voltage.png`

The final run selects **15 kVA**.  The 10 kVA candidate, the smallest provided,
exceeds 100% nameplate loading for four one-minute samples in every ZIP case.
The 15 kVA candidate remains below 100% in all four cases and keeps all service
voltages within 0.95-1.05 p.u.  All 16 GridLAB-D runs completed successfully.

ZIP comparison at 15 kVA:

| Case | Peak transformer input (kVA) | Peak loading (%) | Min leg voltage (p.u.) | Max leg voltage (p.u.) | Transformer energy (kWh/day) | Service energy (kWh/day) | Loss energy (kWh/day) |
|---|---:|---:|---:|---:|---:|---:|---:|
| constant power | 10.485 | 69.901 | 0.98296 | 0.99788 | 59.227 | 59.043 | 0.1840 |
| constant current | 10.396 | 69.303 | 0.98317 | 0.99788 | 58.947 | 58.765 | 0.1821 |
| constant impedance | 10.287 | 68.578 | 0.98337 | 0.99788 | 58.670 | 58.490 | 0.1801 |
| mixed | 10.375 | 69.167 | 0.98319 | 0.99788 | 58.919 | 58.737 | 0.1818 |

Candidate screening (worst case across the four ZIP cases):

| Rating (kVA) | Worst peak loading (%) | Worst min voltage (p.u.) | Worst overload duration (min) | Pass all cases? |
|---:|---:|---:|---:|---|
| 10 | 104.967 | 0.97456 | 4 | no |
| 15 | 69.901 | 0.98296 | 0 | yes |
| 25 | 41.895 | 0.98934 | 0 | yes |
| 37.5 | 26.431 | 0.99228 | 0 | yes |

The next smaller candidate is 10 kVA.  It fails transformer loading in every ZIP
case, with the first one-minute exceedance at 2025-09-01 06:24 and a worst peak
of 104.967% in the constant-power case.  Its minimum voltage is 0.97456 p.u., so
voltage is not the binding criterion.  The 15 kVA recommendation has a
30.1-percentage-point loading margin at the worst ZIP peak.

Overload duration is counted from the one-minute recorder samples.  Each sample
is treated as representing the one-minute interval beginning at its timestamp;
the 1440 samples cover the simulated day.  Nameplate exceedance is a loading
screen, not a thermal-damage calculation.

`outputs/runs.csv` records the exit code and log path for every run.  A
non-convergent run appears there with a nonzero exit code and is excluded from
the numerical comparison, rather than being treated as a voltage or loading
violation.

### Numerical checks

- In the constant-power case, simulated household real power reproduces the
  supplied input profiles with a maximum error of `5.272e-6 kW`.
- The three water-draw players reproduce the selected profiles exactly; the
  maximum water-demand error is `0.0 gpm`.
- Transformer primary input real power minus the sum of the three service-meter
  real powers stays between 0.0004 and 0.1247 kW across all 16 runs.  At 15 kVA
  in the constant-power case, the maximum difference is 0.0878 kW and the daily
  energy difference is 0.1840 kWh out of 59.227 kWh.
- At each service, the service-meter real power equals the household
  `triplex_load` plus the water-heater electrical demand within 0.0790 kW at the
  worst one-minute switching sample.  Daily energy discrepancies are small and
  are not evidence of double-counted demand.
- Transformer primary current agrees with apparent power divided by 7.2 kV to
  within 0.0000 A at recorder precision.
- All 1440 samples in all 16 runs have service leg voltages between 0.97456 and
  0.99913 p.u.; there are zero voltage-limit violations.  At 15 kVA the range is
  0.98296-0.99788 p.u.
- Every recorder file has 1440 rows, no NaNs, and timestamps from 2025-09-01
  00:00 through 23:59 PDT.

### Per-house results at 15 kVA, constant power

| House | Household peak (kW) | Service peak (kVA) | Water-heater peak (kW) | Water-heater energy (kWh/day) | Element on (min/day) | Water draw (gal/day) | Tank min/max (degF) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.676 | 5.088 | 4.476 | 3.691 | 50 | 17.828 | 118.663 / 121.568 |
| 2 | 4.980 | 8.930 | 4.471 | 2.434 | 33 | 8.842 | 118.714 / 121.973 |
| 3 | 0.664 | 5.017 | 4.476 | 4.060 | 55 | 20.207 | 118.858 / 121.500 |

The household profiles total 48.877 kWh/day.  The three explicit water heaters
add 10.185 kWh/day, for a service total of 59.043 kWh/day and a transformer-input
total of 59.227 kWh/day.  The 0.184 kWh/day difference is transformer and
service-drop loss.

Peak individual household demand is 4.980 kW (house 2).  The transformer peak is
10.485 kVA at 06:29, when water-heater element operation and household demand
coincide.  The coincident service-meter aggregate at that instant is 10.308 kVA.
Adding the three separate household peaks would overstate or understate the
requirement depending on coincidence, which is why the selection uses
timestamp-by-timestamp complex-power summation.

## Changing the selected houses or data

1. Put the supplied profiles in `data/input/` as
   `house_profile_<id>.csv` (kW) and `water_draw_<id>.csv` (gpm).
2. Select three IDs with
   `python3 scripts/prepare_real_profiles.py --house-ids 1,2,3`.
   By default the same IDs are used for the water-draw files.  Use
   `--water-ids` to choose different water profiles, or `--water-files` to give
   three explicit paths.
3. If the simulated day changes, update `DEFAULT_START` in
   `scripts/prepare_real_profiles.py` and the `clock` block in `glm/model.glm`
   together.
4. Rerun `make all` (profiles, cases, analysis, plots) and
   `python3 scripts/verify_results.py`.

The preparation script validates household row count, one-minute spacing,
duplicates, missing values, and negative demand before writing players.  The
water reader validates the full minute grid, sums duplicate timestamps, and
rejects missing or negative draws.  Missing inputs are rejected rather than
silently converted to zero demand.

## Assumptions and limitations

- The 120 supplied profiles are a pool; the model uses IDs 1, 2, and 3 for both
  household demand and water draw.  This is a documented deterministic choice,
  not an assignment supplied by the course package.
- The three water-draw files are applied one per house as supplied.  No
  aggregate or split reinterpretation is used in the final run.
- The 0.95 lagging power factor is a study assumption, not an inferred dataset
  property.
- The household demand is balanced across the two 120 V legs.
- The water heater uses GridLAB-D's one-node model.  The initial tank state is
  documented as 120 degF and full.
- The transformer and service-drop impedances are skeleton values; replace them
  with the starter model values when available.
- The study covers one simulated day (2025-09-01).  It does not establish
  year-round transformer adequacy.

## Report

The final IEEE-style report is in `report/report.pdf`, with LaTeX source in
`report/report.tex`.  It presents the one-line diagram, model, validation, ZIP
comparison,
candidate screening, recommendation, and limitations.  Rebuild it with:

```bash
make report
```

## Collaboration and external assistance

This project was developed with assistance from **DeepSeek V4.1 Flash Free**
(OpenCode coding agent).  The AI helped structure the GridLAB-D model, write the
profile preparation, runner, analysis, validation, and plotting scripts, prepare
the one-line diagram and report source, and document the assumptions.  All
numerical results should be independently checked by the student before
submission, and the course collaboration policy should be followed when
acknowledging assistance.
