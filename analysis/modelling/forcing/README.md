# Forcing and rainfall losses

The M3 per-outlet tables, variable selection, fallbacks and PET are planned interfaces. No active command produces them. The Itzi event branch builds precipitation on a hydraulic case grid and consumes that grid product directly. [M3 contract](../../../spec/interfaces.md#m3--forcing-per-outlet-contract) · [Event builder](../../data_acquisition/precipitation/event_fields.py) · [Itzi input reader](../dynamic/itzi/job_input.py)

## Experimental ICON-D2 forcing

The operational event path takes a verified 48-hour DWD bundle. It maps
quarter-hour depths to native-triangle values at the case cell centres and
splits each depth evenly into three five-minute bins. Burgwald applies the
prepared Green–Ampt parameters and impervious fractions to calculate
effective rain. The product records gross, effective and infiltrated rain
volumes, input provenance, and a revision bound to the forecast data,
case grid and infiltration parameters. A field-capacity proxy supplies
initial moisture for this experimental setup.

Each complete forcing has 576 five-minute intervals. The public DWD weather
charts use area-weighted gross precipitation from the native quarter-hour data.
[Forcing implementation](forecast.py) · [Infiltration](green_ampt.py)
· [Forecast scheduler](../../run_control/README.md#operational-48-hour-forecast).

## Interactive event infiltration

An ordinary prepared rainfall product can be used with spatial Green-Ampt in
step 3 of the workspace. Analysis derives provisional parameters from BFD50 soil
groups, BFD50 field-capacity classes and CORINE on the hydraulic grid. It starts
cumulative infiltration at the first selected interval, computes effective rain
per cell and five minutes, and passes that rain to Itzi with zero further loss.
A product already containing Green-Ampt retains its original infiltration history
and must not receive another deduction. The synthetic numerical control remains
without infiltration; a constant-rate comparison is a separate method.

The three saved maps are `saturated_conductivity` (mm/h), `suction_deficit`
(suction × initial moisture deficit, mm) and `impervious_fraction` (0–1, displayed
as percent). Setup can read these from a saved forcing product before a new job;
a completed interactive run also stores its own parameter files. Map display
does not execute analysis. BFD5L and ALKIS are not yet used by this reader.

[Full workflow, actual source provenance, numeric lookups, gap handling and
initialization limits](../../../docs/green_ampt_workflow.md)
· Schematic (private regional application)
· [Scientific assumptions](../../../SCIENCE.md#implemented-infiltration-and-hydraulic-routing).
