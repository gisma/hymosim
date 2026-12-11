"""Prepare one catchment for model runs: domain, hydraulic case, published layers and checks.

    python3 -m analysis.run_control.prepare_case --station 108 [--data ../burgwaldhydro-data]

Runs the steps that are still missing, in order, so it can be repeated after a failure:

  1. analysis/model_core/build_domain.py      derived/domain/<id>/ (10 m terrain, mask, CORINE)
  2. analysis/modelling/dynamic/itzi/prepare.py  derived/itzi/station_<id>/ (Itzi and LISFLOOD-FP case,
                                               radar rain of the standard event, open outlet)
  3. analysis/run_control/time_layers.py      published/viewer/station_<id>/ (case layers, station rain)
  4. analysis/run_control/rainfall_checks.py  published/viewer/station_<id>/rainfall_checks.json
  5. analysis/run_control/publish_web.py      published/web/station_<id>/ (map and data snapshot)

A catchment with review flags must first be released (python3 -m spec.cases release ...).
Needs GDAL, NetCDF4 and NumPy (the system Python of the analysis machine).
"""

import argparse
from datetime import datetime
from pathlib import Path

from spec import cases

STANDARD_EVENT = ("2026-10-08T04:25:00+00:00", "2026-10-08T10:25:00+00:00")


def prepare_case(data, station, start=STANDARD_EVENT[0], end=STANDARD_EVENT[1]):
    from analysis.model_core.build_domain import domain
    from analysis.modelling.dynamic.itzi.prepare import prepare
    from analysis.run_control import publish_web, rainfall_checks, time_layers
    from spec.job_protocol import store

    cases.may_prepare(data, station)
    case = cases.case_name(station)
    where = cases.paths(data, case)
    done = []
    if not (where.domain / "domain.json").is_file():
        domain(data, str(station), where.domain)
        done.append("domain")
    if not (where.case / "case.json").is_file():
        prepare(data, str(station), datetime.fromisoformat(start), datetime.fromisoformat(end), where.case)
        done.append("case")
    if not (where.viewer / "grid.json").is_file():
        time_layers.publish_inputs(data, case)
        done.append("layers")
    if not (where.viewer / "rainfall_checks.json").is_file():
        times = rainfall_checks.read_json(where.viewer / "stations/layer.json")["times"]
        station_data = rainfall_checks.station_observations(data, times)
        store(where.viewer / "rainfall_checks.json",
              rainfall_checks.check_event(data, where.viewer, station_data, case))
        store(where.viewer / "station_sources.json", station_data)
        done.append("rainfall checks")
    publish_web.publish(data, case)
    done.append("web snapshot")
    return case, done


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=cases.DATA)
    parser.add_argument("--station", required=True, help="station_id of the catchment, e.g. 108")
    args = parser.parse_args()
    case, done = prepare_case(args.data.resolve(), args.station)
    print(f"{case}: {', '.join(done)}")


if __name__ == "__main__":
    main()
